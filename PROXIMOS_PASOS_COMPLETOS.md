# Próximos Pasos - Sistema de Investigación Cuantitativa Completo

**Fecha:** 6 de diciembre de 2026  
**Estado actual:** Evaluador corregido y probado ✅  
**Objetivo final:** Investigador automático de estrategias para SPY

## Lo que se ha completado ✅

### 1. Evaluador Corregido
- ✅ Volumen relativo con denominador excluyente
- ✅ Soporte para estrategias always_long
- ✅ Orden de eventos en stops correcto (gap → señal → intradiario)
- ✅ Calentamiento de indicadores con historia previa
- ✅ Persistencia sin duplicados
- ✅ 33/33 pruebas pasando + 7 tests de regresión nuevos

### 2. Infraestructura Base
- ✅ `comparison_env.py`: Motor de ejecución con stops
- ✅ `strategy_spec.py`: Especificación JSON validada
- ✅ `experiment_store.py`: Persistencia SQLite reanudable
- ✅ `research.py`: CLI para campañas (run/resume/report)

### 3. Documentación
- ✅ EVALUATOR_FIXES_SUMMARY.md: Resumen de correcciones
- ✅ RUNBOOK.md: Guía de uso del sistema
- ✅ RESEARCH_RESULTS.md: Resultados de la campaña spy_daily_v1

## Lo que falta implementar 🚧

Según la especificación completa en "Trabajá como ingeniero de investigación cuantitativa en Hunts v2", faltan las siguientes secciones críticas:

---

## SECCIÓN 3: Loop Adaptativo (PRIORIDAD ALTA)

### Objetivo
Implementar un generador determinista que proponga hipótesis y genere hijas basadas en evidencia acumulada.

### Requisitos
1. **Generador con semilla** que funcione sin LLM
2. **Ciclo por generación:**
   - Recuperar estado persistido
   - Leer resultados de desarrollo disponibles
   - Elegir familias y padres
   - Formular hipótesis y generar hijas
   - Validar y deduplicar propuestas
   - Evaluar lote con protocolo congelado
   - Comparar hija vs padre y benchmark
   - Guardar evidencia, genealogía y estado

3. **Configuración inicial (lote de 20):**
   - 10 explotan familias prometedoras (mutar componente/parámetro)
   - 5 hacen ablación (quitar/simplificar componente)
   - 5 exploran familias distintas o combinaciones poco evaluadas

4. **Cada propuesta guarda:**
   - Hipótesis y resultado que la refutaría
   - Especificación del padre y de la hija
   - Única modificación intentada
   - Evidencia previa que motivó la propuesta
   - Resultados por ventana, costos, exposición, turnover, drawdown
   - Decisión posterior: continuar, simplificar, archivar u observar

### Implementación sugerida

Crear `adaptive_generator.py`:

```python
class AdaptiveGenerator:
    def __init__(self, store: ExperimentStore, seed: int = 42):
        self.store = store
        self.rng = np.random.default_rng(seed)
    
    def propose_batch(self, campaign_id: str, batch_size: int = 20) -> list[dict]:
        """Propone un lote de configuraciones hijas."""
        # 1. Leer estado actual
        stats = self.store.get_stats(campaign_id)
        
        # 2. Identificar familias prometedoras
        promising_families = self._identify_promising_families(campaign_id)
        
        # 3. Generar propuestas según distribución
        proposals = []
        
        # 10 de explotación (mutar padres exitosos)
        for _ in range(10):
            parent = self._select_parent(promising_families)
            child_spec = self._mutate_spec(parent)
            hypothesis = self._formulate_hypothesis(parent, child_spec)
            proposals.append({
                'parent': parent,
                'child': child_spec,
                'hypothesis': hypothesis,
                'type': 'exploitation'
            })
        
        # 5 de ablación (simplificar componentes)
        for _ in range(5):
            parent = self._select_parent(promising_families)
            child_spec = self._ablate_component(parent)
            proposals.append({
                'parent': parent,
                'child': child_spec,
                'type': 'ablation'
            })
        
        # 5 de exploración (familias nuevas)
        for _ in range(5):
            child_spec = self._explore_new_family()
            proposals.append({
                'parent': None,
                'child': child_spec,
                'type': 'exploration'
            })
        
        return proposals
    
    def _identify_promising_families(self, campaign_id: str) -> list[str]:
        """Identifica familias con mejor performance."""
        # Implementar scoring basado en métricas agregadas
        pass
    
    def _mutate_spec(self, parent_spec: dict) -> dict:
        """Muta un componente o parámetro de la especificación padre."""
        # Mutaciones posibles:
        # - Cambiar período de media móvil (50 → 75)
        # - Ajustar umbral de volumen (1.25 → 1.5)
        # - Modificar stop loss (2% → 3%)
        pass
    
    def _ablate_component(self, parent_spec: dict) -> dict:
        """Quita o simplifica un componente."""
        # Ablaciones posibles:
        # - Quitar filtro de volumen
        # - Quitar stop loss
        # - Simplificar salida (never en vez de close_below_ma)
        pass
    
    def _explore_new_family(self) -> dict:
        """Explora una familia poco evaluada."""
        # Ejemplos:
        # - RSI como filtro
        # - ATR para stops dinámicos
        # - Combinaciones no exploradas
        pass
```

