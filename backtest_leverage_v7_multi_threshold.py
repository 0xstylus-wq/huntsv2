#!/usr/bin/env python3
"""
Backtesting v7.0 - Leverage 3x con Múltiples Umbrales
Prueba: Umbral 1%, 2%, y 3% para activar leverage 3x
Compara resultados para encontrar la configuración óptima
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
print("BACKTESTING v7.0 - LEVERAGE 3X CON MÚLTIPLES UMBRALES")
print("="*80)
print("Probando umbrales: 1%, 2%, 3% con leverage 3x")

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
# 3. FUNCIONES BASE (IGUALES QUE v4.0)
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
    """Estrategia base v4.0"""
    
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

def should_use_leverage_3x(unrealized_pnl_pct, current_allocation, volatility, threshold):
    """
    Decidir si usar leverage 3x basado en umbral configurable
    
    Args:
        unrealized_pnl_pct: Ganancia/pérdida no realizada (decimal)
        current_allocation: Exposición actual (0-1)
        volatility: Volatilidad anualizada
        threshold: Umbral para activar leverage (ej: 0.01 = 1%)
    
    Returns: (use_leverage: bool, leverage_multiplier: float)
    """
    
    # No leverage si estamos muy expuestos ya (>70% con leverage 3x = 210% total!)
    if current_allocation > 0.70:
        return False, 1.0
    
    # No leverage en volatilidad muy alta
    if volatility > 0.30:
        return False, 1.0
    
    # USAR LEVERAGE 3x si ganancia > umbral Y exposición razonable
    if unrealized_pnl_pct > threshold and 0.25 <= current_allocation <= 0.70:
        return True, 3.0
    
    else:
        return False, 1.0

# ============================================================================
# 4. FUNCIÓN DE BACKTESTING PARAMETRIZADA
# ============================================================================

def run_backtest_with_leverage(threshold_pct, leverage_mult=3.0):
    """
    Ejecuta backtesting con leverage condicional
    
    Args:
        threshold_pct: Umbral en porcentaje (ej: 1.0 para 1%)
        leverage_mult: Multiplicador de leverage (default: 3.0)
    
    Returns: dict con métricas y datos
    """
    
    threshold = threshold_pct / 100.0  # Convertir a decimal
    
    capital_inicial = 100000
    capital_actual = capital_inicial
    acciones = 0
    precio_entrada_promedio = 0
    deuda = 0
    intereses_acumulados = 0
    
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
        use_leverage, actual_leverage_mult = should_use_leverage_3x(
            unrealized_pnl_pct, 
            current_allocation,
            tech['volatility'],
            threshold
        )
        
        # Aplicar leverage si corresponde
        effective_target_allocation = target_allocation * actual_leverage_mult
        
        # Limitar a máximo 300% (no más del triple)
        effective_target_allocation = min(effective_target_allocation, 3.0)
        
        portfolio_value = capital_actual + (acciones * current_price) - deuda
        current_allocation_actual = (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
        
        rebalance_threshold = 0.05 + (1 - confidence) * 0.05
        
        if abs(effective_target_allocation - current_allocation_actual) > rebalance_threshold:
            
            if effective_target_allocation > current_allocation_actual:
                dollars_to_invest = portfolio_value * (effective_target_allocation - current_allocation_actual)
                
                if dollars_to_invest > 0:
                    available_capital = min(dollars_to_invest, capital_actual)
                    borrowed_amount = max(0, dollars_to_invest - available_capital)
                    
                    if borrowed_amount > 0:
                        deuda += borrowed_amount
                        leverage_events.append({
                            'date': current_date,
                            'action': 'LEVERAGE_BORROW',
                            'amount': borrowed_amount,
                            'total_debt': deuda,
                            'unrealized_pnl_pct': unrealized_pnl_pct,
                            'threshold_used': threshold_pct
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
                        'leverage_used': actual_leverage_mult > 1.0,
                        'leverage_multiplier': actual_leverage_mult,
                        'borrowed_amount': borrowed_amount,
                        'allocation_before': current_allocation_actual,
                        'allocation_after': effective_target_allocation
                    })
            
            else:
                shares_to_sell = acciones * (current_allocation_actual - effective_target_allocation) / current_allocation_actual
                
                if shares_to_sell > 0 and shares_to_sell <= acciones:
                    proceeds = shares_to_sell * current_price
                    
                    acciones -= shares_to_sell
                    capital_actual += proceeds
                    
                    debt_paid = 0
                    if deuda > 0:
                        payment_amount = min(proceeds * 0.5, deuda)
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
            'leverage_active': actual_leverage_mult > 1.0,
            'leverage_multiplier': actual_leverage_mult,
            'signal': signal,
            'confidence': confidence,
            'market_regime': market_regime,
            'unrealized_pnl_pct': unrealized_pnl_pct
        })
    
    # Calcular métricas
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
    
    leverage_days = daily_values_df['leverage_active'].sum()
    leverage_pct = (leverage_days / len(daily_values_df)) * 100
    avg_leverage_when_active = daily_values_df[daily_values_df['leverage_active']]['leverage_multiplier'].mean() if leverage_days > 0 else 0
    
    return {
        'threshold_pct': threshold_pct,
        'leverage_mult': leverage_mult,
        'initial_capital': capital_inicial,
        'final_capital': valor_final,
        'total_return_pct': retorno_total,
        'sharpe_ratio': sharpe_ratio,
        'sortino_ratio': sortino_ratio,
        'calmar_ratio': calmar_ratio,
        'max_drawdown_pct': max_drawdown,
        'win_rate_pct': win_rate,
        'profit_factor': profit_factor if profit_factor != float('inf') else 999.0,
        'num_trades': len(trades),
        'leverage_days': int(leverage_days),
        'leverage_pct': leverage_pct,
        'avg_leverage_multiplier': avg_leverage_when_active,
        'final_debt': deuda,
        'total_interest_paid': intereses_acumulados,
        'num_leverage_events': len(leverage_events),
        'daily_values_df': daily_values_df,
        'trades_df': pd.DataFrame(trades) if trades else None,
        'leverage_events_df': pd.DataFrame(leverage_events) if leverage_events else None
    }

# ============================================================================
# 5. EJECUTAR BACKTESTING CON DIFERENTES UMBRALES
# ============================================================================

print("\n" + "="*80)
print("EJECUTANDO BACKTESTING CON MÚLTIPLES UMBRALES")
print("="*80)

thresholds = [1.0, 2.0, 3.0]  # Umbrales en porcentaje
results = {}

for threshold in thresholds:
    print(f"\n🔄 Ejecutando con umbral {threshold}%...")
    result = run_backtest_with_leverage(threshold, leverage_mult=3.0)
    results[threshold] = result
    
    print(f"   ✓ Retorno: {result['total_return_pct']:.2f}%")
    print(f"   ✓ Max DD: {result['max_drawdown_pct']:.2f}%")
    print(f"   ✓ Win Rate: {result['win_rate_pct']:.1f}%")
    print(f"   ✓ Días con leverage: {result['leverage_days']} ({result['leverage_pct']:.1f}%)")

# ============================================================================
# 6. COMPARACIÓN DE RESULTADOS
# ============================================================================

print("\n" + "="*80)
print("COMPARACIÓN DE UMBRALES - LEVERAGE 3X")
print("="*80)

print(f"\n📊 TABLA COMPARATIVA:")
print("-" * 100)
print(f"{'Umbral':<10} {'Retorno':<12} {'Max DD':<12} {'Win Rate':<12} {'Profit Factor':<15} {'Días Lev':<12} {'Score':<10}")
print("-" * 100)

best_return = -999
best_threshold = None

for threshold in thresholds:
    r = results[threshold]
    
    score = r['sharpe_ratio'] * 0.4 + (1 - abs(r['max_drawdown_pct'])/100) * 0.3 + (r['win_rate_pct']/100) * 0.3
    
    print(f"{threshold:>6.1f}%   {r['total_return_pct']:>10.2f}%   {r['max_drawdown_pct']:>10.2f}%   "
          f"{r['win_rate_pct']:>10.1f}%   {r['profit_factor']:>13.2f}   "
          f"{r['leverage_days']:>8d} ({r['leverage_pct']:>4.1f}%)   {score:>8.2f}")
    
    if r['total_return_pct'] > best_return:
        best_return = r['total_return_pct']
        best_threshold = threshold

print("-" * 100)

# Buy & Hold comparison
precio_inicial_bh = backtest_df['Close'].values[60]
precio_final_bh = backtest_df['Close'].values[-1]
retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100

print(f"\n📈 COMPARACIÓN CON BUY & HOLD:")
print(f"   Buy & Hold Return: {retorno_bh:.2f}%")

for threshold in thresholds:
    r = results[threshold]
    diff = r['total_return_pct'] - retorno_bh
    print(f"   Umbral {threshold}%: {r['total_return_pct']:.2f}% ({diff:+.2f} pts vs B&H)")

# ============================================================================
# 7. ANÁLISIS DETALLADO DEL MEJOR UMBRAL
# ============================================================================

print(f"\n" + "="*80)
print(f"ANÁLISIS DETALLADO - MEJOR UMBRAL: {best_threshold}%")
print("="*80)

best_result = results[best_threshold]

print(f"""
CONFIGURACIÓN ÓPTIMA ENCONTRADA:
  • Umbral: {best_threshold}%
  • Leverage: 3x cuando ganancia > {best_threshold}%
  
