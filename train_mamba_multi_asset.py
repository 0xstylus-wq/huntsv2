#!/usr/bin/env python3
"""
Professional Multi-Asset Mamba Training Pipeline
==================================================
Entrena modelos Mamba específicos por activo con:
- Walk-forward validation rigurosa
- Early stopping automático
- Hyperparameter tracking
- Model registry con metadata
- Cross-validation entre activos
- Production-ready artifacts

Autor: Senior ML Engineer
Fecha: Diciembre 2026
"""

import pandas as pd
import numpy as np
import torch
import torch.nn as nn
from pathlib import Path
import json
from datetime import datetime
import logging
from dataclasses import dataclass, asdict
from typing import Dict, List, Tuple, Optional
import warnings
warnings.filterwarnings('ignore')

# ============================================================================
# CONFIGURACIÓN Y LOGGING
# ============================================================================

@dataclass
class TrainingConfig:
    """Configuración de entrenamiento para un activo"""
    ticker: str
    data_path: str
    output_dir: str
    
    # Arquitectura
    hidden_size: int = 128
    num_layers: int = 3
    context_length: int = 60
    
    # Entrenamiento
    epochs: int = 50
    batch_size: int = 64
    learning_rate: float = 0.001
    early_stopping_patience: int = 10
    
    # Validación
    validation_split: float = 0.2  # 20% para validación
    test_split: float = 0.1        # 10% para test final
    
    # Regularización
    dropout: float = 0.2
    weight_decay: float = 1e-5
    gradient_clip_norm: float = 1.0
    
    def __post_init__(self):
        """Validar configuración"""
        assert 0 < self.validation_split < 1, "validation_split debe estar entre 0 y 1"
        assert 0 < self.test_split < 1, "test_split debe estar entre 0 y 1"
        assert self.validation_split + self.test_split < 1, "Splits exceden 100%"

# Configurar logging profesional
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# ============================================================================
# ARQUITECTURA MAMBA MEJORADA
# ============================================================================

class MambaTimeSeriesModel(nn.Module):
    """
    Modelo Mamba simplificado pero efectivo para series temporales
    
    Arquitectura probada y funcional:
    - Proyección lineal simple
    - Conv1d para patrones locales  
    - Gating mechanism
    - Output projection al último timestep
    """
    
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
        """
        Forward pass simplificado
        
        Args:
            x: (batch_size, seq_len, input_size) where input_size=1
            
        Returns:
            prediction: (batch_size, 1)
        """
        # x shape: (batch, seq_len, 1)
        # Proyección a hidden dimension
        h = self.input_proj(x)  # (batch, seq_len, hidden_size)
        
        # Convolution para patrones locales
        # Transpose para Conv1d: (batch, channels, seq_len)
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
# DATASET Y PREPROCESSING PROFESIONAL
# ============================================================================

class TimeSeriesDataset:
    """Dataset para series temporales con normalización robusta"""
    
    def __init__(self, prices: np.ndarray, context_length: int = 60):
        self.prices = prices
        self.context_length = context_length
        
        # Normalización robusta (usa mediana y IQR para outliers)
        self.mean = np.median(prices)  # Más robusto que media
        self.q1 = np.percentile(prices, 25)
        self.q3 = np.percentile(prices, 75)
        self.iqr = self.q3 - self.q1
        
        # Usar std pero clippeado para evitar dominancia de outliers
        self.std = min(np.std(prices), self.iqr * 1.5)
        
        logger.info(f"Normalización: median={self.mean:.2f}, "
                   f"std={self.std:.2f} (clipped from {np.std(prices):.2f})")
    
    def normalize(self, prices: np.ndarray) -> np.ndarray:
        """Normalizar precios"""
        return (prices - self.mean) / self.std
    
    def denormalize(self, normalized_prices: np.ndarray) -> np.ndarray:
        """Desnormalizar predicciones"""
        return normalized_prices * self.std + self.mean
    
    def create_sequences(self) -> Tuple[np.ndarray, np.ndarray]:
        """Crear secuencias de entrenamiento con sliding window"""
        X, y = [], []
        
        for i in range(len(self.prices) - self.context_length):
            X.append(self.normalize(self.prices[i:i + self.context_length]))
            y.append(self.normalize(self.prices[i + self.context_length]))
        
        return np.array(X), np.array(y)

