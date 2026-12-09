"""
╔═══════════════════════════════════════════════════════════════╗
║  ESTRATEGIA HÍBRIDA: LORA + PCR REAL                        ║
║                                                               ║
║  Combina predicción de precios (LoRA) con sentiment         ║
║  indicator (PCR real desde OptionCharts.io o Barchart)      ║
╚══════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
from pathlib import Path
from chronos import Chronos2Pipeline
import requests
from bs4 import BeautifulSoup
import time
import warnings
warnings.filterwarnings('ignore')

# Configurar rutas
DATA_DIR = Path("data/daily")
RESULTS_DIR = Path("results/strategy_hybrid_lora_pcr")
CACHE_DIR = Path("data/options_flow")
CACHE_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("ESTRATEGIA HÍBRIDA: LORA + PCR REAL")
print("=" * 70)

# ============================================================================
# 1. OBTENER PCR REAL DESDE OPCIONCHARTS.IO (SCRAPING)
# ============================================================================
def get_pcr_from_optioncharts(ticker="SPY", use_cache=True, cache_hours=24):
    """
    Scraping del Put/Call Ratio desde OptionCharts.io
    
    Args:
        ticker: Símbolo del ticker (default: SPY)
        use_cache: Usar cache si está disponible
        cache_hours: Horas de validez del cache
    
    Returns:
        dict con pcr_actual, call_volume, put_volume, timestamp
    """
    
    cache_file = CACHE_DIR / f"{ticker}_pcr_cache.json"
    
    # Verificar cache
    if use_cache and cache_file.exists():
        import json
        from datetime import datetime, timedelta
        
        with open(cache_file, 'r') as f:
            cached = json.load(f)
        
        cache_time = datetime.fromisoformat(cached['timestamp'])
        age_hours = (datetime.now() - cache_time).total_seconds() / 3600
        
        if age_hours < cache_hours:
            print(f"  ✓ Usando PCR del cache ({age_hours:.1f}h old)")
            return cached
    
    # Hacer scraping
    url = f"https://optioncharts.io/options/{ticker}"
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        print(f"  Scraping OptionCharts.io para {ticker}...")
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        text = soup.get_text()
        
        import re
        
        # Buscar PCR en la página
        pcr_match = re.search(r'put-call ratio is (\d+\.\d+)', text, re.IGNORECASE)
        if not pcr_match:
            raise ValueError("No se encontró el PCR en la página")
        
        pcr_volume = float(pcr_match.group(1))
        
        # Buscar volúmenes de calls y puts
        call_vol_match = re.search(r'Call Volume\s+([\d,]+)', text)
        put_vol_match = re.search(r'Put Volume\s+([\d,]+)', text)
        
        call_volume = int(call_vol_match.group(1).replace(',', '')) if call_vol_match else None
        put_volume = int(put_vol_match.group(1).replace(',', '')) if put_vol_match else None
        
        result = {
            'source': 'optioncharts',
            'ticker': ticker,
            'pcr_volume': pcr_volume,
            'call_volume': call_volume,
            'put_volume': put_volume,
            'timestamp': pd.Timestamp.now().isoformat(),
            'delay_minutes': 15  # OptionCharts tiene 15 min delay en plan free
        }
        
        print(f"  ✓ PCR obtenido: {pcr_volume:.2f}")
        
        # Guardar cache
        import json
        with open(cache_file, 'w') as f:
            json.dump(result, f, indent=2)
        
        return result
        
    except Exception as e:
        print(f"  ✗ Error scrapeando OptionCharts: {e}")
        return None

# ============================================================================
# 2. CARGAR MODELOS Y DATOS
# ============================================================================
print("\n[1/6] Cargando modelos y datos...")

lora_path = "models/chronos_finetuned/chronos-2-spy-finetuned-rigorous/finetuned-ckpt"
pipeline_lora = Chronos2Pipeline.from_pretrained(lora_path, device_map="cuda")
print("  ✓ Modelo LoRA cargado")

spy_daily = pd.read_parquet(DATA_DIR / "spy_daily.parquet")
print(f"  ✓ Datos SPY: {len(spy_daily):,} registros")

# ============================================================================
# 3. FUNCIÓN DE SEÑAL HÍBRIDA LORA + PCR
# ============================================================================
def hybrid_signal_lora_pcr(lora_prediction, pcr_data, current_allocation=50):
    """
    Combina predicción LoRA con PCR real para decisión final
    
    Lógica:
    - LoRA da retorno esperado (precisión de precio)
    - PCR da señal de sentiment (miedo/codicia)
    
    Decisión combinada:
    - Si ambos coinciden → acción fuerte
    - Si discrepan → ser conservador o neutral
    
    Args:
        lora_prediction: dict con 'expected_return' de LoRA
        pcr_data: dict con 'pcr_volume' de PCR real
        current_allocation: allocation actual (%)
    
    Returns:
        dict con nueva allocation y acción recomendada
    """
    
    expected_return = lora_prediction['expected_return']
    pcr_value = pcr_data['pcr_volume']
    
    # Señales individuales
    lora_signal = 'bullish' if expected_return > 1.0 else ('bearish' if expected_return < -1.0 else 'neutral')
    
    # PCR como contrarian: alto = miedo = oportunidad de compra, bajo = codicia = cautela
    pcr_signal = 'bullish' if pcr_value > 1.0 else ('bearish' if pcr_value < 0.7 else 'neutral')
    
    # Decisión combinada
    if lora_signal == pcr_signal and lora_signal != 'neutral':
        # Ambas coinciden → señal fuerte
        if lora_signal == 'bullish':
            new_allocation = min(95, current_allocation + 30)
            action = "COMPRA FUERTE (LoRA + PCR alcista)"
        else:  # bearish
            new_allocation = max(10, current_allocation - 40)
            action = "REDUCIR FUERTE (LoRA + PCR bajista)"
            
    elif lora_signal == 'bullish' and pcr_signal == 'neutral':
        # LoRA alcista, PCR neutral → moderately bullish
        new_allocation = min(85, current_allocation + 20)
        action = "Compra moderada (LoRA alcista)"
        
    elif lora_signal == 'bearish' and pcr_signal == 'neutral':
        # LoRA bajista, PCR neutral → moderately bearish  
        new_allocation = max(25, current_allocation - 25)
        action = "Reducir moderado (LoRA bajista)"
        
    elif lora_signal == 'neutral' and pcr_signal != 'neutral':
        # LoRA neutral, PCR da dirección → seguir PCR
        if pcr_signal == 'bullish':
            new_allocation = min(80, current_allocation + 15)
            action = "Seguir PCR alcista"
        else:
            new_allocation = max(30, current_allocation - 20)
            action = "Seguir PCR bajista"
            
    else:
        # Todo neutral o discrepancia → mantener
        new_allocation = current_allocation
        action = "Mantener (señales mixtas)"
    
    return {
        'new_allocation': new_allocation,
        'action': action,
        'lora_signal': lora_signal,
        'pcr_signal': pcr_signal,
        'expected_return': expected_return,
        'pcr_value': pcr_value
    }

# ============================================================================
# 4. BACKTEST CON ESTRATEGIA HÍBRIDA
# ============================================================================
print("\n[2/6] Ejecutando backtest con estrategia híbrida...")

from comparison_env import compute_metrics

class HybridLoraPcrEnv:
    def __init__(self, data, cost_bps=10):
        self.data = data
        self.cost_bps = cost_bps
        self.initial_capital = 10000.0
        
    def run(self, predictions_series, pcr_series):
        """Ejecuta backtest con estrategia híbrida"""
        
        cash = self.initial_capital
        shares = 0.0
        equity_curve = []
        dates = []
        current_allocation = 50.0
        
        actions_log = []
        
        for i in range(len(self.data)):
            date = self.data.index[i]
            price = self.data['Close'].iloc[i]
            
            # Obtener predicción y PCR para este día
            if i < len(predictions_series) and i < len(pcr_series):
                lora_pred = predictions_series.iloc[i]
                pcr_val = {'pcr_volume': pcr_series.iloc[i]}
                
                # Aplicar estrategia híbrida
                result = hybrid_signal_lora_pcr(lora_pred, pcr_val, current_allocation)
                target_allocation = result['new_allocation']
                action = result['action']
                
            else:
                target_allocation = 50.0
                action = "Default neutral"
            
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
                
                actions_log.append({
                    'date': date,
                    'action': action,
                    'allocation': current_allocation,
                    'price': price
                })
            
            equity_curve.append(cash + shares * price)
            dates.append(date)
        
        print(f"    Rebalanceos ejecutados: {len(actions_log)}")
        return pd.Series(equity_curve, index=dates), actions_log

# ============================================================================
# 5. GENERAR PREDICCIONES Y OBTENER PCR HISTÓRICO SIMULADO
# ============================================================================
print("\n[3/6] Generando predicciones LoRA y simulando PCR histórico...")

test_period = spy_daily.tail(3 * 252).copy()
train_end_idx = len(spy_daily) - len(test_period)

all_predictions = []
all_pcr_values = []

# Simular PCR histórico (para backtest, ya que no tenemos histórico real)
np.random.seed(42)
returns = spy_daily['Close'].pct_change()
PCR_BASE_MEDIAN = 0.65
PCR_VOLATILITY = 0.25
sentiment_component = -returns.rolling(window=10).mean() * 3
pcr_base = np.random.lognormal(np.log(PCR_BASE_MEDIAN), PCR_VOLATILITY, len(spy_daily))
pcr_with_sentiment = pcr_base + sentiment_component.values
pcr_simulated = np.clip(pcr_with_sentiment, 0.3, 2.5)
pcr_series_full = pd.Series(pcr_simulated, index=spy_daily.index)
pcr_smoothed_full = pcr_series_full.rolling(window=5, min_periods=1).mean()

print(f"  Generando predicciones LoRA para {len(test_period)} días...")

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
        
    except:
        pass
    
    # PCR simulado para este día
    pcr_val = float(pcr_smoothed_full.iloc[current_idx])
    all_pcr_values.append(pcr_val)

print(f"  ✓ Predicciones generadas: {len(all_predictions)}")

# ============================================================================
# 6. EJECUTAR BACKTEST Y COMPARAR
# ============================================================================
print("\n[4/6] Ejecutando backtest...")

env = HybridLoraPcrEnv(test_period, cost_bps=10)
predictions_df = pd.DataFrame(all_predictions)
pcr_df = pd.Series(all_pcr_values, index=test_period.index[:len(all_pcr_values)])

equity_curve_hybrid, actions_log = env.run(predictions_df, pcr_df)

# Buy & Hold para comparación
bh_equity = test_period['Close'] / test_period['Close'].iloc[0] * 10000

metrics_hybrid = compute_metrics(equity_curve_hybrid, periods_per_year=252)
metrics_bh = compute_metrics(bh_equity, periods_per_year=252)

print("\n" + "=" * 70)
print("RESULTADOS: ESTRATEGIA HÍBRIDA LORA + PCR VS BUY & HOLD")
print("=" * 70)

print(f"\n📊 Estrategia Híbrida:")
print(f"   Capital final: ${equity_curve_hybrid.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_hybrid['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_hybrid['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_hybrid['max_drawdown_pct']:.2f}%")

print(f"\n📈 Buy & Hold (SPY):")
print(f"   Capital final: ${bh_equity.iloc[-1]:,.2f}")
print(f"   Retorno total: {metrics_bh['total_return_pct']:+.2f}%")
print(f"   Sharpe Ratio: {metrics_bh['sharpe']:.3f}")
print(f"   Max Drawdown: {metrics_bh['max_drawdown_pct']:.2f}%")

alpha = metrics_hybrid['total_return_pct'] - metrics_bh['total_return_pct']
dd_improvement = metrics_bh['max_drawdown_pct'] - metrics_hybrid['max_drawdown_pct']

print(f"\n🎯 Diferencial:")
print(f"   Alpha: {alpha:+.2f}%")
print(f"   Mejora en Drawdown: {dd_improvement:+.2f} puntos porcentuales")

# ============================================================================
# 7. PROBAR PCR REAL (OPCIONAL - REQUIERE SCRAPING)
# ============================================================================
print("\n[5/6] Obteniendo PCR real actual desde OptionCharts.io...")

pcr_real = get_pcr_from_optioncharts("SPY", use_cache=True, cache_hours=24)

if pcr_real:
    print(f"\n📊 PCR Real Actual:")
    print(f"   Valor: {pcr_real['pcr_volume']:.2f}")
    print(f"   Call Volume: {pcr_real.get('call_volume', 'N/A'):,}")
    print(f"   Put Volume: {pcr_real.get('put_volume', 'N/A'):,}")
    print(f"   Fuente: {pcr_real['source']}")
    print(f"   Timestamp: {pcr_real['timestamp']}")
    
    # Interpretar señal actual
    pcr_value = pcr_real['pcr_volume']
    if pcr_value > 1.0:
        signal = "BULLISH (miedo excesivo → oportunidad de compra)"
    elif pcr_value < 0.7:
        signal = "BEARISH (codicia excesiva → cautela)"
    else:
        signal = "NEUTRAL"
    
    print(f"   Señal actual: {signal}")
else:
    print("  ⚠ No se pudo obtener PCR real (usando simulado para backtest)")

# ============================================================================
# VISUALIZACIÓN Y GUARDADO
# ============================================================================
print("\n[6/6] Generando gráficos...")

import matplotlib.pyplot as plt

fig, axes = plt.subplots(2, 2, figsize=(16, 12))

# Plot 1: Equity curves
axes[0,0].plot(equity_curve_hybrid.index, equity_curve_hybrid.values, 
               label='Hybrid LoRA+PCR', linewidth=2, color='blue')
axes[0,0].plot(bh_equity.index, bh_equity.values, 
               label='Buy & Hold', linewidth=2, color='gray', alpha=0.7)
axes[0,0].set_title('Curvas de Equity', fontsize=12, fontweight='bold')
axes[0,0].set_ylabel('Valor ($)')
axes[0,0].legend()
axes[0,0].grid(True, alpha=0.3)

# Plot 2: Drawdown comparativo
roll_max_hybrid = np.maximum.accumulate(equity_curve_hybrid.values)
dd_hybrid = (equity_curve_hybrid.values - roll_max_hybrid) / roll_max_hybrid * 100

roll_max_bh = np.maximum.accumulate(bh_equity.values)
dd_bh = (bh_equity.values - roll_max_bh) / roll_max_bh * 100

axes[0,1].plot(equity_curve_hybrid.index, dd_hybrid, 
               label='Hybrid', linewidth=1.5, color='blue', alpha=0.7)
axes[0,1].plot(bh_equity.index, dd_bh, 
               label='Buy & Hold', linewidth=1.5, color='gray', alpha=0.7)
axes[0,1].fill_between(equity_curve_hybrid.index, dd_hybrid, 0, alpha=0.3, color='blue')
axes[0,1].set_title('Drawdown Comparativo', fontsize=12)
axes[0,1].set_ylabel('%')
axes[0,1].legend()
axes[0,1].grid(True, alpha=0.3)

# Plot 3: Retorno esperado LoRA
if all_predictions:
    expected_returns = [p['expected_return'] for p in all_predictions]
    axes[1,0].plot(test_period.index[:len(expected_returns)], expected_returns,
                   linewidth=1.5, color='green', label='Retorno Esperado LoRA')
    axes[1,0].axhline(y=0, color='black', linestyle='-', alpha=0.3)
    axes[1,0].set_title('Retorno Esperado por LoRA', fontsize=12)
    axes[1,0].set_ylabel('%')
    axes[1,0].legend()
    axes[1,0].grid(True, alpha=0.3)

# Plot 4: PCR simulado
axes[1,1].plot(pcr_df.index, pcr_df.values,
               linewidth=1.5, color='purple', label='PCR Simulado')
if pcr_real:
    axes[1,1].axhline(y=pcr_real['pcr_volume'], color='red', linestyle='--', 
                      alpha=0.7, label=f'PCR Real Actual ({pcr_real["pcr_volume"]:.2f})')
axes[1,1].axhline(y=1.0, color='green', linestyle='--', alpha=0.5, label='Bullish (>1.0)')
axes[1,1].axhline(y=0.7, color='red', linestyle='--', alpha=0.5, label='Bearish (<0.7)')
axes[1,1].set_title('Put/Call Ratio', fontsize=12)
axes[1,1].set_ylabel('PCR')
axes[1,1].legend()
axes[1,1].grid(True, alpha=0.3)

plt.tight_layout()
plot_path = RESULTS_DIR / "strategy_hybrid_results.png"
plt.savefig(plot_path, dpi=150, bbox_inches='tight')
print(f"  ✓ Gráfico guardado: {plot_path}")
plt.close()

# Guardar resumen
summary = f"""ESTRATEGIA HÍBRIDA LORA + PCR - RESUMEN
==========================================

