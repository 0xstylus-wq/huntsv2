"""
Cargar y evaluar el mejor modelo del fine-tuning (step 100)
"""

import pandas as pd
import numpy as np
from pathlib import Path
from chronos import Chronos2Pipeline

print("=" * 70)
print("EVALUANDO MEJOR MODELO DEL FINE-TUNING (STEP 100)")
print("=" * 70)

# El mejor modelo está en models/chronos_finetuned/chronos-2-spy-finetuned-rigorous/finetuned-ckpt/
best_model_path = "models/chronos_finetuned/chronos-2-spy-finetuned-rigorous/finetuned-ckpt"

print(f"\nCargando modelo desde: {best_model_path}")
pipeline_best = Chronos2Pipeline.from_pretrained(
    best_model_path,
    device_map="cuda"
)
print("✓ Modelo cargado")

# Cargar datos de test (mismo que usamos antes)
spy_daily = pd.read_parquet("data/daily/spy_daily.parquet")
test_data = spy_daily.tail(252)  # Último año

print(f"\nDatos de test: {len(test_data)} días")
print(f"Período: {test_data.index.min()} → {test_data.index.max()}")

# Hacer predicciones con el mejor modelo
predictions = []
actual_prices = []

for i in range(len(test_data) - 5):
    context_start = max(0, len(spy_daily) - len(test_data) + i - 150)
    context_end = len(spy_daily) - len(test_data) + i
    
    if context_end >= len(spy_daily):
        break
    
    context_data = spy_daily.iloc[context_start:context_end]
    
    chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),
        'target': context_data['Close'].values.astype(np.float32)
    })
    
    try:
        pred = pipeline_best.predict_df(
            chronos_df,
            prediction_length=5,
            quantile_levels=[0.5],
            id_column="item_id",
            timestamp_column="timestamp", 
            target="target"
        )
        
        predicted_price = float(pred['0.5'].iloc[-1])
        actual_price = float(test_data['Close'].iloc[i + 5]) if i + 5 < len(test_data) else None
        
        if actual_price is not None:
            predictions.append(predicted_price)
            actual_prices.append(actual_price)
            
    except Exception as e:
        pass

# Calcular métricas finales
if predictions and actual_prices and len(predictions) == len(actual_prices):
    mae = np.mean(np.abs(np.array(predictions) - np.array(actual_prices)))
    
    print("\n" + "=" * 70)
    print("RESULTADOS FINALES DEL MEJOR MODELO")
    print("=" * 70)
    
    print(f"\n📊 MAE (Mean Absolute Error): ${mae:.2f}")
    print(f"📊 Número de predicciones evaluadas: {len(predictions)}")
    
    # Comparar con zero-shot original
    mae_zeroshot = 658.71  # Del resultado anterior
    
    improvement = ((mae_zeroshot - mae) / mae_zeroshot) * 100
    
    print(f"\n📊 Zero-Shot MAE (referencia): ${mae_zeroshot:.2f}")
    print(f"🎯 Mejora vs Zero-Shot: {improvement:+.2f}%")
    
    if improvement > 5:
        print("\n✅ ¡El fine-tuning mejoró significativamente!")
    elif improvement > 0:
        print("\n✓ El fine-tuning mejoró ligeramente")
    else:
        print("\n⚠️  El fine-tuning no mejoró las predicciones")
    
    # Mostrar algunas predicciones específicas
    print(f"\nEjemplo de predicciones (primeras 10):")
    print(f"{'Fecha':<12} {'Actual':>10} {'Predicción':>12} {'Error':>10}")
    print("-" * 50)
    
    for i in range(min(10, len(actual_prices))):
        date = test_data.index[len(test_data) - len(actual_prices) + i]
        actual = actual_prices[i]
        pred = predictions[i]
        error = abs(pred - actual)
        
        print(f"{str(date.date()):<12} ${actual:>9.2f} ${pred:>11.2f} ${error:>9.2f}")

print("\n" + "=" * 70)
print("EVALUACIÓN COMPLETADA")
print("=" * 70)