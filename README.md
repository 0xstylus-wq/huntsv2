# SPY Strategy System

Sistema completo para diseñar, evaluar e iterar estrategias de trading/inversión en el S&P 500 (SPY).

## 📊 Resultados Destacados (Backtest 2010-2026)

| Estrategia | Retorno | CAGR | Sharpe | Max DD | Trades |
|------------|---------|------|--------|--------|--------|
| **Portfolio 60/40** ⭐ | 476% | 10.9% | **0.96** | 26% | - |
| Buy & Hold SPY | 762% | 13.6% | 0.83 | 33% | 1 |
| SMA 200 Filter | 311% | 8.7% | 0.81 | 20% | 41 |
| Dual Momentum + Cash | 405% | 10.0% | 0.95 | 26% | - |

**Conclusión**: El Portfolio 60/40 (SPY/TLT) rebalanceado mensualmente ofrece la **mejor relación riesgo/retorno** (Sharpe 0.96), aunque con menor retorno absoluto que Buy & Hold.

## 🚀 Uso Rápido

```bash
# Activar entorno virtual
source .venv/bin/activate

# Ejecutar sistema completo
python strategy_system.py

# Solo comparativa rápida
python strategy_system.py --compare

# Ver plantilla para estrategia personalizada
python strategy_system.py --custom
```

## 📁 Estructura del Proyecto

```
huntsv2/
├── strategy_system.py      # Sistema final consolidado
├── strategy_engine.py      # v1: Estrategias básicas (SMA, RSI, Bollinger)
├── strategy_v2.py          # v2: Filtros combinados (RSI + SMA, Momentum)
├── strategy_v3.py          # v3: Gestión activa (Trailing Stops, Chandelier)
├── strategy_v4.py          # v4: Rotación multi-asset (SPY/TLT) ⭐ MEJOR
└── README.md
```

## 🧪 Estrategias Implementadas

### Nivel 1: Básicas (strategy_engine.py)
- ✅ Buy & Hold
- ✅ SMA Crossover (20/50)
- ✅ SMA 200 Filter
- ✅ RSI Mean Reversion
- ✅ Bollinger Bands Mean Reversion
- ✅ EMA Trend + Momentum

### Nivel 2: Filtros Combinados (strategy_v2.py)
- ❌ SMA200 + RSI Filter (empeoró resultados)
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

### Nivel 4: Multi-Asset (strategy_v4.py) ⭐ **GANADOR**
- ✅ **Portfolio 60/40** (Sharpe 0.96)
- ✅ Dual Momentum + Cash (Sharpe 0.95)
- ⚠️ Risk Parity (SPY+TLT)
- ❌ Momentum Rotation pura
- ❌ Trend Filter Rotation

## 🔑 Hallazgos Clave

1. **El SMA 200 es el mejor filtro de tendencia** para SPY
   - Reduce drawdown de 33% a 20%
   - Mantiene Sharpe casi igual (0.81 vs 0.83)

2. **Los trailing stops mejoran win rate pero reducen retornos**
   - Win rate sube de 29% a 53-60%
   - Pero retorno total baja significativamente

3. **La diversificación bate al activo único en riesgo ajustado**
   - Portfolio 60/40 tiene mejor Sharpe que SPY solo
   - Drawdown reducido en 7 puntos porcentuales

4. **Los filtros complejos (RSI, MA Stack) suelen empeorar resultados**
   - Sobreoptimización = peor performance out-of-sample

5. **Mean reversion pura no funciona bien en SPY**
   - El mercado tiende a seguir en tendencia
   - Mejor combinar con filtro de tendencia

## 🛠️ Cómo Iterar

### Opción 1: Modificar parámetros existentes
```python
# En strategy_engine.py, ajusta los períodos:
def strategy_sma_crossover(data: pd.DataFrame, fast: int = 20, slow: int = 50):
    # Prueba con fast=10, slow=30 o fast=50, slow=100
```

### Opción 2: Crear estrategia nueva
```python
def mi_estrategia(data: pd.DataFrame) -> pd.Series:
    # Combina indicadores de diferentes categorías
    trend = sma(data["Close"], 100)
    momentum = data["Close"].pct_change(20)
    
    signals = pd.Series(0, index=data.index)
    # Tu lógica aquí...
    return signals
```

### Opción 3: Agregar activo a rotación
```python
# En strategy_v4.py, descarga más tickers:
data_dict = load_multi_data(["SPY", "TLT", "GLD", "VNQ"], start="2010-01-01")

# Modifica las funciones de asignación para incluir nuevos activos
```

## 📈 Métricas Explicadas

- **Retorno Total**: Ganancia/pérdida acumulada en %
- **CAGR**: Tasa anual compuesta de crecimiento
- **Sharpe Ratio**: Retorno ajustado por riesgo (>1 es bueno, >2 es muy bueno)
- **Max Drawdown**: Mayor caída desde pico anterior (menor = mejor)
- **Win Rate**: % de operaciones ganadoras
- **Profit Factor**: Ganancias brutas / Pérdidas brutas (>1.5 es sólido)

## ⚠️ Advertencias

1. **Backtest ≠ Futuro**: Resultados pasados no garantizan rendimiento futuro
2. **Sobreoptimización**: Evita ajustar demasiados parámetros a datos históricos
3. **Costos reales**: Incluye comisiones, slippage e impuestos
4. **Riesgo de cola**: Los backtests no capturan eventos "cisne negro"

## 🎯 Próximos Pasos Sugeridos

1. **Walk-Forward Analysis**: Validar estrategia en datos out-of-sample
2. **Monte Carlo Simulation**: Evaluar robustez con=randomización
3. **Agregar más activos**: GLD (oro), VNQ (real estate), QQQ (tech)
4. **Optimizar rebalanceo**: ¿Semanal, mensual, trimestral?
5. **Integrar noticias/sentiment**: Filtros basados en VIX o Fear & Greed

## 📚 Referencias

- [Portfolio Charts - 60/40 Backtest](https://www.portfoliocharts.com/charts/stock-portfolio-1976-2020)
- [Mebane-Faber Asset Allocation Research](https://cssanalytix.com/research/timing-your-model-portfolio/)
- [QuantStart - Trading Strategies](https://www.quantstart.com/articles/)

---

**Disclaimer**: Este proyecto es educativo. No constituye asesoría financiera. Opera bajo tu propia responsabilidad.