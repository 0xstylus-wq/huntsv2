# Auditoría 004 · Ejecución, riesgo y validación de MACD

**9 de diciembre de 2026 · Estado abierto · No aprobado para producción**

Rama `feature/mamba-ensemble-trading-system`. Revisión de [84f483b](https://github.com/0xstylus-wq/huntsv2/commit/84f483b) y los informes [9ea218e](https://github.com/0xstylus-wq/huntsv2/commit/9ea218e) y [7a64716](https://github.com/0xstylus-wq/huntsv2/commit/7a64716e5d0fc9fa2c2b0e35a86762ade074e1e5). Los hallazgos corresponden a ese último SHA. Este documento entrega el diagnóstico a Qwen y deja la implementación pendiente.

**Decisión.** Suspender Week 2 y cualquier selección para capital real hasta verificar los P1. El motor todavía puede borrar una pérdida por insolvencia, capturar un gap anterior a la entrada y cobrar órdenes que nunca se ejecutaron. La rentabilidad de una estrategia se evalúa después de validar la simulación.

## Alcance y avances verificados

- La suite dio 221 pruebas aprobadas y dos omitidas por red. Al repetir el módulo de reproducibilidad con conectividad pasaron sus 17 pruebas, incluidas las dos omitidas. En total, 223 pruebas distintas aprobadas.
- Las 21 configuraciones de SPY coincidieron exactamente con el JSON publicado. Week 1 ya procesa la señal en la apertura siguiente, admite ambos lados y conserva parámetros en JSON. Se eliminó el +28.488 % ficticio. Las medianas de régimen ahora usan historia expansiva.
- De la [Auditoría 003](codex%20audit003.md) se consideran cerrados F06 y F09. F01–F05, F07 y F12 tienen avances parciales. F08, F10 y F11 siguen abiertos. Los identificadores A04 de abajo pertenecen a esta nueva revisión.

## P1 · Bloqueos y criterios de aceptación

### A04-01 · La insolvencia puede restaurar el capital

[Motor, líneas 469–482](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/week1_macd_refinement.py#L469-L482). La condición usa el cierre, pero la liquidación toma la apertura por defecto. El bucle vuelve a operar. Con USD 10.000, un short de 100 acciones a 100 y cierre a 210, el patrimonio económico sin costos es −1.000. El motor declara insolvencia, vuelve a abrir y termina con 10.000.

**Corregir y probar.** Pasar el precio del evento explícitamente, incluir sus costos en el registro diario y detener la simulación. Conservar el déficit económico, marcar la insolvencia y exigir cero fills posteriores. Cubrir también un gap adverso y patrimonio exactamente cero.

### A04-02 · La liquidación terminal utiliza la apertura

[Liquidación](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/week1_macd_refinement.py#L484-L495) y [precio por defecto](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/week1_macd_refinement.py#L340-L346). Una entrada long a 100 con última apertura 100 y último cierre 120 termina con 10.000 en lugar de 12.000 sin costos. En SPY el último fill usa 681,8146 frente a un cierre de 676,6350.

| MACD sin stop | Retorno publicado | Cambiando solo la liquidación al cierre |
|---|---:|---:|
| 8/21/5 | −28,95 % | −29,49 % |
| 12/26/9 | −26,36 % | −26,92 % |
| 19/39/9 | −16,90 % | −17,54 % |

La tercera columna descuenta 5 pb sobre el nominal de salida al cierre y conserva los demás defectos. Exigir que último fill, efectivo, patrimonio, costos diarios y curva final concilien al centavo en long y short. Cambiar el último cierre debe afectar la liquidación sin modificar la orden de apertura.

### A04-03 · Fases 2 y 3 capturan el gap previo a la entrada

[Fase 2](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/phase2_quanttrading_classics.py#L142-L155) y [fase 3](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/phase3_advanced_features.py#L359-L379). Desplazar la señal una rueda y multiplicarla por el retorno cierre a cierre asigna el gap a la posición nueva. Con señal a 100, entrada a 120 y cierre a 120, fase 2 arroja +19,88 % neto. El rendimiento bruto de la nueva posición debe ser cero.

**Corregir y probar.** Usar un motor común. La posición anterior absorbe el gap hasta la apertura, la nueva obtiene únicamente la variación posterior al fill. Probar entrada desde efectivo, salida y reversión con gaps positivos y negativos en ambas fases.

### A04-04 · Comisiones por señales sin ejecución

El costo se calcula sobre objetivos sin desplazar. En tres ruedas planas con objetivos [0, 0, 1], fase 2 descuenta 0,10 % por una señal generada en el último cierre. Exigir cero fills, cero costos y retorno cero. Cobrar únicamente sobre nominal ejecutado y conciliar entradas, dos patas de cada reversión y liquidación final. Aplicar también al selector de fase 3.

### A04-05 · El límite de exposición 1x no se aplica

[Entrada short](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/week1_macd_refinement.py#L316-L338). La cantidad ignora costos al dimensionar el short y el motor no reduce excesos cuando la señal sigue igual.

| MACD | Exposición máxima observada al cierre en SPY |
|---|---:|
| 8/21/5 | 1,134x |
| 12/26/9 | 1,123x |
| 19/39/9 | 1,101x |

En 12/26/9 hubo 451 aperturas con exposición superior a 1,001x sin ejecución ese día. Dimensionar tras costos, distinguir deriva de mercado de exposición autorizada y reducir el exceso en la primera apertura ejecutable. Probar comisiones, gaps, cambio de dirección e insolvencia antes de dividir por el patrimonio.

### A04-06 · Walk-forward sin integrar

[Selector](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/week1_macd_refinement.py#L637-L678). Ignora train_end, puntúa todo el histórico hasta val_end, usa tres candidatos por defecto y cuenta fills como operaciones cerradas. El desempate omite rotación e identificador, y un drawdown cero se convierte en infinito. El programa principal no ejecuta las cinco ventanas.

**Cierre.** Implementar el paso 8 de la Auditoría 003. Validar las 21 configuraciones solo en el año anterior a cada test de 2021–2025, con historia previa para calentamiento. Exigir diez operaciones cerradas y Sharpe neto positivo o permanecer en efectivo. Desempatar por menor drawdown, menor rotación e ID estable. Congelar cada selección, concatenar patrimonio y publicar resultados por ventana frente a ambos benchmarks. Alterar el futuro no debe modificar selecciones previas. Etiquetar la evaluación como retrospectiva.

### A04-07 · Cobertura multiasset no comparable

[JSON](results/week1_macd_refinement_report.json) y [carga de datos](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/week1_macd_refinement.py#L734-L765). Las 21 filas de SPY cubren 2015-12-31 a 2025-12-31. Las otras 189 cubren 2015-01-02 a 2026-12-08. Solo SPY tiene hash en el informe. Los nueve Parquet no estaban en el clon. Se verificaron 37 retornos positivos de 210 por lectura del JSON, sin reproducción independiente de los otros activos.

Un archivo existente pero corrupto puede quedar fuera con una advertencia y conservar la etiqueta full. Exigir fechas comunes, manifiesto de hashes por activo, 210 claves únicas y salida fallida ante cualquier dato obligatorio ausente o inválido. Probar con un Parquet corrupto. Reservar cobertura parcial para el modo explícito de SPY. Resolver la discrepancia histórica entre fuentes antes de comparar.

### A04-08 · El ranking sigue perdiendo Sharpe

[El motor devuelve sharpe](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/comparison_env.py#L239-L243) y [el orquestador busca sharpe_ratio](https://github.com/0xstylus-wq/huntsv2/blob/7a64716/multi_agent_strategy_orchestrator.py#L399-L409). Al ejecutar la primera configuración del Top 50, faa24c2dbd1d6ddb, se obtuvo 0,6799 frente a 0,0000 almacenado. El alias agregado en fase 2 no corrige este recorrido.

Unificar el contrato desde el motor hasta el informe. Rechazar claves obligatorias ausentes, conservar métricas indefinidas como tales y comprobar el valor extremo a extremo. Recalcular volatilidad y rankings con desempate estable. Reconstruir pesos y patrimonio consolidado desde curvas sincronizadas.

## P2 · Defectos adicionales

| ID | Hallazgo | Criterio de cierre |
|---|---|---|
| A04-09 | Tras el stop a 95 el motor vuelve a comprar con la misma señal persistente. | Esperar un cruce nuevo posterior al stop. |
| A04-10 | El trailing usa Close como extremo favorable. | Usar High para long y Low para short, activando el nivel actualizado desde la rueda siguiente. |
| A04-11 | position_before captura las acciones después de mutarlas. | Guardar posición firmada antes y después del fill. La primera entrada debe partir de cero. |
| A04-12 | El contador busca lados opuestos. Una reversión long a short implica dos ventas. | Contar transiciones firmadas. En la base 12/26/9 hubo 426 fills y 212 reversiones frente a cero informadas. Distinguir una entrada con stop en la misma rueda. |
| A04-13 | Buy & Hold de fase 2 omite costos. | Igualar fechas, capital, precios y fricciones aplicables. |
| A04-14 | Sortino usa la desviación estándar solo de retornos negativos. | Definir objetivo diario cero y calcular la raíz de la media de los cuadrados de min(retorno − objetivo, 0) sobre todas las ruedas. Probar pérdidas idénticas. |
| A04-15 | El selector agrupa retornos por régimen contemporáneo y elige ganadores sobre toda la muestra. | Usar el régimen conocido al decidir y seleccionar con historia anterior. Separar estadísticas descriptivas de señales operables. |
| A04-16 | Week 1, fases 2 y 3 y ComparisonEnv siguen caminos diferentes. | Compartir reloj de ejecución, fills, costos y métricas. Una misma secuencia de objetivos debe dar el mismo patrimonio bajo iguales supuestos. |

## Pruebas para Qwen

En [los tests de Week 1](tests/test_week1_macd_audit.py), reemplazar cuatro verificaciones débiles. Comprobar USD 5 exactos sobre USD 10.000 a 5 pb, la primera apertura habilitada tras el calentamiento, la selección invariante al alterar el futuro y el patrimonio reconstruido desde flujos independientes. Comparar final_equity con un método que devuelve ese mismo atributo no detecta errores. Exigir que los escenarios de stop y gap produzcan el número esperado de fills antes de comprobar precios.

### Reproducción mínima

Ejecutar desde la raíz de la versión auditada con el entorno de investigación. El bloque solo lee datos. Los primeros tres casos usan capital de USD 10.000 y costos cero. Los dos de fase 2 usan el costo predeterminado de 5 pb.

```python
import json
from collections import Counter
from pathlib import Path
import pandas as pd
import week1_macd_refinement as w
import phase2_quanttrading_classics as p

def bars(opens, closes):
    return pd.DataFrame({
        "Open": opens, "Close": closes,
        "High": [max(a, b) for a, b in zip(opens, closes)],
        "Low": [min(a, b) for a, b in zip(opens, closes)],
    }, index=pd.date_range("2020-01-01", periods=len(closes)))

def simulate(closes, target, **kwargs):
    d = bars([100] * len(closes), closes)
    result = w.CausalBacktester(d, cost_bps=0, **kwargs).run(
        pd.Series(target, index=d.index), warmup=0)
    print(result.final_equity, result.insolvent,
          [(f.date.day, f.reason, f.reference_price, f.position_before)
           for f in result.fills])

simulate([100, 100, 120], 1)
simulate([100, 210, 100, 100], -1)
simulate([100, 94, 100, 100], 1, stop_mode="fixed", stop_fraction=0.05)
for prices, targets in [([100, 120, 120], [1, 1, 1]), ([100]*3, [0, 0, 1])]:
    d = bars(prices, prices)
    print(p.evaluate_causal_strategy(d, pd.Series(targets, index=d.index))
          ["total_return_net_pct"])

rows = json.loads(Path("results/week1_macd_refinement_report.json").read_text())["results"]
print(Counter((x["effective_dates"]["start"], x["effective_dates"]["end"]) for x in rows))
print(sum(x["metrics"]["total_return_pct"] > 0 for x in rows))
df = w.load_data_file("data/spy_ohlcv_adjusted_2016_2025.csv")
print(w.evaluate_grid_on_asset("SPY", df) == [x for x in rows if x["asset"] == "SPY"])
for params in w.PARAM_SETS:
    res = w.run_causal_backtest(df, *params)
    last = res.records[-1]
    corrected = last.equity_close - abs(last.shares_close * last.close) * 0.0005
    reversals = sum(f.reason in ("exit_to_1", "exit_to_-1") for f in res.fills)
    peak = max(abs(x.shares_close*x.close)/x.equity_close for x in res.records)
    excess = sum(abs(x.shares_close*y.open) > 1.001*(x.cash_close+x.shares_close*y.open)
                 and not y.executed for x, y in zip(res.records, res.records[1:]))
    print(params, res.final_equity, corrected, reversals, peak, excess)
```

## Orden de entrega

1. Reproducir los defectos con pruebas que fallen sobre la base. Corregir insolvencia y liquidación terminal.
2. Unificar ejecución y costos, controlar exposición, corregir stops y reconciliar fills y patrimonio.
3. Reparar el contrato de métricas y la cobertura multiasset. Implementar las ventanas walk-forward antes de reconstruir rankings y carteras.
4. Regenerar informes desde resultados verificados. Entregar por ID el SHA, comando, evidencia anterior y posterior, pruebas omitidas y limitaciones. Mantener abiertos los puntos sin evidencia.

**Interpretación cuantitativa.** El +756,43 % de TSLA publicado para 12/26/9 viene acompañado de 80,15 % de drawdown y Sharpe 0,604. La comparación requiere benchmark equivalente, costos de préstamo, sensibilidad a fricciones, control por búsqueda múltiple y validación independiente. No hay evidencia suficiente para afirmar una ventaja operable.