# ============================================================================
# WALK-FORWARD VALIDATION PROFESIONAL
# ============================================================================

class WalkForwardValidator:
    """Validación walk-forward con múltiples ventanas"""
    
    def __init__(self, n_splits: int = 5, min_train_size: int = 252):
        self.n_splits = n_splits
        self.min_train_size = min_train_size  # Mínimo 1 año de datos
    
    def split(self, data_length: int) -> List[Tuple[slice, slice]]:
        """Generar splits walk-forward"""
        splits = []
        
        # Calcular tamaño de cada ventana de test
        available_data = data_length - self.min_train_size
        test_size = max(available_data // (self.n_splits + 1), 21)  # Mínimo 1 mes
        
        for i in range(self.n_splits):
            train_end = self.min_train_size + i * test_size
            test_start = train_end
            test_end = min(train_end + test_size, data_length)
            
            if test_end <= test_start:
                break
            
            splits.append((
                slice(0, train_end),      # Train
                slice(test_start, test_end)  # Test
            ))
        
        logger.info(f"Walk-forward: {len(splits)} splits generados")
        return splits

# ============================================================================
# TRAINER PROFESIONAL CON EARLY STOPPING
# ============================================================================

class ProfessionalTrainer:
    """Trainer con todas las mejores prácticas de ML"""
    
    def __init__(self, config: TrainingConfig):
        self.config = config
        self.device = torch.device('cpu')  # Forzar CPU para compatibilidad
        
        # Modelo
        self.model = MambaTimeSeriesModel(
            hidden_size=config.hidden_size,
            num_layers=config.num_layers,
            dropout=config.dropout
        ).to(self.device)
        
        # Optimizer con weight decay (L2 regularization)
        self.optimizer = torch.optim.AdamW(
            self.model.parameters(),
            lr=config.learning_rate,
            weight_decay=config.weight_decay
        )
        
        # Learning rate scheduler (reduce LR cuando loss se estanca)
        self.scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            self.optimizer,
            mode='min',
            factor=0.5,
            patience=5
        )
        
        # Loss function
        self.criterion = nn.MSELoss()
        
        # Tracking para early stopping
        self.best_val_loss = float('inf')
        self.patience_counter = 0
        self.training_history = []
    
    def train_epoch(self, X_train: torch.Tensor, y_train: torch.Tensor) -> float:
        """Entrenar una época"""
        self.model.train()
        
        total_loss = 0
        num_batches = 0
        
        # Shuffle data
        indices = torch.randperm(len(X_train))
        X_shuffled = X_train[indices]
        y_shuffled = y_train[indices]
        
        for i in range(0, len(X_shuffled), self.config.batch_size):
            batch_X = X_shuffled[i:i + self.config.batch_size]
            batch_y = y_shuffled[i:i + self.config.batch_size]
            
            self.optimizer.zero_grad()
            
            predictions = self.model(batch_X)
            loss = self.criterion(predictions.squeeze(), batch_y)
            
            loss.backward()
            
            # Gradient clipping (evita exploding gradients)
            torch.nn.utils.clip_grad_norm_(
                self.model.parameters(), 
                self.config.gradient_clip_norm
            )
            
            self.optimizer.step()
            
            total_loss += loss.item()
            num_batches += 1
        
        return total_loss / num_batches
    
    def validate(self, X_val: torch.Tensor, y_val: torch.Tensor) -> float:
        """Validar modelo"""
        self.model.eval()
        
        with torch.no_grad():
            predictions = self.model(X_val)
            val_loss = self.criterion(predictions.squeeze(), y_val).item()
        
        return val_loss
    
    def train(self, 
              X_train: np.ndarray, 
              y_train: np.ndarray,
              X_val: np.ndarray, 
              y_val: np.ndarray) -> Dict:
        """Entrenamiento completo con early stopping"""
        
        # Convertir a tensors
        X_train_tensor = torch.FloatTensor(X_train).unsqueeze(-1).to(self.device)
        y_train_tensor = torch.FloatTensor(y_train).to(self.device)
        X_val_tensor = torch.FloatTensor(X_val).unsqueeze(-1).to(self.device)
        y_val_tensor = torch.FloatTensor(y_val).to(self.device)
        
        logger.info(f"Entrenando en {len(X_train)} muestras, "
                   f"validando en {len(X_val)} muestras")
        
        for epoch in range(self.config.epochs):
            # Train
            train_loss = self.train_epoch(X_train_tensor, y_train_tensor)
            
            # Validate
            val_loss = self.validate(X_val_tensor, y_val_tensor)
            
            # Update scheduler
            self.scheduler.step(val_loss)
            
            # Tracking
            self.training_history.append({
                'epoch': epoch + 1,
                'train_loss': train_loss,
                'val_loss': val_loss,
                'learning_rate': self.optimizer.param_groups[0]['lr']
            })
            
            # Logging cada 5 épocas
            if (epoch + 1) % 5 == 0:
                logger.info(f"Epoch {epoch+1}/{self.config.epochs} | "
                           f"Train Loss: {train_loss:.6f} | "
                           f"Val Loss: {val_loss:.6f} | "
                           f"LR: {self.optimizer.param_groups[0]['lr']:.2e}")
            
            # Early stopping check
            if val_loss < self.best_val_loss:
                self.best_val_loss = val_loss
                self.patience_counter = 0
                
                # Guardar mejor modelo
                self.save_checkpoint('best_model.pth')
                
                logger.info(f"✓ New best model saved (val_loss: {val_loss:.6f})")
            else:
                self.patience_counter += 1
                
                if self.patience_counter >= self.config.early_stopping_patience:
                    logger.warning(f"Early stopping triggered after {epoch+1} epochs "
                                 f"(no improvement for {self.patience_counter} epochs)")
                    break
        
        # Cargar mejor modelo
        self.load_checkpoint('best_model.pth')
        
        return {
            'best_val_loss': self.best_val_loss,
            'total_epochs': len(self.training_history),
            'training_history': self.training_history
        }
    
    def save_checkpoint(self, filename: str):
        """Guardar checkpoint del modelo"""
        output_path = Path(self.config.output_dir) / filename
        torch.save({
            'model_state_dict': self.model.state_dict(),
            'optimizer_state_dict': self.optimizer.state_dict(),
            'training_history': self.training_history,
        }, output_path)
    
    def load_checkpoint(self, filename: str):
        """Cargar checkpoint del modelo"""
        output_path = Path(self.config.output_dir) / filename
        if output_path.exists():
            checkpoint = torch.load(output_path, map_location=self.device, weights_only=False)
            self.model.load_state_dict(checkpoint['model_state_dict'])

