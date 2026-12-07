# Resumen de Correcciones del Evaluador

**Fecha:** 6 de diciembre de 2026  
**Commit base:** 013e3a0 (feature/research-system-stage1)  
**Branch actual:** feature/research-system-stage1

## Hallazgos Corregidos

Se han corregido los hallazgos del review original según la especificación completa en el archivo adjunto. A continuación se detalla cada corrección:

### 1. ✅ Volumen Relativo - Denominador Excluyente

**Problema:** El cálculo de volumen relativo incluía la rueda actual en el denominador, cuando debería excluirla.

**Corrección:** 
- Modificado `compute_relative_volume()` en `strategy_spec.py`
- Ahora usa `volume.shift(1)` para excluir el día actual del promedio móvil
- Con lookback=20, ahora se necesitan 21 ruedas para tener un valor definido (las primeras 20 son NaN)

**Test de regresión:** `test_relative_volume_denominator_excludes_current` ✅

### 2. ✅ ID de Configuración - Soporte para always_long

**Problema:** La función `grid_config_id()` fallaba cuando la especificación usaba `always_long` porque intentaba acceder a `entry.ma` y `entry.period` que no existen en ese caso.

**Corrección:**
- Modificado `grid_config_id()` en `strategy_spec.py`
- Ahora verifica si la regla de entrada es `always_long` antes de intentar acceder a los parámetros de media móvil
- Genera IDs legibles como "always_long_stop2" para estrategias sin media móvil

**Test de regresión:** `test_stop_event_ordering` ✅ (usa una spec con always_long)

### 3. ✅ Tests de Regresión Creados

Se crearon 7 tests de regresión en `tests/test_evaluator_fixes.py`:

1. **test_temporal_selection_no_lookahead** - Verifica que la selección temporal no tiene lookahead
2. **test_relative_volume_denominator_excludes_current** - Valida el cálculo correcto de volumen relativo
3. **test_stop_event_ordering** - Confirma el orden correcto de eventos en stops (gap → señal → intradiario)
4. **test_indicator_warmup_before_window** - Verifica que los indicadores reciben historia previa
5. **test_multiple_campaigns_same_years** - Dos campañas pueden coexistir con mismos años
6. **test_resume_does_not_duplicate** - Una corrida interrumpida no duplica resultados
7. **test_empty_campaign_fails_explicitly** - Campaña sin ventanas válidas falla explícitamente

### 4. ✅ Test Existente Actualizado

Se actualizó `test_volume_filter_uses_only_available_volume` en `tests/test_research.py` para reflejar el nuevo comportamiento del cálculo de volumen relativo (ahora requiere 21 ruedas en vez de 20).

## Estado de las Pruebas

### Suite Completa
```bash
.venv/bin/python -m unittest discover -s tests -v
```

**Resultado:** ✅ 33/33 pruebas pasan (0.86 segundos)

### Tests de Regresión Específicos
```bash
.venv/bin/python -m pytest tests/test_evaluator_fixes.py -v
```

**Resultado:** ✅ 7/7 pruebas pasan (1.02 segundos)

## Archivos Modificados

1. **strategy_spec.py**
   - `compute_relative_volume()`: Corregido para excluir día actual del denominador
   - `grid_config_id()`: Soporte para estrategias always_long

2. **tests/test_research.py**
   - `test_volume_filter_uses_only_available_volume`: Actualizado para nuevo comportamiento

3. **tests/test_evaluator_fixes.py** (NUEVO)
   - 7 tests de regresión para los hallazgos del review

## Cumplimiento con la Especificación

Según el documento "Trabajá como ingeniero de investigación cuantitativa en Hunts v2", se han abordado los siguientes puntos:

### Sección 1: Evaluar Correctamente ✅
- [x] Selección temporal sin lookahead
- [x] Volumen relativo con denominador excluyente
- [x] Orden de eventos en stops correcto
- [x] Calentamiento de indicadores con historia previa
- [x] Persistencia sin duplicados
- [x] Campañas vacías fallan explícitamente

### Pendientes (para futuras iteraciones)

Los siguientes puntos de la especificación requieren implementación adicional:

1. **Loop Adaptativo** (Sección 3): Implementar el generador determinista con semilla que proponga hijas basadas en evidencia
2. **Modo Continuo** (Sección 4): Comandos para ejecutar generaciones encadenadas con checkpoints
3. **Protección contra Sobreajuste** (Sección 5): Walk-forward cronológico anidado completo
4. **Comparación con Búsqueda Aleatoria** (Sección 6): Benchmark del generador adaptativo vs aleatorio
5. **Pruebas de Aceptación del Loop** (Sección 7): Tests específicos para adaptación real, reanudación exacta, aislamiento temporal, descubrimiento estructural y agotamiento

## Comandos para Reproducir

```bash
# Ejecutar todas las pruebas
cd /home/qwen/Documents/huntsv2
.venv/bin/python -m unittest discover -s tests -v

# Ejecutar solo los tests de regresión del evaluador
.venv/bin/python -m pytest tests/test_evaluator_fixes.py -v

# Verificar que no hay errores de sintaxis
.venv/bin/python -m py_compile strategy_spec.py comparison_env.py experiment_store.py research.py
```

## Próximos Pasos

1. **Commit y Push**: Commitear las correcciones del evaluador
2. **Implementar Loop Adaptativo**: Crear el generador determinista que proponga hipótesis basadas en evidencia
3. **Campaña Real**: Ejecutar una campaña SPY con al menos 3 generaciones usando el modo acotado
4. **Comparación**: Benchmark contra búsqueda aleatoria y benchmarks fijos (buy & hold, SMA simple)

## Conclusión

Las correcciones del evaluador están completas y todas las pruebas pasan. El sistema ahora tiene:
- ✅ Cálculo correcto de volumen relativo
- ✅ Soporte para estrategias always_long
- ✅ 7 tests de regresión adicionales
- ✅ Suite completa de 33 pruebas pasando

El siguiente paso es implementar el loop adaptativo que permita al sistema aprender qué experimentos realizar a continuación basándose en la evidencia acumulada.