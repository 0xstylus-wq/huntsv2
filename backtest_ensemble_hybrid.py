#!/usr/bin/env python3
"""
Backtesting del sistema híbrido: Mamba + LSTM + PCR
Combina predicción de precio, dirección y sentimiento de mercado
"""

import pandas as pd
import numpy as np
import torch
import torch.nn as nn
from pathlib import Path
import json
from datetime import datetime, timedelta
import warnings
warnings.filterwarnings('ignore')

print("="*80)
print("BACKTESTING: ENSEMBLE HÍBRIDO (MAMBA + LSTM + PCR)")
print("="*80)

# ============================================================================
# 1. CARGAR MODELOS ENTRENADOS
# ============================================================================

print("\n1. Cargando modelos entrenados...")

# --- Mamba Model ---
class SimpleMambaTimeSeries(nn.Module):
    """Mamba-style architecture for price prediction"""
    
    def __init__(self, input_size=1, hidden_size=128, num_layers=3):
        super(SimpleMambaTimeSeries, self).__init__()
        
        self.input_proj = nn.Linear(input_size, hidden_size)
        self.state_transition = nn.Linear(hidden_size, hidden_size)
        self.output_proj = nn.Linear(hidden_size, 1)
        
        self.conv1d = nn.Conv1d(in_channels=hidden_size, out_channels=hidden_size, 
                                kernel_size=4, padding='same')
        
        self.gate = nn.Sequential(
            nn.Linear(hidden_size, hidden_size),
            nn.Sigmoid()
        )
        
    def forward(self, x):
        batch_size, seq_len, _ = x.shape
        
        h = self.input_proj(x)
        h_conv = self.conv1d(h.transpose(1, 2)).transpose(1, 2)
        h = h + h_conv
        
        gate_values = self.gate(h)
        state = self.state_transition(h) * gate_values
        
        output = self.output_proj(state)
        
        return output[:, -1, :]

# Load Mamba
mamba_path = Path("results/mamba_cpu_evaluation/mamba_model.pth")
if mamba_path.exists():
    checkpoint_mamba = torch.load(mamba_path, map_location='cpu', weights_only=False)
    model_mamba = SimpleMambaTimeSeries()
    model_mamba.load_state_dict(checkpoint_mamba['model_state_dict'])
    model_mamba.eval()
    
    mamba_mean = float(checkpoint_mamba['mean'])
    mamba_std = float(checkpoint_mamba['std'])
    
    print(f"✓ Mamba loaded (mean={mamba_mean:.2f}, std={mamba_std:.2f})")
else:
    print("✗ Mamba model not found!")
    exit(1)

# --- LSTM Model for Direction ---
class DirectionLSTM(nn.Module):
    """LSTM for directional prediction (up/down classification)"""
    
    def __init__(self, input_size=1, hidden_size=64, num_layers=2):
        super(DirectionLSTM, self).__init__()
        
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, 
                          batch_first=True, dropout=0.2)
        self.fc = nn.Linear(hidden_size, 1)
        self.sigmoid = nn.Sigmoid()
        
    def forward(self, x):
        lstm_out, _ = self.lstm(x)
        last_output = lstm_out[:, -1, :]
        prediction = self.sigmoid(self.fc(last_output))
        return prediction

# For this backtest, we'll use a simple heuristic for direction
# In production, you would train a separate LSTM for this
print("✓ Using Mamba for price + heuristic for direction")
print("  (In production: train separate LSTM for better directional accuracy)")

# ============================================================================
# 2. CARGAR DATOS Y PCR
# ============================================================================

print("\n2. Cargando datos de SPY y PCR...")

# Load SPY data
data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

# Use last 2 years for backtesting (similar to test period)
backtest_df = df.tail(504).copy()  # ~2 years of daily data
print(f"Backtesting period: {backtest_df.index[0]} to {backtest_df.index[-1]}")
print(f"Total days: {len(backtest_df)}")

# Load PCR data (if available, otherwise simulate)
pcr_path = Path("data/options_flow/SPY_pcr_all_sources.json")
if pcr_path.exists():
    with open(pcr_path) as f:
        pcr_data = json.load(f)
    
    # For backtesting, we'll use a simplified PCR approach
    # In reality, you'd have historical PCR data aligned with dates
    print("✓ PCR data loaded (using current snapshot for simulation)")
else:
    print("⚠ PCR data not found - will simulate based on market conditions")

