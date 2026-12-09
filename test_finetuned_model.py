"""
Probar el modelo fine-tunado vs zero-shot
"""

import pandas as pd
import numpy as np
from pathlib import Path
import torch

# Cargar ambos modelos
from chronos import Chronos2Pipeline

print("=" * 70)
print("COMPARACIÓN: ZERO-SHOT vs FINE-TUNED")
print("=" * 70)

# Modelo original (zero-shot)
print("\n[1/2] Cargando modelo zero-shot...")
pipeline_zeroshot = Chronos2Pipeline.from_pretrained(
    "amazon/chronos-2",
    device_map="cuda"
)
print("✓ Zero-shot cargado")

# Modelo fine-tunado
print("\n[2/2] Cargando modelo fine-tunado...")
finetuned_path = "models/chronos_finetuned/chronos-2-spy-finetuned-final/finetuned-ckpt"
pipeline_finetuned = Chronos2Pipeline.from_pretrained(
    finetuned_path,
    device_map="cuda"
)
print("✓ Fine-tuned cargado")

# Cargar datos de test
spy_daily = pd.read_parquet("data/daily/spy_daily.parquet")
test_data = spy_daily.tail(50).copy()

print(f"\nDatos de test: {len(test_data)} días")
print(f"Período: {test_data.index.min()} → {test_data.index.max()}")

# Hacer predicciones con ambos modelos
predictions_zeroshot = []
predictions_finetuned = []
actual_prices = []

for i in range(min(20, len(test_data) - 5)):
    current_idx = len(spy_daily) - len(test_data) + i
    
    if current_idx >= len(spy_daily):
        break
    
    context_start = max(0, current_idx - 150)
    context_data = spy_daily.iloc[context_start:current_idx]
    
    chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),
        'target': context_data['Close'].values.astype(np.float32)
    })
    
    try:
        # Zero-shot
        pred_zs = pipeline_zeroshot.predict_df(
            chronos_df,
            prediction_length=5,
            quantile_levels=[0.5],
            id_column="item_id",
            timestamp_column="timestamp", 
            target="target"
        )
        predictions_zeroshot.append(float(pred_zs['0.5'].iloc[-1]))
        
        # Fine-tuned
        pred_ft = pipeline_finetuned.predict_df(
            chronos_df,
            prediction_length=5,
            quantile_levels=[0.5],
            id_column="item_id",
            timestamp_column="timestamp", 
            target="target"
        )
        predictions_finetuned.append(float(pred_ft['0.5'].iloc[-1]))
        
        # Actual
        actual_price = float(test_data['Close'].iloc[i + 5]) if i + 5 < len(test_data) else None
        if actual_price:
            actual_prices.append(actual_price)
            
    except Exception as e:
        print(f"Warning: Error en predicción {i}: {e}")

# Calcular métricas
if predictions_zeroshot and actual_prices and len(predictions_zeroshot) == len(actual_prices):
    mae_zs = np.mean(np.abs(np.array(predictions_zeroshot[:len(actual_prices)]) - np.array(actual_prices)))
    mae_ft = np.mean(np.abs(np.array(predictions_finetuned[:len(actual_prices)]) - np.array(actual_prices)))
    
    print("\n" + "=" * 70)
    print("RESULTADOS COMPARATIVOS")
    print("=" * 70)
    
    print(f"\n📊 Zero-Shot MAE: ${mae_zs:.2f}")
    print(f"📊 Fine-Tuned MAE: ${mae_ft:.2f}")
    
    improvement = ((mae_zs - mae_ft) / mae_zs) * 100
    
    print(f"\n🎯 Mejora del Fine-Tuning: {improvement:+.2f}%")
    
    if improvement > 5:
        print("\n✅ ¡El fine-tuning mejoró significativamente!")
    elif improvement > 0:
        print("\n✓ El fine-tuning mejoró ligeramente")
    else:
        print("\n⚠️  El fine-tuning no mejoró las predicciones")
    
    # Mostrar algunas predicciones específicas
    print(f"\nEjemplo de predicciones (primeros 5):")
    print(f"{'Fecha':<12} {'Actual':>10} {'Zero-Shot':>12} {'Fine-Tuned':>12}")
    print("-" * 50)
    
    for i in range(min(5, len(actual_prices))):
        date = test_data.index[len(test_data) - len(actual_prices) + i]
        actual = actual_prices[i]
        zs = predictions_zeroshot[i]
        ft = predictions_finetuned[i]
        
        print(f"{str(date.date()):<12} ${actual:>9.2f} ${zs:>11.2f} ${ft:>11.2f}")

print("\n" + "=" * 70)
print("COMPARACIÓN COMPLETADA")
print("=" * 70)