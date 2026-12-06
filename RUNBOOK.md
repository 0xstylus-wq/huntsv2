# Hunts v2 · Runbook del sistema de descubrimiento experimental

## Requisitos previos

```bash
# Crear entorno virtual (Python 3.14+)
python3.14 -m venv .venv
source .venv/bin/activate

# Instalar dependencias
pip install -r requirements-research.txt
```

## Ejecución completa (primera vez)

```bash
# 1. Verificar que las pruebas pasan
python -m unittest discover -s tests -v

# 2. Inicializar campaña y ejecutar primer lote (50 evaluaciones)
python research.py run --campaign spy_daily_v1 --max-evals 50

# 3. Reanudar y completar la grilla (950 evaluaciones restantes)
python research.py resume --campaign spy_daily_v1 --max-evals 950

# 4. Generar reporte final
python research.py report --campaign spy_daily_v1 --output data/spy_daily_v1_report_final.json

# 5. Selección walk-forward (2019-2025)
python research.py walkforward --campaign spy_daily_v1 --output data/spy_daily_v1_walkforward.json
```

## Comandos disponibles

### `run` - Inicializa y ejecuta una campaña

```bash
python research.py run --campaign <nombre> --max-evals <N>
```

- Si la campaña no existe, la inicializa con la grilla completa (100 configs × 10 ventanas = 1000 evaluaciones).
- Ejecuta hasta N evaluaciones pendientes.
- Guarda estado en `data/research.db` para reanudación.

### `resume` - Reanuda una campaña interrumpida

```bash
python research.py resume --campaign <nombre> --max-evals <N>
```

- Continúa desde donde quedó la campaña.
- Útil si el proceso se interrumpió o se quiere ejecutar en lotes.

### `report` - Genera reporte de una campaña

```bash
python research.py report --campaign <nombre> [--output <archivo.json>]
```

- Muestra estadísticas, ranking exploratorio y evaluaciones fallidas.
- Si se pasa `--output`, guarda el reporte completo en JSON.

### `walkforward` - Selección walk-forward año por año

```bash
python research.py walkforward --campaign <nombre> [--output <archivo.json>]
```

- Para cada año 2019-2025, selecciona la mejor configuración basada en los 3 años previos.
- Reporta retorno de test, exceso vs train y drawdown máximo.

## Estructura de datos

### Snapshot OHLCV con volumen

```
data/spy_ohlcv_adjusted_2016_2025.csv
```

- Rango: 2015-12-31 → 2025-12-31 (2515 sesiones)
- Columnas: Date, Open, High, Low, Close, Volume
- Ajustes: OHLC escalado por factor de ajuste diario (dividendos), Volume sin ajustar
- SHA-256: `25ef53db363cc806...`

### Base de datos SQLite

```
data/research.db
```

Tablas:
- `campaigns`: metadatos de cada campaña (protocolo, hash de datos, versión de código)
- `configs`: especificaciones JSON canónicas de estrategias
- `windows`: particiones temporales evaluables (walk-forward)
- `evaluations`: resultados de ejecutar una config en una ventana
- `prospective_opens`: aperturas de período prospectivo (para afirmaciones futuras)

## Pruebas de aceptación

```bash
# Ejecutar todas las pruebas (33 tests)
python -m unittest discover -s tests -v

# Ejecutar solo las pruebas de research
python -m unittest tests.test_research -v
```

Categorías de pruebas:
1. **Paridad con motor original**: stops desactivados = comportamiento idéntico.
2. **Ejecución de stops**: gap down usa apertura, toque intradiario usa nivel del stop.
3. **Sin lookahead**: modificar barras futuras no cambia decisiones anteriores.
4. **Persistencia**: campañas se pausan y reanudan correctamente.
5. **Validación de specs**: especificaciones JSON se validan contra el esquema.

## Solución de problemas

### La campaña ya existe pero quiero reiniciarla

```bash
rm data/research.db
python research.py run --campaign spy_daily_v1 --max-evals 50
```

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

Luego eliminar `data/research.db` y reinicializar la campaña.

### El filtro de volumen no está funcionando

Verificar que el archivo CSV tenga columna Volume:

```bash
head -1 data/spy_ohlcv_adjusted_2016_2025.csv
# Debe mostrar: Date,Open,High,Low,Close,Volume
```

Verificar que las especificaciones incluyan `entry_filter`:

```python
spec = {
    "schema_version": 1,
    "entry": {"rule": "close_above_ma", "ma": "ema", "period": 200},
    "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
    "exit": {"rule": "close_below_or_equal_ma"},
}
```

## Referencias

- `HUNTS_RESEARCH_PROMPT.md`: especificación completa del encargo.
- `RESEARCH_RESULTS.md`: resultados medidos de la campaña spy_daily_v1.
- `ARCHITECTURE.md`: arquitectura general del proyecto Hunts.
