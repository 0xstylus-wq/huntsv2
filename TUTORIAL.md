# Tutorial: Sistema de Investigación Cuantitativa Hunts v2

**Objetivo:** llevar a un usuario nuevo, desde cero (sin conocer el proyecto), hasta ejecutar una
campaña completa, interpretar sus resultados y tomar decisiones basadas en evidencia.

**Tiempo estimado:** 30-45 minutos siguiendo todos los pasos (la parte computacional pesada son
~2 minutos en total).

**Convención:** todos los comandos se ejecutan desde la raíz del repositorio
(`/home/qwen/Documents/huntsv2`) con el entorno virtual activado:

```bash
cd /home/qwen/Documents/huntsv2
source .venv/bin/activate
```

Si aún no existe el entorno:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements-research.txt
```

---

## Paso 0 · Verificar que el sistema funciona

Antes de tocar nada, confirme que las pruebas pasan y los datos están en su sitio:

```bash
# Suite completa (esperado: 125 passed, 1 failed conocido — ver RUNBOOK §9, defecto #5)
python -m pytest tests/ -q

# Datos presentes
ls -la data/spy_ohlcv_adjusted_2016_2025.csv
head -1 data/spy_ohlcv_adjusted_2016_2025.csv
# Debe mostrar: Date,Open,High,Low,Close,Volume
```

Salida esperada de las pruebas:

```
125 passed, 1 failed in ~60s
```

El único test que falla (`test_continuous_mode_exits_without_spending`) es un defecto conocido
del propio test (crea la campaña en una base de datos distinta a la que abre el comando);
no indica que el sistema esté roto. Detalle en `RUNBOOK.md` §9. La suite incluye además los
10 tests de aceptación del bucle adaptativo (`tests/test_acceptance_loop.py`, Fase 5), todos
en verde.

---

## Paso 1 · Preparar los datos

### 1.1 Origen y verificación del snapshot

El sistema trabaja sobre un snapshot OHLCV **ya descargado y verificado**:

```
data/spy_ohlcv_adjusted_2016_2025.csv
```

| Propiedad | Valor |
|---|---|
| Rango | 2015-12-31 → 2025-12-31 |
| Sesiones | 2515 |
| Columnas | Date, Open, High, Low, Close, Volume |
| Ajustes | OHLC escalado por factor de ajuste diario (dividendos); Volume sin ajustar |
| SHA-256 (16 primeros) | `25ef53db363cc806` |

Verifique la integridad del archivo con el hash registrado:

```bash
python - <<'EOF'
import hashlib
h = hashlib.sha256(open("data/spy_ohlcv_adjusted_2016_2025.csv","rb").read()).hexdigest()
print("SHA-256:", h[:16], "(esperado: 25ef53db363cc806)")
EOF
```

Si el hash no coincide, el archivo fue modificado: **no ejecute campañas** hasta restaurar el
snapshot original (las campañas registran el hash de los datos y mezclar snapshots invalida
la comparabilidad).

### 1.2 Validación estructural (la hace el motor automáticamente)

`comparison_env.load_and_validate` rechaza el CSV si: faltan columnas OHLC, hay fechas
duplicadas o desordenadas, hay NaN, precios no positivos, `High < Low`, o cierres fuera del
rango de la vela. Puede probarlo usted mismo:

```bash
python - <<'EOF'
from comparison_env import load_and_validate
df = load_and_validate("data/spy_ohlcv_adjusted_2016_2025.csv", keep_volume=True)
print(f"OK: {len(df)} sesiones, {df.index.min().date()} → {df.index.max().date()}")
EOF
# Salida esperada: OK: 2515 sesiones, 2015-12-31 → 2025-12-31
```

### 1.3 ¿Necesito regenerar los datos?

Solo si quiere ampliar el rango temporal. El script de descarga no forma parte del pipeline
verificado; si lo hace, registre el nuevo SHA-256 y trate la campaña como nueva (los hashes de
datos distintos implican experimentos incomparables).

---

## Paso 2 · Ejecutar una campaña corta de grilla

Una «campaña» = un conjunto de evaluaciones bajo un protocolo fijo. Una **evaluación** =
una configuración de estrategia en una ventana temporal. La grilla por defecto son
100 configs × 10 ventanas anuales (2016-2025) = 1000 evaluaciones.

### 2.1 Primer lote (50 evaluaciones, ~3 segundos)

```bash
python research.py run --campaign tutorial_v1 --max-evals 50
```

Salida esperada:

```
✅ Campaña 'tutorial_v1' inicializada:
   - 100 configuraciones
   - 10 ventanas walk-forward
   - 1000 evaluaciones pendientes
