"""
╔═══════════════════════════════════════════════════════════════╗
║  FINE-TUNING CORRECTO DE CHRONOS-2                           ║
║                                                               ║
║  Usa el formato de datos correcto para .fit()               ║
║  Basado en la documentación oficial                          ║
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
RESULTS_DIR = Path("results/fine_tuning_correct")
MODELS_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("FINE-TUNING CORRECTO DE CHRONOS-2 CON DATOS SPY")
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
# 2. CARGAR Y PREPARAR DATOS DE SPY
# ============================================================================
print("\n[2/5] Cargando datos de SPY...")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Registros: {len(spy_daily):,}")

# Usar últimos 3 años para fine-tuning
n_train_days = 3 * 252
train_data = spy_daily.tail(n_train_days).copy()

# Preparar datos EN EL FORMATO CORRECTO PARA CHRONOS-2 FIT()
# Según la documentación, necesita columnas específicas
print(f"  Datos de entrenamiento: {len(train_data):,} días (~3 años)")

# Crear DataFrame en formato largo como espera Chronos-2
train_chronos = pd.DataFrame({
    'id': ['SPY'] * len(train_data),  # Columna 'id' no 'item_id'
    'timestamp': train_data.index,     # Índice temporal real
    'target': train_data['Close'].values.astype(np.float32)
})

print(f"  Formato de datos creado: {list(train_chronos.columns)}")
print(f"  Primeras filas:")
print(train_chronos.head(3))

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
    
    # Formato para predict_df (diferente de fit!)
    chronos_predict_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': context_data.index,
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
# 5. FINE-TUNING CON FORMATO CORRECTO
# ============================================================================
print("\n[5/5] Iniciando fine-tuning con formato correcto...")

try:
    start_time = datetime.now()
    
    # Usar el DataFrame en formato correcto que creamos antes
    print(f"  Llamando a pipeline.fit() con {len(train_chronos)} registros...")
    
    pipeline.fit(
        train_chronos,
        id_column="id",              # ← CORREGIDO: 'id' no 'item_id'
        timestamp_column="timestamp", 
        target="target",
        prediction_length=5,
        num_train_epochs=2,          # 2 epochs para mejor aprendizaje
        batch_size=4,                # Batch moderado
        learning_rate=1e-4,
    )
    
    end_time = datetime.now()
    training_time = (end_time - start_time).total_seconds()
    
    print(f"  ✓ Fine-tuning completado en {training_time:.1f} segundos")
    
    # Guardar modelo
    model_save_path = MODELS_DIR / "chronos-2-spy-finetuned-correct"
    pipeline.save_pretrained(str(model_save_path))
    print(f"  ✓ Modelo guardado en: {model_save_path}")
    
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
            'timestamp': context_data.index,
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
            'zero_shot_mae': mae_zeroshot,
            'fine_tuned_mae': mae_finetuned,
            'improvement_pct': mae_improvement,
            'training_time_seconds': training_time if 'training_time' in locals() else None,
            'timestamp': datetime.now().isoformat()
        }
        
        import json
        with open(RESULTS_DIR / "fine_tuning_results_correct.json", 'w') as f:
            json.dump(results, f, indent=2)
        
        print(f"\n✓ Resultados guardados en: {RESULTS_DIR}")

print("\n" + "=" * 70)
print("FINE-TUNING COMPLETADO")
print("=" * 70)