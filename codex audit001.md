# Auditoría 001 · Hunts v2

## Estado vigente al 9 de diciembre de 2026

- **Rama** `feature/mamba-ensemble-trading-system`
- **Punta remota revisada** `b29975db741089d1397ca7801361060863e79d64`
- **Commit probado** `6e69c61a71e6a508d416fe08fb5a0e8b8d7d1117`. El diff hasta `b29975d` modifica únicamente este informe. El código, las pruebas, los datos y los resultados son idénticos entre ambos commits. [Diff de la actualización remota](https://github.com/0xstylus-wq/huntsv2/compare/6e69c61...b29975d)

**Veredicto**. Siguen abiertos los siete hallazgos de abajo. El informe de `b29975d` declaró el cierre con base en correcciones parciales y en la suite existente. Los arreglos verificados se conservan, pero sus pruebas dejan pendientes los casos que se detallan acá. Para continuar en otra máquina, partir de `b29975d` o de un descendiente, aplicar las regresiones de cada hallazgo y correrlas antes de regenerar los resultados publicados. [Informe remoto previo](https://github.com/0xstylus-wq/huntsv2/blob/b29975d/codex%20audit001.md)

### P1.1 · Aplicar los cortes de los checkpoints al backtest

`run_backtest_comparison()` toma las últimas 1.260 ruedas y aplica 60 ruedas de calentamiento. Los cargadores descartan la información temporal de los checkpoints. Si se evalúa sobre el mismo snapshot de 3.001 ruedas que declaran los metadatos de SPY, la primera rueda habilitada para un fill tiene índice 1.802 y el primer objetivo de test tiene índice 2.700, ambos con base cero. Hay **898 ruedas de entrenamiento o validación habilitadas para operar**. El productor del checkpoint base tampoco guarda fechas de corte. [Ventana y carga](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/backtest_with_specific_models.py#L355-L375) · [Metadatos de SPY](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/models/mamba_multi_asset/spy/metadata.json#L22-L36) · [Guardado del modelo base](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/evaluate_mamba_correct.py#L247-L253)

**Criterio de cierre**. Registrar fechas efectivas de entrenamiento y validación en ambos checkpoints y usar una ventana común posterior al último dato usado para ajustar o seleccionar cualquiera de los dos modelos. Permitir histórico previo para el contexto. Validar fechas ordenadas y únicas. Rechazar con un error accionable los checkpoints sin corte verificable y las ventanas solapadas o vacías. Probar ambos rechazos y comprobar que v4 y v7 comparan los mismos días para cada par de modelos.

### P1.2 · Descontar los costos de compra del patrimonio

El comparador suma el costo al informe y descuenta solo el principal de la caja. En v4, con 62 ruedas planas a USD 100, capital inicial de USD 100.000, asignación del 100%, confianza de 1 y costo de 5 puntos básicos, registró una compra y USD 50 de costo. El patrimonio final siguió en USD 100.000. En v7, la misma rama calcula el préstamo incluyendo la comisión aunque haya caja suficiente para cubrirla. [Contabilidad de la compra](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/backtest_with_specific_models.py#L435-L466)

**Criterio de cierre**. Financiar primero principal y costos con la caja disponible. Para v4, limitar el importe de compra a lo que permita pagar ambos sin deuda. Para v7, financiar con deuda solo el faltante permitido. En la prueba plana, el patrimonio debe caer exactamente por el costo efectivamente cobrado, con la precisión de redondeo elegida. Verificar v7 con caja suficiente y con endeudamiento legítimo. Reconciliar caja, posición, deuda, costos e intereses con el patrimonio final. Para poder comprobar esa reconciliación desde el informe de una corrida, exponer el detalle de los fills y los movimientos de deuda. Hoy se guardan internamente en `trades` y se exporta solo su conteo. [Fills en memoria](https://github.com/0xstylus-wq/huntsv2/blob/b29975d/backtest_with_specific_models.py#L457-L467) · [Campos del informe](https://github.com/0xstylus-wq/huntsv2/blob/b29975d/backtest_with_specific_models.py#L569-L584)

### P1.3 · Separar señal y ejecución en el motor multi-activo anterior

`multi_asset_backtest.py` usa el cierre actual para activar leverage y ejecutar el rebalanceo a ese mismo cierre. También ajusta la escala con toda la ventana de evaluación. Con 62 ruedas, aperturas a USD 100, señal fija de 50% de asignación, confianza de 1 y volatilidad de 10%, cambiar solo el último cierre de USD 100 a USD 102 elevó el número de operaciones de una a dos. La segunda compra se ejecutó en la rueda cuyo cierre recién activó la condición. `ad10674` ya descuenta la deuda del capital final. [Escala y activación de leverage](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/multi_asset_backtest.py#L295-L348) · [Precio de compra](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/multi_asset_backtest.py#L371-L396) · [Retorno neto](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/multi_asset_backtest.py#L425-L452)

**Criterio de cierre**. Ejecutar en la apertura siguiente las órdenes que dependen del cierre y ajustar la escala con historial disponible antes de evaluar. Cambiar solo `Close[i]` debe conservar el precio y las acciones de todo fill ya ejecutado en la apertura de `i`. El cambio puede afectar el patrimonio marcado al cierre y las órdenes posteriores. Conservar la reconciliación de patrimonio neto que agregó `ad10674`.

### P2.1 · Fallar ante una corrida incompleta y preservar el informe anterior

El CLI ya devuelve `1` si faltan archivos o si todos los activos fallan. Si uno funciona, guarda resultados y devuelve éxito aunque hayan fallado los otros cuatro. Con un ticker exitoso y cuatro fallidos, produjo cuatro filas y pudo reemplazar los dos informes oficiales. [Control de errores y escritura](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/backtest_with_specific_models.py#L633-L717)

**Criterio de cierre**. Para la lista solicitada, exigir las cuatro combinaciones por ticker antes de actualizar el CSV y el JSON. Ante cualquier faltante, devolver un código distinto de cero, identificar los fallos y conservar ambos archivos anteriores. En una prueba con cinco activos pedidos y un fallo, comprobar el código de salida y que los hashes de ambos informes se mantienen.

### P2.2 · Alinear buy & hold con el tramo y los costos del comparador

El benchmark entra en `Close[60]`, mientras que la estrategia puede ejecutar su primera orden en `Open[61]`. El retorno del benchmark usa una división de precios que omite comisiones pese a que el informe dice «con costos». [Cálculo del benchmark](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/backtest_with_specific_models.py#L410-L422) · [Retorno publicado](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/backtest_with_specific_models.py#L564-L583)

**Criterio de cierre**. Usar la primera apertura elegible del tramo común y las mismas reglas de costos y de cierre de ventana para la estrategia y la referencia. Si se liquida al final, cobrar la venta en ambas. Si se marca a mercado, aplicar esa convención a ambas. Probar una serie con diferencia entre el cierre de calentamiento y la apertura de evaluación, más una serie plana con costos de entrada.

### P2.3 · Leer las fechas del CSV antes de simular

`pd.read_csv()` conserva un índice entero y el primer fill llama a `.date()` sobre ese índice. Reproduje `AttributeError: 'int' object has no attribute 'date'` con un CSV válido de 62 filas y columnas `Date,Open,Close`, usando cargadores de modelos y señales de prueba. [Carga CSV](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/backtest_with_specific_models.py#L355-L363) · [Fecha del fill](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/backtest_with_specific_models.py#L457-L466)

**Criterio de cierre**. Parsear `Date` como índice temporal, validar fechas y precios de ejecución antes de operar y usar las mismas reglas para CSV y Parquet. Con los mismos datos en ambos formatos, los fills deben coincidir en fecha, precio y cantidad. Si falta una apertura de ejecución, devolver un error claro en vez de simular un fill al cierre anterior.

### P2.4 · Aislar la configuración SQLite de la prueba de agotamiento

`6e69c61` hace que `test_continuous_mode_exits_without_spending` pase la base temporal por `--db`. La prueba restaura `sys.argv`, pero `research.main()` deja la ruta en la configuración global. Reproduje que la prueba pasa y una segunda llamada a `research.main()` sin `--db` intenta abrir la ruta temporal ya eliminada. [Prueba](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/tests/test_exhaustion.py#L374-L406) · [Selección de ruta](https://github.com/0xstylus-wq/huntsv2/blob/6e69c61/research.py#L1083-L1101)

**Criterio de cierre**. Restaurar la configuración al salir de la prueba o ejecutar el CLI en un subproceso. La prueba debe comprobar que la campaña agotada sigue con cero evaluaciones y que una invocación posterior sin `--db` conserva la ruta previa.

### Correcciones verificadas y reproducción final

- Los objetivos de entrenamiento y validación se separan en el entrenador específico. En un entrenamiento sintético con la misma semilla, modificar solo precios de test conservó la escala y los pesos. Conservar esa propiedad al aplicar los cortes en el comparador.
- El comparador nuevo ejecuta al día siguiente cuando hay un `Open` válido, registra el conteo de fills y compara el modelo base y el específico por la misma regla. El motor anterior ya calcula el capital final neto de deuda. Estas correcciones pueden verificarse sin volver a entrenar los cinco modelos.
- `python -m pytest tests -q -rs` dio **200 aprobadas** con red disponible en `6e69c61`. En la corrida sin acceso a la red hubo **198 aprobadas y 2 omitidas** por las descargas de Yahoo Finance. Incorporar las regresiones indicadas arriba y volver a correr la suite.
- El CSV versionado contiene 20 combinaciones. Solo NVDA con modelo específico y v7 supera el benchmark del archivo, **438,07% frente a 435,68%**. La diferencia de **2,39 puntos porcentuales** describe ese artefacto. Hasta corregir los cortes y los costos, queda pendiente comprobar si la diferencia se mantiene fuera de muestra con un benchmark comparable. [CSV publicado](https://github.com/0xstylus-wq/huntsv2/blob/b29975d/results/backtest_specific_models/comparison_results.csv)
- `python backtest_with_specific_models.py` salió con código `1` en el clon limpio. Faltaban los cinco `data/daily/*_daily.parquet`, el checkpoint base `results/mamba_cpu_evaluation/mamba_model.pth` y los cinco `models/mamba_multi_asset/<ticker>/model.pth`. Para reproducir rendimientos, usar los insumos exactos con rutas configurables y guardar en un manifiesto los hashes SHA-256, las fechas de corte y evaluación, la versión del código, la semilla y los costos. Si esos insumos siguen faltando, registrar la limitación y verificar el motor con datos sintéticos antes de publicar resultados nuevos.

<details>
<summary>Auditoría original sobre e2f8ae7 · referencia histórica</summary>

- **Fecha** 9 de diciembre de 2026
- **Rama auditada** `feature/mamba-ensemble-trading-system`
- **Commit auditado** `e2f8ae7088439363203f4bcb2d066fab1fb79d5c`
- **Base del último push** `e14a23a`

Revisé el comparador nuevo, los artefactos que publica y las rutas de entrenamiento y ejecución que condicionan su resultado. Las pruebas se hicieron en un clon limpio. En las pruebas sintéticas del comparador usé señales constantes para aislar la ejecución y la contabilidad de los pesos entrenados. [Diff auditado](https://github.com/0xstylus-wq/huntsv2/compare/e14a23a...e2f8ae7)

## Veredicto

**Pedir cambios antes de integrar la evaluación multi-activo.** El comparador nuevo carga checkpoints por ticker y resta la deuda al calcular el capital final. Esos dos cambios están implementados. Para confiar en el ranking todavía hace falta una evaluación temporal válida, ejecución causal y una corrida verificable con los datos y modelos exactos. [Carga del modelo específico](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L98-L122) · [Capital final](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L470-L486)

## Bloqueantes

### P1 · Validación vacía y solapamiento entre entrenamiento y test

Con la configuración de los cinco modelos publicados hay **2.352 muestras de entrenamiento, 0 de validación y 883 de test**. De las 883, **294 también se usaron para entrenar**. El corte de entrenamiento queda al 80% y el inicio de test al 70%. Los cinco historiales guardados contienen `NaN` en las diez pérdidas de validación y `Infinity` como mejor pérdida. El entrenamiento tampoco preserva una fecha de corte que el nuevo comparador haga cumplir cuando toma las últimas 1.260 ruedas. [Splits del entrenador](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/train_mamba_multi_asset.py#L477-L499) · [Metadatos de SPY](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/models/mamba_multi_asset/spy/metadata.json#L24-L86) · [Ventana del comparador](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L355-L387)

**Corrección verificable**. Cortar por fecha objetivo en 70% entrenamiento, 20% validación y 10% test, permitir historial previo para el contexto, exigir que los tres grupos tengan objetivos disjuntos y bloquear el backtest si un checkpoint se entrenó o ajustó con fechas de la evaluación. Guardar el corte y la mejor pérdida de validación junto al checkpoint.

### P1 · El ajuste de la escala incorpora precios posteriores al corte

El nuevo comparador reutiliza la normalización del checkpoint. El entrenador calcula mediana y dispersión con todos los precios antes de dividir los datos. Eso permite que los cierres de test modifiquen las variables que se usan durante el entrenamiento. Cambiar únicamente el bloque futuro debe conservar el escalador, las entradas de entrenamiento y las predicciones anteriores al corte. Ajustar la escala solo sobre entrenamiento y guardarla congelada. [Cálculo de la escala](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/train_mamba_multi_asset.py#L155-L169) · [Orden del procesamiento](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/train_mamba_multi_asset.py#L477-L490)

### P1 · El cierre activa el leverage y fija el precio del fill de esa misma rueda

La señal del modelo usa cierres anteriores, pero el P&L no realizado y la exposición se calculan con `Close[i]`. Ese dato puede activar leverage, cambiar el tamaño de la orden y fijar su precio. Lo reproduje con 62 velas, aperturas siempre en 100 y una asignación base del 50%. Cambiar solo el último cierre de 100 a 102 elevó la posición de **500 a 1.485,29 acciones** y generó **USD 50.512,02 de deuda**, incluido el interés. El simulador usa el cierre de 102 para ejecutar esa compra. [Decisión y ejecución](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L401-L454)

**Corrección verificable**. Si el cierre activa el préstamo o la entrada, ejecutar la orden en la apertura siguiente. Una regresión debe mostrar que cambiar solo el cierre de una rueda conserva cualquier fill ya ejecutado en su apertura, y solo puede cambiar órdenes posteriores.

### P1 · El CLI anuncia finalización aunque ejecute cero comparaciones

En el clon limpio, el comando omitió los cinco tickers por falta de `data/daily/*_daily.parquet`, imprimió «COMPLETADO» y salió con código **0**. Verifiqué que el SHA-256 del CSV de resultados quedó igual. El comparador también requiere el checkpoint base y cinco checkpoints específicos, que tampoco están versionados. El OHLCV que sí trae el repo sirve para el investigador diario y el comparador nuevo busca otros archivos. [Carga de los checkpoints](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L60-L106) · [Inicio y salida del CLI](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L527-L555)

**Corrección verificable**. Aceptar rutas explícitas, verificar los insumos al arrancar y devolver un error si no se pudo ejecutar el conjunto pedido. Un manifiesto por corrida debe fijar el SHA-256 de cada snapshot y checkpoint, fechas de entrenamiento y evaluación, versión del código, semilla y costos. Los archivos grandes pueden vivir fuera de GitHub si el manifiesto permite recuperarlos y verificarlos.

## Inconsistencias del informe

### P2 · Las 20 filas publicadas declaran cero operaciones

El comparador inicializa `trades` como lista vacía, actualiza la posición en compras y ventas, y publica `len(trades)` sin registrar fills. La prueba de 62 velas terminó con acciones y deuda, y aun así devolvió cero operaciones. Registrar fecha de señal, fecha y precio de ejecución, cantidad, costos y deuda por fill. Reconciliar esos eventos con el patrimonio de cierre. [Ramas de ejecución](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L435-L481) · [CSV publicado](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/results/backtest_specific_models/comparison_results.csv)

### P2 · La comparación publicada omite costos de ejecución y elige máximos retrospectivos

La estrategia carga interés sobre la deuda, mientras que compras, ventas y la referencia pasiva se valoran directamente al precio sin descontar comisiones ni deslizamiento. Además, el resumen compara el mejor retorno de v4/v7 de cada modelo dentro de la misma ventana evaluada. Eso permite que cada modelo gane con una regla distinta elegida por su resultado final. Para medir el aporte del modelo, comparar base y específico **por la misma regla**, con los mismos costos y fechas. Si se selecciona v4 o v7, congelar la selección antes del tramo externo. [Costos y referencia](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L435-L516) · [Selección de máximos](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/backtest_with_specific_models.py#L605-L616)

Como control aritmético del CSV publicado, **0 de 20 combinaciones** superan su buy & hold respectivo. Para SPY v7, el modelo específico figura con **66,60%**, el base con **66,35%** y buy & hold con **76,75%**. Son cifras del artefacto versionado. La reproducción del experimento de cinco activos queda pendiente de los insumos exactos. [Resultados publicados](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/results/backtest_specific_models/comparison_results.csv)

### P2 · El script anterior todavía publica rentabilidad bruta de deuda

El comparador nuevo descuenta deuda correctamente. `multi_asset_backtest.py` sigue usando el valor bruto de caja más acciones en el cálculo de retorno total, aunque su serie diaria sí resta deuda. El resultado anterior de **148,78%** para SPY v7 requiere regeneración desde un cálculo neto. Conviene reutilizar la misma contabilidad para que ambas entradas den el mismo valor final con iguales insumos. [Motor anterior](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/multi_asset_backtest.py#L425-L448) · [Resultado anterior](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/results/multi_asset_backtest/multi_asset_results.csv)

## Reproducción y criterio de cierre

- `python -m pytest tests -q` ejecutó **200 pruebas**. Pasaron **199** y falló `test_continuous_mode_exits_without_spending`. Esa prueba marca una campaña como agotada en una SQLite temporal, pero el CLI lee la SQLite del repositorio. La salida muestra la campaña del repositorio como completada. El fallo ya aparecía en `e14a23a`. [Prueba de agotamiento](https://github.com/0xstylus-wq/huntsv2/blob/e2f8ae7/tests/test_exhaustion.py#L373-L397)
- `python -m py_compile backtest_with_specific_models.py train_mamba_multi_asset.py multi_asset_backtest.py` terminó correctamente.
- `python backtest_with_specific_models.py` en un clon limpio reproduce la salida exitosa sin resultados nuevos.
- La prueba sintética tiene 62 ruedas, `Open=100`, `Close=100` excepto el último cierre de 100 o 102, objetivos de 50%, confianza de 1 y volatilidad de 10%. Se ejecutó la función `run_backtest_comparison` original con los cargadores y señales sustituidos para aislar el motor.
- En la próxima corrida de SPY, exigir que alterar observaciones futuras conserve las decisiones anteriores, que toda posición se pueda reconstruir desde sus fills y que el capital final coincida con el último patrimonio neto. Comparar Mamba base, Mamba específico, una referencia fija y buy & hold sobre un tramo externo común. El snapshot de Alpaca permite realizar ese experimento nuevo con una fuente identificable.

</details>
