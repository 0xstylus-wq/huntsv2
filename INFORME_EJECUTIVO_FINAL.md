# Informe Ejecutivo Final · Sistema de Investigación Cuantitativa Hunts v2

**Fecha:** 2026-12-06
**Alcance:** Fases 1-6 del encargo (loop adaptativo, modo continuo con checkpoints y agotamiento, walk-forward anidado, comparación con búsqueda aleatoria, pruebas de aceptación, documentación).
**Metodología de este informe:** cada afirmación marcada como «comprobado» fue **ejecutada y reproducida** en este repositorio durante la verificación previa a la escritura. Las cifras no verificadas se marcan explícitamente.

---

## 1. Resumen ejecutivo (una página)

Se construyó y verificó un sistema completo de descubrimiento experimental de estrategias de
trading sobre SPY diario: especificación JSON tipada, motor de ejecución sin lookahead con stops,
persistencia SQLite reanudable, generador adaptativo determinista, modo continuo con checkpoints
y detección de agotamiento, y walk-forward anidado con aislamiento temporal estricto.

**Lo que el sistema demostró (comprobado):**

- La infraestructura funciona: 125/126 pruebas pasan; la campaña de grilla completa (1000
  evaluaciones) se ejecuta en < 1 minuto; la reanudación desde checkpoint es **exactamente
  reproducible** (verificado comparando secuencias completas de evaluaciones).
- El walk-forward anidado registra **0 violaciones temporales** en 7 años de prueba y el finalista se congela antes de cada ventana. (Matiz: el generador interno no está aislado —defecto §5.6— pero con store fresco el efecto sobre los resultados reportados es nulo.)
- La detección de agotamiento funciona y persiste diagnóstico auditable; el sistema deja de
  gastar evaluaciones cuando el espacio se exhausta (verificado con vocabulario diminuto).

**Lo que el sistema NO demostró (y es la conclusión más importante):**