---

## SECCIÓN 4: Modo Continuo y Reanudable (PRIORIDAD ALTA)

### Objetivo
Permitir ejecutar generaciones encadenadas con checkpoints y reanudación automática.

### Requisitos
1. **Dos modos operativos:**
   - `run`: Procesa un lote acotado y termina
   - `continuous`: Encadena generaciones con checkpoints

2. **Límites configurables:**
   - Máximo de generaciones
   - Máximo de evaluaciones totales
   - Tiempo máximo de ejecución

3. **Persistencia de estado:**
   - Estado aleatorio o semilla derivada por generación
   - Checkpoints automáticos cada N generaciones
   - Detección de agotamiento (todas las alternativas evaluadas)

### Implementación sugerida

Extender `research.py`:

```python
def run_continuous(store: ExperimentStore, campaign_id: str, 
                   max_generations: int = 10,
                   max_evals: int = 200,
                   time_limit_hours: float = 4.0):
    """Ejecuta generaciones encadenadas hasta agotar presupuesto."""
    
    generator = AdaptiveGenerator(store, seed=42)
    start_time = time.time()
    time_limit_seconds = time_limit_hours * 3600
    
    for generation in range(max_generations):
        # Verificar límites
        elapsed = time.time() - start_time
        if elapsed > time_limit_seconds:
            print(f"Tiempo límite alcanzado ({time_limit_hours}h)")
            break
        
        stats = store.get_stats(campaign_id)
        if stats['evals_done'] >= max_evals:
            print(f"Presupuesto de evaluaciones alcanzado ({max_evals})")
            break
        
        # Proponer lote
        proposals = generator.propose_batch(campaign_id, batch_size=20)
        
        # Evaluar cada propuesta
        for proposal in proposals:
            if stats['evals_done'] >= max_evals:
                break
            
            # Ejecutar evaluación
            result = run_spec_on_data(proposal['child'], data)
            
            # Guardar en base de datos
            store.save_evaluation(...)
            
            stats['evals_done'] += 1
        
        # Checkpoint
        print(f"Generación {generation + 1} completada. "
              f"Evaluaciones: {stats['evals_done']}")
        
        # Decidir si continuar
        if generator.should_stop(campaign_id):
            print("Sistema ha agotado las alternativas válidas")
            break
    
    store.update_campaign_status(campaign_id, 'completed')
```

---

## SECCIÓN 5: Protección contra Sobreajuste (PRIORIDAD MEDIA)

### Objetivo
Walk-forward cronológico anidado completo sin reutilizar memoria entre folds.

### Requisitos
1. **Aislamiento temporal estricto:**
   - Para año Y, generador solo accede a datos < Y
   - Memoria de generaciones anteriores también filtrada
   - No reutilizar hipótesis aprendidas con fechas posteriores

2. **Validación prospectiva:**
   - Congelar finalista antes de observar datos nuevos
   - Registrar benchmark y métrica principal
   - Estado "pendiente de evaluación prospectiva" hasta tener datos

### Implementación sugerida

Crear `walk_forward_nested.py`:

```python
def nested_walk_forward(data: pd.DataFrame, first_test_year: int, 
                        end_year: int, train_years: int = 3):
    """Walk-forward anidado con aislamiento temporal estricto."""
    
    folds = []
    year = first_test_year
    
    while year <= end_year:
        # Train: años previos a Y
        train_start = pd.Timestamp(year - train_years, 1, 1)
        train_end = pd.Timestamp(year - 1, 12, 31)
        
        # Test: año Y completo
        test_start = pd.Timestamp(year, 1, 1)
        test_end = pd.Timestamp(year, 12, 31)
        
        train_data = data.loc[train_start:train_end]
        test_data = data.loc[test_start:test_end]
        
        if len(train_data) == 0 or len(test_data) == 0:
            break
        
        folds.append({
            'year': year,
            'train': train_data,
            'test': test_data
        })
        
        year += 1
    
    return folds

def run_nested_campaign(data: pd.DataFrame, campaign_id: str):
    """Ejecuta campaña con walk-forward anidado."""
    
    folds = nested_walk_forward(data, first_test_year=2019, end_year=2025)
    
    for fold in folds:
        year = fold['year']
        
        # Filtrar memoria del generador para este año
        generator = AdaptiveGenerator(store, seed=42)
        generator.filter_memory_before(year)  # Solo datos < year
        
        # Ejecutar generaciones en train
        run_continuous(store, campaign_id, 
                      max_generations=5,
                      max_evals=100)
        
        # Congelar finalista
        finalist = select_finalist(store, campaign_id)
        
        # Evaluar en test (una sola vez)
        result = run_spec_on_data(finalist['spec'], fold['test'])
        
        # Guardar resultado prospectivo
        store.save_prospective_result(year, finalist, result)
```

