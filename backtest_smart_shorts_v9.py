#!/usr/bin/env python3
"""
Backtesting v9.0 - SHORTS INTELIGENTES CON FILTRO DE TENDENCIA
Regla de oro: SOLO hacer short cuando TODOS los indicadores confirman tendencia bajista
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
print("BACKTESTING v9.0 - SHORTS INTELIGENTES CON FILTRO DE TENDENCIA")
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

print("\n✓ Mamba model loaded")

# ============================================================================
# 2. CARGAR DATOS
# ============================================================================

data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

backtest_df = df.tail(1260).copy()
print(f"Backtesting period: {backtest_df.index[0]} to {backtest_df.index[-1]}")
print(f"Total days: {len(backtest_df)}")

# ============================================================================
# 3. FUNCIONES DE PREDICCCIÓN Y DETECCIÓN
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

def detect_bearish_trend(prices):
    """
    Detecta tendencia bajista CONFIRMADA por múltiples indicadores.
    Requiere al menos 4 de 5 criterios para confirmar.
    """
    
    if len(prices) < 60:
        return False, 0.0, ["Insufficient data"]
    
    reasons = []
    criteria_met = 0
    total_criteria = 5
    
    sma_20 = np.mean(prices[-20:])
    sma_50 = np.mean(prices[-50:])
    current_price = prices[-1]
    
    # Criterio 1: Precio < SMA50
    if current_price < sma_50:
        criteria_met += 1
        reasons.append("Price < SMA50")
    
    # Criterio 2: SMA20 < SMA50 (cruce bajista)
    if sma_20 < sma_50:
        criteria_met += 1
        reasons.append("SMA20 < SMA50 (bearish cross)")
    
    # Criterio 3: Momentum negativo en ambos timeframes
    momentum_5 = np.mean(prices[-5:]) / np.mean(prices[-10:-5]) - 1 if len(prices) >= 10 else 0
    momentum_10 = np.mean(prices[-10:]) / np.mean(prices[-20:-10]) - 1 if len(prices) >= 20 else 0
    
    if momentum_5 < 0 and momentum_10 < 0:
        criteria_met += 1
        reasons.append(f"Momentum negative (5d:{momentum_5:.2%}, 10d:{momentum_10:.2%})")
    
    # Criterio 4: Mamba predice caída > 1%
    predicted_price = predict_price_mamba(prices)
    if predicted_price is not None:
        expected_return = (predicted_price - current_price) / current_price
        
        if expected_return < -0.01:
            criteria_met += 1
            reasons.append(f"Mamba predicts drop: {expected_return:.2%}")
    
    # Criterio 5: No divergencia alcista fuerte
    recent_low = min(prices[-10:])
    if current_price <= recent_low * 1.005 and momentum_5 > 0:
        reasons.append("Possible bullish divergence")
    else:
        criteria_met += 1
        reasons.append("No strong bullish divergence")
    
    confidence = criteria_met / total_criteria
    is_bearish = criteria_met >= 4
    
    return is_bearish, confidence, reasons

def generate_signal_v9(prices, date_idx):
    """Señal con shorts inteligentes"""
    
    current_price = prices[-1]
    predicted_price = predict_price_mamba(prices)
    
    if predicted_price is None or len(prices) < 60:
        return {'signal': 'FLAT', 'signal_type': 'FLAT', 'allocation': 0.0, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    
    momentum_5 = np.mean(prices[-5:]) / np.mean(prices[-10:-5]) - 1
    sma_20 = np.mean(prices[-20:])
    sma_50 = np.mean(prices[-50:])
    trend_20 = (current_price - sma_20) / sma_20
    trend_50 = (current_price - sma_50) / sma_50
    
    if len(prices) >= 21:
        returns = np.diff(prices[-21:]) / prices[-21:-1]
        volatility = np.std(returns) * np.sqrt(252)
    else:
        volatility = 0.15
    
    # Detectar tendencia bajista confirmada
    is_bearish_trend, bearish_confidence, bearish_reasons = detect_bearish_trend(prices)
    
    # LÓGICA DE SEÑALES
    if is_bearish_trend and expected_return < -0.015:
        signal = 'SHORT_CONFIRMED'
        signal_type = 'SHORT'
        target_allocation = min(0.80, 0.50 + bearish_confidence * 0.30)
        confidence = bearish_confidence
        
    elif trend_50 > 0.02 and momentum_5 > 0 and expected_return > 0.005:
        signal = 'LONG_CONFIRMED'
        signal_type = 'LONG'
        
        if expected_return > 0.02:
            target_allocation = min(1.0, 0.90 + expected_return * 5)
        elif expected_return > 0.01:
            target_allocation = 0.75 + expected_return * 10
        else:
            target_allocation = 0.60
            
        confidence = min(abs(expected_return) / 0.03, 1.0)
        
    elif trend_20 > -0.01 and expected_return > 0:
        signal = 'WEAK_LONG'
        signal_type = 'LONG'
        target_allocation = 0.40 + min(expected_return / 0.02, 0.30)
        confidence = 0.5
        
    else:
        signal = 'FLAT'
        signal_type = 'FLAT'
        target_allocation = 0.0
        confidence = 0.3
    
    return {
        'signal': signal,
        'signal_type': signal_type,
        'allocation': target_allocation,
        'confidence': confidence,
        'expected_return': expected_return * 100,
        'is_bearish_trend': is_bearish_trend,
        'bearish_confidence': bearish_confidence,
        'volatility': volatility
    }

# ============================================================================
# 4. BACKTESTING
# ============================================================================

print("\nEjecutando backtesting con shorts inteligentes...\n")

capital_inicial = 100000
capital_actual = capital_inicial
acciones_long = 0
acciones_short = 0
precio_entrada_long = 0
precio_entrada_short = 0
deuda = 0
intereses_acumulados = 0

tasa_interes_anual = 0.06
tasa_interes_diaria = tasa_interes_anual / 252
tasa_borrow_short_anual = 0.015
tasa_borrow_short_diaria = tasa_borrow_short_anual / 252

trades = []
daily_values = []
short_log = []

prices = backtest_df['Close'].values
dates = backtest_df.index

start_idx = 60

for i in range(start_idx, len(prices)):
    current_price = prices[i]
    current_date = dates[i]
    
    historical_prices = prices[:i]
    signal_data = generate_signal_v9(historical_prices, i)
    
    signal = signal_data['signal']
    signal_type = signal_data['signal_type']
    target_allocation = signal_data['allocation']
    
    portfolio_value = capital_actual + (acciones_long * current_price) + (acciones_short * current_price) - deuda
    
    if signal_type == 'LONG':
        # Cerrar short si existe
        if acciones_short < 0:
            cover_shares = abs(acciones_short)
            cost_to_cover = cover_shares * current_price
            pnl_short = (precio_entrada_short - current_price) * cover_shares
            
            acciones_short = 0
            capital_actual -= cost_to_cover
            
            trades.append({
                'date': current_date, 'action': 'COVER_SHORT', 'price': current_price,
                'shares': cover_shares, 'value': cost_to_cover, 'pnl': pnl_short
            })
        
        # Abrir/aumentar long
        desired_long_value = portfolio_value * target_allocation
        current_long_value = acciones_long * current_price
        
        if desired_long_value > current_long_value:
            dollars_to_add = desired_long_value - current_long_value
            available_capital = min(dollars_to_add, capital_actual)
            borrowed_amount = max(0, dollars_to_add - available_capital)
            
            # Leverage 3x condicional (igual que v7.0)
            if acciones_long > 0 and precio_entrada_long > 0:
                unrealized_pnl_pct = (current_price - precio_entrada_long) / precio_entrada_long
                if unrealized_pnl_pct > 0.01 and signal_data['volatility'] < 0.30 and borrowed_amount > 0:
                    borrowed_amount *= 3
            
            if borrowed_amount > 0:
                deuda += borrowed_amount
            
            new_shares = dollars_to_add / current_price
            total_cost = (acciones_long * precio_entrada_long) + dollars_to_add
            acciones_long += new_shares
            if acciones_long > 0:
                precio_entrada_long = total_cost / acciones_long
            
            capital_actual -= available_capital
            
            trades.append({
                'date': current_date, 'action': 'BUY_LONG', 'price': current_price,
                'shares': new_shares, 'value': dollars_to_add, 'signal': signal
            })
    
    elif signal_type == 'SHORT':
        # Cerrar long si existe
        if acciones_long > 0:
            sell_shares = acciones_long
            proceeds = sell_shares * current_price
            pnl_long = (current_price - precio_entrada_long) * sell_shares
            
            acciones_long = 0
            capital_actual += proceeds
            
            trades.append({
                'date': current_date, 'action': 'SELL_LONG', 'price': current_price,
                'shares': sell_shares, 'value': proceeds, 'pnl': pnl_long
            })
        
        # Abrir short (sin leverage)
        if acciones_short == 0:
            shares_to_short = (portfolio_value * target_allocation) / current_price
            proceeds_from_short = shares_to_short * current_price
            
            acciones_short -= shares_to_short
            capital_actual += proceeds_from_short
            precio_entrada_short = current_price
            
            short_log.append({
                'date': current_date, 'action': 'OPEN_SHORT', 'price': current_price,
                'shares': shares_to_short, 'confidence': signal_data['bearish_confidence']
            })
            
            trades.append({
                'date': current_date, 'action': 'SHORT_SELL', 'price': current_price,
                'shares': shares_to_short, 'value': proceeds_from_short, 'signal': signal
            })
    
    else:  # FLAT
        # Cerrar ambas posiciones
        if acciones_long > 0:
            sell_shares = acciones_long
            proceeds = sell_shares * current_price
            pnl_long = (current_price - precio_entrada_long) * sell_shares
            
            acciones_long = 0
            capital_actual += proceeds
            
            trades.append({
                'date': current_date, 'action': 'SELL_LONG_FLAT', 'price': current_price,
                'shares': sell_shares, 'value': proceeds, 'pnl': pnl_long
            })
        
        if acciones_short < 0:
            cover_shares = abs(acciones_short)
            cost_to_cover = cover_shares * current_price
            pnl_short = (precio_entrada_short - current_price) * cover_shares
            
            acciones_short = 0
            capital_actual -= cost_to_cover
            
            trades.append({
                'date': current_date, 'action': 'COVER_SHORT_FLAT', 'price': current_price,
                'shares': cover_shares, 'value': cost_to_cover, 'pnl': pnl_short
            })
    
    # Intereses y costos
    if deuda > 0:
        interes_diario = deuda * tasa_interes_diaria
        deuda += interes_diario
        intereses_acumulados += interes_diario
    
    if acciones_short < 0:
        costo_borrow = abs(acciones_short) * current_price * tasa_borrow_short_diaria
        capital_actual -= costo_borrow
        intereses_acumulados += costo_borrow
    
    # Record daily
    portfolio_value = capital_actual + (acciones_long * current_price) + (acciones_short * current_price) - deuda
    daily_values.append({
        'date': current_date,
        'portfolio_value': portfolio_value,
        'cash': capital_actual,
        'long_shares': acciones_long,
        'short_shares': acciones_short,
        'debt': deuda,
        'signal_type': signal_type,
        'signal': signal
    })

# ============================================================================
# 5. MÉTRICAS FINALES
# ============================================================================

valor_final = capital_actual + (acciones_long * prices[-1]) + (acciones_short * prices[-1]) - deuda
retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100

daily_values_df = pd.DataFrame(daily_values)
daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
daily_values_df = daily_values_df.set_index('date')

daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()
rf_rate = 0.02 / 252
excess_returns = daily_returns - rf_rate
sharpe_ratio = np.mean(excess_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0

cumulative_max = daily_values_df['portfolio_value'].expanding().max()
drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
max_drawdown = drawdown.min() * 100

# Short statistics
short_days = (daily_values_df['signal_type'] == 'SHORT').sum()
short_pct = (short_days / len(daily_values_df)) * 100

# PnL de shorts cerrados
trades_df = pd.DataFrame(trades)
if len(trades_df) > 0:
    short_pnl_trades = trades_df[trades_df['action'].str.contains('COVER_SHORT')]
    total_short_pnl = short_pnl_trades['pnl'].sum() if 'pnl' in short_pnl_trades.columns else 0
    
    long_pnl_trades = trades_df[trades_df['action'].str.contains('SELL_LONG')]
    total_long_pnl = long_pnl_trades['pnl'].sum() if 'pnl' in long_pnl_trades.columns else 0
else:
    total_short_pnl = 0
    total_long_pnl = 0

# Buy & Hold comparison
precio_inicial_bh = prices[start_idx]
precio_final_bh = prices[-1]
retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100

# ============================================================================
# 6. RESULTADOS
# ============================================================================

print("\n" + "="*80)
print("RESULTADOS v9.0 - SHORTS INTELIGENTES")
print("="*80)

print(f"\n📊 PERFORMANCE:")
print(f"  Capital inicial:     ${capital_inicial:>12,.2f}")
print(f"  Capital final:       ${valor_final:>12,.2f}")
print(f"  Retorno total:       {retorno_total:>12.2f}%")
print(f"  Sharpe Ratio:        {sharpe_ratio:>12.2f}")
print(f"  Max Drawdown:        {max_drawdown:>12.2f}%")

print(f"\n📉 SHORT ANALYSIS:")
print(f"  Días con short:      {short_days:>12d} ({short_pct:.1f}%)")
print(f"  PnL total shorts:    ${total_short_pnl:>12,.2f}")
print(f"  PnL total longs:     ${total_long_pnl:>12,.2f}")
print(f"  Eventos short:       {len(short_log):>12d}")

print(f"\n📊 COMPARACIÓN:")
print(f"  v9.0 (shorts):       {retorno_total:>12.2f}%")
print(f"  v7.0 (sin shorts):   {42.72:>12.2f}%")
print(f"  Buy & Hold:          {retorno_bh:>12.2f}%")
print(f"  vs v7.0:             {retorno_total - 42.72:>+12.2f} pts")

# ============================================================================
# 7. GUARDAR Y RESUMEN
# ============================================================================

output_dir = Path("results/backtest_smart_shorts_v9")
output_dir.mkdir(parents=True, exist_ok=True)

daily_values_df.to_csv(output_dir / "daily_portfolio_values.csv")
if len(trades) > 0:
    pd.DataFrame(trades).to_csv(output_dir / "trades_log.csv", index=False)
if len(short_log) > 0:
    pd.DataFrame(short_log).to_csv(output_dir / "short_events.csv", index=False)

summary = {
    'version': '9.0_smart_shorts',
    'initial_capital': float(capital_inicial),
    'final_capital': float(valor_final),
    'total_return_pct': float(retorno_total),
    'sharpe_ratio': float(sharpe_ratio),
    'max_drawdown_pct': float(max_drawdown),
    'short_days': int(short_days),
    'short_pct': float(short_pct),
    'total_short_pnl': float(total_short_pnl),
    'total_long_pnl': float(total_long_pnl),
    'num_short_events': len(short_log),
    'buy_hold_return_pct': float(retorno_bh),
    'vs_v7_points': float(retorno_total - 42.72)
}

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")

print("\n" + "="*80)
print("RESUMEN FINAL")
print("="*80)

if retorno_total > 42.72:
    print("\n✅ SHORTS INTELIGENTES MEJORARON LA ESTRATEGIA!")
    print(f"   Incremento: {retorno_total - 42.72:+.2f} puntos sobre v7.0")
elif abs(retorno_total - 42.72) < 5:
    print("\n⚠️ SHORTS NO AYUDARON SIGNIFICATIVAMENTE")
    print(f"   Diferencia: {retorno_total - 42.72:+.2f} puntos vs v7.0")
else:
    print("\n❌ SHORTS DEGRADARON LA ESTRATEGIA")
    print(f"   Déficit: {42.72 - retorno_total:.2f} puntos vs v7.0")

print("\n" + "="*80)