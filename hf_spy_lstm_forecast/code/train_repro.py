#!/usr/bin/env python3
"""Training script for the audited SPY next-close LSTM (reproduction of simple_lstm_baseline.py
protocol with a clean train/test cut). Kept for full reproducibility of the published checkpoint.

Run against your own reconstructed snapshot:
  python train_repro.py --data /path/to/spy_daily_1993.parquet --out ./run_out

Produces model.safetensors + config.json identical in structure to the published ones.
Seed, epochs, architecture and normalization rule match docs/AUDIT_REPORT.md.
"""
import argparse, hashlib, json, random
from datetime import datetime, timezone
from pathlib import Path
import numpy as np, pandas as pd, torch, torch.nn as nn

SEED = 20261213; CTX = 60; HIDDEN = 64; LAYERS = 2; DROPOUT = 0.2
EPOCHS = 10; BATCH = 32; LR = 0.001
TRAIN_END = pd.Timestamp("2026-07-17")


class PriceLSTM(nn.Module):
    def __init__(self, input_size=1, hidden_size=HIDDEN, num_layers=LAYERS, dropout=DROPOUT):
        super().__init__()
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, batch_first=True, dropout=dropout)
        self.fc = nn.Linear(hidden_size, 1)
    def forward(self, x):
        return self.fc(self.lstm(x)[0][:, -1, :])


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""): h.update(c)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", default="run_out")
    args = ap.parse_args(); out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    random.seed(SEED); np.random.seed(SEED); torch.manual_seed(SEED)

    df = pd.read_parquet(args.data)
    assert isinstance(df.index, pd.DatetimeIndex) and df.index.is_monotonic_increasing and df.index.is_unique
    prices = df["Close"].values.astype(np.float64); dates = df.index
    train_mask = dates <= TRAIN_END
    mean = float(prices[train_mask].mean()); std = float(prices[train_mask].std())
    nz = (prices - mean) / std

    first_i = int(np.argmax(train_mask)) + CTX
    last_i = int(np.where(train_mask)[0][-1])
    X = torch.FloatTensor(np.stack([nz[i-CTX:i] for i in range(first_i, last_i+1)]))[:, :, None]
    y = torch.FloatTensor(nz[first_i:last_i+1])

    model = PriceLSTM(); crit = nn.MSELoss(); opt = torch.optim.Adam(model.parameters(), lr=LR)
    nb = (len(X)+BATCH-1)//BATCH
    for ep in range(EPOCHS):
        model.train(); perm = torch.randperm(len(X)); tot = 0.0
        for b in range(nb):
            idx = perm[b*BATCH:(b+1)*BATCH]; opt.zero_grad()
            loss = crit(model(X[idx]).squeeze(), y[idx]); loss.backward(); opt.step(); tot += loss.item()
        if (ep+1) % 2 == 0: print(f"Epoch {ep+1}/{EPOCHS}, Loss: {tot/nb:.6f}")

    from safetensors.torch import save_file
    save_file({k: v.contiguous().to(torch.float32) for k, v in model.state_dict().items()}, str(out/"model.safetensors"))
    json.dump({"architecture": "PriceLSTM", "input_size": 1, "hidden_size": HIDDEN, "num_layers": LAYERS,
               "dropout": DROPOUT, "context_length": CTX,
               "normalization": {"mean": mean, "std": std, "fit_on": f"rows <= {TRAIN_END.date()} only"},
               "training": {"seed": SEED, "epochs": EPOCHS, "batch_size": BATCH, "lr": LR},
               "data_sha256": sha256(args.data),
               "trained_at_utc": datetime.now(timezone.utc).isoformat()},
              open(out/"config.json", "w"), indent=2)
    print("saved", out/"model.safetensors")


if __name__ == "__main__":
    main()
