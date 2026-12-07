# Hunts v2 · Runbook del sistema de descubrimiento experimental

**Versión:** 2.0 (actualizada tras Fases 1-3: loop adaptativo, modo continuo con checkpoints y agotamiento, walk-forward anidado)
**Última verificación:** 2026-12-06 · todas las cifras de este documento fueron ejecutadas y reproducidas en este repositorio.

> Este runbook documenta **solo lo que está implementado y verificado**. Las secciones
> «Limitaciones conocidas» al final listan los defectos confirmados que existen hoy; leerlas
> antes de operar el sistema.

---

## 1. Requisitos previos

```bash
# Crear entorno virtual (Python 3.14+)
python3.14 -m venv .venv
source .venv/bin/activate

# Instalar dependencias
pip install -r requirements-research.txt
```

Dependencias efectivas: `numpy>=2.0`, `pandas>=2.0` (y `yfinance` solo si se regeneran datos).
No hace falta scipy ni sklearn para nada del sistema descrito aquí.

Verificación rápida del entorno:

```bash
./.venv/bin/python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
```

---

## 2. Ejecución completa (primera vez)

Ruta recomendada para una campaña de grilla clásica (100 configs × 10 ventanas):

```bash
# 1. Verificar que las pruebas pasan
./.venv/bin/python -m pytest tests/ -q          # 126 tests: 125 pasan, 1 falla (ver §9)

# 2. Inicializar campaña y ejecutar primer lote (50 evaluaciones)
./.venv/bin/python research.py run --campaign spy_daily_v1 --max-evals 50

# 3. Reanudar y completar la grilla (950 evaluaciones restantes, ~45 s)
./.venv/bin/python research.py resume --campaign spy_daily_v1 --max-evals 950

# 4. Generar reporte final
./.venv/bin/python research.py report --campaign spy_daily_v1 \
    --output data/spy_daily_v1_report_final.json

# 5. Selección walk-forward (2019-2025)
./.venv/bin/python research.py walkforward --campaign spy_daily_v1 \
    --output data/spy_daily_v1_walkforward.json
```

**Rendimiento medido:** ~46 ms por evaluación de ventana anual (1 año de datos);
~475 ms por evaluación del modo continuo (ventana completa 2016-2025).
Una campaña de grilla completa (1000 evaluaciones) tarda **< 1 minuto**.

---

## 3. Comandos disponibles (`research.py`)

```
usage: research.py [-h] {run,resume,report,walkforward,continuous} ...
```

### 3.1 `run` — inicializa y ejecuta una campaña de grilla

```bash
./.venv/bin/python research.py run --campaign <nombre> [--max-evals N]
```

| Parámetro | Default | Descripción |
|---|---|---|
| `--campaign` | (requerido) | ID de la campaña |
| `--max-evals` | 20 | Máximo de evaluaciones a ejecutar en esta invocación |

- Si la campaña **no existe**, la inicializa: genera las 100 configs de la grilla, crea las
  10 ventanas walk-forward (`wf_2016` … `wf_2025`) y registra 1000 evaluaciones pendientes.
- Si ya existe, avisa «ya existe, reanudando…» y ejecuta evaluaciones pendientes.
- Guarda estado en `data/research.db`.

### 3.2 `resume` — reanuda una campaña de grilla interrumpida

```bash
./.venv/bin/python research.py resume --campaign <nombre> [--max-evals N]
```

Procesa **solo evaluaciones con status `pending`** (las de la grilla). Si no queda ninguna,
imprime «Espacio agotado: no hay evaluaciones pendientes» y marca la campaña como `exhausted`.

> ⚠️ **`resume` NO reanuda el modo continuo.** Para continuar una búsqueda adaptativa
> interrumpida se vuelve a lanzar `continuous` (recupera el checkpoint automáticamente, §4).

### 3.3 `report` — reporte de campaña

```bash
./.venv/bin/python research.py report --campaign <nombre> [--output archivo.json]
```

Imprime estado, estadísticas (totales/completadas/fallidas/pendientes/configs únicas),
ranking exploratorio top-10 por mediana de retorno y las primeras 10 evaluaciones fallidas.
Con `--output` guarda el JSON completo (incluye top-20 del ranking).

