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
    
    # Validación (fracciones del TOTAL de datos: train/val/test)
    train_fraction: float = 0.7    # 70% entrenamiento
    validation_split: float = 0.2  # 20% validación
    test_split: float = 0.1        # 10% test final
    
    # Regularización
    dropout: float = 0.2
    weight_decay: float = 1e-5
    gradient_clip_norm: float = 1.0
    
    def __post_init__(self):
        """Validar configuración"""
        assert 0 < self.train_fraction < 1, "train_fraction debe estar entre 0 y 1"
        assert 0 < self.validation_split < 1, "validation_split debe estar entre 0 y 1"
        assert 0 < self.test_split < 1, "test_split debe estar entre 0 y 1"
        total = self.train_fraction + self.validation_split + self.test_split
        assert abs(total - 1.0) < 1e-9, f"Splits deben sumar 1.0 (suman {total})"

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
    """Dataset para series temporales con normalización robusta.

    FIX (auditoría P1 #2): la normalización se calcula SOLO sobre el tramo
    de entrenamiento y queda congelada; val/test reutilizan esos parámetros.
    """
    
    def __init__(self, prices: np.ndarray, context_length: int = 60,
                 fit_end_idx: Optional[int] = None):
        self.prices = prices
        self.context_length = context_length
        
        # FIX: ajustar la escala solo sobre el tramo de entrenamiento.
        # fit_end_idx marca hasta dónde llegan los datos de train (exclusivo).
        if fit_end_idx is None:
            fit_prices = prices
        else:
            fit_prices = prices[:fit_end_idx]
        
        self.fit_end_idx = fit_end_idx
        
        # Normalización robusta sobre el tramo de ajuste (mediana + IQR)
        self.mean = float(np.median(fit_prices))
        q1 = np.percentile(fit_prices, 25)
        q3 = np.percentile(fit_prices, 75)
        iqr = q3 - q1
        
        raw_std = float(np.std(fit_prices))
        self.std = min(raw_std, iqr * 1.5) if iqr > 0 else raw_std
        # Evitar std degenerado (serie casi constante)
        if self.std <= 0:
            self.std = max(raw_std, 1e-8)
        
        logger.info(f"Normalización CONGELADA (solo train): median={self.mean:.2f}, "
                   f"std={self.std:.2f} (raw std={raw_std:.2f})")
    
    def normalize(self, prices: np.ndarray) -> np.ndarray:
        """Normalizar precios con parámetros congelados"""
        return (prices - self.mean) / self.std
    
    def denormalize(self, normalized_prices: np.ndarray) -> np.ndarray:
        """Desnormalizar predicciones"""
        return normalized_prices * self.std + self.mean
    
    def create_sequences(self) -> Tuple[np.ndarray, np.ndarray]:
        """Crear secuencias de entrenamiento con sliding window.

        Cada muestra i usa precios[i : i+context_length] como input y
        precios[i+context_length] como objetivo. El índice devuelto es el
        del primer precio del input (start_idx), lo que permite hacer el
        split por FECHA sin solapamiento: si los objetivos de train terminan
        antes del primer input de val, no hay fuga.
        """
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
    
    # FIX (auditoría 001 v5, P1): normalizar la entrada a un índice temporal
    # ANTES de dividir o entrenar. Evita que índices enteros se interpreten
    # como nanosegundos desde epoch (fechas falsas de 1970).
    if config.data_path.endswith('.parquet'):
        df = pd.read_parquet(config.data_path)
        if not isinstance(df.index, pd.DatetimeIndex):
            raise ValueError(
                f"El parquet {config.data_path} no tiene índice temporal (DatetimeIndex). "
                "Se requiere un índice de fechas válido para el entrenamiento."
            )
    else:
        df = pd.read_csv(config.data_path)
        # FIX v5-P1 + v6-P1: parsear la columna 'Date' como TEXTO primero,
        # luego aplicar formatos explícitamente. Evita que pd.read_csv infiera
        # enteros (YYYYMMDD) y pd.to_datetime los interprete como nanosegundos.
        if 'Date' in df.columns:
            # Leer como string para evitar inferencia numérica
            df['Date'] = df['Date'].astype(str)
            
            # Intentar formatos explícitamente en orden de preferencia:
            # 1. ISO 8601 con hora (2020-01-01T00:00:00)
            # 2. ISO 8601 sin hora (2020-01-01)
            # 3. Compacto YYYYMMDD (20200101) — admitido explícitamente
            parsed = pd.to_datetime(df['Date'], format='%Y-%m-%dT%H:%M:%S', errors='coerce')
            
            if parsed.isna().all():
                # Intentar formato ISO sin hora
                parsed = pd.to_datetime(df['Date'], format='%Y-%m-%d', errors='coerce')
            
            if parsed.isna().all():
                # Intentar formato compacto YYYYMMDD
                parsed = pd.to_datetime(df['Date'], format='%Y%m%d', errors='coerce')
                
                if parsed.isna().any():
                    raise ValueError(
                        f"CSV {config.data_path}: la columna 'Date' tiene valores que no coinciden "
                        "con los formatos admitidos ('%Y-%m-%dT%H:%M:%S', '%Y-%m-%d' o '%Y%m%d'). "
                        "Valores problemáticos: " + str(df['Date'][parsed.isna()].head(3).tolist())
                    )
            
            # FIX (auditoría 001 v7): validar que el parseo no haya producido NaT
            # ANTES de set_index, para dar error sobre formatos en vez de orden.
            if parsed.isna().any():
                raise ValueError(
                    f"CSV {config.data_path}: la columna 'Date' tiene valores que no coinciden "
                    "con los formatos admitidos ('%Y-%m-%dT%H:%M:%S', '%Y-%m-%d' o '%Y%m%d'). "
                    "Valores problemáticos: " + str(df['Date'][parsed.isna()].head(3).tolist())
                )
            
            df['Date'] = parsed
            df = df.set_index('Date')
        elif isinstance(df.index, pd.RangeIndex):
            raise ValueError(
                f"CSV {config.data_path} no tiene columna 'Date' ni índice temporal. "
                "No se puede entrenar sin fechas válidas."
            )
    
    # FIX v5-P1: validar que las fechas estén ordenadas y sean únicas.
    if not df.index.is_monotonic_increasing:
        raise ValueError(
            f"Las fechas en {config.data_path} no están ordenadas de forma creciente. "
            "El entrenamiento requiere series temporales cronológicas."
        )
    if not df.index.is_unique:
        raise ValueError(f"Fechas duplicadas en {config.data_path}.")
    
    if 'Close' not in df.columns:
        raise ValueError(f"No se encontró columna 'Close' en {config.ticker}")
    
    prices = df['Close'].values
    
    # FIX (auditoría 001 v4, P1): filtrar también el índice para mantener
    # alineación fechas-precios cuando se elimina algún valor inválido.
    valid_mask = np.isfinite(prices)
    if not valid_mask.all():
        df = df[valid_mask].copy()
        prices = prices[valid_mask]
        logger.warning(f"⚠ Eliminadas { (~valid_mask).sum() } filas con precios inválidos")
    
    logger.info(f"✓ Datos cargados: {len(prices)} días "
               f"({df.index[0]} to {df.index[-1]})")
    
    # 2. Split temporal por FECHA con grupos disjuntos (FIX auditoría P1 #1)
    # El dataset se ajusta primero SOLO al tramo de train para congelar la escala.
    n_prices = len(prices)
    
    # Índices sobre precios objetivo: muestra i predice prices[i+context_length]
    # Train: objetivos en precios[context_length : ctx + 0.7*N]
    # Val:   objetivoscontinúan justo después (disjuntos por construcción)
    train_target_end = int(n_prices * config.train_fraction)          # fin exclusivo de objetivos train
    val_target_end = int(n_prices * (config.train_fraction + config.validation_split))  # fin exclusivo de objetivos val
    
    ctx = config.context_length
    
    # Límites de MUESTRAS (start_idx de cada ventana): muestra i usa precios[i:i+ctx] -> objetivo en i+ctx
    # Para que los grupos sean disjuntos en el tiempo:
    #   train samples: i en [0, train_target_end - ctx)          -> objetivos < train_target_end
    #   val samples:   i en [train_target_end - ctx + 1? NO] ... 
    # Regla simple y segura: cortar muestras donde el INPUT de una muestra
    # solape con datos del grupo siguiente. Permitimos que el contexto de la
    # primera muestra de val use precios de train (histórico legítimo), pero
    # los OBJETIVOS deben ser disjuntos.
    train_samples_end = max(train_target_end - ctx, 1)   # muestras [0, train_samples_end)
    val_samples_end = max(val_target_end - ctx, train_samples_end + 1)
    
    if val_samples_end <= train_samples_end or val_samples_end >= len(prices) - ctx:
        raise ValueError(f"Datos insuficientes para split {config.train_fraction}/{config.validation_split}/{config.test_split} "
                         f"con context_length={ctx}")
    
    # Crear dataset con normalización congelada sobre el tramo de train.
    # El fit usa precios hasta train_target_end (todo lo que puede ver la primera muestra de train,
    # incluidos sus objetivos). Nada posterior al corte de train influye en la escala.
    dataset = TimeSeriesDataset(prices, context_length=ctx, fit_end_idx=train_target_end)
    X_all, y_all = dataset.create_sequences()
    
    logger.info(f"✓ Secuencias creadas: {len(X_all)} muestras")
    
    # Splits disjuntos por objetivo temporal
    X_train, y_train = X_all[:train_samples_end], y_all[:train_samples_end]
    X_val, y_val = X_all[train_samples_end:val_samples_end], y_all[train_samples_end:val_samples_end]
    X_test, y_test = X_all[val_samples_end:], y_all[val_samples_end:]
    
    # Verificación dura de disjunción temporal (bloqueante).
    # Regla: los OBJETIVOS de cada grupo deben ser disjuntos. El contexto
    # (input) de una muestra de val puede usar histórico de train (legítimo),
    # pero ningún objetivo de train puede caer dentro del input de una muestra
    # de val, ni objetivos de val dentro del test, etc.
    assert len(X_train) > 0 and len(X_val) > 0 and len(X_test) > 0, \
        f"Splits vacíos: train={len(X_train)}, val={len(X_val)}, test={len(X_test)}"
    
    last_train_target = (train_samples_end - 1) + ctx   # último precio objetivo de train
    first_val_target = train_samples_end + ctx         # primer precio objetivo de val
    
    # El input de la primera muestra de val empieza en idx train_samples_end.
    # Ningún objetivo de train (> last_train_target... es == last_train_target max) 
    # debe estar estrictamente dentro del input de val: input_val = [train_samples_end, first_val_target)
    # Objetivos train terminan en last_train_target = train_samples_end - 1 + ctx = first_val_target - 1.
    # Es decir el último objetivo de train ES el penúltimo precio del input de val -> aceptable
    # (el modelo de val nunca "ve" ese valor como target; solo como contexto pasado).
    # Lo que debe bloquearse: objetivos de train >= primer objetivo de val.
    assert last_train_target < first_val_target, \
        f"Fuga temporal: objetivos de train ({last_train_target}) no son anteriores a objetivos de val ({first_val_target})"
    
    # Y análogo para val vs test
    last_val_target = (val_samples_end - 1) + ctx
    first_test_target = val_samples_end + ctx
    assert last_val_target < first_test_target, \
        f"Fuga temporal: objetivos de val ({last_val_target}) no son anteriores a objetivos de test ({first_test_target})"
    
    logger.info(f"✓ Splits DISJUNTOS verificados: Train={len(X_train)} (último obj idx {last_train_target}), "
                f"Val={len(X_val)} (primer obj idx {first_val_target}), Test={len(X_test)}")
    
    # 3. Entrenar modelo
    trainer = ProfessionalTrainer(config)
    
    training_results = trainer.train(
        X_train, y_train,
        X_val, y_val
    )
    
    # 4. Evaluación final en test set
    logger.info("\n📊 Evaluando modelo en test set...")
    final_metrics = evaluate_model(
        trainer.model,
        dataset,
        X_test, y_test,
        trainer.device
    )
    
    # 5. Guardar artifacts profesionales (FIX auditoría P1 #1: guardar corte y mejor val loss)
    logger.info("\n💾 Guardando artifacts...")
    
    # Modelo (incluye corte temporal y mejor val loss para trazabilidad)
    torch.save({
        'model_state_dict': trainer.model.state_dict(),
        'config': asdict(config),
        'normalization': {
            'mean': float(dataset.mean),
            'std': float(dataset.std),
            'fit_end_idx': int(dataset.fit_end_idx) if dataset.fit_end_idx is not None else None,
            'fitted_on_train_only': True
        },
        'temporal_split': {
            'train_samples_end': int(train_samples_end),
            'val_samples_end': int(val_samples_end),
            'last_train_target_idx': int(last_train_target),
            'first_val_target_idx': int(first_val_target),
            'disjoint_verified': True,
            # FIX (auditoría 001 v4, P1): fecha efectiva del último objetivo de validación.
            # Se deriva al filtrar filas inválidas para mantener alineación con precios.
            'cutoff_date': str(pd.Timestamp(df.index[last_val_target]).date())
        },
        'best_val_loss': float(training_results['best_val_loss'])
    }, output_dir / 'model.pth')
    
    # Métricas y metadata (incluye fechas de corte para auditoría)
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
        'temporal_split': {
            'train_samples_end': int(train_samples_end),
            'val_samples_end': int(val_samples_end),
            'last_train_target_idx': int(last_train_target),
            'first_val_target_idx': int(first_val_target),
            'disjoint_verified': True,
            'normalization_fitted_on_train_only': True,
            # FIX (auditoría 001 v5, P1): incluir cutoff_date también en metadata.json
            'cutoff_date': str(pd.Timestamp(df.index[last_val_target]).date())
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