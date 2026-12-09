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

def load_specific_model(ticker):
    """Cargar modelo específico del activo.

    FIX (auditoría 001 v2, P1.1): también devuelve el corte temporal del
    checkpoint para que el comparador pueda operar SOLO sobre ruedas posteriores
    al último dato visto por train/val del modelo.
    """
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

    # FIX P1.1: extraer el corte temporal del checkpoint (obligatorio)
    temporal_split = checkpoint.get('temporal_split')
    if not temporal_split or not temporal_split.get('disjoint_verified'):
        raise ValueError(
            f"Checkpoint de {ticker} no tiene corte temporal verificable "
            f"(temporal_split={temporal_split}). Re-entrenar con el pipeline corregido."
        )

    return model, mean, std, temporal_split


def load_base_model():
    """Cargar modelo base entrenado solo con SPY (arquitectura original).

    FIX (auditoría 001 v2, P1.1): el checkpoint base NO guarda corte temporal
    (evaluate_mamba_correct.py no lo preservó). Devolvemos None como cuarto
    valor; el comparador aplicará la regla conservadora: ventana de evaluación
    común posterior al corte del modelo específico para TODOS los modelos del par.
    """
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

    # FIX (auditoría 001 v3, P1.1): EXIGIR fecha de corte verificable en el base.
    # El checkpoint base original no la guardó; ahora se rechaza con error accionable.
    temporal_split = checkpoint.get('temporal_split')
    if not temporal_split or not temporal_split.get('disjoint_verified'):
        raise ValueError(
            "El checkpoint base (results/mamba_cpu_evaluation/mamba_model.pth) no tiene "
            "corte temporal verificable. Re-entrenar el modelo base con el pipeline que "
            "guarda 'temporal_split' en el checkpoint, o regenerarlo desde un snapshot "
            "con fecha de corte explícita."
        )

    return model, mean, std, temporal_split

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

def load_data_with_dates(data_path):
    """FIX (auditoría 001 v2, P2.3): cargar datos parseando fechas correctamente.

    - CSV: parsear la columna 'Date' como índice temporal (antes quedaba un
      RangeIndex entero y index[i].date() fallaba con AttributeError).
    - Parquet: usar el índice tal cual (ya es temporal en nuestros archivos).
    - Validar fechas ordenadas/únicas y precios finitos ANTES de operar.
    """
    if data_path.endswith('.parquet'):
        df = pd.read_parquet(data_path)
        # FIX (auditoría 001 v3, P2.3): rechazar índices numéricos explícitamente.
        # pd.to_datetime() convertiría enteros en nanosegundos desde epoch y
        # fabricaría fechas falsas (1970-01-01...) que pasan las validaciones.
        if not isinstance(df.index, pd.DatetimeIndex):
            raise ValueError(
                f"Índice del parquet {data_path} no es temporal "
                f"(tipo: {type(df.index).__name__}). Se requiere un índice "
                "DatetimeIndex o una columna 'Date' explícita."
            )
    else:
        df = pd.read_csv(data_path)
        # FIX P2.3: parsear 'Date' como índice temporal
        if 'Date' in df.columns:
            df['Date'] = pd.to_datetime(df['Date'])
            df = df.set_index('Date')
        elif isinstance(df.index, pd.RangeIndex):
            raise ValueError(
                f"CSV {data_path} no tiene columna 'Date' ni índice temporal; "
                "no se puede simular con fechas válidas."
            )
    
    # Validaciones comunes (mismas reglas para CSV y Parquet)
    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError(f"Índice no temporal en {data_path}")
    if not df.index.is_unique:
        raise ValueError(f"Fechas duplicadas en {data_path}")
    if not df.index.is_monotonic_increasing:
        raise ValueError(f"Fechas desordenadas en {data_path}")
    
    required = {'Close'}
    missing_cols = required - set(df.columns)
    if missing_cols:
        raise ValueError(f"Faltan columnas {missing_cols} en {data_path}")
    
    # FIX (auditoría 001 v3, P2.3): precios finitos Y POSITIVOS antes de operar.
    close_vals = pd.to_numeric(df['Close'], errors='coerce')
    if not np.isfinite(close_vals.values).all():
        raise ValueError(f"Valores de Close no finitos en {data_path}")
    if (close_vals <= 0).any():
        raise ValueError(f"Precios de Close no positivos en {data_path}")

    if 'Open' in df.columns:
        open_vals = pd.to_numeric(df['Open'], errors='coerce')
        # Open puede tener NaN solo si la rueda no tiene apertura (se rechaza al ejecutar)
        if np.isfinite(open_vals.values).any() and (open_vals.dropna() <= 0).any():
            raise ValueError(f"Precios de Open no positivos en {data_path}")

    return df


