#!/usr/bin/env python3
"""
Backtesting con Leverage 2x Condicionallv6.0
Estrategia: Usar leverage 2x SOLO cuando estamos en posición ganadora
- Base: Estrategia v4.0 optimizada (mejor performance)
- Leverage: x2 cuando hay ganancia no realizada > umbral
- Risk management: Reducir leverage si hay pérdida significativa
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
print("BACKTESTING v6.0 - LEVERAGE 2X CONDICIONAL")
print("="*80)
print("Estrategia: Leverage x2 SOLO cuando estamos positivos")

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

print("\n✓ Mamba model loaded")

# ============================================================================
# 2. CARGAR DATOS
# ============================================================================

data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

backtest_df = df.tail(1260).copy()  # ~5 years
print(f"Backtesting period: {backtest_df.index[0]} to {backtest_df.index[-1]}")
print(f"Total days: {len(backtest_df)}")

# ============================================================================
# 3. ESTRATEGIA BASE v4.0 + LEVERAGE CONDICIONAL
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
        return {'momentum_5': 0, 'momentum_10': 0, 'trend_20': 0, 'trend_50': 0, 'volatility': 0.15}
    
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
    
    return {
        'momentum_5': momentum_5,
        'momentum_10': momentum_10,
        'trend_20': trend_20,
        'trend_50': trend_50,
        'volatility': volatility
    }

def generate_signal_v4_base(prices, date_idx):
    """Estrategia base v4.0 (la mejor hasta ahora)"""
    
    current_price = prices[-1]
    
    predicted_price = predict_price_mamba(prices)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'allocation': 0.5, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    
    tech = calculate_advanced_indicators(prices)
    
    long_term_bullish = tech['trend_50'] > 0.02
    short_term_bullish = tech['trend_20'] > 0
    
    if long_term_bullish:
        weights = {'mamba': 0.55, 'momentum': 0.30, 'trend': 0.15}
        
        if expected_return > 0.008:
            mamba_score = min(expected_return / 0.015, 2.0)
        elif expected_return < -0.015:
            mamba_score = max(expected_return / 0.02, -1.0)
        else:
            mamba_score = 0
            
    else:
        weights = {'mamba': 0.45, 'momentum': 0.25, 'trend': 0.30}
        
        if expected_return > 0.01:
            mamba_score = min(expected_return / 0.025, 1.0)
        elif expected_return < -0.01:
            mamba_score = max(expected_return / 0.018, -1.8)
        else:
            mamba_score = 0
    
    momentum_combined = (tech['momentum_5'] + tech['momentum_10']) / 2
    momentum_score = np.clip(momentum_combined * 18, -1.5, 1.5)
    
    if long_term_bullish:
        trend_score = np.clip(tech['trend_20'] * 10, -1, 1.5)
    else:
        trend_score = np.clip(tech['trend_50'] * 6, -1.5, 1)
    
    composite_score = (
        weights['mamba'] * mamba_score +
        weights['momentum'] * momentum_score +
        weights['trend'] * trend_score
    )
    
    if tech['volatility'] > 0.30:
        risk_multiplier = 0.6
    elif tech['volatility'] > 0.25:
        risk_multiplier = 0.75
    elif tech['volatility'] > 0.20:
        risk_multiplier = 0.85
    else:
        risk_multiplier = 1.0
    
    composite_score *= risk_multiplier
    
    if composite_score > 1.0:
        signal = 'STRONG_BUY'
        target_allocation = min(1.0, 0.95 + (composite_score - 1.0) * 0.05)
    elif composite_score > 0.6:
        signal = 'BUY'
        target_allocation = 0.80 + (composite_score - 0.6) * 0.375
    elif composite_score > 0.3:
        signal = 'WEAK_BUY'
        target_allocation = 0.65 + (composite_score - 0.3) * 0.5
    elif composite_score < -1.0:
        signal = 'STRONG_SELL'
        target_allocation = max(0.0, 0.05 + (composite_score + 1.0) * 0.05)
    elif composite_score < -0.6:
        signal = 'SELL'
        target_allocation = max(0.0, 0.20 + (composite_score + 0.6) * 0.375)
    elif composite_score < -0.3:
        signal = 'WEAK_SELL'
        target_allocation = max(0.35, 0.50 + (composite_score + 0.3) * 0.5)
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
        'market_regime': 'BULL' if long_term_bullish else 'BEAR'
    }

def should_use_leverage(unrealized_pnl_pct, current_allocation, volatility):
    """
    Decidir si usar leverage 2x basado en:
    - Ganancia no realizada > umbral
    - Exposición actual razonable
    - Volatilidad no demasiado alta
    
    Returns: (use_leverage: bool, leverage_multiplier: float)
    """
    
    # No leverage si estamos muy expuestos ya (>80%)
    if current_allocation > 0.80:
        return False, 1.0
    
    # No leverage en volatilidad muy alta
    if volatility > 0.30:
        return False, 1.0
    
    # USAR LEVERAGE si:
    # - Ganancia no realizada > 2%
    # - Exposición actual entre 30-80%
    if unrealized_pnl_pct > 0.02 and 0.30 <= current_allocation <= 0.80:
        return True, 2.0
    
    # LEVERAGE PARCIAL si ganancia moderada
    elif unrealized_pnl_pct > 0.01 and 0.40 <= current_allocation <= 0.70:
        return True, 1.5
    
    else:
        return False, 1.0

# ============================================================================
# 4. BACKTESTING CON LEVERAGE CONDICIONAL
# ============================================================================

print("\nEjecutando backtesting con leverage condicional...\n")

capital_inicial = 100000
capital_actual = capital_inicial
acciones = 0
precio_entrada_promedio = 0
deuda = 0  # Deuda por leverage
intereses_acumulados = 0

# Tasa de interés para leverage (anual) - típicamente 5-8% para retail
tasa_interes_anual = 0.06  # 6% anual
tasa_interes_diaria = tasa_interes_anual / 252

trades = []
daily_values = []
leverage_events = []

prices = backtest_df['Close'].values
dates = backtest_df.index

start_idx = 60

for i in range(start_idx, len(prices)):
    current_price = prices[i]
    current_date = dates[i]
    
    historical_prices = prices[:i]
    
    # Generar señal base v4.0
    signal_data = generate_signal_v4_base(historical_prices, i)
    
    signal = signal_data['signal']
    target_allocation = signal_data['allocation']
    confidence = signal_data['confidence']
    market_regime = signal_data.get('market_regime', 'UNKNOWN')
    
    # Calcular P&L no realizado
    if acciones > 0 and precio_entrada_promedio > 0:
        valor_posicion = acciones * current_price
        costo_posicion = acciones * precio_entrada_promedio
        unrealized_pnl = valor_posicion - costo_posicion
        unrealized_pnl_pct = unrealized_pnl / costo_posicion if costo_posicion > 0 else 0
    else:
        unrealized_pnl = 0
        unrealized_pnl_pct = 0
    
    # Decidir si usar leverage
    portfolio_value_base = capital_actual + (acciones * current_price) - deuda
    current_allocation = (acciones * current_price) / portfolio_value_base if portfolio_value_base > 0 else 0
    
    tech = calculate_advanced_indicators(historical_prices)
    use_leverage, leverage_mult = should_use_leverage(
        unrealized_pnl_pct, 
        current_allocation,
        tech['volatility']
    )
    
    # Aplicar leverage si corresponde
    effective_target_allocation = target_allocation * leverage_mult
    
    # Limitar a máximo 200% (no más del doble)
    effective_target_allocation = min(effective_target_allocation, 2.0)
    
    portfolio_value = capital_actual + (acciones * current_price) - deuda
    current_allocation_actual = (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
    
    rebalance_threshold = 0.05 + (1 - confidence) * 0.05
    
    if abs(effective_target_allocation - current_allocation_actual) > rebalance_threshold:
        
        if effective_target_allocation > current_allocation_actual:
            # BUY (posiblemente con leverage)
            dollars_to_invest = portfolio_value * (effective_target_allocation - current_allocation_actual)
            
            if dollars_to_invest > 0:
                # Cuánto viene de capital propio vs deuda
                available_capital = min(dollars_to_invest, capital_actual)
                borrowed_amount = max(0, dollars_to_invest - available_capital)
                
                if borrowed_amount > 0:
                    # Agregar deuda
                    deuda += borrowed_amount
                    leverage_events.append({
                        'date': current_date,
                        'action': 'LEVERAGE_BORROW',
                        'amount': borrowed_amount,
                        'total_debt': deuda,
                        'unrealized_pnl_pct': unrealized_pnl_pct
                    })
                
                new_shares = dollars_to_invest / current_price
                
                total_cost = (acciones * precio_entrada_promedio) + dollars_to_invest
                acciones += new_shares
                if acciones > 0:
                    precio_entrada_promedio = total_cost / acciones
                
                capital_actual -= available_capital
                
                trades.append({
                    'date': current_date,
                    'action': 'BUY',
                    'price': current_price,
                    'shares': new_shares,
                    'value': dollars_to_invest,
                    'signal': signal,
                    'confidence': confidence,
                    'market_regime': market_regime,
                    'leverage_used': leverage_mult > 1.0,
                    'leverage_multiplier': leverage_mult,
                    'borrowed_amount': borrowed_amount,
                    'allocation_before': current_allocation_actual,
                    'allocation_after': effective_target_allocation
                })
        
        else:
            # SELL (reducir posición y/o pagar deuda)
            shares_to_sell = acciones * (current_allocation_actual - effective_target_allocation) / current_allocation_actual
            
            if shares_to_sell > 0 and shares_to_sell <= acciones:
                proceeds = shares_to_sell * current_price
                
                acciones -= shares_to_sell
                capital_actual += proceeds
                
                # Pagar deuda si es necesario y tenemos proceeds suficientes
                debt_paid = 0
                if deuda > 0:
                    payment_amount = min(proceeds * 0.5, deuda)  # Pagar hasta 50% de proceeds o toda la deuda
                    deuda -= payment_amount
                    capital_actual -= payment_amount
                    debt_paid = payment_amount
                
                trades.append({
                    'date': current_date,
                    'action': 'SELL',
                    'price': current_price,
                    'shares': shares_to_sell,
                    'value': proceeds,
                    'signal': signal,
                    'confidence': confidence,
                    'market_regime': market_regime,
                    'debt_payment': debt_paid,
                    'allocation_before': current_allocation_actual,
                    'allocation_after': effective_target_allocation
                })
    
    # Cobrar intereses sobre la deuda
    if deuda > 0:
        interes_diario = deuda * tasa_interes_diaria
        deuda += interes_diario
        intereses_acumulados += interes_diario
    
    # Record daily values
    portfolio_value = capital_actual + (acciones * current_price) - deuda
    daily_values.append({
        'date': current_date,
        'portfolio_value': portfolio_value,
        'cash': capital_actual,
        'shares': acciones,
        'stock_value': acciones * current_price,
        'debt': deuda,
        'net_equity': portfolio_value,
        'allocation': (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0,
        'leverage_active': leverage_mult > 1.0,
        'leverage_multiplier': leverage_mult,
        'signal': signal,
        'confidence': confidence,
        'market_regime': market_regime,
        'unrealized_pnl_pct': unrealized_pnl_pct
    })

# ============================================================================
# 5. CÁLCULO DE MÉTRICAS
# ============================================================================

valor_final = capital_actual + (acciones * prices[-1]) - deuda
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

# Trade statistics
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

# Buy and Hold comparison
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

# Leverage statistics
leverage_days = daily_values_df['leverage_active'].sum()
leverage_pct = (leverage_days / len(daily_values_df)) * 100
avg_leverage_when_active = daily_values_df[daily_values_df['leverage_active']]['leverage_multiplier'].mean() if leverage_days > 0 else 0

# ============================================================================
# 6. RESULTADOS
# ============================================================================

print("\n" + "="*80)
print("RESULTADOS DEL BACKTESTING v6.0 - LEVERAGE CONDICIONAL")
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

print(f"\n⚡ LEVERAGE STATISTICS:")
print("-" * 80)
print(f"Días con leverage activo:  {leverage_days:>12d} ({leverage_pct:.1f}%)")
print(f"Leverage promedio cuando activo: {avg_leverage_when_active:.2f}x")
print(f"Deuda final:               ${deuda:>12,.2f}")
print(f"Intereses acumulados:      ${intereses_acumulados:>12,.2f}")

if len(leverage_events) > 0:
    leverage_df = pd.DataFrame(leverage_events)
    total_borrowed = leverage_df['amount'].sum()
    print(f"Total borrowed (events):   ${total_borrowed:>12,.2f}")
    print(f"Número de eventos leverage: {len(leverage_events):>12d}")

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
max_allocation = daily_values_df['allocation'].max() * 100

print(f"Alocación promedio:     {avg_allocation:>6.1f}%")
print(f"Alocación máxima:       {max_allocation:>6.1f}%")

time_with_leverage = (daily_values_df['leverage_active']).sum() / len(daily_values_df) * 100
print(f"Tiempo con leverage:    {time_with_leverage:>6.1f}%")

# ============================================================================
# 7. GUARDAR RESULTADOS
# ============================================================================

output_dir = Path("results/backtest_leverage_v6")
output_dir.mkdir(parents=True, exist_ok=True)

daily_values_df.to_csv(output_dir / "daily_portfolio_values.csv")

if len(trades) > 0:
    pd.DataFrame(trades).to_csv(output_dir / "trades_log.csv", index=False)

if len(leverage_events) > 0:
    pd.DataFrame(leverage_events).to_csv(output_dir / "leverage_events.csv", index=False)

summary = {
    'version': '6.0_leverage_conditional',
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
    'leverage_days': int(leverage_days),
    'leverage_pct': float(leverage_pct),
    'avg_leverage_multiplier': float(avg_leverage_when_active),
    'final_debt': float(deuda),
    'total_interest_paid': float(intereses_acumulados),
    'buy_hold_return_pct': float(retorno_bh),
    'buy_hold_sharpe': float(bh_sharpe),
    'buy_hold_max_dd': float(max_drawdown_bh),
    'outperformance_points': float(retorno_total - retorno_bh),
    'risk_adjusted_score': float(strategy_score),
    'bh_risk_adjusted_score': float(bh_score),
    'avg_allocation_pct': float(avg_allocation),
    'backtest_period': f"{dates[start_idx]} to {dates[-1]}",
    'num_days': len(prices) - start_idx
}

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")

# ============================================================================
# 8. RESUMEN Y COMPARACIÓN CON v4.0
# ============================================================================

print("\n" + "="*80)
print("COMPARACIÓN: v4.0 (sin leverage) vs v6.0 (con leverage)")
print("="*80)

print(f"""
ESTRATEGIA v4.0 BASE (SIN LEVERAGE):
  • Retorno: 36.87% | Max DD: -10.25% | Win Rate: 85.7%
  • Exposición promedio: 52.4%
  
