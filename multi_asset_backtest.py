#!/usr/bin/env python3
"""
Multi-Asset Backtesting Framework
Prueba la estrategia v4.0 (default) y v7.0 (agresiva) en múltiples activos/datasets
Compara performance entre diferentes tickers para encontrar los mejores candidatos
"""

import pandas as pd
import numpy as np
import torch
import torch.nn as nn
from pathlib import Path
import json
from datetime import datetime
import warnings
warnings.filterwarnings('ignore')

print("="*80)
print("MULTI-ASSET BACKTESTING FRAMEWORK")
print("="*80)
print("Probando estrategias v4.0 y v7.0 en múltiples activos\n")

# ============================================================================
# 1. CARGAR MODELO MAMBA (entrenado con SPY, pero aplicable a otros)
# ============================================================================

class SimpleMambaTimeSeries(nn.Module):
    def __init__(self, input_size=1, hidden_size=128, num_layers=3):
        super(SimpleMambaTimeSeries, self).__init__()
        self.input_proj = nn.Linear(input_size, hidden_size)
        self.state_transition = nn.Linear(hidden_size, hidden_size)
        self.output_proj = nn.Linear(hidden_size, 1)
        self.conv1d = nn.Conv1d(in_channels=hidden_size, out_channels=hidden_size, 
                                kernel_size=4, padding='same')
        self.gate = nn.Sequential(nn.Linear(hidden_size, hidden_size), nn.Sigmoid())
        
    def forward(self, x):
        h = self.input_proj(x)
        h_conv = self.conv1d(h.transpose(1, 2)).transpose(1, 2)
        h = h + h_conv
        gate_values = self.gate(h)
        state = self.state_transition(h) * gate_values
        output = self.output_proj(state)
        return output[:, -1, :]

# Cargar modelo base (entrenado con SPY)
mamba_path = Path("results/mamba_cpu_evaluation/mamba_model.pth")
checkpoint_mamba = torch.load(mamba_path, map_location='cpu', weights_only=False)
model_mamba = SimpleMambaTimeSeries()
model_mamba.load_state_dict(checkpoint_mamba['model_state_dict'])
model_mamba.eval()

# Normalización de SPY (ajustaremos por activo)
spy_mean = float(checkpoint_mamba['mean'])
spy_std = float(checkpoint_mamba['std'])

print("✓ Mamba model loaded (base: SPY)")

# ============================================================================
# 2. FUNCIONES DE BACKTESTING PARAMETRIZADAS
# ============================================================================

def predict_price_mamba(prices, mean, std, context_length=60):
    """Predict using Mamba with asset-specific normalization"""
    if len(prices) < context_length:
        return None
    
    normalized = (prices[-context_length:] - mean) / std
    
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
        pred_normalized = model_mamba(input_tensor).item()
    
    predicted_price = pred_normalized * std + mean
    return predicted_price

def calculate_indicators(prices):
    """Calculate technical indicators"""
    if len(prices) < 50:
        return {'momentum_5': 0, 'momentum_10': 0, 'trend_20': 0, 'trend_50': 0, 'volatility': 0.15}
    
    momentum_5 = np.mean(prices[-5:]) / np.mean(prices[-10:-5]) - 1
    momentum_10 = np.mean(prices[-10:]) / np.mean(prices[-20:-10]) - 1
    
    sma_20 = np.mean(prices[-20:])
    sma_50 = np.mean(prices[-50:])
    
    trend_20 = (prices[-1] - sma_20) / sma_20
    trend_50 = (prices[-1] - sma_50) / sma_50
    
    if len(prices) >= 21:
        returns = np.diff(prices[-21:]) / prices[-21:-1]
        volatility = np.std(returns) * np.sqrt(252)
    else:
        volatility = 0.15
    
    return {
        'momentum_5': momentum_5,
        'momentum_10': momentum_10,
        'trend_20': trend_20,
        'trend_50': trend_50,
        'volatility': volatility
    }

