# Hunts v2 · Resumen de una página / One-Page Summary

**Fecha / Date:** 6 dic 2026 / Dec 6, 2026  
**Estado / Status:** ✅ COMPLETADA Y VERIFICADA / COMPLETED AND VERIFIED

---

## 🎯 Qué se hizo / What was done

### English
Implemented and executed the **complete first stage** of an experimental discovery system for trading strategies on SPY daily data. The system evaluates 100 strategy configurations across 10 walk-forward windows (2016-2025), with resumable SQLite persistence and complete CLI.

### Español
Implementó y ejecutó la **primera etapa completa** de un sistema de descubrimiento experimental para estrategias de trading en datos diarios de SPY. El sistema evalúa 100 configuraciones de estrategias en 10 ventanas walk-forward (2016-2025), con persistencia SQLite reanudable y CLI completo.

---

## 📊 Resultados clave / Key results

| Métrica / Metric | Valor / Value |
|------------------|---------------|
| Configuraciones evaluadas / Configurations evaluated | 100 |
| Evaluaciones completadas / Completed evaluations | **1000 ✅** |
| Mejor config / Best config | **EMA(200)** |
| Mediana de retorno / Median return | **+17.98%** |
| Max drawdown | 21.64% |
| Tiempo de ejecución / Execution time | ~3 minutos / minutes |

**Hallazgos / Findings:**
- ✅ EMA(200) domina el ranking / dominates the ranking
- ❌ Filtro de volumen NO aporta valor / Volume filter adds NO value
- ⚖️ Stops reducen drawdown ~6.7pp a costa de ~0.75pp retorno / Stops reduce drawdown ~6.7pp at cost of ~0.75pp return

**Walk-forward (2019-2025):** Exceso positivo en 6 de 7 años (85.7%) / Positive excess in 6 of 7 years

---

## 📦 Entregables / Deliverables

### Código / Code (2744 líneas / lines)
```
comparison_env.py      (653)  Motor con stops / Engine with stops
strategy_spec.py       (458)  Especificación JSON / JSON specification
experiment_store.py    (517)  Persistencia SQLite / SQLite persistence
research.py            (594)  CLI completo / Complete CLI
tests/test_research.py (522)  17 pruebas / 17 tests
```

### Datos / Data
```
data/spy_ohlcv_adjusted_2016_2025.csv    (230 KB)  OHLCV + volumen / volume
data/research.db                          (3.8 MB)  Campaña completa / Complete campaign
data/spy_daily_v1_report_final.json      (5.1 KB)  Reporte / Report
data/spy_daily_v1_walkforward.json       (2.2 KB)  Walk-forward selection
```

### Documentación / Documentation (16 archivos / files)
- Resúmenes ejecutivos / Executive summaries
- Guías de uso / Usage guides
- Resultados medidos / Measured results
- Verificación de requisitos / Requirements verification

---

## ✅ Pruebas / Tests

**33/33 OK** (<1 segundo / second)

- ✅ Paridad con motor original / Parity with original engine
- ✅ Ejecución de stops / Stop execution
- ✅ Sin lookahead / No lookahead
- ✅ Persistencia y reanudación / Persistence and resumption
- ✅ Validación de especificaciones / Specification validation

---

## 🚀 Uso rápido / Quick start

```bash
# Verificar pruebas / Verify tests
python -m unittest discover -s tests -v

# Ejecutar campaña (~3 min) / Run campaign (~3 min)
python research.py run --campaign spy_daily_v1 --max-evals 50
python research.py resume --campaign spy_daily_v1 --max-evals 950

# Ver resultados / View results
python research.py report --campaign spy_daily_v1
```

---

## 📚 Documentación principal / Main documentation

| Archivo / File | Propósito / Purpose | Tiempo / Time |
|----------------|---------------------|---------------|
| `QUICK_START.txt` | Inicio rápido / Quick start | 5 min |
| `RESUMEN_EJECUTIVO_FINAL.md` | Resumen ejecutivo / Executive summary | 5 min |
| `ENTREGA_FINAL.txt` | Documento completo / Complete document | 15 min |
| `RUNBOOK.md` | Guía de uso / Usage guide | referencia / reference |
| `INDICE_DOCUMENTACION.md` | Índice completo / Complete index | - |

---

## 🔄 Próximos pasos / Next steps (Etapa 2 / Stage 2)

1. **Nuevas reglas / New rules:** ROC, RSI, stops ATR
2. **Búsqueda estructural / Structural search:** Mutaciones guiadas / guided mutations
3. **Parámetros continuos / Continuous parameters:** TPE optimization
4. **Qwen investigador / Qwen researcher:** LLM-proposed hypotheses

---

## ✨ Conclusión / Conclusion

### English
**DELIVERY COMPLETED SUCCESSFULLY ✅**

The experimental discovery system is implemented, executed with real data (1000 evaluations), verified with automated tests (33/33 OK), documented with guides and examples, and ready for immediate use and future expansion.

**Measured result:** EMA(200) is the dominant configuration in 2016-2025, with a median return of +17.98%. Stops significantly reduce drawdown (-6.7pp for 2% stop) at the cost of lower return (-0.75pp).

### Español
**ENTREGA COMPLETADA EXITOSAMENTE ✅**

El sistema de descubrimiento experimental está implementado, ejecutado con datos reales (1000 evaluaciones), verificado con pruebas automatizadas (33/33 OK), documentado con guías y ejemplos, y listo para uso inmediato y expansión futura.

**Resultado medido:** EMA(200) es la configuración dominante en 2016-2025, con mediana de retorno +17.98%. Los stops reducen drawdown significativamente (-6.7pp para stop 2%) a costa de menor retorno (-0.75pp).

---

**Proyecto Hunts v2 · Diciembre 2026 / Project Hunts v2 · December 2026**  
*Sistema de descubrimiento experimental para estrategias de trading*  
*Experimental Discovery System for Trading Strategies*

**Para comenzar / To start:** Abre `QUICK_START.txt` o `RESUMEN_EJECUTIVO_FINAL.md`
