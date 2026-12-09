#!/usr/bin/env python3
"""
Backtesting mejorado del ensemble híbrido
Con position sizing más agresivo y melhor gestión de señales
"""

import pandas as pd
import numpy as np
import torch
import torch.nn as nn
from pathlib import Path
import json
import warnings
warnings.filterwarnings('ignore')

print("="*80)
print("BACKTESTING MEJORADO: ENSEMBLE HÍBRIDO v2.0")
print("="*80)

# ============================================================================
# 1. CARGAR MODELO MAMBA
# ============================================================================

class SimpleMambaTimeSeries(nn.Module):
    def __init__(self, input_size=1, hidden_size=128, num_layers=3):
        super(SimpleMambaTimeSeries, self).__init__()
        self.input_proj = nn.Linear(input_size, hidden_size)
        self.state_transition = nn.Linear(hidden_size, hidden_size)
        self.output_proj = nn.Linear(hidden_size, 1)
        self.conv1d = nn.Conv1d(in_channels=hidden_size, out_channels=hidden_size, 
                                kernel_size=4, padding='same')
        self.gate = nn.Sequential(nn.Linear(hidden_size, hidden_size), nn.Sigmoid())
        
    def forward(self, x):
        h = self.input_proj(x)
        h_conv = self.conv1d(h.transpose(1, 2)).transpose(1, 2)
        h = h + h_conv
        gate_values = self.gate(h)
        state = self.state_transition(h) * gate_values
        output = self.output_proj(state)
        return output[:, -1, :]

mamba_path = Path("results/mamba_cpu_evaluation/mamba_model.pth")
checkpoint_mamba = torch.load(mamba_path, map_location='cpu', weights_only=False)
model_mamba = SimpleMambaTimeSeries()
model_mamba.load_state_dict(checkpoint_mamba['model_state_dict'])
model_mamba.eval()

mamba_mean = float(checkpoint_mamba['mean'])
mamba_std = float(checkpoint_mamba['std'])

print(f"✓ Mamba model loaded")

# ============================================================================
# 2. CARGAR DATOS
# ============================================================================

data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

# Use last 3 years for more comprehensive backtest
backtest_df = df.tail(756).copy()  # ~3 years
print(f"Backtesting period: {backtest_df.index[0]} to {backtest_df.index[-1]}")
print(f"Total days: {len(backtest_df)}")

# ============================================================================
# 3. FUNCIONES MEJORADAS
# ============================================================================

def predict_price_mamba(prices, context_length=60):
    """Predict next price using Mamba"""
    if len(prices) < context_length:
        return None
    
    normalized = (prices[-context_length:] - mamba_mean) / mamba_std
    
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
        pred_normalized = model_mamba(input_tensor).item()
    
    predicted_price = pred_normalized * mamba_std + mamba_mean
    return predicted_price

def calculate_technical_indicators(prices):
    """Calculate simple technical indicators"""
    
    if len(prices) < 20:
        return {'momentum': 0, 'trend': 0}
    
    # Momentum: last 5 days vs previous 15 days
    momentum = np.mean(prices[-5:]) / np.mean(prices[-20:-5]) - 1
    
    # Trend: price vs 20-day SMA
    sma_20 = np.mean(prices[-20:])
    trend = (prices[-1] - sma_20) / sma_20
    
    return {
        'momentum': momentum,
        'trend': trend,
        'sma_20': sma_20
    }

