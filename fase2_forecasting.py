"""
Fase 2: Forecasting con Chronos-3 y TimesFM
- Cargar velas 1h de SPY
- Hacer forecast con ambos modelos
- Comparar predicciones
- Visualizar resultados
"""

import pandas as pd
import numpy as np
import torch
from pathlib import Path
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from datetime import timedelta
import warnings
warnings.filterwarnings('ignore')

# Configurar rutas
DATA_DIR = Path("data/syncster")
RESULTS_DIR = Path("results/fase2")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("FASE 2: FORECASTING CON CHRONOS-3 Y TIMESFM")
print("=" * 70)

# ============================================================================
# 1. CARGAR DATOS SPY VELAS 1H
# ============================================================================
print("\n[1/5] Cargando datos SPY velas 1h...")

spy_1h = pd.read_parquet(DATA_DIR / "spy_1h.parquet")
print(f"  ✓ Registros: {len(spy_1h):,}")
print(f"  ✓ Rango: {spy_1h.index.min()} → {spy_1h.index.max()}")

# Tomar los últimos N días para el contexto (ej: 500 velas = ~20 días de trading)
CONTEXT_LENGTH = 500
PREDICTION_LENGTH = 48  # 48 horas = 2 días de trading

spy_context = spy_1h.tail(CONTEXT_LENGTH).copy()
print(f"  ✓ Contexto usado: {len(spy_context)} velas ({CONTEXT_LENGTH} horas)")

# ============================================================================
# 2. FORECAST CON CHRONOS-3
# ============================================================================
print("\n[2/5] Cargando y ejecutando Chronos-3...")

try:
    from chronos import Chronos3Pipeline
    
    # Usar el modelo tiny (25M parámetros) - funciona en CPU sin problemas de memoria
    print("  Cargando amazon/chronos-3-tiny (CPU)...")
    pipeline_chronos = Chronos3Pipeline.from_pretrained(
        "amazon/chronos-3-tiny",
        device_map="cpu"
    )
    print("  ✓ Chronos-3-tiny cargado en CPU")
    
    # Preparar datos para Chronos (formato long: item_id, timestamp, target)
    chronos_input = spy_context.reset_index().rename(columns={
        'ts': 'timestamp',
        'index': 'timestamp'
    })
    
    # Agregar columnas requeridas por Chronos-3
    chronos_input['item_id'] = 'SPY'
    chronos_input['target'] = chronos_input['close'].astype(float)  # Renombrar close a target
    
    # Convertir timestamp a formato compatible (evitar object dtype)
    chronos_input['timestamp'] = pd.to_datetime(chronos_input['timestamp']).astype('int64') // 10**9
    
    print(f"  Input shape: {chronos_input.shape}")
    print(f"  Columnas: {list(chronos_input.columns)}")
    
    # Hacer forecast - especificar freq explícitamente (1h = 'h')
    print(f"  Generando forecast de {PREDICTION_LENGTH} pasos...")
    
    pred_chronos = pipeline_chronos.predict_df(
        chronos_input,
        prediction_length=PREDICTION_LENGTH,
        quantile_levels=[0.1, 0.5, 0.9],  # Quantiles para intervalo de confianza
        id_column="item_id",
        timestamp_column="timestamp",
        target="target",
        freq='h'  # Frecuencia horaria explícita
    )
    
    print(f"  ✓ Forecast Chronos-3 generado")
    print(f"  Shape predicción: {pred_chronos.shape}")
    
except Exception as e:
    print(f"  ✗ Error con Chronos-3: {e}")
    import traceback
    traceback.print_exc()
    pred_chronos = None

# ============================================================================
# 3. FORECAST CON TIMESFM
# ============================================================================
print("\n[3/5] Cargando y ejecutando TimesFM...")

try:
    import timesfm
    import os
    
    # Forzar CPU ANTES de importar torch o cargar cualquier modelo
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    
    print("  Cargando google/timesfm-2.5-200m-pytorch (CPU forzado)...")
    
    model = timesfm.TimesFM_2p5_200M_torch.from_pretrained(
        "google/timesfm-2.5-200m-pytorch"
    )
    
    # Compilar el modelo con configuración correcta
    from timesfm import configs
    
    print("  Compilando modelo...")
    forecast_config = configs.ForecastConfig(
        max_context=CONTEXT_LENGTH,
        max_horizon=PREDICTION_LENGTH,
        normalize_inputs=True,
        per_core_batch_size=1
    )
    model.compile(forecast_config)
    print("  ✓ TimesFM cargado y compilado en CPU")
    
    # Preparar input (solo valores de close como array)
    close_values = spy_context['close'].values.reshape(1, -1)
    print(f"  Input shape: {close_values.shape}")
    
    # Hacer forecast - API correcta: forecast(horizon, inputs)
    print(f"  Generando forecast de {PREDICTION_LENGTH} pasos...")
    
    forecast_timesfm = model.forecast(PREDICTION_LENGTH, [close_values[0]])
    
    print(f"  ✓ Forecast TimesFM generado")
    if isinstance(forecast_timesfm, tuple):
        print(f"  Output es tupla con {len(forecast_timesfm)} elementos")
    else:
        print(f"  Shape predicción: {forecast_timesfm.shape}")
    
except Exception as e:
    print(f"  ✗ Error con TimesFM: {e}")
    import traceback
    traceback.print_exc()
    forecast_timesfm = None

# ============================================================================
# 4. COMPARAR Y ANALIZAR RESULTADOS
# ============================================================================
print("\n[4/5] Comparando predicciones...")

results = {}

