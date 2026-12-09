"""
╔═══════════════════════════════════════════════════════════════╗
║  FINE-TUNING FINAL DE CHRONOS-2 CON FORMATO CORRECTO        ║
║                                                               ║
║  Convierte DataFrame a tensors/arrays como espera .fit()    ║
╚══════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
from pathlib import Path
import torch
from datetime import datetime
import warnings
warnings.filterwarnings('ignore')

# Configurar rutas
DATA_DIR = Path("data/daily")
MODELS_DIR = Path("models/chronos_finetuned")
RESULTS_DIR = Path("results/fine_tuning_final")
MODELS_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("FINE-TUNING FINAL DE CHRONOS-2 CON DATOS SPY")
print("=" * 70)

# ============================================================================
# 1. VERIFICAR GPU Y MEMORIA
# ============================================================================
print("\n[1/5] Verificando GPU...")

if torch.cuda.is_available():
    gpu_name = torch.cuda.get_device_name(0)
    free_mem = torch.cuda.mem_get_info()[0] / (1024**3)
    print(f"  ✓ GPU: {gpu_name}")
    print(f"  ✓ Memoria libre: {free_mem:.1f} GB")
    
    if free_mem < 1.5:
        print("  ⚠ ADVERTENCIA: Menos de 1.5GB libres")
    
    device = "cuda"
else:
    print("  No hay GPU, usando CPU")
    device = "cpu"

# ============================================================================
# 2. CARGAR Y PREPARAR DATOS DE SPY COMO TENSORES
# ============================================================================
print("\n[2/5] Cargando datos de SPY y convirtiendo a tensors...")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Registros: {len(spy_daily):,}")

# Usar últimos 3 años para fine-tuning
n_train_days = 3 * 252
train_data = spy_daily.tail(n_train_days).copy()

# Convertir a tensor/array como espera Chronos-2 .fit()
# El formato correcto es una lista de arrays o un solo array
print(f"  Datos de entrenamiento: {len(train_data):,} días (~3 años)")

# Opción 1: Como array simple (una sola serie temporal)
train_array = train_data['Close'].values.astype(np.float32)
print(f"  Array shape: {train_array.shape}")
print(f"  Primeros valores: {train_array[:5]}")

# Opción 2: Como lista de un elemento (para múltiples series, pero tenemos una)
train_list = [train_array]
print(f"  Lista con {len(train_list)} serie(s)")

# ============================================================================
# 3. CARGAR CHRONOS-2
# ============================================================================
print("\n[3/5] Cargando Chronos-2...")

from chronos import Chronos2Pipeline

pipeline = Chronos2Pipeline.from_pretrained(
    "amazon/chronos-2",
    device_map=device
)
print(f"  ✓ Chronos-2 cargado en {device.upper()}")

# ============================================================================
# 4. HARZERO-SHOT PREDICTIONS (Baseline antes de fine-tuning)
# ============================================================================
print("\n[4/5] Generando predicciones zero-shot baseline...")

test_data = spy_daily.tail(30).copy()
predictions_zeroshot = []
actual_prices = []

for i in range(min(10, len(test_data) - 5)):
    current_idx = len(train_data) + i
    
    if current_idx >= len(spy_daily):
        break
    
    context_start = max(0, current_idx - 150)
    context_data = spy_daily.iloc[context_start:current_idx]
    
    # Para predict_df necesitamos DataFrame con columnas específicas
    chronos_predict_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),  # Índices simples enteros
        'target': context_data['Close'].values.astype(np.float32)
    })
    
    try:
        pred = pipeline.predict_df(
            chronos_predict_df,
            prediction_length=5,
            quantile_levels=[0.5],
            id_column="item_id",
            timestamp_column="timestamp", 
            target="target"
        )
        
        predicted_price = float(pred['0.5'].iloc[-1])
        actual_price = float(test_data['Close'].iloc[i + 5]) if i + 5 < len(test_data) else None
        
        if actual_price is not None:
            predictions_zeroshot.append(predicted_price)
            actual_prices.append(actual_price)
            
    except Exception as e:
        print(f"    Warning: Error día {i}: {e}")

print(f"  ✓ Predicciones zero-shot: {len(predictions_zeroshot)}")

if predictions_zeroshot and actual_prices:
    mae_zeroshot = np.mean(np.abs(np.array(predictions_zeroshot) - np.array(actual_prices)))
    print(f"  MAE Zero-Shot: ${mae_zeroshot:.2f}")

# ============================================================================
# 5. FINE-TUNING CON FORMATO CORRECTO (ARRAY/LISTA)
# ============================================================================
print("\n[5/5] Iniciando fine-tuning con formato array/lista...")

try:
    start_time = datetime.now()
    
    # Usar la lista de arrays como espera .fit()
    print(f"  Llamando a pipeline.fit() con {len(train_list)} serie(s)...")
    print(f"  Shape del array: {train_array.shape}")
    
    pipeline.fit(
        inputs=train_list,  # ← LISTA DE ARRAYS, no DataFrame
        prediction_length=5,
        finetune_mode="lora",  # LoRA para ahorrar memoria
        learning_rate=1e-4,
        num_steps=500,  # Menos steps para VRAM limitada
        batch_size=2,   # Batch muy pequeño
        output_dir=str(MODELS_DIR / "chronos-2-spy-finetuned-final"),
    )
    
    end_time = datetime.now()
    training_time = (end_time - start_time).total_seconds()
    
    print(f"  ✓ Fine-tuning completado en {training_time:.1f} segundos")
    
except Exception as e:
    print(f"  ✗ Error durante fine-tuning: {e}")
    import traceback
    traceback.print_exc()
    pipeline = None

# ============================================================================
# EVALUAR SI EL FINE-TUNING FUNCIONÓ
# ============================================================================
if pipeline is not None:
    print("\n" + "=" * 70)
    print("EVALUACIÓN DEL MODELO FINE-TUNADO")
    print("=" * 70)
    
    predictions_finetuned = []
    
    for i in range(min(10, len(test_data) - 5)):
        current_idx = len(train_data) + i
        
        if current_idx >= len(spy_daily):
            break
        
        context_start = max(0, current_idx - 150)
        context_data = spy_daily.iloc[context_start:current_idx]
        
        chronos_predict_df = pd.DataFrame({
            'item_id': ['SPY'] * len(context_data),
            'timestamp': range(len(context_data)),
            'target': context_data['Close'].values.astype(np.float32)
        })
        
        try:
            pred = pipeline.predict_df(
                chronos_predict_df,
                prediction_length=5,
                quantile_levels=[0.5],
                id_column="item_id",
                timestamp_column="timestamp", 
                target="target"
            )
            
            predicted_price = float(pred['0.5'].iloc[-1])
            actual_price = float(test_data['Close'].iloc[i + 5]) if i + 5 < len(test_data) else None
            
            if actual_price is not None:
                predictions_finetuned.append(predicted_price)
                
        except Exception as e:
            print(f"    Warning: Error día {i}: {e}")
    
    if predictions_finetuned and actual_prices and len(predictions_finetuned) == len(actual_prices):
        mae_finetuned = np.mean(np.abs(np.array(predictions_finetuned) - np.array(actual_prices)))
        
        print(f"\n📊 Zero-Shot MAE: ${mae_zeroshot:.2f}")
        print(f"📊 Fine-Tuned MAE: ${mae_finetuned:.2f}")
        
        mae_improvement = ((mae_zeroshot - mae_finetuned) / mae_zeroshot) * 100
        
        print(f"\n🎯 Mejora: {mae_improvement:+.2f}%")
        
        if mae_improvement > 5:
            print("✅ ¡El fine-tuning mejoró significativamente!")
        elif mae_improvement > 0:
            print("✓ El fine-tuning mejoró ligeramente")
        else:
            print("⚠️  El fine-tuning no mejoró las predicciones")
        
        # Guardar resultados
        results = {
            'model': 'amazon/chronos-2',
            'device': device,
            'zero_shot_mae': mae_zeroshot if predictions_zeroshot else None,
            'fine_tuned_mae': mae_finetuned,
            'improvement_pct': mae_improvement,
            'training_time_seconds': training_time if 'training_time' in locals() else None,
            'finetune_mode': 'lora',
            'num_steps': 500,
            'batch_size': 2,
            'timestamp': datetime.now().isoformat()
        }
        
        import json
        with open(RESULTS_DIR / "fine_tuning_results_final.json", 'w') as f:
            json.dump(results, f, indent=2)
        
        print(f"\n✓ Resultados guardados en: {RESULTS_DIR}")

print("\n" + "=" * 70)
print("FINE-TUNING COMPLETADO")
print("=" * 70)