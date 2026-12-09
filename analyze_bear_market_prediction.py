"""
╔═══════════════════════════════════════════════════════════════╗
║  ANÁLISIS: ¿PREDICEN LORA O PCR LAS CAÍDAS?                 ║
║                                                               ║
║  Identifica períodos de caída significativa y analiza        ║
║  si los modelos pudieron anticiparlas                        ║
╚══════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
from pathlib import Path
from chronos import Chronos2Pipeline
import warnings
warnings.filterwarnings('ignore')

# Configurar rutas
DATA_DIR = Path("data/daily")
RESULTS_DIR = Path("results/bear_market_analysis")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("ANÁLISIS: ¿PREDICEN LORA O PCR LAS CAÍDAS SIGNIFICATIVAS?")
print("=" * 70)

# ============================================================================
# 1. CARGAR MODELOS Y DATOS
# ============================================================================
print("\n[1/6] Cargando modelos y datos...")

lora_path = "models/chronos_finetuned/chronos-2-spy-finetuned-rigorous/finetuned-ckpt"
pipeline_lora = Chronos2Pipeline.from_pretrained(lora_path, device_map="cuda")
print("  ✓ Modelo LoRA cargado")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Datos SPY: {len(spy_daily):,} registros")

# ============================================================================
# 2. IDENTIFICAR PERÍODOS DE CAÍDA SIGNIFICATIVA
# ============================================================================
print("\n[2/6] Identificando períodos de caída significativa...")

"""
Definimos "caída significativa" como:
- Retorno acumulado < -10% en cualquier ventana de 20 días
- O drawdown > 15% desde máximo local
"""

# Calcular retornos acumulados en ventanas móviles de 20 días
window = 20
returns_20d = spy_daily['Close'].pct_change(window)

# Identificar días donde el retorno fue muy negativo (< -10%)
crash_threshold = -0.10  # -10%
crash_days = returns_20d[returns_20d < crash_threshold]

print(f"  Umbral de caída: {crash_threshold*100}% en {window} días")
print(f"  Días identificados como 'caída': {len(crash_days)}")

# Agrupar días consecutivos en períodos de caída
crash_periods = []
in_crash = False
start_idx = None

for idx, ret in returns_20d.items():
    if ret < crash_threshold and not in_crash:
        # Inicio de nuevo período de caída
        in_crash = True
        start_idx = idx
    elif ret >= crash_threshold and in_crash:
        # Fin del período de caída
        in_crash = False
        end_idx = idx
        
        # Guardar período
        period_data = {
            'start': start_idx,
            'end': end_idx,
            'duration_days': (end_idx - start_idx).days,
            'max_drawdown': returns_20d.loc[start_idx:end_idx].min(),
            'avg_return': returns_20d.loc[start_idx:end_idx].mean()
        }
        crash_periods.append(period_data)

print(f"  Períodos de caída identificados: {len(crash_periods)}")

if len(crash_periods) == 0:
    print("  ⚠ No se encontraron períodos de caída significativa en este dataset")
    print("  Usando umbral más bajo (-5%)...")
    
    # Reintentar con umbral más bajo
    crash_threshold = -0.05
    crash_days = returns_20d[returns_20d < crash_threshold]
    print(f"  Nuevos días identificados: {len(crash_days)}")

# ============================================================================
# 3. ANALIZAR PREDICCIONES ANTES Y DURANTE CAÍDAS
# ============================================================================
print("\n[3/6] Analizando predicciones de LoRA y PCR en períodos de caída...")

# Simular PCR también (para comparación)
np.random.seed(42)
returns = spy_daily['Close'].pct_change()
PCR_BASE_MEDIAN = 0.65
PCR_VOLATILITY = 0.25
sentiment_component = -returns.rolling(window=10).mean() * 3
pcr_base = np.random.lognormal(np.log(PCR_BASE_MEDIAN), PCR_VOLATILITY, len(spy_daily))
pcr_with_sentiment = pcr_base + sentiment_component.values
pcr_simulated = np.clip(pcr_with_sentiment, 0.3, 2.5)
pcr_series = pd.Series(pcr_simulated, index=spy_daily.index)
pcr_smoothed = pcr_series.rolling(window=5, min_periods=1).mean()

# Para cada período de caída, analizar predicciones previas
analysis_results = []

for period in crash_periods:
    start_idx = period['start']
    end_idx = period['end']
    
    # Ventana de análisis: 30 días antes del inicio de la caída
    # Convertir a posición entera para evitar problemas con Timestamps
    if isinstance(start_idx, pd.Timestamp):
        start_pos = spy_daily.index.get_loc(start_idx)
    else:
        start_pos = start_idx
    
    analysis_start = max(0, start_pos - 30)
    
    # Generar predicciones LoRA para este período
    lora_predictions_before = []
    pcr_values_before = []
    actual_prices = []
    
    for i in range(analysis_start, start_pos):
        if i >= len(spy_daily) - 5:
            break
            
        context_start = max(0, i - 150)
        context_data = spy_daily.iloc[context_start:i+1]
        
        chronos_df = pd.DataFrame({
            'item_id': ['SPY'] * len(context_data),
            'timestamp': range(len(context_data)),
            'target': context_data['Close'].values.astype(np.float32)
        })
        
        try:
            # Predicción LoRA (5 días forward)
            pred_lora = pipeline_lora.predict_df(
                chronos_df,
                prediction_length=5,
                quantile_levels=[0.5],
                id_column="item_id",
                timestamp_column="timestamp", 
                target="target"
            )
            
            predicted_price = float(pred_lora['0.5'].iloc[-1])
            current_price = float(context_data['Close'].iloc[-1])
            actual_price_5d = float(spy_daily['Close'].iloc[i+5]) if i+5 < len(spy_daily) else None
            
            if actual_price_5d is not None:
                lora_predictions_before.append({
                    'date': context_data.index[-1],
                    'predicted_price': predicted_price,
                    'current_price': current_price,
                    'actual_price': actual_price_5d,
                    'expected_return': (predicted_price / current_price - 1) * 100,
                    'actual_return': (actual_price_5d / current_price - 1) * 100
                })
            
            # PCR value
            pcr_value = float(pcr_smoothed.iloc[i])
            pcr_values_before.append({
                'date': context_data.index[-1],
                'pcr': pcr_value,
                'signal': 'bullish' if pcr_value > 1.0 else ('bearish' if pcr_value < 0.7 else 'neutral')
            })
            
        except Exception as e:
            pass
    
    # Analizar si las predicciones capturaron la caída inminente
    lora_predicted_crash = any(p['expected_return'] < -5 for p in lora_predictions_before[-10:])  # Últimas 10 predicciones antes de la caída
    pcr_predicted_crash = any(p['signal'] == 'bearish' for p in pcr_values_before[-10:])
    
    analysis_results.append({
        'period_start': start_idx,
        'period_end': end_idx,
        'max_drawdown': period['max_drawdown'],
        'lora_predicted_crash': lora_predicted_crash,
        'pcr_predicted_crash': pcr_predicted_crash,
        'n_lora_predictions': len(lora_predictions_before),
        'avg_expected_return_lora': np.mean([p['expected_return'] for p in lora_predictions_before[-10:]]) if lora_predictions_before else None,
        'avg_actual_return': np.mean([p['actual_return'] for p in lora_predictions_before[-10:]]) if lora_predictions_before else None
    })

print(f"  ✓ Análisis completado para {len(analysis_results)} períodos de caída")

# ============================================================================
# 4. RESUMEN DE CAPACIDAD PREDICTIVA
# ============================================================================
print("\n[4/6] Resumiendo capacidad predictiva...")

if analysis_results:
    lora_correct = sum(1 for r in analysis_results if r['lora_predicted_crash'])
    pcr_correct = sum(1 for r in analysis_results if r['pcr_predicted_crash'])
    
    total_periods = len(analysis_results)
    
    print(f"\n📊 Capacidad de Predecir Caídas:")
    print(f"   Total períodos analizados: {total_periods}")
    print(f"   LoRA predijo correctamente: {lora_correct}/{total_periods} ({lora_correct/total_periods*100:.1f}%)")
    print(f"   PCR predijo correctamente: {pcr_correct}/{total_periods} ({pcr_correct/total_periods*100:.1f}%)")
    
    # Calcular métricas adicionales
    avg_expected_lora = np.mean([r['avg_expected_return_lora'] for r in analysis_results if r['avg_expected_return_lora'] is not None])
    avg_actual = np.mean([r['avg_actual_return'] for r in analysis_results if r['avg_actual_return'] is not None])
    
    print(f"\n📊 Retornos Promedio en Períodos de Caída:")
    print(f"   LoRA esperaba (promedio): {avg_expected_lora:+.2f}%")
    print(f"   Real ocurrió (promedio): {avg_actual:+.2f}%")
    
    # Correlación entre lo esperado y lo real
    if all(r['avg_expected_return_lora'] is not None and r['avg_actual_return'] is not None for r in analysis_results):
        expected_list = [r['avg_expected_return_lora'] for r in analysis_results]
        actual_list = [r['avg_actual_return'] for r in analysis_results]
        correlation = np.corrcoef(expected_list, actual_list)[0, 1]
        
        print(f"\n📊 Correlación esperado vs real: {correlation:.3f}")
        
        if correlation < -0.3:
            print("   ✅ CORRELACIÓN NEGATIVA FUERTE: LoRA predice bien las caídas!")
        elif correlation > 0.3:
            print("   ❌ Correlación positiva: LoRA NO predice bien las caídas")
        else:
            print("   ⚠️  Correlación débil: relationship unclear")

# ============================================================================
# 5. ESTRATEGIA BASADA EN PREDICCIÓN DE CAÍDAS
# ============================================================================
print("\n[5/6] Creando estrategia basada en predicción de caídas...")

def crash_aware_strategy(lora_prediction, pcr_value, current_allocation=50):
    """
    Estrategia que va a cash cuando detecta posible caída
    
    Args:
        lora_prediction: dict con 'expected_return' de LoRA
        pcr_value: valor actual del PCR
        current_allocation: allocation actual (%)
    
    Returns:
        nuevo allocation sugerido (%)
    """
    
    expected_return = lora_prediction['expected_return']
    
    # Señales de alerta de caída:
    crash_signals = 0
    
    # 1. LoRA predice retorno muy negativo
    if expected_return < -3:
        crash_signals += 1
    
    # 2. PCR indica miedo excesivo (pero esto es contrarian, así que no cuenta como señal de caída)
    # PCR alto = miedo = oportunidad de compra, NO señal de caída
    
    # 3. Combinación: LoRA negativo + PCR normal/bajo = posible caída genuina
    if expected_return < -2 and pcr_value < 0.8:
        crash_signals += 1
    
    # Decisión basada en señales
    if crash_signals >= 2:
        # Señales fuertes de caída → ir a cash o reducir mucho
        new_allocation = max(10, current_allocation - 40)
        action = "REDUCIR FUERTE (posible caída)"
    elif crash_signals == 1:
        # Una señal → reducir moderadamente  
        new_allocation = max(30, current_allocation - 20)
        action = "Reducir moderado"
    else:
        # Sin señales → mantener o aumentar según retorno esperado
        if expected_return > 2:
            new_allocation = min(90, current_allocation + 20)
            action = "Aumentar (retorno positivo esperado)"
        else:
            new_allocation = current_allocation
            action = "Mantener"
    
    return {'new_allocation': new_allocation, 'action': action, 'crash_signals': crash_signals}

# ============================================================================
# 6. BACKTEST CON ESTRATEGIA CRASH-AWARE
# ============================================================================
print("\n[6/6] Ejecutando backtest con estrategia crash-aware...")

from comparison_env import compute_metrics

class CrashAwareEnv:
    def __init__(self, data, cost_bps=10):
        self.data = data
        self.cost_bps = cost_bps
        self.initial_capital = 10000.0
        
    def run(self, predictions_series, pcr_series):
        """Ejecuta backtest con estrategia crash-aware"""
        
        cash = self.initial_capital
        shares = 0.0
        equity_curve = []
        dates = []
        current_allocation = 50.0  # Empezar con 50%
        
        for i in range(len(self.data)):
            date = self.data.index[i]
            price = self.data['Close'].iloc[i]
            
            # Obtener predicción y PCR para este día
            if i < len(predictions_series):
                lora_pred = predictions_series.iloc[i]
                pcr_val = pcr_series.iloc[i] if i < len(pcr_series) else 0.7
                
                # Aplicar estrategia crash-aware
                result = crash_aware_strategy(lora_pred, pcr_val, current_allocation)
                target_allocation = result['new_allocation']
                
            else:
                target_allocation = 50.0
            
            # Actualizar allocation actual
            current_allocation = target_allocation
            
            # Rebalancear si es necesario
            target_invested_pct = current_allocation / 100.0
            current_equity = cash + shares * price
            target_shares_value = current_equity * target_invested_pct
            current_shares_value = shares * price
            
            diff = target_shares_value - current_shares_value
            threshold = max(current_equity * 0.01, 100)
            
            if abs(diff) > threshold:
                if diff > 0:
                    shares_to_buy = diff / price
                    cost = shares_to_buy * price * (self.cost_bps / 10000)
                    cash -= (shares_to_buy * price + cost)
                    shares += shares_to_buy
                else:
                    shares_to_sell = -diff / price
                    proceeds = shares_to_sell * price
                    cost = proceeds * (self.cost_bps / 10000)
                    cash += (proceeds - cost)
                    shares -= shares_to_sell
            
            equity_curve.append(cash + shares * price)
            dates.append(date)
        
        return pd.Series(equity_curve, index=dates)

# Generar predicciones para todo el período de test
test_period = spy_daily.tail(3 * 252).copy()
train_end_idx = len(spy_daily) - len(test_period)

all_predictions = []
all_pcr_values = []

for i in range(len(test_period)):
    current_idx = train_end_idx + i
    
    if current_idx >= len(spy_daily) - 5:
        break
    
    context_start = max(0, current_idx - 150)
    context_data = spy_daily.iloc[context_start:current_idx]
    
    chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),
        'target': context_data['Close'].values.astype(np.float32)
    })
    
    try:
        pred_lora = pipeline_lora.predict_df(
            chronos_df,
            prediction_length=5,
            quantile_levels=[0.5],
            id_column="item_id",
            timestamp_column="timestamp", 
            target="target"
        )
        
        predicted_price = float(pred_lora['0.5'].iloc[-1])
        current_price = float(context_data['Close'].iloc[-1])
        expected_return = (predicted_price / current_price - 1) * 100
        
        all_predictions.append({'expected_return': expected_return})
        
        pcr_val = float(pcr_smoothed.iloc[current_idx])
        all_pcr_values.append(pcr_val)
        
    except:
        pass

# Ejecutar backtest
env = CrashAwareEnv(test_period, cost_bps=10)
predictions_df = pd.DataFrame(all_predictions)
pcr_df = pd.Series(all_pcr_values, index=test_period.index[:len(all_pcr_values)])

equity_curve_crash_aware = env.run(predictions_df, pcr_df)

# Buy & Hold para comparación
bh_equity = test_period['Close'] / test_period['Close'].iloc[0] * 10000

metrics_crash = compute_metrics(equity_curve_crash_aware, periods_per_year=252)
metrics_bh = compute_metrics(bh_equity, periods_per_year=252)

print("\n" + "=" * 70)
print("RESULTADOS: ESTRATEGIA CRASH-AWARE VS BUY & HOLD")
print("=" * 70)

print(f"\n📊 Estrategia Crash-Aware:")
print(f"   Capital final: ${equity_curve_crash_aware.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_crash['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_crash['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_crash['max_drawdown_pct']:.2f}%")

print(f"\n📈 Buy & Hold (SPY):")
print(f"   Capital final: ${bh_equity.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_bh['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_bh['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_bh['max_drawdown_pct']:.2f}%")

alpha = metrics_crash['total_return_pct'] - metrics_bh['total_return_pct']
dd_improvement = metrics_bh['max_drawdown_pct'] - metrics_crash['max_drawdown_pct']

print(f"\n🎯 Diferencial:")
print(f"   Alpha: {alpha:+.2f}%")
print(f"   Mejora en Drawdown: {dd_improvement:+.2f} puntos porcentuales")

# ============================================================================
# VISUALIZACIÓN Y GUARDADO
# ============================================================================
print("\nGenerando gráficos...")

import matplotlib.pyplot as plt

fig, axes = plt.subplots(2, 2, figsize=(16, 12))

# Plot 1: Equity curves
axes[0,0].plot(equity_curve_crash_aware.index, equity_curve_crash_aware.values, 
               label='Crash-Aware Strategy', linewidth=2, color='blue')
axes[0,0].plot(bh_equity.index, bh_equity.values, 
               label='Buy & Hold', linewidth=2, color='gray', alpha=0.7)
axes[0,0].set_title('Curvas de Equity', fontsize=12, fontweight='bold')
axes[0,0].set_ylabel('Valor ($)')
axes[0,0].legend()
axes[0,0].grid(True, alpha=0.3)

# Plot 2: Drawdown comparativo
roll_max_crash = np.maximum.accumulate(equity_curve_crash_aware.values)
dd_crash = (equity_curve_crash_aware.values - roll_max_crash) / roll_max_crash * 100

roll_max_bh = np.maximum.accumulate(bh_equity.values)
dd_bh = (bh_equity.values - roll_max_bh) / roll_max_bh * 100

axes[0,1].plot(equity_curve_crash_aware.index, dd_crash, 
               label='Crash-Aware', linewidth=1.5, color='blue', alpha=0.7)
axes[0,1].plot(bh_equity.index, dd_bh, 
               label='Buy & Hold', linewidth=1.5, color='gray', alpha=0.7)
axes[0,1].fill_between(equity_curve_crash_aware.index, dd_crash, 0, alpha=0.3, color='blue')
axes[0,1].set_title('Drawdown Comparativo', fontsize=12)
axes[0,1].set_ylabel('%')
axes[0,1].legend()
axes[0,1].grid(True, alpha=0.3)

# Plot 3: Retorno esperado de LoRA a lo largo del tiempo
if all_predictions:
    expected_returns = [p['expected_return'] for p in all_predictions]
    axes[1,0].plot(test_period.index[:len(expected_returns)], expected_returns,
                   linewidth=1.5, color='green', label='Retorno Esperado LoRA')
    axes[1,0].axhline(y=-3, color='red', linestyle='--', alpha=0.5, label='Umbral Caída (-3%)')
    axes[1,0].axhline(y=0, color='black', linestyle='-', alpha=0.3)
    axes[1,0].set_title('Retorno Esperado por LoRA', fontsize=12)
    axes[1,0].set_ylabel('%')
    axes[1,0].legend()
    axes[1,0].grid(True, alpha=0.3)

# Plot 4: PCR a lo largo del tiempo
axes[1,1].plot(pcr_df.index, pcr_df.values,
               linewidth=1.5, color='purple', label='PCR')
axes[1,1].axhline(y=1.0, color='green', linestyle='--', alpha=0.5, label='Bullish (>1.0)')
axes[1,1].axhline(y=0.7, color='red', linestyle='--', alpha=0.5, label='Bearish (<0.7)')
axes[1,1].set_title('Put/Call Ratio', fontsize=12)
axes[1,1].set_ylabel('PCR')
axes[1,1].legend()
axes[1,1].grid(True, alpha=0.3)

plt.tight_layout()
plot_path = RESULTS_DIR / "bear_market_analysis_results.png"
plt.savefig(plot_path, dpi=150, bbox_inches='tight')
print(f"  ✓ Gráfico guardado: {plot_path}")
plt.close()

# Guardar resumen
summary = f"""ANÁLISIS DE PREDICCIÓN DE CAÍDAS CON LORA Y PCR
==================================================

