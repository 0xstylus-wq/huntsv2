# Auditoría 003 · MACD Week 1 · Guía de implementación para Qwen

**Base auditada** [d04e713](https://github.com/0xstylus-wq/huntsv2/commit/d04e71399158efe407203696c10bdb2a4172568f) · **Rama** `feature/mamba-ensemble-trading-system` · **Fecha** 9 de diciembre de 2026

**Estado abierto.** Los resultados publicados de Week 1 quedan invalidados para seleccionar estrategias o asignar capital. Este documento registra la evidencia y el trabajo pendiente. Qwen debe corregir y verificar los P1 antes de avanzar a Week 2. Un resultado negativo correctamente medido es válido.

## Evidencia reproducida en SPY

Se usaron las 2.515 filas de `data/spy_ohlcv_adjusted_2016_2025.csv` del 31 de diciembre de 2015 al 31 de diciembre de 2025. Retornos acumulados sin stops.

| MACD | Publicado y reproducido | Apertura siguiente, bruto | Apertura siguiente, 5 pb por lado |
|---|---:|---:|---:|
| 8/21/5 | +28.488,44 % | −8,61 % | −33,64 % |
| 12/26/9 | +1.803,64 % | −18,37 % | −34,23 % |
| 19/39/9 | +708,61 % | −5,03 % | −20,83 % |

Para aislar el efecto del reloj, la referencia conserva la señal original, incluido el short cuando las líneas son iguales. Usa exposición diaria de ±1, sin calentamiento, financiación, préstamo ni slippage adicional. El motor final cambiará esas convenciones. Reconciliar las diferencias sin ajustar parámetros para alcanzar estos números.

Ejecutar desde la raíz sobre la versión auditada.

```python
import pandas as pd
from week1_macd_refinement import compute_macd_strategy, compute_macd_with_stop_loss

df = pd.read_csv("data/spy_ohlcv_adjusted_2016_2025.csv",
                 parse_dates=["Date"], index_col="Date")
for params in [(8, 21, 5), (12, 26, 9), (19, 39, 9)]:
    signal = compute_macd_strategy(df, *params)[0]
    position = signal.shift(1, fill_value=0)
    next_price = df.Open.shift(-1, fill_value=df.Close.iloc[-1])
    gross = position * (next_price / df.Open - 1)
    turnover = position.diff().abs().fillna(0)
    turnover.iloc[-1] += abs(position.iloc[-1])
    series = [signal * df.Close.pct_change(), gross, gross - 0.0005 * turnover]
    print(params, [round(100 * ((1 + r).prod() - 1), 2) for r in series])

raw = compute_macd_strategy(df)[0]
managed = compute_macd_with_stop_loss(df, stop_loss_pct=0.05)
print(((managed != 0) & (managed != raw)).sum(), (managed * managed.shift() < 0).sum())
```

Con el stop del 5 %, el gestor original mantuvo una posición contraria a la señal contemporánea durante 1.277 jornadas y registró cero reversiones directas. El informe falló con `KeyError: 'fast'` al recibir los resultados de las dos pruebas de SPY y una lista multiasset vacía.

## Hallazgos

Los enlaces fijan las líneas de la versión auditada.

| ID | Prioridad | Evidencia e impacto |
|---|---|---|
| F01 | P1 | [Evaluación](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L152-L164). La señal del cierre cobra el retorno que acaba de observar. |
| F02 | P1 | [Estados](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L43-L122). La señal produce ±1, el gestor espera 0 para salir y conserva el lado anterior ante un cruce contrario. |
| F03 | P1 | [Stops](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L77-L105). El short hereda el nivel inferior y la condición de salida de un long. |
| F04 | P1 | [Salida](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L92-L98). Asignar cero tras observar el cierre borra el P&L de esa jornada al multiplicar por la posición contemporánea. |
| F05 | P1 | [Métricas](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L152-L184). No se descuentan costos de ejecución. |
| F06 | P1 | [Contrato del informe](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L343-L359). Faltan fast, slow y signal. Falla antes de guardar el JSON. |
| F07 | P1 | [Multiasset](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L264-L293). Se presenta 8/21/5 sin stop como ganador y se evalúa 12/26/9 con 5 % en otros activos. |
| F08 | P1 | [Selección](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L309-L315). Se maximiza Sharpe y se informa desempeño en el mismo período. |
| F09 | P2 | [Recomendaciones](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L343-L351). Se confunde el drawdown observado de 88,17 % con el stop configurado de 5 % y se combinan ganadores independientes. |
| F10 | P2 | [Resumen](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/WEEK1_RESULTS_SUMMARY.md). SPY con 5 % arroja −83,33 % en CSV y −86,99 % en el resumen multiasset. Faltan los Parquet en el clon. Causa pendiente de verificar. |
| F11 | P2 | [Conteo](https://github.com/0xstylus-wq/huntsv2/blob/d04e713/week1_macd_refinement.py#L173-L175). Contar cambios omite la entrada inicial, las dos patas de una reversión y la liquidación final. |
| F12 | P2 | Los informes atribuyen los resultados a los stops y al tipo de activo sin aislar los defectos anteriores. |

## Secuencia de implementación y aceptación

### 0. Preservar la referencia

Trabajar en una rama de corrección que incluya este documento. Conservar los informes originales en el historial, marcar sus cifras como invalidadas y registrar SHA, versiones de Python, pandas y NumPy, hashes SHA-256 y fechas de datos. Ejecutar `python -m pytest -q tests` antes de editar y guardar la salida. No modificar los datos ni cambiar el benchmark para mejorar el resultado.

### 1. Reproducir antes de arreglar

Crear `tests/test_week1_macd_audit.py` con datos OHLC sintéticos y pruebas de integración. Demostrar en la base los fallos aplicables y conservar el resultado antes y después de cada fix. Cubrir causalidad, invariancia al futuro, efectivo inicial, reversiones en ambos sentidos, stops long y short, gaps, costos, conciliación, identidad de configuración y generación del informe. Ejecutar `python -m pytest -q tests/test_week1_macd_audit.py` en cada paso.

### 2. Unificar la ejecución causal · F01

Extender `ComparisonEnv`, que actualmente admite LONG y CASH, con SHORT explícito y optativo. Preservar las estrategias long-only y sus pruebas. Separar indicadores, señal, orden pendiente, ejecución, valuación y métricas.

1. Con datos hasta el cierre T calcular la señal y guardar el objetivo.
2. En la apertura T+1 resolver primero gaps de stops vigentes y luego órdenes pendientes compatibles.
3. Comprobar stops intradiarios y valuar al cierre con efectivo y acciones firmadas.
4. Ignorar la última señal sin apertura posterior. Liquidar la posición al último cierre con costos como evento terminal explícito.

**Aceptación.** Cambiar solo el cierre final conserva las órdenes de esa apertura. Agregar datos futuros conserva señales y fills previos, comparando antes de la liquidación terminal artificial. Validar por separado la referencia de exposición diaria de la tabla.

### 3. Resolver transiciones · F02

Comenzar en CASH. Esperar `slow_period + signal_period` observaciones. Usar el signo de MACD menos señal y CASH en igualdad. Desde CASH abrir el lado solicitado. Si coincide el lado, mantener. Si el objetivo es CASH, cerrar. Ante un cambio de signo, cerrar y abrir por separado en la misma apertura. Reiniciar entrada, extremo favorable y stop en cada apertura de posición. Tras un stop permanecer en efectivo hasta un nuevo cruce posterior. Probar las nueve combinaciones de estado y objetivo, incluida la ausencia de órdenes cuando ambos son CASH.

### 4. Implementar stops direccionales · F03 y F04

Separar modos `none`, `fixed` y `trailing`. Para fracción s, el long usa entrada × (1 − s) y se activa con Low menor o igual al nivel. El short usa entrada × (1 + s) y se activa con High mayor o igual al nivel. El trailing solo se estrecha. Actualizar con máximo favorable long o mínimo favorable short al terminar la rueda y activar el nuevo nivel en la siguiente.

Un gap adverso ejecuta a la apertura y cancela la orden pendiente de esa apertura. En sesión ejecutar al nivel bajo el supuesto explícito de liquidez, incluso en la sesión de entrada. Registrar precio, causa y pérdida hasta el fill una sola vez. Con una unidad, entrada 100, stop 5 % y costos cero, exigir −5 para long con Low 94 y short con High 106, y −10 para gaps a 90 long o 110 short. Verificar que un extremo favorable y otro adverso en la misma vela no activen retrospectivamente un trailing recién calculado.

### 5. Conciliar patrimonio y costos · F05 y F11

Capital inicial USD 10.000, acciones fraccionarias, exposición absoluta objetivo máxima 1x, comisión 5 pb por lado. Slippage base cero y sensibilidad de 5 y 10 pb por lado. Parametrizar financiación y préstamo short, indicando como optimistas los escenarios que los omitan. Abrir al 100 % del patrimonio disponible ajustado por costos, mantener cantidad hasta salida o reversión y reducir excesos de exposición en la apertura siguiente. Si el patrimonio deja de ser positivo, cerrar y marcar insolvencia sin continuar capitalizando.

Registrar por fill activo, estrategia, fechas de señal y ejecución, lado, cantidad, precio, nominal, comisión, slippage, préstamo, posición antes y después, motivo y patrimonio. Separar fills, operaciones cerradas y reversiones. Informar retorno, CAGR, Sharpe y Sortino anualizados a 252 ruedas, drawdown máximo y duración, Calmar, profit factor, tasa de aciertos, rotación, exposición y costos. Usar curva neta con capital inicial y benchmark con iguales fechas y costos aplicables.

**Aceptación.** USD 10.000 de nominal generan USD 5 de comisión. Una reversión cobra dos patas. Conciliar cada día efectivo más posición valuada y costos acumulados con tolerancia de USD 0,01. Registrar los costos una sola vez.

### 6. Reparar el contrato de resultados · F06 y F09

Crear un resultado tipado por combinación con `asset`, `parameters.{fast,slow,signal}`, `stop.{mode,fraction}`, `execution.{timing,commission_bps,slippage_bps}`, fechas efectivas, identificador estable y métricas. Incluir versión de esquema, SHA y hashes de datos en `results/week1_macd_refinement_report.json`. Usar valores numéricos nativos, null con motivo para métricas indefinidas y JSON estricto sin NaN, Infinity ni conversiones silenciosas a texto.

Seleccionar una combinación efectivamente evaluada. Leer el stop de su configuración. Probar generación completa con y sin multiasset explícito. Un fallo obligatorio debe devolver código distinto de cero sin publicar un informe parcial como completo.

### 7. Comparar configuraciones equivalentes · F07 y F10

Por activo cruzar 8/21/5, 12/26/9 y 19/39/9 con siete modalidades de salida, sin stop y stops fijos o trailing al 3 %, 5 % y 8 %. Universo de SPY, QQQ, IWM, AAPL, AMZN, GOOGL, META, MSFT, NVDA y TSLA. Exigir 210 combinaciones únicas más benchmarks para una ejecución completa.

Validar índice ordenado y único, fechas, precios positivos y finitos, coherencia OHLC, ajustes por splits y dividendos, cobertura, conteos y hashes. Contrastar SPY CSV y Parquet en fechas comunes y explicar cualquier diferencia antes de mezclar fuentes. Usar período compartido para la comparación principal y separar históricos extendidos. Si faltan archivos, listar los ausentes y fallar en modo completo. Permitir `python week1_macd_refinement.py --spy-only` para 21 combinaciones etiquetadas como cobertura parcial. No inferir resultados de instrumentos ausentes.

### 8. Seleccionar fuera de muestra · F08

Usar cinco ventanas expansivas. Para cada año de test 2021 a 2025 entrenar desde 2016 hasta el año de test menos dos inclusive, validar en el año inmediatamente anterior y congelar durante el año de test. Permitir historia previa para calentamiento sin contabilizar retornos anteriores a la ventana.

Por activo seleccionar entre 21 candidatos por Sharpe neto de validación, desempatar por menor drawdown, menor rotación e identificador estable. Excluir métricas inválidas y menos de diez operaciones cerradas en validación. Mantener CASH si no queda un Sharpe positivo. Encadenar períodos sin duplicar fechas, trasladar capital y cobrar los cambios efectivos. Comparar con Buy & Hold y MACD 12/26/9 fijo sin stop. Probar que alterar el test no cambia la selección previa. Etiquetar como walk-forward retrospectivo dado que el histórico ya fue explorado. Reservar datos posteriores no utilizados para confirmación independiente.

### 9. Cerrar regresiones de la auditoría 002

Migrar las cinco estrategias de fase 2 y las exposiciones de fase 3 al motor causal. Calibrar regímenes y selector solo con historia disponible. Verificar que ampliar el histórico conserve clasificaciones anteriores. Corregir la lectura de `sharpe` frente a `sharpe_ratio` y calcular volatilidad desde retornos netos. Evitar ceros ficticios. Probar que un Sharpe distinto de cero llegue intacto al informe y que el ranking sea estable ante distinto orden de finalización.

Construir carteras desde curvas diarias sincronizadas, limitar pesos al universo seleccionado y validar pesos finitos, no negativos y de suma uno, o CASH explícito si no hay candidatos. Deduplicar especificaciones equivalentes de FreqTrade, conservar procedencia y declarar las aproximaciones. Mantener el signo de retorno/drawdown. Describir fielmente reglas heurísticas, proxies de sentimiento y modelos realmente entrenados.

### 10. Regenerar informes y entregar evidencia · F12

Actualizar `WEEK1_RESULTS_SUMMARY.md` y `PROJECT_FINAL_COMPLETION_REPORT.md` desde JSON validado. Retirar las afirmaciones de ventaja excepcional en SPY, perjuicio general de los stops, fracaso sectorial y preparación para producción. Distinguir evidencia invalidada, mediciones corregidas, costos omitidos, cobertura y validación retrospectiva.

Para cada paso entregar ID, causa, archivos, prueba de regresión, resultado anterior y posterior, comando, SHA y limitaciones. Ejecutar la suite completa, el modo SPY y el modo multiasset con los insumos disponibles. Verificar también el fallo esperado sin datos requeridos. Informar pruebas omitidas y bloqueos pendientes. Mantener abiertos los puntos que carezcan de evidencia. Cerrar únicamente tras conciliar patrimonio, reproducir el informe, verificar la independencia temporal y resolver todos los P1. La rentabilidad se evalúa por separado.