def generate_enhanced_signal(prices, date_idx):
    """
    Enhanced signal generation with better thresholds
    More aggressive but still risk-managed
    """
    
    current_price = prices[-1]
    
    # Get Mamba prediction
    predicted_price = predict_price_mamba(prices)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'allocation': 0.5, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    
    # Get technical indicators
    tech = calculate_technical_indicators(prices)
    
    # Calculate composite score
    # Mamba signal (weight: 60%)
    if abs(expected_return) > 0.015:  # Lower threshold for more signals
        mamba_score = np.sign(expected_return) * min(abs(expected_return) / 0.03, 1.0)
    else:
        mamba_score = 0
    
    # Momentum signal (weight: 25%)
    momentum_score = np.clip(tech['momentum'] * 10, -1, 1)  # Scale appropriately
    
    # Trend signal (weight: 15%)
    trend_score = np.clip(tech['trend'] * 5, -1, 1)
    
    # Weighted combination
    composite_score = (
        0.60 * mamba_score +
        0.25 * momentum_score +
        0.15 * trend_score
    )
    
    # Determine allocation based on score (more aggressive mapping)
    if composite_score > 0.6:
        signal = 'STRONG_BUY'
        target_allocation = 1.0
    elif composite_score > 0.3:
        signal = 'BUY'
        target_allocation = 0.8
    elif composite_score > 0.1:
        signal = 'WEAK_BUY'
        target_allocation = 0.6
    elif composite_score < -0.6:
        signal = 'STRONG_SELL'
        target_allocation = 0.0
    elif composite_score < -0.3:
        signal = 'SELL'
        target_allocation = 0.2
    elif composite_score < -0.1:
        signal = 'WEAK_SELL'
        target_allocation = 0.4
    else:
        signal = 'HOLD'
        target_allocation = 0.5  # Neutral position
    
    confidence = min(abs(composite_score), 1.0)
    
    return {
        'signal': signal,
        'allocation': target_allocation,
        'confidence': confidence,
        'predicted_price': predicted_price,
        'expected_return': expected_return * 100,
        'composite_score': composite_score,
        'components': {
            'mamba': mamba_score,
            'momentum': momentum_score,
            'trend': trend_score
        }
    }

# ============================================================================
# 4. BACKTESTING CON MEJOR GESTIÓN
# ============================================================================

print("\nEjecutando backtesting mejorado...\n")

capital_inicial = 100000
capital_actual = capital_inicial
acciones = 0
precio_entrada_promedio = 0

trades = []
daily_values = []

prices = backtest_df['Close'].values
dates = backtest_df.index

start_idx = 60

