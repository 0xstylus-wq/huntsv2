# Hunts v2 · Índice de documentación

**Sistema de descubrimiento experimental para estrategias de trading en SPY diario**  
**Fecha:** 6 de diciembre de 2026  
**Estado:** ✅ COMPLETADA Y VERIFICADA

---

## 📚 Guía de lectura recomendada

### Si tienes poco tiempo (5 minutos)
→ Lee **`RESUMEN_EJECUTIVO_FINAL.md`**  
Resumen ejecutivo con resultados principales y conclusiones.

### Si quieres usar el sistema ahora (10 minutos)
→ Lee **`QUICK_START.txt`**  
Inicio rápido con comandos exactos y ejemplos de salida esperada.

### Si quieres entender qué se entregó (15 minutos)
→ Lee **`ENTREGA_FINAL.txt`**  
Documento consolidado con todo lo implementado, resultados y verificación.

### Si necesitas detalles técnicos (30 minutos)
→ Lee en este orden:
1. **`EXECUTIVE_SUMMARY.md`** - Resumen ejecutivo de la entrega
2. **`RESEARCH_RESULTS.md`** - Resultados medidos de la campaña spy_daily_v1
3. **`DELIVERY_SUMMARY.md`** - Resumen técnico detallado

### Si necesitas operar el sistema (referencia)
→ Usa **`RUNBOOK.md`**  
Guía completa de uso, comandos disponibles y solución de problemas.

### Si quieres verificar requisitos (auditoría)
→ Revisa **`FINAL_CHECKLIST.md`**  
Verificación requisito por requisito de `HUNTS_RESEARCH_PROMPT.md`.

---

## 📖 Documentación disponible

### Documentos principales (9 archivos)

| Archivo | Líneas | Propósito | Audiencia |
|---------|--------|-----------|-----------|
| `RESUMEN_EJECUTIVO_FINAL.md` | 218 | Resumen ejecutivo final con resultados | Ejecutivos, decisores |
| `ENTREGA_FINAL.txt` | 254 | Documento consolidado de entrega | Todos |
| `QUICK_START.txt` | 197 | Inicio rápido con ejemplos | Usuarios nuevos |
| `EXECUTIVE_SUMMARY.md` | ~180 | Resumen ejecutivo de la entrega | Ejecutivos |
| `RESEARCH_RESULTS.md` | ~250 | Resultados medidos de la campaña | Analistas, researchers |
| `RUNBOOK.md` | ~200 | Guía de uso y solución de problemas | Operadores |
| `DELIVERY_SUMMARY.md` | ~300 | Resumen técnico detallado | Desarrolladores |
| `FINAL_CHECKLIST.md` | ~250 | Verificación requisito por requisito | Auditores, QA |
| `README_RESEARCH.md` | ~100 | Guía rápida de inicio | Usuarios nuevos |

### Documentos de soporte (3 archivos)

| Archivo | Propósito |
|---------|-----------|
| `DELIVERY_MANIFEST.txt` | Manifiesto completo de archivos entregados |
| `INDICE_DOCUMENTACION.md` | Este índice |
| `requirements-research.txt` | Dependencias Python |

---

## 🎯 Resultados principales (resumen ultra-rápido)

### Campaña spy_daily_v1
- **100 configuraciones** evaluadas (SMA/EMA × períodos × filtro volumen × stops)
- **1000 evaluaciones** completadas exitosamente en 10 ventanas walk-forward (2016-2025)
- **Mejor config:** EMA(200) con mediana de retorno **+17.98%**

### Hallazgos clave
1. ✅ EMA(200) domina el ranking exploratorio
2. ❌ Filtro de volumen relativo NO aporta valor (configs idénticas con/sin filtro)
3. ⚖️ Stops reducen drawdown ~6.7pp a costa de ~0.75pp de retorno

### Walk-forward selection (2019-2025)
- Exceso de retorno positivo en **6 de 7 años (85.7%)**
- Único año negativo: 2022 (-10.79% de exceso)

---

## 🚀 Comandos esenciales

```bash
# Verificar que todo funciona
python -m unittest discover -s tests -v

# Ejecutar campaña completa (~3 minutos)
python research.py run --campaign spy_daily_v1 --max-evals 50
python research.py resume --campaign spy_daily_v1 --max-evals 950

# Ver resultados
python research.py report --campaign spy_daily_v1
python research.py walkforward --campaign spy_daily_v1
```

---

## 📁 Estructura del proyecto

