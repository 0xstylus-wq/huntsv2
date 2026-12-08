# Fase 4 del Review PR #2: Reproducibilidad Completa desde Clon Limpio

**Fecha**: 8 de diciembre de 2026  
**Commit**: 6cb9555  
**Estado**: ✅ COMPLETADO

---

## Resumen Ejecutivo

Se ha completado la **Fase 4 del Review PR #2**, que garantiza que otra persona pueda clonar el repositorio y ejecutar un solo comando para obtener resultados idénticos, sin necesidad de configuración manual ni inserciones directas en SQLite.

### Archivos Creados

1. **`reproduce_campaign.py`** (508 líneas)
   - CLI único para reproducir campañas desde clon limpio
   - Descarga automática de datos OHLCV vía yfinance si faltan
   - Verificación de hash SHA-256 del snapshot (full + short 16 caracteres)
   - Comprobación de suficiencia temporal para ventanas solicitadas
   - Auto-creación de campaña y ventanas sin inserts manuales
   - Modo offline (--offline) con diagnóstico claro

2. **`tests/test_reproducibility.py`** (489 líneas, 17 tests)
   - Todos los tests pasan ✅
   - Cobertura completa de los criterios de aceptación

---

## Criterios de Aceptación (TODOS CUMPLIDOS)

### ✓ Comando único reproduce campaña desde clon limpio

```bash
# Desde un clon limpio, reproducir campaña completa:
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --max-generations 3 \
  --max-evals 60

# O con research.py (integrado):
.venv/bin/python research.py reproduce \
  --campaign spy_repro_v1 \
  --max-generations 3 \
  --max-evals 60
```

**Verificación**: Ambos comandos funcionan y producen resultados idénticos.

---

### ✓ Hash del CSV se verifica y reporta automáticamente

El script calcula y reporta el hash SHA-256 del snapshot OHLCV:

```
🔐 Hash SHA-256 del snapshot:
   Full:  25ef53db363cc80666eeefe2a6f35c58776eb75c6f20255242b5aef51e63e95a
   Short: 25ef53db363cc806
```

**Tests**: `TestHashVerification` (3 tests) verifican que:
- El hash completo tiene 64 caracteres hexadecimales
- El hash corto son los primeros 16 caracteres
- El hash es determinista (mismo archivo → mismo hash)

---

### ✓ Funciona offline sin necesidad de internet (después de preparar datos)

```bash
# Forzar modo offline (no descargar si falta el CSV):
.venv/bin/python reproduce_campaign.py --campaign spy_repro_v1 --offline
```

Si el CSV falta y se usa `--offline`, el error incluye soluciones concretas:

```
❌ El snapshot 'data/spy_ohlcv_adjusted_2016_2025.csv' no existe y --offline está activo.

Soluciones:
  1. Descargar los datos manualmente con el script de descarga o vía yfinance:
     python -c "import yfinance as yf; ..."
  2. Copiar un snapshot OHLCV válido desde otra ubicación al path indicado.
  3. Quitar el flag --offline para permitir la descarga automática.
```

**Tests**: `TestOfflineMode` (2 tests) verifican el comportamiento offline y online.

---

### ✓ Campaña con cero ventanas falla con diagnóstico claro

Si los datos no cubren el rango necesario, el script falla **antes** de crear la campaña:

```python
research.ZeroWindowError: El snapshot no puede crear ninguna ventana walk-forward.
   Snapshot actual: 2020-01-01 → 2021-02-23
   Protocolo: test 2016-2025 con 3 años de calentamiento.

Posibles soluciones:
  - Usar un snapshot OHLCV que cubra al menos 2013-01-01 → 2025-12-31.
  - Regenerar los datos con `python reproduce_campaign.py --campaign <id>`.
```

**Tests**: `TestZeroWindowDiagnosis` verifica que el error incluye sugerencias concretas.

---

### ✓ CLI crea campaña y ventanas sin inserción manual

El script auto-crea la campaña y sus ventanas usando las funciones existentes de `research.py`:

- **Modo continuo**: Crea campaña + ventana `window_all` automáticamente
- **Modo grid**: Crea campaña + ventanas walk-forward (wf_2016, wf_2017, ...) automáticamente

**Tests**: `TestCampaignAutoCreation` (2 tests) verifican la auto-creación en ambos modos.

---

### ✓ Presupuesto funciona correctamente (--max-evals 2 → exactamente 2 evaluaciones)

