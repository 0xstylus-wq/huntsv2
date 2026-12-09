#!/usr/bin/env python3
"""
Cargar y Usar Modelos Mamba Multi-Asset
========================================
Script para cargar modelos entrenados y hacer predicciones
para cualquier activo específico

Uso:
    python3 load_and_use_mamba_models.py --ticker SPY --days 60
"""

import pandas as pd
import numpy as np
import torch
import torch.nn as nn
from pathlib import Path
import argparse
import json
import warnings
warnings.filterwarnings('ignore')

# ============================================================================
# ARQUITECTURA (DEBE COINCIDIR CON ENTRENAMIENTO)
# ============================================================================

class MambaTimeSeriesModel(nn.Module):
    """Arquitectura simplificada que coincide con entrenamiento"""
    
    def __init__(self, 
                 input_size: int = 1,
                 hidden_size: int = 128,
                 num_layers: int = 3,
                 dropout: float = 0.2):
        super(MambaTimeSeriesModel, self).__init__()
        
        self.hidden_size = hidden_size
        
        # Input projection (simple y efectivo)
        self.input_proj = nn.Linear(input_size, hidden_size)
        
        # State transition
        self.state_transition = nn.Linear(hidden_size, hidden_size)
        self.output_proj = nn.Linear(hidden_size, 1)
        
        # Single convolution layer (más simple que multi-scale)
        self.conv = nn.Conv1d(hidden_size, hidden_size, 
                             kernel_size=4, padding='same')
        
        # Gating mechanism
        self.gate = nn.Sequential(
            nn.Linear(hidden_size, hidden_size),
            nn.Sigmoid()
        )
        
        # Dropout
        self.dropout = nn.Dropout(dropout)
        
    def forward(self, x):
        """Forward pass simplificado"""
        # Proyección a hidden dimension
        h = self.input_proj(x)  # (batch, seq_len, hidden_size)
        
        # Convolution para patrones locales
        h_conv = self.conv(h.transpose(1, 2)).transpose(1, 2)
        h = h + h_conv
        
        # Gating
        gate_values = self.gate(h)
        state = self.state_transition(h) * gate_values
        state = self.dropout(state)
        
        # Output del último timestep
        output = self.output_proj(state[:, -1, :])
        
        return output

# ============================================================================
# CARGAR MODELO ENTRENADO
# ============================================================================

def load_trained_model(ticker: str, models_dir: str = "models/mamba_multi_asset"):
    """Cargar modelo entrenado para un ticker específico"""
    
    model_path = Path(models_dir) / ticker.lower() / 'model.pth'
    metadata_path = Path(models_dir) / ticker.lower() / 'metadata.json'
    
    if not model_path.exists():
        raise FileNotFoundError(
            f"Modelo no encontrado para {ticker} en {model_path}\n"
            f"Ejecuta primero: python3 train_mamba_multi_asset.py"
        )
    
    # Cargar checkpoint
    checkpoint = torch.load(model_path, map_location='cpu', weights_only=False)
    
    # Reconstruir modelo desde config
    config = checkpoint['config']
    model = MambaTimeSeriesModel(
        hidden_size=config['hidden_size'],
        num_layers=config['num_layers'],
        dropout=config.get('dropout', 0.2)
    )
    
    model.load_state_dict(checkpoint['model_state_dict'])
    model.eval()
    
    # Extraer normalización
    normalization = checkpoint['normalization']
    mean = normalization['mean']
    std = normalization['std']
    
    # Cargar metadata si existe
    metadata = {}
    if metadata_path.exists():
        with open(metadata_path, 'r') as f:
            metadata = json.load(f)
    
    print(f"✓ Modelo cargado para {ticker}")
    print(f"  Parámetros: {sum(p.numel() for p in model.parameters()):,}")
    print(f"  Normalización: mean={mean:.2f}, std={std:.2f}")
    
    if 'final_metrics' in metadata:
        metrics = metadata['final_metrics']
        print(f"  Métricas de entrenamiento:")
        print(f"    MAE: ${metrics['mae']:.2f}")
        print(f"    Directional Accuracy: {metrics['directional_accuracy']:.1f}%")
        print(f"    R² Score: {metrics['r2_score']:.3f}")
    
    return model, mean, std, metadata

# ============================================================================
# HACER PREDICCIONES
# ============================================================================

def predict_next_price(model, 
                       prices,  # Removí type hint estricto
                       mean: float, 
                       std: float,
                       context_length: int = 60) -> float:
    """Hacer predicción del próximo precio"""
    
    # Convertir a numpy array si no lo es
    if not isinstance(prices, np.ndarray):
        prices = np.asarray(prices)
    
    # Aplanar si es necesario (por si viene como matriz 2D)
    if prices.ndim > 1:
        prices = prices.flatten()
    
    # Verificar que tenemos suficientes datos
    num_prices = len(prices)
    if num_prices < context_length:
        raise ValueError(f"Se necesitan al menos {context_length} días de histórico, got {num_prices}")
    
    # Normalizar los últimos context_length precios
    recent_prices = prices[-context_length:]
    normalized = (recent_prices - mean) / std
    
    # Predecir
    with torch.no_grad():
        input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
        prediction_normalized = model(input_tensor).item()
    
    # Desnormalizar
    predicted_price = prediction_normalized * std + mean
    
    return predicted_price

