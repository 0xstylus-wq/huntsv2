"""
╔═══════════════════════════════════════════════════════════════╗
║  FINE-TUNING DE CHRONOS EN CPU (Versión Alternativa)        ║
║                                                               ║
║  Dado que la GPU está ocupada por Strata,                   ║
║  usaremos Chronos-2 (120M params) en CPU                    ║
║  o Chronos-3-tiny con fine-tuning limitado                 ║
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
RESULTS_DIR = Path("results/fine_tuning_chronos_cpu")
MODELS_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("FINE-TUNING DE CHRONOS EN CPU (GPU OCUPADA)")
print("=" * 70)

# ============================================================================
# 1. VERIFICAR ESTADO DE GPU Y DECIDIR ESTRATEGIA
# ============================================================================
print("\n[1/6] Verificando recursos disponibles...")

if torch.cuda.is_available():
    gpu_name = torch.cuda.get_device_name(0)
    gpu_memory = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    free_memory = gpu_memory - 10.5  # Strata usa ~10.5GB
    
    print(f"  GPU: {gpu_name} ({gpu_memory:.1f} GB total)")
    print(f"  Memoria libre estimada: {free_memory:.1f} GB")
    
    if free_memory < 2:
        print("  ⚠ Insuficiente VRAM para Chronos-3-base")
        print("  Usando Chronos-2 (120M params) o Chronos-3-tiny en CPU")
        device = "cpu"
        model_name = "amazon/chronos-2"  # O chronos-3-tiny si prefieres
    else:
        device = "cuda"
        model_name = "amazon/chronos-3-base"
else:
    print("  No hay GPU, usando CPU")
    device = "cpu"
    model_name = "amazon/chronos-2"

print(f"  Dispositivo: {device.upper()}")
print(f"  Modelo: {model_name}")

# ============================================================================
# 2. CARGAR DATOS DE SPY
# ============================================================================
print("\n[2/6] Cargando datos de SPY...")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Registros: {len(spy_daily):,}")

# Usar últimos 3 años para fine-tuning en CPU (más rápido)
n_train_days = 3 * 252
train_data = spy_daily.tail(n_train_days).copy()
print(f"  Datos de entrenamiento: {len(train_data):,} días (~3 años)")

# ============================================================================
# 3. CARGAR MODELO Y HARZERO-SHOT PREDICTIONS
# ============================================================================
print(f"\n[3/6] Cargando {model_name}...")

from chronos import Chronos2Pipeline, Chronos3Pipeline

if "chronos-2" in model_name:
    pipeline = Chronos2Pipeline.from_pretrained(model_name, device_map=device)
else:
    pipeline = Chronos3Pipeline.from_pretrained(model_name, device_map=device)

print(f"  ✓ Modelo cargado en {device.upper()}")

# Test predictions (baseline zero-shot)
print("\n  Generando predicciones zero-shot baseline...")

test_data = spy_daily.tail(50).copy()
predictions_zeroshot = []
actual_prices = []

for i in range(min(20, len(test_data) - 5)):  # Solo 20 muestras para velocidad
    current_idx = len(train_data) + i
    
    if current_idx >= len(spy_daily):
        break
    
    context_start = max(0, current_idx - 150)  # Contexto más corto para CPU
    context_data = spy_daily.iloc[context_start:current_idx]
    
    chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),
        'target': context_data['Close'].values.astype(float)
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
# 4. FINE-TUNING LIMITADO (Para CPU)
# ============================================================================
print("\n[4/6] Iniciando fine-tuning limitado...")
print("  En CPU esto será lento, usando pocos epochs y datos...")

try:
    # Preparar subset de datos para fine-tuning rápido
    n_finetune = min(500, len(train_data))  # Máximo 500 días
    finetune_data = train_data.tail(n_finetune)
    
    print(f"  Usando {n_finetune} días para fine-tuning...")
    
    finetune_chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(finetune_data),
        'timestamp': range(len(finetune_data)),
        'target': finetune_data['Close'].values.astype(float)
    })
    
    start_time = datetime.now()
    
    # Fine-tuning con parámetros conservadores para CPU
    pipeline.fit(
        finetune_chronos_df,
        id_column="item_id",
        timestamp_column="timestamp", 
        target="target",
        prediction_length=5,
        num_train_epochs=1,  # Solo 1 epoch para no tardar demasiado
        batch_size=4,  # Batch pequeño
        learning_rate=5e-5,  # Learning rate bajo
    )
    
    end_time = datetime.now()
    training_time = (end_time - start_time).total_seconds()
    
    print(f"  ✓ Fine-tuning completado en {training_time:.1f} segundos")
    
    # Guardar modelo
    model_save_path = MODELS_DIR / f"{model_name.replace('/', '-')}-spy-finetuned-cpu"
    pipeline.save_pretrained(str(model_save_path))
    print(f"  ✓ Modelo guardado en: {model_save_path}")
    
except Exception as e:
    print(f"  ✗ Error durante fine-tuning: {e}")
    import traceback
    traceback.print_exc()
    pipeline = None

# ============================================================================
# 5. EVALUAR MODELO FINE-TUNADO
# ============================================================================
print("\n[5/6] Evaluando modelo fine-tunado...")

if pipeline is not None:
    predictions_finetuned = []
    
    for i in range(min(20, len(test_data) - 5)):
        current_idx = len(train_data) + i
        
        if current_idx >= len(spy_daily):
            break
        
        context_start = max(0, current_idx - 150)
        context_data = spy_daily.iloc[context_start:current_idx]
        
        chronos_df = pd.DataFrame({
            'item_id': ['SPY'] * len(context_data),
            'timestamp': range(len(context_data)),
            'target': context_data['Close'].values.astype(float)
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
        print("COMPARACIÓN: ZERO-SHOT vs FINE-TUNED (CPU)")
        print("=" * 70)
        
        print(f"\n📊 Zero-Shot:")
        print(f"   MAE: ${mae_zeroshot:.2f}")
        
        print(f"\n📊 Fine-Tuned:")  
        print(f"   MAE: ${mae_finetuned:.2f}")
        
        mae_improvement = ((mae_zeroshot - mae_finetuned) / mae_zeroshot) * 100
        
        print(f"\n🎯 Mejora del Fine-Tuning:")
        print(f"   MAE improvement: {mae_improvement:+.2f}%")
        
        if mae_improvement > 0:
            print(f"\n✅ El fine-tuning MEJORÓ las predicciones!")
        else:
            print(f"\n⚠️  El fine-tuning NO mejoró significativamente")
            print(f"   Razones posibles:")
            print(f"   - CPU es muy lento para aprender patrones complejos")
            print(f"   - Subset de datos insuficiente (solo {n_finetune} días)")
            print(f"   - Solo 1 epoch no fue suficiente")
            print(f"   - El modelo zero-shot ya era razonablemente bueno")
        
        # Guardar resultados
        results = {
            'device': device,
            'model': model_name,
            'zero_shot_mae': mae_zeroshot,
            'fine_tuned_mae': mae_finetuned,
            'improvement_pct': mae_improvement,
            'training_time_seconds': training_time if 'training_time' in locals() else None,
            'finetune_days': n_finetune,
            'timestamp': datetime.now().isoformat()
        }
        
        import json
        with open(RESULTS_DIR / "fine_tuning_results_cpu.json", 'w') as f:
            json.dump(results, f, indent=2)
        
        print(f"\n✓ Resultados guardados")

else:
    print("  ⚠ Fine-tuning falló, no se puede evaluar")

print("\n" + "=" * 70)
print("FINE-TUNING EN CPU COMPLETADO")
print("=" * 70)
print(f"\nNOTA: Para resultados óptimos, se recomienda:")
print(f"1. Liberar GPU (cerrar Strata u otros procesos)")
print(f"2. Usar Chronos-3-base o large con más VRAM")
print(f"3. Entrenar con más datos y epochs")
print(f"4. Hacer grid search de hiperparámetros")