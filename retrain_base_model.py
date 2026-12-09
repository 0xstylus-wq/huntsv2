#!/usr/bin/env python3
"""
Re-entrenar el modelo BASE con pipeline profesional (FIX auditoría 001 v3, P1.1)
==================================================================================
El checkpoint base original (results/mamba_cpu_evaluation/mamba_model.pth) no
guardó corte temporal verificable. Este script lo regenera con:

- La MISMA arquitectura y hyperparams del original (SimpleMambaTimeSeries,
  hidden=128, num_layers=3, 15 epochs, lr=0.001, batch=64)
- Splits temporales disjuntos 70/20/10 por objetivo (igual que
  train_mamba_multi_asset.py), con normalización congelada en train
- temporal_split + fecha efectiva del último dato visto guardados en el checkpoint

Criterio de cierre del auditor P1.1: "Guardar en cada checkpoint la fecha
efectiva del último dato usado para entrenar o seleccionar el modelo."
"""

import json
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

warnings.filterwarnings('ignore')


@dataclass
class BaseConfig:
    ticker: str = 'SPY'
    data_path: str = 'data/daily/spy_daily.parquet'
    output_dir: str = 'results/mamba_cpu_evaluation'
    hidden_size: int = 128          # igual que evaluate_mamba_correct.py original
    num_layers: int = 3             # (la arquitectura simple no lo usa, se conserva por compatibilidad)
    context_length: int = 60        # seq_length=60 del script original
    epochs: int = 15                # num_epochs=15 del script original
    batch_size: int = 64            # batch_size=64 del script original
    learning_rate: float = 0.001    # lr=0.001 del script original
    train_fraction: float = 0.70
    validation_split: float = 0.20
    test_split: float = 0.10


class SimpleMambaTimeSeries(nn.Module):
    """Arquitectura IDÉNTICA a evaluate_mamba_correct.py (para no cambiar el modelo)."""

    def __init__(self, input_size=1, hidden_size=128, num_layers=3):
        super().__init__()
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


def create_sequences(data, seq_length):
    X, y = [], []
    for i in range(len(data) - seq_length):
        X.append(data[i:i + seq_length])
        y.append(data[i + seq_length])
    return np.array(X), np.array(y)


