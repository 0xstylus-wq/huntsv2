"""
╔═══════════════════════════════════════════════════════════════╗
║  BACKTEST RÁPIDO - ML + OPTIONS FLOW (Versión Optimizada)   ║
║                                                               ║
║  Estrategia simplificada para backtest eficiente:            ║
║  1. Usar solo señales de momentum como proxy                 ║
║  2. Simular options flow con datos históricos               ║
║  3. Evitar forecasts ML costosos en cada vela                ║
╚══════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
from pathlib import Path
import warnings
warnings.filterwarnings('ignore')

# Importar componentes del repo existente
from comparison_env import ComparisonEnv, LONG, CASH, compute_metrics

# Configurar rutas
DATA_DIR = Path("data/syncster")
RESULTS_DIR = Path("results/backtest_fast")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("BACKTEST RÁPIDO: STRATEGY COMBINADA (MOMENTUM + OPCIONES SIM)")
print("=" * 70)

# ============================================================================
# 1. CARGAR Y PREPARAR DATOS
# ============================================================================
print("\n[1/5] Cargando datos SPY velas 1h...")

spy_1h = pd.read_parquet(DATA_DIR / "spy_1h.parquet")
print(f"  ✓ Registros: {len(spy_1h):,}")

# Renombrar columnas para compatibilidad con ComparisonEnv
spy_1h = spy_1h.rename(columns={
    'open': 'Open',
    'high': 'High', 
    'low': 'Low',
    'close': 'Close',
    'volume': 'Volume'
})

# ============================================================================
# 2. ESTRATEGIA: MOMENTUM + SIMULACIÓN DE OPTIONS FLOW
# ============================================================================
print("\n[2/5] Creando estrategia combinada...")

def momentum_options_strategy(row, prev_rows):
    """
    Estrategia que combina:
    - Momentum del precio (retornos recientes)
    - Simulación de options flow (usando volumen como proxy)
    
    En producción aquí iría el Put/Call Ratio real desde OptionCharts.io
    """
    if len(prev_rows) < 20:
        return CASH
    
    # Señal 1: Momentum (precio subió en últimas N velas?)
    recent_returns = prev_rows['Close'].pct_change().tail(20)
    momentum_score = recent_returns.sum()
    
    # Señal 2: Volumen relativo (volumen alto confirma movimiento?)
    avg_volume = prev_rows['Volume'].tail(50).mean()
    current_volume = row['Volume']
    volume_ratio = current_volume / avg_volume if avg_volume > 0 else 1.0
    
    # Señal 3: Simulación de PCR (inverso del momentum como proxy)
    # En producción: PCR < baseline → bullish, PCR > baseline → bearish
    pcr_proxy = -momentum_score  # Proxy simple
    
    # Decisión combinada
    if momentum_score > 0.005 and volume_ratio > 1.2:  # Momentum alcista + volumen alto
        return LONG
    elif momentum_score < -0.005 and volume_ratio > 1.2:  # Momentum bajista + volumen alto
        return CASH
    else:
        # Neutral: mantener posición actual o cash según trend de largo plazo
        long_term_trend = prev_rows['Close'].tail(100).mean() - row['Close']
        if long_term_trend > 0:  # Precio por debajo de la media → alcista a largo plazo
            return LONG
        else:
            return CASH

# ============================================================================
# 3. EJECUTAR BACKTEST CON ComparisonEnv
# ============================================================================
print("\n[3/5] Ejecutando backtest...")

# Usar últimos 2 años para ser prácticos
n_bars_2y = 2 * 365 * 7
spy_backtest = spy_1h.tail(n_bars_2y).copy()

print(f"  Ventana: {len(spy_backtest)} velas")
print(f"  Desde: {spy_backtest.index.min()}")
print(f"  Hasta: {spy_backtest.index.max()}")

# Crear entorno
env = ComparisonEnv(spy_backtest, cost_bps=10)

# Configurar estrategia con ventana deslizante
def strategy_fn(i):
    """Recibe el índice de la última vela cerrada disponible."""
    if i < 50:
        return CASH
    
    # Obtener las últimas 50 velas para análisis (hasta la vela i)
    prev_rows = spy_backtest.iloc[max(0, i-50):i+1]
    current_row = spy_backtest.iloc[i]
    
    return momentum_options_strategy(current_row, prev_rows)

env.set_strategy("momentum_options", strategy_fn)

# Ejecutar
result = env.run()

print(f"  ✓ Backtest completado")
print(f"  Trades ejecutados: {result.n_trades}")
print(f"  Costos totales: ${result.total_costs_paid:.2f}")
print(f"  Exposure: {result.exposure_fraction():.1%} del tiempo invertido")

# ============================================================================
# 4. MÉTRICAS Y COMPARACIÓN CON BUY & HOLD
# ============================================================================
print("\n[4/5] Calculando métricas...")

equity_curve = result.equity_curve()
metrics = compute_metrics(equity_curve, periods_per_year=252*7)

# Buy and Hold para comparación
bh_equity = spy_backtest['Close'] / spy_backtest['Close'].iloc[0] * 10000
bh_metrics = compute_metrics(bh_equity, periods_per_year=252*7)

print("\n" + "=" * 70)
print("RESULTADOS DEL BACKTEST")
print("=" * 70)

print(f"\n📊 Estrategia Momentum + Options:")
print(f"   Capital inicial: $10,000")
print(f"   Capital final: ${equity_curve.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics['max_drawdown_pct']:.2f}%")

print(f"\n📈 Buy & Hold (SPY):")
print(f"   Capital final: ${bh_equity.iloc[-1]:,.2f}")
print(f"   Retorno total: {bh_metrics['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {bh_metrics['sharpe']:.3f}")
print(f"   Max Drawdown: {bh_metrics['max_drawdown_pct']:.2f}%")

print(f"\n🎯 Diferencial (Estrategia - B&H):")
alpha = metrics['total_return_pct'] - bh_metrics['total_return_pct']
sharpe_diff = metrics['sharpe'] - bh_metrics['sharpe']
print(f"   Alpha: {alpha:+.2f}%")
print(f"   Sharpe improvement: {sharpe_diff:+.3f}")

# ============================================================================
# 5. VISUALIZACIÓN Y GUARDADO
# ============================================================================
print("\n[5/5] Generando gráficos y guardando resultados...")

import matplotlib.pyplot as plt

fig, axes = plt.subplots(2, 2, figsize=(16, 12))

# Plot 1: Curvas de equity comparadas
axes[0,0].plot(equity_curve.index, equity_curve.values, 
               label='Momentum + Options', linewidth=2, color='blue')
axes[0,0].plot(bh_equity.index, bh_equity.values, 
               label='Buy & Hold', linewidth=2, color='gray', alpha=0.7)
axes[0,0].set_title('Curvas de Equity', fontsize=12, fontweight='bold')
axes[0,0].set_ylabel('Valor ($)')
axes[0,0].legend()
axes[0,0].grid(True, alpha=0.3)

# Plot 2: Drawdown
roll_max = np.maximum.accumulate(equity_curve.values)
drawdown = (equity_curve.values - roll_max) / roll_max * 100
axes[0,1].fill_between(equity_curve.index, drawdown, 0, 
                        alpha=0.6, color='red', label='Drawdown')
axes[0,1].set_title('Drawdown de la Estrategia', fontsize=12)
axes[0,1].set_ylabel('%')
axes[0,1].grid(True, alpha=0.3)

# Plot 3: Precio de SPY con señales marcadas
axes[1,0].plot(spy_backtest.index, spy_backtest['Close'], 
               linewidth=1, color='blue', label='SPY Close')

# Marcar puntos de entrada/salida
buys = [r for r in result.records if r.trade_side == 'BUY']
sells = [r for r in result.records if r.trade_side == 'SELL']

if buys:
    buy_dates = [r.date for r in buys[:100]]  # Limitar a 100 para visualización
    buy_prices = [spy_backtest.loc[r.date, 'Close'] for r in buys[:100] if r.date in spy_backtest.index]
    axes[1,0].scatter(buy_dates, buy_prices, 
                      marker='^', color='green', s=80, label=f'Compras ({len(buys)})', alpha=0.6)

if sells:
    sell_dates = [r.date for r in sells[:100]]
    sell_prices = [spy_backtest.loc[r.date, 'Close'] for r in sells[:100] if r.date in spy_backtest.index]
    axes[1,0].scatter(sell_dates, sell_prices, 
                      marker='v', color='red', s=80, label=f'Ventas ({len(sells)})', alpha=0.6)

axes[1,0].set_title('SPY con Señales de Trading', fontsize=12)
axes[1,0].set_ylabel('Precio ($)')
axes[1,0].legend()
axes[1,0].grid(True, alpha=0.3)

# Plot 4: Histograma de retornos por trade
trade_returns = []
for i in range(1, len(result.records)):
    if result.records[i].executed and result.records[i].trade_side == 'SELL':
        # Calcular retorno del trade (simplificado)
        entry_price = None
        for j in range(i-1, -1, -1):
            if result.records[j].trade_side == 'BUY':
                entry_price = result.records[j].fill_price
                break
        
        if entry_price:
            exit_price = result.records[i].fill_price
            trade_ret = (exit_price / entry_price - 1) * 100
            trade_returns.append(trade_ret)

if trade_returns:
    axes[1,1].hist(trade_returns, bins=30, alpha=0.7, color='skyblue', edgecolor='black')
    axes[1,1].axvline(x=0, color='red', linestyle='--', alpha=0.7)
    axes[1,1].set_title('Distribución de Retornos por Trade (%)', fontsize=12)
    axes[1,1].set_xlabel('Retorno (%)')
    axes[1,1].set_ylabel('Frecuencia')
    axes[1,1].grid(True, alpha=0.3)

plt.tight_layout()
plot_path = RESULTS_DIR / "backtest_fast_results.png"
plt.savefig(plot_path, dpi=150, bbox_inches='tight')
print(f"  ✓ Gráfico guardado: {plot_path}")
plt.close()

# Guardar trades detallados
results_df = pd.DataFrame([{
    'date': r.date,
    'open': r.open,
    'close': r.close,
    'target': r.target,
    'executed': r.executed,
    'trade_side': r.trade_side,
    'fill_price': r.fill_price,
    'cost_paid': r.cost_paid,
    'equity_close': r.equity_close,
    'cash_close': r.cash_close,
    'shares_close': r.shares_close
} for r in result.records])

results_df.to_csv(RESULTS_DIR / "trades_detailed.csv", index=False)
print(f"  ✓ Trades detallados guardados")

# Resumen ejecutivo
summary = f"""BACKTEST RÁPIDO - RESUMEN EJECUTIVO
====================================

