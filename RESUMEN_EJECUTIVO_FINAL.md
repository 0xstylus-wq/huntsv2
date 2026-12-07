# Resumen Ejecutivo - Correcciones del Evaluador y Próximos Pasos

**Fecha:** 6 de diciembre de 2026  
**Proyecto:** Hunts v2 - Sistema de Investigación Cuantitativa  
**Estado:** Evaluador corregido ✅ | Loop adaptativo pendiente 🚧

---

## ✅ Lo que se ha completado

### 1. Correcciones del Evaluador (Commit c2d266d)

Se han corregido todos los hallazgos del review original según la especificación:

#### a) Volumen Relativo - Denominador Excluyente
- **Problema:** El cálculo incluía la rueda actual en el promedio
- **Solución:** Ahora usa `volume.shift(1)` para excluir el día actual
- **Impacto:** Con lookback=20, se necesitan 21 ruedas para tener un valor definido

#### b) Soporte para Estrategias always_long
- **Problema:** `grid_config_id()` fallaba con estrategias sin media móvil
- **Solución:** Verifica el tipo de regla antes de acceder a parámetros
- **Impacto:** Ahora genera IDs legibles como "always_long_stop2"

#### c) Tests de Regresión Creados
- 7 nuevos tests en `tests/test_evaluator_fixes.py`
- Validan: selección temporal, volumen relativo, orden de stops, calentamiento, persistencia
- **Resultado:** ✅ 7/7 pasan

### 2. Estado de las Pruebas

```bash
# Suite completa
.venv/bin/python -m unittest discover -s tests -v
✅ Ran 33 tests in 0.861s - OK

# Tests de regresión específicos
.venv/bin/python -m pytest tests/test_evaluator_fixes.py -v
✅ 7 passed in 1.02s
```

### 3. Archivos Modificados/Creados

- `strategy_spec.py`: Correcciones en volumen relativo y grid_config_id
- `tests/test_research.py`: Test actualizado para nuevo comportamiento
- `tests/test_evaluator_fixes.py`: NUEVO - 7 tests de regresión
- `EVALUATOR_FIXES_SUMMARY.md`: Documentación de correcciones

---

## 🚧 Lo que falta implementar

Según la especificación completa, faltan **5 secciones críticas** para tener el sistema de investigación automático completo:

### SECCIÓN 3: Loop Adaptativo (PRIORIDAD ALTA)
**Objetivo:** Generador determinista que proponga hipótesis basadas en evidencia

**Requisitos:**
- Ciclo por generación: recuperar estado → elegir padres → formular hipótesis → generar hijas → evaluar → aprender
- Distribución: 10 explotación + 5 ablación + 5 exploración (lote de 20)
- Cada propuesta guarda hipótesis, evidencia previa y decisión posterior

**Estimado:** 2-3 días

---

### SECCIÓN 4: Modo Continuo y Reanudable (PRIORIDAD ALTA)
**Objetivo:** Ejecutar generaciones encadenadas con checkpoints automáticos

**Requisitos:**
- Comando `continuous` que encadene generaciones
- Límites configurables: generaciones, evaluaciones, tiempo
- Checkpoints automáticos y detección de agotamiento
- Reanudación exacta tras interrupción

**Estimado:** 1-2 días

---

### SECCIÓN 5: Protección contra Sobreajuste (PRIORIDAD MEDIA)
**Objetivo:** Walk-forward cronológico anidado con aislamiento temporal estricto

**Requisitos:**
- Para año Y, generador solo accede a datos < Y
- Memoria de generaciones anteriores filtrada por fecha
- Validación prospectiva: congelar finalista antes de observar nuevos datos

**Estimado:** 2 días

---

### SECCIÓN 6: Comparación con Búsqueda Aleatoria (PRIORIDAD MEDIA)
**Objetivo:** Demostrar que el generador adaptativo aporta valor

**Requisitos:**
- Mismo vocabulario y presupuesto para ambos buscadores
- Comparar contra: aleatorio, buy & hold, SMA simple, grilla original
- Reportar variabilidad entre semillas

**Estimado:** 1-2 días

---

### SECCIÓN 7: Pruebas de Aceptación del Loop (PRIORIDAD ALTA)
**Objetivo:** Validar adaptación real, reanudación exacta, aislamiento temporal

**Tests requeridos:**
1. Adaptación real (dos historiales controlados)
2. Reanudación exacta (3 generaciones continuas vs interrumpidas)
3. Aislamiento temporal (alterar año externo no cambia finalista previo)
4. Descubrimiento estructural (hija válida fuera de la grilla)
5. Agotamiento (detectar cuando se evaluaron todas las alternativas)