for i in range(start_idx, len(prices)):
    current_price = prices[i]
    current_date = dates[i]
    
    historical_prices = prices[:i]
    
    # Generate enhanced signal
    signal_data = generate_enhanced_signal(historical_prices, i)
    
    signal = signal_data['signal']
    target_allocation = signal_data['allocation']
    confidence = signal_data['confidence']
    
    # Current allocation
    portfolio_value = capital_actual + (acciones * current_price)
    current_allocation = (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
    
    # Rebalance if needed (with threshold to avoid excessive trading)
    rebalance_threshold = 0.15  # Only rebalance if difference > 15%
    
    if abs(target_allocation - current_allocation) > rebalance_threshold:
        
        if target_allocation > current_allocation:
            # BUY
            dollars_to_invest = portfolio_value * (target_allocation - current_allocation)
            
            if dollars_to_invest > 0 and capital_actual >= dollars_to_invest:
                new_shares = dollars_to_invest / current_price
                
                # Update average entry price
                total_cost = (acciones * precio_entrada_promedio) + dollars_to_invest
                acciones += new_shares
                if acciones > 0:
                    precio_entrada_promedio = total_cost / acciones
                
                capital_actual -= dollars_to_invest
                
                trades.append({
                    'date': current_date,
                    'action': 'BUY',
                    'price': current_price,
                    'shares': new_shares,
                    'value': dollars_to_invest,
                    'signal': signal,
                    'confidence': confidence,
                    'allocation_before': current_allocation,
                    'allocation_after': target_allocation
                })
        
        else:
            # SELL
            shares_to_sell = acciones * (current_allocation - target_allocation) / current_allocation
            
            if shares_to_sell > 0 and shares_to_sell <= acciones:
                proceeds = shares_to_sell * current_price
                
                acciones -= shares_to_sell
                capital_actual += proceeds
                
                trades.append({
                    'date': current_date,
                    'action': 'SELL',
                    'price': current_price,
                    'shares': shares_to_sell,
                    'value': proceeds,
                    'signal': signal,
                    'confidence': confidence,
                    'allocation_before': current_allocation,
                    'allocation_after': target_allocation
                })
    
    # Record daily values
    portfolio_value = capital_actual + (acciones * current_price)
    daily_values.append({
        'date': current_date,
        'portfolio_value': portfolio_value,
        'cash': capital_actual,
        'shares': acciones,
        'stock_value': acciones * current_price,
        'allocation': (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0,
        'signal': signal,
        'confidence': confidence
    })

# ============================================================================
# 5. CÁLCULO DE MÉTRICAS
# ============================================================================

valor_final = capital_actual + (acciones * prices[-1])
retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100

daily_values_df = pd.DataFrame(daily_values)
daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
daily_values_df = daily_values_df.set_index('date')

# Daily returns
daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()

# Sharpe ratio
sharpe_ratio = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0

# Maximum drawdown
cumulative_max = daily_values_df['portfolio_value'].expanding().max()
drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
max_drawdown = drawdown.min() * 100

# Calmar ratio (return / max drawdown)
calmar_ratio = abs(retorno_total / max_drawdown) if max_drawdown != 0 else 0

# Win rate from trades
trades_df = pd.DataFrame(trades)
if len(trades_df) > 0:
    # Count profitable round trips (simplified)
    buy_trades = trades_df[trades_df['action'] == 'BUY']
    sell_trades = trades_df[trades_df['action'] == 'SELL']
    
    # Simple win rate: percentage of sells at higher price than corresponding buys
    winning_trades = 0
    total_round_trips = min(len(buy_trades), len(sell_trades))
    
    for idx in range(total_round_trips):
        if idx < len(sell_trades) and idx < len(buy_trades):
            sell_price = sell_trades.iloc[idx]['price']
            buy_price = buy_trades.iloc[idx]['price']
            if sell_price > buy_price:
                winning_trades += 1
    
    win_rate = (winning_trades / total_round_trips * 100) if total_round_trips > 0 else 0
else:
    win_rate = 0

# Buy and Hold comparison
precio_inicial_bh = prices[start_idx]
precio_final_bh = prices[-1]
retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100

# Buy & Hold metrics for comparison
bh_daily_returns = pd.Series(prices[start_idx:]).pct_change().dropna()
bh_sharpe = np.mean(bh_daily_returns) / np.std(bh_daily_returns) * np.sqrt(252) if np.std(bh_daily_returns) > 0 else 0

cumulative_max_bh = pd.Series(prices[start_idx:]).expanding().max()
drawdown_bh = (pd.Series(prices[start_idx:]) - cumulative_max_bh) / cumulative_max_bh
max_drawdown_bh = drawdown_bh.min() * 100

# ============================================================================
# 6. RESULTADOS
# ============================================================================

print("\n" + "="*80)
print("RESULTADOS DEL BACKTESTING MEJORADO")
print("="*80)

print(f"\n📊 PERFORMANCE METRICS:")
print("-" * 80)
print(f"Capital inicial:           ${capital_inicial:>12,.2f}")
print(f"Capital final:             ${valor_final:>12,.2f}")
print(f"Ganancia/Pérdida:          ${(valor_final - capital_inicial):>12,.2f}")
print(f"Retorno total:             {retorno_total:>12.2f}%")
print(f"Sharpe Ratio:              {sharpe_ratio:>12.2f}")
print(f"Calmar Ratio:              {calmar_ratio:>12.2f}")
print(f"Max Drawdown:              {max_drawdown:>12.2f}%")
print(f"Win Rate:                  {win_rate:>12.1f}%")
print(f"Número de trades:          {len(trades):>12d}")

print(f"\n📈 COMPARACIÓN CON BUY & HOLD:")
print("-" * 80)
print(f"{'Métrica':<25} {'Estrategia':<15} {'Buy&Hold':<15} {'Diferencia':<15}")
print("-" * 80)
print(f"{'Retorno Total':<25} {retorno_total:>14.2f}% {retorno_bh:>14.2f}% {retorno_total-retorno_bh:>+14.2f} pts")
print(f"{'Sharpe Ratio':<25} {sharpe_ratio:>14.2f}  {bh_sharpe:>14.2f}  {sharpe_ratio-bh_sharpe:>+14.2f}")
print(f"{'Max Drawdown':<25} {max_drawdown:>13.2f}% {max_drawdown_bh:>13.2f}% {max_drawdown-max_drawdown_bh:>+13.2f} pts")

if retorno_total > retorno_bh:
    print(f"\n✅ La estrategia SUPERÓ a Buy & Hold por {retorno_total - retorno_bh:.2f} puntos!")
else:
    print(f"\n⚠️ Buy & Hold superó por {retorno_bh - retorno_total:.2f} puntos")

print(f"\n🎯 ANÁLISIS DE SEÑALES:")
print("-" * 80)
signal_counts = daily_values_df['signal'].value_counts()
for sig, count in signal_counts.items():
    pct = (count / len(daily_values_df)) * 100
    print(f"{sig:>15}: {count:>4d} días ({pct:>5.1f}%)")

print(f"\n💼 ALOCACIÓN:")
avg_allocation = daily_values_df['allocation'].mean() * 100
min_allocation = daily_values_df['allocation'].min() * 100
max_allocation = daily_values_df['allocation'].max() * 100

print(f"Alocación promedio:     {avg_allocation:>6.1f}%")
print(f"Alocación mínima:       {min_allocation:>6.1f}%")
print(f"Alocación máxima:       {max_allocation:>6.1f}%")
print(f"Efectivo promedio:      {100 - avg_allocation:>6.1f}%")

# Time in market
time_in_market = (daily_values_df['allocation'] > 0.5).sum() / len(daily_values_df) * 100
print(f"Tiempo invertido (>50%): {time_in_market:>6.1f}%")

# Save results
output_dir = Path("results/backtest_ensemble_improved")
output_dir.mkdir(parents=True, exist_ok=True)

daily_values_df.to_csv(output_dir / "daily_portfolio_values.csv")

if len(trades) > 0:
    pd.DataFrame(trades).to_csv(output_dir / "trades_log.csv", index=False)

summary = {
    'initial_capital': float(capital_inicial),
    'final_capital': float(valor_final),
    'total_return_pct': float(retorno_total),
    'sharpe_ratio': float(sharpe_ratio),
    'calmar_ratio': float(calmar_ratio),
    'max_drawdown_pct': float(max_drawdown),
    'win_rate_pct': float(win_rate),
    'num_trades': len(trades),
    'buy_hold_return_pct': float(retorno_bh),
    'buy_hold_sharpe': float(bh_sharpe),
    'buy_hold_max_dd': float(max_drawdown_bh),
    'outperformance_points': float(retorno_total - retorno_bh),
    'avg_allocation_pct': float(avg_allocation),
    'time_in_market_pct': float(time_in_market),
    'backtest_period': f"{dates[start_idx]} to {dates[-1]}",
    'num_days': len(prices) - start_idx
}

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")

# ============================================================================
# 7. RESUMEN EJECUTIVO Y RECOMENDACIONES
# ============================================================================

print("\n" + "="*80)
print("RESUMEN EJECUTIVO Y RECOMENDACIONES")
print("="*80)

print(f"""
PERIODO DE BACKTESTING:
  • Fecha inicio: {dates[start_idx].strftime('%Y-%m-%d')}
  • Fecha fin:    {dates[-1].strftime('%Y-%m-%d')}
  • Días totales: {len(prices) - start_idx}

ESTRATEGIA MEJORADA v2.0:
  • Modelo precio: Mamba-Style Custom (60% weight)
  • Momentum: Short-term trend (25% weight)  
  • Trend analysis: vs SMA20 (15% weight)
  • Position sizing: Más agresivo con thresholds optimizados
  • Rebalancing: Threshold de 15% para evitar over-trading

RESULTADOS CLAVE:
  • Retorno: {retorno_total:.2f}% vs Buy&Hold {retorno_bh:.2f}% ({retorno_total-retorno_bh:+.2f} pts)
  • Sharpe: {sharpe_ratio:.2f} (Buy&Hold: {bh_sharpe:.2f})
  • Max DD: {max_drawdown:.2f}% (Buy&Hold: {max_drawdown_bh:.2f}%)
  • Win Rate: {win_rate:.1f}%
  • Trades ejecutados: {len(trades)}
  • Tiempo en mercado: {time_in_market:.1f}%

ANÁLISIS DE PERFORMANCE:
""")

# Detailed analysis
if retorno_total > retorno_bh:
    print("  ✅ EXCELENTE: La estrategia superó a Buy & Hold")
    print(f"     Outperformance: {retorno_total - retorno_bh:+.2f} puntos porcentuales")
    
    if sharpe_ratio > bh_sharpe:
        print("  ✅ Mejor risk-adjusted returns (Sharpe superior)")
    
    if max_drawdown > max_drawdown_bh:  # Less negative = better
        print(f"  ✅ Menor drawdown ({max_drawdown:.2f}% vs {max_drawdown_bh:.2f}%)")
        
elif retorno_total > retorno_bh * 0.9:
    print("  ⚠️ ACEPTABLE: Performance cercana a Buy & Hold")
    print(f"     Déficit: {retorno_bh - retorno_total:.2f} puntos")
    print("     Considerar optimizaciones adicionales")
    
else:
    print("  ❌ MEJORABLE: Significativamente peor que Buy & Hold")
    print(f"     Déficit: {retorno_bh - retorno_total:.2f} puntos")
    print("     Requiere revisión completa de estrategia")

print(f"""
RECOMENDACIONES ESPECÍFICAS:
""")

if retorno_total > retorno_bh and sharpe_ratio > 1.0:
    print("  1. ✅ DEPLOY EN PRODUCCIÓN Recomendado")
    print("     - La estrategia muestra edge claro sobre buy & hold")
    print("     - Risk-adjusted returns superiores")
    print("     - Paper trading por 2-4 semanas antes de full deployment")
    
elif retorno_total > retorno_bh * 0.95:
    print("  2. ⚠️ OPTIMIZAR ANTES DE DEPLOY")
    print("     - Performance cercana pero no superior")
    print("     - Ajustar thresholds de señal")
    print("     - Considerar ensemble con más modelos")
    print("     - Backtesting en períodos diferentes (bear markets)")
    
else:
    print("  3. ❌ REVISAR ESTRATEGIA COMPLETA")
    print("     - No muestra edge sobre buy & hold")
    print("     - Posibles problemas:")
    print("       * Thresholds muy conservadores/agresivos")
    print("       * Señales de baja calidad")
    print("       * Overfitting a datos históricos")
    print("     - Acciones:")
    print("       * Re-entrenar modelos con más datos")
    print("       * Agregar features adicionales")
    print("       * Probar en múltiples períodos de mercado")

print(f"""
PRÓXIMOS PASOS:
  1. Analizar trades_log.csv para patrones de error
  2. Identificar días con mayores pérdidas
  3. Optimizar parámetros basados en análisis
  4. Backtesting en diferentes períodos (2020, 2022 bear market)
  5. Paper trading si performance es consistente
  
ARCHIVOS GENERADOS:
  • results/backtest_ensemble_improved/daily_portfolio_values.csv
  • results/backtest_ensemble_improved/trades_log.csv  
  • results/backtest_ensemble_improved/backtest_summary.json
""")

print("="*80)
print("BACKTESTING MEJORADO COMPLETADO")
print("="*80)