if pred_chronos is not None:
    # Extraer la mediana (columna '0.5') como predicción puntual
    chronos_median = pred_chronos['0.5'].values
    
    results['chronos'] = {
        'pred': chronos_median,
        'direction': 'bullish' if chronos_median[-1] > spy_context['close'].iloc[-1] else 'bearish',
        'change_pct': ((chronos_median[-1] / spy_context['close'].iloc[-1]) - 1) * 100
    }
    
    print(f"\n  Chronos-3:")
    print(f"    Último precio: ${spy_context['close'].iloc[-1]:.2f}")
    print(f"    Forecast final: ${chronos_median[-1]:.2f}")
    print(f"    Dirección: {results['chronos']['direction'].upper()}")
    print(f"    Cambio esperado: {results['chronos']['change_pct']:+.2f}%")

if forecast_timesfm is not None:
    # TimesFM devuelve tupla (mean, quantiles) o solo array según versión
    print(f"  Debug TimesFM output type: {type(forecast_timesfm)}")
    
    if isinstance(forecast_timesfm, tuple):
        print(f"  Tupla con {len(forecast_timesfm)} elementos")
        for i, elem in enumerate(forecast_timesfm):
            print(f"    [{i}] type={type(elem)}, shape={elem.shape if hasattr(elem, 'shape') else 'N/A'}")
        timesfm_pred = forecast_timesfm[0]  # Tomar el primer elemento (mean)
    else:
        timesfm_pred = forecast_timesfm
    
    # Aplanar si es necesario
    if hasattr(timesfm_pred, 'shape') and len(timesfm_pred.shape) > 1:
        timesfm_pred = timesfm_pred.flatten()
    
    print(f"  Final pred shape: {timesfm_pred.shape}")
    
    results['timesfm'] = {
        'pred': timesfm_pred,
        'direction': 'bullish' if timesfm_pred[-1] > spy_context['close'].iloc[-1] else 'bearish',
        'change_pct': ((timesfm_pred[-1] / spy_context['close'].iloc[-1]) - 1) * 100
    }
    
    print(f"\n  TimesFM:")
    print(f"    Último precio: ${spy_context['close'].iloc[-1]:.2f}")
    print(f"    Forecast final: ${timesfm_pred[-1]:.2f}")
    print(f"    Dirección: {results['timesfm']['direction'].upper()}")
    print(f"    Cambio esperado: {results['timesfm']['change_pct']:+.2f}%")

# ============================================================================
# 5. VISUALIZACIÓN
# ============================================================================
print("\n[5/5] Generando visualizaciones...")

fig, axes = plt.subplots(2, 1, figsize=(14, 10))

# Plot 1: Contexto histórico + últimas velas
axes[0].plot(spy_context.index, spy_context['close'], 
             label='SPY Close (histórico)', linewidth=1.5, color='blue')
axes[0].set_title('SPY - Contexto Histórico (últimas 500 velas 1h)', 
                  fontsize=12, fontweight='bold')
axes[0].set_ylabel('Precio ($)')
axes[0].grid(True, alpha=0.3)
axes[0].legend()

# Plot 2: Forecast comparado
last_time = spy_context.index[-1]
future_times = [last_time + timedelta(hours=i+1) for i in range(PREDICTION_LENGTH)]

if pred_chronos is not None:
    axes[1].plot(future_times, results['chronos']['pred'], 
                 label=f"Chronos-3 ({results['chronos']['direction']})", 
                 linewidth=2, color='green', marker='o', markersize=3)

if forecast_timesfm is not None:
    axes[1].plot(future_times, results['timesfm']['pred'], 
                 label=f"TimesFM ({results['timesfm']['direction']})", 
                 linewidth=2, color='orange', marker='s', markersize=3)

# Línea del último precio conocido
axes[1].axhline(y=spy_context['close'].iloc[-1], color='red', 
                linestyle='--', alpha=0.5, label=f"Último precio: ${spy_context['close'].iloc[-1]:.2f}")

axes[1].set_title('Forecast Comparado (próximas 48 horas)', fontsize=12, fontweight='bold')
axes[1].set_ylabel('Precio ($)')
axes[1].set_xlabel('Tiempo')
axes[1].grid(True, alpha=0.3)
axes[1].legend()

plt.tight_layout()
plot_path = RESULTS_DIR / "forecast_comparison.png"
plt.savefig(plot_path, dpi=150, bbox_inches='tight')
print(f"\n✓ Gráfico guardado en: {plot_path}")
plt.close()

# ============================================================================
# RESUMEN FINAL
# ============================================================================
print("\n" + "=" * 70)
print("RESUMEN FASE 2")
print("=" * 70)

if results:
    print(f"\nModelos ejecutados exitosamente: {list(results.keys())}")
    
    if len(results) == 2:
        # Comparar direcciones
        chronos_dir = results['chronos']['direction']
        timesfm_dir = results['timesfm']['direction']
        
        if chronos_dir == timesfm_dir:
            consensus = chronos_dir.upper()
            print(f"\n🎯 CONSENSO: {consensus}")
            print(f"   Ambos modelos predicen movimiento {'ALCISTA' if consensus == 'BULLISH' else 'BAJISTA'}")
        else:
            print(f"\n⚠️  SIN CONSENSO:")
            print(f"   Chronos-3: {chronos_dir.upper()}")
            print(f"   TimesFM: {timesfm_dir.upper()}")
            print(f"   → Señal MIXTA, esperar confirmación adicional")
    else:
        print("\n⚠️  Solo un modelo ejecutado exitosamente")
else:
    print("\n✗ Ningún modelo pudo ejecutarse")

print(f"\nArchivos generados en: {RESULTS_DIR}/")
for f in RESULTS_DIR.glob("*"):
    if f.is_file():
        size_kb = f.stat().st_size / 1024
        print(f"  - {f.name}: {size_kb:.1f} KB")

print("\n" + "=" * 70)
print("FASE 2 COMPLETADA")
print("=" * 70)