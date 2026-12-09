"""
╔═══════════════════════════════════════════════════════════════╗
║  ESTRATEGIA: LORA PRICE PREDICTION + DYNAMIC ALLOCATION     ║
║                                                               ║
║  Usa predicciones de precio de LoRA para ajustar            ║
║  allocation dinámicamente basado en retorno esperado        ║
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
RESULTS_DIR = Path("results/backtest_lora_price")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("ESTRATEGIA: LORA PRICE PREDICTION + DYNAMIC ALLOCATION")
print("=" * 70)

# ============================================================================
# 1. CARGAR MODELO Y DATOS
# ============================================================================
print("\n[1/5] Cargando modelo LoRA y datos...")

lora_path = "models/chronos_finetuned/chronos-2-spy-finetuned-rigorous/finetuned-ckpt"
pipeline_lora = Chronos2Pipeline.from_pretrained(lora_path, device_map="cuda")
print("  ✓ Modelo LoRA cargado")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Datos SPY: {len(spy_daily):,} registros")

# ============================================================================
# 2. FUNCIÓN PARA CALCULAR ALLOCATION BASADO EN RETORNO ESPERADO
# ============================================================================
def calculate_allocation_from_prediction(current_price, predicted_price, volatility=None):
    """
    Convierte predicción de precio en allocation porcentual basado en retorno esperado.
    
    Lógica:
    - Retorno esperado alto → más inversión
    - Retorno esperado bajo/negativo → menos inversión o cash
    
    Args:
        current_price: Precio actual
        predicted_price: Precio predicho por LoRA (5 días forward)
        volatility: Volatilidad histórica opcional para ajustar confianza
    
    Returns:
        dict con 'invested_pct' y 'confidence'
    """
    
    expected_return = (predicted_price / current_price - 1) * 100
    
    # Mapeo de retorno esperado a allocation
    if expected_return > 5.0:  # Más del 5% esperado en 5 días
        invested_pct = 95
        confidence = 'high'
    elif expected_return > 3.0:
        invested_pct = 85
        confidence = 'high'  
    elif expected_return > 1.5:
        invested_pct = 75
        confidence = 'medium'
    elif expected_return > 0.5:
        invested_pct = 65
        confidence = 'medium'
    elif expected_return > -0.5:
        invested_pct = 50  # Neutral
        confidence = 'low'
    elif expected_return > -1.5:
        invested_pct = 35
        confidence = 'medium'
    elif expected_return > -3.0:
        invested_pct = 25
        confidence = 'high'
    else:  # Muy negativo
        invested_pct = 10
        confidence = 'high'
    
    return {'invested_pct': invested_pct, 'confidence': confidence, 'expected_return': expected_return}

# ============================================================================
# 3. GENERAR PREDICCIONES Y SEÑALES CON LORA
# ============================================================================
print("\n[2/5] Generando predicciones con LoRA...")

# Usar últimos 3 años para backtest
test_period = spy_daily.tail(3 * 252).copy()
train_end_idx = len(spy_daily) - len(test_period)

predictions_lora = []
allocations = []
actual_prices = []
current_prices = []

print(f"  Período de test: {test_period.index.min()} → {test_period.index.max()}")
print(f"  Generando predicciones y calculando allocations...")

for i in range(len(test_period) - 5):
    current_idx = train_end_idx + i
    
    if current_idx >= len(spy_daily):
        break
    
    # Contexto: últimas 150 velas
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
        
        predicted_price = float(pred_lora['0.5'].iloc[-1])
        current_price = float(context_data['Close'].iloc[-1])
        actual_price_5d = float(test_period['Close'].iloc[i + 5]) if i + 5 < len(test_period) else None
        
        if actual_price_5d is not None:
            predictions_lora.append(predicted_price)
            current_prices.append(current_price)
            actual_prices.append(actual_price_5d)
            
            # Calcular allocation basado en predicción
            allocation = calculate_allocation_from_prediction(current_price, predicted_price)
            allocations.append(allocation['invested_pct'])
        
    except Exception as e:
        pass

print(f"  ✓ Predicciones generadas: {len(predictions_lora)}")

# ============================================================================
# 4. BACKTEST CON ALLOCATION DINÁMICO BASADO EN LORA
# ============================================================================
print("\n[3/5] Ejecutando backtest con allocation dinámico...")

from comparison_env import ComparisonEnv, LONG, CASH, compute_metrics

class LoRADynamicAllocationEnv:
    def __init__(self, data, cost_bps=10):
        self.data = data
        self.cost_bps = cost_bps
        self.initial_capital = 10000.0
        
    def run(self, allocations_series):
        """Ejecuta backtest con allocations dinámicos de LoRA"""
        
        cash = self.initial_capital
        shares = 0.0
        equity_curve = []
        dates = []
        rebalance_count = 0
        
        for i in range(len(self.data)):
            date = self.data.index[i]
            price = self.data['Close'].iloc[i]
            
            # Obtener allocation para este día (si existe)
            if i < len(allocations_series):
                target_invested_pct = allocations_series.iloc[i] / 100.0
            else:
                target_invested_pct = 0.5  # Default neutral
            
            # Calcular valor actual de la cartera
            current_equity = cash + shares * price
            
            # Rebalancear si es necesario
            target_shares_value = current_equity * target_invested_pct
            current_shares_value = shares * price
            
            diff = target_shares_value - current_shares_value
            
            # Threshold de rebalanceo: 1% del equity o $100 (lo que sea mayor)
            threshold = max(current_equity * 0.01, 100)
            
            if abs(diff) > threshold:
                if diff > 0:  # Comprar más
                    shares_to_buy = diff / price
                    cost = shares_to_buy * price * (self.cost_bps / 10000)
                    cash -= (shares_to_buy * price + cost)
                    shares += shares_to_buy
                    rebalance_count += 1
                else:  # Vender
                    shares_to_sell = -diff / price
                    proceeds = shares_to_sell * price
                    cost = proceeds * (self.cost_bps / 10000)
                    cash += (proceeds - cost)
                    shares -= shares_to_sell
                    rebalance_count += 1
            
            equity_curve.append(cash + shares * price)
            dates.append(date)
        
        print(f"    Rebalanceos ejecutados: {rebalance_count}")
        return pd.Series(equity_curve, index=dates)

# Ejecutar backtest
env = LoRADynamicAllocationEnv(test_period, cost_bps=10)
allocations_series = pd.Series(allocations, index=test_period.index[:len(allocations)])
equity_curve_lora = env.run(allocations_series)

# Buy & Hold para comparación
bh_equity = test_period['Close'] / test_period['Close'].iloc[0] * 10000

# Calcular métricas
metrics_lora = compute_metrics(equity_curve_lora, periods_per_year=252)
metrics_bh = compute_metrics(bh_equity, periods_per_year=252)

print("\n" + "=" * 70)
print("RESULTADOS: LORA PRICE PREDICTION VS BUY & HOLD")
print("=" * 70)

print(f"\n📊 Estrategia LoRA Dynamic Allocation:")
print(f"   Capital inicial: $10,000")
print(f"   Capital final: ${equity_curve_lora.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_lora['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_lora['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_lora['max_drawdown_pct']:.2f}%")

print(f"\n📈 Buy & Hold (SPY):")
print(f"   Capital final: ${bh_equity.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_bh['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_bh['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_bh['max_drawdown_pct']:.2f}%")

alpha = metrics_lora['total_return_pct'] - metrics_bh['total_return_pct']
sharpe_diff = metrics_lora['sharpe'] - metrics_bh['sharpe']

print(f"\n🎯 Diferencial:")
print(f"   Alpha: {alpha:+.2f}%")
print(f"   Sharpe improvement: {sharpe_diff:+.3f}")

# ============================================================================
# 5. ANÁLISIS DETALLADO DE PREDICCIONES Y ALLOCATIONS
# ============================================================================
print("\n[4/5] Analizando calidad de predicciones y allocations...")

if predictions_lora and actual_prices:
    # MAE de predicciones de precio
    mae = np.mean(np.abs(np.array(predictions_lora) - np.array(actual_prices)))
    
    # Correlación entre retorno esperado y retorno real
    expected_returns = [(p/c - 1)*100 for p, c in zip(predictions_lora, current_prices)]
    actual_returns = [(a/c - 1)*100 for a, c in zip(actual_prices, current_prices)]
    
    correlation = np.corrcoef(expected_returns, actual_returns)[0, 1]
    
    print(f"\n📊 Métricas de Predicción LoRA:")
    print(f"   MAE (precio): ${mae:.2f}")
    print(f"   Correlación retorno esperado vs real: {correlation:.3f}")
    
    # Distribución de allocations
    allocation_dist = pd.Series(allocations).describe()
    print(f"\n📊 Distribución de Allocations:")
    print(allocation_dist)
    
    # Contar en qué rangos estuvo el allocation
    ranges = {
        '0-20%': sum(1 for a in allocations if a <= 20),
        '21-40%': sum(1 for a in allocations if 21 <= a <= 40),
        '41-60%': sum(1 for a in allocations if 41 <= a <= 60),
        '61-80%': sum(1 for a in allocations if 61 <= a <= 80),
        '81-100%': sum(1 for a in allocations if a >= 81)
    }
    
    print(f"\n📊 Frecuencia de Allocations:")
    for range_name, count in ranges.items():
        pct = (count / len(allocations)) * 100
        print(f"   {range_name}: {count} días ({pct:.1f}%)")

# ============================================================================
# VISUALIZACIÓN Y GUARDADO
# ============================================================================
print("\n[5/5] Generando gráficos...")

import matplotlib.pyplot as plt

fig, axes = plt.subplots(3, 1, figsize=(14, 12))

# Plot 1: Equity curves
axes[0].plot(equity_curve_lora.index, equity_curve_lora.values, 
             label='LoRA Dynamic Allocation', linewidth=2, color='blue')
axes[0].plot(bh_equity.index, bh_equity.values, 
             label='Buy & Hold', linewidth=2, color='gray', alpha=0.7)
axes[0].set_title('Curvas de Equity - LoRA vs Buy & Hold', fontsize=14, fontweight='bold')
axes[0].set_ylabel('Valor ($)')
axes[0].legend()
axes[0].grid(True, alpha=0.3)

# Plot 2: Allocation a lo largo del tiempo
axes[1].plot(test_period.index[:len(allocations)], allocations, 
             linewidth=1.5, color='green', label='Allocation %')
axes[1].axhline(y=50, color='red', linestyle='--', alpha=0.5, label='Neutral (50%)')
axes[1].set_title('Allocation Dinámico Basado en LoRA', fontsize=12)
axes[1].set_ylabel('% Invertido')
axes[1].legend()
axes[1].grid(True, alpha=0.3)

# Plot 3: Retorno esperado vs real (scatter plot)
if expected_returns and actual_returns:
    axes[2].scatter(expected_returns[:100], actual_returns[:100], 
                   alpha=0.5, s=20)
    axes[2].plot([-10, 10], [-10, 10], 'r--', alpha=0.5, label='Perfect prediction')
    axes[2].set_title('Retorno Esperado (LoRA) vs Retorno Real', fontsize=12)
    axes[2].set_xlabel('Retorno Esperado (%)')
    axes[2].set_ylabel('Retorno Real (%)')
    axes[2].legend()
    axes[2].grid(True, alpha=0.3)

plt.tight_layout()
plot_path = RESULTS_DIR / "backtest_lora_price_results.png"
plt.savefig(plot_path, dpi=150, bbox_inches='tight')
print(f"  ✓ Gráfico guardado: {plot_path}")
plt.close()

# Guardar resultados detallados
results_summary = {
    'strategy': 'LoRA Price Prediction + Dynamic Allocation',
    'final_equity': float(equity_curve_lora.iloc[-1]),
    'total_return_pct': metrics_lora['total_return_pct'],
    'sharpe_ratio': metrics_lora['sharpe'],
    'max_drawdown_pct': metrics_lora['max_drawdown_pct'],
    'buy_hold_return_pct': metrics_bh['total_return_pct'],
    'alpha': alpha,
    'mae_price_prediction': mae if predictions_lora else None,
    'correlation_expected_vs_actual': correlation if expected_returns else None,
    'n_predictions': len(predictions_lora),
    'test_period': f"{test_period.index.min()} to {test_period.index.max()}"
}

import json
with open(RESULTS_DIR / "backtest_lora_results.json", 'w') as f:
    json.dump(results_summary, f, indent=2)

print(f"  ✓ Resultados guardados en: {RESULTS_DIR}")

print("\n" + "=" * 70)
print("BACKTEST COMPLETADO")
print("=" * 70)