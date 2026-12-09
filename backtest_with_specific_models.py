#!/usr/bin/env python3
"""
Backtesting con Modelos Específicos por Activo
================================================
Compara estrategias v4 y v7 usando:
1. Modelo base (entrenado solo con SPY) - baseline actual
2. Modelo específico del activo - nuevo approach

Objetivo: Ver si los modelos específicos mejoran la performance
"""

import pandas as pd
import numpy as np
import torch
import torch.nn as nn
from pathlib import Path
import json
import warnings
warnings.filterwarnings('ignore')

print("="*80)
print("BACKTESTING CON MODELOS ESPECÍFICOS POR ACTIVO")
print("="*80)
print("Comparando: Modelo Base (SPY) vs Modelos Específicos\n")

# ============================================================================
# 1. CARGAR ARQUITECTURA Y MODELOS
# ============================================================================

class MambaTimeSeriesModel(nn.Module):
    """Arquitectura simplificada que coincide con entrenamiento"""
    
    def __init__(self, input_size=1, hidden_size=128, num_layers=3, dropout=0.2):
        super(MambaTimeSeriesModel, self).__init__()
        
        self.input_proj = nn.Linear(input_size, hidden_size)
        self.state_transition = nn.Linear(hidden_size, hidden_size)
        self.output_proj = nn.Linear(hidden_size, 1)
        self.conv = nn.Conv1d(hidden_size, hidden_size, kernel_size=4, padding='same')
        
        self.gate = nn.Sequential(
            nn.Linear(hidden_size, hidden_size),
            nn.Sigmoid()
        )
        
        self.dropout = nn.Dropout(dropout)
        
    def forward(self, x):
        h = self.input_proj(x)
        h_conv = self.conv(h.transpose(1, 2)).transpose(1, 2)
        h = h + h_conv
        
        gate_values = self.gate(h)
        state = self.state_transition(h) * gate_values
        state = self.dropout(state)
        
        output = self.output_proj(state[:, -1, :])
        return output

def load_base_model():
    """Cargar modelo base entrenado solo con SPY (arquitectura original)"""
    model_path = Path("results/mamba_cpu_evaluation/mamba_model.pth")
    
    if not model_path.exists():
        raise FileNotFoundError(f"Modelo base no encontrado: {model_path}")
    
    checkpoint = torch.load(model_path, map_location='cpu', weights_only=False)
    
    # El modelo base usa arquitectura SimpleMambaTimeSeries original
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
    
    model = SimpleMambaTimeSeries()
    model.load_state_dict(checkpoint['model_state_dict'])
    model.eval()
    
    mean = float(checkpoint['mean'])
    std = float(checkpoint['std'])
    
    return model, mean, std

def load_specific_model(ticker):
    """Cargar modelo específico del activo"""
    model_dir = Path(f"models/mamba_multi_asset/{ticker.lower()}")
    model_path = model_dir / 'model.pth'
    
    if not model_path.exists():
        raise FileNotFoundError(f"Modelo específico no encontrado para {ticker}")
    
    checkpoint = torch.load(model_path, map_location='cpu', weights_only=False)
    
    config = checkpoint['config']
    model = MambaTimeSeriesModel(
        hidden_size=config['hidden_size'],
        num_layers=config['num_layers'],
        dropout=config.get('dropout', 0.2)
    )
    
    model.load_state_dict(checkpoint['model_state_dict'])
    model.eval()
    
    normalization = checkpoint['normalization']
    mean = float(normalization['mean'])
    std = float(normalization['std'])
    
    return model, mean, std

# ============================================================================
# 2. FUNCIONES DE PREDICCIÓN Y SEÑALES
# ============================================================================

def predict_price(model, prices, mean, std, context_length=60):
    """Predecir próximo precio"""
    if len(prices) < context_length:
        return None
    
    normalized = (prices[-context_length:] - mean) / std
    
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
        pred_normalized = model(input_tensor).item()
    
    predicted_price = pred_normalized * std + mean
    return predicted_price

def calculate_indicators(prices):
    """Calcular indicadores técnicos"""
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

def generate_signal_v4(prices, model, mean, std):
    """Estrategia v4.0 - Conservadora (sin leverage)"""
    
    current_price = prices[-1]
    predicted_price = predict_price(model, prices, mean, std)
    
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

def generate_signal_v7(prices, model, mean, std):
    """Estrategia v7.0 - Agresiva (leverage 3x condicional)"""
    
    current_price = prices[-1]
    predicted_price = predict_price(model, prices, mean, std)
    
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

# ============================================================================
# 3. FUNCIÓN DE BACKTESTING COMPARATIVO
# ============================================================================