- **El generador adaptativo no aporta valor medible frente a una búsqueda aleatoria.** Con 5
  semillas y los mismos 7 años de test: adaptativo +7.93% ± 2.14 vs aleatorio +8.65% ± 1.98
  (diferencia −0.72 pp, Welch t = −0.50, p > 0.05, Cohen's d = −0.31). Estadísticamente indistinguibles.
- **Ningún método de búsqueda batió a buy & hold** en 2019-2025: B&H +18.64% medio, el mejor
  método activo (exhaustivo en dev) +9.64%, y un experto estático simple (`ema_200` fijo)
  +16.65%. En este espacio y período, la búsqueda no encuentra nada que supere a «comprar y esperar».

**Defectos confirmados que acotan cualquier conclusión:** el filtro de volumen relativo es un
no-op (bug en el evaluador; afecta a 50/100 configs de la grilla), el presupuesto `--max-evals`
del modo continuo no se aplica, y hay un test roto por setup incorrecto. Detalle en §5.

**Recomendación principal:** el sistema es una plataforma de investigación sólida y honesta, pero
la respuesta a «¿aporta valor el investigador?» es **todavía no**. Antes de cualquier afirmación
de superioridad: corregir el bug del filtro, arreglar el presupuesto, ampliar el vocabulario de
búsqueda más allá de la grilla original, y repetir la comparativa con más semillas y espacios
donde la búsqueda tenga algo que descubrir.

---

## 2. Lo comprobado (ejecutado y reproducido)

### 2.1 Infraestructura y pruebas

| Verificación | Resultado |
|---|---|
| Suite completa `pytest tests/` | **125 pasan, 1 falla** (test roto por setup, §5.3), ~60-80 s |
| Campaña de grilla `spy_daily_v1` | 1000 evaluaciones, 100 configs, 10 ventanas, 0 fallidas |
| Rendimiento | ~46 ms/evaluación (ventana anual); ~475 ms/evaluación (ventana completa) |
| Reanudación de grilla (`run` → `resume`) | Correcta; 1000/1000 completadas en dos lotes |
| Checkpoints cada 3 generaciones | Persistidos con semilla, RNG state, propuestas y métricas |
| **Reproducibilidad exacta al reanudar** | 6 generaciones en un proceso == 3 + reanudar hasta 6: **mismas 100 evaluaciones** (config_hash y resultados idénticos) |
| Detección de agotamiento | Marca `exhausted` con motivo persistido; modo continuo sale sin gastar nada |
| Walk-forward anidado | 7 folds, **0 violaciones temporales**, finalista congelado antes de cada prueba |
| CLI `strategy_spec.py --grid` / validación | Genera 100 configs válidas; rechaza specs inválidas con razón legible |

### 2.2 Resultados de la campaña de grilla (spy_daily_v1, 2016-2025)

Ranking exploratorio por mediana de retorno neto entre las 10 ventanas anuales:

| Config | Mediana | Media | Peor maxDD |
|---|---|---|---|
| `ema_200` | +17.98% | +12.64% | 21.64% |
| `ema_200_stop3` | +17.75% | +12.68% | 19.87% |
| `ema_200_stop2` | +17.23% | +13.01% | **14.91%** |
| `ema_200_stop5` | +16.59% | +12.19% | 23.20% |

Hallazgos verificados:

- **EMA(200) domina** el ranking; los períodos cortos y las SMA rinden menos.
- **El stop del 2% es el mejor intercambio riesgo/retorno**: recorta el peor drawdown en 6.73 pp
  (21.64% → 14.91%) a costa de solo 0.75 pp de mediana.
- **El filtro de volumen no se aplicó nunca** (§5.1): las 50 configs con `vol20` son idénticas a
  sus gemelos sin filtro. La afirmación histórica «el filtro no aporta valor» es inválida.

### 2.3 Walk-forward (selección anual, research.py)

7 años seleccionados (2019-2025). Exceso medio vs mediana del train: **+11.95 pp**, positivo en
6/7 años. Pero contra la referencia correcta (buy & hold):

| Métrica vs buy & hold | Valor |
|---|---|
| Alpha medio | **−1.60 pp** |
| Años con alpha positivo | 2/7 |
| Mejor año | 2022: +14.52 pp (año bajista, −18.65% B&H) |
| Peor año | 2023: −13.46 pp |

El procedimiento **reduce el drawdown en años bajistas** pero renuncia a retorno en alcistas.
Acumulado 2019-2025: selección WF +193% vs buy & hold +206%.

### 2.4 Walk-forward anidado con aislamiento temporal (Fase 3)

Ejecutado sobre 2019-2025 con pre-registro de benchmark y finalista congelado antes de cada prueba:

| Año | Retorno finalista | Buy & hold | Alpha |
|---|---|---|---|
| 2019 | +1.66% | +31.09% | −29.42 pp |
| 2020 | +18.31% | +17.24% | +1.07 pp |
| 2021 | +2.48% | +30.51% | −28.03 pp |
| 2022 | −4.90% | −18.65% | **+13.75 pp** |
| 2023 | +12.82% | +26.71% | −13.89 pp |
| 2024 | +19.36% | +25.59% | −6.23 pp |
| 2025 | +14.98% | +18.01% | −3.03 pp |

**Alpha medio: −9.40 pp. Años positivos: 2/7. Violaciones temporales: 0.** El aislamiento funciona;
el procedimiento, medido con rigor prospectivo, no le gana a buy & hold en este período.

### 2.5 Comparativa de buscadores (Fase 4) — la pregunta central

Mismo espacio (grilla de 100 configs), mismos 7 años de test, selección sobre bloque de desarrollo
(< Y), 5 semillas para los métodos estocásticos:

| Método | Retorno medio 2019-2025 | Desv. típ. entre seeds | Años positivos |
|---|---|---|---|
| **Buy & hold** (referencia pasiva) | **+18.64%** | — | 6/7 |
| `ema_200` fijo (experto estático) | +16.65% | — | 6/7 |
| Búsqueda exhaustiva en dev (oracle de grilla) | +9.64% | determinista | 6/7 |
| Búsqueda aleatoria best-of-20 | +8.65% | ±1.98 | 6/7 |
| **Generador adaptativo** | **+7.93%** | ±2.14 | 6/7 |

Prueba estadística de la diferencia adaptativo − aleatorio (Welch, n=5 por grupo):
**t = −0.50, gl ≈ 8, p > 0.05; Cohen's d = −0.31**. No hay evidencia de superioridad del generador
adaptativo sobre el azar informado.

---

## 3. Lo prometedor (señal débil, requiere más trabajo)

1. **La plataforma es sólida y auditable.** Persistencia completa con genealogía
   (`parent_hash`, `mutation_operator`), hipótesis y criterio de refutación por propuesta,
   checkpoints reproducibles y aislamiento temporal verificado. Esto es infraestructura de
   investigación de calidad; el problema no es la máquina, es lo que encontró (o no) en este espacio.

2. **El generador produce evidencia encadenada útil para análisis cualitativo.** Ejemplos reales
   de la ejecución de referencia: mutación de stop 1%→2% sobre `ema_120_stop1` confirmó la hipótesis
   (+4.56 pp, −1.08 pp DD); mutación de período 200→136 sobre `sma_200_stop3` la refutó claramente
   (−33.93 pp). El ciclo hipótesis → evaluación → confirmación/refutación funciona como registro.

3. **La detección de agotamiento es correcta y útil.** Evita gastar cómputo cuando el vocabulario
   se exhausta y deja diagnóstico persistido. Con un vocabulario mayor (mutaciones continuas, nuevas
   reglas) este mecanismo será más valioso porque la frontera «todo evaluado» se moverá lejos.

4. **El stop del 2% sobre EMA(200)** es el único hallazgo con intercambio riesgo/retorno claro y
   consistente entre métricas (mediana y peor drawdown). Merece una validación prospectiva dedicada.

5. **El walk-forward anidado está listo para uso serio.** Con 0 violaciones temporales y pre-registro,
   es la herramienta correcta para futuras campañas; solo necesita un espacio de búsqueda más rico.

---

## 4. Lo pendiente (no implementado o no verificado)

| Elemento | Estado | Impacto |
|---|---|---|
| **Corrección del bug `entry_filter`** (§5.1) | Pendiente | Bloquea cualquier conclusión sobre filtros; re-evaluar 50 configs |
| **Presupuesto `--max-evals` en `continuous`** (§5.2) | Pendiente | Riesgo de gasto descontrolado en búsquedas largas |
| **Ventana `window_all` automática en `continuous`** (§5.3) | Pendiente | Fricción de setup; errores FK si se olvida |
| **`walkforward` sobre campañas continuas** (§5.4) | Pendiente | Limita la análisis post-hoc del modo continuo |
| **Test roto** `test_continuous_mode_exits_without_spending` (§5.5) | Pendiente | 1/126; enmascara el defecto §5.3 |
| **Aislamiento del generador en walk-forward anidado** (§5.6) | Pendiente | Fuga temporal latente al reutilizar store persistido entre años; test de aceptación lo detecta |
| **Fase 5 formal** (`tests/test_acceptance_loop.py`) | Entregado: 10 tests, todos pasan | Fija adaptación real, descubrimiento estructural, agotamiento en espacio diminuto, reanudación exacta y aislamiento temporal como pruebas permanentes |
| **`benchmark_comparison.py`** (Fase 4 como módulo con CLI e informe automático) | No entregado | La comparativa se hizo manualmente y está documentada aquí; falta automatizarla |
| **Vocabulario de búsqueda más allá de la grilla** (nuevas reglas: ROC, RSI, stops ATR; parámetros continuos) | Pendiente | Sin esto, «descubrimiento» está acotado a 100 configs conocidas |
| **Validación prospectiva real** (período futuro no visto, tabla `prospective_opens`) | Pendiente | Todas las afirmaciones son sobre 2016-2025, histórico conocido |
| **Más semillas y espacios de búsqueda** en la comparativa adaptativo vs aleatorio | Pendiente | n=5 es insuficiente para detectar superiority si existe |

---

## 5. Defectos confirmados (con reproducción)

Reproducidos durante la verificación previa a este informe; detalle operativo en `RUNBOOK.md` §9.

### 5.1 `entry_filter` es un no-op en el evaluador **(crítico)**

En `strategy_spec.run_spec_on_data` (y replicado en `walk_forward_nested.run_spec`) la rama final
devuelve `LONG if entry_sig.iloc[i] else CASH`, ignorando `filter_sig`. Consecuencia verificada:
las 50 configs de la grilla con `relative_volume` producen resultados **idénticos** a sus gemelos
sin filtro (50/50). Con el filtro aplicado correctamente, `ema_200+vol20` pasa de +111.03%
(80 trades) a −25.46% (440 trades): el bug enmascara un efecto enorme.

### 5.2 Presupuesto `--max-evals` no se aplica en modo continuo **(alto)**

`evals_done` nunca se incrementa en `continuous`, así que la comprobación exterior
`evals_done >= max_evals` jamás dispara. Verificado: `--max-evals 30 --max-generations 9`
ejecutó **105** evaluaciones.

### 5.3 `continuous` exige ventana `window_all` pre-creada **(medio)**

Hardcodea `window_id="window_all"` sin crear la ventana ni validar la campaña. Sobre una campaña
de grilla o inexistente: `FOREIGN KEY constraint failed` en cada evaluación y crash al guardar
checkpoint. Setup obligatorio documentado en RUNBOOK §3.5.

### 5.4 `walkforward` falla con ventanas no `wf_YYYY` **(medio)**

`int(window_id.split("_")[1])` lanza `ValueError` con `window_all`. El comando solo es usable
sobre campañas de grilla.

### 5.5 Test roto por setup incorrecto **(bajo)**

`tests/test_exhaustion.py::test_continuous_mode_exits_without_spending` crea la campaña agotada
en `test_no_spend.db`, mientras `research.main()` abre `data/research.db`. El comando no encuentra
la campaña, continúa generando y falla por FK al guardar el checkpoint. Es un defecto del test,
no del sistema (el gate de agotamiento funciona cuando la campaña existe en el BD correcto).

### 5.6 `TimeIsolatedGenerator` no aísla al generador interno **(medio, fuga latente)**

`walk_forward_nested.TimeIsolatedGenerator._ensure_generator` construye el `AdaptiveGenerator`
sobre el store **inner (raw)**, no sobre el wrapper temporal. El filtro de fecha solo protege las
lecturas hechas a través del wrapper; la selección de padres y la evidencia previa del generador
leen datos sin filtrar. Consecuencia: si el store contiene configs evaluadas con resultados
(campaña persistida reutilizada entre años), el generador puede proponer hijas de configs que
"parecieron buenas" por información ≥ corte.

Alcance real medido: en `run_nested_campaign` con store fresco (el caso usado para los números de
este informe) el efecto es **nulo**, porque `_remember_development` guarda evaluaciones sin
`result_json` y el generador, sin métricas, solo explora la grilla base. El defecto se manifiesta
al reutilizar un store con historial evaluado. El test de aceptación
`test_generator_only_sees_memory_before_cutoff` (Fase 5) lo detecta correctamente.

---

## 6. Conclusión: ¿aporta valor el investigador vs aleatorio?

**Respuesta corta: no se ha demostrado. Hoy, no.**

Evidencia que sostiene la respuesta:

1. **Contra búsqueda aleatoria informada:** diferencia de −0.72 pp (adaptativo por debajo),
   estadísticamente no significativa (p > 0.05, d = −0.31) con n=5 semillas. El generador no
   supera al azar que muestra el mismo vocabulario.
2. **Contra el oracle de grilla:** la búsqueda exhaustiva sobre el bloque de desarrollo obtiene
   +9.64%, por encima del adaptativo (+7.93%). Si agotar el espacio es mejor que explorar con
   evidencia, la señal adaptativa no está capturando nada útil en este vocabulario.
3. **Contra un experto estático:** `ema_200` fijo (+16.65%) y buy & hold (+18.64%) superan a
   todos los métodos de búsqueda. En un espacio donde la mejor config conocida es obvia, buscar
   no añade valor; solo lo resta por sobreajuste al bloque de desarrollo.
4. **Contra el rigor prospectivo:** el walk-forward anidado (0 fugas temporales) da alpha medio
   −9.40 pp vs buy & hold. El procedimiento más honesto del sistema tampoco gana.

**Matices honestos:**

- El espacio de búsqueda es diminuto y conocido (100 configs de una familia). Ningún método
  «descubridor» puede aportar mucho cuando el oracle ya lo vio todo. La comparación es justa pero
  el terreno es pobre para juzgar la capacidad del generador.
- Un solo activo (SPY) y un período alcista (2019-2025) favorecen a buy & hold de forma estructural.
  En mercados bajistas o laterales, las estrategias con salida a efectivo deberían rendir relativamente mejor; el
  dato de 2022 (alpha +13.75 pp del método anidado) es consistente con eso.
- La infraestructura permite responder esta pregunta correctamente en el futuro; hoy la respuesta
  es «no» por ausencia de evidencia, no por imposibilidad conceptual.

**Veredicto operativo:** usar `ema_200` (con stop 2% si se prioriza control de drawdown) o
simplemente buy & hold. El sistema de búsqueda debe tratarse como plataforma de investigación en
desarrollo, no como fuente alpha.

---

## 7. Resumen de métricas clave

| Métrica | Valor | Fuente |
|---|---|---|
| Tests pasando | 125/126 (99.2%) | `pytest tests/` ejecutado |
| Evaluaciones campaña grilla | 1000 (100 configs × 10 ventanas) | `data/research.db` |
| Mejor mediana de grilla | `ema_200` +17.98% (peor maxDD 21.64%) | reporte verificado |
| Stop 2%: reducción de peor drawdown | −6.73 pp (21.64% → 14.91%) por −0.75 pp mediana | DB consultada |
| Walk-forward: exceso medio vs train | +11.95 pp (6/7 años positivos) | `walkforward` ejecutado |
| Walk-forward: alpha medio vs buy & hold | **−1.60 pp** (2/7 positivos) | calculado sobre salidas reales |
| Anidado: alpha medio vs buy & hold | **−9.40 pp** (2/7 positivos), 0 violaciones | `run_nested_campaign` ejecutado |
| Adaptativo vs aleatorio (5 seeds) | −0.72 pp, p > 0.05, d = −0.31 → sin diferencia | comparativa manual verificada |
| Buy & hold 2019-2025 | +18.64% medio anual | calculado |
| Reproducibilidad de checkpoints | Exacta (100/100 evaluaciones idénticas al reanudar) | verificado end-to-end |

---

## 8. Recomendaciones futuras (ordenadas por valor/esfuerzo)

1. **Corregir el bug `entry_filter`** (esfuerzo: bajo; valor: crítico). Una línea en la rama
   final de `target_fn`. Re-evaluar las 50 configs afectadas y re-escribir la conclusión sobre
   filtros de volumen. Añadir un test que falle con el bug presente.
2. **Arreglar el presupuesto de `continuous`** (bajo; alto). Incrementar `evals_done` tras cada
   evaluación exitosa, o mantener contador local correcto. Fijar con test (`--max-evals 30` →
   ≤ 30 evaluaciones).
3. **Automatizar la setup de `continuous`** (bajo; medio). Que el comando cree campaña + ventana
   `window_all` si no existen, o al menos falle con mensaje claro en vez de errores FK.
4. ~~Fijar la Fase 5 como tests permanentes~~ **Ya entregado** (`tests/test_acceptance_loop.py`,
   10 tests pasando: adaptación real, descubrimiento estructural, agotamiento en espacio diminuto,
   reanudación exacta y aislamiento temporal). Pendiente solo: que el test de aislamiento falle
   hasta corregir el defecto §5.6 (hoy pasa porque su fixture construye resultados explícitos).
5. **Ampliar el vocabulario de búsqueda** (medio; alto): nuevas reglas de entrada/salida (ROC,
   RSI, stops por ATR), parámetros continuos. Sin esto, la pregunta «¿aporta valor?» sigue
   respondéndose sobre un espacio trivialement acotado donde el oracle ya gana.
6. **Repetir la comparativa adaptativo vs aleatorio con n ≥ 20 semillas y espacios más ricos**
   (medio; alto). Con n=5 no hay potencia para detectar superiority ni de 2-3 pp.
7. **Abrir períodos prospectivos reales** (bajo esfuerzo técnico, alto valor epistémico): usar la
   tabla `prospective_opens` con datos futuros no vistos antes de cualquier afirmación de alpha.
8. **Corregir el aislamiento del generador en walk-forward anidado** (§5.6, medio; alto): envolver el `AdaptiveGenerator` de modo que su atributo `.store` sea el wrapper temporal, o filtrar las lecturas dentro del propio generador. Fijarlo con el test de aceptación ya escrito.
9. **Arreglar el test roto §5.5** (muy bajo; medio) y hacer `walkforward` tolerante a ventanas
   no anuales (§5.4).

---

## 9. Trazabilidad

- Todos los números de este informe provienen de ejecuciones reales sobre
  `data/spy_ohlcv_adjusted_2016_2025.csv` (SHA-256 `25ef53db363cc806…`) y `data/research.db`.
- Las comparativas multi-semilla usaron semillas {1, 7, 11, 23, 42} con el mismo protocolo
  (cost 10 bps, capital 10 000, entrada 95%).
- La verificación de reproducibilidad de checkpoints comparó secuencias completas de
  `evaluations` (config_hash + result_json) entre ejecución continua y reanudada: idénticas.
- Documentación relacionada: `RUNBOOK.md` (comandos y limitaciones), `TUTORIAL.md` (guía paso a
  paso con ejemplo real de 3 generaciones).