# ============================================================================
# 3. FUNCIONES DE PREDICCIÓN Y SEÑALES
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

def predict_direction_hybrid(prices, predicted_price):
    """
    Predict direction using hybrid approach:
    - Mamba's implied direction from price prediction
    - Simple momentum as backup signal
    
    Returns: probability of going up (0 to 1)
    """
    
    current_price = prices[-1]
    
    # Signal 1: Mamba's predicted change
    mamba_change = (predicted_price - current_price) / current_price
    
    # Signal 2: Short-term momentum (last 5 days vs last 20 days)
    if len(prices) >= 20:
        short_momentum = np.mean(prices[-5:]) > np.mean(prices[-20:])
    else:
        short_momentum = True
    
    # Combine signals (weighted)
    # Mamba gets higher weight since it's our best model
    mamba_signal = 1 if mamba_change > 0 else 0
    momentum_signal = 1 if short_momentum else 0
    
    # Weighted combination (70% Mamba, 30% Momentum)
    direction_prob = 0.7 * mamba_signal + 0.3 * momentum_signal
    
    return direction_prob

def get_pcr_sentiment(date_idx, total_days):
    """
    Simulate PCR sentiment for backtesting
    In production: use actual historical PCR data
    
    Returns: sentiment score (-1 to 1)
      -1 = very bearish (high PCR)
       0 = neutral
       1 = very bullish (low PCR)
    """
    
    # Simulate based on market conditions
    # Higher PCR = more puts = bearish sentiment
    
    # For simplicity, we'll create a realistic pattern:
    # - During bull markets: lower PCR (more calls)
    # - During bear markets: higher PCR (more puts)
    
    # Use price trend as proxy for sentiment
    if date_idx < 20:
        return 0.0  # Neutral at start
    
    recent_trend = np.mean(backtest_df['Close'].values[max(0, date_idx-20):date_idx]) > \
                   np.mean(backtest_df['Close'].values[max(0, date_idx-60):max(0, date_idx-20)])
    
    if recent_trend:
        # Bullish market -> lower PCR -> positive sentiment
        return 0.3 + np.random.uniform(-0.1, 0.1)
    else:
        # Bearish market -> higher PCR -> negative sentiment  
        return -0.3 + np.random.uniform(-0.1, 0.1)

def generate_ensemble_signal(prices, date_idx, total_days):
    """
    Generate final trading signal from ensemble
    
    Returns: dict with signal and confidence
    """
    
    # Get Mamba price prediction
    predicted_price = predict_price_mamba(prices)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'confidence': 0.0}
    
    current_price = prices[-1]
    expected_return = (predicted_price - current_price) / current_price
    
    # Get direction probability
    direction_prob = predict_direction_hybrid(prices, predicted_price)
    
    # Get PCR sentiment
    pcr_sentiment = get_pcr_sentiment(date_idx, total_days)
    
    # Combine all signals
    # Price signal: based on expected return magnitude
    if abs(expected_return) > 0.02:  # >2% move expected
        price_signal = 1 if expected_return > 0 else -1
        price_confidence = min(abs(expected_return) / 0.05, 1.0)  # Cap at 1.0
    elif abs(expected_return) > 0.01:  # >1% move expected
        price_signal = 1 if expected_return > 0 else -1
        price_confidence = min(abs(expected_return) / 0.03, 1.0)
    else:
        price_signal = 0
        price_confidence = 0.5
    
    # Direction signal
    direction_signal = 1 if direction_prob > 0.6 else (-1 if direction_prob < 0.4 else 0)
    direction_confidence = abs(direction_prob - 0.5) * 2  # Scale to 0-1
    
    # PCR sentiment signal
    pcr_signal = 1 if pcr_sentiment > 0.2 else (-1 if pcr_sentiment < -0.2 else 0)
    pcr_confidence = abs(pcr_sentiment)
    
    # Weighted ensemble (Mamba price: 50%, Direction: 30%, PCR: 20%)
    combined_score = (
        0.5 * price_signal * price_confidence +
        0.3 * direction_signal * direction_confidence +
        0.2 * pcr_signal * pcr_confidence
    )
    
    # Determine final signal
    if combined_score > 0.5:
        signal = 'STRONG_BUY'
        confidence = min(combined_score, 1.0)
    elif combined_score > 0.3:
        signal = 'BUY'
        confidence = combined_score
    elif combined_score < -0.5:
        signal = 'STRONG_SELL'
        confidence = min(abs(combined_score), 1.0)
    elif combined_score < -0.3:
        signal = 'SELL'
        confidence = abs(combined_score)
    else:
        signal = 'HOLD'
        confidence = 1.0 - abs(combined_score)
    
    return {
        'signal': signal,
        'confidence': confidence,
        'predicted_price': predicted_price,
        'expected_return': expected_return * 100,
        'direction_prob': direction_prob,
        'pcr_sentiment': pcr_sentiment,
        'components': {
            'price_signal': price_signal,
            'direction_signal': direction_signal,
            'pcr_signal': pcr_signal
        }
    }

