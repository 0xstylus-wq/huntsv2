#!/usr/bin/env python3
"""
Simple LSTM baseline for comparison with Mamba
This runs quickly on CPU and provides a fair comparison point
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
print("LSTM BASELINE - SPY PRICE PREDICTION (CPU)")
print("="*80)

# Load data
data_path = Path("data/daily/spy_daily.parquet")
df = pd.read_parquet(data_path)

# Use same split as Mamba evaluation
test_df = df.tail(504)  # Last 2 years
train_df = df[:-100]    # Leave last 100 days for testing

print(f"\nData: {len(df)} total records")
print(f"Training: {len(train_df)} records")
print(f"Testing: {len(test_df)} records")

# Prepare sequences
def create_sequences(data, seq_length=60):
    """Create sliding windows of prices"""
    X, y = [], []
    for i in range(len(data) - seq_length):
        X.append(data[i:i+seq_length])
        y.append(data[i+seq_length])
    return np.array(X), np.array(y)

# Normalize data
prices = train_df['Close'].values.reshape(-1, 1)
mean = prices.mean()
std = prices.std()
normalized_prices = (prices - mean) / std

# Create training sequences
X_train, y_train = create_sequences(normalized_prices.flatten(), seq_length=60)
print(f"\nTraining sequences: {len(X_train)}")

# Simple LSTM model
class PriceLSTM(nn.Module):
    def __init__(self, input_size=1, hidden_size=64, num_layers=2):
        super(PriceLSTM, self).__init__()
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, 
                          batch_first=True, dropout=0.2)
        self.fc = nn.Linear(hidden_size, 1)
        
    def forward(self, x):
        # x shape: (batch, seq_len, input_size)
        lstm_out, _ = self.lstm(x)
        # Take last output
        last_output = lstm_out[:, -1, :]
        prediction = self.fc(last_output)
        return prediction

# Train model
print("\nTraining LSTM...")
device = torch.device('cpu')  # Force CPU usage
model = PriceLSTM().to(device)
criterion = nn.MSELoss()
optimizer = torch.optim.Adam(model.parameters(), lr=0.001)

# Convert to tensors and move to device
X_tensor = torch.FloatTensor(X_train).unsqueeze(-1).to(device)  # Add feature dimension
y_tensor = torch.FloatTensor(y_train).to(device)

# Simple training loop (few epochs for speed)
num_epochs = 10
batch_size = 32

for epoch in range(num_epochs):
    total_loss = 0
    num_batches = 0
    
    for i in range(0, len(X_tensor), batch_size):
        batch_X = X_tensor[i:i+batch_size]
        batch_y = y_tensor[i:i+batch_size]
        
        optimizer.zero_grad()
        predictions = model(batch_X)
        loss = criterion(predictions.squeeze(), batch_y)
        loss.backward()
        optimizer.step()
        
        total_loss += loss.item()
        num_batches += 1
    
    avg_loss = total_loss / num_batches
    if (epoch + 1) % 2 == 0:
        print(f"Epoch {epoch+1}/{num_epochs}, Loss: {avg_loss:.6f}")

print("✓ LSTM training complete")

# Evaluate on test data
print("\nEvaluating on test data...")

test_prices = test_df['Close'].values
predictions = []
actuals = []
dates = []

for i in range(100, len(test_prices)):
    # Get context window
    if i < 60:
        continue
        
    context = test_prices[i-60:i]
    normalized_context = (context - mean) / std
    
    # Predict
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized_context]).unsqueeze(-1).to(device)
        pred_normalized = model(input_tensor).item()
        
    # Denormalize
    pred_price = pred_normalized * std + mean
    
    predictions.append(pred_price)
    actuals.append(test_prices[i])
    dates.append(test_df.index[i])

# Calculate metrics
predictions = np.array(predictions)
actuals = np.array(actuals)

mae = np.mean(np.abs(predictions - actuals))
mse = np.mean((predictions - actuals) ** 2)
rmse = np.sqrt(mse)
mape = np.mean(np.abs((actuals - predictions) / actuals)) * 100

# Directional accuracy
pred_direction = np.sign(np.diff(predictions, prepend=predictions[0]))
actual_direction = np.sign(np.diff(actuals, prepend=actuals[0]))
directional_accuracy = np.mean(pred_direction == actual_direction) * 100

print(f"\n{'='*80}")
print("LSTM RESULTS")
print(f"{'='*80}")
print(f"MAE:              ${mae:.2f}")
print(f"MSE:              {mse:.4f}")
print(f"RMSE:             ${rmse:.2f}")
print(f"MAPE:             {mape:.2f}%")
print(f"Directional Acc:  {directional_accuracy:.1f}%")
print(f"{'='*80}\n")

# Save results
results = {
    'model': 'simple_lstm',
    'device': 'cpu',
    'mae': float(mae),
    'mse': float(mse),
    'rmse': float(rmse),
    'mape': float(mape),
    'directional_accuracy': float(directional_accuracy),
    'num_predictions': len(predictions),
    'test_period': f"{dates[0]} to {dates[-1]}" if dates else "N/A"
}

output_dir = Path("results/lstm_baseline")
output_dir.mkdir(parents=True, exist_ok=True)

with open(output_dir / "lstm_results.json", 'w') as f:
    json.dump(results, f, indent=2)

pred_df = pd.DataFrame({
    'date': dates,
    'actual_price': actuals,
    'predicted_price': predictions,
    'error': predictions - actuals,
    'absolute_error': np.abs(predictions - actuals),
    'percentage_error': np.abs((actuals - predictions) / actuals) * 100
})

pred_df.to_csv(output_dir / "lstm_predictions.csv", index=False)

print(f"\n✓ Results saved to {output_dir}/")
print("\n" + "="*80)
print("LSTM BASELINE COMPLETE")
print("="*80)