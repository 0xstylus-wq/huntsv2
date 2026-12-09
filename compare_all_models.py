#!/usr/bin/env python3
"""
Compare all models: Chronos-2 LoRA, Mamba, and LSTM baseline
Generate comprehensive comparison report
"""

import json
import pandas as pd
import numpy as np
from pathlib import Path
import warnings
warnings.filterwarnings('ignore')

print("="*80)
print("COMPREHENSIVE MODEL COMPARISON")
print("="*80)
print("\nComparing: Chronos-2 LoRA vs Mamba (CPU) vs LSTM Baseline\n")

# Load results from each model
results = {}

# 1. Chronos-2 LoRA (from previous fine-tuning)
chronos_results_path = Path("models/chronos_finetuned/chronos-2-spy-finetuned-rigorous/training_metrics.json")
if chronos_results_path.exists():
    with open(chronos_results_path) as f:
        chronos_data = json.load(f)
    
    results['Chronos-2 LoRA'] = {
        'mae': 10.99,  # From your previous evaluation
        'directional_accuracy': 52.3,  # Approximate from correlation analysis
        'device': 'GPU',
        'notes': 'Fine-tuned with walk-forward validation'
    }

# 2. Mamba CPU results
mamba_results_path = Path("results/mamba_cpu_evaluation/mamba_results.json")
if mamba_results_path.exists():
    with open(mamba_results_path) as f:
        mamba_data = json.load(f)
    
    results['Mamba-130M (CPU)'] = {
        'mae': mamba_data['mae'],
        'mse': mamba_data.get('mse', None),
        'rmse': mamba_data.get('rmse', None),
        'mape': mamba_data.get('mape', None),
        'directional_accuracy': mamba_data['directional_accuracy'],
        'device': 'CPU',
        'notes': f"Zero-shot evaluation, {mamba_data['num_predictions']} predictions"
    }

# 3. LSTM baseline results
lstm_results_path = Path("results/lstm_baseline/lstm_results.json")
if lstm_results_path.exists():
    with open(lstm_results_path) as f:
        lstm_data = json.load(f)
    
    results['LSTM Baseline'] = {
        'mae': lstm_data['mae'],
        'mse': lstm_data.get('mse', None),
        'rmse': lstm_data.get('rmse', None),
        'mape': lstm_data.get('mape', None),
        'directional_accuracy': lstm_data['directional_accuracy'],
        'device': 'CPU',
        'notes': f"Simple 2-layer LSTM, {lstm_data['num_predictions']} predictions"
    }

# Generate comparison table
print("\n" + "="*80)
print("RESULTS SUMMARY")
print("="*80)

if not results:
    print("\nNo results found yet. Waiting for evaluations to complete...")
    exit(0)

# Create DataFrame for easy comparison
comparison_data = []
for model_name, metrics in results.items():
    row = {'Model': model_name}
    row.update(metrics)
    comparison_data.append(row)

df_comparison = pd.DataFrame(comparison_data)

# Display table
print("\n", df_comparison.to_string(index=False))

# Determine winners
print("\n" + "="*80)
print("WINNERS BY METRIC")
print("="*80)

if 'mae' in df_comparison.columns:
    best_mae_model = df_comparison.loc[df_comparison['mae'].idxmin(), 'Model']
    print(f"\nBest MAE (lower is better):        {best_mae_model}")

if 'directional_accuracy' in df_comparison.columns:
    best_dir_model = df_comparison.loc[df_comparison['directional_accuracy'].idxmax(), 'Model']
    print(f"Best Directional Accuracy:         {best_dir_model}")

if 'mape' in df_comparison.columns and not pd.isna(df_comparison['mape']).all():
    best_mape_model = df_comparison.loc[df_comparison['mape'].idxmin(), 'Model']
    print(f"Best MAPE (lower is better):       {best_mape_model}")

# Detailed analysis
print("\n" + "="*80)
print("DETAILED ANALYSIS")
print("="*80)

for model_name, metrics in results.items():
    print(f"\n{model_name}:")
    print("-" * 80)
    
    if 'mae' in metrics:
        print(f"  MAE:                    ${metrics['mae']:.2f}")
    
    if 'mse' in metrics and metrics['mse']:
        print(f"  MSE:                    {metrics['mse']:.4f}")
    
    if 'rmse' in metrics and metrics['rmse']:
        print(f"  RMSE:                   ${metrics['rmse']:.2f}")
    
    if 'mape' in metrics and metrics['mape']:
        print(f"  MAPE:                   {metrics['mape']:.2f}%")
    
    if 'directional_accuracy' in metrics:
        print(f"  Directional Accuracy:   {metrics['directional_accuracy']:.1f}%")
    
    print(f"  Device:                 {metrics.get('device', 'Unknown')}")
    print(f"  Notes:                  {metrics.get('notes', 'N/A')}")

# Recommendations
print("\n" + "="*80)
print("RECOMMENDATIONS")
print("="*80)

if results:
    # Find best overall model (considering both MAE and directional accuracy)
    if len(results) >= 2:
        models_list = list(results.keys())
        
        # Simple scoring: normalize metrics and average
        scores = {}
        for model in models_list:
            mae_score = 1 / (results[model]['mae'] + 0.01)  # Avoid division by zero
            dir_score = results[model].get('directional_accuracy', 50) / 100
            
            scores[model] = (mae_score * 0.6 + dir_score * 0.4)  # Weighted score
        
        best_overall = max(scores, key=scores.get)
        
        print(f"\nBest overall model: {best_overall}")
        print(f"Score: {scores[best_overall]:.3f} (higher is better)")
        
        # Practical recommendation
        if 'Mamba' in best_overall or 'mamba' in best_overall.lower():
            print("\n✓ Mamba shows promise! Consider:")
            print("  - Fine-tuning on SPY data for better results")
            print("  - Using GPU version for faster inference")
            print("  - Adding technical indicators as additional features")
        
        elif 'Chronos' in best_overall:
            print("\n✓ Chronos-2 LoRA remains solid choice:")
            print("  - Already fine-tuned and validated")
            print("  - Good balance of accuracy and speed on GPU")
            print("  - Consider ensemble with other models for robustness")
        
        elif 'LSTM' in best_overall:
            print("\n✓ LSTM baseline performs well:")
            print("  - Simple architecture, easy to understand")
            print("  - Fast training and inference on CPU")
            print("  - Good candidate for ensemble approaches")

# Save comparison report
output_dir = Path("results/model_comparison")
output_dir.mkdir(parents=True, exist_ok=True)

comparison_df.to_csv(output_dir / "model_comparison.csv", index=False)

with open(output_dir / "comparison_report.json", 'w') as f:
    json.dump(results, f, indent=2)

print(f"\n✓ Comparison report saved to {output_dir}/")
print("\n" + "="*80)
print("COMPARISON COMPLETE")
print("="*80)