PERFORMANCE:
  • Retorno Total: {best_result['total_return_pct']:.2f}%
  • Max Drawdown: {best_result['max_drawdown_pct']:.2f}%
  • Sharpe Ratio: {best_result['sharpe_ratio']:.2f}
  • Sortino Ratio: {best_result['sortino_ratio']:.2f}
  • Win Rate: {best_result['win_rate_pct']:.1f}%
  • Profit Factor: {best_result['profit_factor']:.2f}
  
LEVERAGE STATISTICS:
  • Días con leverage activo: {best_result['leverage_days']} ({best_result['leverage_pct']:.1f}%)
  • Multiplicador promedio: {best_result['avg_leverage_multiplier']:.2f}x
  • Eventos de borrow: {best_result['num_leverage_events']}
  • Deuda final: ${best_result['final_debt']:,.2f}
  • Intereses pagados: ${best_result['total_interest_paid']:,.2f}
  
TRADES:
  • Número total: {best_result['num_trades']}
""")

# Compare with v4.0 baseline
v4_return = 36.87
improvement = best_result['total_return_pct'] - v4_return

print(f"COMPARACIÓN CON v4.0 (SIN LEVERAGE):")
print(f"  • v4.0 Return: {v4_return:.2f}%")
print(f"  • v{best_threshold}% Return: {best_result['total_return_pct']:.2f}%")
print(f"  • Mejora: {improvement:+.2f} puntos ({(improvement/v4_return)*100:+.1f}%)")

if improvement > 0:
    print(f"\n  ✅ LEVERAGE 3X CON UMBRAL {best_threshold}% MEJORÓ LA ESTRATEGIA!")
else:
    print(f"\n  ⚠️ Leverage no mejoró significativamente vs v4.0")

# ============================================================================
# 8. GUARDAR RESULTADOS
# ============================================================================

output_dir = Path("results/backtest_leverage_v7_multi_threshold")
output_dir.mkdir(parents=True, exist_ok=True)

# Guardar resumen comparativo
comparison_data = []
for threshold in thresholds:
    r = results[threshold]
    comparison_data.append({
        'threshold_pct': threshold,
        'total_return_pct': r['total_return_pct'],
        'max_drawdown_pct': r['max_drawdown_pct'],
        'sharpe_ratio': r['sharpe_ratio'],
        'win_rate_pct': r['win_rate_pct'],
        'profit_factor': r['profit_factor'],
        'leverage_days': r['leverage_days'],
        'leverage_pct': r['leverage_pct'],
        'num_trades': r['num_trades']
    })

comparison_df = pd.DataFrame(comparison_data)
comparison_df.to_csv(output_dir / "threshold_comparison.csv", index=False)

# Guardar detalles del mejor umbral
best_daily = best_result['daily_values_df']
best_daily.to_csv(output_dir / f"daily_portfolio_threshold_{best_threshold}pct.csv")

if best_result['trades_df'] is not None:
    best_result['trades_df'].to_csv(output_dir / f"trades_log_threshold_{best_threshold}pct.csv", index=False)

if best_result['leverage_events_df'] is not None:
    best_result['leverage_events_df'].to_csv(output_dir / f"leverage_events_threshold_{best_threshold}pct.csv", index=False)

# Guardar summary completo
summary = {
    'version': '7.0_multi_threshold_leverage_3x',
    'thresholds_tested': thresholds,
    'best_threshold': best_threshold,
    'buy_hold_return_pct': float(retorno_bh),
    'results_by_threshold': {}
}

for threshold in thresholds:
    r = results[threshold]
    summary['results_by_threshold'][str(threshold)] = {
        'total_return_pct': float(r['total_return_pct']),
        'max_drawdown_pct': float(r['max_drawdown_pct']),
        'sharpe_ratio': float(r['sharpe_ratio']),
        'sortino_ratio': float(r['sortino_ratio']),
        'win_rate_pct': float(r['win_rate_pct']),
        'profit_factor': float(r['profit_factor']),
        'leverage_days': int(r['leverage_days']),
        'leverage_pct': float(r['leverage_pct']),
        'num_trades': int(r['num_trades']),
        'final_debt': float(r['final_debt']),
        'total_interest_paid': float(r['total_interest_paid'])
    }

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")

# ============================================================================
# 9. RECOMENDACIÓN FINAL
# ============================================================================

print("\n" + "="*80)
print("RECOMENDACIÓN FINAL")
print("="*80)

print(f"""
MEJOR CONFIGURACIÓN ENCONTRADA:
  • Umbral óptimo: {best_threshold}%
  • Leverage: 3x condicional
  