### 3.4 `walkforward` — selección walk-forward año por año

```bash
./.venv/bin/python research.py walkforward --campaign <nombre> [--output archivo.json]
```

Para cada año de test 2019-2025: ordena las configs por **exceso de retorno neto**
(retorno del año − mediana de los 3 años previos), desempata por menor drawdown, y reporta
retorno de test, exceso y drawdown máximo.

> ⚠️ Este comando **solo funciona con campañas de grilla** (ventanas `wf_YYYY`).
> Con ventanas `window_all` (modo continuo) falla con
> `ValueError: invalid literal for int() with base 10: 'all'`. Ver §9.

### 3.5 `continuous` — generaciones encadenadas con generador adaptativo **(NUEVO)**

```bash
./.venv/bin/python research.py continuous --campaign <nombre> \
    [--max-generations N] [--max-evals N] [--time-limit HORAS]
```

| Parámetro | Default | Descripción |
|---|---|---|
| `--campaign` | (requerido) | ID de la campaña **debe existir ya** y tener ventana `window_all` |
| `--max-generations` | 5 | Máximo de generaciones a ejecutar |
| `--max-evals` | 100 | Presupuesto de evaluaciones (**ver §9: el límite no se aplica correctamente**) |
| `--time-limit` | 2.0 | Límite de tiempo en horas (se comprueba entre generaciones) |

Flujo por generación:

1. Verifica agotamiento del espacio (estado persistido en SQLite). Si está agotado, sale limpio.
2. Genera un lote de hasta 20 propuestas con `AdaptiveGenerator` (explotación / ablación / exploración).
3. Evalúa cada propuesta sobre la ventana `window_all` y guarda config + evaluación.
4. Cada 3 generaciones guarda un checkpoint (§5).

Al terminar marca la campaña como `completed`, o deja el estado `exhausted` si el espacio se agotó.

**Setup obligatorio antes de usar `continuous`** (ver §9 para el porqué):

```bash
./.venv/bin/python - <<'EOF'
from experiment_store import ExperimentStore, Campaign, Window
store = ExperimentStore("data/research.db")
store.create_campaign(Campaign(
    campaign_id="mi_busqueda", name="Búsqueda adaptativa",
    created_at=__import__("time").time(),
    protocol_hash="v1", data_hash="v1", code_version="v1", status="active"))
store.save_window(Window(
    window_id="window_all", campaign_id="mi_busqueda",
    start_date="2016-01-01", end_date="2025-12-31", created_at=__import__("time").time()))
EOF

./.venv/bin/python research.py continuous --campaign mi_busqueda --max-generations 5
```

---

## 4. Generador adaptativo (`adaptive_generator.py`)

Generador **determinista** (semilla fija, default 42) que propone configs hijas basadas en la
evidencia acumulada. Cada propuesta lleva hipótesis, criterio de refutación, cambio único y
evidencia previa del padre.

Distribución objetivo del lote: ~10 explotación (mutar parámetros de padres exitosos),
~5 ablación (quitar componente para medir su aporte), ~5 exploración (configs nuevas del vocabulario).
En la práctica el mecanismo que produce propuestas primero gana; con padres disponibles dominan
mutaciones y ablaciones.

CLI de prueba del generador (sin ejecutar evaluaciones):

```bash
./.venv/bin/python adaptive_generator.py --campaign <nombre> --generation 0 --batch-size 5
```

Operadores de mutación implementados: período de media móvil (10-300), umbral de volumen
relativo (1.0-3.0) y fracción de stop (0.5%-10%). Ablaciones: quitar filtro de volumen,
quitar stop loss.

---

## 5. Checkpoints automáticos **(NUEVO)**

Cada **3 generaciones** el modo continuo persiste en la tabla `generation_checkpoints`:

- semilla usada en la generación,
- **estado completo del RNG** (`rng.bit_generator.state`, serializado a JSON),
- las propuestas generadas (con hipótesis y evidencia previa),
- snapshot de métricas agregadas.

```sql
CREATE TABLE generation_checkpoints (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL,
    generation INTEGER NOT NULL,      -- generación completada (0-based)
    seed INTEGER NOT NULL,
    rng_state_json TEXT NOT NULL,     -- estado del RNG para reproducibilidad exacta
    proposals_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(campaign_id, generation)
);
```

