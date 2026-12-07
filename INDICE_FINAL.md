# 📚 Hunts v2 · Índice final de entrega / Final delivery index

**Fecha / Date:** 6 diciembre 2026 / December 6, 2026  
**Estado / Status:** ✅ COMPLETADA Y VERIFICADA / COMPLETED AND VERIFIED

---

## 🎯 Empieza aquí / Start here

### Si tienes 1 minuto / If you have 1 minute
→ **`RESUMEN_UNO_PAGINA.md`** - Resumen ultra-corto bilingüe / Ultra-short bilingual summary

### Si tienes 5 minutos / If you have 5 minutes
→ **`RESUMEN_EJECUTIVO_FINAL.md`** (español) o **`RESUMEN_EJECUTIVO_BILINGUE.md`** (bilingüe)

### Si quieres usar el sistema ahora / If you want to use the system now
→ **`QUICK_START.txt`** - Comandos exactos con ejemplos de salida / Exact commands with output examples

### Si quieres entender qué se entregó / If you want to understand what was delivered
→ **`ENTREGA_FINAL.txt`** o **`RESUMEN_FINAL_COMPLETO.md`** - Documentos consolidados completos / Complete consolidated documents

---

## 📖 Documentación por propósito / Documentation by purpose

### Para ejecutivos y decisores / For executives and decision makers
- `RESUMEN_UNO_PAGINA.md` - Resumen de una página / One-page summary
- `RESUMEN_EJECUTIVO_FINAL.md` - Resumen ejecutivo final / Final executive summary
- `EXECUTIVE_SUMMARY.md` - Resumen ejecutivo de la entrega / Delivery executive summary

### Para usuarios nuevos / For new users
- `QUICK_START.txt` - Inicio rápido con ejemplos / Quick start with examples
- `README_ENTREGA.md` - Página principal de entrega / Main delivery page
- `README_RESEARCH.md` - Guía rápida de inicio / Quick start guide

### Para operadores del sistema / For system operators
- `RUNBOOK.md` - Guía completa de uso y solución de problemas / Complete usage guide and troubleshooting
- `QUICK_START.txt` - Comandos principales / Main commands

### Para desarrolladores / For developers
- `DELIVERY_SUMMARY.md` - Resumen técnico detallado / Detailed technical summary
- `RESEARCH_RESULTS.md` - Resultados medidos de la campaña / Measured campaign results
- Código fuente con docstrings / Source code with docstrings

### Para auditores y QA / For auditors and QA
- `FINAL_CHECKLIST.md` - Verificación requisito por requisito / Requirement-by-requirement verification
- `DELIVERY_MANIFEST.txt` - Manifiesto completo de archivos / Complete file manifest

### Para researchers y analistas / For researchers and analysts
- `RESEARCH_RESULTS.md` - Resultados medidos detallados / Detailed measured results
- `data/spy_daily_v1_report_final.json` - Reporte completo en JSON / Complete JSON report
- `data/spy_daily_v1_walkforward.json` - Selección walk-forward / Walk-forward selection

---

## 📁 Estructura de archivos / File structure

```
huntsv2/
│
├── 🐍 CÓDIGO FUENTE / SOURCE CODE (5 archivos, 2744 líneas)
│   ├── comparison_env.py          Motor extendido con stops / Extended engine with stops
│   ├── strategy_spec.py           Especificación JSON + grilla / JSON spec + grid
│   ├── experiment_store.py        Persistencia SQLite reanudable / Resumable SQLite persistence
│   ├── research.py                CLI completo / Complete CLI
│   └── tests/test_research.py     Pruebas de aceptación / Acceptance tests
│
├── 📊 DATOS Y RESULTADOS / DATA AND RESULTS (4 archivos)
│   ├── data/spy_ohlcv_adjusted_2016_2025.csv    Snapshot OHLCV (230 KB)
│   ├── data/research.db                          Base de datos SQLite (3.8 MB)
│   ├── data/spy_daily_v1_report_final.json      Reporte completo (5.1 KB)
│   └── data/spy_daily_v1_walkforward.json       Walk-forward selection (2.2 KB)
│
├── 📚 DOCUMENTACIÓN PRINCIPAL / MAIN DOCUMENTATION (17 archivos)
│   ├── RESUMEN_UNO_PAGINA.md              ← Empieza aquí si tienes 1 minuto
│   ├── QUICK_START.txt                    ← Empieza aquí si quieres usar el sistema
│   ├── RESUMEN_EJECUTIVO_FINAL.md         ← Resumen ejecutivo (español)
│   ├── RESUMEN_EJECUTIVO_BILINGUE.md      ← Resumen ejecutivo (bilingüe)
│   ├── ENTREGA_FINAL.txt                  ← Documento consolidado
│   ├── RESUMEN_FINAL_COMPLETO.md          ← Documento exhaustivo
│   ├── ENTREGA_COMPLETADA.txt             ← Entrega completada
│   ├── FINAL_STATUS.txt                   ← Estado final bilingüe
│   ├── README_ENTREGA.md                  ← Página principal de entrega
│   ├── INDICE_DOCUMENTACION.md            ← Índice detallado de documentación
│   ├── EXECUTIVE_SUMMARY.md               ← Resumen ejecutivo de la entrega
│   ├── RESEARCH_RESULTS.md                ← Resultados medidos
│   ├── RUNBOOK.md                         ← Guía de uso y solución de problemas
│   ├── DELIVERY_SUMMARY.md                ← Resumen técnico detallado
│   ├── FINAL_CHECKLIST.md                 ← Verificación requisito por requisito
│   ├── README_RESEARCH.md                 ← Guía rápida de inicio
│   └── INDICE_FINAL.md                    ← Este archivo / This file
│
├── ⚙️ CONFIGURACIÓN Y SOPORTE / CONFIGURATION AND SUPPORT (3 archivos)
│   ├── requirements-research.txt          Dependencias Python / Python dependencies
│   ├── DELIVERY_MANIFEST.txt              Manifiesto completo de archivos / Complete file manifest
│   └── INDICE_FINAL.md                    ← Este archivo / This file
│
└── 📄 ARCHIVOS EXISTENTES DEL PROYECTO / EXISTING PROJECT FILES
    ├── README.md                          Documentación original del proyecto
    ├── ARCHITECTURE.md                    Arquitectura general del proyecto
    ├── COMPLETE_SYSTEM_GUIDE.md           Guía del sistema completo
    └── ... (otros archivos .py, .md existentes)
```