def generate_signal_v4(prices, date_idx):
    """Estrategia v4.0 - Conservadora (sin leverage)"""
    
    current_price = prices[-1]
    predicted_price = predict_price_mamba(prices, asset_mean, asset_std)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'allocation': 0.5, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    tech = calculate_indicators(prices)
    
    long_term_bullish = tech['trend_50'] > 0.02
    
    if long_term_bullish:
        weights = {'mamba': 0.55, 'momentum': 0.30, 'trend': 0.15}
        if expected_return > 0.008:
            mamba_score = min(expected_return / 0.015, 2.0)
        elif expected_return < -0.015:
            mamba_score = max(expected_return / 0.02, -1.0)
        else:
            mamba_score = 0
    else:
        weights = {'mamba': 0.45, 'momentum': 0.25, 'trend': 0.30}
        if expected_return > 0.01:
            mamba_score = min(expected_return / 0.025, 1.0)
        elif expected_return < -0.01:
            mamba_score = max(expected_return / 0.018, -1.8)
        else:
            mamba_score = 0
    
    momentum_combined = (tech['momentum_5'] + tech['momentum_10']) / 2
    momentum_score = np.clip(momentum_combined * 18, -1.5, 1.5)
    
    if long_term_bullish:
        trend_score = np.clip(tech['trend_20'] * 10, -1, 1.5)
    else:
        trend_score = np.clip(tech['trend_50'] * 6, -1.5, 1)
    
    composite_score = (
        weights['mamba'] * mamba_score +
        weights['momentum'] * momentum_score +
        weights['trend'] * trend_score
    )
    
    if tech['volatility'] > 0.30:
        risk_multiplier = 0.6
    elif tech['volatility'] > 0.25:
        risk_multiplier = 0.75
    elif tech['volatility'] > 0.20:
        risk_multiplier = 0.85
    else:
        risk_multiplier = 1.0
    
    composite_score *= risk_multiplier
    
    if composite_score > 1.0:
        signal = 'STRONG_BUY'
        target_allocation = min(1.0, 0.95 + (composite_score - 1.0) * 0.05)
    elif composite_score > 0.6:
        signal = 'BUY'
        target_allocation = 0.80 + (composite_score - 0.6) * 0.375
    elif composite_score > 0.3:
        signal = 'WEAK_BUY'
        target_allocation = 0.65 + (composite_score - 0.3) * 0.5
    elif composite_score < -1.0:
        signal = 'STRONG_SELL'
        target_allocation = max(0.0, 0.05 + (composite_score + 1.0) * 0.05)
    elif composite_score < -0.6:
        signal = 'SELL'
        target_allocation = max(0.0, 0.20 + (composite_score + 0.6) * 0.375)
    elif composite_score < -0.3:
        signal = 'WEAK_SELL'
        target_allocation = max(0.35, 0.50 + (composite_score + 0.3) * 0.5)
    else:
        signal = 'HOLD'
        target_allocation = 0.5
    
    confidence = min(abs(composite_score), 1.0)
    
    return {
        'signal': signal,
        'allocation': target_allocation,
        'confidence': confidence,
        'expected_return': expected_return * 100
    }

