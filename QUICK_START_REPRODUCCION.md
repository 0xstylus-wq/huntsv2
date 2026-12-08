# Quick Start: Reproducción desde Clon Limpio

## Un Solo Comando para Reproducir una Campaña Completa

```bash
# Desde la raíz del proyecto:
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --max-generations 3 \
  --max-evals 60
```

Esto hará automáticamente:
1. ✅ Verificar que el snapshot OHLCV existe (o descargarlo vía yfinance)
2. ✅ Calcular y reportar el hash SHA-256 del CSV
3. ✅ Comprobar que los datos cubren las ventanas necesarias
4. ✅ Auto-crear la campaña y sus ventanas en SQLite
5. ✅ Ejecutar hasta 60 evaluaciones (o agotar el espacio de búsqueda)
6. ✅ Retornar un manifiesto JSON con toda la trazabilidad

---

## Opciones Disponibles

```bash
python reproduce_campaign.py --help
```

### Parámetros Principales

| Parámetro | Default | Descripción |
|-----------|---------|-------------|
| `--campaign` | (requerido) | ID único de la campaña |
| `--mode` | continuous | Modo: `continuous` o `grid` |
| `--max-evals` | 100 | Presupuesto de evaluaciones completadas |
| `--max-generations` | 5 | Máximo de generaciones (solo modo continuous) |
| `--time-limit` | 2.0 | Límite de tiempo en horas (solo modo continuous) |
| `--offline` | false | No descargar datos si el CSV falta |
| `--db` | data/research.db | Ruta a la base de datos SQLite |
| `--data` | data/spy_ohlcv_adjusted_2016_2025.csv | Ruta al snapshot OHLCV |

---

## Ejemplos Comunes

### 1. Campaña Pequeña para Prueba Rápida

```bash
.venv/bin/python reproduce_campaign.py \
  --campaign test_quick \
  --max-generations 1 \
  --max-evals 5
```

**Tiempo**: ~10-30 segundos  
**Resultado**: 5 evaluaciones completadas

---

### 2. Campaña Mediana con Múltiples Generaciones

```bash
.venv/bin/python reproduce_campaign.py \
  --campaign spy_medium_v1 \
  --max-generations 3 \
  --max-evals 60
```

**Tiempo**: ~2-5 minutos  
**Resultado**: Hasta 60 evaluaciones en 3 generaciones

---

### 3. Campaña Grande (Presupuesto Alto)

```bash
.venv/bin/python reproduce_campaign.py \
  --campaign spy_large_v1 \
  --max-generations 10 \
  --max-evals 500 \
  --time-limit 4.0
```

**Tiempo**: Hasta 4 horas (o hasta agotar espacio)  
**Resultado**: Hasta 500 evaluaciones

---

### 4. Modo Grid (Walk-Forward Completo)

```bash
.venv/bin/python reproduce_campaign.py \
  --campaign spy_grid_v1 \
  --mode grid \
  --max-evals 200
```

**Resultado**: Evalúa la grilla completa (100 configs × ventanas walk-forward)

---

### 5. Reanudar una Campaña Interrumpida

```bash
# Primera pasada (se interrumpe con Ctrl+C o límite de tiempo)
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --max-evals 30

# Segunda pasada (reanuda automáticamente desde checkpoint)
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --max-evals 60
```

**Resultado**: La segunda pasada continúa donde quedó y alcanza 60 evaluaciones totales.

---

### 6. Modo Offline (Sin Internet)

```bash
# Si el CSV ya existe en data/:
.venv/bin/python reproduce_campaign.py \
  --campaign spy_repro_v1 \
  --offline

# Si falta el CSV, verás un error con soluciones concretas:
# - Descargar manualmente vía yfinance
# - Copiar un snapshot desde otra ubicación
# - Quitar --offline para descarga automática
```

---

## Verificación de Resultados

### Ver en SQLite Directamente

```bash
sqlite3 data/research.db << 'EOF'
-- Ver campaña creada
SELECT campaign_id, status, evals_done FROM campaigns;

-- Ver evaluaciones completadas
SELECT COUNT(*) as completed FROM evaluations 
WHERE campaign_id='spy_repro_v1' AND status='completed';

-- Ver configuraciones únicas exploradas
SELECT COUNT(DISTINCT config_hash) as unique_configs 
FROM evaluations WHERE campaign_id='spy_repro_v1';
EOF
```

### Generar Reporte Completo

```bash
.venv/bin/python research.py report --campaign spy_repro_v1
```

---

## Solución de Problemas

### Error: "El snapshot no existe"

**Solución**: El script descargará los datos automáticamente si no usas `--offline`.  
Si estás offline, descarga manualmente:

```bash
python -c "import yfinance as yf; \
  df = yf.download('SPY', start='2013-01-01', end='2025-12-31'); \
  df.to_csv('data/spy_ohlcv_adjusted_2016_2025.csv')"
```

---

### Error: "ZeroWindowError: El snapshot no puede crear ninguna ventana"

**Causa**: Los datos no cubren el rango necesario (2013-2025 con 3 años de calentamiento).

**Solución**: Usa un snapshot más completo o regenera los datos:

```bash
.venv/bin/python reproduce_campaign.py --campaign <nuevo_id>
# Esto descargará automáticamente SPY 2013-2025 vía yfinance
```

---

### Error: "La campaña ya existe con otros datos"

**Causa**: Intentas reutilizar un ID de campaña con un snapshot diferente.

**Solución**: Usa un `--campaign` nuevo o restaura el snapshot original.

---

## Tests de Verificación

Ejecuta los tests para verificar que todo funciona:

```bash
.venv/bin/python -m pytest tests/test_reproducibility.py -v
```

**Resultado esperado**: 17 passed in ~3-4 segundos

---

## Documentación Completa

Para más detalles, consulta:
- **FASE4_REPRODUCIBILIDAD_COMPLETADA.md**: Documentación completa de la Fase 4
- **README_RESEARCH.md**: Guía del sistema de investigación
- **RUNBOOK.md**: Operaciones del sistema

---

## Resumen Rápido

✅ **Un comando** reproduce campaña completa desde clon limpio  
✅ **Hash SHA-256** se verifica y reporta automáticamente  
✅ **Funciona offline** (tras preparar datos)  
✅ **Auto-crea** campaña y ventanas sin inserts manuales  
✅ **Presupuesto exacto**: --max-evals 2 → exactamente 2 evaluaciones  
✅ **Reanudación** tras interrupción funciona correctamente  
✅ **17 tests** pasan verificando todos los criterios  

**Otra persona puede clonar el repo y ejecutar un solo comando para obtener resultados idénticos.**