🔄 Ejecutando 50 evaluaciones (máximo 50)...
   ... 10/50 completadas
   ... 20/50 completadas
   ...
✅ Ejecutadas 50 evaluaciones
```

### 2.2 Completar la grilla (~45 segundos más)

```bash
python research.py resume --campaign tutorial_v1 --max-evals 950
```

Cada evaluación tarda ~46 ms (una ventana anual sobre SPY). El estado vive en `data/research.db`:
si el proceso se corta, `resume` continúa desde donde quedó.

### 2.3 ¿Qué se está midiendo exactamente?

El protocolo fijo (`PROTOCOL` en `research.py`) es: capital inicial 10 000 USD, entrada con 95%
del efectivo, costo 10 bps por lado, deslizamiento 0. La señal se calcula con la última vela
cerrada y **se ejecuta en la apertura del día siguiente** (sin lookahead). Al final de cada
ventana toda posición se liquida al cierre con costo, para que las curvas sean comparables.

---

## Paso 3 · Interpretar resultados

### 3.1 Reporte de campaña

```bash
python research.py report --campaign tutorial_v1
```

Salida real (campaña `spy_daily_v1`, idéntica en estructura):

```
========================================================================
  REPORTE DE CAMPAÑA: spy_daily_v1
========================================================================

📊 Estado: active

📈 Estadísticas:
   Total evaluaciones: 1000
   Completadas:        1000
   Fallidas:           0
   Pendientes:         0
   Configs únicas:     100

🏆 Ranking exploratorio (top 10 por mediana de retorno):
    1. ema_200                        mediana= +17.98% media= +12.64% maxDD= 21.64%
    2. ema_200_vol20                  mediana= +17.98% media= +12.64% maxDD= 21.64%
    3. ema_200_stop3                  mediana= +17.75% media= +12.68% maxDD= 19.87%
    ...
```

### 3.2 Cómo leer cada métrica

| Métrica | Significado | Cómo interpretarla |
|---|---|---|
| `mediana` de retorno | Mediana del retorno neto a lo largo de las 10 ventanas anuales | Robusta ante años atípicos; es el criterio principal del ranking exploratorio |
| `media` de retorno | Media aritmética de los retornos por ventana | Sensible a outliers; úsela junto a la mediana |
| `maxDD` | **Peor** drawdown máximo observado entre todas las ventanas | Riesgo de cola: el peor agujero que la estrategia sufrió en algún año |
| `n_trades` | Operaciones ejecutadas | Muchas operaciones = más costos y más ruido; pocas = concentración |
| `exposure_fraction` | Fracción de sesiones con posición abierta | Estrategias muy por debajo de 100% están en efectivo buena parte del tiempo |

**Regla práctica:** no elija por retorno medio solo. Una config con mediana +17% y maxDD 21%
es preferible a una con media +20% y maxDD 40% si su tolerancia al riesgo es moderada.

### 3.3 La trampa del ranking exploratorio

El ranking ordena por mediana **sobre las mismas ventanas donde se midió**. Es *in-sample*:
servir para explorar, no para decidir. Para una decisión defendible necesita el paso 4
(walk-forward), que selecciona con datos pasados y evalúa en el año siguiente.

### 3.4 Hallazgos ya verificados de la grilla (contexto)

Ejecutado sobre `spy_daily_v1` (1000 evaluaciones):

- **EMA(200) domina**: mediana +17.98%, por encima de SMA y de períodos cortos.
- **Stops cambian el perfil riesgo/retorno**: `ema_200_stop2` baja el peor drawdown de 21.64%
  a 14.91% (−6.73 pp) a costa de −0.75 pp de mediana. El stop del 1% es más agresivo en retorno
  (mediana +14.47%) pero también reduce más el drawdown (16.70%).
- **El filtro de volumen NO se está aplicando** (defecto confirmado, RUNBOOK §9, defecto #1): las 50 configs
  con `vol20` dan resultados idénticos a sus gemelos sin filtro. No conclusiones sobre filtros
  de volumen hasta que ese bug esté corregido.

---

## Paso 4 · Selección walk-forward (decisión fuera de muestra)

```bash
python research.py walkforward --campaign tutorial_v1 \
    --output data/tutorial_v1_walkforward.json