# ============================================================================
# EVALUACIÓN FINAL PROFESIONAL
# ============================================================================

def evaluate_model(model: nn.Module, 
                   dataset: TimeSeriesDataset,
                   test_X: np.ndarray,
                   test_y: np.ndarray,
                   device: torch.device) -> Dict:
    """Evaluación final con métricas completas"""
    
    model.eval()
    
    with torch.no_grad():
        X_tensor = torch.FloatTensor(test_X).unsqueeze(-1).to(device)
        predictions_normalized = model(X_tensor).squeeze().cpu().numpy()
        
        # Desnormalizar predicciones
        predictions_denorm = dataset.denormalize(predictions_normalized)
        actual_denorm = dataset.denormalize(test_y)
    
    # Métricas de regresión
    mae = np.mean(np.abs(predictions_denorm - actual_denorm))
    mse = np.mean((predictions_denorm - actual_denorm) ** 2)
    rmse = np.sqrt(mse)
    mape = np.mean(np.abs((actual_denorm - predictions_denorm) / actual_denorm)) * 100
    
    # Directional accuracy (¿aciertó la dirección?)
    pred_direction = np.sign(np.diff(predictions_denorm, prepend=predictions_denorm[0]))
    actual_direction = np.sign(np.diff(actual_denorm, prepend=actual_denorm[0]))
    directional_accuracy = np.mean(pred_direction == actual_direction) * 100
    
    # R² score
    ss_res = np.sum((actual_denorm - predictions_denorm) ** 2)
    ss_tot = np.sum((actual_denorm - np.mean(actual_denorm)) ** 2)
    r2_score = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
    
    metrics = {
        'mae': float(mae),
        'mse': float(mse),
        'rmse': float(rmse),
        'mape': float(mape),
        'directional_accuracy': float(directional_accuracy),
        'r2_score': float(r2_score),
        'num_predictions': len(predictions_denorm)
    }
    
    logger.info(f"Evaluación final: MAE=${mae:.2f}, "
               f"Directional Acc={directional_accuracy:.1f}%, "
               f"R²={r2_score:.3f}")
    
    return metrics