### Reanudación exacta (verificada)

Relanzar el mismo comando `continuous` detecta el último checkpoint, restaura el RNG y continúa
en la generación siguiente. **Verificado end-to-end:** ejecutar 6 generaciones en un proceso
produce exactamente las mismas 100 evaluaciones (mismos config_hash y resultados) que
ejecutar 3 + reanudar hasta 6. La reproducibilidad es exacta.

```bash
# Interrumpido (Ctrl-C o límite de tiempo): simplemente relanzar
./.venv/bin/python research.py continuous --campaign mi_busqueda --max-generations 10
# => "📂 Checkpoint encontrado en generación N / Reanudando desde la generación N+1"
```

Inspección manual:

```bash
sqlite3 data/research.db \
  "SELECT campaign_id, generation, seed, json_array_length(proposals_json) AS n_proposals
   FROM generation_checkpoints ORDER BY generation;"
```

API Python: `ExperimentStore.save_checkpoint / load_checkpoint / get_latest_checkpoint /
get_all_checkpoints`; en el generador: `save_generation_state`, `load_generation_state`,
`restore_rng_state`, `get_last_generation_with_checkpoint`.

### Comparación con búsqueda aleatoria (baseline)

El generador adaptativo se compara contra una búsqueda aleatoria informada sobre el mismo
vocabulario (la grilla de 100 configs), seleccionando en un bloque de desarrollo y evaluando
fuera de él. Procedimiento verificado manualmente (todavía no existe `benchmark_comparison.py`;
ver INFORME_EJECUTIVO_FINAL §4):

```python
import numpy as np
from strategy_spec import generate_grid, canonical_spec_id
from walk_forward_nested import nested_walk_forward, run_spec
from comparison_env import load_and_validate

data = load_and_validate("data/spy_ohlcv_adjusted_2016_2025.csv", keep_volume=True)
folds = nested_walk_forward(data, first_test_year=2019, end_year=2025, train_years=3)
grid = generate_grid()

rng = np.random.default_rng(7)          # cambiar la semilla para replicar variabilidad
for fold in folds:
    dev, test = fold.development_frame(), fold.test
    idxs = rng.choice(len(grid), size=20, replace=False)   # best-of-20 aleatorio
    best = max((run_spec(grid[i], dev) for i in idxs),
               key=lambda r: r["metrics"]["total_return_pct"])
    print(fold.year, run_spec(best["spec"], test)["metrics"]["total_return_pct"])
```

Resultado medido (5 semillas {1,7,11,23,42}, media 2019-2025): aleatorio **+8.65% ± 1.98** vs
adaptativo **+7.93% ± 2.14**; diferencia no significativa (Welch t = −0.50, p > 0.05).
Detalle completo en `INFORME_EJECUTIVO_FINAL.md` §2.5 y §6.

---

## 6. Detección de agotamiento del espacio de búsqueda **(NUEVO)**

El sistema deja de gastar evaluaciones cuando el espacio se exhausta. El estado se **persiste**
en `campaigns.status = 'exhausted'` junto con `exhausted_at` y `exhaustion_reason`.

Se dispara cuando:

1. El vocabulario base (las 100 configs de la grilla) está completamente evaluado, o
2. Tras ≥ 50 intentos fallidos consecutivos no se produce ninguna propuesta nueva válida
   (umbral configurable vía `AdaptiveGenerator(max_failed_attempts=...)`).

Comportamiento verificado:

- `propose_batch` devuelve `[]` y marca la campaña como agotada con motivo legible.
- El modo continuo **sale limpiamente sin ejecutar nada más** (comprobado: 0 evaluaciones nuevas).
- Lanzar `continuous` sobre una campaña ya agotada imprime «⚠️ CAMPAÑA AGOTADA» y retorna de inmediato.
- `mark_exhausted` es idempotente: conserva el **primer** motivo registrado.

Inspección y reactivación:

```bash
# Ver diagnóstico persistido
sqlite3 data/research.db \
  "SELECT campaign_id, status, exhausted_at, exhaustion_reason FROM campaigns;"
```