```

Procedimiento: para cada año 2019-2025, se ordenan las 100 configs por el **exceso de retorno**
(retorno del año − mediana de los 3 años previos), se desempata por menor drawdown, y el ID
elegido se congela antes de mirar el año siguiente.

Salida real:

```
Años seleccionados: 7

2019: ema_200_stop2                  test= +28.08% exceso= +20.22%
2020: sma_100_stop2                  test= +21.59% exceso= +20.53%
2021: ema_100_stop3                  test= +23.88% exceso= +13.05%
2022: sma_200_stop2                  test=  -4.13% exceso= -10.79%
2023: ema_20_stop3                   test= +13.25% exceso= +11.56%
2024: ema_100_stop1                  test= +19.36% exceso= +12.54%
2025: sma_50                         test= +17.23% exceso= +16.51%
```

### 4.1 Interpretación honesta

El «exceso» se mide contra la mediana del propio train, **no contra buy & hold**. Para saber si
el procedimiento aporta valor hay que compararlo con la referencia:

| Año | Selección WF | Buy & hold | Alpha |
|---|---|---|---|
| 2019 | +28.08% | +31.09% | −3.01 pp |
| 2020 | +21.59% | +17.24% | +4.35 pp |
| 2021 | +23.88% | +30.51% | −6.63 pp |
| 2022 | −4.13% | −18.65% | **+14.52 pp** |
| 2023 | +13.25% | +26.71% | −13.46 pp |
| 2024 | +19.36% | +25.59% | −6.23 pp |
| 2025 | +17.24% | +18.01% | −0.77 pp |

**Conclusión verificada:** el procedimiento tiene exceso medio positivo (+11.95 pp vs su propio
train) pero **alpha medio de −1.60 pp vs buy & hold**, con solo 2/7 años ganándole. En un mercado
fuerte como SPY 2019-2025, buy & hold es la referencia a batir; la selección walk-forward reduce
el drawdown en años bajistas (2022) pero renuncia a retorno en años alcistas.

---

## Paso 5 · Búsqueda adaptativa con `continuous` (3 generaciones reales)

El modo continuo encadena generaciones: el generador propone configs basadas en la evidencia
acumulada (mutar padres exitosos, ablaciones, exploración), las evalúa y guarda checkpoints cada
3 generaciones.

### 5.1 Setup obligatorio

`continuous` requiere una campaña con ventana `window_all` ya creada (ver RUNBOOK §9, defecto #3):

```bash
python - <<'EOF'
import time
from experiment_store import ExperimentStore, Campaign, Window
store = ExperimentStore("data/research.db")
store.create_campaign(Campaign(
    campaign_id="tutorial_adaptive", name="Tutorial adaptativo 3 generaciones",
    created_at=time.time(), protocol_hash="v1", data_hash="v1", code_version="v1"))
store.save_window(Window(
    window_id="window_all", campaign_id="tutorial_adaptive",
    start_date="2016-01-01", end_date="2025-12-31", created_at=time.time()))
print("OK: campaña tutorial_adaptive + ventana window_all creadas")
EOF
```

### 5.2 Ejecutar exactamente 3 generaciones

```bash
python research.py continuous --campaign tutorial_adaptive \
    --max-generations 3 --time-limit 1.0
```

> ⚠️ No confíe en `--max-evals` para acotar el trabajo: el presupuesto está roto (RUNBOOK §9, defecto #2).
> Use `--max-generations` como límite real.

Salida real (extracto verificado):

```
========================================================================
  MODO CONTINUO - GENERACIONES ENCADENADAS
========================================================================
Campaña: tutorial_adaptive
Máximo de generaciones: 3
Presupuesto de evaluaciones: 100
Límite de tiempo: 1.0 horas

🆕 Iniciando nueva búsqueda desde generación 1

========================================================================
GENERACIÓN 1/3
========================================================================
Evaluaciones completadas: 0/100
🔬 Generando lote de hasta 20 propuestas...
✅ Se generaron 20 propuestas válidas

[1/20] Evaluando propuesta (exploration)...
   Cambio: Configuración nueva del vocabulario base
   ✅ Completada: retorno=56.96%, trades=246
[2/20] Evaluando propuesta (exploration)...
   ✅ Completada: retorno=150.33%, trades=98
...
📊 Generación 1 completada:
   Evaluaciones en esta generación: 20