def generate_signal_v7(prices, date_idx):
    """Estrategia v7.0 - Agresiva (leverage 3x condicional)"""
    
    current_price = prices[-1]
    predicted_price = predict_price_mamba(prices, asset_mean, asset_std)
    
    if predicted_price is None:
        return {'signal': 'HOLD', 'allocation': 0.5, 'confidence': 0.0}
    
    expected_return = (predicted_price - current_price) / current_price
    tech = calculate_indicators(prices)
    
    long_term_bullish = tech['trend_50'] > 0.02
    
    if long_term_bullish:
        weights = {'mamba': 0.55, 'momentum': 0.30, 'trend': 0.15}
        if expected_return > 0.008:
            mamba_score = min(expected_return / 0.015, 2.0)
        elif expected_return < -0.015:
            mamba_score = max(expected_return / 0.02, -1.0)
        else:
            mamba_score = 0
    else:
        weights = {'mamba': 0.45, 'momentum': 0.25, 'trend': 0.30}
        if expected_return > 0.01:
            mamba_score = min(expected_return / 0.025, 1.0)
        elif expected_return < -0.01:
            mamba_score = max(expected_return / 0.018, -1.8)
        else:
            mamba_score = 0
    
    momentum_combined = (tech['momentum_5'] + tech['momentum_10']) / 2
    momentum_score = np.clip(momentum_combined * 18, -1.5, 1.5)
    
    if long_term_bullish:
        trend_score = np.clip(tech['trend_20'] * 10, -1, 1.5)
    else:
        trend_score = np.clip(tech['trend_50'] * 6, -1.5, 1)
    
    composite_score = (
        weights['mamba'] * mamba_score +
        weights['momentum'] * momentum_score +
        weights['trend'] * trend_score
    )
    
    if tech['volatility'] > 0.30:
        risk_multiplier = 0.6
    elif tech['volatility'] > 0.25:
        risk_multiplier = 0.75
    elif tech['volatility'] > 0.20:
        risk_multiplier = 0.85
    else:
        risk_multiplier = 1.0
    
    composite_score *= risk_multiplier
    
    if composite_score > 1.0:
        signal = 'STRONG_BUY'
        target_allocation = min(1.0, 0.95 + (composite_score - 1.0) * 0.05)
    elif composite_score > 0.6:
        signal = 'BUY'
        target_allocation = 0.80 + (composite_score - 0.6) * 0.375
    elif composite_score > 0.3:
        signal = 'WEAK_BUY'
        target_allocation = 0.65 + (composite_score - 0.3) * 0.5
    elif composite_score < -1.0:
        signal = 'STRONG_SELL'
        target_allocation = max(0.0, 0.05 + (composite_score + 1.0) * 0.05)
    elif composite_score < -0.6:
        signal = 'SELL'
        target_allocation = max(0.0, 0.20 + (composite_score + 0.6) * 0.375)
    elif composite_score < -0.3:
        signal = 'WEAK_SELL'
        target_allocation = max(0.35, 0.50 + (composite_score + 0.3) * 0.5)
    else:
        signal = 'HOLD'
        target_allocation = 0.5
    
    confidence = min(abs(composite_score), 1.0)
    
    return {
        'signal': signal,
        'allocation': target_allocation,
        'confidence': confidence,
        'expected_return': expected_return * 100
    }

