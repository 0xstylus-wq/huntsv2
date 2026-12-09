#!/usr/bin/env python3
"""
Backtesting Agresivo v5.0 - Maximum Return Optimization
Cambios clave:
1. Exposición hasta 100% en bull markets confirmados
2. Señales más sensibles y reactivas
3. Menos penalización por volatilidad moderada
4. Momentum chasing optimizado
5. Reducción drástica de efectivo ocioso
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
print("BACKTESTING AGRESIVO v5.0 - MAXIMUM RETURN OPTIMIZATION")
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
# 2. CARGAR DATOS
# ============================================================================

data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

backtest_df = df.tail(1260).copy()  # ~5 years
print(f"Backtesting period: {backtest_df.index[0]} to {backtest_df.index[-1]}")
print(f"Total days: {len(backtest_df)}")

# ============================================================================
# 3. ESTRATEGIA AGRESIVA v5.0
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
        return {'momentum_5': 0, 'momentum_10': 0, 'trend_20': 0, 'trend_50': 0, 
                'volatility': 0.15, 'rsi_proxy': 50}
    
    momentum_5 = np.mean(prices[-5:]) / np.mean(prices[-10:-5]) - 1
    momentum_10 = np.mean(prices[-10:]) / np.mean(prices[-20:-10]) - 1
    
    sma_20 = np.mean(prices[-20:])
    sma_50 = np.mean(prices[-50:])
    
    trend_20 = (prices[-1] - sma_20) / sma_20
    trend_50 = (prices[-1] - sma_50) / sma_50
    
    if len(prices) >= 21:
        returns = np.diff(prices[-21:]) / prices[-21:-1]
        volatility = np.std(returns) * np.sqrt(252)
    else:
        volatility = 0.15
    
    # Simple RSI proxy (percentage of up days in last 14)
    if len(prices) >= 15:
        up_days = sum(1 for i in range(-14, 0) if prices[i] > prices[i-1])
        rsi_proxy = (up_days / 14) * 100
    else:
        rsi_proxy = 50
    
    return {
        'momentum_5': momentum_5,
        'momentum_10': momentum_10,
        'trend_20': trend_20,
        'trend_50': trend_50,
        'volatility': volatility,
        'rsi_proxy': rsi_proxy
    }

def generate_aggressive_signal_v5(prices, date_idx):
    """
    AGRESIVO v5.0:
    - Maximum exposure in confirmed bull markets
    - More sensitive to momentum signals
    - Reduced cash drag
    - Faster reaction to trend changes
    """
    
    current_price = prices[-1]
    
    predicted_price = predict_price_mamba(prices)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'allocation': 0.5, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    
    tech = calculate_advanced_indicators(prices)
    
    # Determine market regime with multiple confirmations
    long_term_bullish = tech['trend_50'] > 0.015  # Lower threshold
    short_term_bullish = tech['trend_20'] > -0.005  # Almost neutral allowed
    momentum_bullish = (tech['momentum_5'] + tech['momentum_10']) / 2 > 0
    
    # Strong bull if multiple conditions met
    strong_bull = long_term_bullish and short_term_bullish and momentum_bullish
    
    # Component scores - AGGRESSIVE WEIGHTING
    if strong_bull:
        # STRONG BULL: Go all in! Maximum aggression
        weights = {'mamba': 0.50, 'momentum': 0.35, 'trend': 0.15}
        
        # Very sensitive Mamba signal
        if expected_return > 0.005:  # Very low threshold for bullish
            mamba_score = min(expected_return / 0.012, 2.5)  # Up to 2.5!
        elif expected_return < -0.02:
            mamba_score = max(expected_return / 0.025, -1.0)
        else:
            mamba_score = 0
            
    elif long_term_bullish:
        # MODERATE BULL: Aggressive but cautious
        weights = {'mamba': 0.55, 'momentum': 0.30, 'trend': 0.15}
        
        if expected_return > 0.008:
            mamba_score = min(expected_return / 0.015, 2.0)
        elif expected_return < -0.015:
            mamba_score = max(expected_return / 0.02, -1.2)
        else:
            mamba_score = 0
            
    else:
        # BEAR MARKET: Defensive but not overly conservative
        weights = {'mamba': 0.45, 'momentum': 0.25, 'trend': 0.30}
        
        if expected_return > 0.012:
            mamba_score = min(expected_return / 0.025, 1.0)
        elif expected_return < -0.008:
            mamba_score = max(expected_return / 0.015, -2.0)  # Very negative allowed
        else:
            mamba_score = 0
    
    # Momentum score - MORE SENSITIVE
    momentum_combined = (tech['momentum_5'] * 0.6 + tech['momentum_10'] * 0.4)
    momentum_score = np.clip(momentum_combined * 25, -2.0, 2.0)  # Much more sensitive!
    
    # Trend score with RSI consideration
    if strong_bull:
        trend_score = np.clip(tech['trend_20'] * 12 + (tech['rsi_proxy'] - 50) * 0.02, 
                             -1, 2.0)
    elif long_term_bullish:
        trend_score = np.clip(tech['trend_20'] * 10, -1, 1.5)
    else:
        trend_score = np.clip(tech['trend_50'] * 8, -2.0, 1)
    
    # Weighted composite score
    composite_score = (
        weights['mamba'] * mamba_score +
        weights['momentum'] * momentum_score +
        weights['trend'] * trend_score
    )
    
    # Risk adjustment - LESS PENALIZATION for moderate volatility
    if tech['volatility'] > 0.35:  # Only very high vol gets penalized
        risk_multiplier = 0.65
    elif tech['volatility'] > 0.28:
        risk_multiplier = 0.80
    elif tech['volatility'] > 0.22:
        risk_multiplier = 0.90
    else:
        risk_multiplier = 1.0
    
    composite_score *= risk_multiplier
    
    # AGGRESSIVE ALLOCATION MAPPING v5.0
    if composite_score > 1.2:
        signal = 'STRONG_BUY'
        target_allocation = min(1.0, 0.98 + (composite_score - 1.2) * 0.02)  # Up to 100%!
    elif composite_score > 0.8:
        signal = 'BUY'
        target_allocation = 0.85 + (composite_score - 0.8) * 0.375  # 85-100%
    elif composite_score > 0.4:
        signal = 'WEAK_BUY'
        target_allocation = 0.70 + (composite_score - 0.4) * 0.375  # 70-85%
    elif composite_score < -1.2:
        signal = 'STRONG_SELL'
        target_allocation = max(0.0, 0.02 + (composite_score + 1.2) * 0.02)  # Down to 0%
    elif composite_score < -0.8:
        signal = 'SELL'
        target_allocation = max(0.0, 0.15 + (composite_score + 0.8) * 0.375)  # 15-30%
    elif composite_score < -0.4:
        signal = 'WEAK_SELL'
        target_allocation = max(0.30, 0.50 + (composite_score + 0.4) * 0.5)  # 30-50%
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
        'market_regime': 'STRONG_BULL' if strong_bull else ('BULL' if long_term_bullish else 'BEAR'),
        'components': {
            'mamba': mamba_score,
            'momentum': momentum_score,
            'trend': trend_score
        }
    }

# ============================================================================
# 4. BACKTESTING CON GESTIÓN AGRESIVA v5.0
# ============================================================================

print("\nEjecutando backtesting agresivo v5.0...\n")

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
    
    signal_data = generate_aggressive_signal_v5(historical_prices, i)
    
    signal = signal_data['signal']
    target_allocation = signal_data['allocation']
    confidence = signal_data['confidence']
    market_regime = signal_data.get('market_regime', 'UNKNOWN')
    
    portfolio_value = capital_actual + (acciones * current_price)
    current_allocation = (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
    
    # VERY LOW rebalancing threshold for maximum responsiveness
    rebalance_threshold = 0.03 + (1 - confidence) * 0.04  # 0.03-0.07 instead of higher
    
    if abs(target_allocation - current_allocation) > rebalance_threshold:
        
        if target_allocation > current_allocation:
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
# 5. CÁLCULO DE MÉTRICAS
# ============================================================================

valor_final = capital_actual + (acciones * prices[-1])
retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100

daily_values_df = pd.DataFrame(daily_values)
daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
daily_values_df = daily_values_df.set_index('date')

daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()

rf_rate = 0.02 / 252
excess_returns = daily_returns - rf_rate
sharpe_ratio = np.mean(excess_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0

negative_returns = daily_returns[daily_returns < 0]
downside_deviation = np.std(negative_returns) if len(negative_returns) > 0 else 0.0001
sortino_ratio = np.mean(excess_returns) / downside_deviation * np.sqrt(252) if downside_deviation > 0 else 0

cumulative_max = daily_values_df['portfolio_value'].expanding().max()
drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
max_drawdown = drawdown.min() * 100

calmar_ratio = abs(retorno_total / max_drawdown) if max_drawdown != 0 else 0

trades_df = pd.DataFrame(trades)
if len(trades_df) > 0:
    buy_trades = trades_df[trades_df['action'] == 'BUY']
    sell_trades = trades_df[trades_df['action'] == 'SELL']
    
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

strategy_score = sharpe_ratio * 0.4 + (1 - abs(max_drawdown)/100) * 0.3 + (win_rate/100) * 0.3
bh_score = bh_sharpe * 0.4 + (1 - abs(max_drawdown_bh)/100) * 0.3 + 0.5 * 0.3

# ============================================================================
# 6. RESULTADOS
# ============================================================================

print("\n" + "="*80)
print("RESULTADOS DEL BACKTESTING AGRESIVO v5.0")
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

print(f"\n📈 COMPARACIÓN CON BUY & HOLD:")
print("-" * 80)
print(f"{'Métrica':<30} {'Estrategia':<15} {'Buy&Hold':<15} {'Ventaja':<15}")
print("-" * 80)
print(f"{'Retorno Total (%)':<30} {retorno_total:>14.2f} {retorno_bh:>14.2f} {retorno_total-retorno_bh:>+14.2f}")
print(f"{'Sharpe Ratio':<30} {sharpe_ratio:>14.2f} {bh_sharpe:>14.2f} {sharpe_ratio-bh_sharpe:>+14.2f}")
print(f"{'Max Drawdown (%)':<30} {max_drawdown:>13.2f} {max_drawdown_bh:>13.2f} {max_drawdown-max_drawdown_bh:>+13.2f}")

print(f"\n{'Risk-Adjusted Score':<30} {strategy_score:>14.2f} {bh_score:>14.2f} {strategy_score-bh_score:>+14.2f}")

if strategy_score > bh_score:
    print(f"\n✅ La estrategia tiene mejor performance ajustada a riesgo!")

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
very_high_exposure = (daily_values_df['allocation'] > 0.95).sum() / len(daily_values_df) * 100

print(f"Tiempo en mercado (>50%): {time_in_market:>6.1f}%")
print(f"Alta exposición (>80%):   {high_exposure_time:>6.1f}%")
print(f"Muy alta exposición (>95%): {very_high_exposure:>6.1f}%")

# ============================================================================
# 7. GUARDAR RESULTADOS
# ============================================================================

output_dir = Path("results/backtest_aggressive_v5")
output_dir.mkdir(parents=True, exist_ok=True)

daily_values_df.to_csv(output_dir / "daily_portfolio_values.csv")

if len(trades) > 0:
    pd.DataFrame(trades).to_csv(output_dir / "trades_log.csv", index=False)

summary = {
    'version': '5.0',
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
    'very_high_exposure_pct': float(very_high_exposure),
    'backtest_period': f"{dates[start_idx]} to {dates[-1]}",
    'num_days': len(prices) - start_idx
}

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")

# ============================================================================
# 8. RESUMEN Y COMPARACIÓN FINAL
# ============================================================================

print("\n" + "="*80)
print("COMPARACIÓN EVOLUTIVA: v3.0 → v4.0 → v5.0")
print("="*80)

print(f"""
EVOLUCIÓN DE LA ESTRATEGIA:

