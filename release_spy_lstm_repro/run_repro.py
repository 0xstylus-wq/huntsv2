#!/usr/bin/env python3
"""
Reproduction of the ORIGINAL simple_lstm_baseline.py experiment on a RECONSTRUCTED snapshot.

Original protocol (simple_lstm_baseline.py, kept intact):
  - Architecture: PriceLSTM = nn.LSTM(1, 64, num_layers=2, batch_first=True, dropout=0.2) + nn.Linear(64, 1)
  - Window: 60 past closes -> predict next close (absolute price)
  - Normalization: mean/std of the TRAINING segment only
  - Training: Adam lr=0.001, MSE, batch_size=32, num_epochs=10, CPU
  - Original split was leaky (train df[:-100], test tail(504) overlapping train). This reproduction
    follows the USER-SPECIFIED protocol instead:
      * Train through 2026-07-17 INCLUSIVE (normalization fitted on this segment only)
      * Evaluate the 100 wheels 2026-07-20 .. 2026-12-08 with FROZEN weights
      * Using known closes of earlier test wheels as input is explicitly allowed (rolling origin)
      * Directional metric: predicted close vs actual close, each compared against the LAST OBSERVED
        CLOSE before the target date (not diff-of-consecutive-predictions like the original script)

Data: release_spy_lstm_repro/spy_daily_1993_reconstructed_naive.parquet (RECONSTRUCTED snapshot;
see reconstruction_meta.json — the exact original file was lost).

Outputs in this directory: model.safetensors, config.json, predictions_100.csv, metrics.json.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

SEED = 20261213          # declared seed (original script did not set one; recorded here for reproducibility)
CTX = 60                 # same window as original
HIDDEN = 64              # same architecture as original
NUM_LAYERS = 2
DROPOUT = 0.2
EPOCHS = 10              # same as original
BATCH = 32               # same as original
LR = 0.001               # same as original

DATA = Path("release_spy_lstm_repro/spy_daily_1993_reconstructed_naive.parquet")
TRAIN_END = pd.Timestamp("2026-07-17")     # inclusive
TEST_START = pd.Timestamp("2026-07-20")
TEST_END = pd.Timestamp("2026-12-08")      # 100 wheels


class PriceLSTM(nn.Module):
    """Identical to simple_lstm_baseline.py."""
    def __init__(self, input_size=1, hidden_size=HIDDEN, num_layers=NUM_LAYERS, dropout=DROPOUT):
        super().__init__()
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, batch_first=True, dropout=dropout)
        self.fc = nn.Linear(hidden_size, 1)

    def forward(self, x):
        lstm_out, _ = self.lstm(x)
        return self.fc(lstm_out[:, -1, :])


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    import random
    random.seed(SEED); np.random.seed(SEED); torch.manual_seed(SEED)

    df = pd.read_parquet(DATA)
    assert isinstance(df.index, pd.DatetimeIndex) and df.index.is_monotonic_increasing and df.index.is_unique
    prices = df["Close"].values.astype(np.float64)
    dates = df.index
    data_hash = sha256_file(DATA)

    train_mask = dates <= TRAIN_END
    test_mask = (dates >= TEST_START) & (dates <= TEST_END)
    n_train = int(train_mask.sum()); n_test = int(test_mask.sum())
    print(f"data rows={len(df)} sha256={data_hash}")
    print(f"train through {TRAIN_END.date()}: {n_train} rows | test window: {n_test} wheels ({TEST_START.date()}..{TEST_END.date()})")
    assert n_test == 100, f"expected exactly 100 test wheels, got {n_test}"

    # ---- normalization on TRAIN segment only --------------------------------
    train_prices = prices[train_mask]
    mean = float(train_prices.mean()); std = float(train_prices.std())
    print(f"normalization (train-only): mean={mean:.6f} std={std:.6f}")

    normalized = (prices - mean) / std

    # ---- training sequences: sample i uses prices[i-CTX:i] -> target prices[i], for train rows only.
    # First valid index with full context inside the train segment:
    first_i = int(np.argmax(train_mask)) + CTX      # earliest row index with 60 prior closes within data
    # ensure all training targets are <= TRAIN_END:
    last_train_i = int(np.where(train_mask)[0][-1])
    assert last_train_i - CTX >= first_i - CTX

    X_list, y_list = [], []
    for i in range(first_i, last_train_i + 1):
        # context must lie within the train segment (targets <= TRAIN_END guaranteed by i<=last_train_i;
        # contexts end at i-1 <= TRAIN_END as well since i-1 < i and both inside train mask when i>=first_i)
        X_list.append(normalized[i - CTX:i])
        y_list.append(normalized[i])
    X = torch.FloatTensor(np.stack(X_list))[:, :, None]
    y = torch.FloatTensor(np.array(y_list))
    print(f"training samples: {len(X)} (targets from {dates[first_i].date()} to {dates[last_train_i].date()})")

    model = PriceLSTM()
    criterion = nn.MSELoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=LR)

    n_batches = (len(X) + BATCH - 1) // BATCH
    for epoch in range(EPOCHS):
        model.train()
        perm = torch.randperm(len(X))
        total = 0.0
        for b in range(n_batches):
            idx = perm[b * BATCH:(b + 1) * BATCH]
            optimizer.zero_grad()
            loss = criterion(model(X[idx]).squeeze(), y[idx])
            loss.backward()
            optimizer.step()
            total += loss.item()
        if (epoch + 1) % 2 == 0:
            print(f"Epoch {epoch+1}/{EPOCHS}, Loss: {total/n_batches:.6f}")

    # ---- frozen-weight evaluation on the 100 test wheels ---------------------
    model.eval()
    test_idx = np.where(test_mask)[0]
    rows = []
    with torch.no_grad():
        for i in test_idx:
            ctx = normalized[i - CTX:i]                    # last 60 closes ending at the wheel BEFORE target (known info)
            pred_norm = model(torch.FloatTensor(ctx)[None, :, None]).item()
            pred = pred_norm * std + mean
            actual = prices[i]
            last_observed = prices[i - 1]                  # close of the previous wheel (known; may be an earlier test wheel — allowed)
            pred_dir = np.sign(pred - last_observed)
            act_dir = np.sign(actual - last_observed)
            rows.append({
                "target_date": str(dates[i].date()),
                "last_observed_close": float(last_observed),
                "predicted_close": float(pred),
                "actual_close": float(actual),
                "pred_direction_vs_last_close": "up" if pred_dir > 0 else ("down" if pred_dir < 0 else "flat"),
                "actual_direction_vs_last_close": "up" if act_dir > 0 else ("down" if act_dir < 0 else "flat"),
                "hit": bool(pred_dir == act_dir),
                "tie_actual_eq_last": bool(actual == last_observed),
            })
    pred_df = pd.DataFrame(rows)
    pred_df.to_csv(Path(__file__).parent / "predictions_100.csv", index=False)

    # ---- metrics --------------------------------------------------------------
    hits = int(pred_df.hit.sum()); n = len(pred_df)
    ties = int(pred_df.tie_actual_eq_last.sum())
    always_down_hits = int((pred_df.actual_direction_vs_last_close == "down").sum())
    always_up_hits = int((pred_df.actual_direction_vs_last_close == "up").sum())
    mae = float(np.abs(pred_df.predicted_close - pred_df.actual_close).mean())
    rmse = float(np.sqrt(((pred_df.predicted_close - pred_df.actual_close) ** 2).mean()))
    mae_lc = float(np.abs(pred_df.last_observed_close - pred_df.actual_close).mean())

    metrics = {
        "run": "lstm-original-repro-v1",
        "seed": SEED,
        "data": {"path": str(DATA), "sha256": data_hash, "status": "RECONSTRUCTED snapshot (original lost)",
                 "rows": int(len(df)), "range": [str(dates[0].date()), str(dates[-1].date())]},
        "protocol": {
            "train_through_inclusive": str(TRAIN_END.date()),
            "test_window": [str(TEST_START.date()), str(TEST_END.date())],
            "n_test_wheels": n,
            "normalization": "mean/std of train segment only",
            "weights_frozen_during_eval": True,
            "rolling_origin_uses_known_test_closes": True,
            "directional_reference": "last observed close before target date",
        },
        "architecture": {"type": "PriceLSTM (identical to simple_lstm_baseline.py)", "hidden": HIDDEN,
                         "layers": NUM_LAYERS, "dropout": DROPOUT, "context": CTX,
                         "epochs": EPOCHS, "batch_size": BATCH, "lr": LR},
        "results": {
            "directional_hits": hits, "total": n, "accuracy_pct": round(hits / n * 100, 2),
            "ties_actual_eq_last_close": ties,
            "always_down_reference": {"hits": always_down_hits, "pct": round(always_down_hits / n * 100, 2)},
            "always_up_reference": {"hits": always_up_hits, "pct": round(always_up_hits / n * 100, 2)},
            "mae_model": round(mae, 4), "rmse_model": round(rmse, 4),
            "mae_last_close": round(mae_lc, 4),
        },
        "comparison_to_original_61_100": (
            "The original CSV's last-100 predictions scored 61/100 directional vs last close on the SAME window "
            "(2026-07-20..2026-12-08) under a leaky train/test split. This reproduction trains cleanly through "
            "2026-07-17 and evaluates with frozen weights; results are reported separately below."
        ),
        "environment": {"python": __import__("platform").python_version(), "torch": torch.__version__,
                        "numpy": np.__version__, "pandas": pd.__version__,
                        "run_at_utc": datetime.now(timezone.utc).isoformat()},
    }

    # save weights + config
    from safetensors.torch import save_file
    sd = {k: v.contiguous().to(torch.float32) for k, v in model.state_dict().items()}
    save_file(sd, str(Path(__file__).parent / "model.safetensors"))
    cfg = {"architecture": "PriceLSTM", "input_size": 1, "hidden_size": HIDDEN, "num_layers": NUM_LAYERS,
           "dropout": DROPOUT, "context_length": CTX,
           "normalization": {"mean": mean, "std": std, "fit_on": f"rows with date <= {TRAIN_END.date()} only"},
           "training": {"seed": SEED, "epochs": EPOCHS, "batch_size": BATCH, "lr": LR},
           "data_sha256": data_hash}
    json.dump(cfg, open(Path(__file__).parent / "config.json", "w"), indent=2)
    json.dump(metrics, open(Path(__file__).parent / "metrics.json", "w"), indent=2)

    print("\n=== RESULTS (100 wheels, 2026-07-20..2026-12-08) ===")
    print(json.dumps(metrics["results"], indent=2))


if __name__ == "__main__":
    main()