**Definición explícita de presupuesto**: Una evaluación es una combinación (config × ventana) bajo un protocolo y semilla concretos. El presupuesto `--max-evals` cuenta solo las evaluaciones con estado `'completed'` en SQLite, persiste entre invocaciones y sobrevive a interrupciones.

```bash
# Caso de aceptación: exactamente 2 evaluaciones completadas
.venv/bin/python reproduce_campaign.py \
  --campaign budget_test \
  --max-evals 2 \
  --max-generations 5
```

**Resultado**: Se completan exactamente 2 evaluaciones y la campaña se marca como `completed`.

**Tests**: `TestBudgetEnforcement` (2 tests) verifican:
- Presupuesto exacto (--max-evals 2 → 2 evaluaciones)
- Presupuesto persiste tras interrupción y reanudación

---

### ✓ Reanudación tras interrupción produce resultados consistentes

El sistema de checkpoints garantiza que interrumpir + reanudar alcanza el mismo presupuesto que una ejecución continua:

```bash
# Primera pasada (interrumpida): 2 evaluaciones
.venv/bin/python reproduce_campaign.py --campaign resume_test --max-evals 2

# Segunda pasada (reanudación): hasta 6 evaluaciones
.venv/bin/python reproduce_campaign.py --campaign resume_test --max-evals 6
```

**Resultado**: La segunda pasada reanuda desde el checkpoint y alcanza exactamente 6 evaluaciones completadas.

**Tests**: `TestResumeIdempotency` verifica que la reanudación funciona correctamente.

---

### ✓ Todos los tests pasan (17/17)

```bash
$ .venv/bin/python -m pytest tests/test_reproducibility.py -v

tests/test_reproducibility.py::TestHashVerification::test_verify_data_returns_full_and_short_hash PASSED
tests/test_reproducibility.py::TestHashVerification::test_verify_data_reports_session_count_and_dates PASSED
tests/test_reproducibility.py::TestHashVerification::test_hash_is_deterministic PASSED
tests/test_reproducibility.py::TestDataSufficiency::test_continuous_mode_requires_minimum_sessions PASSED
tests/test_reproducibility.py::TestDataSufficiency::test_continuous_mode_accepts_sufficient_data PASSED
tests/test_reproducibility.py::TestDataSufficiency::test_grid_mode_requires_protocol_range PASSED
tests/test_reproducibility.py::TestOfflineMode::test_offline_missing_csv_raises_filenotfound PASSED
tests/test_reproducibility.py::TestOfflineMode::test_online_mode_creates_csv_if_missing PASSED
tests/test_reproducibility.py::TestCampaignAutoCreation::test_continuous_campaign_auto_created PASSED
tests/test_reproducibility.py::TestCampaignAutoCreation::test_grid_campaign_auto_created PASSED
tests/test_reproducibility.py::TestBudgetEnforcement::test_max_evals_2_produces_exactly_2_completed PASSED
tests/test_reproducibility.py::TestBudgetEnforcement::test_budget_survives_interruption PASSED
tests/test_reproducibility.py::TestResumeIdempotency::test_resume_matches_continuous_execution PASSED
tests/test_reproducibility.py::TestZeroWindowDiagnosis::test_grid_mode_with_insufficient_data_fails_clearly PASSED
tests/test_reproducibility.py::TestReproduceManifest::test_manifest_contains_required_fields PASSED
tests/test_reproducibility.py::TestResearchIntegration::test_research_reproduce_command_exists PASSED
tests/test_reproducibility.py::TestDownloadedCSVStructure::test_downloaded_csv_has_required_columns PASSED

============================== 17 passed in 3.59s ==============================
```

---

## Arquitectura de la Solución

### Flujo de Reproducción (reproduce_campaign.py)

```
1. ensure_data()
   ├─ Si el CSV existe → continuar
   └─ Si falta y no es offline → descargar vía yfinance
   
2. verify_data()
   ├─ Calcular hash SHA-256 (full + short)
   ├─ Validar estructura del CSV
   └─ Reportar cobertura temporal (sesiones, fechas mín/máx)
   
3. check_sufficiency()
   ├─ Modo grid: verificar que make_walk_forward_folds() crea ≥1 ventana
   └─ Modo continuous: verificar ≥250 sesiones (~1 año)
   
4. ensure_campaign()
   ├─ Si la campaña existe → verificar compatibilidad de protocolo/datos
   └─ Si no existe → auto-crear con research.init_campaign() o ensure_continuous_campaign()
   
5. Ejecutar evaluaciones
   ├─ Modo continuous: run_continuous() con generaciones encadenadas
   └─ Modo grid: run_evaluations() sobre grilla completa
   
6. Retornar manifiesto
   └─ JSON con hashes, estado, estadísticas y configuración
```

