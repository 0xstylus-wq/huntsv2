#!/usr/bin/env python3
"""One-day inference for the SPY next-close LSTM, using ONLY files inside this package.

Loads model/model.safetensors + model/config.json relative to this script's parent directory.
Works on CPU with a synthetic sequence; no network, no external data required.

Usage:
  python infer_one_day.py --closes 700.1 702.3 ...      # >= 60 closes, oldest first
  python infer_one_day.py --parquet path.parquet        # DatetimeIndex + Close column
  python infer_one_day.py --csv path.csv                # 'Close' column (or single unnamed col)
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

PKG = Path(__file__).resolve().parent.parent   # package root


class PriceLSTM(nn.Module):
    """Identical architecture to the audited checkpoint (simple_lstm_baseline.py lineage)."""
    def __init__(self, input_size=1, hidden_size=64, num_layers=2, dropout=0.2):
        super().__init__()
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, batch_first=True, dropout=dropout)
        self.fc = nn.Linear(hidden_size, 1)

    def forward(self, x):
        lstm_out, _ = self.lstm(x)
        return self.fc(lstm_out[:, -1, :])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--closes", type=float, nargs="+")
    ap.add_argument("--parquet")
    ap.add_argument("--csv")
    args = ap.parse_args()

    cfg = json.load(open(PKG / "model" / "config.json"))
    ctx_len = cfg["context_length"]
    mean = cfg["normalization"]["mean"]
    std = cfg["normalization"]["std"]

    if args.closes:
        closes = np.array(args.closes, dtype=np.float64)
    elif args.parquet:
        import pandas as pd
        closes = pd.read_parquet(args.parquet)["Close"].values.astype(np.float64)
    elif args.csv:
        import pandas as pd
        df = pd.read_csv(args.csv)
        col = "Close" if "Close" in df.columns else df.columns[0]
        closes = df[col].values.astype(np.float64)
    else:
        raise SystemExit("provide --closes, --parquet or --csv")

    if len(closes) < ctx_len:
        raise SystemExit(f"need at least {ctx_len} closes, got {len(closes)}")
    closes = closes[-ctx_len:]

    from safetensors.torch import load_file
    model = PriceLSTM()
    model.load_state_dict(load_file(str(PKG / "model" / "model.safetensors")))
    model.eval()

    x = torch.FloatTensor(((closes - mean) / std)[None, :, None])
    with torch.no_grad():
        pred_norm = model(x).item()
    pred = pred_norm * std + mean
    print(f"last observed close: {closes[-1]:.4f}")
    print(f"predicted next close: {pred:.4f} ({(pred / closes[-1] - 1) * 100:+.2f}%)")


if __name__ == "__main__":
    main()
