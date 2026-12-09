#!/usr/bin/env python3
"""
Backtesting Final Optimizado
Balance entre retorno y riesgo, aprovechando fortalezas del ensemble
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
print("BACKTESTING FINAL OPTIMIZADO: ENSEMBLE HÍBRIDO v3.0")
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

print("✓ Mamba model loaded")

# ============================================================================
# 2. CARGAR DATOS - USAR PERÍODO MÁS LARGO
# ============================================================================

data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

# Use last 5 years for comprehensive backtest including different market conditions
backtest_df = df.tail(1260).copy()  # ~5 years
print(f"Backtesting period: {backtest_df.index[0]} to {backtest_df.index[-1]}")
print(f"Total days: {len(backtest_df)}")

# ============================================================================
# 3. ESTRATEGIA OPTIMIZADA - MÁS AGRESIVA PERO INTELIGENTE
# ============================================================================

def predict_price_mamba(prices, context_length=60):
    if len(prices) < context_length:
        return None
    
    normalized = (prices[-context_length:] - mamba_mean) / mamba_std
    
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
        pred_normalized = model_mamba(input_tensor).item()
    
    predicted_price = pred_normalized * mamba_std + mamba_mean
    return predicted_price

def calculate_advanced_indicators(prices):
    """Calculate multiple technical indicators"""
    
    if len(prices) < 50:
        return {'momentum_5': 0, 'momentum_10': 0, 'trend_20': 0, 'trend_50': 0}
    
    # Multiple momentum timeframes
    momentum_5 = np.mean(prices[-5:]) / np.mean(prices[-10:-5]) - 1
    momentum_10 = np.mean(prices[-10:]) / np.mean(prices[-20:-10]) - 1
    
    # Trend vs SMAs
    sma_20 = np.mean(prices[-20:])
    sma_50 = np.mean(prices[-50:])
    
    trend_20 = (prices[-1] - sma_20) / sma_20
    trend_50 = (prices[-1] - sma_50) / sma_50
    
    # Volatility (for risk adjustment)
    if len(prices) >= 21:
        returns = np.diff(prices[-21:]) / prices[-21:-1]  # Fixed: use -21: for both
        volatility = np.std(returns) * np.sqrt(252)  # Annualized
    else:
        volatility = 0.15  # Default moderate volatility
    
    return {
        'momentum_5': momentum_5,
        'momentum_10': momentum_10,
        'trend_20': trend_20,
        'trend_50': trend_50,
        'volatility': volatility
    }

def generate_optimized_signal(prices, date_idx):
    """
    Optimized signal generation:
    - More aggressive in bull markets
    - Protective in bear markets  
    - Uses multiple timeframes for confirmation
    """
    
    current_price = prices[-1]
    
    # Get Mamba prediction
    predicted_price = predict_price_mamba(prices)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'allocation': 0.5, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    
    # Get advanced indicators
    tech = calculate_advanced_indicators(prices)
    
    # Determine market regime based on long-term trend
    long_term_bullish = tech['trend_50'] > 0.02  # Price > 2% above SMA50
    short_term_bullish = tech['trend_20'] > 0
    
    # Component scores with adaptive weighting
    if long_term_bullish:
        # In bull market: be more aggressive, trust momentum more
        weights = {'mamba': 0.50, 'momentum': 0.30, 'trend': 0.20}
        
        # Mamba signal (amplified in bull markets)
        if expected_return > 0.01:
            mamba_score = min(expected_return / 0.02, 1.5)  # Can exceed 1.0
        elif expected_return < -0.01:
            mamba_score = max(expected_return / 0.02, -1.0)
        else:
            mamba_score = 0
            
    else:
        # In bear market: be more conservative, prioritize trend
        weights = {'mamba': 0.40, 'momentum': 0.20, 'trend': 0.40}
        
        # Mamba signal (dampened in bear markets)
        if expected_return > 0.01:
            mamba_score = min(expected_return / 0.03, 1.0)
        elif expected_return < -0.01:
            mamba_score = max(expected_return / 0.02, -1.5)  # More negative allowed
        else:
            mamba_score = 0
    
    # Momentum score (combined short and medium term)
    momentum_combined = (tech['momentum_5'] + tech['momentum_10']) / 2
    momentum_score = np.clip(momentum_combined * 15, -1.5, 1.5)
    
    # Trend score (weighted towards longer timeframe in bear markets)
    if long_term_bullish:
        trend_score = np.clip(tech['trend_20'] * 8, -1, 1)
    else:
        trend_score = np.clip(tech['trend_50'] * 5, -1.5, 1)
    
    # Weighted composite score
    composite_score = (
        weights['mamba'] * mamba_score +
        weights['momentum'] * momentum_score +
        weights['trend'] * trend_score
    )
    
    # Risk adjustment: reduce position in high volatility
    if tech['volatility'] > 0.25:  # High volatility (>25% annualized)
        risk_multiplier = 0.7
    elif tech['volatility'] > 0.20:
        risk_multiplier = 0.85
    else:
        risk_multiplier = 1.0
    
    composite_score *= risk_multiplier
    
    # Optimized allocation mapping (more aggressive)
    if composite_score > 0.8:
        signal = 'STRONG_BUY'
        target_allocation = min(1.0, 0.9 + composite_score * 0.1)
    elif composite_score > 0.5:
        signal = 'BUY'
        target_allocation = 0.75 + (composite_score - 0.5) * 0.5
    elif composite_score > 0.2:
        signal = 'WEAK_BUY'
        target_allocation = 0.6 + (composite_score - 0.2) * 0.5
    elif composite_score < -0.8:
        signal = 'STRONG_SELL'
        target_allocation = max(0.0, 0.1 + composite_score * 0.1)
    elif composite_score < -0.5:
        signal = 'SELL'
        target_allocation = max(0.0, 0.25 + (composite_score + 0.5) * 0.5)
    elif composite_score < -0.2:
        signal = 'WEAK_SELL'
        target_allocation = max(0.3, 0.4 + (composite_score + 0.2) * 0.5)
    else:
        signal = 'HOLD'
        target_allocation = 0.5
    
    confidence = min(abs(composite_score), 1.0)
    
    return {
        'signal': signal,
        'allocation': target_allocation,
        'confidence': confidence,
        'predicted_price': predicted_price,
        'expected_return': expected_return * 100,
        'composite_score': composite_score,
        'market_regime': 'BULL' if long_term_bullish else 'BEAR',
        'components': {
            'mamba': mamba_score,
            'momentum': momentum_score,
            'trend': trend_score
        }
    }

# ============================================================================
# 4. BACKTESTING CON GESTIÓN ÓPTIMA
# ============================================================================

print("\nEjecutando backtesting optimizado...\n")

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
    
    # Generate optimized signal
    signal_data = generate_optimized_signal(historical_prices, i)
    
    signal = signal_data['signal']
    target_allocation = signal_data['allocation']
    confidence = signal_data['confidence']
    market_regime = signal_data.get('market_regime', 'UNKNOWN')
    
    # Current allocation
    portfolio_value = capital_actual + (acciones * current_price)
    current_allocation = (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
    
    # Rebalance with adaptive threshold based on confidence
    rebalance_threshold = 0.10 + (1 - confidence) * 0.10  # Higher confidence = lower threshold
    
    if abs(target_allocation - current_allocation) > rebalance_threshold:
        
        if target_allocation > current_allocation:
            # BUY
            dollars_to_invest = portfolio_value * (target_allocation - current_allocation)
            
            if dollars_to_invest > 0 and capital_actual >= dollars_to_invest:
                new_shares = dollars_to_invest / current_price
                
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
                    'market_regime': market_regime,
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
                    'market_regime': market_regime,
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
        'confidence': confidence,
        'market_regime': market_regime
    })

# ============================================================================
# 5. CÁLCULO DE MÉTRICAS COMPLETAS
# ============================================================================

valor_final = capital_actual + (acciones * prices[-1])
retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100

daily_values_df = pd.DataFrame(daily_values)
daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
daily_values_df = daily_values_df.set_index('date')

# Daily returns
daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()

# Sharpe ratio (risk-free rate assumption: 2%)
rf_rate = 0.02 / 252  # Daily risk-free rate
excess_returns = daily_returns - rf_rate
sharpe_ratio = np.mean(excess_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0

# Sortino ratio (downside deviation only)
negative_returns = daily_returns[daily_returns < 0]
downside_deviation = np.std(negative_returns) if len(negative_returns) > 0 else 0.0001
sortino_ratio = np.mean(excess_returns) / downside_deviation * np.sqrt(252) if downside_deviation > 0 else 0

# Maximum drawdown
cumulative_max = daily_values_df['portfolio_value'].expanding().max()
drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
max_drawdown = drawdown.min() * 100

# Calmar ratio
calmar_ratio = abs(retorno_total / max_drawdown) if max_drawdown != 0 else 0

# Win rate and trade analysis
trades_df = pd.DataFrame(trades)
if len(trades_df) > 0:
    buy_trades = trades_df[trades_df['action'] == 'BUY']
    sell_trades = trades_df[trades_df['action'] == 'SELL']
    
    # Calculate P&L per round trip
    pnl_per_trade = []
    min_length = min(len(buy_trades), len(sell_trades))
    
    for idx in range(min_length):
        buy_price = buy_trades.iloc[idx]['price']
        sell_price = sell_trades.iloc[idx]['price']
        shares = min(buy_trades.iloc[idx]['shares'], sell_trades.iloc[idx]['shares'])
        
        pnl = (sell_price - buy_price) * shares
        pnl_per_trade.append(pnl)
    
    if len(pnl_per_trade) > 0:
        winning_trades = sum(1 for p in pnl_per_trade if p > 0)
        losing_trades = sum(1 for p in pnl_per_trade if p < 0)
        win_rate = (winning_trades / len(pnl_per_trade)) * 100
        
        avg_win = np.mean([p for p in pnl_per_trade if p > 0]) if winning_trades > 0 else 0
        avg_loss = np.mean([abs(p) for p in pnl_per_trade if p < 0]) if losing_trades > 0 else 0
        
        profit_factor = (winning_trades * avg_win) / (losing_trades * avg_loss) if losing_trades > 0 and avg_loss > 0 else float('inf')
    else:
        win_rate = 0
        avg_win = 0
        avg_loss = 0
        profit_factor = 0
else:
    win_rate = 0
    avg_win = 0
    avg_loss = 0
    profit_factor = 0

# Buy and Hold comparison with full metrics
precio_inicial_bh = prices[start_idx]
precio_final_bh = prices[-1]
retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100

bh_prices_series = pd.Series(prices[start_idx:])
bh_daily_returns = bh_prices_series.pct_change().dropna()
bh_excess_returns = bh_daily_returns - rf_rate
bh_sharpe = np.mean(bh_excess_returns) / np.std(bh_daily_returns) * np.sqrt(252) if np.std(bh_daily_returns) > 0 else 0

cumulative_max_bh = bh_prices_series.expanding().max()
drawdown_bh = (bh_prices_series - cumulative_max_bh) / cumulative_max_bh
max_drawdown_bh = drawdown_bh.min() * 100

# ============================================================================
# 6. RESULTADOS FINALES
# ============================================================================

print("\n" + "="*80)
print("RESULTADOS DEL BACKTESTING OPTIMIZADO v3.0")
print("="*80)

print(f"\n📊 PERFORMANCE METRICS:")
print("-" * 80)
print(f"Capital inicial:           ${capital_inicial:>12,.2f}")
print(f"Capital final:             ${valor_final:>12,.2f}")
print(f"Ganancia/Pérdida:          ${(valor_final - capital_inicial):>12,.2f}")
print(f"Retorno total:             {retorno_total:>12.2f}%")
print(f"Sharpe Ratio:              {sharpe_ratio:>12.2f}")
print(f"Sortino Ratio:             {sortino_ratio:>12.2f}")
print(f"Calmar Ratio:              {calmar_ratio:>12.2f}")
print(f"Max Drawdown:              {max_drawdown:>12.2f}%")

if len(trades) > 0:
    print(f"\n🎯 TRADE STATISTICS:")
    print("-" * 80)
    print(f"Número total de trades: {len(trades):>12d}")
    print(f"Win Rate:               {win_rate:>12.1f}%")
    print(f"Avg Win:                ${avg_win:>12,.2f}")
    print(f"Avg Loss:               ${avg_loss:>12,.2f}")
    print(f"Profit Factor:          {profit_factor:>12.2f}")

print(f"\n📈 COMPARACIÓN DETALLADA CON BUY & HOLD:")
print("-" * 80)
print(f"{'Métrica':<30} {'Estrategia':<15} {'Buy&Hold':<15} {'Ventaja':<15}")
print("-" * 80)
print(f"{'Retorno Total (%)':<30} {retorno_total:>14.2f} {retorno_bh:>14.2f} {retorno_total-retorno_bh:>+14.2f}")
print(f"{'Sharpe Ratio':<30} {sharpe_ratio:>14.2f} {bh_sharpe:>14.2f} {sharpe_ratio-bh_sharpe:>+14.2f}")
print(f"{'Max Drawdown (%)':<30} {max_drawdown:>13.2f} {max_drawdown_bh:>13.2f} {max_drawdown-max_drawdown_bh:>+13.2f}")

# Risk-adjusted performance score
strategy_score = sharpe_ratio * 0.4 + (1 - abs(max_drawdown)/100) * 0.3 + (win_rate/100) * 0.3
bh_score = bh_sharpe * 0.4 + (1 - abs(max_drawdown_bh)/100) * 0.3 + 0.5 * 0.3  # Assume 50% win rate for B&H

print(f"\n{'Risk-Adjusted Score':<30} {strategy_score:>14.2f} {bh_score:>14.2f} {strategy_score-bh_score:>+14.2f}")

if strategy_score > bh_score:
    print(f"\n✅ La estrategia tiene mejor performance ajustada a riesgo!")

print(f"\n🌍 ANÁLISIS POR RÉGIMEN DE MERCADO:")
print("-" * 80)
regime_counts = daily_values_df['market_regime'].value_counts()
for regime, count in regime_counts.items():
    pct = (count / len(daily_values_df)) * 100
    
    # Performance in this regime
    regime_data = daily_values_df[daily_values_df['market_regime'] == regime]
    avg_allocation_regime = regime_data['allocation'].mean() * 100
    
    print(f"{regime:>6}: {count:>4d} días ({pct:>5.1f}%) - Avg allocation: {avg_allocation_regime:.1f}%")

print(f"\n💼 ALOCACIÓN Y EXPOSICIÓN:")
print("-" * 80)
avg_allocation = daily_values_df['allocation'].mean() * 100
min_allocation = daily_values_df['allocation'].min() * 100
max_allocation = daily_values_df['allocation'].max() * 100

print(f"Alocación promedio:     {avg_allocation:>6.1f}%")
print(f"Alocación mínima:       {min_allocation:>6.1f}%")
print(f"Alocación máxima:       {max_allocation:>6.1f}%")
print(f"Efectivo promedio:      {100 - avg_allocation:>6.1f}%")

time_in_market = (daily_values_df['allocation'] > 0.5).sum() / len(daily_values_df) * 100
high_exposure_time = (daily_values_df['allocation'] > 0.8).sum() / len(daily_values_df) * 100

print(f"Tiempo en mercado (>50%): {time_in_market:>6.1f}%")
print(f"Alta exposición (>80%):   {high_exposure_time:>6.1f}%")

# ============================================================================
# 7. GUARDAR RESULTADOS
# ============================================================================

output_dir = Path("results/backtest_final_optimized")
output_dir.mkdir(parents=True, exist_ok=True)

daily_values_df.to_csv(output_dir / "daily_portfolio_values.csv")

if len(trades) > 0:
    pd.DataFrame(trades).to_csv(output_dir / "trades_log.csv", index=False)

summary = {
    'initial_capital': float(capital_inicial),
    'final_capital': float(valor_final),
    'total_return_pct': float(retorno_total),
    'sharpe_ratio': float(sharpe_ratio),
    'sortino_ratio': float(sortino_ratio),
    'calmar_ratio': float(calmar_ratio),
    'max_drawdown_pct': float(max_drawdown),
    'win_rate_pct': float(win_rate),
    'profit_factor': float(profit_factor) if profit_factor != float('inf') else 999.0,
    'num_trades': len(trades),
    'buy_hold_return_pct': float(retorno_bh),
    'buy_hold_sharpe': float(bh_sharpe),
    'buy_hold_max_dd': float(max_drawdown_bh),
    'outperformance_points': float(retorno_total - retorno_bh),
    'risk_adjusted_score': float(strategy_score),
    'bh_risk_adjusted_score': float(bh_score),
    'avg_allocation_pct': float(avg_allocation),
    'time_in_market_pct': float(time_in_market),
    'high_exposure_time_pct': float(high_exposure_time),
    'backtest_period': f"{dates[start_idx]} to {dates[-1]}",
    'num_days': len(prices) - start_idx,
    'bull_market_days': int(regime_counts.get('BULL', 0)),
    'bear_market_days': int(regime_counts.get('BEAR', 0))
}

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")

# ============================================================================
# 8. RESUMEN EJECUTIVO FINAL
# ============================================================================

print("\n" + "="*80)
print("RESUMEN EJECUTIVO FINAL - ESTRATEGIA OPTIMIZADA v3.0")
print("="*80)

print(f"""
PERÍODO DE BACKTESTING:
  • Fecha inicio: {dates[start_idx].strftime('%Y-%m-%d')}
  • Fecha fin:    {dates[-1].strftime('%Y-%m-%d')}
  • Días totales: {len(prices) - start_idx} ({(len(prices) - start_idx)/252:.1f} años)

