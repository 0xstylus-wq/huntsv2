# Sistema de Checkpoints para el Modo Continuo

## Descripción General

El sistema de checkpoints permite guardar automáticamente el estado del generador adaptativo cada 3 generaciones durante la ejecución del modo continuo. Esto facilita la reanudación exacta de búsquedas interrumpidas sin pérdida de datos ni reproducibilidad comprometida.

## Características Principales

### 1. Guardado Automático
- **Frecuencia**: Cada 3 generaciones (generaciones 3, 6, 9, etc.)
- **Contenido**: 
  - Semilla utilizada en la generación
  - Estado completo del RNG (para reproducibilidad exacta)
  - Propuestas generadas en esa generación
  - Métricas agregadas al momento del checkpoint

### 2. Persistencia en SQLite
Los checkpoints se guardan en una nueva tabla `generation_checkpoints` con el siguiente esquema:

```sql
CREATE TABLE generation_checkpoints (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL,
    generation INTEGER NOT NULL,
    seed INTEGER NOT NULL,
    rng_state_json TEXT NOT NULL,      -- Estado del RNG serializado
    proposals_json TEXT NOT NULL,       -- Propuestas generadas
    metrics_json TEXT NOT NULL,         -- Métricas agregadas
    created_at REAL NOT NULL,
    UNIQUE(campaign_id, generation)
);
```

### 3. Reanudación Exacta
Al reanudar una campaña:
1. Se busca el último checkpoint disponible
2. Se restaura el estado del RNG desde ese checkpoint
3. La búsqueda continúa desde la generación siguiente sin pérdida de datos

## Implementación

### En `experiment_store.py`

#### Nueva Dataclass
```python
@dataclass
class GenerationCheckpoint:
    """Checkpoint del estado del generador adaptativo."""
    
    campaign_id: str
    generation: int
    seed: int
    rng_state_json: str
    proposals_json: str
    metrics_json: str
    created_at: float = 0.0
    checkpoint_id: int | None = None
```

#### Nuevos Métodos en `ExperimentStore`
- `save_checkpoint(checkpoint)`: Guarda un checkpoint
- `load_checkpoint(campaign_id, generation)`: Carga un checkpoint específico
- `get_latest_checkpoint(campaign_id)`: Obtiene el último checkpoint
- `get_all_checkpoints(campaign_id)`: Obtiene todos los checkpoints ordenados

### En `adaptive_generator.py`

#### Métodos Implementados

**`save_generation_state(campaign_id, generation, proposals, metrics)`**
Guarda el estado completo de una generación:
```python
generator.save_generation_state(
    campaign_id="mi_campana",
    generation=2,
    proposals=proposals_list,
    metrics={'total_evaluations': 15, 'completed': 12}
)
```

**`load_generation_state(campaign_id, generation)`**
Carga el estado de una generación previa:
```python
state = generator.load_generation_state("mi_campana", 2)
if state:
    print(f"Propuestas: {len(state.proposal_ids)}")
```

**`restore_rng_state(campaign_id, generation)`**
Restaura el estado del RNG para reproducibilidad exacta:
```python
success = generator.restore_rng_state("mi_campana", 2)
if success:
    print("Estado del RNG restaurado correctamente")
```

**`get_last_generation_with_checkpoint(campaign_id)`**
Obtiene la última generación con checkpoint disponible:
```python
last_gen = generator.get_last_generation_with_checkpoint("mi_campana")
if last_gen is not None:
    print(f"Último checkpoint en generación {last_gen + 1}")
```

### En `research.py`

El comando `continuous` ahora incluye lógica automática de checkpoints:

```python
# Verificar si hay checkpoint para reanudar
last_checkpoint_gen = generator.get_last_generation_with_checkpoint(campaign_id)
if last_checkpoint_gen is not None:
    print(f"📂 Checkpoint encontrado en generación {last_checkpoint_gen + 1}")
    
    # Restaurar estado del RNG
    if generator.restore_rng_state(campaign_id, last_checkpoint_gen):
        print(f"   ✅ Estado del RNG restaurado")
    
    generation = last_checkpoint_gen + 1

# ... dentro del loop de generaciones ...

# Guardar checkpoint cada 3 generaciones
if (generation + 1) % 3 == 0:
    generator.save_generation_state(
        campaign_id=campaign_id,
        generation=generation,
        proposals=proposals,
        metrics=metrics_snapshot
    )
```

## Uso

### Ejecución Normal con Checkpoints Automáticos

```bash
# Ejecutar modo continuo (se guardan checkpoints automáticamente cada 3 generaciones)
.venv/bin/python research.py continuous --campaign test --max-generations 10
```

**Salida esperada:**
```
========================================================================
  MODO CONTINUO - GENERACIONES ENCADENADAS
========================================================================
Campaña: test
Máximo de generaciones: 10
Presupuesto de evaluaciones: 100
Límite de tiempo: 2.0 horas

🆕 Iniciando nueva búsqueda desde generación 1

========================================================================
GENERACIÓN 1/10
========================================================================
...

💾 Guardando checkpoint después de la generación 3...
   ✅ Checkpoint guardado (generación 3)

...

💾 Guardando checkpoint después de la generación 6...
   ✅ Checkpoint guardado (generación 6)
```