def run_backtest_comparison(ticker, data_path, capital_inicial=100000):
    """Ejecuta backtesting comparando modelo base vs específico"""
    
    print(f"\n{'='*80}")
    print(f"Backtesting Comparativo: {ticker}")
    print(f"{'='*80}")
    
    # Cargar datos (FIX P2.3: fechas parseadas y validadas antes de operar)
    df = load_data_with_dates(data_path)
    
    if 'Close' not in df.columns:
        print(f"✗ Error: No 'Close' column in {ticker}")
        return None
    
    # FIX (auditoría 001 v2, P1.1): aplicar el corte temporal del checkpoint.
    # El modelo específico declara hasta qué índice vio datos en train/val.
    # La ventana de evaluación debe empezar DESPUÉS de ese corte (+contexto).
    test_df_full = df.copy()
    
    # Cargar ambos modelos (FIX P1.1: ahora devuelven también el corte)
    try:
        base_model, base_mean, base_std, base_cutoff = load_base_model()
        specific_model, spec_mean, spec_std, spec_cutoff = load_specific_model(ticker)

        print(f"✓ Modelo base cargado (SPY)")
        print(f"✓ Modelo específico {ticker} cargado")

    except FileNotFoundError as e:
        print(f"✗ Error cargando modelos: {e}")
        return None

    # FIX (auditoría 001 v3, P1.1 + comentario Codex 636ebd7): corte por FECHA
    # CALENDARIO usando la MAYOR fecha entre base y específico. Los índices de un
    # snapshot recortado pueden apuntar a otras fechas; el corte efectivo es
    # calendario, no posicional. cutoff_date se guarda en ambos checkpoints.
    context_length = 60

    def cutoff_date_from(checkpoint_cutoff, ticker_name):
        """Fecha efectiva del último dato visto por train/val (obligatoria)."""
        if not checkpoint_cutoff or not checkpoint_cutoff.get('disjoint_verified'):
            raise ValueError(f"Checkpoint de {ticker_name} sin corte verificable: {checkpoint_cutoff}")
        cutoff_date = checkpoint_cutoff.get('cutoff_date')
        if not cutoff_date:
            raise ValueError(
                f"Checkpoint de {ticker_name} no tiene 'cutoff_date'. "
                "Re-entrenar con el pipeline que guarda la fecha efectiva."
            )
        return pd.Timestamp(cutoff_date)

    spec_cutoff_date = cutoff_date_from(spec_cutoff, ticker)
    base_cutoff_date = cutoff_date_from(base_cutoff, 'base')

    # FIX Codex: prevalece la MAYOR fecha de corte (común a ambos modelos).
    effective_cutoff_date = max(spec_cutoff_date, base_cutoff_date)

    # La ventana de evaluación empieza en la primera rueda POSTERIOR al corte.
    # El historial anterior puede servir de contexto (calentamiento), pero ninguna
    # señal ni fill evaluado puede caer antes del corte.
    eval_mask = test_df_full.index > effective_cutoff_date
    if not eval_mask.any():
        raise ValueError(
            f"No hay ruedas posteriores al corte efectivo {effective_cutoff_date.date()}; "
            f"el snapshot termina en {test_df_full.index[-1].date()}."
        )

    # Índice de inicio: primera rueda post-corte, con calentamiento mínimo garantizado
    first_post_cutoff_idx = int(np.argmax(np.asarray(eval_mask)))
    eval_start = max(first_post_cutoff_idx, context_length)

    if eval_start >= len(test_df_full):
        raise ValueError(
            f"Ventana de evaluación vacía: el corte efectivo es {effective_cutoff_date.date()} "
            f"(idx {first_post_cutoff_idx}), pero el snapshot solo tiene {len(test_df_full)} ruedas. "
            f"Se necesitan al menos {context_length + 2} ruedas post-corte para simular."
        )

    test_df = test_df_full.iloc[eval_start:].copy()
    prices = test_df['Close'].values.astype(float)

    print(f"Período de evaluación: {test_df.index[0]} to {test_df.index[-1]}")
    print(f"Días evaluables (post-corte del modelo): {len(prices)}")
    print(f"Corte aplicado por FECHA: {effective_cutoff_date.date()} "
          f"(base={base_cutoff_date.date()}, específico={spec_cutoff_date.date()}; "
          f"prevalece el más tardío)")
    
    results = {}
    
    # FIX (auditoría P1 #3): ejecución causal.
    # La señal se genera con precios hasta i (cierre de la rueda i), pero la
    # ORDEN se ejecuta en la APERTURA de la rueda siguiente (i+1). El P&L no
    # realizado que activa leverage también usa solo información pasada.
    # FIX (auditoría P2): registrar cada fill y costos explícitos.
    
    has_open = 'Open' in test_df.columns
    
    # FIX (auditoría 001 v4, P2): validar que la ventana tenga suficientes ruedas
    # ANTES de entrar al bucle de simulación. Con menos de start_idx+2 ruedas,
    # el bucle queda vacío o accede a índices fuera de rango.
    min_required = 60 + 2  # start_idx=60 necesita índices hasta 61 inclusive
    if len(test_df) < min_required:
        raise ValueError(
            f"Ventana insuficiente: se necesitan al menos {min_required} ruedas "
            f"post-corte para que exista una apertura ejecutable (hay {len(test_df)}). "
            f"Faltan {min_required - len(test_df)} rueda(s)."
        )
    
    for model_name, model, mean, std in [
        ('base', base_model, base_mean, base_std),
        ('specific', specific_model, spec_mean, spec_std)
    ]:
        for strategy_name, strategy_func in [('v4', generate_signal_v4), ('v7', generate_signal_v7)]:
            
            print(f"\n🔄 Probando {model_name.upper()} + {strategy_name.upper()}...")
            
            capital_actual = capital_inicial
            acciones = 0.0
            precio_entrada_promedio = 0.0
            deuda = 0.0
            
            trades = []          # FIX P2: registro real de fills
            daily_values = []
            total_costs = 0.0    # comisiones + deslizamiento acumulados
            
            COST_BPS = 5         # 5 bps por lado (comisión + slippage) ~ costo retail razonable
            cost_rate = COST_BPS / 10000
            
            start_idx = 60
            
            pending_order = None  # orden generada anoche, se ejecuta hoy en apertura
            
            for i in range(start_idx, len(prices)):
                current_date = test_df.index[i]
                
                # Precio de ejecución: apertura de la rueda actual (FIX causal)
                if has_open and np.isfinite(test_df['Open'].values[i]):
                    execution_price = float(test_df['Open'].values[i])
                else:
                    execution_price = float(prices[i - 1])  # fallback: cierre anterior
                
                # 1) Ejecutar la orden pendiente (generada con datos hasta i-1)
                if pending_order is not None:
                    target_allocation, confidence, leverage_mult = pending_order
                    pending_order = None

                    # FIX (auditoría 001 v2, P2.3): exigir apertura de ejecución válida.
                    # Si falta la apertura, es un error accionable; no simular al cierre anterior.
                    if not has_open or not np.isfinite(test_df['Open'].values[i]):
                        raise ValueError(
                            f"Falta apertura válida en la rueda {current_date} "
                            f"(índice {i}) para ejecutar la orden pendiente."
                        )

                    portfolio_value = capital_actual + acciones * execution_price - deuda
                    current_allocation = (acciones * execution_price) / portfolio_value if portfolio_value > 0 else 0

                    rebalance_threshold = 0.05 + (1 - confidence) * 0.05

                    if abs(target_allocation - current_allocation) > rebalance_threshold:

                        if target_allocation > current_allocation and portfolio_value > 0:
                            # COMPRA
                            # FIX (auditoría 001 v3, P1.2): el costo se calcula sobre el
                            # importe FINALMENTE ejecutado, no sobre el solicitado.
                            dollars_to_invest = portfolio_value * (target_allocation - current_allocation)

                            if dollars_to_invest > 0:
                                # FIX v3-P1.2: en v4 limitar PRIMERO a lo que la caja permite
                                # (principal+costos), y recién después calcular el costo real.
                                if strategy_name != 'v7':
                                    affordable = capital_actual / (1 + cost_rate)
                                    dollars_to_invest = min(dollars_to_invest, affordable)

                                cost = dollars_to_invest * cost_rate  # ← sobre el importe final
                                total_needed = dollars_to_invest + cost

                                available_capital = min(total_needed, capital_actual)
                                borrowed_amount = max(0.0, total_needed - available_capital)

                                if strategy_name != 'v7' and borrowed_amount > 1e-9:
                                    # No debería ocurrir tras el recorte affordable; tolerar
                                    # solo redondeo de coma flotante.
                                    assert borrowed_amount < capital_actual * 1e-9, \
                                        f"v4 endeudó ${borrowed_amount:.6f} inesperadamente"
                                    borrowed_amount = 0.0

                                if borrowed_amount > 0 and strategy_name == 'v7':
                                    deuda += borrowed_amount

                                new_shares = dollars_to_invest / execution_price

                                total_cost_basis = acciones * precio_entrada_promedio + dollars_to_invest
                                acciones += new_shares
                                if acciones > 0:
                                    precio_entrada_promedio = total_cost_basis / acciones

                                # FIX P1.2: descontar de la caja principal+costo efectivamente pagados
                                capital_actual -= available_capital
                                total_costs += cost

                                trades.append({   # fill registrado (FIX v3-P1.2: con ticker/model/strategy)
                                    'ticker': ticker,
                                    'model_type': model_name,
                                    'strategy': strategy_name,
                                    'signal_date': str(pd.Timestamp(test_df.index[i - 1]).date()),
                                    'execution_date': str(pd.Timestamp(current_date).date()),
                                    'action': 'BUY',
                                    'price': execution_price,
                                    'shares': new_shares,
                                    'value': dollars_to_invest,
                                    'cost': cost,
                                    'borrowed': borrowed_amount,
                                    'debt_after': deuda
                                })

                        elif target_allocation < current_allocation and acciones > 0:
                            # VENTA
                            shares_to_sell = min(acciones, acciones * (current_allocation - target_allocation) / max(current_allocation, 1e-9))

                            if shares_to_sell > 0:
                                proceeds = shares_to_sell * execution_price
                                cost = proceeds * cost_rate

                                acciones -= shares_to_sell
                                capital_actual += proceeds - cost   # FIX P1.2: el costo sale de la caja
                                total_costs += cost

                                # Pagar deuda con parte de los proceeds
                                if strategy_name == 'v7' and deuda > 0:
                                    payment = min((proceeds - cost) * 0.5, deuda)
                                    deuda -= payment
                                    capital_actual -= payment

                                trades.append({   # FIX v3-P1.2: con ticker/model/strategy
                                    'ticker': ticker,
                                    'model_type': model_name,
                                    'strategy': strategy_name,
                                    'signal_date': str(pd.Timestamp(test_df.index[i - 1]).date()),
                                    'execution_date': str(pd.Timestamp(current_date).date()),
                                    'action': 'SELL',
                                    'price': execution_price,
                                    'shares': shares_to_sell,
                                    'value': proceeds,
                                    'cost': cost,
                                    'borrowed': 0.0,
                                    'debt_after': deuda
                                })
                
                # 2) Generar la señal para MAÑANA con datos hasta el cierre de HOY (i)
                historical_prices = prices[:i + 1]   # incluye cierre de hoy: legítimo, se ejecutará mañana
                
                signal_data = strategy_func(historical_prices, model, mean, std)
                
                target_allocation = signal_data['allocation']
                confidence = signal_data['confidence']
                
                # Leverage condicional (v7): usa P&L no realizado con precio de HOY
                # pero la orden se ejecutará en la APERTURA de mañana.
                leverage_mult = 1.0
                if strategy_name == 'v7':
                    if acciones > 0 and precio_entrada_promedio > 0:
                        unrealized_pnl_pct = (prices[i] - precio_entrada_promedio) / precio_entrada_promedio
                        tech = calculate_indicators(historical_prices)
                        
                        if (unrealized_pnl_pct > 0.01 and 
                            target_allocation < 0.70 and 
                            tech['volatility'] < 0.30):
                            leverage_mult = 3.0
                
                effective_allocation = min(target_allocation * leverage_mult, 2.0) if strategy_name == 'v7' else target_allocation
                
                pending_order = (effective_allocation, confidence, leverage_mult)
                
                # FIX: capitalizar interés de la deuda ANTES del mark-to-market
                # para que el patrimonio diario y el valor final reconcilien exactos.
                if strategy_name == 'v7' and deuda > 0:
                    interes_diario = deuda * (0.06 / 252)
                    deuda += interes_diario
                
                # 3) Marcar a mercado con el cierre de hoy
                portfolio_value = capital_actual + acciones * prices[i] - deuda
                daily_values.append({
                    'date': current_date,
                    'portfolio_value': portfolio_value,
                    'cash': capital_actual,
                    'shares': acciones,
                    'debt': deuda if strategy_name == 'v7' else 0.0,
                    'allocation': (acciones * prices[i]) / portfolio_value if portfolio_value > 0 else 0.0
                })
            
            # Métricas finales (FIX P2: capital neto de deuda)
            final_price = float(prices[-1])
            valor_final = capital_actual + acciones * final_price - deuda
            retorno_total = ((valor_final - capital_inicial) / capital_inicial) * 100
            
            daily_values_df = pd.DataFrame(daily_values)
            daily_values_df['date'] = pd.to_datetime(daily_values_df['date'])
            daily_values_df = daily_values_df.set_index('date')
            
            # Reconciliación: el último patrimonio diario debe coincidir con valor_final.
            # Tolerancia relativa (1e-6) porque los intereses se capitalizan después
            # del mark-to-market del último día en v7.
            last_daily_value = float(daily_values_df['portfolio_value'].iloc[-1])
            rel_diff = abs(last_daily_value - valor_final) / max(abs(valor_final), 1.0)
            assert rel_diff < 1e-4, \
                f"Reconciliación fallida: daily={last_daily_value} vs final={valor_final} (rel diff={rel_diff:.2e})"
            
            daily_returns = daily_values_df['portfolio_value'].pct_change().dropna()
            sharpe_ratio = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0
            
            cumulative_max = daily_values_df['portfolio_value'].expanding().max()
            drawdown = (daily_values_df['portfolio_value'] - cumulative_max) / cumulative_max
            max_drawdown = drawdown.min() * 100
            
            # Buy & Hold comparison — FIX (auditoría 001 v3, P2.2 + Codex 636ebd7 [P2]):
            # alineado EXACTAMENTE con la estrategia:
            # - entra en la primera APERTURA en que la estrategia podría ejecutar una
            #   orden: señal al cierre de i=start_idx → fill posible en Open[start_idx+1]
            # - MISMA convención de salida: marca a mercado al último cierre (sin venta),
            #   igual que valor_final de la estrategia. Solo se cobra el costo de entrada.
            # - FIX Codex [P3]: misma fórmula de comisión que la estrategia:
            #   principal = capital/(1+cost_rate), no capital*(1-cost_rate)
            first_executable_open = start_idx + 1

            if has_open and np.isfinite(test_df['Open'].values[first_executable_open]):
                bh_entry_price = float(test_df['Open'].values[first_executable_open])
            else:
                raise ValueError(
                    f"Falta apertura ejecutable en la rueda {test_df.index[first_executable_open]} "
                    "para alinear el benchmark con la estrategia."
                )

            # FIX v3-P2.2: marca a mercado (misma convención que valor_final de la estrategia)
            bh_exit_price = float(prices[-1])

            # FIX Codex [P3]: MISMA fórmula de comisión que la estrategia.
            # La estrategia compra principal = capital/(1+cost_rate) y paga el costo
            # sobre ese principal. El benchmark debe usar idéntica convención:
            # retorno = (exit / (entry * (1 + cost_rate)) - 1) ... no: 
            # la estrategia invierte affordable=capital/(1+r), paga cost=affordable*r,
            # patrimonio final = capital - affordable*(1+r) + acciones*exit
            #             = exit/entry * affordable... normalizando por capital:
            # ret_est = (affordable/entry)*exit/capital - ... 
            # Fórmula equivalente con posición completa: 
            # ret = (exit * affordable) / (capital) - 1 donde affordable=capital/(1+r)
            #     → ret = exit/(entry*(1+r)) - 1 si entry=precio y se invierte todo.
            # Para igualar exactamente: usar principal/(1+cost) en el denominador.
            retorno_bh = ((bh_exit_price / (bh_entry_price * (1 + cost_rate))) - 1) * 100
            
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
                'num_trades': len(trades),   # FIX P2: ahora es real
                'total_costs': total_costs,
                'final_debt': deuda if strategy_name == 'v7' else 0.0,
                'buy_hold_return_pct': retorno_bh,
                'outperformance_points': retorno_total - retorno_bh
            }
            
            print(f"   ✓ Retorno: {retorno_total:.2f}% | Sharpe: {sharpe_ratio:.2f} | "
                  f"Max DD: {max_drawdown:.2f}% | Trades: {len(trades)} | Costos: ${total_costs:,.0f}")
            
            # FIX P1.2/P2.1: adjuntar los fills al resultado para exportarlos
            results[key]['_fills'] = trades
    
    return results