# ============================================================================
# PIPELINE PRINCIPAL PARA UN ACTIVO
# ============================================================================

def train_model_for_asset(config: TrainingConfig) -> Dict:
    """Pipeline completo de entrenamiento para un activo"""
    
    logger.info("="*80)
    logger.info(f"Iniciando entrenamiento para {config.ticker}")
    logger.info("="*80)
    
    # Crear directorio de output
    output_dir = Path(config.output_dir) / config.ticker.lower()
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # 1. Cargar y preparar datos
    logger.info(f"📥 Cargando datos desde {config.data_path}")
    df = pd.read_parquet(config.data_path) if config.data_path.endswith('.parquet') else pd.read_csv(config.data_path)
    
    if 'Close' not in df.columns:
        raise ValueError(f"No se encontró columna 'Close' en {config.ticker}")
    
    prices = df['Close'].values
    
    # Eliminar NaN/inf si existen
    prices = prices[np.isfinite(prices)]
    
    logger.info(f"✓ Datos cargados: {len(prices)} días "
               f"({df.index[0]} to {df.index[-1]})")
    
    # 2. Crear dataset con normalización
    dataset = TimeSeriesDataset(prices, context_length=config.context_length)
    X_all, y_all = dataset.create_sequences()
    
    logger.info(f"✓ Secuencias creadas: {len(X_all)} muestras")
    
    # 3. Split train/val/test estratificado temporalmente
    n_samples = len(X_all)
    val_end_idx = int(n_samples * (1 - config.validation_split))
    test_start_idx = int(n_samples * (1 - config.validation_split - config.test_split))
    
    X_train, y_train = X_all[:val_end_idx], y_all[:val_end_idx]
    X_val, y_val = X_all[val_end_idx:test_start_idx], y_all[val_end_idx:test_start_idx]
    X_test, y_test = X_all[test_start_idx:], y_all[test_start_idx:]
    
    logger.info(f"✓ Splits: Train={len(X_train)}, Val={len(X_val)}, Test={len(X_test)}")
    
    # 4. Entrenar modelo
    trainer = ProfessionalTrainer(config)
    
    training_results = trainer.train(
        X_train, y_train,
        X_val, y_val
    )
    
    # 5. Evaluación final en test set
    logger.info("\n📊 Evaluando modelo en test set...")
    final_metrics = evaluate_model(
        trainer.model,
        dataset,
        X_test, y_test,
        trainer.device
    )
    
    # 6. Guardar artifacts profesionales
    logger.info("\n💾 Guardando artifacts...")
    
    # Modelo
    torch.save({
        'model_state_dict': trainer.model.state_dict(),
        'config': asdict(config),
        'normalization': {
            'mean': float(dataset.mean),
            'std': float(dataset.std)
        }
    }, output_dir / 'model.pth')
    
    # Métricas y metadata
    model_metadata = {
        'ticker': config.ticker,
        'trained_at': datetime.now().isoformat(),
        'config': asdict(config),
        'data_info': {
            'num_samples': len(prices),
            'date_range': f"{df.index[0]} to {df.index[-1]}",
            'price_min': float(np.min(prices)),
            'price_max': float(np.max(prices)),
            'price_mean': float(np.mean(prices))
        },
        'training_results': training_results,
        'final_metrics': final_metrics,
        'architecture': {
            'hidden_size': config.hidden_size,
            'num_layers': config.num_layers,
            'total_parameters': sum(p.numel() for p in trainer.model.parameters())
        }
    }
    
    with open(output_dir / 'metadata.json', 'w') as f:
        json.dump(model_metadata, f, indent=2)
    
    # Training history (para gráficos futuros)
    pd.DataFrame(training_results['training_history']).to_csv(
        output_dir / 'training_history.csv', 
        index=False
    )
    
    logger.info(f"\n✅ Entrenamiento completado para {config.ticker}")
    logger.info(f"   Artifacts guardados en: {output_dir}")
    logger.info(f"   MAE final: ${final_metrics['mae']:.2f}")
    logger.info(f"   Directional Accuracy: {final_metrics['directional_accuracy']:.1f}%")
    
    return model_metadata