RETORNO OBTENIDO: {best_result['total_return_pct']:.2f}%
vs v4.0 sin leverage: {v4_return:.2f}% ({improvement:+.2f} pts)
vs Buy & Hold: {retorno_bh:.2f}% ({best_result['total_return_pct'] - retorno_bh:+.2f} pts)

ANÁLISIS:
""")

if improvement > 2:
    print("  ✅ EXCELENTE: Leverage 3x con umbral {}% mejora significativamente".format(best_threshold))
    print("     • Incremento de {:.2f} puntos sobre v4.0".format(improvement))
    print("     • Win rate y profit factor sólidos")
    print("     • Riesgo manejable (Max DD: {:.2f}%)".format(best_result['max_drawdown_pct']))
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. ✅ DEPLOY EN PRODUCCIÓN con esta configuración")
    print("     2. Paper trading por 4-6 semanas para validación final")
    print("     3. Monitoreo continuo de métricas")
    
elif improvement > 0:
    print("  ✅ BUENO: Leverage proporcionó mejora moderada")
    print("     • Incremento de {:.2f} puntos sobre v4.0".format(improvement))
    print("     • Continuar monitoreando relación riesgo-retorno")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. Paper trading extendido antes de decisión final")
    print("     2. Considerar ajustes finos en umbral")
    print("     3. Backtesting en períodos diferentes (2020, 2022)")
    
else:
    print("  ⚠️ NEUTRAL/PEOR: Leverage no agregó valor significativo")
    print("     • Déficit de {:.2f} puntos vs v4.0".format(abs(improvement)))
    print("     • Intereses y mayor volatilidad cancelaron beneficios")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. Mantener v4.0 sin leverage como estrategia final")
    print("     2. O probar umbrales más agresivos (0.5%)")
    print("     3. Explorar leverage solo en bull markets confirmados")

print(f"""
ARCHIVOS GENERADOS:
  • results/backtest_leverage_v7_multi_threshold/threshold_comparison.csv
  • results/backtest_leverage_v7_multi_threshold/daily_portfolio_threshold_{best_threshold}pct.csv
  • results/backtest_leverage_v7_multi_threshold/trades_log_threshold_{best_threshold}pct.csv
  • results/backtest_leverage_v7_multi_threshold/leverage_events_threshold_{best_threshold}pct.csv
  • results/backtest_leverage_v7_multi_threshold/backtest_summary.json
  
PRÓXIMOS PASOS:
  1. Revisar threshold_comparison.csv para ver todos los resultados
  2. Analizar trades del mejor umbral para validar comportamiento
  3. Decidir si proceeder con deploy o mantener v4.0
  4. Si deploy: iniciar paper trading inmediato
  
ESTADO FINAL:
""")

if improvement > 0:
    print("  ✅ ESTRATEGIA MEJORADA CON LEVERAGE - Lista para validación")
else:
    print("  ⚠️ MANTENER v4.0 - Leverage no mejoró significativamente")

print("\n" + "="*80)
print("BACKTESTING v7.0 MULTI-THRESHOLD COMPLETADO")
print("="*80)