def run_backtest_comparison(ticker, data_path, capital_inicial=100000):
    """Ejecuta backtesting comparando modelo base vs específico"""
    
    print(f"\n{'='*80}")
    print(f"Backtesting Comparativo: {ticker}")
    print(f"{'='*80}")
    
    # Cargar datos
    df = pd.read_parquet(data_path) if data_path.endswith('.parquet') else pd.read_csv(data_path)
    
    if 'Close' not in df.columns:
        print(f"✗ Error: No 'Close' column in {ticker}")
        return None
    
    test_df = df.tail(1260).copy()
    prices = test_df['Close'].values
    
    print(f"Período: {test_df.index[0]} to {test_df.index[-1]}")
    print(f"Días: {len(prices)}")
    
    # Cargar ambos modelos
    try:
        base_model, base_mean, base_std = load_base_model()
        specific_model, spec_mean, spec_std = load_specific_model(ticker)
        
        print(f"✓ Modelo base cargado (SPY)")
        print(f"✓ Modelo específico {ticker} cargado")
        
    except FileNotFoundError as e:
        print(f"✗ Error cargando modelos: {e}")
        return None
    
    results = {}
    
    # Ejecutar con ambos modelos y ambas estrategias
    for model_name, model, mean, std in [
        ('base', base_model, base_mean, base_std),
        ('specific', specific_model, spec_mean, spec_std)
    ]:
        for strategy_name, strategy_func in [('v4', generate_signal_v4), ('v7', generate_signal_v7)]:
            
            print(f"\n🔄 Probando {model_name.upper()} + {strategy_name.upper()}...")
            
            capital_actual = capital_inicial
            acciones = 0
            precio_entrada_promedio = 0
            deuda = 0
            
            trades = []
            daily_values = []
            
            start_idx = 60
            
            for i in range(start_idx, len(prices)):
                current_price = prices[i]
                current_date = test_df.index[i]
                
                historical_prices = prices[:i]
                
                # Generar señal con el modelo actual
                signal_data = strategy_func(historical_prices, model, mean, std)
                
                target_allocation = signal_data['allocation']
                confidence = signal_data['confidence']
                
                # Aplicar leverage para v7
                if strategy_name == 'v7':
                    if acciones > 0 and precio_entrada_promedio > 0:
                        unrealized_pnl_pct = (current_price - precio_entrada_promedio) / precio_entrada_promedio
                        tech = calculate_indicators(historical_prices)
                        
                        if (unrealized_pnl_pct > 0.01 and 
                            target_allocation < 0.70 and 
                            tech['volatility'] < 0.30):
                            effective_allocation = min(target_allocation * 3, 2.0)
                        else:
                            effective_allocation = target_allocation
                    else:
                        effective_allocation = target_allocation
                else:
                    effective_allocation = target_allocation
                
                portfolio_value = capital_actual + (acciones * current_price) - deuda
                current_allocation = (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
                
                rebalance_threshold = 0.05 + (1 - confidence) * 0.05
                
                if abs(effective_allocation - current_allocation) > rebalance_threshold:
                    
                    if effective_allocation > current_allocation:
                        dollars_to_invest = portfolio_value * (effective_allocation - current_allocation)
                        
                        if dollars_to_invest > 0:
                            available_capital = min(dollars_to_invest, capital_actual)
                            borrowed_amount = max(0, dollars_to_invest - available_capital)
                            
                            if borrowed_amount > 0 and strategy_name == 'v7':
                                deuda += borrowed_amount
                            
                            new_shares = dollars_to_invest / current_price
                            
                            total_cost = (acciones * precio_entrada_promedio) + dollars_to_invest
                            acciones += new_shares
                            if acciones > 0:
                                precio_entrada_promedio = total_cost / acciones
                            
                            capital_actual -= available_capital
                    
                    else:
                        shares_to_sell = acciones * (current_allocation - effective_allocation) / current_allocation
                        
                        if shares_to_sell > 0 and shares_to_sell <= acciones:
                            proceeds = shares_to_sell * current_price
                            
                            acciones -= shares_to_sell
                            capital_actual += proceeds
                            
                            if strategy_name == 'v7' and deuda > 0:
                                payment = min(proceeds * 0.5, deuda)
                                deuda -= payment
                                capital_actual -= payment
                
                if strategy_name == 'v7' and deuda > 0:
                    interes_diario = deuda * (0.06 / 252)
                    deuda += interes_diario
                
                portfolio_value = capital_actual + (acciones * current_price) - deuda
                daily_values.append({
                    'date': current_date,
                    'portfolio_value': portfolio_value,
                    'cash': capital_actual,
                    'shares': acciones,
                    'debt': deuda if strategy_name == 'v7' else 0,
                    'allocation': (acciones * current_price) / portfolio_value if portfolio_value > 0 else 0
                })
            
            # Métricas finales
            valor_final = capital_actual + (acciones * prices[-1]) - deuda
            retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100
            
            daily_values_df = pd.DataFrame(daily_values)
            daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
            daily_values_df = daily_values_df.set_index('date')
            
            daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()
            sharpe_ratio = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0
            
            cumulative_max = daily_values_df['portfolio_value'].expanding().max()
            drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
            max_drawdown = drawdown.min() * 100
            
            # Buy & Hold comparison
            precio_inicial_bh = prices[start_idx]
            precio_final_bh = prices[-1]
            retorno_bh = ((precio_final_bh - precio_inicial_bh) / precio_inicial_bh) * 100
            
            key = f"{model_name}_{strategy_name}"
            results[key] = {
                'ticker': ticker,
                'model_type': model_name,
                'strategy': strategy_name,
                'initial_capital': capital_inicial,
                'final_capital': valor_final,
                'total_return_pct': retorno_total,
                'sharpe_ratio': sharpe_ratio,
                'max_drawdown_pct': max_drawdown,
                'num_trades': len(trades),
                'buy_hold_return_pct': retorno_bh,
                'outperformance_points': retorno_total - retorno_bh
            }
            
            print(f"   ✓ Retorno: {retorno_total:.2f}% | Sharpe: {sharpe_ratio:.2f} | Max DD: {max_drawdown:.2f}%")
    
    return results

# ============================================================================
# 4. EJECUTAR COMPARACIÓN PARA MÚLTIPLES ACTIVOS
# ============================================================================

assets_to_test = [
    {'ticker': 'SPY', 'path': 'data/daily/spy_daily.parquet'},
    {'ticker': 'QQQ', 'path': 'data/daily/qqq_daily.parquet'},
    {'ticker': 'NVDA', 'path': 'data/daily/nvda_daily.parquet'},
    {'ticker': 'META', 'path': 'data/daily/meta_daily.parquet'},
    {'ticker': 'AAPL', 'path': 'data/daily/aapl_daily.parquet'},
]

print(f"\nActivos a probar: {len(assets_to_test)}")

all_results = []

for asset in assets_to_test:
    ticker = asset['ticker']
    path = asset['path']
    
    if not Path(path).exists():
        print(f"\n⚠️ Saltando {ticker}: archivo no encontrado ({path})")
        continue
    
    results = run_backtest_comparison(ticker, path)
    if results:
        all_results.extend(results.values())

# ============================================================================
# 5. ANÁLISIS COMPARATIVO FINAL
# ============================================================================

if all_results:
    print("\n" + "="*80)
    print("ANÁLISIS COMPARATIVO FINAL")
    print("="*80)
    
    results_df = pd.DataFrame(all_results)
    
    # Mostrar tabla comparativa
    print("\n📊 TABLA COMPARATIVA:")
    print(results_df[['ticker', 'model_type', 'strategy', 'total_return_pct', 
                      'sharpe_ratio', 'max_drawdown_pct']].to_string(index=False))
    
    # Análisis por activo
    print("\n" + "="*80)
    print("COMPARACIÓN POR ACTIVO: Base vs Specific")
    print("="*80)
    
    for ticker in results_df['ticker'].unique():
        ticker_data = results_df[results_df['ticker'] == ticker]
        
        print(f"\n{ticker}:")
        print("-" * 80)
        
        for _, row in ticker_data.iterrows():
            marker = "⭐" if row['total_return_pct'] > 50 else ""
            print(f"  {row['model_type']:>10} + {row['strategy']}: "
                  f"{row['total_return_pct']:>7.2f}% | Sharpe: {row['sharpe_ratio']:.2f} | "
                  f"Max DD: {row['max_drawdown_pct']:.2f}% {marker}")
    
    # Guardar resultados
    output_dir = Path("results/backtest_specific_models")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    results_df.to_csv(output_dir / "comparison_results.csv", index=False)
    
    with open(output_dir / "summary.json", 'w') as f:
        json.dump(all_results, f, indent=2)
    
    print(f"\n✓ Resultados guardados en {output_dir}/")
    
    # Recomendaciones finales
    print("\n" + "="*80)
    print("RECOMENDACIONES FINALES")
    print("="*80)
    
    best_overall = results_df.loc[results_df['total_return_pct'].idxmax()]
    print(f"\n🏆 Mejor combinación overall: {best_overall['ticker']} "
          f"({best_overall['model_type']} + {best_overall['strategy']}) - "
          f"{best_overall['total_return_pct']:.2f}%")
    
    # Comparar base vs specific para cada activo
    print("\n💡 ¿Mejoraron los modelos específicos?")
    for ticker in results_df['ticker'].unique():
        ticker_data = results_df[results_df['ticker'] == ticker]
        
        base_best = ticker_data[ticker_data['model_type'] == 'base']['total_return_pct'].max()
        specific_best = ticker_data[ticker_data['model_type'] == 'specific']['total_return_pct'].max()
        
        improvement = specific_best - base_best
        
        if improvement > 5:
            print(f"  {ticker}: ✅ SÍ mejoró (+{improvement:.2f} pts)")
        elif improvement > 0:
            print(f"  {ticker}: ⚠️ Ligera mejora (+{improvement:.2f} pts)")
        else:
            print(f"  {ticker}: ❌ NO mejoró ({improvement:.2f} pts)")

else:
    print("\n⚠️ No se pudieron ejecutar comparaciones")

print("\n" + "="*80)
print("BACKTESTING CON MODELOS ESPECÍFICOS COMPLETADO")
print("="*80)