Períodos de caída analizados: {len(analysis_results)}
Umbral de caída: {crash_threshold*100}% en {window} días

CAPACIDAD PREDICTIVA:
- LoRA predijo caídas correctamente: {lora_correct}/{total_periods} ({lora_correct/total_periods*100:.1f}%)
- PCR predijo caídas correctamente: {pcr_correct}/{total_periods} ({pcr_correct/total_periods*100:.1f}%)

RETORNOS EN PERÍODOS DE CAÍDA:
- LoRA esperaba (promedio): {avg_expected_lora:+.2f}%
- Real ocurrió (promedio): {avg_actual:+.2f}%
- Correlación esperado vs real: {correlation:.3f}

RESULTADOS BACKTEST CRASH-AWARE:
- Retorno Total: {metrics_crash['total_return_pct']:+.2f}%
- Sharpe Ratio: {metrics_crash['sharpe']:.3f}
- Max Drawdown: {metrics_crash['max_drawdown_pct']:.2f}%

COMPARACIÓN CON BUY & HOLD:
- Alpha: {alpha:+.2f}%
- Mejora en Drawdown: {dd_improvement:+.2f} puntos porcentuales

CONCLUSIÓN:
{"✅ La estrategia crash-aware mejoró el drawdown significativamente" if dd_improvement > 5 else "⚠️  Mejora limitada en drawdown"}
{"✅ LoRA tiene capacidad predictiva para caídas" if correlation < -0.3 else "❌ LoRA no predice bien las caídas"}
"""

with open(RESULTS_DIR / "bear_market_summary.txt", 'w') as f:
    f.write(summary)

print(f"  ✓ Resumen guardado")

print("\n" + "=" * 70)
print("ANÁLISIS COMPLETADO")
print("=" * 70)