"""
╔═══════════════════════════════════════════════════════════════╗
║  COMPARACIÓN: LORA FINE-TUNED vs PUT/CALL RATIO             ║
║                                                               ║
║  1. Genera predicciones con ambos modelos                   ║
║  2. Compara precisión (MAE, dirección correcta)             ║
║  3. Usa la mejor señal para allocation dinámico             ║
║     (0%, 10%, 20%, ..., 100% cash o invertido)              ║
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
RESULTS_DIR = Path("results/compare_lora_vs_pcr")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("COMPARACIÓN: LORA FINE-TUNED vs PUT/CALL RATIO")
print("=" * 70)

# ============================================================================
# 1. CARGAR MODELOS Y DATOS
# ============================================================================
print("\n[1/6] Cargando modelos y datos...")

# Modelo LoRA fine-tunado (step 100 - el mejor)
lora_path = "models/chronos_finetuned/chronos-2-spy-finetuned-rigorous/finetuned-ckpt"
print(f"  Cargando modelo LoRA desde: {lora_path}")
pipeline_lora = Chronos2Pipeline.from_pretrained(lora_path, device_map="cuda")
print("  ✓ Modelo LoRA cargado")

# Datos SPY
spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Datos SPY: {len(spy_daily):,} registros")

# ============================================================================
# 2. SIMULAR PUT/CALL RATIO REALISTA (BASADO EN LITERATURA)
# ============================================================================
print("\n[2/6] Simulando Put/Call Ratio histórico...")

"""
Parámetros basados en datos históricos del CBOE:
- Media histórica: ~0.6-0.7 (más calls que puts normalmente)
- Correlación con retornos: cuando mercado cae, PCR sube (miedo)
- Distribución log-normal calibrada
"""

np.random.seed(42)

# Calcular retornos para correlacionar con PCR
returns = spy_daily['Close'].pct_change()

# Parámetros base
PCR_BASE_MEDIAN = 0.65    # Mediana histórica típica
PCR_VOLATILITY = 0.25     # Volatilidad básica

# Generar componente de sentiment basado en retornos
# Cuando el mercado cae, el miedo aumenta (PCR sube)
sentiment_component = -returns.rolling(window=10).mean() * 3  # Inverso de retornos suavizados

# PCR simulado = base + sentiment + ruido
pcr_base = np.random.lognormal(np.log(PCR_BASE_MEDIAN), PCR_VOLATILITY, len(spy_daily))
pcr_with_sentiment = pcr_base + sentiment_component.values

# Asegurar que sea positivo y razonable
pcr_simulated = np.clip(pcr_with_sentiment, 0.3, 2.5)

# Suavizar con media móvil de 5 días
pcr_series = pd.Series(pcr_simulated, index=spy_daily.index)
pcr_smoothed = pcr_series.rolling(window=5, min_periods=1).mean()

print(f"  ✓ PCR simulado generado")
print(f"    Media: {pcr_smoothed.mean():.2f}")
print(f"    Std: {pcr_smoothed.std():.2f}")

# ============================================================================
# 3. GENERAR PREDICCIONES CON AMBOS MODELOS
# ============================================================================
print("\n[3/6] Generando predicciones con ambos modelos...")

# Usar últimos 2 años para comparación (suficiente data, no demasiado lento)
test_period = spy_daily.tail(2 * 252).copy()
train_end_idx = len(spy_daily) - len(test_period)

predictions_lora = []
predictions_pcr_direction = []
actual_prices = []
actual_returns = []
pcr_values = []

print(f"  Período de test: {test_period.index.min()} → {test_period.index.max()}")
print(f"  Generando predicciones...")

for i in range(len(test_period) - 5):
    current_idx = train_end_idx + i
    
    if current_idx >= len(spy_daily):
        break
    
    # Contexto para LoRA: últimas 150 velas
    context_start = max(0, current_idx - 150)
    context_data = spy_daily.iloc[context_start:current_idx]
    
    chronos_df = pd.DataFrame({
        'item_id': ['SPY'] * len(context_data),
        'timestamp': range(len(context_data)),
        'target': context_data['Close'].values.astype(np.float32)
    })
    
    try:
        # Predicción LoRA
        pred_lora = pipeline_lora.predict_df(
            chronos_df,
            prediction_length=5,
            quantile_levels=[0.5],
            id_column="item_id",
            timestamp_column="timestamp", 
            target="target"
        )
        
        predicted_price_lora = float(pred_lora['0.5'].iloc[-1])
        current_price = float(context_data['Close'].iloc[-1])
        actual_price_5d = float(test_period['Close'].iloc[i + 5]) if i + 5 < len(test_period) else None
        
        if actual_price_5d is not None:
            predictions_lora.append(predicted_price_lora)
            actual_prices.append(actual_price_5d)
            actual_returns.append((actual_price_5d / current_price - 1) * 100)
            
            # Dirección predicha por LoRA
            lora_direction = 'bullish' if predicted_price_lora > current_price else 'bearish'
            
        # PCR como señal direccional
        pcr_current = float(pcr_smoothed.iloc[current_idx])
        pcr_values.append(pcr_current)
        
        # Interpretar PCR como señal contrarian:
        # PCR alto (>1.0) = miedo excesivo = bullish (comprar)
        # PCR bajo (<0.7) = codicia excesiva = bearish (vender/cautela)
        if pcr_current > 1.0:
            pcr_direction = 'bullish'
        elif pcr_current < 0.7:
            pcr_direction = 'bearish'
        else:
            pcr_direction = 'neutral'
            
        predictions_pcr_direction.append(pcr_direction)
        
    except Exception as e:
        pass

print(f"  ✓ Predicciones generadas: {len(predictions_lora)}")

# ============================================================================
# 4. COMPARAR PRECISIÓN DE AMBOS MODELOS
# ============================================================================
print("\n[4/6] Comparando precisión de predicciones...")

if predictions_lora and actual_prices and len(predictions_lora) == len(actual_prices):
    # Métricas para LoRA
    mae_lora = np.mean(np.abs(np.array(predictions_lora) - np.array(actual_prices)))
    
    # Dirección correcta para LoRA
    lora_correct = sum(1 for i in range(len(predictions_lora)) 
                       if (predictions_lora[i] > actual_prices[i-1] if i > 0 else True) == 
                          (actual_returns[i] > 0))
    lora_accuracy = (lora_correct / len(actual_returns)) * 100
    
    print(f"\n📊 Modelo LoRA Fine-Tuned:")
    print(f"   MAE: ${mae_lora:.2f}")
    print(f"   Accuracy direccional: {lora_accuracy:.1f}%")
    
    # Métricas para PCR (solo dirección, no precio)
    pcr_correct = sum(1 for i in range(len(predictions_pcr_direction))
                      if predictions_pcr_direction[i] == 'bullish' and actual_returns[i] > 0 or
                         predictions_pcr_direction[i] == 'bearish' and actual_returns[i] < 0)
    pcr_accuracy = (pcr_correct / len(actual_returns)) * 100
    
    print(f"\n📊 Put/Call Ratio (señal contrarian):")
    print(f"   Accuracy direccional: {pcr_accuracy:.1f}%")
    
    # Comparación directa
    print(f"\n🎯 COMPARACIÓN DIRECTA:")
    if lora_accuracy > pcr_accuracy:
        winner = "LORA"
        improvement = ((lora_accuracy - pcr_accuracy) / pcr_accuracy) * 100 if pcr_accuracy > 0 else float('inf')
        print(f"   ✅ LoRA gana con {improvement:+.1f}% más precisión")
    elif pcr_accuracy > lora_accuracy:
        winner = "PCR"
        improvement = ((pcr_accuracy - lora_accuracy) / lora_accuracy) * 100 if lora_accuracy > 0 else float('inf')
        print(f"   ✅ PCR gana con {improvement:+.1f}% más precisión")
    else:
        winner = "EMPATE"
        print(f"   🤝 Empate técnico")
        
else:
    print("  ✗ No se pudieron generar suficientes predicciones para comparar")
    exit(1)

# ============================================================================
# 5. ESTRATEGIA DE ALLOCATION DINÁMICO BASADO EN MEJOR SEÑAL
# ============================================================================
print("\n[5/6] Creando estrategia de allocation dinámico...")

def dynamic_allocation_strategy(prediction_signal, confidence='medium'):
    """
    Convierte señal direccional en allocation porcentual:
    
    - Bullish fuerte → 90-100% invertido
    - Bullish moderado → 70-80% invertido  
    - Neutral → 50% invertido, 50% cash
    - Bearish moderado → 20-30% invertido
    - Bearish fuerte → 0-10% invertido
    
    Args:
        prediction_signal: 'bullish', 'bearish', o 'neutral'
        confidence: 'high', 'medium', 'low'
    
    Returns:
        dict con allocation percentages
    """
    
    if prediction_signal == 'bullish':
        if confidence == 'high':
            return {'invested': 90, 'cash': 10}
        elif confidence == 'medium':
            return {'invested': 75, 'cash': 25}
        else:  # low confidence
            return {'invested': 60, 'cash': 40}
            
    elif prediction_signal == 'bearish':
        if confidence == 'high':
            return {'invested': 10, 'cash': 90}
        elif confidence == 'medium':
            return {'invested': 25, 'cash': 75}
        else:  # low confidence
            return {'invested': 40, 'cash': 60}
            
    else:  # neutral
        return {'invested': 50, 'cash': 50}

# ============================================================================
# 6. BACKTEST CON ALLOCATION DINÁMICO
# ============================================================================
print("\n[6/6] Ejecutando backtest con allocation dinámico...")

from comparison_env import ComparisonEnv, LONG, CASH, compute_metrics

# Crear entorno personalizado que soporte allocation parcial
class DynamicAllocationEnv:
    def __init__(self, data, cost_bps=10):
        self.data = data
        self.cost_bps = cost_bps
        self.initial_capital = 10000.0
        
    def run(self, signals_series):
        """Ejecuta backtest con señales de allocation dinámico"""
        
        cash = self.initial_capital
        shares = 0.0
        equity_curve = []
        dates = []
        
        for i in range(len(self.data)):
            date = self.data.index[i]
            price = self.data['Close'].iloc[i]
            
            # Obtener señal para este día
            if i < len(signals_series):
                signal = signals_series.iloc[i]
            else:
                signal = 'neutral'
            
            # Determinar allocation basado en señal
            allocation = dynamic_allocation_strategy(signal)
            target_invested_pct = allocation['invested'] / 100.0
            
            # Calcular valor actual de la cartera
            current_equity = cash + shares * price
            
            # Rebalancear si es necesario
            target_shares_value = current_equity * target_invested_pct
            current_shares_value = shares * price
            
            diff = target_shares_value - current_shares_value
            
            if abs(diff) > 100:  # Threshold para rebalanceo (evitar trades pequeños)
                if diff > 0:  # Comprar más
                    shares_to_buy = diff / price
                    cost = shares_to_buy * price * (self.cost_bps / 10000)
                    cash -= (shares_to_buy * price + cost)
                    shares += shares_to_buy
                else:  # Vender
                    shares_to_sell = -diff / price
                    proceeds = shares_to_sell * price
                    cost = proceeds * (self.cost_bps / 10000)
                    cash += (proceeds - cost)
                    shares -= shares_to_sell
            
            equity_curve.append(cash + shares * price)
            dates.append(date)
        
        return pd.Series(equity_curve, index=dates)

# Generar señales usando la mejor modelo (LoRA o PCR según comparación)
if winner == "LORA":
    print("  Usando LoRA como señal principal...")
    
    # Convertir predicciones de precio a señales direcionales
    signals = []
    for i in range(len(predictions_lora)):
        if i == 0:
            continue
            
        prev_price = actual_prices[i-1] if i > 0 else spy_daily['Close'].iloc[train_end_idx + i - 1]
        curr_pred = predictions_lora[i]
        
        # Calcular retorno esperado
        expected_return = (curr_pred / prev_price - 1) * 100
        
        # Determinar señal y confianza
        if expected_return > 2.0:  # Más del 2% esperado
            signal = 'bullish'
            confidence = 'high'
        elif expected_return > 0.5:
            signal = 'bullish' 
            confidence = 'medium'
        elif expected_return < -2.0:
            signal = 'bearish'
            confidence = 'high'
        elif expected_return < -0.5:
            signal = 'bearish'
            confidence = 'medium'
        else:
            signal = 'neutral'
            confidence = 'low'
            
        signals.append(signal)
        
elif winner == "PCR":
    print("  Usando PCR como señal principal...")
    signals = predictions_pcr_direction
    
else:
    print("  Empate, usando ensemble (combinar ambas señales)...")
    # Combinar: si ambas coinciden, usar esa; si no, neutral
    signals = []
    for i in range(len(predictions_lora)):
        lora_sig = 'bullish' if predictions_lora[i] > actual_prices[i-1] else 'bearish'
        pcr_sig = predictions_pcr_direction[i]
        
        if lora_sig == pcr_sig:
            signals.append(lora_sig)
        else:
            signals.append('neutral')

# Ejecutar backtest
env = DynamicAllocationEnv(test_period, cost_bps=10)
signals_series = pd.Series(signals, index=test_period.index[:len(signals)])
equity_curve_dynamic = env.run(signals_series)

# Buy & Hold para comparación
bh_equity = test_period['Close'] / test_period['Close'].iloc[0] * 10000

# Calcular métricas
metrics_dynamic = compute_metrics(equity_curve_dynamic, periods_per_year=252)
metrics_bh = compute_metrics(bh_equity, periods_per_year=252)

print("\n" + "=" * 70)
print("RESULTADOS FINALES: ALLOCATION DINÁMICO VS BUY & HOLD")
print("=" * 70)

print(f"\n📊 Estrategia Allocation Dinámico ({winner}):")
print(f"   Capital inicial: $10,000")
print(f"   Capital final: ${equity_curve_dynamic.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_dynamic['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_dynamic['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_dynamic['max_drawdown_pct']:.2f}%")

print(f"\n📈 Buy & Hold (SPY):")
print(f"   Capital final: ${bh_equity.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_bh['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_bh['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_bh['max_drawdown_pct']:.2f}%")

alpha = metrics_dynamic['total_return_pct'] - metrics_bh['total_return_pct']
sharpe_diff = metrics_dynamic['sharpe'] - metrics_bh['sharpe']

print(f"\n🎯 Diferencial:")
print(f"   Alpha: {alpha:+.2f}%")
print(f"   Sharpe improvement: {sharpe_diff:+.3f}")

# ============================================================================
# VISUALIZACIÓN Y GUARDADO
# ============================================================================
print("\nGenerando gráficos...")

import matplotlib.pyplot as plt

fig, axes = plt.subplots(2, 2, figsize=(16, 12))

# Plot 1: Equity curves
axes[0,0].plot(equity_curve_dynamic.index, equity_curve_dynamic.values, 
               label=f'Dynamic Allocation ({winner})', linewidth=2, color='blue')
axes[0,0].plot(bh_equity.index, bh_equity.values, 
               label='Buy & Hold', linewidth=2, color='gray', alpha=0.7)
axes[0,0].set_title('Curvas de Equity', fontsize=12, fontweight='bold')
axes[0,0].set_ylabel('Valor ($)')
axes[0,0].legend()
axes[0,0].grid(True, alpha=0.3)

# Plot 2: Comparación de precisión
models = ['LoRA', 'PCR']
accuracies = [lora_accuracy, pcr_accuracy]
colors = ['green' if lora_accuracy > pcr_accuracy else 'blue', 
          'red' if pcr_accuracy > lora_accuracy else 'orange']

axes[0,1].bar(models, accuracies, color=colors, alpha=0.7)
axes[0,1].set_title('Precisión Direccional de Modelos', fontsize=12)
axes[0,1].set_ylabel('% Correcto')
axes[0,1].grid(True, alpha=0.3, axis='y')

# Añadir valores sobre las barras
for i, v in enumerate(accuracies):
    axes[0,1].text(i, v + 1, f'{v:.1f}%', ha='center', fontweight='bold')

# Plot 3: Distribución de señales generadas
signal_counts = pd.Series(signals).value_counts()
axes[1,0].pie(signal_counts.values, labels=signal_counts.index, autopct='%1.1f%%',
              colors=['green', 'red', 'yellow'], startangle=90)
axes[1,0].set_title('Distribución de Señales Generadas', fontsize=12)

# Plot 4: PCR a lo largo del tiempo con umbrales
axes[1,1].plot(pcr_smoothed.tail(len(signals)).index, pcr_smoothed.tail(len(signals)).values,
               linewidth=1.5, color='purple', label='PCR Simulado')
axes[1,1].axhline(y=1.0, color='green', linestyle='--', alpha=0.5, label='Umbral Bullish (1.0)')
axes[1,1].axhline(y=0.7, color='red', linestyle='--', alpha=0.5, label='Umbral Bearish (0.7)')
axes[1,1].set_title('Put/Call Ratio con Umbrales', fontsize=12)
axes[1,1].set_ylabel('PCR')
axes[1,1].legend()
axes[1,1].grid(True, alpha=0.3)

plt.tight_layout()
plot_path = RESULTS_DIR / "compare_lora_vs_pcr_results.png"
plt.savefig(plot_path, dpi=150, bbox_inches='tight')
print(f"  ✓ Gráfico guardado: {plot_path}")
plt.close()

# Guardar resultados detallados
results_summary = {
    'winner': winner,
    'lora_mae': mae_lora if predictions_lora else None,
    'lora_accuracy': lora_accuracy,
    'pcr_accuracy': pcr_accuracy,
    'dynamic_strategy_return': metrics_dynamic['total_return_pct'],
    'buy_hold_return': metrics_bh['total_return_pct'],
    'alpha': alpha,
    'sharpe_improvement': sharpe_diff,
    'n_predictions': len(predictions_lora),
    'test_period': f"{test_period.index.min()} to {test_period.index.max()}"
}

import json
with open(RESULTS_DIR / "comparison_results.json", 'w') as f:
    json.dump(results_summary, f, indent=2)

print(f"  ✓ Resultados guardados en: {RESULTS_DIR}")

print("\n" + "=" * 70)
print("COMPARACIÓN COMPLETADA")
print("=" * 70)