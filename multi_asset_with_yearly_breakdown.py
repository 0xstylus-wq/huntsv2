#!/usr/bin/env python3
"""
Multi-Asset Backtesting con Desglose Anual
Muestra retorno por año para cada activo y estrategia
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
print("MULTI-ASSET BACKTESTING CON DESGLOSE ANUAL")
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

print("✓ Mamba model loaded")

# ============================================================================
# 2. FUNCIONES DE BACKTESTING (IGUALES QUE ANTES PERO CON DESGLOSE ANUAL)
# ============================================================================

def predict_price_mamba(prices, mean, std, context_length=60):
    if len(prices) < context_length:
        return None
    
    normalized = (prices[-context_length:] - mean) / std
    
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
        pred_normalized = model_mamba(input_tensor).item()
    
    predicted_price = pred_normalized * std + mean
    return predicted_price

def calculate_indicators(prices):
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

def generate_signal_v4(prices, date_idx):
    current_price = prices[-1]
    predicted_price = predict_price_mamba(prices, asset_mean, asset_std)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'allocation': 0.5, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    tech = calculate_indicators(prices)
    
    long_term_bullish = tech['trend_50'] > 0.02
    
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
        'expected_return': expected_return * 100
    }

def run_backtest_with_yearly(ticker, data_path, strategy='v4', capital_inicial=100000):
    """Ejecuta backtesting y calcula retorno por año"""
    
    global asset_mean, asset_std
    
    print(f"\n{'='*80}")
    print(f"Backtesting: {ticker} - Estrategia {strategy.upper()}")
    print(f"{'='*80}")
    
    df = pd.read_parquet(data_path) if data_path.endswith('.parquet') else pd.read_csv(data_path)
    
    if 'Close' not in df.columns:
        print(f"✗ Error: No 'Close' column in {ticker}")
        return None
    
    test_df = df.tail(1260).copy()
    prices = test_df['Close'].values
    
    asset_mean = np.mean(prices)
    asset_std = np.std(prices)
    
    capital_actual = capital_inicial
    acciones = 0
    precio_entrada_promedio = 0
    deuda = 0
    
    trades = []
    daily_values = []
    
    start_idx = 60
    
    for i in range(start_idx, len(prices)):
        current_price = prices[i]
        current_date = test_df.index[i]
        
        historical_prices = prices[:i]
        
        signal_data = generate_signal_v4(historical_prices, i)
        
        target_allocation = signal_data['allocation']
        confidence = signal_data['confidence']
        
        # Aplicar leverage para v7
        if strategy == 'v7':
            if acciones > 0 and precio_entrada_promedio > 0:
                unrealized_pnl_pct = (current_price - precio_entrada_promedio) / precio_entrada_promedio
                tech = calculate_indicators(historical_prices)
                
                if (unrealized_pnl_pct > 0.01 and 
                    target_allocation < 0.70 and 
                    tech['volatility'] < 0.30):
                    effective_allocation = min(target_allocation * 3, 2.0)
                else:
                    effective_allocation = target_allocation
            else:
                effective_allocation = target_allocation
        else:
            effective_allocation = target_allocation
        
        portfolio_value = capital_actual + (acciones * current_price) - deuda
        current_allocation = (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
        
        rebalance_threshold = 0.05 + (1 - confidence) * 0.05
        
        if abs(effective_allocation - current_allocation) > rebalance_threshold:
            
            if effective_allocation > current_allocation:
                dollars_to_invest = portfolio_value * (effective_allocation - current_allocation)
                
                if dollars_to_invest > 0:
                    available_capital = min(dollars_to_invest, capital_actual)
                    borrowed_amount = max(0, dollars_to_invest - available_capital)
                    
                    if borrowed_amount > 0 and strategy == 'v7':
                        deuda += borrowed_amount
                    
                    new_shares = dollars_to_invest / current_price
                    
                    total_cost = (acciones * precio_entrada_promedio) + dollars_to_invest
                    acciones += new_shares
                    if acciones > 0:
                        precio_entrada_promedio = total_cost / acciones
                    
                    capital_actual -= available_capital
            
            else:
                shares_to_sell = acciones * (current_allocation - effective_allocation) / current_allocation
                
                if shares_to_sell > 0 and shares_to_sell <= acciones:
                    proceeds = shares_to_sell * current_price
                    
                    acciones -= shares_to_sell
                    capital_actual += proceeds
                    
                    if strategy == 'v7' and deuda > 0:
                        payment = min(proceeds * 0.5, deuda)
                        deuda -= payment
                        capital_actual -= payment
        
        if strategy == 'v7' and deuda > 0:
            interes_diario = deuda * (0.06 / 252)
            deuda += interes_diario
        
        portfolio_value = capital_actual + (acciones * current_price) - deuda
        daily_values.append({
            'date': current_date,
            'portfolio_value': portfolio_value,
            'cash': capital_actual,
            'shares': acciones,
            'debt': deuda if strategy == 'v7' else 0,
            'allocation': (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
        })
    
    # Métricas generales
    valor_final = capital_actual + (acciones * prices[-1]) - deuda
    retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100
    
    daily_values_df = pd.DataFrame(daily_values)
    daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
    daily_values_df = daily_values_df.set_index('date')
    
    # === DESGLOSE ANUAL ===
    daily_values_df['year'] = daily_values_df.index.year
    
    yearly_returns = []
    for year in sorted(daily_values_df['year'].unique()):
        year_data = daily_values_df[daily_values_df['year'] == year]
        
        if len(year_data) < 10:  # Saltar años incompletos
            continue
        
        start_value = year_data['portfolio_value'].iloc[0]
        end_value = year_data['portfolio_value'].iloc[-1]
        yearly_return = ((end_value - start_value) / start_value) * 100
        
        # Buy & Hold para ese año
        bh_start_price = prices[np.where(test_df.index.year == year)[0][0]] if len(np.where(test_df.index.year == year)[0]) > 0 else None
        bh_end_price = prices[np.where(test_df.index.year == year)[0][-1]] if len(np.where(test_df.index.year == year)[0]) > 0 else None
        
        if bh_start_price and bh_end_price:
            bh_return = ((bh_end_price - bh_start_price) / bh_start_price) * 100
        else:
            bh_return = 0
        
        yearly_returns.append({
            'year': year,
            'strategy_return_pct': yearly_return,
            'buy_hold_return_pct': bh_return,
            'outperformance_pts': yearly_return - bh_return,
            'num_days': len(year_data)
        })
    
    # Sharpe y Max DD generales
    daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()
    sharpe_ratio = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0
    
    cumulative_max = daily_values_df['portfolio_value'].expanding().max()
    drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
    max_drawdown = drawdown.min() * 100
    
    # Buy & Hold total
    precio_inicial_bh = prices[start_idx]
    precio_final_bh = prices[-1]
    retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100
    
    results = {
        'ticker': ticker,
        'strategy': strategy,
        'initial_capital': capital_inicial,
        'final_capital': valor_final,
        'total_return_pct': retorno_total,
        'sharpe_ratio': sharpe_ratio,
        'max_drawdown_pct': max_drawdown,
        'num_trades': len(trades),
        'buy_hold_return_pct': retorno_bh,
        'outperformance_points': retorno_total - retorno_bh,
        'period': f"{test_df.index[start_idx]} to {test_df.index[-1]}",
        'num_days': len(prices) - start_idx,
        'yearly_breakdown': yearly_returns
    }
    
    print(f"\n📊 RESULTADOS TOTALES:")
    print(f"  Retorno: {retorno_total:.2f}% (Buy&Hold: {retorno_bh:.2f}%)")
    print(f"  Sharpe: {sharpe_ratio:.2f}")
    print(f"  Max DD: {max_drawdown:.2f}%")
    
    print(f"\n📅 DESGLOSE ANUAL:")
    for yr in yearly_returns:
        print(f"  {yr['year']}: {yr['strategy_return_pct']:>7.2f}% (B&H: {yr['buy_hold_return_pct']:>7.2f}%) | Diff: {yr['outperformance_pts']:>+7.2f} pts")
    
    return results

# ============================================================================
# 3. EJECUTAR EN MÚLTIPLES ACTIVOS
# ============================================================================

assets_to_test = [
    {'ticker': 'SPY', 'path': 'data/daily/spy_daily.parquet'},
    {'ticker': 'QQQ', 'path': 'data/daily/qqq_daily.parquet'},
    {'ticker': 'NVDA', 'path': 'data/daily/nvda_daily.parquet'},
    {'ticker': 'META', 'path': 'data/daily/meta_daily.parquet'},
    {'ticker': 'AAPL', 'path': 'data/daily/aapl_daily.parquet'},
]

print(f"\nActivos a probar: {len(assets_to_test)}")

all_results = []

for asset in assets_to_test:
    ticker = asset['ticker']
    path = asset['path']
    
    if not Path(path).exists():
        print(f"\n⚠️ Saltando {ticker}: archivo no encontrado ({path})")
        continue
    
    for strategy in ['v4', 'v7']:
        results = run_backtest_with_yearly(ticker, path, strategy)
        if results:
            all_results.append(results)

# ============================================================================
# 4. RESUMEN FINAL CON DESGLOSE ANUAL
# ============================================================================

print("\n" + "="*80)
print("RESUMEN COMPARATIVO CON DESGLOSE ANUAL")
print("="*80)

for result in all_results:
    print(f"\n{result['ticker']} ({result['strategy'].upper()}):")
    print("-" * 80)
    print(f"Total Return: {result['total_return_pct']:.2f}% | Sharpe: {result['sharpe_ratio']:.2f} | Max DD: {result['max_drawdown_pct']:.2f}%")
    print("\nAño      Strategy    Buy&Hold    Diff (pts)")
    print("-" * 50)
    
    for yr in result['yearly_breakdown']:
        marker = "✅" if yr['outperformance_pts'] > 0 else "❌"
        print(f"{yr['year']}   {yr['strategy_return_pct']:>8.2f}%   {yr['buy_hold_return_pct']:>8.2f}%   {yr['outperformance_pts']:>+8.2f} {marker}")

# Guardar resultados
output_dir = Path("results/multi_asset_yearly_breakdown")
output_dir.mkdir(parents=True, exist_ok=True)

with open(output_dir / "results_with_yearly.json", 'w') as f:
    json.dump(all_results, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")
print("\n" + "="*80)