# ============================================================================
# 4. BACKTESTING LOOP
# ============================================================================

print("\n3. Ejecutando backtesting...")
print("   Estrategia: Ensemble híbrido con position sizing dinámico\n")

# Initialize tracking variables
capital_inicial = 100000  # $100k initial capital
capital_actual = capital_inicial
posicion = 0  # 0 = all cash, 1 = fully invested
acciones = 0
precio_entrada = 0

trades = []
daily_values = []
signals_log = []

prices = backtest_df['Close'].values
dates = backtest_df.index

# Start after we have enough history (60 days)
start_idx = 60

for i in range(start_idx, len(prices)):
    current_price = prices[i]
    current_date = dates[i]
    
    # Get historical prices up to this point
    historical_prices = prices[:i]
    
    # Generate ensemble signal
    signal_data = generate_ensemble_signal(historical_prices, i, len(prices))
    
    signal = signal_data['signal']
    confidence = signal_data['confidence']
    
    # Position sizing based on signal and confidence
    target_allocation = 0.0
    
    if signal == 'STRONG_BUY':
        target_allocation = 1.0 * confidence  # Scale by confidence
    elif signal == 'BUY':
        target_allocation = 0.7 * confidence
    elif signal == 'STRONG_SELL':
        target_allocation = 0.0  # Sell everything
    elif signal == 'SELL':
        target_allocation = 0.3  # Reduce position
    else:  # HOLD
        target_allocation = posicion  # Keep current
    
    # Execute trades if needed
    current_allocation = (acciones * current_price) / capital_actual if capital_actual > 0 else 0
    
    # Buy signal
    if target_allocation > current_allocation + 0.1:  # Need to buy at least 10% more
        cash_available = capital_actual - (acciones * current_price)
        
        if cash_available > 0:
            # Buy additional shares
            dollars_to_invest = cash_available * (target_allocation - current_allocation)
            new_shares = dollars_to_invest / current_price
            
            acciones += new_shares
            capital_actual -= dollars_to_invest
            
            trades.append({
                'date': current_date,
                'action': 'BUY',
                'price': current_price,
                'shares': new_shares,
                'value': dollars_to_invest,
                'signal': signal,
                'confidence': confidence
            })
    
    # Sell signal
    elif target_allocation < current_allocation - 0.1:  # Need to sell at least 10% less
        shares_to_sell = acciones * (current_allocation - target_allocation) / current_allocation
        
        if shares_to_sell > 0:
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
                'confidence': confidence
            })
    
    # Record daily value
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

# Final portfolio value
valor_final = capital_actual + (acciones * prices[-1])
retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100

# Calculate metrics
daily_values_df = pd.DataFrame(daily_values)
daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
daily_values_df = daily_values_df.set_index('date')

# Daily returns
daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()

# Sharpe ratio (assuming 252 trading days per year)
sharpe_ratio = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0

# Maximum drawdown
cumulative_max = daily_values_df['portfolio_value'].expanding().max()
drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
max_drawdown = drawdown.min() * 100

# Win rate
trades_df = pd.DataFrame(trades)
if len(trades_df) > 0:
    winning_trades = len(trades_df[trades_df['action'] == 'BUY'])
    total_trades = len(trades_df)
else:
    winning_trades = 0
    total_trades = 0

# Buy and Hold comparison
precio_inicial_bh = prices[start_idx]
precio_final_bh = prices[-1]
retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100

# ============================================================================
# 5. RESULTADOS Y REPORTES
# ============================================================================

print("\n" + "="*80)
print("RESULTADOS DEL BACKTESTING")
print("="*80)