CARACTERÍSTICAS DE LA ESTRATEGIA:
  • Modelo principal: Mamba-Style Custom (MAE: $6.29)
  • Indicadores técnicos: Momentum multi-timeframe + Trend analysis
  • Adaptive weighting: Cambia según régimen de mercado (bull/bear)
  • Risk management: Ajuste por volatilidad, thresholds adaptativos
  • Position sizing: Dinámico basado en confianza y régimen

RESULTADOS CLAVE:
  • Retorno Total:        {retorno_total:>8.2f}%  (Buy&Hold: {retorno_bh:.2f}%)
  • Sharpe Ratio:         {sharpe_ratio:>8.2f}   (Buy&Hold: {bh_sharpe:.2f})
  • Sortino Ratio:        {sortino_ratio:>8.2f}
  • Max Drawdown:         {max_drawdown:>8.2f}%  (Buy&Hold: {max_drawdown_bh:.2f}%)
  • Win Rate:             {win_rate:>8.1f}%
  • Profit Factor:        {profit_factor:>8.2f}
  • Trades ejecutados:    {len(trades):>8d}

ANÁLISIS DE PERFORMANCE:
""")

# Comprehensive analysis
performance_assessment = []

if retorno_total > retorno_bh:
    performance_assessment.append("✅ SUPERÓ a Buy & Hold en retorno absoluto")
elif retorno_total > retorno_bh * 0.95:
    performance_assessment.append("⚠️ Performance cercana a Buy & Hold (dentro del 5%)")
else:
    performance_assessment.append(f"❌ Déficit de {retorno_bh - retorno_total:.2f} puntos vs Buy & Hold")

if sharpe_ratio > bh_sharpe:
    performance_assessment.append("✅ Mejor Sharpe Ratio (risk-adjusted returns)")
elif abs(sharpe_ratio - bh_sharpe) < 0.1:
    performance_assessment.append("⚠️ Sharpe Ratio similar a Buy & Hold")
else:
    performance_assessment.append(f"❌ Sharpe inferior ({sharpe_ratio:.2f} vs {bh_sharpe:.2f})")

if max_drawdown > max_drawdown_bh:  # Less negative = better
    improvement = abs(max_drawdown_bh) - abs(max_drawdown)
    performance_assessment.append(f"✅ Menor drawdown ({improvement:.2f} pts mejor)")
elif abs(max_drawdown - max_drawdown_bh) < 2:
    performance_assessment.append("⚠️ Drawdown similar a Buy & Hold")
else:
    performance_assessment.append(f"❌ Mayor drawdown ({max_drawdown:.2f}% vs {max_drawdown_bh:.2f}%)")

if win_rate > 60:
    performance_assessment.append(f"✅ Win Rate excelente ({win_rate:.1f}%)")
elif win_rate > 50:
    performance_assessment.append(f"⚠️ Win Rate aceptable ({win_rate:.1f}%)")
else:
    performance_assessment.append(f"❌ Win Rate bajo ({win_rate:.1f}%)")

if profit_factor > 2:
    performance_assessment.append(f"✅ Profit Factor excelente ({profit_factor:.2f})")
elif profit_factor > 1.5:
    performance_assessment.append(f"⚠️ Profit Factor bueno ({profit_factor:.2f})")
else:
    performance_assessment.append(f"❌ Profit Factor bajo ({profit_factor:.2f})")

for assessment in performance_assessment:
    print(f"  {assessment}")

print(f"""
RÉGIMEN DE MERCADO DETECTADO:
  • Días Bull Market: {summary['bull_market_days']} ({summary['bull_market_days']/(len(prices)-start_idx)*100:.1f}%)
  • Días Bear Market: {summary['bear_market_days']} ({summary['bear_market_days']/(len(prices)-start_idx)*100:.1f}%)

