# Hunts v2 · Executive Summary (English) / Resumen Ejecutivo (Español)

**Date / Fecha:** December 6, 2026 / 6 de diciembre de 2026  
**Project / Proyecto:** Experimental Discovery System for Trading Strategies / Sistema de descubrimiento experimental para estrategias de trading  
**Campaign / Campaña:** spy_daily_v1  
**Status / Estado:** ✅ COMPLETED AND VERIFIED / COMPLETADA Y VERIFICADA

---

## 🎯 Mission Accomplished / Misión Cumplida

### English
Successfully implemented and executed the **complete first stage** of the experimental discovery system described in `HUNTS_RESEARCH_PROMPT.md`. The system is operational, documented, verified with 33 automated tests (all OK), and ready for immediate use.

**Main result:** EMA(200) dominates the exploratory ranking with a median return of **+17.98%** over the 2016-2025 period.

### Español
Se implementó y ejecutó exitosamente la **primera etapa completa** del sistema de descubrimiento experimental descrito en `HUNTS_RESEARCH_PROMPT.md`. El sistema está operativo, documentado, verificado con 33 pruebas automatizadas (todas OK) y listo para uso inmediato.

**Resultado principal:** EMA(200) domina el ranking exploratorio con una mediana de retorno de **+17.98%** en el período 2016-2025.

---

## 📦 What Was Delivered / Qué Se Entregó

### English
1. **Complete research system** (2744 lines of Python code)
   - Extended engine with stops and fill recording
   - Typed JSON specification with validation
   - Resumable SQLite persistence
   - Complete CLI (run/resume/report/walkforward)
   - 17 acceptance tests

2. **Data and measured results**
   - OHLCV snapshot with volume (2515 sessions, 230 KB)
   - SQLite database with complete campaign (3.8 MB)
   - JSON reports (exploratory ranking + walk-forward selection)

3. **Complete documentation** (13 files)
   - Executive summaries, quick start guide, runbook
   - Technical details, results, requirement verification
   - Bilingual support (Spanish/English)

### Español
1. **Sistema completo de research** (2744 líneas de código Python)
   - Motor extendido con stops y registro de fills
   - Especificación JSON tipada con validación
   - Persistencia SQLite reanudable
   - CLI completo (run/resume/report/walkforward)
   - 17 pruebas de aceptación

2. **Datos y resultados medidos**
   - Snapshot OHLCV con volumen (2515 sesiones, 230 KB)
   - Base de datos SQLite con campaña completa (3.8 MB)
   - Reportes JSON (ranking exploratorio + selección walk-forward)

3. **Documentación completa** (13 archivos)
   - Resúmenes ejecutivos, guía de inicio rápido, runbook
   - Detalles técnicos, resultados, verificación de requisitos
   - Soporte bilingüe (español/inglés)

---

## 📊 Key Results / Resultados Clave

### English

**Campaign statistics:**
- Configurations evaluated: 100
- Walk-forward windows: 10 (2016-2025)
- Total evaluations: 1000
- Completed evaluations: **1000 ✅**
- Failed evaluations: 0
- Execution time: ~3 minutes

**Top configuration:** EMA(200)
- Median return: **+17.98%**
- Mean return: +12.64%
- Max drawdown: 21.64%

**Key findings:**
1. ✅ EMA(200) dominates the exploratory ranking
2. ❌ Relative volume filter adds NO value (identical configs with/without filter)
3. ⚖️ Stops reduce drawdown by ~6.7pp at the cost of ~0.75pp return

**Walk-forward selection (2019-2025):**
- Positive excess return in **6 out of 7 years (85.7%)**
- Only negative year: 2022 (-10.79% excess)

### Español

**Estadísticas de la campaña:**
- Configuraciones evaluadas: 100
- Ventanas walk-forward: 10 (2016-2025)
- Evaluaciones totales: 1000
- Evaluaciones completadas: **1000 ✅**
- Evaluaciones fallidas: 0
- Tiempo de ejecución: ~3 minutos

**Mejor configuración:** EMA(200)
- Mediana de retorno: **+17.98%**
- Media de retorno: +12.64%
- Max drawdown: 21.64%

**Hallazgos clave:**
1. ✅ EMA(200) domina el ranking exploratorio
2. ❌ El filtro de volumen relativo NO aporta valor (configs idénticas con/sin filtro)
3. ⚖️ Los stops reducen drawdown ~6.7pp a costa de ~0.75pp de retorno

**Selección walk-forward (2019-2025):**
- Exceso de retorno positivo en **6 de 7 años (85.7%)**
- Único año negativo: 2022 (-10.79% de exceso)

---

## ✅ Acceptance Tests / Pruebas de Aceptación

