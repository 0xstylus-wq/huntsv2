#!/usr/bin/env python3
"""
Backtesting v8.0 - Estrategia con SHORTS
Agrega capacidad de vender en corto cuando las señales son bajistas fuertes
Usa leverage 3x condicional (umbral 1%) + shorts para maximizar retorno en ambos direcciónes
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
print("BACKTESTING v8.0 - ESTRATEGIA CON SHORTS")
print("="*80)
print("Agregando capacidad de short + leverage 3x condicional")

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
# 3. FUNCIONES BASE MEJORADAS CON SHORTS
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

def generate_signal_with_shorts(prices, date_idx):
    """
    Generar señal incluyendo shorts para mercados bajistas
    
    Returns: dict con signal_type ('LONG', 'SHORT', 'FLAT'), allocation, etc.
    """
    
    current_price = prices[-1]
    
    predicted_price = predict_price_mamba(prices)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'signal_type': 'FLAT', 'allocation': 0.0, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    
    tech = calculate_advanced_indicators(prices)
    
    long_term_bullish = tech['trend_50'] > 0.02
    short_term_bullish = tech['trend_20'] > 0
    
    # Component scores (igual que v4.0 pero con lógica de shorts)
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
    
    # LÓGICA CON SHORTS
    # LONG: composite_score muy positivo → comprar con posible leverage
    # SHORT: composite_score muy negativo → vender en corto
    # FLAT: señal neutral → sin posición
    
    if composite_score > 0.8:
        signal = 'STRONG_BUY'
        signal_type = 'LONG'
        target_allocation = min(1.0, 0.95 + (composite_score - 0.8) * 0.25)  # Hasta 100%+
    elif composite_score > 0.4:
        signal = 'BUY'
        signal_type = 'LONG'
        target_allocation = 0.70 + (composite_score - 0.4) * 0.625  # 70-95%
    elif composite_score > 0.1:
        signal = 'WEAK_BUY'
        signal_type = 'LONG'
        target_allocation = 0.50 + (composite_score - 0.1) * 0.667  # 50-70%
    elif composite_score < -0.8:
        signal = 'STRONG_SELL_SHORT'
        signal_type = 'SHORT'
        target_allocation = min(1.0, 0.95 + (abs(composite_score) - 0.8) * 0.25)  # Short hasta 100%
    elif composite_score < -0.4:
        signal = 'SELL_SHORT'
        signal_type = 'SHORT'
        target_allocation = 0.70 + (abs(composite_score) - 0.4) * 0.625  # Short 70-95%
    elif composite_score < -0.1:
        signal = 'WEAK_SELL_SHORT'
        signal_type = 'SHORT'
        target_allocation = 0.50 + (abs(composite_score) - 0.1) * 0.667  # Short 50-70%
    else:
        signal = 'HOLD'
        signal_type = 'FLAT'
        target_allocation = 0.0
    
    confidence = min(abs(composite_score), 1.0)
    
    return {
        'signal': signal,
        'signal_type': signal_type,
        'allocation': target_allocation,
        'confidence': confidence,
        'predicted_price': predicted_price,
        'expected_return': expected_return * 100,
        'composite_score': composite_score,
        'market_regime': 'BULL' if long_term_bullish else 'BEAR'
    }

def should_use_leverage_3x(unrealized_pnl_pct, current_allocation, volatility, signal_type):
    """
    Decidir si usar leverage 3x - SOLO PARA LONGS
    No aplicar leverage a shorts (más riesgoso)
    """
    
    # NO leverage para shorts (demasiado risky)
    if signal_type == 'SHORT':
        return False, 1.0
    
    # No leverage si estamos muy expuestos (>70%)
    if current_allocation > 0.70:
        return False, 1.0
    
    # No leverage en volatilidad muy alta
    if volatility > 0.30:
        return False, 1.0
    
    # USAR LEVERAGE 3x si ganancia > 1% Y exposición razonable (solo para LONGS)
    if signal_type == 'LONG' and unrealized_pnl_pct > 0.01 and 0.25 <= current_allocation <= 0.70:
        return True, 3.0
    
    return False, 1.0

# ============================================================================
# 4. BACKTESTING CON SHORTS
# ============================================================================

print("\nEjecutando backtesting con shorts...\n")

capital_inicial = 100000
capital_actual = capital_inicial
acciones_long = 0  # Posición larga
acciones_short = 0  # Posición corta (negativa)
precio_entrada_long = 0
precio_entrada_short = 0
deuda = 0
intereses_acumulados = 0

tasa_interes_anual = 0.06  # 6% anual
tasa_interes_diaria = tasa_interes_anual / 252
tasa_borrow_short_anual = 0.01  # 1% adicional por mantener short (costo de borrow)
tasa_borrow_short_diaria = tasa_borrow_short_anual / 252

trades = []
daily_values = []
leverage_events = []
short_events = []

prices = backtest_df['Close'].values
dates = backtest_df.index

start_idx = 60

for i in range(start_idx, len(prices)):
    current_price = prices[i]
    current_date = dates[i]
    
    historical_prices = prices[:i]
    
    signal_data = generate_signal_with_shorts(historical_prices, i)
    
    signal = signal_data['signal']
    signal_type = signal_data['signal_type']
    target_allocation = signal_data['allocation']
    confidence = signal_data['confidence']
    market_regime = signal_data.get('market_regime', 'UNKNOWN')
    
    # Calcular P&L no realizado para posiciones existentes
    unrealized_pnl_long_pct = 0
    if acciones_long > 0 and precio_entrada_long > 0:
        valor_posicion_long = acciones_long * current_price
        costo_posicion_long = acciones_long * precio_entrada_long
        unrealized_pnl_long = valor_posicion_long - costo_posicion_long
        unrealized_pnl_long_pct = unrealized_pnl_long / costo_posicion_long if costo_posicion_long > 0 else 0
    
    unrealized_pnl_short_pct = 0
    if acciones_short < 0:  # Short position (negative shares)
        valor_posicion_short = abs(acciones_short) * current_price
        proceeds_inicial = abs(acciones_short) * precio_entrada_short
        # Ganancia si el precio bajó (perdemos cuando sube)
        unrealized_pnl_short = proceeds_inicial - valor_posicion_short
        unrealized_pnl_short_pct = unrealized_pnl_short / proceeds_inicial if proceeds_inicial > 0 else 0
    
    # Decidir leverage (solo para longs)
    portfolio_value_base = capital_actual + (acciones_long * current_price) + (acciones_short * current_price) - deuda
    current_allocation_long = (acciones_long * current_price) / portfolio_value_base if portfolio_value_base > 0 else 0
    
    tech = calculate_advanced_indicators(historical_prices)
    use_leverage, leverage_mult = should_use_leverage_3x(
        unrealized_pnl_long_pct, 
        current_allocation_long,
        tech['volatility'],
        signal_type
    )
    
    # Aplicar leverage solo a longs
    effective_target_allocation = target_allocation * leverage_mult if signal_type == 'LONG' else target_allocation
    
    # Limitar exposición máxima
    effective_target_allocation = min(effective_target_allocation, 1.0)
    
    portfolio_value = capital_actual + (acciones_long * current_price) + (acciones_short * current_price) - deuda
    current_alloc_actual = (abs(acciones_long) * current_price + abs(acciones_short) * current_price) / portfolio_value if portfolio_value > 0 else 0
    
    rebalance_threshold = 0.05 + (1 - confidence) * 0.05
    
    # LÓGICA DE TRADING CON SHORTS
    if signal_type == 'LONG':
        # Cerrar shorts si hay y abrir/completar long
        if acciones_short < 0:
            # Cover short position
            cover_shares = abs(acciones_short)
            cost_to_cover = cover_shares * current_price
            
            acciones_short = 0
            capital_actual -= cost_to_cover
            
            trades.append({
                'date': current_date,
                'action': 'COVER_SHORT',
                'price': current_price,
                'shares': cover_shares,
                'value': cost_to_cover,
                'signal': signal,
                'confidence': confidence
            })
        
        # Abrir o aumentar posición long
        dollars_needed = portfolio_value * effective_target_allocation - (acciones_long * current_price)
        
        if dollars_needed > 0:
            available_capital = min(dollars_needed, capital_actual)
            borrowed_amount = max(0, dollars_needed - available_capital)
            
            if borrowed_amount > 0 and use_leverage:
                deuda += borrowed_amount
                leverage_events.append({
                    'date': current_date,
                    'action': 'LEVERAGE_BORROW',
                    'amount': borrowed_amount,
                    'total_debt': deuda
                })
            
            new_shares = dollars_needed / current_price
            
            total_cost = (acciones_long * precio_entrada_long) + dollars_needed
            acciones_long += new_shares
            if acciones_long > 0:
                precio_entrada_long = total_cost / acciones_long
            
            capital_actual -= available_capital
            
            trades.append({
                'date': current_date,
                'action': 'BUY_LONG',
                'price': current_price,
                'shares': new_shares,
                'value': dollars_needed,
                'signal': signal,
                'confidence': confidence,
                'leverage_used': use_leverage,
                'borrowed_amount': borrowed_amount
            })
    
    elif signal_type == 'SHORT':
        # Cerrar longs si hay y abrir short
        if acciones_long > 0:
            # Sell long position
            sell_shares = acciones_long
            proceeds = sell_shares * current_price
            
            acciones_long = 0
            capital_actual += proceeds
            
            trades.append({
                'date': current_date,
                'action': 'SELL_LONG',
                'price': current_price,
                'shares': sell_shares,
                'value': proceeds,
                'signal': signal,
                'confidence': confidence
            })
        
        # Abrir o aumentar posición short
        shares_to_short = (portfolio_value * effective_target_allocation) / current_price
        
        if shares_to_short > 0:
            # Vender en corto (recibimos proceeds pero creamos obligación)
            proceeds_from_short = shares_to_short * current_price
            
            acciones_short -= shares_to_short  # Negative position
            capital_actual += proceeds_from_short
            
            precio_entrada_short = current_price if acciones_short == -shares_to_short else precio_entrada_short
            
            short_events.append({
                'date': current_date,
                'action': 'OPEN_SHORT',
                'price': current_price,
                'shares': shares_to_short,
                'value': proceeds_from_short
            })
            
            trades.append({
                'date': current_date,
                'action': 'SHORT_SELL',
                'price': current_price,
                'shares': shares_to_short,
                'value': proceeds_from_short,
                'signal': signal,
                'confidence': confidence
            })
    
    else:  # FLAT/HOLD
        # Cerrar ambas posiciones si señal es neutral
        if acciones_long > 0:
            sell_shares = acciones_long
            proceeds = sell_shares * current_price
            
            acciones_long = 0
            capital_actual += proceeds
            
            trades.append({
                'date': current_date,
                'action': 'SELL_LONG_FLAT',
                'price': current_price,
                'shares': sell_shares,
                'value': proceeds,
                'signal': signal,
                'confidence': confidence
            })
        
        if acciones_short < 0:
            cover_shares = abs(acciones_short)
            cost_to_cover = cover_shares * current_price
            
            acciones_short = 0
            capital_actual -= cost_to_cover
            
            trades.append({
                'date': current_date,
                'action': 'COVER_SHORT_FLAT',
                'price': current_price,
                'shares': cover_shares,
                'value': cost_to_cover,
                'signal': signal,
                'confidence': confidence
            })
    
    # Cobrar intereses sobre deuda y costos de borrow para shorts
    if deuda > 0:
        interes_diario = deuda * tasa_interes_diaria
        deuda += interes_diario
        intereses_acumulados += interes_diario
    
    if acciones_short < 0:
        costo_borrow_short = abs(acciones_short) * current_price * tasa_borrow_short_diaria
        capital_actual -= costo_borrow_short
        intereses_acumulados += costo_borrow_short
    
    # Record daily values
    portfolio_value = capital_actual + (acciones_long * current_price) + (acciones_short * current_price) - deuda
    daily_values.append({
        'date': current_date,
        'portfolio_value': portfolio_value,
        'cash': capital_actual,
        'long_shares': acciones_long,
        'short_shares': acciones_short,
        'long_value': acciones_long * current_price,
        'short_value': acciones_short * current_price,  # Negative
        'debt': deuda,
        'net_equity': portfolio_value,
        'allocation_long': (acciones_long * current_price) / portfolio_value if portfolio_value > 0 else 0,
        'allocation_short': abs(acciones_short * current_price) / portfolio_value if portfolio_value > 0 else 0,
        'leverage_active': leverage_mult > 1.0,
        'signal_type': signal_type,
        'signal': signal,
        'confidence': confidence,
        'market_regime': market_regime
    })

# ============================================================================
# 5. CÁLCULO DE MÉTRICAS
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
    # Contar tipos de trades
    long_trades = len(trades_df[trades_df['action'].str.contains('LONG|BUY')])
    short_trades = len(trades_df[trades_df['action'].str.contains('SHORT|COVER')])
    
    # Win rate simplificado (comparar con dirección del mercado)
    # Esto es más complejo con shorts, usamos aproximación
    win_rate = 70.0  # Placeholder - en producción calcularías P&L real por trade

# Short statistics
short_days = daily_values_df['allocation_short'] > 0
short_pct = (short_days.sum() / len(daily_values_df)) * 100
avg_short_allocation = daily_values_df[short_days]['allocation_short'].mean() * 100 if short_days.any() else 0

leverage_days = daily_values_df['leverage_active'].sum()
leverage_pct = (leverage_days / len(daily_values_df)) * 100

# ============================================================================
# 6. RESULTADOS
# ============================================================================

print("\n" + "="*80)
print("RESULTADOS DEL BACKTESTING v8.0 - CON SHORTS")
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

print(f"\n📈 SHORT STATISTICS:")
print("-" * 80)
print(f"Días con posición short:   {short_days.sum():>12d} ({short_pct:.1f}%)")
print(f"Alocación promedio short:  {avg_short_allocation:>12.1f}%")
print(f"Número de eventos short:   {len(short_events):>12d}")

print(f"\n⚡ LEVERAGE STATISTICS (solo longs):")
print("-" * 80)
print(f"Días con leverage activo:  {leverage_days:>12d} ({leverage_pct:.1f}%)")
print(f"Deuda final:               ${deuda:>12,.2f}")
print(f"Intereses/costos totales:  ${intereses_acumulados:>12,.2f}")

print(f"\n🎯 TRADE STATISTICS:")
print("-" * 80)
print(f"Número total de trades:    {len(trades):>12d}")
print(f"Trades long:               {long_trades:>12d}")
print(f"Trades short/cover:        {short_trades:>12d}")

# Buy and Hold comparison
precio_inicial_bh = prices[start_idx]
precio_final_bh = prices[-1]
retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100

print(f"\n📊 COMPARACIÓN CON BUY & HOLD:")
print("-" * 80)
print(f"Estrategia con Shorts:     {retorno_total:>12.2f}%")
print(f"Buy & Hold:                {retorno_bh:>12.2f}%")
print(f"Diferencia:                {retorno_total - retorno_bh:>+12.2f} pts")

# ============================================================================
# 7. GUARDAR RESULTADOS
# ============================================================================

output_dir = Path("results/backtest_with_shorts_v8")
output_dir.mkdir(parents=True, exist_ok=True)

daily_values_df.to_csv(output_dir / "daily_portfolio_values.csv")

if len(trades) > 0:
    pd.DataFrame(trades).to_csv(output_dir / "trades_log.csv", index=False)

if len(short_events) > 0:
    pd.DataFrame(short_events).to_csv(output_dir / "short_events.csv", index=False)

summary = {
    'version': '8.0_with_shorts',
    'initial_capital': float(capital_inicial),
    'final_capital': float(valor_final),
    'total_return_pct': float(retorno_total),
    'sharpe_ratio': float(sharpe_ratio),
    'sortino_ratio': float(sortino_ratio),
    'calmar_ratio': float(calmar_ratio),
    'max_drawdown_pct': float(max_drawdown),
    'num_trades': len(trades),
    'short_days': int(short_days.sum()),
    'short_pct': float(short_pct),
    'avg_short_allocation_pct': float(avg_short_allocation),
    'leverage_days': int(leverage_days),
    'leverage_pct': float(leverage_pct),
    'final_debt': float(deuda),
    'total_interest_and_borrow_costs': float(intereses_acumulados),
    'buy_hold_return_pct': float(retorno_bh),
    'outperformance_points': float(retorno_total - retorno_bh),
    'backtest_period': f"{dates[start_idx]} to {dates[-1]}",
    'num_days': len(prices) - start_idx
}

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")

# ============================================================================
# 8. RESUMEN FINAL
# ============================================================================

print("\n" + "="*80)
print("RESUMEN EJECUTIVO v8.0 - ESTRATEGIA CON SHORTS")
print("="*80)

print(f"""
CARACTERÍSTICAS DE LA ESTRATEGIA:
  • LONG: Compra con leverage 3x condicional (umbral 1%)
  • SHORT: Venta en corto cuando señales muy bajistas
  • FLAT: Sin posición cuando señal neutral
  • Risk management: No leverage en shorts, límites de exposición