def predict_multiple_steps(model,
                          prices: np.ndarray,
                          mean: float, 
                          std: float,
                          num_predictions: int = 5,
                          context_length: int = 60) -> List[float]:
    """Predecir múltiples pasos hacia adelante"""
    
    predictions = []
    
    # Asegurarse de que prices es un array numpy 1D
    if isinstance(prices, pd.Series):
        prices = prices.values
    elif not isinstance(prices, np.ndarray):
        prices = np.array(list(prices))
    
    # Tomar solo los últimos context_length para empezar
    current_window = list(prices[-context_length:])
    
    for i in range(num_predictions):
        # Convertir a numpy array para la predicción
        prices_array = np.array(current_window, dtype=np.float64)
        
        if len(prices_array) < context_length:
            raise ValueError(f"Se necesitan al menos {context_length} días, got {len(prices_array)}")
            
        # Hacer predicción
        with torch.no_grad():
            normalized = (prices_array - mean) / std
            input_tensor = torch.FloatTensor([normalized]).unsqueeze(-1)
            prediction_normalized = model(input_tensor).item()
        
        predicted_price = prediction_normalized * std + mean
        predictions.append(predicted_price)
        
        # Agregar predicción y mantener solo las últimas context_length
        current_window.append(predicted_price)
        if len(current_window) > context_length:
            current_window = current_window[-context_length:]
    
    return predictions

# ============================================================================
# ANÁLISIS COMPLETO CON PREDICCIONES
# ============================================================================

def analyze_asset(ticker: str, 
                  data_path: str,
                  models_dir: str = "models/mamba_multi_asset",
                  forecast_days: int = 5):
    """Análisis completo de un activo con predicciones"""
    
    print("\n" + "="*80)
    print(f"ANÁLISIS: {ticker}")
    print("="*80)
    
    # Cargar modelo
    model, mean, std, metadata = load_trained_model(ticker, models_dir)
    
    # Cargar datos
    df = pd.read_parquet(data_path) if data_path.endswith('.parquet') else pd.read_csv(data_path)
    prices = df['Close'].values
    
    print(f"\n📊 DATOS HISTÓRICOS:")
    print(f"  Período: {df.index[0]} to {df.index[-1]}")
    print(f"  Días disponibles: {len(prices)}")
    print(f"  Precio actual: ${prices[-1]:.2f}")
    print(f"  Rango 52 semanas: ${np.min(prices[-252:]):.2f} - ${np.max(prices[-252:]):.2f}")
    
    # Hacer predicción
    print(f"\n🔮 PREDICCIONES ({forecast_days} días):")
    predictions = predict_multiple_steps(model, prices, mean, std, forecast_days)
    
    current_price = prices[-1]
    for i, pred in enumerate(predictions, 1):
        change_pct = ((pred - current_price) / current_price) * 100
        print(f"  Día +{i}: ${pred:.2f} ({change_pct:+.2f}%)")
    
    # Señal de trading simple basada en predicción
    avg_prediction = np.mean(predictions)
    expected_return = ((avg_prediction - current_price) / current_price) * 100
    
    print(f"\n💡 SEÑAL DE TRADING:")
    if expected_return > 2:
        signal = "🟢 STRONG BUY"
    elif expected_return > 1:
        signal = "🟢 BUY"
    elif expected_return > 0.5:
        signal = "⚪ WEAK BUY"
    elif expected_return < -2:
        signal = "🔴 STRONG SELL"
    elif expected_return < -1:
        signal = "🔴 SELL"
    elif expected_return < -0.5:
        signal = "⚪ WEAK SELL"
    else:
        signal = "⚪ HOLD"
    
    print(f"  Retorno esperado promedio: {expected_return:+.2f}%")
    print(f"  Señal: {signal}")
    
    return {
        'ticker': ticker,
        'current_price': float(current_price),
        'predictions': [float(p) for p in predictions],
        'expected_return_pct': float(expected_return),
        'signal': signal
    }

# ============================================================================
# MAIN - CLI INTERFACE
# ============================================================================

if __name__ == "__main__":
    
    parser = argparse.ArgumentParser(description='Cargar y usar modelos Mamba entrenados')
    parser.add_argument('--ticker', type=str, required=True, help='Ticker del activo (ej: SPY)')
    parser.add_argument('--data-path', type=str, default=None, 
                       help='Ruta a los datos (default: data/daily/{ticker}_daily.parquet)')
    parser.add_argument('--models-dir', type=str, default='models/mamba_multi_asset',
                       help='Directorio de modelos entrenados')
    parser.add_argument('--forecast-days', type=int, default=5,
                       help='Número de días a predecir')
    
    args = parser.parse_args()
    
    # Determinar ruta de datos
    if args.data_path is None:
        args.data_path = f"data/daily/{args.ticker.lower()}_daily.parquet"
    
    # Ejecutar análisis
    try:
        result = analyze_asset(
            ticker=args.ticker,
            data_path=args.data_path,
            models_dir=args.models_dir,
            forecast_days=args.forecast_days
        )
        
        print("\n" + "="*80)
        print("ANÁLISIS COMPLETADO")
        print("="*80)
        
    except FileNotFoundError as e:
        print(f"\n❌ ERROR: {e}")
        exit(1)
    except Exception as e:
        print(f"\n❌ ERROR inesperado: {e}")
        import traceback
        traceback.print_exc()
        exit(1)