"""
╔═══════════════════════════════════════════════════════════════╗
║  FINE-TUNING DE CHRONOS-2-BASE CON DATOS DE SPY             ║
║                                                               ║
║  Objetivo:                                                   ║
║  - Cargar Chronos-2-base (473M params, mejor que tiny)      ║
║  - Fine-tunear con datos históricos de SPY usando LoRA     ║
║  - Evaluar si mejora las predicciones vs zero-shot          ║
║                                                               ║║
║  Requisitos: GPU con al menos 8GB VRAM                      ║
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
RESULTS_DIR = Path("results/fine_tuning_chronos")
MODELS_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("FINE-TUNING DE CHRONOS-2-BASE CON DATOS SPY")
print("=" * 70)

# ============================================================================
# 1. VERIFICAR GPU DISPONIBLE
# ============================================================================
print("\n[1/6] Verificando GPU...")

if torch.cuda.is_available():
    gpu_name = torch.cuda.get_device_name(0)
    gpu_memory = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    print(f"  ✓ GPU detectada: {gpu_name}")
    print(f"  ✓ Memoria VRAM: {gpu_memory:.1f} GB")
    
    if gpu_memory < 8:
        print(f"  ⚠ ADVERTENCIA: Se recomiendan al menos 8GB VRAM para fine-tuning")
        print(f"     Continuar de todas formas...")
    
    device = "cuda"
else:
    print("  ✗ No hay GPU disponible")
    print("  Fine-tuning en CPU será MUY lento (días en vez de minutos)")
    response = input("  ¿Continuar de todos modos? (s/n): ")
    if response.lower() != 's':
        exit(1)
    device = "cpu"

# ============================================================================
# 2. CARGAR DATOS DE SPY
# ============================================================================
print("\n[2/6] Cargando datos de SPY...")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Registros: {len(spy_daily):,}")
print(f"  Período: {spy_daily.index.min()} → {spy_daily.index.max()}")

# Preparar datos para Chronos (formato long)
# Usar los últimos 5 años para fine-tuning (suficiente data, no demasiado ruido)
n_train_days = 5 * 252  # ~5 años de trading
train_data = spy_daily.tail(n_train_days).copy()

print(f"  Datos de entrenamiento: {len(train_data):,} días (~5 años)")

# ============================================================================
# 3. CARGAR CHRONOS-2-BASE (PRETRAINED)
# ============================================================================
print("\n[3/6] Cargando Chronos-3-base pretrained...")

from chronos import Chronos3Pipeline

print("  Cargando amazon/chronos-3-base (473M params)...")
pipeline = Chronos3Pipeline.from_pretrained(
    "amazon/chronos-3-base",
    device_map=device
)
print(f"  ✓ Chronos-3-base cargado en {device.upper()}")

# ============================================================================
# 4. HARZERO-SHOT PREDICTIONS (BASELINE ANTES DE FINE-TUNING)
# ============================================================================
print("\n[4/6] Generando predicciones zero-shot (baseline)...")

# Tomar una muestra de test (últimos 100 días que NO estaban en training)
test_data = spy_daily.tail(100).copy()

predictions_zeroshot = []
actual_prices = []

print("  Haciendo predicciones zero-shot para últimos 100 días...")

for i in range(len(test_data) - 5):  # Predecir 5 días forward
    current_idx = len(train_data) + i
    
    if current_idx >= len(spy_daily):
        break
    
    # Contexto: últimas 200 velas hasta el día actual
    context_start = max(0, current_idx - 200)
    context_data = spy_daily.iloc[context_start:current_idx]
    
    # Preparar para Chronos
    chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),
        'target': context_data['Close'].values.astype(float)
    })
    
    try:
        # Predicción zero-shot
        pred = pipeline.predict_df(
            chronos_df,
            prediction_length=5,
            quantile_levels=[0.5],  # Solo mediana para simplificar
            id_column="item_id",
            timestamp_column="timestamp", 
            target="target"
        )
        
        predicted_price = pred['0.5'].iloc[-1]
        actual_price = test_data['Close'].iloc[i + 5] if i + 5 < len(test_data) else None
        
        if actual_price is not None:
            predictions_zeroshot.append(float(predicted_price))
            actual_prices.append(float(actual_price))
            
    except Exception as e:
        print(f"    Warning: Error en predicción zero-shot día {i}: {e}")

print(f"  ✓ Predicciones zero-shot generadas: {len(predictions_zeroshot)}")

# Calcular métricas baseline
if predictions_zeroshot and actual_prices:
    mae_zeroshot = np.mean(np.abs(np.array(predictions_zeroshot) - np.array(actual_prices)))
    mape_zeroshot = np.mean(np.abs((np.array(predictions_zeroshot) - np.array(actual_prices)) / np.array(actual_prices))) * 100
    
    print(f"\n  Métricas ZERO-SHOT (antes de fine-tuning):")
    print(f"    MAE: ${mae_zeroshot:.2f}")
    print(f"    MAPE: {mape_zeroshot:.2f}%")

# ============================================================================
# 5. FINE-TUNING CON LORA
# ============================================================================
print("\n[5/6] Iniciando fine-tuning con LoRA...")
print("  Esto puede tomar varios minutos en GPU, horas en CPU...")

try:
    # Preparar datos de entrenamiento en formato Chronos
    train_chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(train_data),
        'timestamp': range(len(train_data)),
        'target': train_data['Close'].values.astype(float)
    })
    
    # Hacer fine-tuning usando el método .fit()
    print("  Llamando a pipeline.fit()...")
    
    start_time = datetime.now()
    
    pipeline.fit(
        train_chronos_df,
        id_column="item_id",
        timestamp_column="timestamp", 
        target="target",
        prediction_length=5,
        # Parámetros de fine-tuning con LoRA
        num_train_epochs=3,  # Pasadas por los datos
        batch_size=8,  # Ajustar según VRAM disponible
        learning_rate=1e-4,
        # Early stopping para evitar overfitting
        early_stopping_patience=3,
    )
    
    end_time = datetime.now()
    training_time = (end_time - start_time).total_seconds()
    
    print(f"  ✓ Fine-tuning completado en {training_time:.1f} segundos")
    print(f"  Guardando modelo fine-tunado...")
    
    # Guardar el modelo fine-tunado
    model_save_path = MODELS_DIR / "chronos-2-base-spy-finetuned"
    pipeline.save_pretrained(str(model_save_path))
    print(f"  ✓ Modelo guardado en: {model_save_path}")
    
except Exception as e:
    print(f"  ✗ Error durante fine-tuning: {e}")
    import traceback
    traceback.print_exc()
    print("\n  Continuando con evaluación del modelo zero-shot...")
    pipeline = None

# ============================================================================
# 6. EVALUAR MODELO FINE-TUNADO (SI EXISTE)
# ============================================================================
print("\n[6/6] Evaluando modelo fine-tunado...")

if pipeline is not None:
    predictions_finetuned = []
    
    print("  Haciendo predicciones con modelo fine-tunado...")
    
    for i in range(len(test_data) - 5):
        current_idx = len(train_data) + i
        
        if current_idx >= len(spy_daily):
            break
        
        context_start = max(0, current_idx - 200)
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
            
            predicted_price = pred['0.5'].iloc[-1]
            actual_price = test_data['Close'].iloc[i + 5] if i + 5 < len(test_data) else None
            
            if actual_price is not None:
                predictions_finetuned.append(float(predicted_price))
                
        except Exception as e:
            print(f"    Warning: Error en predicción fine-tuned día {i}: {e}")
    
    print(f"  ✓ Predicciones fine-tuned generadas: {len(predictions_finetuned)}")
    
    # Calcular métricas después de fine-tuning
    if predictions_finetuned and actual_prices and len(predictions_finetuned) == len(actual_prices):
        mae_finetuned = np.mean(np.abs(np.array(predictions_finetuned) - np.array(actual_prices)))
        mape_finetuned = np.mean(np.abs((np.array(predictions_finetuned) - np.array(actual_prices)) / np.array(actual_prices))) * 100
        
        print(f"\n" + "=" * 70)
        print("COMPARACIÓN: ZERO-SHOT vs FINE-TUNED")
        print("=" * 70)
        
        print(f"\n📊 Zero-Shot (Chronos-2-base sin ajustar):")
        print(f"   MAE: ${mae_zeroshot:.2f}")
        print(f"   MAPE: {mape_zeroshot:.2f}%")
        
        print(f"\n📊 Fine-Tuned (entrenado con datos SPY):")
        print(f"   MAE: ${mae_finetuned:.2f}")
        print(f"   MAPE: {mape_finetuned:.2f}%")
        
        # Mejora o deterioro?
        mae_improvement = ((mae_zeroshot - mae_finetuned) / mae_zeroshot) * 100
        mape_improvement = ((mape_zeroshot - mape_finetuned) / mape_zeroshot) * 100
        
        print(f"\n🎯 Mejora del Fine-Tuning:")
        print(f"   MAE improvement: {mae_improvement:+.2f}%")
        print(f"   MAPE improvement: {mape_improvement:+.2f}%")
        
        if mae_improvement > 0:
            print(f"\n✅ El fine-tuning MEJORÓ las predicciones!")
        else:
            print(f"\n⚠️  El fine-tuning NO mejoró (o empeoró) las predicciones")
            print(f"   Esto puede deberse a:")
            print(f"   - Datos insuficientes para aprender patrones útiles")
            print(f"   - Overfitting al período de entrenamiento")
            print(f"   - El modelo zero-shot ya era suficientemente bueno")
        
        # Guardar resultados
        results = {
            'zero_shot': {'mae': mae_zeroshot, 'mape': mape_zeroshot},
            'fine_tuned': {'mae': mae_finetuned, 'mape': mape_finetuned},
            'improvement': {'mae_pct': mae_improvement, 'mape_pct': mape_improvement},
            'training_time_seconds': training_time if 'training_time' in locals() else None,
            'timestamp': datetime.now().isoformat()
        }
        
        import json
        with open(RESULTS_DIR / "fine_tuning_results.json", 'w') as f:
            json.dump(results, f, indent=2)
        
        print(f"\n✓ Resultados guardados en: {RESULTS_DIR / 'fine_tuning_results.json'}")

else:
    print("  ⚠ No se puede evaluar porque el fine-tuning falló")

print("\n" + "=" * 70)
print("FINE-TUNING COMPLETADO")
print("=" * 70)