```
huntsv2/
├── CÓDIGO FUENTE (5 archivos Python, 2744 líneas)
│   ├── comparison_env.py          # Motor extendido con stops
│   ├── strategy_spec.py           # Especificación JSON + grilla
│   ├── experiment_store.py        # Persistencia SQLite
│   ├── research.py                # CLI completo
│   └── tests/test_research.py     # Pruebas de aceptación
│
├── DATOS Y RESULTADOS (4 archivos)
│   ├── data/spy_ohlcv_adjusted_2016_2025.csv  # Snapshot OHLCV (230 KB)
│   ├── data/research.db                        # Base de datos (3.8 MB)
│   ├── data/spy_daily_v1_report_final.json    # Reporte completo
│   └── data/spy_daily_v1_walkforward.json     # Walk-forward selection
│
├── DOCUMENTACIÓN (9 archivos Markdown/TXT)
│   ├── RESUMEN_EJECUTIVO_FINAL.md      ← Empieza aquí
│   ├── ENTREGA_FINAL.txt
│   ├── QUICK_START.txt
│   ├── EXECUTIVE_SUMMARY.md
│   ├── RESEARCH_RESULTS.md
│   ├── RUNBOOK.md
│   ├── DELIVERY_SUMMARY.md
│   ├── FINAL_CHECKLIST.md
│   └── README_RESEARCH.md
│
└── CONFIGURACIÓN (2 archivos)
    ├── requirements-research.txt
    └── INDICE_DOCUMENTACION.md   ← Este archivo
```

**Total:** 20 archivos entregados

---

## ✅ Estado del proyecto

| Aspecto | Estado |
|---------|--------|
| Implementación | ✅ COMPLETADA |
| Pruebas | ✅ 33/33 OK |
| Campaña ejecutada | ✅ 1000/1000 evaluaciones |
| Documentación | ✅ COMPLETA (9 archivos) |
| Datos y resultados | ✅ GENERADOS Y VERIFICADOS |
| Listo para uso | ✅ SÍ |

---

## 🔍 Dónde encontrar información específica

### "Quiero saber los resultados de la campaña"
→ `RESEARCH_RESULTS.md` o `RESUMEN_EJECUTIVO_FINAL.md`

### "Quiero ejecutar el sistema ahora"
→ `QUICK_START.txt` o `RUNBOOK.md`

### "Quiero entender la arquitectura técnica"
→ `DELIVERY_SUMMARY.md` o el código fuente con docstrings

### "Quiero verificar que se cumplió todo"
→ `FINAL_CHECKLIST.md`

### "Quiero saber qué archivos se entregaron"
→ `DELIVERY_MANIFEST.txt` o `ENTREGA_FINAL.txt`

### "Quiero un resumen rápido"
→ `RESUMEN_EJECUTIVO_FINAL.md` (sección "Resultados principales")

### "Tengo un problema con el sistema"
→ `RUNBOOK.md` (sección "Solución de problemas")

---

## 📞 Soporte y referencia cruzada

Cada documento hace referencia a los otros cuando es relevante. La jerarquía de lectura recomendada es:

1. **RESUMEN_EJECUTIVO_FINAL.md** (visión general)
2. **QUICK_START.txt** (acción inmediata)
3. **ENTREGA_FINAL.txt** (detalles completos)
4. Documentos específicos según necesidad

---

## 🎓 Contexto del proyecto

**Hunts v2** es un sistema de descubrimiento experimental para estrategias de trading que:

1. Genera configuraciones de estrategias automáticamente (grilla de 100 configs)
2. Las evalúa en ventanas walk-forward con datos históricos de SPY
3. Guarda todo en SQLite para reanudación y auditoría
4. Reporte rankings exploratorios y selección walk-forward año por año

La **primera etapa** (completada) implementa el sistema base con:
- SMA/EMA como reglas de tendencia
- Filtro de volumen relativo (opcional)
- Stops fijos desde precio de entrada (opcional)
- Persistencia SQLite reanudable
- CLI completo

La **segunda etapa** (futuro) expandirá con:
- Nuevas reglas (ROC, RSI, stops ATR)
- Búsqueda estructural con mutaciones guiadas
- Parámetros continuos con TPE
- Integración con Qwen para hipótesis propuestas por LLM

---

## 📝 Notas finales

Esta documentación fue generada como parte de la entrega formal del proyecto Hunts v2. Todos los resultados son reproducibles ejecutando los comandos documentados en `QUICK_START.txt` o `RUNBOOK.md`.

**Proyecto Hunts v2 · Diciembre 2026**  
*Sistema de descubrimiento experimental para estrategias de trading*

---

**Para comenzar, abre:** `RESUMEN_EJECUTIVO_FINAL.md`