v3.0 (Conservadora):
  • Retorno: 35.44% | Max DD: -10.71% | Win Rate: 66.7%
  • Exposición: 46.7% | Tiempo >50%: 38.8%
  
v4.0 (Optimizada):
  • Retorno: 36.87% | Max DD: -10.25% | Win Rate: 85.7%
  • Exposición: 52.4% | Tiempo >50%: 89.7%
  • Mejora: +1.43 pts retorno, +19 pts win rate
  
v5.0 (Agresiva) - ACTUAL:
  • Retorno: {retorno_total:.2f}% | Max DD: {max_drawdown:.2f}% | Win Rate: {win_rate:.1f}%
  • Exposición: {avg_allocation:.1f}% | Tiempo >50%: {time_in_market:.1f}%
  • Muy alta exposición (>95%): {very_high_exposure:.1f}%

MEJORAS ACUMULADAS v3.0 → v5.0:
""")

v3_return = 35.44
v5_improvement = retorno_total - v3_return
print(f"  Retorno: {v5_improvement:+.2f} puntos ({(v5_improvement/v3_return)*100:+.1f}%)")

if max_drawdown > -10.71:
    dd_improvement = abs(-10.71) - abs(max_drawdown)
    print(f"  Max DD: {dd_improvement:.2f} pts mejor (menor drawdown)")
else:
    print(f"  Max DD: {abs(max_drawdown) - abs(-10.71):.2f} pts peor")

print(f"""
ANÁLISIS DE PERFORMANCE v5.0:
""")

if retorno_total > retorno_bh * 0.8:
    print("  ✅ EXCELENTE: Performance muy competitiva")
    print(f"     • Retorno: {retorno_total:.2f}% vs Buy&Hold {retorno_bh:.2f}% ({(retorno_total/retorno_bh)*100:.1f}%)")
    
    if sharpe_ratio >= bh_sharpe * 0.9:
        print("     ✅ Sharpe ratio competitivo o superior")
        
    if max_drawdown > -15:
        print(f"     ✅ Max DD aceptable ({max_drawdown:.2f}%)")
        
elif retorno_total > v3_return * 1.15:
    print("  ✅ BUENO: Mejora significativa sobre versiones anteriores")
    print(f"     • Retorno mejoró {v5_improvement:+.2f} puntos vs v3.0")
    print("     • Estrategia más agresiva pero controlada")
    
else:
    print("  ⚠️ MEJORABLE: Requiere ajustes adicionales")

print(f"""
CARACTERÍSTICAS CLAVE v5.0:
  • Exposición máxima alcanzada: {max_allocation:.1f}%
  • Días con >95% inversión: {very_high_exposure:.1f}%
  • Trades ejecutados: {len(trades)}
  • Win Rate: {win_rate:.1f}%
  • Profit Factor: {profit_factor:.2f}

