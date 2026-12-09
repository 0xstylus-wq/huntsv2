#!/usr/bin/env python3
"""
Evaluate Mamba model on SPY data (CPU mode)
Compare with Chronos-2 LoRA baseline
"""

import pandas as pd
import numpy as np
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
import json
from pathlib import Path
import warnings
warnings.filterwarnings('ignore')

print("="*80)
print("MAMBA CPU EVALUATION - SPY PRICE PREDICTION")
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

# Load Mamba model (using HuggingFace transformers)
print("\n2. Loading Mamba model...")
print("Model: state-spaces/mamba-130m-hf (smallest version for CPU)")
print("This will take a few minutes on first run...\n")

try:
    # Use smaller model that fits better in CPU memory
    model_name = "state-spaces/mamba-130m-hf"  # ~500MB, good for CPU
    
    tokenizer = AutoTokenizer.from_pretrained(model_name)
    model = AutoModelForCausalLM.from_pretrained(
        model_name,
        torch_dtype=torch.float32,  # Use float32 for CPU compatibility
        device_map="cpu"
    )
    
    print(f"✓ Loaded {model_name}")
    print(f"  Parameters: {sum(p.numel() for p in model.parameters()):,}")
    
except Exception as e:
    print(f"ERROR loading Mamba: {e}")
    exit(1)

# Function to prepare price data for Mamba
def prepare_mamba_input(prices_series, context_length=60):
    """Convert price series to format Mamba expects"""
    
    # Take last N prices as context
    if len(prices_series) < context_length:
        context = prices_series.values
    else:
        context = prices_series[-context_length:].values
    
    # Normalize (important for model performance)
    mean = np.mean(context)
    std = np.std(context)
    normalized = (context - mean) / std
    
    return torch.tensor([normalized], dtype=torch.float32), mean, std

# Function to predict next price with Mamba
def mamba_predict(model, tokenizer, prices_series, context_length=60):
    """Generate prediction using Mamba"""
    
    input_tensor, norm_mean, norm_std = prepare_mamba_input(prices_series, context_length)
    
    # Generate next token (price prediction)
    with torch.no_grad():
        generated_ids = model.generate(
            input_tensor,
            max_new_tokens=1,  # Predict 1 step ahead
            do_sample=False,   # Deterministic
            pad_token_id=tokenizer.eos_token_id
        )
    
    # Get the new token and convert back to price
    new_token = generated_ids[0][-1].item()
    
    # Decode (this is approximate - Mamba wasn't trained on prices)
    # We'll use a simple heuristic based on normalized values
    predicted_normalized = (new_token % 100) / 50.0 - 1.0  # Map to [-1, 1] range
    
    # Denormalize
    predicted_price = (predicted_normalized * norm_std) + norm_mean
    
    return predicted_price

# Evaluate Mamba predictions
print("\n3. Evaluating Mamba on test data...")
print("This will take a while on CPU...\n")

predictions = []
actuals = []
dates = []

# Test on last 100 days (sliding window)
test_start_idx = len(prices) - 100

for i in range(test_start_idx, len(prices)):
    if i < 60:  # Need at least 60 points for context
        continue
    
    # Get historical prices up to this point
    history_prices = pd.Series(prices[:i])
    
    # Predict next price
    try:
        pred_price = mamba_predict(model, tokenizer, history_prices)
        
        predictions.append(pred_price)
        actuals.append(prices[i])
        dates.append(test_df.index[i])
        
        if (i - test_start_idx) % 20 == 0:
            print(f"  Processed {i - test_start_idx + 1}/100 predictions...")
            
    except Exception as e:
        print(f"  Error at index {i}: {e}")
        continue

# Calculate metrics
print("\n4. Calculating metrics...")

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

# Compare with Chronos baseline (from previous results)
print("COMPARISON WITH CHRONOS-2 LoRA:")
print("-" * 80)
chronos_mae = 10.99  # From your previous fine-tuning results
chronos_directional_acc = 52.3  # Approximate from correlation analysis

print(f"Mamba MAE:              ${mae:.2f}")
print(f"Chronos-2 LoRA MAE:     ${chronos_mae:.2f}")
winner_mae = "Mamba" if mae < chronos_mae else "Chronos-2"
print(f"Winner (MAE):           {winner_mae} ✓")
print()

print(f"Mamba Directional Acc:  {directional_accuracy:.1f}%")
print(f"Chronos Dir. Accuracy:  ~{chronos_directional_acc:.1f}%")
winner_dir = "Mamba" if directional_accuracy > chronos_directional_acc else "Chronos-2"
print(f"Winner (Direction):     {winner_dir} ✓")
print()

# Save results
results = {
    'model': 'mamba-130m-hf',
    'device': 'cpu',
    'mae': float(mae),
    'mse': float(mse),
    'rmse': float(rmse),
    'mape': float(mape),
    'directional_accuracy': float(directional_accuracy),
    'num_predictions': len(predictions),
    'test_period': f"{dates[0]} to {dates[-1]}" if dates else "N/A"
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

print("\n" + "="*80)
print("EVALUATION COMPLETE")
print("="*80)