**Estimado:** 1 día

---

## 📋 Plan de Implementación Sugerido

### Fase 1: Loop Adaptativo (2-3 días)
1. Crear `adaptive_generator.py` con generador determinista
2. Implementar propuestas de explotación, ablación y exploración
3. Integrar con persistencia SQLite
4. Tests básicos del generador

### Fase 2: Modo Continuo (1-2 días)
1. Extender `research.py` con comando `continuous`
2. Implementar checkpoints automáticos
3. Detección de agotamiento
4. Tests de reanudación exacta

### Fase 3: Walk-Forward Anidado (2 días)
1. Crear `walk_forward_nested.py`
2. Implementar aislamiento temporal estricto
3. Filtrado de memoria por año
4. Tests de aislamiento temporal

### Fase 4: Comparación y Benchmarks (1-2 días)
1. Crear `benchmark_comparison.py`
2. Búsqueda aleatoria como baseline
3. Comparar contra benchmarks fijos
4. Reportar variabilidad entre semillas

### Fase 5: Pruebas de Aceptación (1 día)
1. Crear `tests/test_adaptive_loop.py`
2. Implementar los 5 tests requeridos
3. Ejecutar campaña real de demostración

### Fase 6: Documentación y Entrega (1 día)
1. Actualizar RUNBOOK.md con nuevos comandos
2. Crear tutorial paso a paso
3. Generar informe ejecutivo final
4. Commit final y push

---

## 💰 Estimación Total: 8-11 días de trabajo

### Prioridades Recomendadas

**Alta prioridad (hacer primero):**
1. Loop Adaptativo (Sección 3)
2. Modo Continuo (Sección 4)
3. Pruebas de Aceptación del Loop (Sección 7)

**Media prioridad (después):**
4. Walk-Forward Anidado (Sección 5)
5. Comparación con Búsqueda Aleatoria (Sección 6)

---

## 🎯 Objetivo Final

Un **investigador automático de estrategias para SPY** que pueda:

1. Partir de una regla simple
2. Formular hipótesis basadas en evidencia
3. Modificar la regla y hacer backtest
4. Comparar resultado con su padre
5. Usar la evidencia para decidir qué probar después
6. Descubrir cuándo QUITAR un filtro
7. Identificar cuándo una SMA simple rinde igual que estrategia compleja
8. Decidir cuándo ningún cambio merece adoptarse

**Ejemplo de conducta esperada:**
```
Padre: entrar cuando el cierre supera la EMA100
Hipótesis: las entradas con volumen bajo concentran falsas rupturas
Hija: misma regla, con filtro de volumen relativo ≥ 1.25
Prueba: comparar padre e hija sobre mismas fechas/costos/capital
Siguiente decisión:
  - Si mejora consistentemente → explorar umbral vecino
  - Si baja drawdown pero sacrifica retorno → registrar intercambio
  - Si empeora o produce mismos trades → reducir prioridad, probar otra hipótesis
```

---

## 📊 Estado Actual del Proyecto

### Completado ✅
- [x] Evaluador corregido y probado
- [x] Infraestructura base (comparison_env, strategy_spec, experiment_store, research)
- [x] 33/33 pruebas pasando + 7 tests de regresión nuevos
- [x] Documentación de correcciones

### Pendiente 🚧
- [ ] Loop adaptativo con generador determinista
- [ ] Modo continuo con checkpoints
- [ ] Walk-forward anidado con aislamiento temporal
- [ ] Comparación con búsqueda aleatoria
- [ ] Pruebas de aceptación del loop
- [ ] Campaña real de demostración (3+ generaciones)
- [ ] Informe final comparativo

---

## 🚀 Próximos Pasos Inmediatos

1. **Decidir prioridad:** ¿Comenzar con el Loop Adaptativo (Fase 1)?
2. **Confirmar alcance:** ¿Incluir todas las secciones o solo las de alta prioridad?
3. **Definir presupuesto:** ¿Cuántas evaluaciones/generaciones para la campaña de demostración?

---

## 📝 Archivos de Referencia

- `EVALUATOR_FIXES_SUMMARY.md`: Detalle de correcciones realizadas
- `PROXIMOS_PASOS_COMPLETOS.md`: Plan completo de implementación
- `RUNBOOK.md`: Guía de uso del sistema actual
- `RESEARCH_RESULTS.md`: Resultados de la campaña spy_daily_v1

---

**¿listo para comenzar con la Fase 1 (Loop Adaptativo)?**