```python
from experiment_store import ExperimentStore
store = ExperimentStore("data/research.db")
info = store.get_exhaustion_info("mi_busqueda")   # {'exhausted', 'status', 'exhausted_at', 'reason'}
store.clear_exhaustion("mi_busqueda")             # reactiva (status -> active, borra diagnóstico)
```

Ejemplo real verificado (vocabulario diminuto de 5 configs ya evaluadas):

```
🛑 Espacio de búsqueda AGOTADO
   Motivo: Vocabulario base completamente evaluado tras 5 intentos (5/5 configs)
   Se deja de gastar evaluaciones y se sale limpiamente.
```

---

## 7. Walk-forward anidado con aislamiento temporal **(NUEVO, Fase 3)**

Módulo `walk_forward_nested.py`. A diferencia del walk-forward de `research.py` (que separa
train/test por fecha pero deja que el generador lea el store completo), aquí **toda** la
información disponible para el año Y es estrictamente anterior a Y:

1. `nested_walk_forward(data, first_test_year, end_year, train_years)` produce folds con corte
   temporal exclusivo (1 de enero de Y).
2. `TemporalExperimentStore` envuelve el store real y **rechaza cualquier lectura** con fecha
   ≥ al corte activo; los intentos quedan registrados en `.violations` para auditoría.
3. `TimeIsolatedGenerator` expone al generador solo esa vista filtrada.

Validación prospectiva por año (orden garantizado): pre-registro de benchmark + métrica principal
→ selección y **congelado** del finalista con memoria < Y → prueba real sobre el año Y.

CLI de verificación de folds:

```bash
./.venv/bin/python walk_forward_nested.py
# Muestra train/test/sesiones por año y confirma "✅ Aislamiento temporal verificado en todos los folds."
```

Uso programático:

```python
from comparison_env import load_and_validate
from walk_forward_nested import run_nested_campaign

data = load_and_validate("data/spy_ohlcv_adjusted_2016_2025.csv", keep_volume=True)
result = run_nested_campaign(data, campaign_id="spy_nested_v1",
                             first_test_year=2019, end_year=2025, train_years=3)
print(result.summary())   # mean_alpha_pct, positive_alpha_years, temporal_violations, ...
```

**Resultado medido (ejecutado 2026-12-06):** 7 folds, `temporal_violations = 0`,
alpha medio −9.40 pp vs buy & hold, 2/7 años con alpha positivo. Duración ~18 s.

> ⚠️ **Defecto #6 (ver §9):** el generador interno de `TimeIsolatedGenerator` se construye sobre
> el store raw, así que la selección de padres no está filtrada por fecha. Con store fresco el
> efecto es nulo (solo exploración), pero no reutilice un store persistido entre años hasta corregirlo.

Tests: `./.venv/bin/python -m pytest tests/test_walk_forward_nested.py -q` → 40 pasan.

---

## 8. Estructura de datos

### Snapshot OHLCV con volumen (entrada principal)

```
data/spy_ohlcv_adjusted_2016_2025.csv
```

- Rango: 2015-12-31 → 2025-12-31 (2515 sesiones)
- Columnas: `Date, Open, High, Low, Close, Volume`
- Ajustes: OHLC escalado por factor de ajuste diario (dividendos); Volume sin ajustar
- SHA-256 (16 primeros): `25ef53db363cc806`

### Snapshot alternativo (sin volumen)

```
data/spy_2011_2025-12-31.csv      # 3772 sesiones, 2011-01-03 → 2025-12-31, SHA16 b12bb112defee40c
```

Solo OHLC (sin `Volume`). Sirve para `walk_forward_nested.py` con configs sin filtro de volumen;
las specs con `relative_volume` fallan explícitamente sobre este archivo.

### Base de datos SQLite

```
data/research.db
```

Tablas: `campaigns` (metadatos + agotamiento), `configs` (specs canónicas + genealogía
`parent_hash`/`mutation_operator`), `windows`, `evaluations` (clave única
campaign+config+window+protocol+seed), `prospective_opens`, `generation_checkpoints`.

Migración automática: al abrir una BD antigua se añaden las columnas de agotamiento con
`ALTER TABLE` si faltan (`experiment_store._migrate_campaigns`).

---

## 9. Limitaciones conocidas (defectos confirmados)

