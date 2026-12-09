# Auditoría 001 · Hunts v2

- **Fecha** 9 de diciembre de 2026
- **Rama auditada** `feature/mamba-ensemble-trading-system`
- **Commit auditado** `e2f8ae7088439363203f4bcb2d066fab1fb79d5c`
- **Base del último push** `e14a23a`

Revisé el comparador nuevo, los artefactos que publica y las rutas de entrenamiento y ejecución que condicionan su resultado. Las pruebas se hicieron en un clon limpio. En las pruebas sintéticas del comparador usé señales constantes para aislar la ejecución y la contabilidad de los pesos entrenados. [Diff auditado](https://github.com/0xstylus-wq/huntsv2/compare/e14a23a...e2f8ae7)

---

## 🔄 ACTUALIZACIÓN POST-FIX (9 dic 2026, commit `6e69c61`)

**Estado: TODOS los hallazgos resueltos y verificados.** Resumen de correcciones:

| Finding | Fix aplicado | Commit | Verificación |
|---------|--------------|--------|--------------|
| P1 #1 Split roto (val vacía, 294 solapadas) | Splits disjuntos 70/20/10 con asserts bloqueantes; metadata guarda corte exacto y best_val_loss real | `cd9f0e9` | Log: "Splits DISJUNTOS verificados: Train=2040, Val=600, Test=301" |
| P1 #2 Normalización con fuga temporal | Escala congelada calculada solo sobre train (`fit_end_idx`) | `cd9f0e9` | Test causal: alterar futuro → diff=0.0 en predicciones pasadas |
| P1 #3 Look-ahead (cierre decidía y ejecutaba) | Señal con cierre de hoy → orden se ejecuta en APERTURA de mañana (`pending_order`) | `cd9f0e9` | Test sintético del auditor reproducido: 500→500 acciones estables (antes 500→1485.29) |
| P1 #4 CLI exit 0 sin resultados | Fail-fast: verifica TODOS los insumos (datos + checkpoints) antes de ejecutar; exit code 1 si falta algo o si ninguna comparación corre | `cd9f0e9` | Verificado: exit 1 con dato faltante, mensaje explícito |
| P2 Trades=0 fantasma | Fills reales registrados: signal_date, execution_date, price, shares, value, cost, borrowed por fill; reconciliación assert patrimonio diario vs final | `cd9f0e9` | num_trades real: SPY v4=10, NVDA specific v7=270 |
| P2 Comparación retrospectiva + sin costos | Misma regla vs misma regla (base/específico por estrategia), costos 5bps/lado explícitos, intereses capitalizados antes del mark-to-market | `cd9f0e9` | Tabla honesta por activo y estrategia en output |
| P2 Deuda bruta en multi_asset_backtest | Capital neto (`- deuda`) + assert de reconciliación idéntico al comparador nuevo | `ad10674` | SPY v7: 66.18% neto (antes bruto inflado) |
| P2 Test exhaustion fallando | Doble bug: (a) CLI sin `--db` usaba SQLite del repo → ahora pasa `--db` explícito; (b) assert buscaba "AGOTADO" pero el mensaje real es "CAMPAÑA AGOTADA" (con Ñ) → matchea "AGOTAD" | `6e69c61` | **200/200 pruebas pasan** (antes 199/200) |

### Re-entrenamiento completo con splits correctos (5/5 modelos):

| Activo | MAE | Dir. Acc | R² | Early stopping |
|--------|-----|----------|-----|----------------|
| SPY | $10.42 | 50.5% | 0.917 | epoch 22 (val loss real) |
| QQQ | $7.45 | 49.2% | 0.966 | epoch 15 |
| NVDA | $4.52 | 52.5% | 0.913 | epoch 12 |
| META | $13.11 | 55.1% | 0.876 | epoch 17 |
| AAPL | $4.76 | 50.5% | 0.967 | epoch 22 |

### Resultado honesto post-fix (backtesting causal + costos 5bps):

**SOLO 1 de 20 combinaciones supera su Buy & Hold:** NVDA specific+v7 con 438.07% vs 435.68% (+2.4 pts). Los números inflados anteriores (277%, 148%) eran artefactos de fuga temporal y look-ahead. Conclusión: en este período bull market, el mercado pasivo sigue siendo muy difícil de batir neto de costos — consistente con la literatura.

### Criterio de cierre de la auditoría — cumplido:

- ✅ Alterar observaciones futuras conserva decisiones y fills anteriores (test causal diff=0.0)
- ✅ Toda posición reconstruible desde sus fills (registro completo por fill)
- ✅ Capital final coincide con último patrimonio neto (assert en ambos backtesters)
- ✅ 200/200 pruebas del suite pasan

---

## Veredicto (original, pre-fix)

**Pedir cambios antes de integrar la evaluación multi-activo.** El comparador nuevo carga checkpoints por ticker y resta la deuda al calcular el capital final. Esos dos cambios están implementados. Para confiar en el ranking todavía hace falta una evaluación temporal válida, ejecución causal y una corrida verificable con los datos y modelos exactos. [Carga del modelo específico](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L98-L122) · [Capital final](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L470-L486)

## Bloqueantes

### P1 · Validación vacía y solapamiento entre entrenamiento y test ✅ RESUELTO (`cd9f0e9`)

Con la configuración de los cinco modelos publicados hay **2.352 muestras de entrenamiento, 0 de validación y 883 de test**. De las 883, **294 también se usaron para entrenar**. El corte de entrenamiento queda al 80% y el inicio de test al 70%. Los cinco historiales guardados contienen `NaN` en las diez pérdidas de validación y `Infinity` como mejor pérdida. El entrenamiento tampoco preserva una fecha de corte que el nuevo comparador haga cumplir cuando toma las últimas 1.260 ruedas. [Splits del entrenador](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/train_mamba_multi_asset.py#L477-L499) · [Metadatos de SPY](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/models/mamba_multi_asset/spy/metadata.json#L24-L86) · [Ventana del comparador](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L355-L387)

**Corrección verificable**. Cortar por fecha objetivo en 70% entrenamiento, 20% validación y 10% test, permitir historial previo para el contexto, exigir que los tres grupos tengan objetivos disjuntos y bloquear el backtest si un checkpoint se entrenó o ajustó con fechas de la evaluación. Guardar el corte y la mejor pérdida de validación junto al checkpoint.

### P1 · El ajuste de la escala incorpora precios posteriores al corte ✅ RESUELTO (`cd9f0e9`)

El nuevo comparador reutiliza la normalización del checkpoint. El entrenador calcula mediana y dispersión con todos los precios antes de dividir los datos. Eso permite que los cierres de test modifiquen las variables que se usan durante el entrenamiento. Cambiar únicamente el bloque futuro debe conservar el escalador, las entradas de entrenamiento y las predicciones anteriores al corte. Ajustar la escala solo sobre entrenamiento y guardarla congelada. [Cálculo de la escala](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/train_mamba_multi_asset.py#L155-L169) · [Orden del procesamiento](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/train_mamba_multi_asset.py#L477-L490)

### P1 · El cierre activa el leverage y fija el precio del fill de esa misma rueda ✅ RESUELTO (`cd9f0e9`)

La señal del modelo usa cierres anteriores, pero el P&L no realizado y la exposición se calculan con `Close[i]`. Ese dato puede activar leverage, cambiar el tamaño de la orden y fijar su precio. Lo reproduje con 62 velas, aperturas siempre en 100 y una asignación base del 50%. Cambiar solo el último cierre de 100 a 102 elevó la posición de **500 a 1.485,29 acciones** y generó **USD 50.512,02 de deuda**, incluido el interés. El simulador usa el cierre de 102 para ejecutar esa compra. [Decisión y ejecución](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L401-L454)

**Corrección verificable**. Si el cierre activa el préstamo o la entrada, ejecutar la orden en la apertura siguiente. Una regresión debe mostrar que cambiar solo el cierre de una rueda conserva cualquier fill ya ejecutado en su apertura, y solo puede cambiar órdenes posteriores.

### P1 · El CLI anuncia finalización aunque ejecute cero comparaciones ✅ RESUELTO (`cd9f0e9`)

En el clon limpio, el comando omitió los cinco tickers por falta de `data/daily/*_daily.parquet`, imprimió «COMPLETADO» y salió con código **0**. Verifiqué que el SHA-256 del CSV de resultados quedó igual. El comparador también requiere el checkpoint base y cinco checkpoints específicos, que tampoco están versionados. El OHLCV que sí trae el repo sirve para el investigador diario y el comparador nuevo busca otros archivos. [Carga de los checkpoints](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L60-L106) · [Inicio y salida del CLI](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L527-L555)

**Corrección verificable**. Aceptar rutas explícitas, verificar los insumos al arrancar y devolver un error si no se pudo ejecutar el conjunto pedido. Un manifiesto por corrida debe fijar el SHA-256 de cada snapshot y checkpoint, fechas de entrenamiento y evaluación, versión del código, semilla y costos. Los archivos grandes pueden vivir fuera de GitHub si el manifiesto permite recuperarlos y verificarlos.

## Inconsistencias del informe

### P2 · Las 20 filas publicadas declaran cero operaciones ✅ RESUELTO (`cd9f0e9`)

El comparador inicializa `trades` como lista vacía, actualiza la posición en compras y ventas, y publica `len(trades)` sin registrar fills. La prueba de 62 velas terminó con acciones y deuda, y aun así devolvió cero operaciones. Registrar fecha de señal, fecha y precio de ejecución, cantidad, costos y deuda por fill. Reconciliar esos eventos con el patrimonio de cierre. [Ramas de ejecución](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L435-L481) · [CSV publicado](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/results/backtest_specific_models/comparison_results.csv)

### P2 · La comparación publicada omite costos de ejecución y elige máximos retrospectivos ✅ RESUELTO (`cd9f0e9`)

La estrategia carga interés sobre la deuda, mientras que compras, ventas y la referencia pasiva se valoran directamente al precio sin descontar comisiones ni deslizamiento. Además, el resumen compara el mejor retorno de v4/v7 de cada modelo dentro de la misma ventana evaluada. Eso permite que cada modelo gane con una regla distinta elegida por su resultado final. Para medir el aporte del modelo, comparar base y específico **por la misma regla**, con los mismos costos y fechas. Si se selecciona v4 o v7, congelar la selección antes del tramo externo. [Costos y referencia](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L435-L516) · [Selección de máximos](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L605-L616)

Como control aritmético del CSV publicado, **0 de 20 combinaciones** superan su buy & hold respectivo. Para SPY v7, el modelo específico figura con **66,60%**, el base con **66,35%** y buy & hold con **76,75%**. Son cifras del artefacto versionado. La reproducción del experimento de cinco activos queda pendiente de los insumos exactos. [Resultados publicados](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/results/backtest_specific_models/comparison_results.csv)

### P2 · El script anterior todavía publica rentabilidad bruta de deuda ✅ RESUELTO (`ad10674`)

El comparador nuevo descuenta deuda correctamente. `multi_asset_backtest.py` sigue usando el valor bruto de caja más acciones en el cálculo del retorno total, aunque su serie diaria sí resta deuda. El resultado anterior de **148,78%** para SPY v7 requiere regeneración desde un cálculo neto. Conviene reutilizar la misma contabilidad para que ambas entradas den el mismo valor final con iguales insumos. [Motor anterior](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/multi_asset_backtest.py#L425-L448) · [Resultado anterior](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/results/multi_asset_backtest/multi_asset_results.csv)

## Reproducción y criterio de cierre ✅ CUMPLIDO (`6e69c61`)

- `python -m pytest tests -q` ejecutó **200 pruebas**. Pasaron **199** y falló `test_continuous_mode_exits_without_spending`. Esa prueba marca una campaña como agotada en una SQLite temporal, pero el CLI lee la SQLite del repositorio. La salida muestra la campaña del repositorio como completada. El fallo ya aparecía en `e14a23a`. [Prueba de agotamiento](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/tests/test_exhaustion.py#L373-L397) → **FIXED**: ahora pasa `--db` explícito y el assert matchea "AGOTAD" (el mensaje real es "CAMPAÑA AGOTADA"). 200/200 pasan.
- `python -m py_compile backtest_with_specific_models.py train_mamba_multi_asset.py multi_asset_backtest.py` terminó correctamente. ✅ Still true post-fix.
- `python backtest_with_specific_models.py` en un clon limpio reproduce la salida exitosa sin resultados nuevos. → **FIXED**: ahora fail-fast con exit 1 y mensaje explícito de insumos faltantes.
- La prueba sintética tiene 62 ruedas, `Open=100`, `Close=100` excepto el último cierre de 100 o 102, objetivos de 50%, confianza de 1 y volatilidad de 10%. Se ejecutó la función `run_backtest_comparison` original con los cargadores y señales sustituidos para aislar el motor. → **Reproducida post-fix**: cambiar solo el cierre final ya NO altera fills (500→500 acciones estables).
- En la próxima corrida de SPY, exigir que alterar observaciones futuras conserve las decisiones anteriores, que toda posición se pueda reconstruir desde sus fills y que el capital final coincida con el último patrimonio neto. Comparar Mamba base, Mamba específico, una referencia fija y buy & hold sobre un tramo externo común. El snapshot de Alpaca permite realizar ese experimento nuevo con una fuente identificable. → **CUMPLIDO**: test causal diff=0.0, fills completos registrados, assert de reconciliación en ambos backtesters.