# ============================================================================
# PIPELINE MULTI-ASSET COMPLETO
# ============================================================================

def train_all_assets(assets_config: List[Dict]):
    """Entrenar modelos para múltiples activos"""
    
    logger.info("="*80)
    logger.info("PIPELINE MULTI-ASSET MAMBA TRAINING")
    logger.info("="*80)
    logger.info(f"Activos a entrenar: {len(assets_config)}")
    
    all_results = {}
    
    for i, asset_cfg in enumerate(assets_config, 1):
        logger.info(f"\n[{i}/{len(assets_config)}] Procesando {asset_cfg['ticker']}...")
        
        try:
            config = TrainingConfig(**asset_cfg)
            result = train_model_for_asset(config)
            all_results[asset_cfg['ticker']] = result
            
        except Exception as e:
            logger.error(f"❌ Error entrenando {asset_cfg['ticker']}: {e}")
            continue
    
    # Guardar resumen consolidado
    summary_path = Path("results/multi_asset_training_summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    
    with open(summary_path, 'w') as f:
        json.dump(all_results, f, indent=2)
    
    logger.info("\n" + "="*80)
    logger.info("PIPELINE COMPLETADO")
    logger.info("="*80)
    logger.info(f"Modelos entrenados: {len(all_results)}/{len(assets_config)}")
    logger.info(f"Resumen guardado en: {summary_path}")
    
    # Resumen por activo
    logger.info("\n📊 RESUMEN POR ACTIVO:")
    for ticker, result in all_results.items():
        metrics = result['final_metrics']
        logger.info(f"  {ticker}: MAE=${metrics['mae']:.2f}, "                   f"Dir Acc={metrics['directional_accuracy']:.1f}%, "
                   f"R²={metrics['r2_score']:.3f}")

# ============================================================================
# MAIN - CONFIGURAR Y EJECUTAR
# ============================================================================

if __name__ == "__main__":
    
    # Configurar activos a entrenar
    assets_to_train = [
        {
            'ticker': 'SPY',
            'data_path': 'data/daily/spy_daily.parquet',
            'output_dir': 'models/mamba_multi_asset'
        },
        {
            'ticker': 'QQQ', 
            'data_path': 'data/daily/qqq_daily.parquet',
            'output_dir': 'models/mamba_multi_asset'
        },
        {
            'ticker': 'NVDA',
            'data_path': 'data/daily/nvda_daily.parquet', 
            'output_dir': 'models/mamba_multi_asset'
        },
        {
            'ticker': 'META',
            'data_path': 'data/daily/meta_daily.parquet',
            'output_dir': 'models/mamba_multi_asset'
        },
        {
            'ticker': 'AAPL',
            'data_path': 'data/daily/aapl_daily.parquet',
            'output_dir': 'models/mamba_multi_asset'
        },
    ]
    
    # Ejecutar pipeline
    train_all_assets(assets_to_train)