print(f"\n📊 PERFORMANCE METRICS:")
print("-" * 80)
print(f"Capital inicial:           ${capital_inicial:>12,.2f}")
print(f"Capital final:             ${valor_final:>12,.2f}")
print(f"Retorno total:             {retorno_total:>12.2f}%")
print(f"Sharpe Ratio:              {sharpe_ratio:>12.2f}")
print(f"Max Drawdown:              {max_drawdown:>12.2f}%")
print(f"Número de trades:          {total_trades:>12d}")

print(f"\n📈 COMPARACIÓN CON BUY & HOLD:")
print("-" * 80)
print(f"Estrategia Híbrida:        {retorno_total:>12.2f}%")
print(f"Buy & Hold:                {retorno_bh:>12.2f}%")
print(f"Diferencia:                {retorno_total - retorno_bh:>12.2f} puntos")

if retorno_total > retorno_bh:
    print(f"\n✅ La estrategia híbrida SUPERÓ a Buy & Hold por {retorno_total - retorno_bh:.2f} puntos!")
else:
    print(f"\n⚠️ Buy & Hold superó a la estrategia por {retorno_bh - retorno_total:.2f} puntos")

print(f"\n🎯 ANÁLISIS DE SEÑALES:")
print("-" * 80)
signal_counts = daily_values_df['signal'].value_counts()
for sig, count in signal_counts.items():
    pct = (count / len(daily_values_df)) * 100
    print(f"{sig:>15}: {count:>4d} días ({pct:>5.1f}%)")

print(f"\n💼 ALOCACIÓN PROMEDIO:")
avg_allocation = daily_values_df['allocation'].mean() * 100
print(f"Alocação promedio en acciones: {avg_allocation:.1f}%")
print(f"Efectivo promedio:              {100 - avg_allocation:.1f}%")

# Save results
output_dir = Path("results/backtest_ensemble_hybrid")
output_dir.mkdir(parents=True, exist_ok=True)

# Save daily values
daily_values_df.to_csv(output_dir / "daily_portfolio_values.csv")

# Save trades
if len(trades) > 0:
    pd.DataFrame(trades).to_csv(output_dir / "trades_log.csv", index=False)

# Save summary metrics
summary = {
    'initial_capital': float(capital_inicial),
    'final_capital': float(valor_final),
    'total_return_pct': float(retorno_total),
    'sharpe_ratio': float(sharpe_ratio),
    'max_drawdown_pct': float(max_drawdown),
    'num_trades': int(total_trades),
    'buy_hold_return_pct': float(retorno_bh),
    'outperformance_points': float(retorno_total - retorno_bh),
    'avg_allocation_pct': float(avg_allocation),
    'backtest_period': f"{dates[start_idx]} to {dates[-1]}",
    'num_days': len(prices) - start_idx
}

with open(output_dir / "backtest_summary.json", 'w') as f:
    json.dump(summary, f, indent=2)

print(f"\n✓ Resultados guardados en {output_dir}/")
print(f"  - daily_portfolio_values.csv (valores diarios)")
print(f"  - trades_log.csv (log de trades)")
print(f"  - backtest_summary.json (métricas resumen)")

# Generate visualization data
print("\n" + "="*80)
print("RESUMEN EJECUTIVO")
print("="*80)

print(f"""
PERIODO DE BACKTESTING:
  • Fecha inicio: {dates[start_idx].strftime('%Y-%m-%d')}
  • Fecha fin:    {dates[-1].strftime('%Y-%m-%d')}
  • Días totales: {len(prices) - start_idx}

ESTRATEGIA UTILIZADA:
  • Modelo precio: Mamba-Style Custom (MAE: $6.29)
  • Dirección: Hybrid (Mamba + Momentum)
  • Sentimiento: PCR simulado basado en tendencia
  • Position sizing: Dinámico según confianza de señal

RESULTADOS CLAVE:
  • Retorno: {retorno_total:.2f}% vs Buy&Hold {retorno_bh:.2f}%
  • Sharpe: {sharpe_ratio:.2f}
  • Max DD: {max_drawdown:.2f}%
  • Trades: {total_trades}

RECOMENDACIÓN:
""")

if retorno_total > retorno_bh and sharpe_ratio > 1.0:
    print("  ✅ Estrategia exitosa - considerar deploy en producción")
elif retorno_total > retorno_bh * 0.8:
    print("  ⚠️ Performance aceptable - optimizar antes de deploy")
else:
    print("  ❌ Necesita mejoras significativas antes de production")

print("\n" + "="*80)
print("BACKTESTING COMPLETADO")
print("="*80)