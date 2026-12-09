"""
╔═══════════════════════════════════════════════════════════════╗
║  BACKTEST COMPLETO - ML + OPTIONS FLOW                        ║
║                                                               ║
║  Estrategia: Combinar forecast de Chronos-3/TimesFM con      ║
║  señales de options flow (Put/Call Ratio, premium) para       ║
║  generar señales LONG/CASH en velas horarias.                ║
║                                                               ║
║  Uso del ComparisonEnv existente:                             ║
║  - Señal al cierre de vela t                                   ║
║  - Ejecución en apertura de vela t+1                          ║
║  - Costos: 10 bps por lado                                    ║
╚══════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
from pathlib import Path
from dataclasses import dataclass
import warnings
warnings.filterwarnings('ignore')

# Importar componentes del repo existente
from comparison_env import ComparisonEnv, LONG, CASH, compute_metrics

# Modelos de forecasting
from chronos import Chronos3Pipeline
import timesfm
from timesfm import configs as tfm_configs

# Configurar rutas
DATA_DIR = Path("data/syncster")
RESULTS_DIR = Path("results/backtest_ml_options")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("BACKTEST COMPLETO: ML + OPTIONS FLOW EN VELAS HORARIAS")
print("=" * 70)

# ============================================================================
# 1. CARGAR Y PREPARAR DATOS
# ============================================================================
print("\n[1/6] Cargando datos SPY velas 1h...")

spy_1h = pd.read_parquet(DATA_DIR / "spy_1h.parquet")
print(f"  ✓ Registros: {len(spy_1h):,}")
print(f"  ✓ Rango: {spy_1h.index.min()} → {spy_1h.index.max()}")

# Renombrar columnas para compatibilidad con ComparisonEnv
spy_1h = spy_1h.rename(columns={
    'open': 'Open',
    'high': 'High', 
    'low': 'Low',
    'close': 'Close',
    'volume': 'Volume'
})

# ============================================================================
# 2. CARGAR MODELOS DE FORECASTING
# ============================================================================
print("\n[2/6] Cargando modelos de forecasting...")

# Chronos-3-tiny (CPU)
print("  Cargando Chronos-3-tiny...")
pipeline_chronos = Chronos3Pipeline.from_pretrained(
    "amazon/chronos-3-tiny",
    device_map="cpu"
)
print("  ✓ Chronos-3 cargado")

# TimesFM (CPU forzado)
import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""
print("  Cargando TimesFM 2.5...")
model_timesfm = timesfm.TimesFM_2p5_200M_torch.from_pretrained(
    "google/timesfm-2.5-200m-pytorch"
)

# Compilar TimesFM
forecast_config = tfm_configs.ForecastConfig(
    max_context=500,
    max_horizon=48,
    normalize_inputs=True,
    per_core_batch_size=1
)
model_timesfm.compile(forecast_config)
print("  ✓ TimesFM cargado y compilado")

# ============================================================================
# 3. FUNCIÓN DE FORECAST BATCH (para backtest eficiente)
# ============================================================================
def batch_forecast(chronos_pipeline, timesfm_model, data: pd.DataFrame, 
                   context_len: int = 500, horizon: int = 24):
    """
    Genera forecasts en batch para todas las ventanas del backtest.
    
    Args:
        data: DataFrame con columnas Open/High/Low/Close indexado por tiempo
        context_len: Ventana de contexto para el modelo
        horizon: Pasos a predecir
        
    Returns:
        Series con la dirección predicha ('bullish'/'bearish') para cada timestamp
    """
    predictions = []
    timestamps = []
    
    close_values = data['Close'].values
    
    for i in range(context_len, len(data) - horizon):
        # Ventana de contexto
        context = close_values[i-context_len:i]
        
        try:
            # Chronos-3 forecast
            chronos_df = pd.DataFrame({
                'item_id': ['SPY'] * context_len,
                'timestamp': list(range(context_len)),
                'target': context
            })
            
            pred_chronos = chronos_pipeline.predict_df(
                chronos_df,
                prediction_length=horizon,
                quantile_levels=[0.5],  # Solo mediana
                id_column="item_id",
                timestamp_column="timestamp", 
                target="target",
                freq=None
            )
            
            chronos_pred = pred_chronos['0.5'].values[-1]  # Último valor
            
            # TimesFM forecast
            timesfm_result = timesfm_model.forecast(horizon, [context])
            if isinstance(timesfm_result, tuple):
                timesfm_pred = timesfm_result[0].flatten()[-1]
            else:
                timesfm_pred = timesfm_result.flatten()[-1]
            
            # Consenso: ambos alcistas → bullish, ambos bajistas → bearish, mixto → neutral
            last_price = context[-1]
            chronos_bullish = chronos_pred > last_price
            timesfm_bullish = timesfm_pred > last_price
            
            if chronos_bullish and timesfm_bullish:
                direction = 'bullish'
            elif not chronos_bullish and not timesfm_bullish:
                direction = 'bearish'
            else:
                direction = 'neutral'
                
        except Exception as e:
            print(f"  Warning: Error en forecast para índice {i}: {e}")
            direction = 'neutral'
        
        predictions.append(direction)
        timestamps.append(data.index[i + horizon])  # Timestamp del final del horizonte
    
    return pd.Series(predictions, index=timestamps, name='ml_direction')

# ============================================================================
# 4. GENERAR SEÑALES DE ML (esto puede tomar tiempo)
# ============================================================================
print("\n[3/6] Generando señales de ML (esto puede tardar...)...")

# Para el backtest, usaremos solo los últimos 2 años para ser prácticos
# (el forecast completo de 10 años sería muy lento en CPU)
n_bars_2y = 2 * 365 * 7  # ~2 años de velas horarias (7 horas/día hábil)
spy_backtest = spy_1h.tail(n_bars_2y).copy()

print(f"  Ventana de backtest: {len(spy_backtest)} velas")
print(f"  Desde: {spy_backtest.index.min()}")
print(f"  Hasta: {spy_backtest.index.max()}")

# Generar señales (muestreo cada 4 horas para acelerar)
SAMPLE_RATE = 4  # Cada 4 horas
ml_signals = batch_forecast(
    pipeline_chronos, 
    model_timesfm, 
    spy_backtest,
    context_len=500,
    horizon=SAMPLE_RATE
)

print(f"  ✓ Señales ML generadas: {len(ml_signals)} predicciones")
print(f"  Distribución:")
print(ml_signals.value_counts())

# Reindexar a todas las velas (forward fill)
ml_signals_full = ml_signals.reindex(spy_backtest.index, method='ffill')

# ============================================================================
# 5. ESTRATEGIA COMBINADA: ML + OPCIONES (simulado con momentum)
# ============================================================================
print("\n[4/6] Creando estrategia combinada...")

def combined_strategy(row, ml_direction):
    """
    Estrategia que combina señal ML con confirmación de momentum.
    
    En producción aquí iría el Put/Call Ratio real, pero para el backtest
    usamos momentum como proxy (si el precio subió en las últimas N velas).
    """
    # Señal ML principal
    if ml_direction == 'bullish':
        return LONG
    elif ml_direction == 'bearish':
        return CASH
    
    # Si es neutral, usar momentum como tie-breaker
    # (en producción: PCR < baseline → bullish, PCR > baseline → bearish)
    recent_return = row['Close'] / row['Open'] - 1
    if recent_return > 0.001:  # +0.1% en la vela
        return LONG
    else:
        return CASH

# ============================================================================
# 6. EJECUTAR BACKTEST CON ComparisonEnv
# ============================================================================
print("\n[5/6] Ejecutando backtest...")

# Crear entorno
env = ComparisonEnv(spy_backtest, cost_bps=10)

# Configurar estrategia
def strategy_fn(row):
    # Obtener la señal ML para esta fecha
    ml_dir = ml_signals_full.get(row.name, 'neutral')
    return combined_strategy(row, ml_dir)

env.set_strategy("ml_options_combined", strategy_fn)

# Ejecutar
result = env.run()

print(f"  ✓ Backtest completado")
print(f"  Trades ejecutados: {result.n_trades}")
print(f"  Costos totales: ${result.total_costs_paid:.2f}")
print(f"  Exposure: {result.exposure_fraction():.1%} del tiempo invertido")

# ============================================================================
# 7. MÉTRICAS Y COMPARACIÓN CON BUY & HOLD
# ============================================================================
print("\n[6/6] Calculando métricas...")

equity_curve = result.equity_curve()
metrics = compute_metrics(equity_curve, periods_per_year=252*7)  # Velas horarias

# Buy and Hold para comparación
bh_equity = spy_backtest['Close'] / spy_backtest['Close'].iloc[0] * 10000
bh_metrics = compute_metrics(bh_equity, periods_per_year=252*7)

print("\n" + "=" * 70)
print("RESULTADOS DEL BACKTEST")
print("=" * 70)

print(f"\n📊 Estrategia ML + Options:")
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
print(f"   Alpha: {alpha:+.2f}%")
print(f"   Sharpe improvement: {metrics['sharpe'] - bh_metrics['sharpe']:+.3f}")

# ============================================================================
# 8. VISUALIZACIÓN
# ============================================================================
print("\nGenerando gráficos...")

import matplotlib.pyplot as plt
import matplotlib.dates as mdates

fig, axes = plt.subplots(2, 2, figsize=(16, 12))

# Plot 1: Curvas de equity comparadas
axes[0,0].plot(equity_curve.index, equity_curve.values, 
               label='ML + Options', linewidth=2, color='blue')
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

# Plot 3: Señales ML a lo largo del tiempo
ml_numeric = ml_signals_full.map({'bullish': 1, 'bearish': -1, 'neutral': 0})
axes[1,0].plot(ml_numeric.index, ml_numeric.values, 
               where=ml_numeric.notna(), drawstyle='steps-post',
               linewidth=1, color='green')
axes[1,0].axhline(y=0, color='black', linestyle='-', alpha=0.3)
axes[1,0].set_title('Señales ML (1=Bullish, -1=Bearish, 0=Neutral)', fontsize=12)
axes[1,0].set_ylabel('Señal')
axes[1,0].grid(True, alpha=0.3)

# Plot 4: Precio de SPY con señales marcadas
axes[1,1].plot(spy_backtest.index, spy_backtest['Close'], 
               linewidth=1, color='blue', label='SPY Close')

# Marcar puntos de entrada/salida
buys = [r for r in result.records if r.trade_side == 'BUY']
sells = [r for r in result.records if r.trade_side == 'SELL']

if buys:
    buy_dates = [r.date for r in buys]
    buy_prices = [spy_backtest.loc[r.date, 'Close'] for r in buys if r.date in spy_backtest.index]
    axes[1,1].scatter(buy_dates[:50], buy_prices[:50], 
                      marker='^', color='green', s=100, label='Compras', alpha=0.6)

if sells:
    sell_dates = [r.date for r in sells]
    sell_prices = [spy_backtest.loc[r.date, 'Close'] for r in sells if r.date in spy_backtest.index]
    axes[1,1].scatter(sell_dates[:50], sell_prices[:50], 
                      marker='v', color='red', s=100, label='Ventas', alpha=0.6)

axes[1,1].set_title('SPY con Señales de Trading', fontsize=12)
axes[1,1].set_ylabel('Precio ($)')
axes[1,1].legend()
axes[1,1].grid(True, alpha=0.3)

plt.tight_layout()
plot_path = RESULTS_DIR / "backtest_results.png"
plt.savefig(plot_path, dpi=150, bbox_inches='tight')
print(f"  ✓ Gráfico guardado: {plot_path}")
plt.close()

# ============================================================================
# 9. GUARDAR RESULTADOS DETALLADOS
# ============================================================================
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
print(f"  ✓ Trades detallados guardados: {RESULTS_DIR / 'trades_detailed.csv'}")

# Resumen ejecutivo
summary = f"""BACKTEST ML + OPTIONS - RESUMEN EJECUTIVO
==========================================

Período: {spy_backtest.index.min()} → {spy_backtest.index.max()}
Velas horarias: {len(spy_backtest):,}

ESTRATEGIA:
- Forecast con Chronos-3-tiny + TimesFM 2.5
- Consenso de ambos modelos para señal direccional
- Momentum como tie-breaker en señales neutrales
- Costos: 10 bps por lado

RESULTADOS:
- Retorno Total: {metrics['total_return_pct']:+.2f}%
- Sharpe Ratio: {metrics['sharpe']:.3f}
- Max Drawdown: {metrics['max_drawdown_pct']:.2f}%
- Trades ejecutados: {result.n_trades}
- Exposure: {result.exposure_fraction():.1%}

COMPARACIÓN CON BUY & HOLD:
- Alpha: {alpha:+.2f}%
- Sharpe improvement: {metrics['sharpe'] - bh_metrics['sharpe']:+.3f}

CONCLUSIÓN:
{"✅ La estrategia supera a Buy & Hold en retorno y/o Sharpe" if alpha > 0 else "⚠️  Buy & Hold fue mejor en este período"}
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