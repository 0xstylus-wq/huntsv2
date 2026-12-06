# 🎓 PROYECTO COMPLETO: SPY Strategy System

## ✅ Lo que construimos

Un **sistema completo de backtesting** para diseñar, evaluar e iterar estrategias de inversión en el S&P 500 (SPY) con datos reales desde 2010 hasta hoy.

---

## 📊 Resultados Finales

### 🏆 Estrategia Ganadora: Portfolio 60/40 (SPY/TLT)

| Métrica | Valor |
|---------|-------|
| **Retorno Total** | 367% |
| **CAGR** | 9.5% anual |
| **Sharpe Ratio** | **0.95** ⭐ (mejor que Buy & Hold) |
| **Max Drawdown** | 27.6% (menor que SPY solo: 33.2%) |

**Conclusión**: Mejor relación riesgo/retorno gracias a la diversificación con bonos.

---

## 📁 Archivos del Proyecto (10 archivos)

### 🔧 Scripts Principales
1. **`strategy_system.py`** - Sistema consolidado final (punto de entrada)
2. **`run_best_strategy.py`** - Ejecuta Portfolio 60/40 con gráficos ⭐ RECOMENDADO
3. **`check_rebalance.py`** - Verifica si necesitas rebalancear tu portfolio

### 🧪 Versiones Iterativas
4. **`strategy_engine.py`** (v1) - Estrategias básicas (SMA, RSI, Bollinger)
5. **`strategy_v2.py`** (v2) - Filtros combinados (RSI + SMA, Momentum)
6. **`strategy_v3.py`** (v3) - Gestión activa (Trailing Stops, Chandelier Exit)
7. **`strategy_v4.py`** (v4) - Rotación multi-asset ⭐ MEJORES RESULTADOS

### 📚 Documentación
8. **`README.md`** - Documentación técnica completa
9. **`RESUMEN_EJECUTIVO.md`** - Resumen para no-técnicos
10. **`PROYECTO_COMPLETO.md`** - Este archivo (visión general)

### 📊 Visualización
11. **`portfolio_6040_results_*.png`** - Gráfico comparativo generado automáticamente

---

## 🚀 Cómo Usar el Sistema

### Opción 1: Ver la Mejor Estrategia (Recomendado)
```bash
source .venv/bin/activate
python run_best_strategy.py
```
**Resultado**: Equity curve + drawdown comparison + gráfico PNG

### Opción 2: Explorar Todas las Versiones
```bash
# v1: Básicas (6 estrategias)
python strategy_engine.py

# v2: Filtros combinados (6 estrategias)  
python strategy_v2.py

# v3: Gestión activa con trailing stops (5 estrategias)
python strategy_v3.py

# v4: Multi-asset rotation (6 estrategias) ⭐
python strategy_v4.py
```

### Opción 3: Verificar Tu Portfolio Real
```bash
python check_rebalance.py
```
**Importante**: Edita la fecha de inicio en el código para reflejar tu inversión real.

### Opción 4: Crear Tu Propia Estrategia
```bash
python strategy_system.py --custom
```
Te da una plantilla lista para modificar.

---

## 📈 Estrategias Implementadas (23 total)

### Nivel 1: Básicas (strategy_engine.py)
- ✅ Buy & Hold
- ⚠️ SMA Crossover (20/50)
- ✅ SMA 200 Filter
- ❌ RSI Mean Reversion
- ❌ Bollinger Bands Mean Reversion  
- ⚠️ EMA Trend + Momentum

### Nivel 2: Filtros Combinados (strategy_v2.py)
- ❌ SMA200 + RSI Filter
- ⚠️ Dual Momentum (1M+3M)
- ⚠️ SMA200 + Momentum
- ✅ Vol-Adjusted Trend
- ❌ MA Stack (20>50>200)
- ❌ Consecutive Gains Filter

### Nivel 3: Gestión Activa (strategy_v3.py)
- ✅ SMA200 + Trailing Stop 5%
- ⚠️ SMA200 + Trailing Stop 8%/12%
- ❌ SMA200 in / SMA50 out
- ❌ Chandelier Exit

### Nivel 4: Multi-Asset (strategy_v4.py) ⭐ **GANADORES**
- ✅ **Portfolio 60/40** (Sharpe 0.95) ⭐ MEJOR
- ✅ Dual Momentum + Cash (Sharpe 0.95)
- ⚠️ Risk Parity (SPY+TLT)
- ❌ Momentum Rotation pura
- ❌ Trend Filter Rotation

**Leyenda**: ✅ Excelente | ⚠️ Regular | ❌ Pierde dinero

---

## 🔑 Lecciones Aprendidas

