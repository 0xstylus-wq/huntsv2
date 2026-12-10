# Auditoría 005 · Instrucciones de implementación multiagente para Qwen

**Qwen, tu primera tarea es lanzar agentes de programación independientes.** Vos sos el coordinador. Delegá los cambios, integrá sus entregas y pedí a un agente que no haya escrito los fixes que intente refutarlos. El objetivo es corregir y probar A05-01 a A05-10. Este documento es la orden de trabajo. Los fixes todavía están pendientes.

**Base examinada** [5053c77](https://github.com/0xstylus-wq/huntsv2/commit/5053c77af3eb40f6e25d6e2acc100819e18752b3) y [53c6ce7](https://github.com/0xstylus-wq/huntsv2/commit/53c6ce7) en `feature/mamba-ensemble-trading-system`. Preservá las pruebas y los criterios de [Auditoría 003](codex%20audit003.md) y [Auditoría 004](codex%20audit004.md). Si la rama avanzó, registrá el SHA de partida y volvé a reproducir cada defecto.

## 1. Lanzamiento y coordinación

1. Usá la función real de delegación de tu entorno de coding. Abrí **cinco sesiones hijas** con los encargos de la tabla. Si hay pocos slots, ejecutalas por tandas. Dejá QA en una sesión independiente de los implementadores. El programa `multi_agent_strategy_orchestrator.py` evalúa estrategias y no lanza agentes de código.
2. Registrá los identificadores reales de sesión, responsable, SHA inicial, archivos asignados y estado. Si el entorno no permite delegar, informá el bloqueo específico y qué capacidad falta. No inventes agentes, IDs, resultados ni informes de finalización.
3. Usá ramas o worktrees aislados por agente. Solo el coordinador integra, resuelve conflictos y regenera los informes finales. No sobrescribas cambios ajenos, datasets ni credenciales. Evitá que dos agentes editen el mismo archivo en paralelo.
4. Antes de corregir cada defecto, agregá un test que falle por el motivo esperado en la base. Guardá el comando y la salida. Implementá el cambio mínimo y repetí el test. Si ya funciona, entregá la evidencia y mantené la regresión.

| Sesión | Encargo para delegar | Archivos y límites |
|---|---|---|
| A · Ejecución y riesgo | Resolver A05-01 y 05. Arreglar fills, trailing y exposición firmada. | Dueño de `CausalBacktester`, registros y fills en `week1_macd_refinement.py`. Tests en `tests/test_a05_execution.py`. |
| B · Validación cuantitativa | Resolver A05-02 y 03. Contar operaciones y ejecutar los cinco años fuera de muestra. | Preparar primero `tests/test_a05_walk_forward.py`. Empezar a editar selección y ventanas en `week1_macd_refinement.py` **solo después de integrar A**. |
| C · Portfolio | Resolver A05-04 de extremo a extremo. | `comparison_env.py`, `multi_agent_strategy_orchestrator.py` y `tests/test_a05_portfolio.py`. |
| D · Fases 2 y 3 | Resolver A05-06, 07 y 08. Corregir benchmark y selector de régimen. | `phase2_quanttrading_classics.py`, `phase3_advanced_features.py` y `tests/test_a05_phases.py`. Coordinar con A la interfaz para pesos continuos. |
| E · QA independiente | Resolver A05-09, crear los fixtures de A05-10 y verificar todos los fixes sobre el SHA integrado. | Tests existentes y `tests/test_a05_coverage.py`. Sin cambios al motor ni a las salidas esperadas para acomodar resultados. |

**Orden de integración.** Lanzá A, C y E primero. B y D pueden preparar pruebas mientras A estabiliza la interfaz. Integrá A antes de conectar B y D. Después de B, el coordinador implementa A05-10 en la carga de datos y la CLI. Integrá C, D y las pruebas de E. E debe revisar nuevamente el SHA integrado en un entorno limpio. Devolvé cualquier fallo al responsable y repetí las pruebas afectadas.

**Mensaje común para cada agente.** “Leé tu sección de codex audit005.md. Reproducí el bug, escribí una prueba con resultado esperado calculado independientemente, corregí tu área y ejecutá las regresiones. Entregá ID, causa, archivos, SHA, comandos, salida antes y después, riesgos y pendientes. No cambies parámetros para mejorar la rentabilidad. No declares cerrado un caso sin ejecutar su prueba.”

## 2. P1 · Bloqueos de ejecución y contabilidad

### A05-01 · Insolvencia en apertura — A

En [el control de exposición](https://github.com/0xstylus-wq/huntsv2/blob/5053c77/week1_macd_refinement.py#L562-L589), si el patrimonio de apertura es negativo se omite la reducción. La comprobación posterior al cierre permite que una recuperación borre la quiebra.

- Caso mínimo con USD 10.000, costos cero, objetivo short persistente, aperturas [100, 100, 210, 100] y cierres [100, 100, 100, 100]. El short entra en la segunda rueda. En la tercera, el motor actual termina recuperando USD 10.000. Debe cerrar a 210, conservar **−USD 1.000**, marcar insolvencia y detenerse.
- Valuá efectivo más acciones firmadas al abrir, antes de stops, objetivos o ajustes. Si el patrimonio es ≤ 0, liquidá una vez al precio de apertura, debitá costos, cancelá pendientes y no permitas más fills. Probá también apertura 200, insolvencia al cierre, gap con stop y señal de reversión simultánea.
- Para OHLC diario, documentá la hipótesis intradiaria. Aplicá primero el gap y luego el primer nivel adverso alcanzable entre stop vigente e insolvencia, sin usar el cierre futuro para rescatar una posición. No dupliques salidas. Incluí costos de cierre en la comprobación. Probá una vela que atraviesa ambos niveles.
- Dimensioná la exposición luego de costos y revisala después de cada reducción. Un short a 100 con apertura posterior 170 y 5 pb debe volver al límite en esa apertura. Comprobá el nominal remanente contra el patrimonio **después** de pagar la reducción.

### A05-05 · Conciliación de caja, fills y patrimonio — A

[La liquidación terminal ocurre después de cerrar el registro diario](https://github.com/0xstylus-wq/huntsv2/blob/5053c77/week1_macd_refinement.py#L508-L546). Consolidá el registro una sola vez después de todas las ejecuciones de la rueda, incluidas insolvencia y liquidación final. Guardá la cantidad firmada antes y después de mutar la posición.

- Con tres precios planos a 100, long persistente, USD 10.000 y 5 pb por lado, esperá dos fills, costos totales **9,9950025**, patrimonio final **9.990,0049975** y cero acciones. En la base el último registro muestra 9.995,0025 y omite el costo de salida.
- Reconstruí caja a partir de compras, ventas, costos y cantidades sin llamar a la función de patrimonio del motor. Conciliá cada rueda a USD 0,01. La suma diaria de comisiones y slippage debe coincidir con los fills. El último registro y la curva deben coincidir sin sustituir artificialmente su último punto.
- Conservá la liquidación final al último cierre. Para trailing usá High favorable en long y Low en short, efectivos recién en la rueda siguiente. Verificá ambos sentidos y gaps.

### A05-06 · La insolvencia rompe Phase 2 — D

En [la construcción de la serie](https://github.com/0xstylus-wq/huntsv2/blob/5053c77/phase2_quanttrading_classics.py#L179-L187), el motor devuelve dos registros y se intenta usar un índice de cuatro fechas. Reproducí con cuatro aperturas a 100, cierres [100, 210, 100, 100] y short permanente. Usá el índice efectivo de los registros. El resultado debe conservar estado, fecha y déficit de insolvencia, sin excepción, relleno rentable ni exclusión silenciosa del universo. Verificá el mismo caso en Phase 3 y en el agregador.

## 3. P1 · Selección, evaluación y carteras

### A05-03 · Operaciones cerradas — B

[El contador actual](https://github.com/0xstylus-wq/huntsv2/blob/5053c77/week1_macd_refinement.py#L722-L748) solo observa transiciones a efectivo al cierre diario. En SPY sin stops da cero operaciones cerradas para las tres variantes con 317, 212 y 178 reversiones respectivamente. Así descarta candidatos antes de medirlos.

- Reconstruí ciclos desde fills ordenados y posición firmada. Entrada y salida completa suman una operación. Una reversión cierra una y abre otra. La liquidación terminal cierra la última. Un ajuste parcial no completa el ciclo. No deduzcas reversiones comparando BUY con SELL.
- Fixture de precio plano con objetivos [+1, −1, +1, +1], cuatro ruedas, sin calentamiento ni costos. Esperá seis fills, dos reversiones y tres operaciones cerradas tras liquidar. Agregá entrada con stop en la misma rueda y varias reducciones parciales.
- Verificá el umbral con nueve y diez cierres. Medí rotación por nominal ejecutado dividido por patrimonio previo positivo, incluyendo liquidaciones. Las operaciones del calentamiento no cuentan.

### A05-02 · Ejecutar el walk-forward completo — B

[El selector](https://github.com/0xstylus-wq/huntsv2/blob/5053c77/week1_macd_refinement.py#L773-L818) recorta mal la validación y fija costos en 5 pb. [El bucle anual](https://github.com/0xstylus-wq/huntsv2/blob/5053c77/week1_macd_refinement.py#L949-L983) guarda cinco nombres sin evaluar los años elegidos.

1. Para cada año Y de 2021 a 2025 usá historia hasta el 31/12 de Y−2 para calentamiento o ajuste, validá exclusivamente en Y−1 y ejecutá la selección congelada en Y. Separá las fechas que alimentan indicadores de las fechas que producen métricas y cuentan operaciones.
2. Evaluá 21 combinaciones por activo. Propagá el mismo costo de la CLI a selección, test y benchmarks. Filtrá por diez operaciones completas y Sharpe neto positivo y finito. Desempatá por menor drawdown, menor rotación e ID ascendente. Cero drawdown es válido. Si nadie califica, mantené efectivo.
3. Encadená patrimonio desde USD 10.000 sin reinicios ni fechas repetidas. Aplicá la nueva decisión en la primera apertura elegible de Y, con el gap asignado a la posición anterior. Cobrá cambios reales. Evitá liquidaciones artificiales cada diciembre. Liquidá al último cierre de la serie consolidada.
4. Exportá por ventana fechas reales, candidatos elegibles y motivos de exclusión, parámetros, saldo inicial/final, retorno, Sharpe, drawdown, fills, operaciones y costos. Adjuntá curva diaria OOS consolidada y resultados comparables de Buy & Hold y MACD 12/26/9 fijo. Etiquetá el estudio como retrospectivo.
5. Probá que cambiar Y no cambie su selección pero sí pueda cambiar su resultado. Inyectá un candidato con buen entrenamiento y mala validación para detectar mezcla de ventanas. Repetí con 0 y 10 pb verificando el costo en cada etapa. Reconciliá la composición de retornos anuales con el patrimonio final.

### A05-04 · El constructor de cartera se cae con métricas vacías — C

Reproducí con la configuración local `faa24c2dbd1d6ddb` de `data/research.db`, el CSV ajustado de SPY y 5 pb. La evaluación devuelve Sharpe 0,6799 y volatilidad ausente. [RiskMergerAgent](https://github.com/0xstylus-wq/huntsv2/blob/5053c77/multi_agent_strategy_orchestrator.py#L490-L540) evalúa `None > 0` y lanza TypeError.

- Calculá volatilidad anualizada y CAGR desde la curva neta. Mantené las métricas genuinamente indefinidas como null con motivo. Aplicá criterios de elegibilidad por esquema antes de ordenar, promediar o ponderar. Revisá volatilidad, Sharpe, drawdown, CAGR y el generador de informes.
- Probá el recorrido real desde EvaluatorAgent hasta RiskMergerAgent y JSON. Cubrí datos válidos, mezcla con None, volatilidad cero, empates, evaluaciones fallidas y todos inválidos. Exigí resultados deterministas ante distinto orden de llegada, pesos finitos no negativos, suma uno sobre seleccionados o 100 % CASH explícito. No conviertas indiscriminadamente valores ausentes en cero.
- Regenerá Top 50 y carteras solo con la integración verificada. Derivá riesgo de la curva consolidada diaria, no del promedio de drawdowns individuales.

## 4. P2 · Calidad de investigación y pruebas

| ID y dueño | Corrección y prueba de aceptación |
|---|---|
| A05-07 · A y D | Preservar pesos continuos en el motor con límite absoluto 1x. Mantener el modo direccional compatible sin rebalanceo diario implícito. En SPY, 112 diferencias originales desaparecen al redondear. Con objetivos 0,25, 0,75 y −0,50 verificar nominales, costos y P&L distintos de la estrategia binaria. Identificar el sizing heurístico como tal. |
| A05-08 · D | Separar bruto y neto usando el P&L de las mismas posiciones ejecutadas antes y después de fricciones. En el fixture plano de A05-05 exigir bruto 0 % y neto aproximado −0,09995 %. Con costos cero deben coincidir. Aplicar condiciones equivalentes al benchmark. En el selector de fase 3 usar el régimen conocido al decidir y probar invariancia al futuro. |
| A05-09 · E | Reemplazar el test de 31 ruedas con warmup 30 y rama pass. Forzar una entrada, stop a 95 con entrada 100, varias señales long persistentes y luego cruce short. Exigir la secuencia completa, efectivo durante el bloqueo y reentrada en la apertura posterior al cruce. Probar también short y gap. Demostrar que el test falla si se desactiva el bloqueo en una copia aislada. |
| A05-10 · Coordinador y E | Para comparar activos usar la intersección de sesiones válidas de todos los instrumentos antes de puntuar. Mantener históricos extendidos aparte. En la base SPY cubre 2015-12-31 a 2025-12-31 y los demás 2015-01-02 a 2026-12-08. Probar calendarios distintos, datos corruptos y faltantes. Exigir hashes, fechas y 210 claves únicas en modo completo. Con solo SPY permitir 21 configuraciones y declarar cobertura parcial. |

## 5. Verificación final independiente

Desde la raíz, en un clon de prueba con las dependencias de investigación. Los scripts de informes escriben en results. Conservá cada salida por separado antes de ejecutar el comando siguiente. Nunca reemplaces un informe completo por uno parcial.

```bash
git rev-parse HEAD
python -m pytest -q tests/test_a05_execution.py tests/test_a05_walk_forward.py tests/test_a05_portfolio.py tests/test_a05_phases.py tests/test_a05_coverage.py
python -m pytest -q tests/test_week1_macd_audit.py tests/test_phase2_3_causal.py
python -m pytest -q tests -rs
python week1_macd_refinement.py --spy-only --walk-forward --cost-bps 5
python phase2_quanttrading_classics.py
python phase3_advanced_features.py
python week1_macd_refinement.py --walk-forward --cost-bps 5
```

El último comando requiere los diez activos. Si faltan los nueve Parquet, verificá el código de salida 2 y el listado exacto de faltantes. Conservá el estado multiasset pendiente hasta ejecutar la matriz completa. Un fallo de acceso a datos no equivale a una prueba aprobada.

**Referencia anterior a los cambios.** Se reprodujeron 21/21 filas de SPY y 225 pruebas distintas pasaron tras reintentar las de red. MACD sin stop dio −28,73 %, −26,11 % y −16,42 % para 8/21/5, 12/26/9 y 19/39/9. Son referencias para explicar diferencias, no objetivos de optimización. El JSON registró 36 de 210 retornos positivos. Solo SPY fue reproducido independientemente.

**Entrega de Qwen.** Presentá una única tabla con ID, sesión, SHA, caso mínimo, fallo anterior, resultado esperado, resultado obtenido, comando y estado. Adjuntá los conteos de pruebas aprobadas, omitidas y fallidas, evidencia OOS y manifiesto de datos. E debe emitir el dictamen sobre el SHA final. Cerrá únicamente lo demostrado. No avances a Week 2 si queda algún P1 abierto. Un backtest negativo bien reconciliado es un resultado válido.
