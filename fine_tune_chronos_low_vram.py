"""
╔═══════════════════════════════════════════════════════════════╗
║  FINE-TUNING CON VRAM LIMITADA (1.4GB DISPONIBLES)          ║
║                                                               ║
║  Usa Chronos-2 (120M params) con batch_size reducido        ║
║  para caber en memoria limitada                             ║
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
RESULTS_DIR = Path("results/fine_tuning_low_vram")
MODELS_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("FINE-TUNING CON VRAM LIMITADA - CHRONOS-2 (120M PARAMS)")
print("=" * 70)

# ============================================================================
# 1. VERIFICAR MEMORIA DISPONIBLE
# ============================================================================
print("\n[1/6] Verificando memoria GPU...")

if torch.cuda.is_available():
    gpu_name = torch.cuda.get_device_name(0)
    total_mem = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    free_mem = torch.cuda.mem_get_info()[0] / (1024**3)
    
    print(f"  GPU: {gpu_name}")
    print(f"  Memoria total: {total_mem:.1f} GB")
    print(f"  Memoria libre: {free_mem:.1f} GB")
    
    if free_mem < 1.0:
        print("  ⚠ ADVERTENCIA: Menos de 1GB libre, fine-tuning puede fallar")
    
    device = "cuda"
else:
    print("  No hay GPU disponible")
    device = "cpu"

# ============================================================================
# 2. CARGAR DATOS DE SPY (Subset para VRAM limitada)
# ============================================================================
print("\n[2/6] Cargando datos de SPY...")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Registros totales: {len(spy_daily):,}")

# Usar SOLO 2 años para fine-tuning (menos memoria)
n_train_days = 2 * 252  # ~2 años en vez de 5
train_data = spy_daily.tail(n_train_days).copy()
print(f"  Datos de entrenamiento: {len(train_data):,} días (~2 años)")
print(f"  (Subset reducido para caber en VRAM limitada)")

# ============================================================================
# 3. CARGAR CHRONOS-2 (120M PARAMS - MÁS PEQUEÑO)
# ============================================================================
print("\n[3/6] Cargando Chronos-2 (120M params)...")

from chronos import Chronos2Pipeline

print("  Cargando amazon/chronos-2...")
pipeline = Chronos2Pipeline.from_pretrained(
    "amazon/chronos-2",
    device_map=device,
    torch_dtype=torch.float16  # Usar float16 para ahorrar memoria
)
print(f"  ✓ Chronos-2 cargado en {device.upper()} con float16")

# ============================================================================
# 4. HARZERO-SHOT PREDICTIONS (Baseline)
# ============================================================================
print("\n[4/6] Generando predicciones zero-shot baseline...")

test_data = spy_daily.tail(30).copy()
predictions_zeroshot = []
actual_prices = []

for i in range(min(10, len(test_data) - 5)):
    current_idx = len(train_data) + i
    
    if current_idx >= len(spy_daily):
        break
    
    context_start = max(0, current_idx - 100)  # Contexto más corto
    context_data = spy_daily.iloc[context_start:current_idx]
    
    chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),
        'target': context_data['Close'].values.astype(np.float32)  # float32 para ahorrar memoria
    })
    
    try:
        pred = pipeline.predict_df(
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
            predictions_zeroshot.append(predicted_price)
            actual_prices.append(actual_price)
            
    except Exception as e:
        print(f"    Warning: Error día {i}: {e}")

print(f"  ✓ Predicciones zero-shot: {len(predictions_zeroshot)}")

if predictions_zeroshot and actual_prices:
    mae_zeroshot = np.mean(np.abs(np.array(predictions_zeroshot) - np.array(actual_prices)))
    print(f"  MAE Zero-Shot: ${mae_zeroshot:.2f}")

# ============================================================================
# 5. FINE-TUNING CON PARÁMETROS REDUCIDOS
# ============================================================================
print("\n[5/6] Iniciando fine-tuning con parámetros reducidos...")
print("  Batch size=2, epochs=1, learning_rate=5e-5")

try:
    # Subset aún más pequeño para fine-tuning rápido
    n_finetune = min(300, len(train_data))  # Solo 300 días
    finetune_data = train_data.tail(n_finetune)
    
    print(f"  Usando {n_finetune} días para fine-tuning...")
    
    finetune_chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(finetune_data),
        'timestamp': range(len(finetune_data)),
        'target': finetune_data['Close'].values.astype(np.float32)
    })
    
    start_time = datetime.now()
    
    # Fine-tuning con parámetros MUY conservadores para VRAM limitada
    pipeline.fit(
        finetune_chronos_df,
        id_column="item_id",
        timestamp_column="timestamp", 
        target="target",
        prediction_length=5,
        num_train_epochs=1,      # Solo 1 epoch
        batch_size=2,            # Batch muy pequeño
        learning_rate=5e-5,      # Learning rate bajo
        gradient_accumulation_steps=4,  # Acumular gradientes para simular batch más grande
    )
    
    end_time = datetime.now()
    training_time = (end_time - start_time).total_seconds()
    
    print(f"  ✓ Fine-tuning completado en {training_time:.1f} segundos")
    
    # Guardar modelo
    model_save_path = MODELS_DIR / "chronos-2-spy-finetuned-low-vram"
    pipeline.save_pretrained(str(model_save_path))
    print(f"  ✓ Modelo guardado en: {model_save_path}")
    
except Exception as e:
    print(f"  ✗ Error durante fine-tuning: {e}")
    import traceback
    traceback.print_exc()
    pipeline = None

# ============================================================================
# 6. EVALUAR MODELO FINE-TUNADO
# ============================================================================
print("\n[6/6] Evaluando modelo fine-tunado...")

if pipeline is not None:
    predictions_finetuned = []
    
    for i in range(min(10, len(test_data) - 5)):
        current_idx = len(train_data) + i
        
        if current_idx >= len(spy_daily):
            break
        
        context_start = max(0, current_idx - 100)
        context_data = spy_daily.iloc[context_start:current_idx]
        
        chronos_df = pd.DataFrame({
            'item_id': ['SPY'] * len(context_data),
            'timestamp': range(len(context_data)),
            'target': context_data['Close'].values.astype(np.float32)
        })
        
        try:
            pred = pipeline.predict_df(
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
                predictions_finetuned.append(predicted_price)
                
        except Exception as e:
            print(f"    Warning: Error día {i}: {e}")
    
    print(f"  ✓ Predicciones fine-tuned: {len(predictions_finetuned)}")
    
    if predictions_finetuned and actual_prices and len(predictions_finetuned) == len(actual_prices):
        mae_finetuned = np.mean(np.abs(np.array(predictions_finetuned) - np.array(actual_prices)))
        
        print(f"\n" + "=" * 70)
        print("COMPARACIÓN: ZERO-SHOT vs FINE-TUNED (VRAM LIMITADA)")
        print("=" * 70)
        
        print(f"\n📊 Zero-Shot:")
        print(f"   MAE: ${mae_zeroshot:.2f}")
        
        print(f"\n📊 Fine-Tuned:")  
        print(f"   MAE: ${mae_finetuned:.2f}")
        
        mae_improvement = ((mae_zeroshot - mae_finetuned) / mae_zeroshot) * 100
        
        print(f"\n🎯 Mejora del Fine-Tuning:")
        print(f"   MAE improvement: {mae_improvement:+.2f}%")
        
        if mae_improvement > 5:
            print(f"\n✅ El fine-tuning MEJORÓ significativamente las predicciones!")
        elif mae_improvement > 0:
            print(f"\n✓ El fine-tuning mejoró ligeramente las predicciones")
        else:
            print(f"\n⚠️  El fine-tuning NO mejoró (VRAM limitada puede ser el problema)")
        
        # Guardar resultados
        results = {
            'device': device,
            'model': 'amazon/chronos-2',
            'vram_available_gb': free_mem if 'free_mem' in locals() else None,
            'zero_shot_mae': mae_zeroshot,
            'fine_tuned_mae': mae_finetuned,
            'improvement_pct': mae_improvement,
            'training_time_seconds': training_time if 'training_time' in locals() else None,
            'finetune_days': n_finetune,
            'batch_size': 2,
            'epochs': 1,
            'timestamp': datetime.now().isoformat()
        }
        
        import json
        with open(RESULTS_DIR / "fine_tuning_results_low_vram.json", 'w') as f:
            json.dump(results, f, indent=2)
        
        print(f"\n✓ Resultados guardados en: {RESULTS_DIR}")

else:
    print("  ⚠ Fine-tuning falló, no se puede evaluar")

print("\n" + "=" * 70)
print("FINE-TUNING CON VRAM LIMITADA COMPLETADO")
print("=" * 70)
print(f"\nNOTA: Con solo {free_mem:.1f}GB libres, los resultados son limitados.")
print(f"Para mejores resultados, libera más VRAM o usa un modelo más pequeño.")