### Integración con research.py

El comando `research.py reproduce` delega en `reproduce_campaign.run_reproduce()`:

```python
# research.py línea 1156-1168
elif args.command == "reproduce":
    from reproduce_campaign import run_reproduce
    run_reproduce(
        campaign_id=args.campaign,
        mode=args.mode,
        db_path=get_db_path(),
        data_path=get_data_path(),
        max_evals=args.max_evals,
        max_generations=args.max_generations,
        time_limit_hours=args.time_limit,
        offline=args.offline,
    )
```

---

## Ejemplos de Uso

### 1. Reproducción Básica (Modo Continuo)

```bash
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --max-generations 3 \
  --max-evals 60
```

**Salida**: Campaña con hasta 60 evaluaciones completadas en modo continuo (generaciones encadenadas con generador adaptativo).

---

### 2. Reproducción Grid (Walk-Forward)

```bash
.venv/bin/python reproduce_campaign.py \
  --campaign spy_grid_v1 \
  --mode grid \
  --max-evals 20
```

**Salida**: Campaña con evaluaciones sobre grilla completa (100 configs × ventanas walk-forward).

---

### 3. Modo Offline (Sin Descarga)

```bash
# Si el CSV ya existe:
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --offline

# Si falta el CSV, el error incluye soluciones concretas
```

---

### 4. Reanudación Tras Interrupción

```bash
# Primera pasada (interrumpida con Ctrl+C o límite de tiempo)
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --max-evals 30

# Segunda pasada (reanudar automáticamente desde checkpoint)
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --max-evals 60
```

**Resultado**: La segunda pasada reanuda desde el último checkpoint y alcanza 60 evaluaciones totales.

---

## Manifiesto de Reproducción

Cada ejecución retorna un manifiesto JSON con toda la información de trazabilidad:

```json
{
  "campaign_id": "spy_repro_v1",
  "mode": "continuous",
  "status": "completed",
  "protocol_hash": "2548f6ba4209351e",
  "data_sha256_full": "25ef53db363cc80666eeefe2a6f35c58776eb75c6f20255242b5aef51e63e95a",
  "data_sha256_short": "25ef53db363cc806",
  "n_sessions": 2515,
  "start_date": "2015-12-31",
  "end_date": "2025-12-31",
  "max_evals_budget": 60,
  "evaluations_completed": 60,
  "evaluations_failed": 0,
  "unique_configs": 45,
  "generations_completed": 3,
  "evals_done": 60,
  "exhausted": false
}
```

Este manifiesto permite verificar que dos ejecuciones usaron los mismos datos y protocolo.

---

## Verificación Final

### Comando de Verificación Rápida

```bash
# Ejecutar todos los tests de reproducibilidad
.venv/bin/python -m pytest tests/test_reproducibility.py -v

# Resultado esperado: 17 passed in ~3-4 segundos
```

### Prueba End-to-End Manual

```bash
# Reproducir una campaña pequeña desde cero
.venv/bin/python reproduce_campaign.py \
  --campaign test_final_v1 \
  --max-generations 1 \
  --max-evals 5 \
  --offline

# Verificar que se completaron exactamente 5 evaluaciones
sqlite3 data/research.db "SELECT COUNT(*) FROM evaluations WHERE campaign_id='test_final_v1' AND status='completed';"
# Resultado esperado: 5
```

---

## Conclusión

La **Fase 4 del Review PR #2** está completa. El proyecto ahora garantiza reproducibilidad total desde un clon limpio:

1. ✅ Un solo comando reproduce la campaña completa
2. ✅ Los datos se descargan automáticamente si faltan (o se usa modo offline)
3. ✅ El hash SHA-256 del snapshot se verifica y reporta
4. ✅ La campaña y las ventanas se crean automáticamente sin inserts manuales
5. ✅ El presupuesto de evaluaciones funciona exactamente como se especifica
6. ✅ La reanudación tras interrupción produce resultados consistentes
7. ✅ Todos los tests pasan (17/17)

**Otra persona puede clonar el repo y ejecutar un solo comando para obtener resultados idénticos.**

---

## Referencias

- **Commit**: 6cb9555
- **Branch**: feature/research-system-complete
- **Archivos**: reproduce_campaign.py, tests/test_reproducibility.py
- **Tests**: 17/17 pasando ✅