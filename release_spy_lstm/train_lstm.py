#!/usr/bin/env python3
"""
SPY next-day-close LSTM — training script for the 0xlean/spy-lstm-forecast release.

Protocol (fixed before training, see PROTOCOL.md):
  - Target: close of the NEXT trading day. Sample i uses prices[i:i+ctx] and
    predicts prices[i+ctx]. Origin date = dates[i+ctx-1], target date = dates[i+ctx].
  - Splits by TARGET index (disjoint by construction):
      train targets [ctx, 1888)   -> sample i in [0, 1828)
      val   targets [1888, 2014)  -> sample i in [1828, 1954)   (6 months: 2022-07..2022-12)
      test  targets [2014, 2264)  -> sample i in [1954, 2204)   (calendar year 2023)
  - Normalization (mean/std) fitted ONLY on prices[:1888] (train targets + their inputs).
  - Checkpoint selection: best validation MSE, early stopping patience=10.
  - Seed declared below; full config recorded in the checkpoint and manifest.

Architecture kept identical to simple_lstm_baseline.py (PriceLSTM):
  nn.LSTM(input_size=1, hidden_size=64, num_layers=2, batch_first=True, dropout=0.2) + nn.Linear(64, 1).

Usage:
  python train_lstm.py --data data/daily/spy_daily.parquet --out release_spy_lstm/run
"""
import argparse
import hashlib
import json
import platform
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

SEED = 20261209
CTX = 60
HIDDEN = 64
NUM_LAYERS = 2
DROPOUT = 0.2
EPOCHS = 30
BATCH_SIZE = 32
LR = 0.001
PATIENCE = 10

# Fixed split boundaries (target indices), decided before training:
TRAIN_TARGET_END = 1888   # exclusive; last train target date = dates[1887]
VAL_TARGET_START = 1888
VAL_TARGET_END = 2014     # exclusive; val targets = 2022-07..2022-12 (~6 months)
TEST_TARGET_START = 2014  # inclusive; test targets = calendar year 2023
TEST_TARGET_END = 2264    # exclusive