ESTRATEGIA v6.0 CON LEVERAGE CONDICIONAL:
  • Retorno: {retorno_total:.2f}% | Max DD: {max_drawdown:.2f}% | Win Rate: {win_rate:.1f}%
  • Exposición promedio: {avg_allocation:.1f}%
  • Días con leverage: {leverage_days} ({leverage_pct:.1f}%)
  • Deuda final: ${deuda:,.2f}
  • Intereses pagados: ${intereses_acumulados:,.2f}

MEJORA/OPTIMIZACIÓN:
""")

v4_return = 36.87
return_improvement = retorno_total - v4_return
print(f"  Retorno: {return_improvement:+.2f} puntos ({(return_improvement/v4_return)*100:+.1f}%)")

if max_drawdown > -10.25:
    dd_change = abs(-10.25) - abs(max_drawdown)
    print(f"  Max DD: {dd_change:.2f} pts mejor ✅")
else:
    dd_worse = abs(max_drawdown) - abs(-10.25)
    print(f"  Max DD: {dd_worse:.2f} pts peor ⚠️")

print(f"""
ANÁLISIS DE LEVERAGE:
""")

if leverage_pct > 0:
    print(f"  ✅ Leverage fue usado {leverage_pct:.1f}% del tiempo")
    print(f"     • Multiplicador promedio: {avg_leverage_when_active:.2f}x")
    print(f"     • Eventos de borrow: {len(leverage_events)}")
    
    if retorno_total > v4_return:
        print(f"\n  ✅ LEVERAGE MEJORÓ EL RETORNO!")
        print(f"     Incremento: {return_improvement:+.2f} puntos")
        
        # Calcular ROI del leverage considerando intereses
        net_gain_from_leverage = return_improvement - (intereses_acumulados / capital_inicial * 100)
        if net_gain_from_leverage > 0:
            print(f"     Ganancia neta (después de intereses): {net_gain_from_leverage:+.2f} pts")
    else:
        print(f"\n  ⚠️ LEVERAGE NO MEJORÓ EL RETORNO")
        print(f"     Déficit: {return_improvement:.2f} puntos")
        print(f"     Intereses pagados comieron las ganancias")
else:
    print(f"  ❌ Leverage nunca se activó")
    print(f"     Condiciones demasiado estrictas o mercado no cooperó")

print(f"""
RECOMENDACIÓN FINAL v6.0:
""")

if retorno_total > v4_return * 1.1 and max_drawdown > -15:
    print("  ✅ EXCELENTE: Leverage mejoró significativamente la estrategia")
    print("     • Mayor retorno con gestión de riesgo aceptable")
    print("     • Listo para paper trading y eventual deploy")
    
elif retorno_total > v4_return:
    print("  ✅ BUENO: Leverage proporcionó mejora moderada")
    print(f"     • Retorno mejoró {return_improvement:+.2f} puntos")
    print("     • Continuar monitoreando relación riesgo-retorno")
    
elif abs(retorno_total - v4_return) < 2:
    print("  ⚠️ NEUTRAL: Leverage no tuvo impacto significativo")
    print("     • Retorno similar a v4.0 sin leverage")
    print("     • Considerar ajustar condiciones de activación")
    
else:
    print("  ❌ PEOR: Leverage deterioró la performance")
    print(f"     • Retorno decreased {return_improvement:.2f} puntos")
    print("     • Intereses y mayor volatilidad negatively impactaron")
    print("     • Recomendar volver a v4.0 sin leverage")

print(f"""
PRÓXIMOS PASOS:
  1. Analizar leverage_events.csv para entender cuándo se usó leverage
  2. Revisar si las condiciones de activación fueron óptimas
  3. Considerar ajustar umbrales (2% → 1.5% o 3%)
  4. Backtesting con diferentes tasas de interés
  5. Paper trading si performance es consistente
  
ARCHIVOS GENERADOS:
  • results/backtest_leverage_v6/daily_portfolio_values.csv
  • results/backtest_leverage_v6/trades_log.csv  
  • results/backtest_leverage_v6/leverage_events.csv
  • results/backtest_leverage_v6/backtest_summary.json
""")

print("="*80)
print("BACKTESTING v6.0 CON LEVERAGE COMPLETADO")
print("="*80)