### Reanudación desde Checkpoint

Si la ejecución se interrumpe, simplemente vuelve a ejecutar el mismo comando:

```bash
# Reanudar automáticamente desde el último checkpoint
.venv/bin/python research.py continuous --campaign test --max-generations 10
```

**Salida esperada:**
```
========================================================================
  MODO CONTINUO - GENERACIONES ENCADENADAS
========================================================================
Campaña: test
...

📂 Checkpoint encontrado en generación 6
   Reanudando desde la generación 7
   ✅ Estado del RNG restaurado correctamente

========================================================================
GENERACIÓN 7/10
========================================================================
...
```

## Verificación y Pruebas

### Tests Unitarios

Ejecutar los tests específicos de checkpoints:

```bash
.venv/bin/python -m pytest tests/test_checkpoints.py -v
```

**Tests incluidos:**
- `TestCheckpointPersistence`: Persistencia en SQLite
- `TestGeneratorStateRestoration`: Restauración de estado del generador
- `TestCheckpointIntegration`: Flujo completo de checkpoints

### Prueba Simple del Sistema

```bash
.venv/bin/python test_checkpoint_simple.py
```

Esta prueba verifica:
1. Guardado correcto de checkpoints cada 3 generaciones
2. Contenido completo de los checkpoints (propuestas, métricas, RNG)
3. Restauración exacta del estado del RNG
4. Carga correcta del estado de generación
5. Detección de la última generación con checkpoint

### Prueba de Flujo Completo

```bash
.venv/bin/python test_checkpoint_workflow.py
```

Esta prueba ejecuta el CLI completo y verifica:
1. Inicialización de campaña
2. Ejecución del modo continuo con checkpoints automáticos
3. Detección y reanudación desde checkpoint
4. Verificación del estado final

## Beneficios

### 1. Confiabilidad
- Las búsquedas largas no se pierden ante interrupciones
- El progreso se preserva automáticamente cada 3 generaciones

### 2. Reproducibilidad
- El estado completo del RNG se guarda, permitiendo reproducir exactamente las mismas propuestas
- Útil para debugging y validación de resultados

### 3. Eficiencia
- No es necesario reiniciar búsquedas desde cero
- Ahorro de tiempo computacional en campañas largas

### 4. Auditoría
- Los checkpoints permiten rastrear la evolución de la búsqueda
- Cada checkpoint contiene las propuestas generadas en ese momento

## Consideraciones Técnicas

### Serialización del RNG
El estado del RNG se serializa usando `json.dumps()` sobre el diccionario devuelto por `rng.bit_generator.state`. Esto permite restaurar el estado exacto del generador.

### Unique Constraint
La tabla `generation_checkpoints` tiene una constraint UNIQUE en `(campaign_id, generation)`, lo que significa que guardar un checkpoint para la misma generación sobrescribe el anterior.

### Índices
Se creó un índice en `(campaign_id, generation DESC)` para optimizar las búsquedas del último checkpoint disponible.

## Ejemplo de Uso Avanzado

```python
from adaptive_generator import AdaptiveGenerator
from experiment_store import ExperimentStore

# Inicializar
store = ExperimentStore("data/research.db")
generator = AdaptiveGenerator(store, seed=42)

# Verificar checkpoints existentes
last_gen = generator.get_last_generation_with_checkpoint("mi_campana")
print(f"Último checkpoint: generación {last_gen + 1 if last_gen else 'ninguno'}")

# Restaurar estado si existe checkpoint
if last_gen is not None:
    generator.restore_rng_state("mi_campana", last_gen)
    
    # Cargar información del estado
    state = generator.load_generation_state("mi_campana", last_gen)
    print(f"Propuestas en checkpoint: {len(state.proposal_ids)}")

# Generar nuevas propuestas con estado restaurado
proposals = generator.propose_batch("mi_campana", generation=last_gen + 1, batch_size=20)

# Guardar checkpoint manualmente si es necesario
generator.save_generation_state(
    campaign_id="mi_campana",
    generation=last_gen + 1,
    proposals=proposals,
    metrics={'total_evaluations': 50}
)
```

## Troubleshooting

### Problema: "No se encontró checkpoint"
**Causa**: La campaña no ha completado 3 generaciones aún.  
**Solución**: Esperar a completar al menos 3 generaciones para que se guarde el primer checkpoint.

### Problema: "El estado del RNG no se restauró"
**Causa**: No existe checkpoint para la generación especificada.  
**Solución**: Verificar que el checkpoint existe usando `get_latest_checkpoint()`.

### Problema: "Las propuestas generadas son diferentes después de reanudar"
**Causa**: El estado del RNG no se restauró correctamente.  
**Solución**: Asegurarse de llamar a `restore_rng_state()` antes de generar nuevas propuestas.

## Referencias

- **Documentación de NumPy Random Generator**: https://numpy.org/doc/stable/reference/random/generator.html
- **SQLite JSON Functions**: https://www.sqlite.org/json1.html
- **Campañas de Investigación**: Ver `README_RESEARCH.md`

---

**Última actualización**: Diciembre 6, 2026  
**Versión del sistema**: 1.0