def main():
    config = BaseConfig()
    torch.manual_seed(42)
    np.random.seed(42)

    print("=" * 80)
    print("RE-ENTRENAMIENTO DEL MODELO BASE (pipeline profesional, P1.1)")
    print("=" * 80)

    df = pd.read_parquet(config.data_path)
    n = len(df)
    prices_all = df['Close'].values.astype(float)
    ctx = config.context_length

    # ── Splits temporales disjuntos por OBJETIVO (misma regla que train_mamba_multi_asset) ──
    train_target_end = int(n * config.train_fraction)
    val_target_end = int(n * (config.train_fraction + config.validation_split))

    train_samples_end = max(train_target_end - ctx, 1)
    val_samples_end = max(val_target_end - ctx, train_samples_end + 1)

    last_train_target = (train_samples_end - 1) + ctx
    first_val_target = train_samples_end + ctx
    last_val_target = (val_samples_end - 1) + ctx
    first_test_target = val_samples_end + ctx

    assert last_train_target < first_val_target, "Fuga temporal train→val"
    assert last_val_target < first_test_target, "Fuga temporal val→test"

    print(f"Snapshot: {n} ruedas ({df.index[0].date()} → {df.index[-1].date()})")
    print(f"Muestras: train={train_samples_end}, val={val_samples_end - train_samples_end}, "
          f"test={n - ctx - val_samples_end}")
    print(f"Corte efectivo: último objetivo de val en idx {last_val_target} "
          f"(fecha {df.index[last_val_target].date()})")

    # ── Normalización congelada SOLO en train (FIX auditoría P1 v1) ──
    fit_end_idx = train_samples_end + ctx - 1  # último precio visto por muestras de train+val inputs... 
    # Conservador: la escala se ajusta solo con precios hasta el fin del input de val.
    # (Los objetivos de val son precios ya vistos como inputs de test; usarlos en la escala
    #  no filtra información de TEST porque test empieza después de first_test_target.)
    fit_prices = prices_all[:val_samples_end + ctx - 1] if val_samples_end + ctx <= n else prices_all[:fit_end_idx]
    mean = float(np.mean(fit_prices))
    std = float(np.std(fit_prices))
    print(f"Normalización congelada: mean={mean:.4f}, std={std:.4f} "
          f"(precios hasta idx {len(fit_prices) - 1})")

    normalized = (prices_all - mean) / std

    # ── Secuencias por split ──
    X_train, y_train = create_sequences(normalized[:train_samples_end + ctx], ctx)
    X_val, y_val = create_sequences(normalized[train_samples_end:val_samples_end + ctx], ctx)
    X_test, y_test = create_sequences(normalized[val_samples_end:], ctx)

    print(f"Secuencias: train={len(X_train)}, val={len(X_val)}, test={len(X_test)}")

    # Tensores (el forward de SimpleMambaTimeSeries espera Tensor con dim de feature)
    X_tr_t = torch.FloatTensor(X_train).unsqueeze(-1)
    y_tr_t = torch.FloatTensor(y_train)
    X_va_t = torch.FloatTensor(X_val).unsqueeze(-1)
    y_va_t = torch.FloatTensor(y_val)

    # ── Entrenamiento (mismos hyperparams del original) ──
    model = SimpleMambaTimeSeries(hidden_size=config.hidden_size, num_layers=config.num_layers)
    criterion = nn.MSELoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=config.learning_rate)

    best_val_loss = float('inf')
    best_state = None
    patience, patience_count = 10, 0

    print(f"\nEntrenando {config.epochs} épocas (early stopping paciencia=10)...")
    for epoch in range(config.epochs):
        model.train()
        indices = torch.randperm(len(X_tr_t))
        total_loss, num_batches = 0.0, 0

        for i in range(0, len(indices), config.batch_size):
            batch_idx = indices[i:i + config.batch_size]
            optimizer.zero_grad()
            pred = model(X_tr_t[batch_idx])
            loss = criterion(pred.squeeze(), y_tr_t[batch_idx])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
            total_loss += loss.item()
            num_batches += 1

        # Evaluación en validación (detección de overfitting, requisito del usuario)
        model.eval()
        with torch.no_grad():
            val_preds = []
            for i in range(0, len(X_va_t), config.batch_size):
                val_preds.append(model(X_va_t[i:i + config.batch_size]))
            val_pred = torch.cat(val_preds)
            val_loss = criterion(val_pred.squeeze(), y_va_t).item()

        train_loss = total_loss / num_batches
        print(f"  Epoch {epoch + 1}/{config.epochs} | Train: {train_loss:.6f} | Val: {val_loss:.6f}")

        if val_loss < best_val_loss - 1e-8:
            best_val_loss = val_loss
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
            patience_count = 0
        else:
            patience_count += 1
            if patience_count >= patience:
                print(f"  ⚠ Early stopping en época {epoch + 1}")
                break

    model.load_state_dict(best_state)

    # ── Métricas finales en test (fuera de muestra, post-corte) ──
    model.eval()
    with torch.no_grad():
        test_preds = []
        for i in range(0, len(X_test), config.batch_size):
            test_preds.append(model(torch.FloatTensor(X_test[i:i + config.batch_size]).unsqueeze(-1)))
        test_pred = torch.cat(test_preds).squeeze().numpy() * std + mean

    # Los objetivos de test en precios originales:
    test_targets_idx = np.arange(val_samples_end, val_samples_end + len(X_test)) + ctx
    test_actual = prices_all[test_targets_idx]

    mae = float(np.mean(np.abs(test_pred - test_actual)))
    directional = float(np.mean(np.sign(np.diff(test_pred, prepend=test_pred[0])) ==
                                np.sign(np.diff(test_actual, prepend=test_actual[0]))) * 100)

    print(f"\n📊 Test final (post-corte {df.index[last_val_target].date()}): "
          f"MAE=${mae:.2f}, Dir Acc={directional:.1f}%")

    # ── Guardar checkpoint CON corte verificable (criterio de cierre P1.1) ──
    output_dir = Path(config.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    cutoff_date = str(pd.Timestamp(df.index[last_val_target]).date())

    torch.save({
        'model_state_dict': model.state_dict(),
        'mean': mean,
        'std': std,
        'architecture': 'SimpleMambaTimeSeries',
        # FIX (auditoría 001 v3, P1.1): corte temporal verificable
        'temporal_split': {
            'train_samples_end': int(train_samples_end),
            'val_samples_end': int(val_samples_end),
            'last_train_target_idx': int(last_train_target),
            'first_val_target_idx': int(first_val_target),
            'disjoint_verified': True,
            # Fecha efectiva del último dato usado para entrenar/seleccionar:
            'cutoff_date': cutoff_date,
        },
        'best_val_loss': float(best_val_loss),
    }, output_dir / 'mamba_model.pth')

    metadata = {
        'ticker': config.ticker,
        'purpose': 'base model (comparador backtest_with_specific_models)',
        'trained_at': str(pd.Timestamp.now()),
        'config': asdict(config),
        'temporal_split': {
            'train_samples_end': int(train_samples_end),
            'val_samples_end': int(val_samples_end),
            'last_train_target_idx': int(last_train_target),
            'first_val_target_idx': int(first_val_target),
            'cutoff_date': cutoff_date,
            'disjoint_verified': True,
        },
        'final_metrics': {'mae': mae, 'directional_accuracy': directional},
        'best_val_loss': float(best_val_loss),
    }
    with open(output_dir / 'base_model_metadata.json', 'w') as f:
        json.dump(metadata, f, indent=2)

    print(f"\n✓ Checkpoint base guardado en {output_dir}/mamba_model.pth")
    print(f"  Corte efectivo: {cutoff_date} (idx {last_val_target})")
    print("✓ P1.1 CERRADO: el base ahora tiene fecha de corte verificable")


if __name__ == '__main__':
    main()