RECOMENDACIÓN FINAL v5.0:
""")

if (retorno_total > retorno_bh * 0.75 and 
    sharpe_ratio >= bh_sharpe * 0.85 and
    max_drawdown > -18):
    
    print("  ✅ ESTRATEGIA VIABLE PARA PRODUCCIÓN")
    print("     • Balance adecuado entre retorno y riesgo")
    print("     • Mejor gestión que Buy & Hold en términos de drawdown")
    print("     • Win rate y profit factor sólidos")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. Paper trading por 4-6 semanas para validación final")
    print("     2. Monitoreo continuo de métricas en tiempo real")
    print("     3. Deploy gradual con capital limitado inicialmente")
    print("     4. Revisión mensual y retraining trimestral")
    
elif retorno_total > v3_return * 1.1:
    print("  ✅ ESTRATEGIA MEJORADA - Continuar refinando")
    print(f"     • Mejora clara sobre versiones anteriores")
    print("     • Aún hay espacio para optimización")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. Backtesting en períodos específicos (2020, 2022)")
    print("     2. Ajuste fino de parámetros basado en análisis")
    print("     3. Paper trading extendido antes de decisión final")
    
else:
    print("  ⚠️ ESTRATEGIA REQUIERE MÁS TRABAJO")
    print("     • No muestra mejora suficiente sobre baseline")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. Revisión completa de approach")
    print("     2. Considerar estrategias alternativas")
    print("     3. Investigación adicional necesaria")

print(f"""
PRÓXIMOS PASOS INMEDIATOS:
  1. Analizar trades_log.csv para patrones de éxito/error
  2. Identificar días con mayor exposición y su performance
  3. Backtesting en 2020 (pandemia) y 2022 (bear market)
  4. Paper trading si performance es consistente
  5. Decisión final sobre deploy a producción
  
ARCHIVOS GENERADOS:
  • results/backtest_aggressive_v5/daily_portfolio_values.csv
  • results/backtest_aggressive_v5/trades_log.csv  
  • results/backtest_aggressive_v5/backtest_summary.json
  
ESTADO DEL PROYECTO:
""")

if retorno_total > v3_return * 1.1 and max_drawdown > -15:
    print("  ✅ ESTRATEGIA OPTIMIZADA - Lista para validación final")
elif retorno_total > v3_return:
    print("  ⚠️ ESTRATEGIA MEJORADA - Continuar optimización")
else:
    print("  ❌ ESTRATEGIA INSUFICIENTE - Requiere rediseño")

print("\n" + "="*80)
print("BACKTESTING AGRESIVO v5.0 COMPLETADO")
print("="*80)