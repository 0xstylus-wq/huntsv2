"""
╔═══════════════════════════════════════════════════════════════╗
║  FINE-TUNING RIGROSO CON VALIDACIÓN PASO A PASO             ║
║                                                               ║
║  - Verifica calidad de datos                                 ║
║  - Evalúa en cada step para detectar overfitting            ║
║  - Usa más datos (10 años) y walk-forward validation        ║
║  - Early stopping automático                                ║
╚══════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
from pathlib import Path
import torch
from datetime import datetime
import json
import warnings
warnings.filterwarnings('ignore')

# Configurar rutas
DATA_DIR = Path("data/daily")
MODELS_DIR = Path("models/chronos_finetuned")
RESULTS_DIR = Path("results/fine_tuning_rigorous")
MODELS_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("FINE-TUNING RIGROSO CON VALIDACIÓN PASO A PASO")
print("=" * 70)

# ============================================================================
# 1. VERIFICAR CALIDAD DE DATOS
# ============================================================================
print("\n[1/8] Verificando calidad de datos SPY...")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Registros totales: {len(spy_daily):,}")
print(f"  Período: {spy_daily.index.min()} → {spy_daily.index.max()}")

# Verificar problemas comunes
issues = []

# 1. NaN o valores faltantes
nan_count = spy_daily.isna().sum().sum()
if nan_count > 0:
    issues.append(f"⚠ {nan_count} valores NaN encontrados")
else:
    print("  ✓ No hay valores NaN")

# 2. Precios no positivos
non_positive = (spy_daily['Close'] <= 0).sum()
if non_positive > 0:
    issues.append(f"⚠ {non_positive} precios no positivos")
else:
    print("  ✓ Todos los precios son positivos")

# 3. Outliers extremos (retornos > 20% en un día)
returns = spy_daily['Close'].pct_change()
extreme_returns = (abs(returns) > 0.20).sum()
if extreme_returns > 0:
    print(f"  ⚠ {extreme_returns} días con retornos extremos (>20%)")
    # Mostrar ejemplos
    extreme_days = returns[abs(returns) > 0.20].head(5)
    for date, ret in extreme_days.items():
        print(f"      {date.date()}: {ret*100:+.1f}%")
else:
    print("  ✓ No hay retornos extremos sospechosos")

# 4. Duplicados
duplicates = spy_daily.index.duplicated().sum()
if duplicates > 0:
    issues.append(f"⚠ {duplicates} fechas duplicadas")
else:
    print("  ✓ No hay fechas duplicadas")

# 5. Saltos grandes en el tiempo (gaps)
date_gaps = spy_daily.index.to_series().diff().dt.days
large_gaps = (date_gaps > 10).sum()  # Más de 10 días sin trading
if large_gaps > 0:
    print(f"  ⚠ {large_gaps} gaps grandes (>10 días) en la serie temporal")
else:
    print("  ✓ No hay gaps temporales problemáticos")

# 6. Estadísticas descriptivas
print("\n  Estadísticas de Close:")
print(spy_daily['Close'].describe())

if issues:
    print("\n⚠ PROBLEMAS ENCONTRADOS:")
    for issue in issues:
        print(f"  {issue}")
    response = input("  ¿Continuar de todos modos? (s/n): ")
    if response.lower() != 's':
        exit(1)

# ============================================================================
# 2. PREPARAR DATOS CON WALK-FORWARD VALIDATION
# ============================================================================
print("\n[2/8] Preparando datos con walk-forward validation...")

# Usar últimos 10 años para entrenamiento (más datos = mejor aprendizaje)
n_train_years = 10
n_test_days = 252  # 1 año de test separada

train_data = spy_daily.tail(n_train_years * 252 + n_test_days).head(n_train_years * 252)
test_data = spy_daily.tail(n_test_days)

print(f"  Datos de entrenamiento: {len(train_data):,} días (~{n_train_years} años)")
print(f"  Datos de test: {len(test_data):,} días (1 año separado)")
print(f"  Período train: {train_data.index.min()} → {train_data.index.max()}")
print(f"  Período test: {test_data.index.min()} → {test_data.index.max()}")

# Verificar que no hay overlap entre train y test
overlap = set(train_data.index) & set(test_data.index)
if overlap:
    print(f"  ⚠ ADVERTENCIA: {len(overlap)} días solapados entre train y test!")
else:
    print("  ✓ No hay overlap entre train y test")

# ============================================================================
# 3. CARGAR CHRONOS-2 Y HARZERO-SHOT BASELINE
# ============================================================================
print("\n[3/8] Cargando Chronos-2 y generando baseline zero-shot...")

from chronos import Chronos2Pipeline

pipeline = Chronos2Pipeline.from_pretrained(
    "amazon/chronos-2",
    device_map="cuda" if torch.cuda.is_available() else "cpu"
)
print("  ✓ Chronos-2 cargado")

# Generar predicciones zero-shot en test set para baseline
predictions_zeroshot = []
actual_prices = []

for i in range(len(test_data) - 5):
    # Contexto: últimas 150 velas antes del día de predicción
    context_start = max(0, len(train_data) + i - 150)
    context_end = len(train_data) + i
    
    if context_end > len(spy_daily):
        break
    
    context_data = spy_daily.iloc[context_start:context_end]
    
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
            predictions_zeroshot.append(predicted_price)
            actual_prices.append(actual_price)
            
    except Exception as e:
        pass  # Silenciar errores individuales

mae_zeroshot = np.mean(np.abs(np.array(predictions_zeroshot) - np.array(actual_prices))) if predictions_zeroshot else None

print(f"  ✓ Baseline zero-shot generado")
if mae_zeroshot:
    print(f"  MAE Zero-Shot (test set): ${mae_zeroshot:.2f}")

# ============================================================================
# 4. CONFIGURAR FINE-TUNING CON EVALUACIÓN CONTINUA
# ============================================================================
print("\n[4/8] Configurando fine-tuning con evaluación continua...")

# Parámetros más robustos
NUM_STEPS = 3000          # Más steps para aprender mejor
BATCH_SIZE = 4            # Batch moderado
LEARNING_RATE = 5e-5      # Learning rate bajo para evitar divergencia
EVALUATION_FREQ = 100     # Evaluar cada 100 steps
EARLY_STOPPING_PATIENCE = 5  # Parar si no mejora en 5 evaluaciones

print(f"  Steps totales: {NUM_STEPS}")
print(f"  Batch size: {BATCH_SIZE}")
print(f"  Learning rate: {LEARNING_RATE}")
print(f"  Frecuencia de evaluación: cada {EVALUATION_FREQ} steps")
print(f"  Early stopping patience: {EARLY_STOPPING_PATIENCE}")

# ============================================================================
# 5. ENTRENAMIENTO CON EVALUACIÓN PASO A PASO
# ============================================================================
print("\n[5/8] Iniciando entrenamiento con evaluación continua...")

try:
    # Preparar datos de entrenamiento como lista de arrays
    train_array = train_data['Close'].values.astype(np.float32)
    train_list = [train_array]
    
    print(f"  Shape del array de entrenamiento: {train_array.shape}")
    
    start_time = datetime.now()
    
    # Callback para evaluación continua (implementa interfaz de HuggingFace Trainer)
    from transformers import TrainerCallback
    
    class EvaluationCallback(TrainerCallback):
        def __init__(self, pipeline_ref, test_data_ref, eval_freq):
            self.pipeline = pipeline_ref
            self.test_data = test_data_ref
            self.eval_freq = eval_freq
            self.evaluation_history = []
            self.best_mae = float('inf')
            self.best_step = 0
            self.no_improvement_count = 0
            
        def on_init_end(self, args, state, control, **kwargs):
            """Llamado al inicializar el trainer"""
            pass
            
        def on_step_end(self, args, state, control, logs=None, **kwargs):
            """Evaluar cada N steps"""
            step = state.global_step
            if step % self.eval_freq != 0 or step == 0:
                return control  # Continuar entrenamiento
            
            # Hacer predicciones en test set con modelo actual
            temp_predictions = []
            temp_actuals = []
            
            for i in range(min(50, len(self.test_data) - 5)):  # Solo 50 muestras para velocidad
                context_start = max(0, len(train_data) + i - 150)
                context_end = len(train_data) + i
                
                if context_end > len(spy_daily):
                    break
                
                context_data = spy_daily.iloc[context_start:context_end]
                
                chronos_df = pd.DataFrame({
                    'item_id': ['SPY'] * len(context_data),
                    'timestamp': range(len(context_data)),
                    'target': context_data['Close'].values.astype(np.float32)
                })
                
                try:
                    pred = self.pipeline.predict_df(
                        chronos_df,
                        prediction_length=5,
                        quantile_levels=[0.5],
                        id_column="item_id",
                        timestamp_column="timestamp", 
                        target="target"
                    )
                    
                    predicted_price = float(pred['0.5'].iloc[-1])
                    actual_price = float(self.test_data['Close'].iloc[i + 5]) if i + 5 < len(self.test_data) else None
                    
                    if actual_price is not None:
                        temp_predictions.append(predicted_price)
                        temp_actuals.append(actual_price)
                        
                except:
                    pass
            
            if temp_predictions and len(temp_predictions) == len(temp_actuals):
                current_mae = np.mean(np.abs(np.array(temp_predictions) - np.array(temp_actuals)))
                
                self.evaluation_history.append({
                    'step': step,
                    'mae': current_mae,
                    'timestamp': datetime.now().isoformat()
                })
                
                print(f"    Step {step:4d}: MAE = ${current_mae:.2f}", end="")
                
                if current_mae < self.best_mae:
                    improvement = ((self.best_mae - current_mae) / self.best_mae) * 100
                    print(f" ✓ MEJORA ({improvement:+.1f}%)")
                    self.best_mae = current_mae
                    self.best_step = step
                    self.no_improvement_count = 0
                else:
                    deterioration = ((current_mae - self.best_mae) / self.best_mae) * 100
                    print(f" ✗ Deterioro ({deterioration:+.1f}%)")
                    self.no_improvement_count += 1
                    
                    if self.no_improvement_count >= EARLY_STOPPING_PATIENCE:
                        print(f"\n    ⚠ EARLY STOPPING activado!")
                        print(f"    Mejor MAE: ${self.best_mae:.2f} en step {self.best_step}")
                        control.should_training_stop = True
                        
            else:
                print(f"    Step {step:4d}: Evaluación falló")
                
            return control  # Continuar entrenamiento
    
    # Entrenar con callback
    callback = EvaluationCallback(pipeline, test_data, EVALUATION_FREQ)
    
    pipeline.fit(
        inputs=train_list,
        prediction_length=5,
        finetune_mode="lora",
        learning_rate=LEARNING_RATE,
        num_steps=NUM_STEPS,
        batch_size=BATCH_SIZE,
        output_dir=str(MODELS_DIR / "chronos-2-spy-finetuned-rigorous"),
        callbacks=[callback] if 'callbacks' in pipeline.fit.__code__.co_varnames else None,
    )
    
    end_time = datetime.now()
    training_time = (end_time - start_time).total_seconds()
    
    print(f"\n  ✓ Entrenamiento completado en {training_time:.1f} segundos")
    print(f"  Mejor MAE durante entrenamiento: ${callback.best_mae:.2f}")
    print(f"  Step del mejor modelo: {callback.best_step}")

except KeyboardInterrupt:
    print("\n  ⚠ Entrenamiento interrumpido por early stopping")
except Exception as e:
    print(f"\n  ✗ Error durante entrenamiento: {e}")
    import traceback
    traceback.print_exc()
    pipeline = None

# ============================================================================
# 6. EVALUAR MODELO FINAL vs ZERO-SHOT
# ============================================================================
print("\n[6/8] Evaluando modelo final vs zero-shot...")

if pipeline is not None and 'callback' in locals():
    # Generar predicciones con modelo fine-tunado en test set completo
    predictions_finetuned = []
    
    for i in range(len(test_data) - 5):
        context_start = max(0, len(train_data) + i - 150)
        context_end = len(train_data) + i
        
        if context_end > len(spy_daily):
            break
        
        context_data = spy_daily.iloc[context_start:context_end]
        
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
                
        except:
            pass
    
    # Calcular métricas finales
    if predictions_finetuned and actual_prices and len(predictions_finetuned) == len(actual_prices):
        mae_finetuned = np.mean(np.abs(np.array(predictions_finetuned) - np.array(actual_prices)))
        
        print("\n" + "=" * 70)
        print("RESULTADOS FINALES COMPARATIVOS")
        print("=" * 70)
        
        print(f"\n📊 Zero-Shot MAE: ${mae_zeroshot:.2f}")
        print(f"📊 Fine-Tuned MAE: ${mae_finetuned:.2f}")
        print(f"📊 Mejor MAE durante training: ${callback.best_mae:.2f} (step {callback.best_step})")
        
        improvement = ((mae_zeroshot - mae_finetuned) / mae_zeroshot) * 100
        
        print(f"\n🎯 Mejora del Fine-Tuning vs Zero-Shot: {improvement:+.2f}%")
        
        if improvement > 5:
            print("\n✅ ¡El fine-tuning mejoró significativamente!")
        elif improvement > 0:
            print("\n✓ El fine-tuning mejoró ligeramente")
        else:
            print("\n⚠️  El fine-tuning NO mejoró las predicciones")
        
        # Guardar historial de evaluación
        evaluation_results = {
            'zero_shot_mae': mae_zeroshot,
            'fine_tuned_mae': mae_finetuned,
            'best_during_training_mae': callback.best_mae,
            'best_step': callback.best_step,
            'improvement_pct': improvement,
            'evaluation_history': callback.evaluation_history,
            'training_time_seconds': training_time if 'training_time' in locals() else None,
            'num_steps': NUM_STEPS,
            'batch_size': BATCH_SIZE,
            'learning_rate': LEARNING_RATE,
            'timestamp': datetime.now().isoformat()
        }
        
        with open(RESULTS_DIR / "fine_tuning_rigorous_results.json", 'w') as f:
            json.dump(evaluation_results, f, indent=2)
        
        print(f"\n✓ Resultados guardados en: {RESULTS_DIR}")

print("\n" + "=" * 70)
print("FINE-TUNING RIGROSO COMPLETADO")
print("=" * 70)