EXPOSICIÓN PROMEDIO:
  • En acciones: {avg_allocation:.1f}%
  • En efectivo: {100-avg_allocation:.1f}%
  • Tiempo >50% invertido: {time_in_market:.1f}%
  • Alta exposición (>80%): {high_exposure_time:.1f}%

RECOMENDACIÓN FINAL:
""")

# Final recommendation logic
if (retorno_total > retorno_bh and 
    sharpe_ratio > bh_sharpe and 
    max_drawdown > max_drawdown_bh and
    win_rate > 55):
    
    print("  🎉 EXCELENTE: Estrategia claramente superior a Buy & Hold")
    print("     ✅ Mejor en todas las métricas clave")
    print("     ✅ Risk-adjusted returns superiores")  
    print("     ✅ Menor drawdown con mayor consistencia")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. ✅ DEPLOY EN PRODUCCIÓN - Estrategia validada")
    print("     2. Paper trading por 4-6 semanas para validación final")
    print("     3. Monitoreo continuo de métricas en tiempo real")
    print("     4. Revisión mensual y retraining trimestral")
    
elif (retorno_total > retorno_bh * 0.9 and 
      sharpe_ratio >= bh_sharpe * 0.9 and
      max_drawdown > max_drawdown_bh):
    
    print("  ✅ BUENO: Estrategia competitiva con ventajas en riesgo")
    print("     ⚠️ Retorno ligeramente inferior pero mejor gestión de riesgo")
    print("     ⚠️ Drawdown significativamente menor")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. ⚠️ OPTIMIZAR ANTES DE DEPLOY")
    print("        - Ajustar thresholds para mayor agresividad en bull markets")
    print("        - Mejorar señales de dirección con LSTM dedicado")
    print("        - Agregar más features (volatilidad, volumen)")
    print("     2. Backtesting adicional en diferentes períodos")
    print("     3. Paper trading por 6-8 semanas antes de decisión final")
    
else:
    
    print("  ⚠️ MEJORABLE: Requiere optimizaciones significativas")
    print("     ❌ No muestra edge claro sobre Buy & Hold")
    print("     ❌ Métricas de riesgo no superiores")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. ❌ NO DEPLOYAR AÚN - Necesita mejoras")
    print("        - Re-entrenar modelos con más datos históricos")
    print("        - Explorar arquitecturas alternativas (Transformer, ensemble completo)")
    print("        - Agregar fuentes de datos adicionales (sentimiento, opciones)")
    print("     2. Investigar por qué la estrategia subperfirma")
    print("     3. Considerar enfoque híbrido: Buy & Hold base + overlays tácticos")

print(f"""
PRÓXIMOS PASOS INMEDIATOS:
  1. Analizar trades_log.csv para identificar patrones de error
  2. Revisar días con mayores pérdidas y entender causas
  3. Optimizar parámetros basados en análisis de sensibilidad
  4. Backtesting en períodos específicos:
     - 2020 (pandemia crash + recovery)
     - 2022 (bear market técnico)
     - 2023-2024 (bull market actual)
  5. Implementar paper trading si performance es consistente

ARCHIVOS GENERADOS:
  • results/backtest_final_optimized/daily_portfolio_values.csv
  • results/backtest_final_optimized/trades_log.csv  
  • results/backtest_final_optimized/backtest_summary.json
  
ESTADO DEL PROYECTO:
""")

if retorno_total > retorno_bh and sharpe_ratio > bh_sharpe:
    print("  ✅ ESTRATEGIA VALIDADA - Lista para siguiente fase")
elif retorno_total > retorno_bh * 0.9:
    print("  ⚠️ ESTRATEGIA PROMETEDORA - Necesita optimización")
else:
    print("  ❌ ESTRATEGIA INSUFICIENTE - Requiere rediseño")

print("\n" + "="*80)
print("BACKTESTING OPTIMIZADO COMPLETADO")
print("="*80)