**Total entregado / Total delivered:** 29 archivos (5 código + 4 datos + 17 documentación + 3 configuración)

---

## 🎯 Rutas de lectura recomendadas / Recommended reading paths

### Ruta rápida (10 minutos) / Quick path (10 minutes)
1. `RESUMEN_UNO_PAGINA.md` (1 min)
2. `QUICK_START.txt` (5 min)
3. Ejecutar comandos / Run commands (3 min)

### Ruta ejecutiva (15 minutos) / Executive path (15 minutes)
1. `RESUMEN_EJECUTIVO_FINAL.md` o `RESUMEN_EJECUTIVO_BILINGUE.md` (5 min)
2. `ENTREGA_FINAL.txt` secciones "Resultados" y "Conclusión" (5 min)
3. `FINAL_CHECKLIST.md` para verificación rápida (5 min)

### Ruta técnica (45 minutos) / Technical path (45 minutes)
1. `EXECUTIVE_SUMMARY.md` (10 min)
2. `RESEARCH_RESULTS.md` (15 min)
3. `DELIVERY_SUMMARY.md` (15 min)
4. Código fuente con docstrings (5 min)

### Ruta de operación (referencia continua) / Operation path (continuous reference)
1. `RUNBOOK.md` como referencia principal
2. `QUICK_START.txt` para comandos frecuentes
3. `FINAL_CHECKLIST.md` para verificación de requisitos

---

## ✅ Verificación rápida / Quick verification

### Comandos esenciales / Essential commands
```bash
# Verificar que todo funciona / Verify everything works
python -m unittest discover -s tests -v
# Esperado / Expected: Ran 33 tests ... OK

# Ejecutar campaña completa (~3 min) / Run complete campaign (~3 min)
python research.py run --campaign spy_daily_v1 --max-evals 50
python research.py resume --campaign spy_daily_v1 --max-evals 950

# Ver resultados / View results
python research.py report --campaign spy_daily_v1
```

### Resultados esperados / Expected results
- **Tests:** 33/33 OK ✅
- **Evaluaciones:** 1000/1000 completadas / completed
- **Mejor config:** EMA(200) con mediana +17.98%

---

## 📞 Soporte / Support

### Problemas comunes / Common issues
→ Ver `RUNBOOK.md` sección "Solución de problemas" / See RUNBOOK.md "Troubleshooting" section

### Dudas sobre resultados / Questions about results
→ Ver `RESEARCH_RESULTS.md` o los archivos JSON en `data/`

### Verificación de requisitos / Requirements verification
→ Ver `FINAL_CHECKLIST.md` para verificación detallada requisito por requisito

---

## 🎓 Contexto del proyecto / Project context

**Hunts v2** es un sistema de descubrimiento experimental para estrategias de trading que:

1. Genera configuraciones de estrategias automáticamente (grilla de 100 configs)
2. Las evalúa en ventanas walk-forward con datos históricos de SPY
3. Guarda todo en SQLite para reanudación y auditoría
4. Reporte rankings exploratorios y selección walk-forward año por año

La **primera etapa** (completada ✅) implementa el sistema base con SMA/EMA, filtro de volumen opcional, stops fijos opcionales, persistencia SQLite reanudable y CLI completo.

La **segunda etapa** (futuro) expandirá con nuevas reglas, búsqueda estructural, parámetros continuos e integración con Qwen para hipótesis propuestas por LLM.

---

## 🏁 Conclusión / Conclusion

### English
**ENTREGA COMPLETADA EXITOSAMENTE ✅**

El sistema de descubrimiento experimental está implementado, ejecutado con datos reales (1000 evaluaciones), verificado con pruebas automatizadas (33/33 OK), documentado con guías y ejemplos (17 archivos), y listo para uso inmediato y expansión futura.

### Español
**DELIVERY COMPLETED SUCCESSFULLY ✅**

The experimental discovery system is implemented, executed with real data (1000 evaluations), verified with automated tests (33/33 OK), documented with guides and examples (17 files), and ready for immediate use and future expansion.

---

**Proyecto Hunts v2 · Diciembre 2026 / Project Hunts v2 · December 2026**  
*Sistema de descubrimiento experimental para estrategias de trading*  
*Experimental Discovery System for Trading Strategies*

---

## 🚀 Próximos pasos inmediatos / Immediate next steps

1. **Lee / Read:** `RESUMEN_UNO_PAGINA.md` (1 minuto)
2. **Ejecuta / Run:** Comandos de `QUICK_START.txt` (3 minutos)
3. **Explora / Explore:** Resultados en `data/spy_daily_v1_report_final.json`
4. **Expande / Expand:** Consulta sección "Próximos pasos" para etapa 2

---

**Para comenzar / To start:** Abre `RESUMEN_UNO_PAGINA.md` o `QUICK_START.txt`