Estos defectos fueron **reproducidos** durante la verificación de esta documentación.
No son hipótesis: cada uno tiene comando de reproducción.

| # | Defecto | Impacto | Reproducción |
|---|---|---|---|
| 1 | **`entry_filter` es un no-op.** En `strategy_spec.run_spec_on_data` (y en `walk_forward_nested.run_spec`) la rama final devuelve `LONG if entry_sig.iloc[i] else CASH`, ignorando el filtro. | Las 50 configs con `relative_volume` de la grilla producen resultados **idénticos** a su gemelo sin filtro. La conclusión «el filtro de volumen no aporta valor» de `RESEARCH_RESULTS.md` es inválida: el filtro nunca se aplicó. Con el filtro aplicado correctamente, `ema_200+vol20` pasa de +111% (80 trades) a −25% (440 trades). | Comparar resultados con/sin `entry_filter` sobre la campaña completa: 50/50 idénticos. |
| 2 | **Presupuesto `--max-evals` no se aplica en `continuous`.** `evals_done` nunca se incrementa en modo continuo, así que el check exterior nunca dispara. | Pedir `--max-evals 30` ejecutó **105** evaluaciones. | `research.py continuous --campaign X --max-generations 9 --max-evals 30` → contar filas en `evaluations`. |
| 3 | **`continuous` exige ventana `window_all` pre-creada.** Hardcodea `window_id="window_all"` sin crearla ni verificar la campaña. | Sobre una campaña de grilla o inexistente: `FOREIGN KEY constraint failed` en cada evaluación, o crash al guardar checkpoint. | `research.py continuous --campaign <grilla>` → errores FK masivos. |
| 4 | **`walkforward` falla con ventanas no `wf_YYYY`.** `int(window_id.split("_")[1])` revienta con `window_all`. | Imposible usar walk-forward sobre campañas continuas. | Campaña con `window_all` + `research.py walkforward` → `ValueError`. |
| 5 | **Test roto:** `tests/test_exhaustion.py::test_continuous_mode_exits_without_spending` crea la campaña en un BD distinto (`test_no_spend.db`) mientras `continuous` abre `data/research.db`. | 1 de 126 tests falla; enmascara el defecto #3. | `pytest tests/test_exhaustion.py -q` → 1 failed, 13 passed. |
| 6 | **`TimeIsolatedGenerator` no aplica el aislamiento al generador.** `_ensure_generator` construye el `AdaptiveGenerator` sobre el store **inner (raw)**, así que la selección de padres y la evidencia previa leen datos sin filtrar por fecha. El filtro temporal solo protege las lecturas hechas a través del wrapper. | Fuga temporal latente: si el store contiene configs evaluadas con resultados (campaña persistida reutilizada entre años), el generador puede mutar configs que "parecieron buenas" por datos ≥ corte. El test de aceptación `test_generator_only_sees_memory_before_cutoff` lo detecta. En `run_nested_campaign` con store fresco el efecto es nulo (las memorias no traen `result_json`, así que solo hay exploración), pero el defecto es real para cualquier uso con historial. | Ver §9 (detalle del defecto #6) y `tests/test_acceptance_loop.py::TestTemporalIsolationAcceptance`. |

**Mitigaciones prácticas hoy:**

- Para usar `continuous`: crear campaña + ventana `window_all` manualmente (§3.5) y fijar
  `--max-generations` como único límite real de trabajo (el presupuesto está roto).
- No conclusions sobre el filtro de volumen hasta corregir el defecto #1.
- El test fallido es known-issue; no bloquea el resto del sistema (125/126 pasan).


### 9.6 Detalle del defecto #6 (`TimeIsolatedGenerator`)

`walk_forward_nested.TimeIsolatedGenerator._ensure_generator` hace:

```python
inner = getattr(self.store, "inner", self.store)
self._generator = AdaptiveGenerator(inner, seed=self.seed)   # <- store RAW, sin filtro
```

y `propose_batch` solo fija la campaña en el wrapper temporal; el generador interno sigue leyendo
`self.store` (el raw). Consecuencia: padres y evidencia previa pueden provenir de evaluaciones con
fecha ≥ corte. Mitigación mientras se corrige: no reutilice un store persistido entre años del
walk-forward anidado, o envuelva el generador de forma que su atributo `.store` sea el wrapper
(`TemporalExperimentStore`) en lugar del inner.

---

## 10. Pruebas de aceptación

```bash
# Suite completa (recomendado)
./.venv/bin/python -m pytest tests/ -q
# Esperado: 125 passed, 1 failed (test roto documentado en §9.5), ~80 s

# Por módulo
./.venv/bin/python -m pytest tests/test_research.py -q              # 17 pasan
./.venv/bin/python -m pytest tests/test_adaptive_generator.py -q    # 13 pasan
./.venv/bin/python -m pytest tests/test_checkpoints.py -q           # 9 pasan
./.venv/bin/python -m pytest tests/test_exhaustion.py -q            # 13 pasan, 1 falla (§9.5)
./.venv/bin/python -m pytest tests/test_walk_forward_nested.py -q   # 40 pasan
./.venv/bin/python -m pytest tests/test_evaluator_fixes.py -q       # 7 pasan (pytest-only)
./.venv/bin/python -m pytest tests/test_acceptance_loop.py -q       # 10 pasan (Fase 5)
./.venv/bin/python -m unittest discover -s tests                    # solo unittest: 119 tests, 1 error (mismo test roto)
```

Categorías cubiertas: paridad con motor original, ejecución de stops (gap/intradiario),
sin lookahead, persistencia y reanudación, validación de specs, checkpoints + reproducibilidad,
agotamiento del espacio, aislamiento temporal del walk-forward anidado.

---

## 11. Solución de problemas

### La campaña ya existe pero quiero reiniciarla

```bash
rm data/research.db
./.venv/bin/python research.py run --campaign spy_daily_v1 --max-evals 50
```

(Perderá configs, evaluaciones y checkpoints. Para borrar solo una campaña:
`DELETE FROM campaigns WHERE campaign_id='...';` y sus filas dependientes.)

### Quiero cambiar el protocolo (costos, sizing, fechas)

Editar la constante `PROTOCOL` en `research.py`:

```python
PROTOCOL = {
    "initial_capital": 10_000.0,
    "entry_fraction": 0.95,
    "cost_bps": 10.0,
    "slippage_bps": 0.0,
    "first_test_year": 2016,
    "end_year": 2025,
    "train_years": 3,
}
```

Luego eliminar `data/research.db` y reinicializar la campaña (el `protocol_hash` cambia).

### El filtro de volumen no está funcionando

**No es un problema de configuración: es el defecto #1 (§9).** Verificado que las 50 configs
con filtro dan resultados idénticos a sus gemelos sin filtro. Hasta corregir
`run_spec_on_data`, cualquier experimento con `entry_filter` es decorativo.

### «FOREIGN KEY constraint failed» al usar `continuous`

Falta la ventana `window_all` (defecto #3). Crear campaña + ventana como en §3.5, o añadir:

```python
store.save_window(Window(window_id="window_all", campaign_id="<id>",
                         start_date="2016-01-01", end_date="2025-12-31", created_at=time.time()))
```

### «invalid literal for int() with base 10: 'all'» al usar `walkforward`

El comando solo soporta ventanas `wf_YYYY`. Use campañas de grilla para `walkforward`, o el
módulo `walk_forward_nested.py` para análisis anidado (§7).

### El modo continuo se detuvo antes de las generaciones esperadas

Causas posibles: límite de tiempo alcanzado (relanzar; continúa desde checkpoint), espacio
agotado (ver §6) o Ctrl-C. En los tres casos, relanzar `continuous` reanuda limpiamente.

---

## 12. Referencias cruzadas

- `TUTORIAL.md` — guía paso a paso para usuario nuevo (desde datos hasta informe).
- `INFORME_EJECUTIVO_FINAL.md` — conclusiones verificadas, comparativa de buscadores y recomendaciones.
- `CHECKPOINT_SYSTEM.md` — detalle de la implementación de checkpoints.
- `RESEARCH_RESULTS.md` — resultados de la campaña `spy_daily_v1` (**ojo**: su afirmación sobre el
  filtro de volumen está afectada por el defecto #1).
- `ARCHITECTURE.md` — arquitectura general del proyecto Hunts.