class PriceLSTM(nn.Module):
    """Identical architecture to simple_lstm_baseline.py."""

    def __init__(self, input_size=1, hidden_size=HIDDEN, num_layers=NUM_LAYERS, dropout=DROPOUT):
        super().__init__()
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, batch_first=True, dropout=dropout)
        self.fc = nn.Linear(hidden_size, 1)

    def forward(self, x):
        lstm_out, _ = self.lstm(x)
        return self.fc(lstm_out[:, -1, :])


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def set_seed(seed: int):
    import random
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/daily/spy_daily.parquet")
    ap.add_argument("--out", default="release_spy_lstm/run")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    set_seed(SEED)
    torch.use_deterministic_algorithms(True, warn_only=True)

    # ---- Data validation ----------------------------------------------------
    df = pd.read_parquet(args.data)
    assert isinstance(df.index, pd.DatetimeIndex), "parquet must have a DatetimeIndex"
    assert df.index.is_monotonic_increasing and df.index.is_unique, "dates not ordered/unique"
    assert "Close" in df.columns, "missing Close column"
    prices = df["Close"].values.astype(np.float64)
    assert np.isfinite(prices).all() and (prices > 0).all(), "invalid closes"
    n = len(prices)
    dates = df.index

    data_hash = sha256_file(Path(args.data))
    print(f"data: {n} rows {dates[0].date()} -> {dates[-1].date()} sha256={data_hash}")

    # ---- Normalization fitted on TRAIN only ---------------------------------
    fit_prices = prices[:TRAIN_TARGET_END]
    mean = float(np.mean(fit_prices))
    std = float(np.std(fit_prices))
    print(f"scaler (train-only): mean={mean:.6f} std={std:.6f} fit on prices[:{TRAIN_TARGET_END}] "
          f"(last date {dates[TRAIN_TARGET_END-1].date()})")

    normalized = (prices - mean) / std

    def make_samples(i_start, i_end):
        X = np.stack([normalized[i:i + CTX] for i in range(i_start, i_end)])[:, :, None]
        y = normalized[CTX + i_start: CTX + i_end]
        return torch.FloatTensor(X), torch.FloatTensor(y)

    train_samples_end = TRAIN_TARGET_END - CTX   # 1828
    val_samples_end = VAL_TARGET_END - CTX       # 1954
    test_samples_end = TEST_TARGET_END - CTX     # 2204

    X_tr, y_tr = make_samples(0, train_samples_end)
    X_va, y_va = make_samples(train_samples_end, val_samples_end)
    X_te, y_te = make_samples(val_samples_end, test_samples_end)
    print(f"samples: train={len(X_tr)} val={len(X_va)} test={len(X_te)}")

    # Disjointness assertions on TARGET indices
    assert (CTX + train_samples_end - 1) < VAL_TARGET_START, "train/val target overlap"
    assert (CTX + val_samples_end - 1) < TEST_TARGET_START, "val/test target overlap"
    print("target-disjoint splits verified")

    # ---- Training -----------------------------------------------------------
    model = PriceLSTM()
    criterion = nn.MSELoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=LR)

    best_val = float("inf")
    best_state = None
    patience_count = 0
    history = []
    n_batches = (len(X_tr) + BATCH_SIZE - 1) // BATCH_SIZE

    for epoch in range(EPOCHS):
        model.train()
        perm = torch.randperm(len(X_tr))
        total = 0.0
        for b in range(n_batches):
            idx = perm[b * BATCH_SIZE:(b + 1) * BATCH_SIZE]
            optimizer.zero_grad()
            loss = criterion(model(X_tr[idx]).squeeze(), y_tr[idx])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total += loss.item()
        train_loss = total / n_batches

        model.eval()
        with torch.no_grad():
            val_loss = criterion(model(X_va).squeeze(), y_va).item()
        history.append({"epoch": epoch + 1, "train_mse_norm": train_loss, "val_mse_norm": val_loss})
        if (epoch + 1) % 5 == 0 or epoch == 0:
            print(f"epoch {epoch+1}/{EPOCHS} train={train_loss:.6f} val={val_loss:.6f}")

        if val_loss < best_val - 1e-9:
            best_val = val_loss
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
            patience_count = 0
        else:
            patience_count += 1
            if patience_count >= PATIENCE:
                print(f"early stopping at epoch {epoch+1}")
                break

    model.load_state_dict(best_state)
    print(f"best val MSE (normalized): {best_val:.6f}")

    # ---- Save checkpoint in safetensors + config ----------------------------
    from safetensors.torch import save_file

    sd = {k: v.contiguous().to(torch.float32) for k, v in model.state_dict().items()}
    ckpt_path = out_dir / "model.safetensors"
    save_file(sd, str(ckpt_path))

    config = {
        "architecture": "PriceLSTM",
        "framework": "pytorch",
        "input_size": 1,
        "hidden_size": HIDDEN,
        "num_layers": NUM_LAYERS,
        "dropout": DROPOUT,
        "context_length": CTX,
        "target": "next trading day close (close of dates[i+ctx] given prices[i:i+ctx])",
        "normalization": {
            "type": "standardize",
            "mean": mean,
            "std": std,
            "fit_on": f"prices[:{TRAIN_TARGET_END}] only (train targets and their inputs)",
            "last_fit_date": str(dates[TRAIN_TARGET_END - 1].date()),
        },
        "splits_by_target_index": {
            "train": [CTX, TRAIN_TARGET_END],
            "val": [VAL_TARGET_START, VAL_TARGET_END],
            "test": [TEST_TARGET_START, TEST_TARGET_END],
            "train_dates": [str(dates[CTX].date()), str(dates[TRAIN_TARGET_END - 1].date())],
            "val_dates": [str(dates[VAL_TARGET_START].date()), str(dates[VAL_TARGET_END - 1].date())],
            "test_dates": [str(dates[TEST_TARGET_START].date()), str(dates[TEST_TARGET_END - 1].date())],
        },
        "training": {
            "seed": SEED,
            "epochs_max": EPOCHS,
            "batch_size": BATCH_SIZE,
            "lr": LR,
            "early_stopping_patience": PATIENCE,
            "selection_metric": "validation MSE on normalized next-day close",
            "best_val_mse_normalized": best_val,
            "epochs_run": len(history),
        },
        "data": {
            "path": str(args.data),
            "sha256": data_hash,
            "rows": n,
            "date_range": [str(dates[0].date()), str(dates[-1].date())],
            "columns": list(df.columns),
        },
        "environment": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        },
        "history": history,
    }
    with open(out_dir / "config.json", "w") as f:
        json.dump(config, f, indent=2)

    print(f"saved {ckpt_path} and config.json")
    print(f"checkpoint sha256={sha256_file(ckpt_path)}")


if __name__ == "__main__":
    main()