---

## SECCIÓN 6: Comparación con Búsqueda Aleatoria (PRIORIDAD MEDIA)

### Objetivo
Demostrar que el generador adaptativo aporta valor vs búsqueda aleatoria.

### Requisitos
1. **Mismo vocabulario** para ambos buscadores
2. **Mismo presupuesto** de evaluaciones
3. **Comparar contra:**
   - Búsqueda aleatoria
   - Buy & hold
   - SMA simple fija
   - Grilla original (cuando corresponda)

4. **Reportar variabilidad** entre semillas

### Implementación sugerida

Crear `benchmark_comparison.py`:

```python
def random_search(store: ExperimentStore, campaign_id: str, 
                  budget: int = 200, seed: int = 42):
    """Búsqueda aleatoria como baseline."""
    
    rng = np.random.default_rng(seed)
    vocabulario = generate_vocabulary()  # Mismo que adaptive_generator
    
    for _ in range(budget):
        spec = rng.choice(vocabulario)
        result = run_spec_on_data(spec, data)
        store.save_evaluation(...)

def compare_searchers(data: pd.DataFrame, budget: int = 200):
    """Compara generador adaptativo vs aleatorio."""
    
    # Campaña con búsqueda adaptativa
    campaign_adaptive = "adaptive_campaign"
    run_continuous(store, campaign_adaptive, max_evals=budget)
    
    # Campaña con búsqueda aleatoria
    campaign_random = "random_campaign"
    random_search(store, campaign_random, budget=budget)
    
    # Comparar finalistas
    finalist_adaptive = select_finalist(store, campaign_adaptive)
    finalist_random = select_finalist(store, campaign_random)
    
    # Evaluar ambos en ventana externa
    result_adaptive = run_spec_on_data(finalist_adaptive['spec'], test_data)
    result_random = run_spec_on_data(finalist_random['spec'], test_data)
    
    return {
        'adaptive': result_adaptive,
        'random': result_random,
        'buy_hold': buy_hold_result,
        'sma_simple': sma_simple_result
    }
```

---

## SECCIÓN 7: Pruebas de Aceptación del Loop (PRIORIDAD ALTA)

### Tests requeridos

1. **Adaptación real:**
   - Dos historiales controlados (volumen mejora vs empeora)
   - Verificar que prioridades cambien en dirección esperada

2. **Reanudación exacta:**
   - Tres generaciones continuas vs interrumpida+reanudada
   - IDs, genealogía, selecciones y métricas deben coincidir

3. **Aislamiento temporal:**
   - Alterar año externo no debe cambiar propuestas/rankings/finalista previos

4. **Descubrimiento estructural:**
   - Al menos una hija válida fuera de la grilla original
   - Registrar padre, evidencia y motivación

5. **Agotamiento:**
   - Espacio sintético diminuto
   - Sistema detecta que evaluó todas las alternativas
   - Deja de gastar evaluaciones

### Implementación sugerida

Crear `tests/test_adaptive_loop.py`:

```python
class TestAdaptiveLoop(unittest.TestCase):
    
    def test_adaptation_real(self):
        """Verifica que el sistema aprende de la evidencia."""
        # Crear dos historiales sintéticos
        data_improves = create_synth_data(volume_helps=True)
        data_worsens = create_synth_data(volume_helps=False)
        
        # Ejecutar campaña en ambos
        generator1 = AdaptiveGenerator(store1, seed=42)
        proposals1 = generator1.propose_batch(campaign_id1)
        
        generator2 = AdaptiveGenerator(store2, seed=42)
        proposals2 = generator2.propose_batch(campaign_id2)
        
        # Verificar que prioridades cambien
        assert not (proposals1 == proposals2)
    
    def test_exact_resume(self):
        """Verifica reanudación exacta."""
        # Ejecutar 3 generaciones completas
        run_continuous(store, campaign_id, max_generations=3)
        
        # Ejecutar con interrupción + reanudación
        run_continuous(store2, campaign_id2, max_generations=1)
        run_continuous(store2, campaign_id2, max_generations=2)  # Resume
        
        # Comparar resultados (ignorando timestamps)
        assert campaigns_equal(store.get_campaign(campaign_id),
                              store2.get_campaign(campaign_id2))
    
    def test_temporal_isolation(self):
        """Verifica aislamiento temporal estricto."""
        # Generar finalista con datos hasta 2023
        finalist_before = select_finalist(store, campaign_id)
        
        # Alterar datos de 2024
        data_modified = data.copy()
        data_modified.loc['2024':] *= 1.5
        
        # Generar finalista con datos hasta 2024
        finalist_after = select_finalist(store, campaign_id)
        
        # Finalistas deben ser idénticos (aislamiento temporal)
        assert finalist_before == finalist_after
    
    def test_structural_discovery(self):
        """Verifica descubrimiento fuera de la grilla."""
        generator = AdaptiveGenerator(store, seed=42)
        
        # Forzar exploración de familia nueva
        proposal = generator._explore_new_family()
        
        # Debe ser válida y diferente de la grilla original
        assert validate_spec(proposal['child']) == []
        assert proposal['child'] not in generate_grid()
    
    def test_exhaustion(self):
        """Verifica detección de agotamiento."""
        # Crear espacio sintético diminuto (5 configs)
        tiny_space = create_tiny_vocabulary()
        
        generator = AdaptiveGenerator(store, seed=42)
        
        # Ejecutar hasta agotar
        run_until_exhausted(generator, tiny_space)
        
        # Verificar que dejó de gastar evaluaciones
        stats = store.get_stats(campaign_id)
        assert stats['evals_done'] == 5  # Solo las 5 posibles
```

---

## SECCIÓN 8: Ejecución y Entrega (PRIORIDAD ALTA)

### Comandos requeridos

1. **Preparar datos:**
   ```bash
   .venv/bin/python prepare_data.py --output data/spy_ohlcv_adjusted.csv
   ```

2. **Correr un lote acotado:**
   ```bash
   .venv/bin/python research.py run --campaign spy_adaptive_v1 --max-evals 20
   ```

3. **Iniciar modo continuo:**
   ```bash
   .venv/bin/python research.py continuous --campaign spy_adaptive_v1 \
     --max-generations 5 --max-evals 100 --time-limit 2.0
   ```

4. **Interrumpir y reanudar:**
   ```bash
   # Ctrl+C para interrumpir
   .venv/bin/python research.py resume --campaign spy_adaptive_v1
   ```

5. **Generar informe:**
   ```bash
   .venv/bin/python research.py report --campaign spy_adaptive_v1 \
     --output reports/spy_adaptive_v1_report.json
   ```

### Entregables finales

1. ✅ Código y pruebas ejecutadas
2. 🚧 Comandos exactos para todas las operaciones
3. 🚧 Hashes, versiones, semillas y presupuesto efectivo
4. 🚧 SQLite e informe JSON con rutas verificadas
5. 🚧 Tabla por ventana comparando buscadores
6. 🚧 Ejemplo real de 3 generaciones con evidencia
7. 🚧 Conclusión distinguiendo comprobado/prometedor/pendiente

---

## Plan de Implementación Sugerido

### Fase 1: Loop Adaptativo (2-3 días)
1. Crear `adaptive_generator.py` con generador determinista
2. Implementar propuestas de explotación, ablación y exploración
3. Integrar con `experiment_store.py` para persistencia
4. Tests básicos del generador

### Fase 2: Modo Continuo (1-2 días)
1. Extender `research.py` con comando `continuous`
2. Implementar checkpoints automáticos
3. Detección de agotamiento
4. Tests de reanudación exacta

### Fase 3: Walk-Forward Anidado (2 días)
1. Crear `walk_forward_nested.py`
2. Implementar aislamiento temporal estricto
3. Filtrado de memoria del generador por año
4. Tests de aislamiento temporal

### Fase 4: Comparación y Benchmarks (1-2 días)
1. Crear `benchmark_comparison.py`
2. Implementar búsqueda aleatoria como baseline
3. Comparar contra buy & hold y SMA simple
4. Reportar variabilidad entre semillas

### Fase 5: Pruebas de Aceptación (1 día)
1. Crear `tests/test_adaptive_loop.py`
2. Implementar los 5 tests requeridos
3. Ejecutar campaña real de demostración
4. Generar informe final

### Fase 6: Documentación y Entrega (1 día)
1. Actualizar RUNBOOK.md con nuevos comandos
2. Crear tutorial paso a paso
3. Generar informe ejecutivo
4. Commit final y push

---

## Estimación Total: 8-11 días de trabajo

Este plan prioriza primero el motor correcto (loop adaptativo + modo continuo), luego la protección contra sobreajuste, y finalmente las comparaciones y pruebas de aceptación.

¿Quieres que comience con la Fase 1 (Loop Adaptativo)?