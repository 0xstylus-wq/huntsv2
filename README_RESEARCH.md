# Hunts v2 · Sistema de descubrimiento experimental

Sistema completo para descubrir, evaluar y validar estrategias de trading en SPY diario con persistencia SQLite reanudable.

## 🚀 Inicio rápido

```bash
# 1. Instalar dependencias
pip install -r requirements-research.txt

# 2. Verificar que todo funciona
python -m unittest discover -s tests -v

# 3. Ejecutar campaña completa (~3 minutos)
python research.py run --campaign spy_daily_v1 --max-evals 50
python research.py resume --campaign spy_daily_v1 --max-evals 950

# 4. Ver resultados
python research.py report --campaign spy_daily_v1
```

## 📚 Documentación

- **`EXECUTIVE_SUMMARY.md`** - Resumen ejecutivo de la entrega
- **`RESEARCH_RESULTS.md`** - Resultados medidos de la campaña spy_daily_v1
- **`RUNBOOK.md`** - Guía completa de uso y solución de problemas
- **`DELIVERY_SUMMARY.md`** - Resumen técnico detallado
- **`FINAL_CHECKLIST.md`** - Verificación requisito por requisito

## 🎯 Qué hace este sistema

1. **Genera configuraciones de estrategias** automáticamente (grilla de 100 configs)
2. **Las evalúa en ventanas walk-forward** (2016-2025, cada año con 3 años de train)
3. **Guarda todo en SQLite** para reanudación y auditoría
4. **Reporte rankings exploratorios** y selección walk-forward año por año

## 📊 Resultados de la campaña spy_daily_v1

- **100 configuraciones** evaluadas (SMA/EMA × períodos × filtro volumen × stops)
- **1000 evaluaciones** completadas exitosamente
- **Mejor config:** EMA(200) con mediana de retorno +17.98%
- **Stops reducen drawdown** ~6.7pp a costa de ~0.75pp de retorno
- **Filtro de volumen** no aporta valor en esta grilla

## 🛠️ Comandos disponibles

```bash
# Inicializar y ejecutar campaña
python research.py run --campaign <nombre> --max-evals <N>

# Reanudar campaña interrumpida
python research.py resume --campaign <nombre> --max-evals <N>

# Generar reporte
python research.py report --campaign <nombre> [--output <archivo.json>]

# Selección walk-forward
python research.py walkforward --campaign <nombre> [--output <archivo.json>]
```

## 📁 Estructura del proyecto

```
huntsv2/
├── research.py              # CLI principal
├── comparison_env.py        # Motor de ejecución con stops
├── strategy_spec.py         # Especificación JSON + grilla
├── experiment_store.py      # Persistencia SQLite
├── tests/test_research.py   # Pruebas de aceptación
├── data/
│   ├── spy_ohlcv_adjusted_2016_2025.csv  # Datos OHLCV
│   └── research.db                        # Base de datos
└── *.md                     # Documentación
```

## ✅ Estado del proyecto

- **Primera etapa:** ✅ COMPLETADA
- **Pruebas:** 33/33 OK
- **Campaña spy_daily_v1:** 1000/1000 evaluaciones completadas
- **Documentación:** Completa

## 🔮 Próximos pasos (etapa 2)

- Nuevas reglas (ROC, RSI, stops ATR)
- Búsqueda estructural con mutaciones guiadas
- Parámetros continuos con TPE
- Integración con Qwen para hipótesis propuestas por LLM

Ver `EXECUTIVE_SUMMARY.md` para más detalles.

---

**Proyecto Hunts v2 · Diciembre 2026**