def run_backtest_asset(ticker, data_path, strategy='v4', capital_inicial=100000):
    """Ejecuta backtesting para un activo específico"""
    
    global asset_mean, asset_std
    
    print(f"\n{'='*80}")
    print(f"Backtesting: {ticker} - Estrategia {strategy.upper()}")
    print(f"{'='*80}")
    
    # Cargar datos
    df = pd.read_parquet(data_path) if data_path.endswith('.parquet') else pd.read_csv(data_path)
    
    if 'Close' not in df.columns:
        print(f"✗ Error: No 'Close' column in {ticker}")
        return None
    
    # Usar últimos 5 años o todo si es menos
    test_df = df.tail(1260).copy()
    prices = test_df['Close'].values
    
    print(f"Período: {test_df.index[0]} to {test_df.index[-1]}")
    print(f"Días: {len(prices)}")
    current_price = float(prices[-1]) if hasattr(prices[-1], '__float__') else prices[-1].item()
    print(f"Precio actual: ${current_price:.2f}")
    
    # FIX (auditoría 001 v3, P1.3): congelar la escala con datos PREVIOS a la
    # evaluación. Antes se calculaba media/std sobre TODA la ventana, lo que
    # permitía que un cierre futuro modificara las señales del pasado (fuga de
    # escala). Ahora solo se usa el historial anterior al primer día evaluado
    # (índices < start_idx), que es todo lo que la estrategia "conoce" entonces.
    scale_end = min(60, len(prices))  # datos de calentamiento disponibles antes de operar
    asset_mean = float(np.mean(prices[:scale_end]))
    asset_std = float(np.std(prices[:scale_end]))

    # FIX (comentario Codex 636ebd7 [P2]): un tramo de calentamiento plano produce
    # std=0 y predict_price_mamba dividiría por cero → NaN. Rechazar el tramo con
    # un error claro en vez de simular con entradas no finitas.
    if asset_std <= 0 or not np.isfinite(asset_std):
        raise ValueError(
            f"Escala de calentamiento inválida para {ticker}: std={asset_std}. "
            "Un tramo plano (varianza cero) produce NaN al normalizar. "
            "Se requiere historial previo con variación positiva."
        )
    
    print(f"Normalización: mean=${asset_mean:.2f}, std=${asset_std:.2f}")
    
    # Backtesting
    capital_actual = capital_inicial
    acciones = 0
    precio_entrada_promedio = 0
    deuda = 0  # Para leverage en v7
    
    trades = []
    daily_values = []
    leverage_events = []
    
    start_idx = 60
    
    # FIX (auditoría 001 v2, P1.3): ejecución causal.
    # La señal se genera con el cierre de la rueda i, pero la orden se ejecuta
    # en la APERTURA de la rueda i+1. Cambiar solo Close[i] no puede alterar
    # ningún fill ya ejecutado en la apertura de i.
    has_open = 'Open' in test_df.columns
    
    pending_order = None  # orden generada con el cierre de ayer, se ejecuta hoy en apertura
    
    for i in range(start_idx, len(prices)):
        current_price = prices[i]
        current_date = test_df.index[i]
        
        # Precio de ejecución: apertura de la rueda actual (FIX causal)
        if has_open and np.isfinite(test_df['Open'].values[i]):
            execution_price = float(test_df['Open'].values[i])
        else:
            raise ValueError(
                f"Falta apertura válida en la rueda {current_date} "
                f"(índice {i}) para ejecutar la orden pendiente."
            )
        
        # 1) Ejecutar la orden pendiente (generada con el cierre de i-1)
        if pending_order is not None:
            target_allocation, confidence = pending_order
            pending_order = None
            
            portfolio_value = capital_actual + acciones * execution_price - deuda
            current_allocation = (acciones * execution_price) / portfolio_value if portfolio_value > 0 else 0
            
            rebalance_threshold = 0.05 + (1 - confidence) * 0.05
            
            if abs(target_allocation - current_allocation) > rebalance_threshold:
                
                if target_allocation > current_allocation and portfolio_value > 0:
                    dollars_to_invest = portfolio_value * (target_allocation - current_allocation)
                    
                    if dollars_to_invest > 0:
                        available_capital = min(dollars_to_invest, capital_actual)
                        borrowed_amount = max(0.0, dollars_to_invest - available_capital)
                        
                        # FIX P1.2 (consistencia): v4 no puede endeudar
                        if strategy != 'v7' and borrowed_amount > 0:
                            dollars_to_invest = min(dollars_to_invest, capital_actual)
                            available_capital = dollars_to_invest
                            borrowed_amount = 0.0
                        
                        if borrowed_amount > 0 and strategy == 'v7':
                            deuda += borrowed_amount
                        
                        new_shares = dollars_to_invest / execution_price
                        
                        total_cost = (acciones * precio_entrada_promedio) + dollars_to_invest
                        acciones += new_shares
                        if acciones > 0:
                            precio_entrada_promedio = total_cost / acciones
                        
                        capital_actual -= available_capital
                        
                        trades.append({
                            'date': current_date,
                            'action': 'BUY',
                            'price': execution_price,
                            'shares': new_shares,
                            'value': dollars_to_invest,
                            'leverage_used': borrowed_amount > 0 if strategy == 'v7' else False
                        })
                
                elif target_allocation < current_allocation and acciones > 0:
                    shares_to_sell = min(acciones, acciones * (current_allocation - target_allocation) / max(current_allocation, 1e-9))
                    
                    if shares_to_sell > 0:
                        proceeds = shares_to_sell * execution_price
                        
                        acciones -= shares_to_sell
                        capital_actual += proceeds
                        
                        # Pagar deuda si es necesario (v7)
                        if strategy == 'v7' and deuda > 0:
                            payment = min(proceeds * 0.5, deuda)
                            deuda -= payment
                            capital_actual -= payment
                        
                        trades.append({
                            'date': current_date,
                            'action': 'SELL',
                            'price': execution_price,
                            'shares': shares_to_sell,
                            'value': proceeds
                        })
        
        # 2) Generar la señal para MAÑANA con datos hasta el cierre de HOY (i)
        historical_prices = prices[:i + 1]  # incluye cierre de hoy: legítimo, se ejecutará mañana
        
        signal_data = generate_signal_v4(historical_prices, i)
        
        target_allocation = signal_data['allocation']
        confidence = signal_data['confidence']
        
        # APLICAR LEVERAGE SOLO PARA v7.0 (decide con cierre de hoy, ejecuta mañana)
        if strategy == 'v7':
            if acciones > 0 and precio_entrada_promedio > 0:
                unrealized_pnl_pct = (current_price - precio_entrada_promedio) / precio_entrada_promedio
                
                tech = calculate_indicators(historical_prices)
                
                if (unrealized_pnl_pct > 0.01 and 
                    target_allocation < 0.70 and 
                    tech['volatility'] < 0.30):
                    
                    effective_allocation = min(target_allocation * 3, 2.0)  # Max 200%
                    
                    if target_allocation != effective_allocation:
                        leverage_events.append({
                            'date': current_date,
                            'base_allocation': target_allocation,
                            'leveraged_allocation': effective_allocation,
                            'unrealized_pnl': unrealized_pnl_pct
                        })
                else:
                    effective_allocation = target_allocation
            else:
                effective_allocation = target_allocation
        else:
            effective_allocation = target_allocation
        
        pending_order = (effective_allocation, confidence)
        
        # 3) Cobrar intereses sobre deuda (v7) ANTES del mark-to-market
        if strategy == 'v7' and deuda > 0:
            interes_diario = deuda * (0.06 / 252)  # 6% anual
            deuda += interes_diario
        
        # 4) Marcar a mercado con el cierre de hoy
        portfolio_value = capital_actual + acciones * current_price - deuda
        daily_values.append({
            'date': current_date,
            'portfolio_value': portfolio_value,
            'cash': capital_actual,
            'shares': acciones,
            'debt': deuda if strategy == 'v7' else 0,
            'allocation': (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
        })
    
    # Métricas finales (FIX auditoría P2: capital NETO de deuda, igual que la serie diaria)
    valor_final = capital_actual + (acciones * prices[-1]) - deuda
    retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100
    
    daily_values_df = pd.DataFrame(daily_values)
    daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
    daily_values_df = daily_values_df.set_index('date')
    
    # Reconciliación: el último patrimonio diario debe coincidir con valor_final
    last_daily_value = float(daily_values_df['portfolio_value'].iloc[-1])
    rel_diff = abs(last_daily_value - valor_final) / max(abs(valor_final), 1.0)
    assert rel_diff < 1e-4, \
        f"Reconciliación fallida: daily={last_daily_value} vs final={valor_final} (rel diff={rel_diff:.2e})"
    
    daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()
    sharpe_ratio = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0
    
    cumulative_max = daily_values_df['portfolio_value'].expanding().max()
    drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
    max_drawdown = drawdown.min() * 100
    
    # Buy & Hold comparison
    precio_inicial_bh = prices[start_idx]
    precio_final_bh = prices[-1]
    retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100
    
    results = {
        'ticker': ticker,
        'strategy': strategy,
        'initial_capital': capital_inicial,
        'final_capital': valor_final,
        'total_return_pct': retorno_total,
        'sharpe_ratio': sharpe_ratio,
        'max_drawdown_pct': max_drawdown,
        'num_trades': len(trades),
        'buy_hold_return_pct': retorno_bh,
        'outperformance_points': retorno_total - retorno_bh,
        'period': f"{test_df.index[start_idx]} to {test_df.index[-1]}",
        'num_days': len(prices) - start_idx
    }
    
    print(f"\n📊 RESULTADOS:")
    print(f"  Retorno: {retorno_total:.2f}% (Buy&Hold: {retorno_bh:.2f}%)")
    print(f"  Sharpe: {sharpe_ratio:.2f}")
    print(f"  Max DD: {max_drawdown:.2f}%")
    print(f"  Trades: {len(trades)}")
    
    return results

# ============================================================================
# 3. EJECUTAR EN MÚLTIPLES ACTIVOS
# ============================================================================

print("\n" + "="*80)
print("BUSCANDO DATASETS DISPONIBLES")
print("="*80)

# Buscar todos los parquet/csv en data/
data_files = list(Path("data").rglob("*.parquet")) + list(Path("data").rglob("*.csv"))

# Filtrar los que parecen ser datos de precios
price_files = []
for f in data_files:
    if any(keyword in f.name.lower() for keyword in ['spy', 'stock', 'ohlcv', 'daily']):
        price_files.append(f)

print(f"\nArchivos encontrados: {len(price_files)}")
for f in price_files[:10]:  # Mostrar primeros 10
    print(f"  - {f}")

# Por ahora, probaremos con los activos que tenemos
# Puedes agregar más tickers aquí cuando los tengas
assets_to_test = [
    {'ticker': 'SPY', 'path': 'data/daily/spy_daily.parquet'},
    {'ticker': 'QQQ', 'path': 'data/daily/qqq_daily.parquet'},
    {'ticker': 'IWM', 'path': 'data/daily/iwm_daily.parquet'},
    {'ticker': 'AAPL', 'path': 'data/daily/aapl_daily.parquet'},
    {'ticker': 'MSFT', 'path': 'data/daily/msft_daily.parquet'},
    {'ticker': 'GOOGL', 'path': 'data/daily/googl_daily.parquet'},
    {'ticker': 'AMZN', 'path': 'data/daily/amzn_daily.parquet'},
    {'ticker': 'TSLA', 'path': 'data/daily/tsla_daily.parquet'},
    {'ticker': 'NVDA', 'path': 'data/daily/nvda_daily.parquet'},
    {'ticker': 'META', 'path': 'data/daily/meta_daily.parquet'},
]

print(f"\nActivos a probar: {len(assets_to_test)}")

all_results = []

for asset in assets_to_test:
    ticker = asset['ticker']
    path = asset['path']
    
    if not Path(path).exists():
        print(f"\n⚠️ Saltando {ticker}: archivo no encontrado ({path})")
        continue
    
    # Probar ambas estrategias
    for strategy in ['v4', 'v7']:
        results = run_backtest_asset(ticker, path, strategy)
        if results:
            all_results.append(results)

# ============================================================================
# 4. COMPARACIÓN FINAL
# ============================================================================

if all_results:
    print("\n" + "="*80)
    print("COMPARACIÓN FINAL - TODOS LOS ACTIVOS Y ESTRATEGIAS")
    print("="*80)
    
    results_df = pd.DataFrame(all_results)
    
    print("\n", results_df[['ticker', 'strategy', 'total_return_pct', 'sharpe_ratio', 
                          'max_drawdown_pct', 'outperformance_points']].to_string(index=False))
    
    # Guardar resultados
    output_dir = Path("results/multi_asset_backtest")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    results_df.to_csv(output_dir / "multi_asset_results.csv", index=False)
    
    with open(output_dir / "summary.json", 'w') as f:
        json.dump(all_results, f, indent=2)
    
    print(f"\n✓ Resultados guardados en {output_dir}/")
    
    # Recomendaciones
    print("\n" + "="*80)
    print("RECOMENDACIONES")
    print("="*80)
    
    best_overall = results_df.loc[results_df['total_return_pct'].idxmax()]
    print(f"\n🏆 Mejor retorno overall: {best_overall['ticker']} ({best_overall['strategy']}) - {best_overall['total_return_pct']:.2f}%")
    
    best_sharpe = results_df.loc[results_df['sharpe_ratio'].idxmax()]
    print(f"🏆 Mejor Sharpe ratio: {best_sharpe['ticker']} ({best_sharpe['strategy']}) - {best_sharpe['sharpe_ratio']:.2f}")
    
    best_risk_adj = results_df.loc[results_df['outperformance_points'].idxmax()]
    print(f"🏆 Mejor vs Buy&Hold: {best_risk_adj['ticker']} ({best_risk_adj['strategy']}) - {best_risk_adj['outperformance_points']:+.2f} pts")

else:
    print("\n⚠️ No se pudieron ejecutar backtests (no hay datos disponibles)")
    print("   Agrega más datasets a data/daily/ y vuelve a ejecutar")

print("\n" + "="*80)
print("MULTI-ASSET BACKTESTING COMPLETADO")
print("="*80)