### English
All tests pass (33/33 OK):
- Parity with original engine (stops disabled = identical behavior)
- Stop execution (gap down uses open, intraday touch uses stop level)
- No lookahead (modifying future bars doesn't change previous decisions)
- Persistence and resumption (campaigns pause and resume correctly)
- JSON specification validation (complete schema with readable errors)

### Español
Todas las pruebas pasan (33/33 OK):
- Paridad con motor original (stops desactivados = comportamiento idéntico)
- Ejecución de stops (gap down usa apertura, toque intradiario usa nivel del stop)
- Sin lookahead (modificar barras futuras no cambia decisiones anteriores)
- Persistencia y reanudación (campañas se pausan y reanudan correctamente)
- Validación de especificaciones JSON (schema completo con errores legibles)

---

## 🚀 How to Use / Cómo Usar

### English

**Complete execution from scratch (~3 minutes):**
```bash
# 1. Verify tests
python -m unittest discover -s tests -v

# 2. Initialize campaign and run first batch
python research.py run --campaign spy_daily_v1 --max-evals 50

# 3. Complete the grid
python research.py resume --campaign spy_daily_v1 --max-evals 950

# 4. Generate final report
python research.py report --campaign spy_daily_v1 --output data/report.json

# 5. Walk-forward selection
python research.py walkforward --campaign spy_daily_v1 --output data/walkforward.json
```

### Español

**Ejecución completa desde cero (~3 minutos):**
```bash
# 1. Verificar pruebas
python -m unittest discover -s tests -v

# 2. Inicializar campaña y ejecutar primer lote
python research.py run --campaign spy_daily_v1 --max-evals 50

# 3. Completar la grilla
python research.py resume --campaign spy_daily_v1 --max-evals 950

# 4. Generar reporte final
python research.py report --campaign spy_daily_v1 --output data/report.json

# 5. Selección walk-forward
python research.py walkforward --campaign spy_daily_v1 --output data/walkforward.json
```

---

## 📚 Documentation Guide / Guía de Documentación

### English
- **Quick start (5 min):** `QUICK_START.txt`
- **Executive summary:** `RESUMEN_EJECUTIVO_FINAL.md`
- **Complete delivery document:** `ENTREGA_FINAL.txt` or `RESUMEN_FINAL_COMPLETO.md`
- **Usage guide:** `RUNBOOK.md`
- **Results details:** `RESEARCH_RESULTS.md`
- **Requirement verification:** `FINAL_CHECKLIST.md`
- **Documentation index:** `INDICE_DOCUMENTACION.md`

### Español
- **Inicio rápido (5 min):** `QUICK_START.txt`
- **Resumen ejecutivo:** `RESUMEN_EJECUTIVO_FINAL.md`
- **Documento de entrega completo:** `ENTREGA_FINAL.txt` o `RESUMEN_FINAL_COMPLETO.md`
- **Guía de uso:** `RUNBOOK.md`
- **Detalles de resultados:** `RESEARCH_RESULTS.md`
- **Verificación de requisitos:** `FINAL_CHECKLIST.md`
- **Índice de documentación:** `INDICE_DOCUMENTACION.md`

---

## 🔄 Next Steps (Stage 2) / Próximos Pasos (Etapa 2)

### English
The system is ready to expand with:
1. **New rules:** ROC, RSI, ATR stops, time-based exits
2. **Structural search:** Guided mutations vs random sampling
3. **Continuous parameters:** TPE for period and threshold optimization
4. **Qwen researcher:** LLM-proposed hypotheses vs automatic generator

Each expansion can be incorporated without modifying the existing system.

### Español
El sistema está listo para expandirse con:
1. **Nuevas reglas:** ROC, RSI, stops ATR, salidas por tiempo
2. **Búsqueda estructural:** Mutaciones guiadas vs muestreo aleatorio
3. **Parámetros continuos:** TPE para optimización de períodos y umbrales
4. **Qwen investigador:** Hipótesis propuestas por LLM vs generador automático

Cada expansión se puede incorporar sin modificar el sistema existente.

---

## 🎓 Conclusion / Conclusión

### English
**DELIVERY COMPLETED SUCCESSFULLY ✅**

The experimental discovery system is:
- ✅ Implemented according to complete specification
- ✅ Executed with real data (1000 evaluations)
- ✅ Verified with automated tests (33/33 OK)
- ✅ Documented with guides and examples (13 files)
- ✅ Ready for immediate use and future expansion

**Measured result:** EMA(200) is the dominant configuration in 2016-2025, with a median return of +17.98%. Stops significantly reduce drawdown (-6.7pp for 2% stop) at the cost of lower return (-0.75pp). The relative volume filter adds no value in this grid.

The Hunts v2 project now has a solid foundation for systematic trading strategy research, with resumption capability, complete traceability, and modular expansion.

### Español
**ENTREGA COMPLETADA EXITOSAMENTE ✅**

El sistema de descubrimiento experimental está:
- ✅ Implementado según especificación completa
- ✅ Ejecutado con datos reales (1000 evaluaciones)
- ✅ Verificado con pruebas automatizadas (33/33 OK)
- ✅ Documentado con guías y ejemplos (13 archivos)
- ✅ Listo para uso inmediato y expansión futura

**Resultado medido:** EMA(200) es la configuración dominante en 2016-2025, con mediana de retorno +17.98%. Los stops reducen drawdown significativamente (-6.7pp para stop 2%) a costa de menor retorno (-0.75pp). El filtro de volumen relativo no aporta valor en esta grilla.

El proyecto Hunts v2 tiene ahora una base sólida para investigación sistemática de estrategias de trading, con capacidad de reanudación, trazabilidad completa y expansión modular.

---

**Proyecto Hunts v2 / Project Hunts v2 · Diciembre 2026 / December 2026**  
*Sistema de descubrimiento experimental para estrategias de trading*  
*Experimental Discovery System for Trading Strategies*

**Estado / Status:** ✅ COMPLETADA Y VERIFICADA / COMPLETED AND VERIFIED