### ✅ Lo que FUNCIONA
1. **Diversificación con bonos** reduce drawdown significativamente
2. **SMA 200** es el mejor filtro de tendencia simple
3. **Rebalanceo mensual** mantiene ponderaciones óptimas
4. **Sharpe Ratio > Retorno Absoluto** para evaluar riesgo

### ❌ Lo que NO funciona
1. **Mean reversion pura** en SPY → pierde dinero consistentemente
2. **Filtros complejos** (MA Stack, RSI + SMA) → sobreoptimización
3. **Trailing stops agresivos** → reducen demasiado el retorno
4. **Timing del mercado** con momentum simple → unreliable

### 💡 Insights Clave
- SPY en tendencia alcista larga favorece "stay invested"
- Los bonos (TLT) cubren bien en escenarios de recession
- El riesgo real es el **drawdown profundo**, no la volatilidad diaria
- Menos es más: estrategias simples suelen ser más robustas

---

## 🎯 Próximos Pasos Sugeridos

### Inmediato (Esta Semana)
1. ✅ Ejecutar `run_best_strategy.py` y ver los gráficos
2. ✅ Leer `RESUMEN_EJECUTIVO.md` para entender hallazgos
3. ✅ Probar `check_rebalance.py` con tu portfolio real

### Corto Plazo (Este Mes)
1. 🔍 Hacer paper trading del Portfolio 60/40 durante 1 mes
2. 📊 Ajustar porcentaje SPY/TLT según tu tolerancia al riesgo
3. 🧪 Testear en otros períodos (2000-2010, 2020-2026)

### Mediano Plazo (1-3 Meses)
1. ➕ Agregar más activos: GLD (oro), VNQ (real estate), QQQ (tech)
2. 📈 Optimizar frecuencia de rebalanceo (¿semanal vs mensual?)
3. 🤖 Crear alertas automáticas para rebalanceo

### Largo Plazo (3-6 Meses)
1. 💰 Backtesting con impuestos y comisiones reales
2. 📰 Integrar indicadores de sentimiento (VIX, Fear & Greed Index)
3. 🔄 Walk-forward analysis para validar robustez

---

## 🛠️ Tecnologías Utilizadas

- **Python 3.14** - Lenguaje principal
- **yfinance** - Descarga datos históricos de Yahoo Finance
- **pandas** - Manipulación y análisis de datos
- **numpy** - Cálculos numéricos eficientes
- **matplotlib** - Visualización y gráficos

---

## 📊 Métricas Explicadas

| Métrica | Descripción | Interpretación |
|---------|-------------|----------------|
| **Retorno Total** | Ganancia/pérdida acumulada en % | Más alto = mejor (pero considera riesgo) |
| **CAGR** | Tasa anual compuesta de crecimiento | >10% es excelente a largo plazo |
| **Sharpe Ratio** | Retorno ajustado por riesgo | >1 es bueno, >2 es muy bueno ⭐ |
| **Max Drawdown** | Mayor caída desde pico anterior | Menor = mejor (menor dolor emocional) |
| **Win Rate** | % de operaciones ganadoras | >50% es sólido |
| **Profit Factor** | Ganancias brutas / Pérdidas brutas | >1.5 es rentable, >2 es excelente |

---

## ⚠️ Advertencias Importantes

1. **Backtest ≠ Futuro**: Resultados pasados no garantizan rendimiento futuro
2. **Sobreoptimización**: Evita ajustar demasiados parámetros a datos históricos
3. **Costos Reales**: Incluye comisiones, slippage e impuestos (~0.5-1% anual)
4. **Riesgo de Cola**: Eventos como 2008 o pandemia no están en el backtest
5. **Psicología**: Mantener disciplina en mercados volátiles es lo más difícil

---

## 🎓 Conclusión Final

Construimos un **sistema completo de backtesting** que:
- ✅ Evalúa 23 estrategias diferentes con datos reales (2010-2026)
- ✅ Identifica que el Portfolio 60/40 tiene la mejor relación riesgo/retorno
- ✅ Proporciona herramientas para seguir iterando y mejorando
- ✅ Genera visualizaciones profesionales automáticamente

**El ganador no es la estrategia más compleja, sino la más simple y diversificada.**

---

## 📞 Recursos Adicionales

- **Documentación Técnica**: `README.md`
- **Resumen Ejecutivo**: `RESUMEN_EJECUTIVO.md`
- **Plantilla para Nuevas Estrategias**: `python strategy_system.py --custom`
- **Verificación de Portfolio**: `python check_rebalance.py`

---

**Disclaimer**: Este proyecto es educativo. No constituye asesoría financiera.  
Opera bajo tu propia responsabilidad y consulta a un profesional certificado si es necesario.

*Proyecto completado: Diciembre 2026*  
*Desarrollado con Python, yfinance, pandas y matplotlib*