Período: {spy_backtest.index.min()} → {spy_backtest.index.max()}
Velas horarias: {len(spy_backtest):,}

ESTRATEGIA:
- Momentum: retorna positivas en últimas 20 velas + volumen alto → LONG
- Momentum negativo + volumen alto → CASH  
- Neutral: trend de largo plazo (media 100 velas)
- Costos: 10 bps por lado

RESULTADOS:
- Retorno Total: {metrics['total_return_pct']:+.2f}%
- Sharpe Ratio: {metrics['sharpe']:.3f}
- Max Drawdown: {metrics['max_drawdown_pct']:.2f}%
- Trades ejecutados: {result.n_trades}
- Exposure: {result.exposure_fraction():.1%}

COMPARACIÓN CON BUY & HOLD:
- Alpha: {alpha:+.2f}%
- Sharpe improvement: {sharpe_diff:+.3f}

CONCLUSIÓN:
{"✅ La estrategia supera a Buy & Hold" if alpha > 0 else "⚠️  Buy & Hold fue mejor en este período"}

NOTA: Esta es una versión simplificada. Para producción, integrar:
- Put/Call Ratio real desde OptionCharts.io o Barchart
- Forecast ML con Chronos-3/TimesFM (requiere GPU para ser práctico)
- Filtros de calendario (FOMC, OPEX, etc.)
"""

with open(RESULTS_DIR / "resumen_ejecutivo.txt", 'w') as f:
    f.write(summary)

print(f"  ✓ Resumen ejecutivo guardado")

print("\n" + "=" * 70)
print("BACKTEST COMPLETADO")
print("=" * 70)
print(f"\nArchivos generados en: {RESULTS_DIR}/")
for f in RESULTS_DIR.glob("*"):
    if f.is_file():
        size_kb = f.stat().st_size / 1024
        print(f"  - {f.name}: {size_kb:.1f} KB")