#!/usr/bin/env python3
"""
Evaluate Mamba model on SPY data (CPU mode) - CORRECTED VERSION
Uses Mamba as a time series model, not language model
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
print("MAMBA CPU EVALUATION - SPY PRICE PREDICTION (CORRECTED)")
print("="*80)

# Load SPY data
print("\n1. Loading SPY data...")
data_path = Path("data/daily/spy_daily.parquet")
if not data_path.exists():
    print(f"ERROR: Data file not found at {data_path}")
    exit(1)

df = pd.read_parquet(data_path)
print(f"Loaded {len(df)} records from {df.index.min()} to {df.index.max()}")

# Use recent data for testing (last 2 years)
test_df = df.tail(504)  # ~2 years of daily data
train_df = df[:-100]    # Leave last 100 days for testing

print(f"Training period: {len(train_df)} records")
print(f"Testing period: {len(test_df)} records")

# Prepare prices
prices = test_df['Close'].values
print(f"\nPrice range: ${prices.min():.2f} - ${prices.max():.2f}")

# Create a simple Mamba-like model for time series
class SimpleMambaTimeSeries(nn.Module):
    """Simplified Mamba-style architecture for time series prediction"""
    
    def __init__(self, input_size=1, hidden_size=128, num_layers=3):
        super(SimpleMambaTimeSeries, self).__init__()
        
        # State space model components (simplified)
        self.input_proj = nn.Linear(input_size, hidden_size)
        self.state_transition = nn.Linear(hidden_size, hidden_size)
        self.output_proj = nn.Linear(hidden_size, 1)
        
        # Convolution for local patterns
        self.conv1d = nn.Conv1d(in_channels=hidden_size, out_channels=hidden_size, 
                                kernel_size=4, padding='same')
        
        # Gating mechanism (like Mamba's selective state spaces)
        self.gate = nn.Sequential(
            nn.Linear(hidden_size, hidden_size),
            nn.Sigmoid()
        )
        
    def forward(self, x):
        # x shape: (batch, seq_len, input_size)
        batch_size, seq_len, _ = x.shape
        
        # Project input to hidden dimension
        h = self.input_proj(x)  # (batch, seq_len, hidden_size)
        
        # Apply convolution for local patterns
        h_conv = self.conv1d(h.transpose(1, 2)).transpose(1, 2)
        h = h + h_conv
        
        # State transition with gating
        gate_values = self.gate(h)
        state = self.state_transition(h) * gate_values
        
        # Output projection
        output = self.output_proj(state)
        
        return output[:, -1, :]  # Return last timestep prediction

# Train the model
print("\n2. Training Mamba-style model on SPY data...")

def create_sequences(data, seq_length=60):
    """Create sliding windows of prices"""
    X, y = [], []
    for i in range(len(data) - seq_length):
        X.append(data[i:i+seq_length])
        y.append(data[i+seq_length])
    return np.array(X), np.array(y)

# Normalize data
train_prices = train_df['Close'].values.reshape(-1, 1)
mean = train_prices.mean()
std = train_prices.std()
normalized_train = (train_prices - mean) / std

# Create training sequences
X_train, y_train = create_sequences(normalized_train.flatten(), seq_length=60)
print(f"Training sequences: {len(X_train)}")

# Initialize model
device = torch.device('cpu')
model = SimpleMambaTimeSeries().to(device)
criterion = nn.MSELoss()
optimizer = torch.optim.Adam(model.parameters(), lr=0.001)

print(f"Model parameters: {sum(p.numel() for p in model.parameters()):,}")

# Convert to tensors
X_tensor = torch.FloatTensor(X_train).unsqueeze(-1).to(device)  # Add feature dimension
y_tensor = torch.FloatTensor(y_train).to(device)

# Training loop
num_epochs = 15
batch_size = 64

print("\nTraining...")
for epoch in range(num_epochs):
    model.train()
    total_loss = 0
    num_batches = 0
    
    # Shuffle data
    indices = torch.randperm(len(X_tensor))
    X_shuffled = X_tensor[indices]
    y_shuffled = y_tensor[indices]
    
    for i in range(0, len(X_shuffled), batch_size):
        batch_X = X_shuffled[i:i+batch_size]
        batch_y = y_shuffled[i:i+batch_size]
        
        optimizer.zero_grad()
        predictions = model(batch_X)
        loss = criterion(predictions.squeeze(), batch_y)
        loss.backward()
        
        # Gradient clipping
        torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
        
        optimizer.step()
        
        total_loss += loss.item()
        num_batches += 1
    
    avg_loss = total_loss / num_batches
    
    if (epoch + 1) % 3 == 0:
        print(f"Epoch {epoch+1}/{num_epochs}, Loss: {avg_loss:.6f}")

print("✓ Training complete")

# Evaluate on test data
print("\n3. Evaluating on test data...")

test_prices = test_df['Close'].values
predictions = []
actuals = []
dates = []

model.eval()

for i in range(100, len(test_prices)):
    if i < 60:
        continue
        
    # Get context window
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
print("MAMBA RESULTS (CPU)")
print(f"{'='*80}")
print(f"MAE:              ${mae:.2f}")
print(f"MSE:              {mse:.4f}")
print(f"RMSE:             ${rmse:.2f}")
print(f"MAPE:             {mape:.2f}%")
print(f"Directional Acc:  {directional_accuracy:.1f}%")
print(f"{'='*80}\n")

# Save results
results = {
    'model': 'mamba_timeseries_custom',
    'device': 'cpu',
    'architecture': 'Simple Mamba-style with SSM components',
    'mae': float(mae),
    'mse': float(mse),
    'rmse': float(rmse),
    'mape': float(mape),
    'directional_accuracy': float(directional_accuracy),
    'num_predictions': len(predictions),
    'test_period': f"{dates[0]} to {dates[-1]}" if dates else "N/A",
    'training_epochs': num_epochs,
    'model_parameters': sum(p.numel() for p in model.parameters())
}

output_dir = Path("results/mamba_cpu_evaluation")
output_dir.mkdir(parents=True, exist_ok=True)

with open(output_dir / "mamba_results.json", 'w') as f:
    json.dump(results, f, indent=2)

# Save predictions for comparison
pred_df = pd.DataFrame({
    'date': dates,
    'actual_price': actuals,
    'predicted_price': predictions,
    'error': predictions - actuals,
    'absolute_error': np.abs(predictions - actuals),
    'percentage_error': np.abs((actuals - predictions) / actuals) * 100
})

pred_df.to_csv(output_dir / "mamba_predictions.csv", index=False)

print(f"\n✓ Results saved to {output_dir}/")
print(f"  - mamba_results.json (metrics)")
print(f"  - mamba_predictions.csv (detailed predictions)")

# Save model for potential reuse
torch.save({
    'model_state_dict': model.state_dict(),
    'mean': mean,
    'std': std,
    'architecture': 'SimpleMambaTimeSeries'
}, output_dir / "mamba_model.pth")

print(f"  - mamba_model.pth (trained model)")

print("\n" + "="*80)
print("EVALUATION COMPLETE")
print("="*80)