========================================================================
GENERACIÓN 2/3
========================================================================
[1/20] Evaluando propuesta (mutation)...
   Cambio: Período media móvil: 100 → 120
   ✅ Completada: retorno=136.68%, trades=106
[4/20] Evaluando propuesta (ablation)...
   Cambio: Quitar filtro de volumen
   ✅ Completada: retorno=109.47%, trades=164
...

💾 Guardando checkpoint después de la generación 3...
   ✅ Checkpoint guardado (generación 3)

✅ Campaña completada exitosamente
```

### 5.3 Evidencia real de las 3 generaciones (ejecutada y verificada)

Estos son los números **reales** de la ejecución de referencia (campaña `tutorial_demo`,
semilla 42, ventana completa 2016-2025):

| Generación | Tipo dominante | Mean retorno | Mejor config | Retorno | MaxDD | Trades |
|---|---|---|---|---|---|---|
| 1 | exploration (20/20) | +108.83% | `sma_100` | +170.29% | 16.78% | 82 |
| 2 | mutation (17) + ablation (3) | +119.81% | `ema_100` | +160.03% | 18.27% | 98 |
| 3 | mutation (16) + expl (2) + abl (2) | +123.67% | `ema_100_vol20` | +160.03% | 18.27% | 98 |

Distribución de las 60 evaluaciones: retornos entre +3.96% y +170.29% (mediana +113.65%),
drawdowns entre 15.63% y 36.23%, trades entre 50 y 434.

**Lectura clave:** la media sube de generación en generación (+108.8 → +119.8 → +123.7) porque
el generador muta hacia las regiones que ya funcionaron. Pero ojo: **todas las evaluaciones son
positivas** porque `window_all` es 2016-2025, un período alcista para SPY. Esto NO es walk-forward;
es una búsqueda in-sample sobre una década favorable. El mismo `sma_100`, evaluado año por año:

| Año | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|
| Retorno `sma_100` | +1.66% | +21.59% | +11.27% | **−7.78%** | +12.82% | +8.97% | +14.98% |

Es decir: la config «ganadora» del modo continuo pierde en 2022 y rinde mucho menos que el
+170% compuesto del período completo. **Nunca decida con métricas de `window_all` solas.**

### 5.4 Genealogía y evidencia encadenada (lo que hace «adaptativo» al generador)

Cada propuesta guarda su padre, el cambio único y la evidencia previa. Ejemplos reales extraídos
de la base de datos de la ejecución de referencia:

**Mutación confirmada** (el cambio mejoró):

```
Padre: ema_120_stop1  → retorno +136.68%, maxDD 25.48%
Hijo:  ema_120_stop2  → retorno +141.24%, maxDD 24.40%   [stop 1% → 2%]
Delta: +4.56 pp de retorno y −1.08 pp de drawdown → hipótesis CONFIRMADA
```

**Mutación refutada** (el cambio empeoró; la hipótesis queda descartada):

```
Padre: sma_200_stop3  → retorno +143.67%, maxDD 20.49%
Hijo:  sma_136_stop3  → retorno +109.74%, maxDD 22.74%   [período 200 → 136]
Delta: −33.93 pp de retorno y +2.25 pp de drawdown → hipótesis REFUTADA
```

**Ablación que aportó** (quitar el stop mejoró):

```
Padre: ema_100_stop1  → retorno +142.65%, maxDD 21.65%
Hijo:  ema_100        → retorno +160.03%, maxDD 18.27%   [quitar stop loss]
Delta: +17.37 pp de retorno y −3.38 pp de drawdown → el stop cortaba tendencia ganadora
```

**Ablación sin efecto (por el bug del filtro):**

```
Padre: ema_100_vol20_stop2 → +150.33%
Hijo:  ema_100_stop2       → +150.33%   [quitar filtro de volumen]
Delta: 0.00 pp → NO es que el filtro no aporte: es que nunca se aplicó (RUNBOOK §9, defecto #1)
```

Cada propuesta viaja con su evidencia previa, por ejemplo:

```json
{
  "modification_type": "mutation",
  "single_change": "Stop loss: 1.0% → 2.05%",
  "hypothesis": "Ajustar el stop loss a 2.05% balanceará mejor la protección contra drawdowns...",
  "prior_evidence": {
    "n_evaluations": 1,
    "avg_return_pct": 136.6783,
    "avg_drawdown_pct": 25.4754,
    "avg_trades": 106.0
  }
}
```

### 5.5 Checkpoints y reanudación (verificado)

El checkpoint de la generación 3 quedó persistido así:

```sql
sqlite3 data/research.db "SELECT generation, seed, json_array_length(proposals_json), metrics_json
                          FROM generation_checkpoints;"
-- 2|44|20|{"total_evaluations":60,"completed":60,...}
```

Si interrumpe la búsqueda (Ctrl-C) y relanza el mismo comando, se restaura el estado del RNG y
continúa en la generación siguiente. **Verificado:** 6 generaciones en un proceso == 3 + reanudar
hasta 6 (mismas 100 evaluaciones, mismos resultados). La reproducibilidad es exacta.

---

## Paso 6 · Walk-forward anidado (validación prospectiva estricta)

Para una respuesta defendible a «¿aporta valor el investigador?», use el módulo con aislamiento
temporal estricto (`walk_forward_nested.py`): para el año Y, nada ≥ Y es visible, ni al generador
ni a la memoria. El finalista se congela **antes** de abrir la ventana.

```bash
python - <<'EOF'
from comparison_env import load_and_validate
from walk_forward_nested import run_nested_campaign

data = load_and_validate("data/spy_ohlcv_adjusted_2016_2025.csv", keep_volume=True)
result = run_nested_campaign(data, campaign_id="tutorial_nested",
                             first_test_year=2019, end_year=2025, train_years=3)

print("Resumen:", result.summary())
for f in result.folds:
    print(f"{f.year}: alpha={f.alpha_pct:+.2f} pp  "
          f"(retorno {f.prospective_metrics['total_return_pct']:.2f}% vs "
          f"benchmark {f.benchmark_metrics['total_return_pct']:.2f}%)  "
          f"frozen_before_test={f.frozen_before_test}")
print("Violaciones temporales:", len(result.temporal_violations))
EOF
```

Salida real (ejecutada 2026-12-06, ~18 s):

```
Resumen: {'n_years': 7, 'mean_alpha_pct': -9.396..., 'median_alpha_pct': -6.23...,
          'positive_alpha_years': 2, 'mean_return_pct': 9.244...,
          'mean_benchmark_pct': 18.641..., 'temporal_violations': 0}

2019: alpha=-29.42 pp (retorno 1.66% vs benchmark 31.09%) frozen_before_test=True
2020: alpha=+1.07 pp  (retorno 18.31% vs benchmark 17.24%) frozen_before_test=True
2021: alpha=-28.03 pp (retorno 2.48% vs benchmark 30.51%) frozen_before_test=True
2022: alpha=+13.75 pp (retorno -4.90% vs benchmark -18.65%) frozen_before_test=True
2023: alpha=-13.89 pp (retorno 12.82% vs benchmark 26.71%) frozen_before_test=True
2024: alpha=-6.23 pp  (retorno 19.36% vs benchmark 25.59%) frozen_before_test=True
2025: alpha=-3.03 pp  (retorno 14.98% vs benchmark 18.01%) frozen_before_test=True

Violaciones temporales: 0
```

Verificación adicional de los folds (aislamiento estructural):

```bash
python walk_forward_nested.py
# => 7 folds, train siempre termina antes del corte, "✅ Aislamiento temporal verificado"
```

> ⚠️ **Defecto conocido (#6, ver RUNBOOK §9):** `TimeIsolatedGenerator` construye el generador interno
> sobre el store *raw*, así que la selección de padres no está filtrada por fecha. En esta ejecución
> (store fresco en memoria) el efecto es nulo porque las memorias no traen métricas y el generador
> solo explora la grilla base; los números de arriba son válidos. Pero **no reutilice un store
> persistido entre años** hasta que el defecto se corrija: el test
> `test_generator_only_sees_memory_before_cutoff` lo detecta.

---

## Paso 7 · Tomar decisiones basadas en evidencia

### 7.1 Comparativa de buscadores (medida, no teórica)

Ejecutado sobre los mismos 7 años de test 2019-2025, con 5 semillas para los métodos estocásticos:

| Método | Retorno medio | Desv. típ. | Años positivos |
|---|---|---|---|
| Buy & hold (referencia pasiva) | **+18.64%** | — | 6/7 |
| `ema_200` fijo (experto estático) | +16.65% | — | 6/7 |
| Búsqueda exhaustiva en dev (oracle de grilla) | +9.64% | — | 6/7 |
| Búsqueda aleatoria best-of-20 (5 semillas) | +8.65% | ±1.98 | 6/7 |
| Generador adaptativo (5 semillas) | +7.93% | ±2.14 | 6/7 |

Prueba estadística (Welch, n=5): t = −0.50, p > 0.05, Cohen's d = −0.31 → **la diferencia
adaptativo vs aleatorio no es significativa**. El generador adaptativo, tal como está hoy,
**no demuestra aportar valor frente a una búsqueda aleatoria** en este espacio y período.

### 7.2 Árbol de decisión práctico

```
¿Quiere exposición simple a SPY con mínimo esfuerzo?
   → Buy & hold. Es la referencia a batir y nadie ha bateado en 2019-2025.

¿Quiere reducir drawdown aceptando menos retorno?
   → ema_200 fijo (+16.65% medio, drawdowns menores que B&H en años bajistas)
     o ema_200 + stop 2% (peor maxDD 14.91% vs 21.64% sin stop).

¿Quiere descubrir configs nuevas con el sistema?
   → Use continuous para EXPLORAR, pero valide siempre con walkforward/nested
     antes de considerar cualquier resultado. Métricas de window_all son in-sample.

¿Va a publicar o operar con esto?
   → No aún. Primero: corregir el bug del filtro de volumen (§9.1 RUNBOOK),
     arreglar el presupuesto de continuous, y repetir la comparativa con más seeds.
```

### 7.3 Qué NO hacer

- **No** elija la config con mayor retorno de `window_all`: es in-sample sobre un bull market.
- **No** concluya que «el filtro de volumen no funciona»: nunca se aplicó (bug).
- **No** use `--max-evals` como límite real en `continuous`: está roto; use `--max-generations`.
- **No** mezcle campañas con distinto hash de datos o protocolo: los resultados no son comparables.

---

## Paso 8 · Generar el informe final

```bash
# Reporte JSON completo de la campaña de grilla
python research.py report --campaign tutorial_v1 \
    --output data/tutorial_v1_report_final.json

# Walk-forward en JSON
python research.py walkforward --campaign tutorial_v1 \
    --output data/tutorial_v1_walkforward.json

# Inspección cruda de la base (auditoría)
sqlite3 data/research.db "SELECT campaign_id, status, evals_done FROM campaigns;"
sqlite3 data/research.db "SELECT COUNT(*), SUM(status='completed') FROM evaluations WHERE campaign_id='tutorial_v1';"
```

El informe ejecutivo con las conclusiones de todo el sistema está en
`INFORME_EJECUTIVO_FINAL.md`.

---

## Troubleshooting

| Síntoma | Causa | Solución |
|---|---|---|
| `FOREIGN KEY constraint failed` en cada evaluación de `continuous` | Falta la ventana `window_all` (RUNBOOK §9, defecto #3) | Crear campaña + ventana con el snippet del Paso 5.1 |
| `invalid literal for int() with base 10: 'all'` al usar `walkforward` | Ventanas no `wf_YYYY` (RUNBOOK §9, defecto #4) | Use campañas de grilla para `walkforward`; para lo anidado, `walk_forward_nested.py` |
| `continuous` ejecuta más evaluaciones de las pedidas | Presupuesto roto (RUNBOOK §9, defecto #2) | Acote con `--max-generations`; ignore `--max-evals` por ahora |
| Resultados con/sin `entry_filter` idénticos | Bug del filtro no-op (RUNBOOK §9, defecto #1) | No conclusiones sobre filtros hasta corregirlo |
| «⚠️ CAMPAÑA AGOTADA» al relanzar `continuous` | El espacio se exhaustó (estado persistido) | Ver motivo con `get_exhaustion_info`; reactivar con `clear_exhaustion` si amplía el vocabulario |
| Test `test_continuous_mode_exits_without_spending` falla | Defecto conocido del test (RUNBOOK §9, defecto #5) | Ignorelo; el resto de la suite (125 tests) pasa |
| `python: command not found` | Entorno no activado | `source .venv/bin/activate` o use `./.venv/bin/python` |
| El CSV no valida (`ValueError`) | Archivo modificado o corrupto | Verifique el SHA-256 contra `25ef53db363cc806` y restaure el snapshot |

---

## Referencias

- `RUNBOOK.md` — referencia completa de comandos, esquema de datos y limitaciones conocidas.
- `INFORME_EJECUTIVO_FINAL.md` — conclusiones verificadas del sistema.
- `CHECKPOINT_SYSTEM.md` — detalle interno de checkpoints.
- `RESEARCH_RESULTS.md` — resultados históricos de la campaña `spy_daily_v1`.