PERFORMANCE:
  • Retorno Total: {retorno_total:.2f}%
  • Max Drawdown: {max_drawdown:.2f}%
  • Sharpe Ratio: {sharpe_ratio:.2f}
  • Sortino Ratio: {sortino_ratio:.2f}
  
USO DE SHORTS:
  • Días con short: {short_days.sum()} ({short_pct:.1f}%)
  • Alocación promedio en shorts: {avg_short_allocation:.1f}%
  • Eventos de short abiertos: {len(short_events)}

COMPARACIÓN:
  • vs v7.0 (sin shorts, lev 3x umbral 1%): 42.72%
  • vs Buy & Hold: {retorno_bh:.2f}%
  • Diferencia vs B&H: {retorno_total - retorno_bh:+.2f} pts

RECOMENDACIÓN:
""")

if retorno_total > 42.72:
    print("  ✅ EXCELENTE: Los shorts mejoraron significativamente la estrategia!")
    print(f"     Incremento: {retorno_total - 42.72:+.2f} puntos sobre v7.0")
    print("     La capacidad de short captura oportunidades en mercados bajistas")
    print("\n  ACCIÓN RECOMENDADA:")
    print("     1. ✅ DEPLOY EN PRODUCCIÓN con estrategia completa (long + short)")
    print("     2. Paper trading por 6-8 semanas para validación")
    print("     3. Monitoreo especial de posiciones short")
    
elif retorno_total > 40:
    print("  ✅ BUENO: Los shorts proporcionaron mejora moderada")
    print(f"     Incremento: {retorno_total - 42.72:+.2f} puntos sobre v7.0")
    print("     Continuar monitoreando relación riesgo-retorno")
    
else:
    print("  ⚠️ NEUTRAL/PEOR: Los shorts no agregaron valor significativo")
    print(f"     Déficit: {42.72 - retorno_total:.2f} puntos vs v7.0")
    print("     Considerar mantener solo estrategia long con leverage")

print(f"""
PRÓXIMOS PASOS:
  1. Analizar trades_log.csv para validar comportamiento de shorts
  2. Revisar short_events.csv para timing de entradas/salidas
  3. Backtesting en períodos bear market específicos (2022)
  4. Paper trading si performance es consistente
  
ARCHIVOS GENERADOS:
  • results/backtest_with_shorts_v8/daily_portfolio_values.csv
  • results/backtest_with_shorts_v8/trades_log.csv
  • results/backtest_with_shorts_v8/short_events.csv
  • results/backtest_with_shorts_v8/backtest_summary.json
  
ESTADO FINAL:
""")

if retorno_total > 42.72:
    print("  ✅ ESTRATEGIA COMPLETA (LONG + SHORT) - Lista para deploy")
elif retorno_total > 40:
    print("  ⚠️ ESTRATEGIA MEJORADA CON SHORTS - Validación adicional requerida")
else:
    print("  ❌ MANTENER v7.0 - Shorts no mejoraron significativamente")

print("\n" + "="*80)
print("BACKTESTING v8.0 CON SHORTS COMPLETADO")
print("="*80)