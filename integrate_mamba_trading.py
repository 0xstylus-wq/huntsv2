#!/usr/bin/env python3
"""
Integrate Mamba model into SPY trading system
Replace or ensemble with Chronos-2 LoRA predictions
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
print("INTEGRATING MAMBA INTO TRADING SYSTEM")
print("="*80)

# Load trained Mamba model
class SimpleMambaTimeSeries(nn.Module):
    """Same architecture as training"""
    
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

# Load model and normalization parameters
model_path = Path("results/mamba_cpu_evaluation/mamba_model.pth")
if not model_path.exists():
    print(f"ERROR: Model not found at {model_path}")
    exit(1)

checkpoint = torch.load(model_path, map_location='cpu', weights_only=False)
model = SimpleMambaTimeSeries()
model.load_state_dict(checkpoint['model_state_dict'])
model.eval()

mean = float(checkpoint['mean'])
std = float(checkpoint['std'])

print(f"\n✓ Loaded Mamba model from {model_path}")
print(f"  Normalization: mean={mean:.2f}, std={std:.2f}")

# Function to predict with Mamba
def mamba_predict_price(recent_prices, context_length=60):
    """Predict next price using trained Mamba model"""
    
    if len(recent_prices) < context_length:
        raise ValueError(f"Need at least {context_length} prices, got {len(recent_prices)}")
    
    # Normalize
    normalized = (recent_prices[-context_length:] - mean) / std
    
    # Predict
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
        pred_normalized = model(input_tensor).item()
    
    # Denormalize
    predicted_price = pred_normalized * std + mean
    
    return predicted_price

# Test prediction on recent data
print("\n" + "="*80)
print("TESTING MAMBA PREDICTIONS")
print("="*80)

# Load SPY data
data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

# Get last 100 days for testing
recent_data = df.tail(100)
prices = recent_data['Close'].values

print(f"\nTesting on last {len(recent_data)} days...")
print(f"Price range: ${prices.min():.2f} - ${prices.max():.2f}\n")

# Generate predictions for next 10 days (simulated)
print("Generating predictions for next 10 trading days:\n")

current_prices = prices.copy()
predictions_10day = []

for day in range(10):
    # Predict next price
    pred_price = mamba_predict_price(current_prices)
    predictions_10day.append(pred_price)
    
    # Add to history for next prediction (simulated actual)
    current_prices = np.append(current_prices, pred_price)
    
    print(f"Day {day+1}: ${pred_price:.2f}")

# Compare with last actual price
last_actual = prices[-1]
avg_prediction = np.mean(predictions_10day)
predicted_change = ((avg_prediction - last_actual) / last_actual) * 100

print(f"\n{'='*80}")
print(f"Last actual price:     ${last_actual:.2f}")
print(f"Average 10-day prediction: ${avg_prediction:.2f}")
print(f"Predicted change:      {predicted_change:+.2f}%")
print(f"{'='*80}\n")

# Integration example with trading signal
print("="*80)
print("TRADING SIGNAL INTEGRATION EXAMPLE")
print("="*80)

def generate_trading_signal(recent_prices, pcr_ratio=None):
    """
    Generate trading signal using Mamba prediction + optional PCR
    
    Returns: 'STRONG_BUY', 'BUY', 'HOLD', 'SELL', 'STRONG_SELL'
    """
    
    # Get Mamba prediction
    predicted_price = mamba_predict_price(recent_prices)
    current_price = recent_prices[-1]
    
    # Calculate expected return
    expected_return = (predicted_price - current_price) / current_price
    
    # Base signal from price prediction
    if expected_return > 0.02:  # >2% gain expected
        signal = 'STRONG_BUY'
    elif expected_return > 0.01:  # >1% gain expected
        signal = 'BUY'
    elif expected_return < -0.02:  # <-2% loss expected
        signal = 'STRONG_SELL'
    elif expected_return < -0.01:  # <-1% loss expected
        signal = 'SELL'
    else:
        signal = 'HOLD'
    
    # Adjust with PCR if available
    if pcr_ratio is not None:
        # High PCR (>1.0) = bearish sentiment → reduce buy signals
        # Low PCR (<0.7) = bullish sentiment → enhance buy signals
        
        if pcr_ratio > 1.2 and signal in ['STRONG_BUY', 'BUY']:
            signal = 'HOLD'  # Downgrade due to bearish sentiment
        elif pcr_ratio < 0.8 and signal in ['SELL', 'STRONG_SELL']:
            signal = 'HOLD'  # Don't sell into bullish sentiment
    
    return {
        'signal': signal,
        'predicted_price': predicted_price,
        'current_price': current_price,
        'expected_return': expected_return * 100,
        'pcr_ratio': pcr_ratio
    }

# Test trading signal generation
print("\nTesting trading signal generation:\n")

test_signal = generate_trading_signal(prices, pcr_ratio=0.92)

print(f"Current price:        ${test_signal['current_price']:.2f}")
print(f"Mamba prediction:     ${test_signal['predicted_price']:.2f}")
print(f"Expected return:      {test_signal['expected_return']:+.2f}%")
print(f"PCR ratio:            {test_signal['pcr_ratio']}")
print(f"\n🎯 TRADING SIGNAL:     {test_signal['signal']}")

# Example integration into existing backtest framework
print("\n" + "="*80)
print("INTEGRATION INTO BACKTEST FRAMEWORK")
print("="*80)

print("""
To integrate Mamba into your existing backtest system:

1. Replace Chronos prediction call with:
   
   from integrate_mamba_trading import mamba_predict_price
   
   # In your strategy loop:
   predicted_price = mamba_predict_price(historical_prices[-60:])

2. Or create ensemble predictor:
   
   def ensemble_predict(chronos_pred, mamba_pred, weights=[0.3, 0.7]):
       return weights[0] * chronos_pred + weights[1] * mamba_pred

3. Update position sizing logic:
   
   signal = generate_trading_signal(recent_prices, pcr_ratio)
   
   if signal['signal'] == 'STRONG_BUY':
       allocation = 1.0  # 100% invested
   elif signal['signal'] == 'BUY':
       allocation = 0.7  # 70% invested
   # ... etc

4. Add to requirements.txt:
   
   torch>=2.0.0
   numpy>=1.24.0
   pandas>=2.0.0

5. Model file location:
   
   results/mamba_cpu_evaluation/mamba_model.pth
   
   Copy this to your production models directory.
""")

# Save integration helper functions
integration_code = '''
# Mamba Integration Helper Functions
# Add this to your trading system

import torch
import numpy as np
from pathlib import Path

class MambaPredictor:
    """Wrapper for Mamba model predictions"""
    
    def __init__(self, model_path="results/mamba_cpu_evaluation/mamba_model.pth"):
        # Load model (same code as above)
        self.model = ...  # Load from checkpoint
        self.mean = ...
        self.std = ...
        
    def predict(self, recent_prices, context_length=60):
        """Predict next price"""
        # Implementation from above
        return predicted_price
    
    def generate_signal(self, recent_prices, pcr_ratio=None):
        """Generate trading signal"""
        # Implementation from above
        return signal_dict

# Usage in your strategy:
predictor = MambaPredictor()
prediction = predictor.predict(historical_prices)
signal = predictor.generate_signal(historical_prices, pcr_ratio=0.92)
'''

with open("mamba_integration_helper.py", 'w') as f:
    f.write(integration_code)

print("\n✓ Integration helper saved to mamba_integration_helper.py")
print("\n" + "="*80)
print("INTEGRATION COMPLETE")
print("="*80)