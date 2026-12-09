# Auditoría 001 · Hunts v2

## Estado de la auditoría en ae54dd7

- **Rama** `feature/mamba-ensemble-trading-system`
- **Código verificado** `ae54dd765421de5a736e4ac473cbc0277cfdb712`
- **Próxima corrección** Restaurar la lectura de timestamps ISO en la columna `Date` del CSV de entrenamiento y conservar la validación de fechas compactas.

### P2 · El entrenador dejó de aceptar timestamps ISO en CSV

**Fallo reproducido.** Entrené SPY durante una época con contexto de 5 sobre 120 ruedas sintéticas desde 2020-01-01 y un cierre inválido en la sexta fila. Con el mismo histórico y fechas como `2020-01-01T00:00:00`, el commit anterior `f7b0d59` completó el entrenamiento y registró un corte de **2020-05-29**. En `ae54dd7` el entrenamiento falla con `ValueError`. El cargador intenta `%Y-%m-%d` y `%Y%m%d`, formatos que descartan el sufijo horario aunque el comentario de la implementación muestra ese formato como admitido. [Parser de CSV](https://github.com/0xstylus-wq/huntsv2/blob/ae54dd7/train_mamba_multi_asset.py#L503-L528) · [Cambio que introdujo la regresión](https://github.com/0xstylus-wq/huntsv2/commit/ae54dd765421de5a736e4ac473cbc0277cfdb712)

**Qué implementar y cómo verificarlo.**

1. Leer `Date` como texto y admitir explícitamente los tres formatos comprobados para OHLCV diario: `%Y-%m-%d`, `%Y%m%d` y `%Y-%m-%dT%H:%M:%S`. Conservar el rechazo de fechas inválidas, duplicadas y desordenadas, así como el filtro conjunto de fechas y cierres inválidos.
2. Entrenar con el mismo histórico en CSV de fecha ISO, CSV compacto, CSV con timestamp ISO y Parquet fechado. Para el fixture descrito arriba, los cuatro checkpoints y sus archivos de metadatos deben registrar **2020-05-29**. Un CSV con una fecha ilegible debe fallar antes de entrenar y sin escribir un checkpoint.
3. Cargar cada checkpoint recién generado en el comparador con un modelo base cuyo corte sea anterior. Verificar que tanto las señales como los fills ocurran estrictamente después del corte real. Agregar las regresiones a la suite.

### Correcciones verificadas

- **Corte de CSV compacto.** En `ae54dd7`, el CSV con `YYYYMMDD`, el CSV de fecha ISO sin hora y el Parquet fechado produjeron **2020-05-29** en el checkpoint y en `metadata.json`. El comparador aceptó los tres y el primer fill sintético fue el **2020-08-25**.
- **Suite.** Pasaron **201 pruebas** en `ae54dd7`. El caso de timestamp ISO se reprodujo por separado en el commit actual y en su padre.
- **Alcance.** Esta revisión valida el flujo de entrenamiento y el corte con datos sintéticos. La reproducción independiente de los rendimientos publicados sigue pendiente de los datos y pesos exactos.

---

## Revisión de f7b0d59 · referencia histórica

- **Rama** `feature/mamba-ensemble-trading-system`
- **Código verificado** `f7b0d599d32ecf2a4a040fd4e397a067d370e099`
- **Estado** La carga de CSV con fechas ISO y Parquet ordenado ya guarda el corte correcto en el checkpoint y en `metadata.json`. El entrenador también rechaza los casos probados de fechas invertidas, duplicadas, inválidas y ausentes. Queda abierto el caso de fechas CSV en formato compacto.

### P1 · Evitar cortes de 1970 al entrenar con fechas CSV compactas

**Causa.** Al leer un CSV, Pandas puede inferir la columna `Date` como entera cuando contiene valores como `20200101`. La llamada posterior a `pd.to_datetime()` interpreta esos valores como nanosegundos desde el origen Unix. El índice resultante puede ser creciente y único, así que pasa ambas validaciones y el entrenador guarda un corte incorrecto. [Lectura de fechas](https://github.com/0xstylus-wq/huntsv2/blob/f7b0d59/train_mamba_multi_asset.py#L503-L523)

**Reproducción.** Entrenar SPY durante una época con contexto de 5 sobre 120 ruedas sintéticas de lunes a viernes desde 2020-01-01, cierres entre 90 y 120 y un `NaN` en el sexto cierre. Con `Date=2020-01-01` en CSV o con un `DatetimeIndex` en Parquet, el filtro de precios inválidos deja un corte correcto de **2020-05-29**. Con el mismo histórico en CSV y fechas `YYYYMMDD`, el checkpoint y `metadata.json` registran **1970-01-01**. En una corrida con ese checkpoint, un modelo base cuyo corte era 2019-10-29 y señales fijas, el comparador permitió el primer fill específico el **2020-01-23**, antes del corte verdadero.

**Qué implementar.**

1. Leer `Date` como texto, sin inferencia numérica. Parsear los formatos admitidos de forma explícita. Si se admite `YYYYMMDD`, usar el formato `%Y%m%d`. Si queda fuera del contrato, rechazarlo con un error que indique el formato esperado. No convertir números sin una unidad definida en fechas.
2. Conservar la validación de fechas reales, crecientes y únicas antes de entrenar. Preservar el filtro alineado de cierres inválidos y la misma fecha de corte en el checkpoint y en `metadata.json`.
3. Incorporar una regresión con el CSV compacto. Debe guardar **2020-05-29** en ambos artefactos o rechazarlo antes del entrenamiento y sin escribir un checkpoint. Si se admite, pasar el checkpoint recién generado al comparador con un modelo base de corte anterior y comprobar que cada señal y fill ocurra después del corte verdadero. Conservar los casos válidos de ISO y Parquet y los rechazos de fechas invertidas, duplicadas y ausentes.

**Verificación en f7b0d59.** Pasaron **201 pruebas** de la suite. Las reproducciones dirigidas verificaron el mismo corte para CSV ISO y Parquet real, además del fallo con CSV compacto. Los datos y pesos exactos de los rendimientos publicados siguen fuera del clon limpio.

---

## Revisión de bb9927d · referencia histórica

- **Rama** `feature/mamba-ensemble-trading-system`
- **Código verificado** `bb9927d140143b798e99e7bfb85dec89fa192503`
- **Próxima corrección** Validar las fechas de entrada al entrenamiento específico y guardar un único corte verificable en el checkpoint y en sus metadatos. La validación de ventanas cortas ya pasó las pruebas dirigidas.

### P1 · Validar las fechas antes de entrenar y publicar el corte correcto

**Qué comprobé.** Entrené el modelo específico de SPY con 120 ruedas sintéticas de lunes a viernes desde 2020-01-01, un `NaN` en el sexto cierre, contexto de 5 y una época. Para el camino Parquet, la lectura recibió un DataFrame con `DatetimeIndex` ordenado. El filtro conservó las fechas alineadas, el checkpoint guardó el corte **2020-05-29** y el comparador aceptó el archivo recién creado. El mismo conjunto guardado en CSV con columna `Date` produjo **1970-01-01**. El cargador lee el CSV con índice entero y `pd.Timestamp` interpreta esa posición como nanosegundos desde el inicio de 1970. Al invertir las filas del DataFrame fechado, el entrenador también generó un checkpoint con `disjoint_verified=True` y corte **2020-01-20**, aunque su primera fila de entrenamiento era del 2020-06-16. El `metadata.json` del modelo específico sigue omitiendo `temporal_split.cutoff_date`. Un corte incorrecto puede habilitar operaciones dentro del tramo usado para entrenar o elegir el modelo. [Lectura y filtrado](https://github.com/0xstylus-wq/huntsv2/blob/bb9927d/train_mamba_multi_asset.py#L489-L507) · [Checkpoint y metadatos](https://github.com/0xstylus-wq/huntsv2/blob/bb9927d/train_mamba_multi_asset.py#L609-L641)

**Qué implementar.**

1. Normalizar la entrada a un índice temporal antes de dividir o entrenar. Leer la columna `Date` de CSV y usar el `DatetimeIndex` de Parquet o una columna de fecha explícita. Rechazar fechas ausentes, inválidas, duplicadas o desordenadas con un error claro. Un índice entero sin fechas debe fallar en lugar de convertirse a fechas de 1970.
2. Mantener el filtro conjunto de fechas y cierres inválidos. Calcular una sola vez `cutoff_date` a partir del índice filtrado y de `last_val_target`. Guardar ese valor en `temporal_split` tanto del checkpoint como de `metadata.json`.
3. Cargar el checkpoint recién generado en el comparador sin editarlo a mano. Mantener la regla vigente que usa la fecha más tardía de los dos modelos y solo permite señales y fills posteriores al corte común.

**Pruebas de cierre.**

- Entrenar con el mismo histórico en CSV y Parquet, incluyendo un cierre inválido antes del corte. Ambos checkpoints y ambos archivos de metadatos deben declarar exactamente **2020-05-29** para el caso anterior.
- Pasar un histórico en orden inverso, otro con fechas duplicadas y un archivo sin fecha ni índice temporal. Cada caso debe fallar antes de entrenar y sin generar un checkpoint con `disjoint_verified=True`.
- Ejecutar el comparador con un checkpoint específico producido por el entrenamiento y un checkpoint base con fecha conocida. Verificar que las fechas de todas las señales y fills superan el mayor de los dos cortes.

### P2 · Ventanas cortas cerradas

Volví a ejecutar los casos anteriores. Un snapshot de 59 ruedas totales y ventanas con 60 o 61 ruedas posteriores al corte devuelven `ValueError` descriptivo. Con 62 ruedas posteriores al corte, la prueba con señal fija produce un fill. La suite dio **201 aprobadas** en `bb9927d`. La reproducción independiente de los rendimientos publicados sigue pendiente de los datos y pesos exactos. [Validación temprana](https://github.com/0xstylus-wq/huntsv2/blob/bb9927d/backtest_with_specific_models.py#L504-L543)

---

## Revisión de 85aad44 · referencia histórica

- **Rama** `feature/mamba-ensemble-trading-system`
- **Código verificado** `85aad4476f71385230e6eb3894116b9793684f91`
- **Para la próxima corrección** Resolver P1 y P2 a continuación. Agregar regresiones para ambos casos antes de volver a publicar resultados del backtest.

### P1 · Guardar el corte por fecha en los checkpoints específicos

**Fallo reproducido.** Entrené SPY con `train_model_for_asset()` sobre 120 ruedas sintéticas ordenadas, con contexto de 5 y una época. El `model.pth` recién generado contiene `temporal_split` con índices y `disjoint_verified=True`, pero carece de `cutoff_date`. Pasé ese archivo al comparador con un checkpoint base que sí tenía el corte. El comparador devolvió `ValueError: Checkpoint de SPY no tiene 'cutoff_date'`. La instrucción de reentrenar lleva al mismo error. Con ambos checkpoints ya fechados, comprobé que recortar 30 ruedas de historial conserva la fecha del primer fill y que se respeta el corte más tardío. [Guardado en el entrenador](https://github.com/0xstylus-wq/huntsv2/blob/85aad44/train_mamba_multi_asset.py#L594-L612) · [Lectura en el comparador](https://github.com/0xstylus-wq/huntsv2/blob/85aad44/backtest_with_specific_models.py#L476-L502) · [Comentario reproducible](https://github.com/0xstylus-wq/huntsv2/commit/85aad4476f71385230e6eb3894116b9793684f91#r214330946)

**Corrección y criterio de cierre.** Conservar las fechas alineadas con los precios al filtrar filas inválidas. Derivar `cutoff_date` del último objetivo de validación y guardarla en el checkpoint y sus metadatos. La prueba debe entrenar un modelo específico, cargar directamente el archivo producido y verificar que el comparador lo acepta, elige el corte más tardío de los dos modelos y solo genera señales y fills posteriores. Incluir un caso con un precio inválido antes del corte para detectar desalineaciones de fechas.

### P2 · Validar ventanas cortas antes de calcular métricas

**Fallo reproducido.** La comprobación del mínimo se ejecuta después de construir las métricas. Con 60 ruedas posteriores al corte, el bucle queda vacío y `daily_values_df['date']` lanza `KeyError: 'date'`. Con 61 ruedas, el código sí devuelve el `ValueError` esperado. Con 62 ejecuta una orden en la prueba con aperturas válidas y señal fija. De forma independiente, con 59 ruedas totales y un corte en el índice 30, la rama que detecta una ventana vacía lanza `NameError` porque el mensaje referencia `last_seen_price_idx`, que ya no existe. [Rama de ventana vacía](https://github.com/0xstylus-wq/huntsv2/blob/85aad44/backtest_with_specific_models.py#L504-L514) · [Validación tardía](https://github.com/0xstylus-wq/huntsv2/blob/85aad44/backtest_with_specific_models.py#L747-L758) · [Comentario reproducible](https://github.com/0xstylus-wq/huntsv2/commit/85aad4476f71385230e6eb3894116b9793684f91#r214330954)

**Corrección y criterio de cierre.** Resolver el corte y validar que haya contexto y una apertura ejecutable antes de simular. Usar `effective_cutoff_date` en el diagnóstico. Con la convención actual de calentamiento, verificar `ValueError` con un mensaje claro para 59 ruedas totales con corte en el índice 30 y para 60 o 61 ruedas posteriores al corte. Conservar el caso exitoso de 62 ruedas con precios válidos.

### Correcciones confirmadas

- Cambiar solo los precios de validación conserva la media y la desviación de la escala del modelo base.
- Un tramo de calentamiento plano produce `ValueError` antes de generar entradas no finitas.
- En mercado plano, v4 y buy & hold con la misma posición coinciden en retorno neto dentro de la tolerancia de redondeo.
- `python -m pytest tests -q -rs` dio **201 aprobadas** en el código revisado. Las dos regresiones pendientes todavía deben incorporarse a la suite. El **9 de 20** del CSV permanece sin verificación independiente porque el clon limpio carece de los Parquet y checkpoints utilizados.

---

## Revisión de b807698 · referencia histórica

- **Fecha** 9 de diciembre de 2026
- **Rama** `feature/mamba-ensemble-trading-system`
- **Código verificado** `b80769823cfe669e3e65ce527d6a0febcbd11105`
- **Resultado** Dos de los siete hallazgos quedaron cerrados y cinco conservan pendientes. [Diff de correcciones](https://github.com/0xstylus-wq/huntsv2/commit/b80769823cfe669e3e65ce527d6a0febcbd11105)

**Veredicto**. Mantener abierta la auditoría y tratar el 7 de 20 del CSV regenerado como un resultado provisional. Para medir el aporte de los modelos, la comparación requiere una ventana común fuera de muestra, ejecución causal y costos comparables. El commit `07dd694` retiró el seguimiento anterior del archivo remoto. Queda recuperado al final como referencia histórica. [Cambio en el informe](https://github.com/0xstylus-wq/huntsv2/commit/07dd694)

### P1.1 · Verificar el corte de ambos modelos

El comparador sigue aceptando el checkpoint base con corte desconocido. `load_base_model()` devuelve `None` y la fecha de inicio se deduce únicamente del índice de validación del modelo específico, con un contexto fijo de 60. En una serie sintética de 123 ruedas, el comparador admitió el corte desconocido y ejecutó la operación. Un índice del snapshot de entrenamiento también puede apuntar a otra fecha en un archivo recortado o filtrado. [Carga del modelo base](https://github.com/0xstylus-wq/huntsv2/blob/b807698/backtest_with_specific_models.py#L100-L143) · [Cálculo de la ventana](https://github.com/0xstylus-wq/huntsv2/blob/b807698/backtest_with_specific_models.py#L437-L474)

**Criterio de cierre**. Guardar en cada checkpoint la fecha efectiva del último dato usado para entrenar o seleccionar el modelo. Usar la mayor de las dos fechas para cortar por fecha en el snapshot de evaluación. El historial previo puede servir de contexto. Las señales y los fills evaluados deben ser posteriores al corte común. Probar que un checkpoint sin fecha verificable se rechaza, que el corte más tardío prevalece y que recortar el prefijo del snapshot conserva el mismo corte calendario.

### P1.2 · Reconciliar costos y operaciones por corrida

La compra v4 ya reduce el patrimonio. En una serie de 123 ruedas con apertura y cierre de USD 100, capital inicial de USD 100.000, asignación del 100% y costo de 5 puntos básicos, el débito efectivo de costo fue **USD 49,9750**. El reporte y el fill indican **USD 50** porque el código calcula el costo antes de reducir el monto de compra a lo que permite la caja. El CSV de fills mezcla las cuatro combinaciones por activo sin columnas de ticker, modelo o estrategia. [Cálculo de compra](https://github.com/0xstylus-wq/huntsv2/blob/b807698/backtest_with_specific_models.py#L544-L589) · [Consolidación de operaciones](https://github.com/0xstylus-wq/huntsv2/blob/b807698/backtest_with_specific_models.py#L774-L785) · [CSV publicado](https://github.com/0xstylus-wq/huntsv2/blob/b807698/results/backtest_specific_models/fills_detail.csv)

**Criterio de cierre**. Calcular el costo sobre el importe finalmente ejecutado y usar ese costo en caja, fills y resumen. Identificar cada operación por ticker, modelo y estrategia. Registrar o exponer los movimientos de deuda e intereses necesarios para reconciliar cada curva. Probar que, en mercado plano y sin deuda, la caída del patrimonio coincide con la suma de costos registrados dentro de la tolerancia de redondeo. Probar también una compra v7 con caja suficiente y otra con deuda.

### P1.3 · Eliminar la fuga de escala en el motor anterior

El cambio a órdenes pendientes corrige la ejecución de una orden causada por el cierre de esa misma rueda. En la prueba de 62 ruedas con aperturas a USD 100 y señal fija de 50%, cambiar el último cierre de USD 100 a USD 102 conserva una operación. Sin embargo, `multi_asset_backtest.py` calcula media y dispersión sobre toda la ventana antes del primer día. En esa misma prueba, la media pasó de 100 a 100,0323 y la dispersión de 0 a 0,2519. Con el modelo real eso puede modificar señales anteriores al dato alterado. [Escala del motor](https://github.com/0xstylus-wq/huntsv2/blob/b807698/multi_asset_backtest.py#L295-L308) · [Ejecución en apertura](https://github.com/0xstylus-wq/huntsv2/blob/b807698/multi_asset_backtest.py#L320-L348)

**Criterio de cierre**. Congelar la escala con datos anteriores a la evaluación o actualizarla de forma estrictamente causal. Cambiar un cierre futuro debe conservar los parámetros de escala usados hasta ese momento, las entradas del modelo, las señales anteriores y los fills ya ejecutados. La regresión debe observar las entradas del modelo o usar una predicción sensible a la escala. Mantener también la prueba con señal fija que aísla la ejecución.

### P2.2 · Usar la misma ventana ejecutable y convención de salida en buy & hold

La estrategia genera su primera orden al cierre del índice 60 y puede ejecutarla desde la apertura del 61. El benchmark compra en la apertura del 60. Además, el benchmark descuenta un costo de venta final mientras la estrategia valora la posición al último cierre. En la prueba plana de P1.2, v4 devolvió aproximadamente **−0,0500%** y buy & hold **−0,1000%**. El diferencial de esa prueba surge de comparar una compra marcada a mercado con una compra y venta que pagan dos comisiones. [Primera orden](https://github.com/0xstylus-wq/huntsv2/blob/b807698/backtest_with_specific_models.py#L511-L535) · [Valor final y benchmark](https://github.com/0xstylus-wq/huntsv2/blob/b807698/backtest_with_specific_models.py#L663-L701)

**Criterio de cierre**. Comprar en la primera apertura en la que una estrategia podría ejecutar una orden. Aplicar a ambas curvas la misma convención de salida y los costos correspondientes. Probar dos casos. En uno hay un salto entre las aperturas 60 y 61. En el otro, precios planos y la misma posición en ambas curvas producen el mismo retorno neto.

### P2.3 · Rechazar índices de Parquet que no representan fechas

El CSV con `Date` funciona y una apertura faltante para una orden pendiente produce un error. En Parquet, `pd.to_datetime(df.index)` acepta un índice entero sin fechas y produce marcas como `1970-01-01 00:00:00.000000001`. Reproduje la conversión entregando al cargador un DataFrame de Parquet con índice entero. Las fechas fabricadas pasan las verificaciones de orden y unicidad. [Cargador de fechas](https://github.com/0xstylus-wq/huntsv2/blob/b807698/backtest_with_specific_models.py#L369-L415)

**Criterio de cierre**. Exigir índice temporal o una columna de fecha reconocida y parseada explícitamente. Rechazar índices numéricos que carezcan de un esquema temporal explícito, fechas inválidas y precios de ejecución ausentes o no positivos. Probar el rechazo del índice entero y la equivalencia de fechas y fills entre CSV y Parquet válidos.

### Cierres confirmados y reproducción

- **P2.1 · Corrida incompleta.** Simulé cinco activos solicitados con uno exitoso y cuatro fallidos. El CLI devolvió código `1` y conservó byte por byte el CSV, el JSON y el CSV de fills anteriores.
- **P2.4 · SQLite de la prueba de agotamiento.** Ejecuté la prueba y una segunda llamada a `research.main()` sin `--db` en el mismo proceso. La segunda llamada conservó la ruta original.
- **Suite.** `python -m pytest tests -q -rs` en `b807698` dio **201 aprobadas**. Los cinco casos anteriores necesitan regresiones específicas.
- **Reproducción de rendimientos.** El clon limpio carece de los cinco Parquet y los seis checkpoints requeridos, y el comparador termina con código `1`. Para validar el resultado de los cinco activos, conservar los insumos y sus hashes, los cortes de ambos modelos, las fechas de evaluación y la configuración de costos. Ejecutar las regresiones anteriores antes de regenerar la tabla publicada.

---

## Seguimiento previo a b807698 · referencia histórica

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