# ============================================================================
# 4. EJECUTAR COMPARACIÓN PARA MÚLTIPLES ACTIVOS (FIX auditoría P1 #4: fail-fast)
# ============================================================================

def main():
    """CLI principal con verificación de insumos y código de salida correcto"""
    
    import sys
    
    assets_to_test = [
        {'ticker': 'SPY', 'path': 'data/daily/spy_daily.parquet'},
        {'ticker': 'QQQ', 'path': 'data/daily/qqq_daily.parquet'},
        {'ticker': 'NVDA', 'path': 'data/daily/nvda_daily.parquet'},
        {'ticker': 'META', 'path': 'data/daily/meta_daily.parquet'},
        {'ticker': 'AAPL', 'path': 'data/daily/aapl_daily.parquet'},
    ]
    
    # FIX P1 #4: verificar TODOS los insumos antes de ejecutar nada
    missing = []
    for asset in assets_to_test:
        if not Path(asset['path']).exists():
            missing.append(f"datos {asset['ticker']}: {asset['path']}")
    
    base_model_path = Path("results/mamba_cpu_evaluation/mamba_model.pth")
    if not base_model_path.exists():
        missing.append(f"modelo base: {base_model_path}")
    
    for asset in assets_to_test:
        model_path = Path(f"models/mamba_multi_asset/{asset['ticker'].lower()}/model.pth")
        if not model_path.exists():
            missing.append(f"modelo específico {asset['ticker']}: {model_path}")
    
    if missing:
        print("\n❌ ERROR: faltan insumos obligatorios. Nada se ejecutó.")
        for m in missing:
            print(f"   - {m}")
        print("\nEjecuta primero el entrenamiento y descarga de datos,")
        print("o pasa rutas explícitas editando assets_to_test.")
        sys.exit(1)  # FIX P1 #4: código de salida != 0 si no se pudo ejecutar
    
    print(f"\nActivos a probar: {len(assets_to_test)}")
    
    all_results = []
    all_fills = []  # FIX P1.2/P2.1: detalle de fills para reconciliación desde el informe
    failed_assets = []
    
    for asset in assets_to_test:
        ticker = asset['ticker']
        path = asset['path']
        
        try:
            results = run_backtest_comparison(ticker, path)
            if results:
                # Separar fills del resto para exportarlos aparte
                for key, res in results.items():
                    fills = res.pop('_fills', [])
                    all_fills.extend(fills)
                all_results.extend(results.values())
            else:
                failed_assets.append(ticker)
        except Exception as e:
            print(f"\n❌ Error en {ticker}: {e}")
            failed_assets.append(ticker)
    
    # FIX (auditoría 001 v2, P2.1): exigir las 4 combinaciones por ticker antes
    # de actualizar los informes. Ante cualquier faltante: código != 0, identificar
    # fallos y CONSERVAR los archivos anteriores (no sobrescribir).
    expected_per_ticker = 4  # base_v4, base_v7, specific_v4, specific_v7
    incomplete = []
    for asset in assets_to_test:
        ticker = asset['ticker']
        n_results = sum(1 for r in all_results if r['ticker'] == ticker)
        if n_results < expected_per_ticker:
            incomplete.append(f"{ticker}: {n_results}/{expected_per_ticker} combinaciones")

    if not all_results or incomplete:
        print("\n❌ ERROR: corrida incompleta. NO se actualizaron los informes.")
        if not all_results:
            print("   Ninguna comparación se ejecutó correctamente.")
        for inc in incomplete:
            print(f"   - {inc}")
        if failed_assets:
            print(f"   Activos fallidos: {', '.join(failed_assets)}")
        sys.exit(1)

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
                          'sharpe_ratio', 'max_drawdown_pct', 'num_trades']].to_string(index=False))
        
        # Análisis por activo: FIX auditoría P2 — comparar base vs específico
        # POR LA MISMA REGLA (misma estrategia), no eligiendo máximos retrospectivos.
        print("\n" + "="*80)
        print("COMPARACIÓN POR ACTIVO Y ESTRATEGIA (misma regla, mismos costos)")
        print("="*80)
        
        for ticker in results_df['ticker'].unique():
            ticker_data = results_df[results_df['ticker'] == ticker]
            
            print(f"\n{ticker}:")
            print("-" * 80)
            
            for strategy in ['v4', 'v7']:
                strat_data = ticker_data[ticker_data['strategy'] == strategy]
                base_row = strat_data[strat_data['model_type'] == 'base']
                spec_row = strat_data[strat_data['model_type'] == 'specific']
                
                if len(base_row) > 0 and len(spec_row) > 0:
                    base_ret = float(base_row['total_return_pct'].iloc[0])
                    spec_ret = float(spec_row['total_return_pct'].iloc[0])
                    diff = spec_ret - base_ret
                    
                    winner = "specific" if diff > 0 else "base"
                    print(f"  {strategy}: base={base_ret:>7.2f}% | specific={spec_ret:>7.2f}% | "
                          f"diff={diff:>+7.2f} pts → gana {winner}")
        
        # Guardar resultados (FIX auditoría 001 v2 P1.2/P2.1: incluir detalle de fills)
        output_dir = Path("results/backtest_specific_models")
        output_dir.mkdir(parents=True, exist_ok=True)
        
        results_df.to_csv(output_dir / "comparison_results.csv", index=False)
        
        with open(output_dir / "summary.json", 'w') as f:
            json.dump(all_results, f, indent=2)
        
        # FIX P1.2/P2.1: exponer el detalle de fills y movimientos de deuda por corrida
        # para poder reconciliar caja, posición, deuda, costos e intereses desde el informe.
        if all_fills:
            fills_df = pd.DataFrame(all_fills)
            fills_df.to_csv(output_dir / "fills_detail.csv", index=False)
        
        print(f"\n✓ Resultados guardados en {output_dir}/")
        
        # Resumen honesto vs Buy & Hold (FIX auditoría P2)
        print("\n" + "="*80)
        print("RESUMEN VS BUY & HOLD (con costos)")
        print("="*80)
        
        n_supera = (results_df['outperformance_points'] > 0).sum()
        print(f"\nCombinaciones que superan su Buy & Hold: {n_supera} de {len(results_df)}")
        
        if failed_assets:
            print(f"\n⚠️ Activos fallidos: {', '.join(failed_assets)}")
    
    else:
        print("\n❌ No se pudo ejecutar ninguna comparación")
        sys.exit(1)

if __name__ == "__main__":
    main()

print("\n" + "="*80)
print("BACKTESTING CON MODELOS ESPECÍFICOS COMPLETADO")
print("="*80)