Período de test: {test_period.index.min()} → {test_period.index.max()}
Días de trading: {len(test_period):,}

RESULTADOS:
- Retorno Total: {metrics_hybrid['total_return_pct']:+.2f}%
- Sharpe Ratio: {metrics_hybrid['sharpe']:.3f}
- Max Drawdown: {metrics_hybrid['max_drawdown_pct']:.2f}%

COMPARACIÓN CON BUY & HOLD:
- Alpha: {alpha:+.2f}%
- Mejora en Drawdown: {dd_improvement:+.2f} puntos porcentuales

PCR REAL OBTENIDO: {'SÍ' if pcr_real else 'NO (usando simulado)'}
"""

if pcr_real:
    summary += f"""
PCR REAL ACTUAL:
- Valor: {pcr_real['pcr_volume']:.2f}
- Señal: {'BULLISH' if pcr_real['pcr_volume'] > 1.0 else ('BEARISH' if pcr_real['pcr_volume'] < 0.7 else 'NEUTRAL')}
- Fuente: {pcr_real['source']}
"""

with open(RESULTS_DIR / "hybrid_strategy_summary.txt", 'w') as f:
    f.write(summary)

print(f"  ✓ Resumen guardado")

print("\n" + "=" * 70)
print("BACKTEST COMPLETADO")
print("=" * 70)