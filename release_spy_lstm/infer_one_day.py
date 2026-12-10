#!/usr/bin/env python3
"""
One-day inference for the SPY next-close LSTM (0xlean/spy-lstm-forecast).

Loads model/model.safetensors + model/config.json from this package, takes the
last `context_length` daily closes of SPY (default: read from a CSV/parquet you
provide, or paste values), and prints the predicted next close.

Usage examples:
  python infer_one_day.py --closes 720.1 722.5 724.36 ...        # explicit closes, oldest first
  python infer_one_day.py --csv my_spy_closes.csv                # CSV with a 'Close' column or single unnamed column
  python infer_one_day.py --parquet spy_daily.parquet            # any parquet with DatetimeIndex + Close

The prediction is the model's estimate of the NEXT trading day close, in the
same price units as the input (yfinance auto-adjusted closes).
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch

from train_lstm import PriceLSTM  # same file ships inside code/


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--closes", type=float, nargs="+", help="daily closes, oldest first (need >= context_length)")
    ap.add_argument("--csv", help="CSV with Close column")
    ap.add_argument("--parquet", help="parquet with DatetimeIndex and Close column")
    ap.add_argument("--model-dir", default=str(Path(__file__).resolve().parent.parent / "model"))
    args = ap.parse_args()

    model_dir = Path(args.model_dir)
    with open(model_dir / "config.json") as f:
        config = json.load(f)
    ctx = config["context_length"]
    mean = config["normalization"]["mean"]
    std = config["normalization"]["std"]

    if args.closes:
        closes = np.array(args.closes, dtype=np.float64)
    elif args.csv:
        df = pd_read_csv(args.csv)
        closes = df["Close"].values.astype(np.float64) if "Close" in df.columns else df.iloc[:, 0].values.astype(np.float64)
    elif args.parquet:
        import pandas as pd
        df = pd.read_parquet(args.parquet)
        closes = df["Close"].values.astype(np.float64)
    else:
        raise SystemExit("provide --closes, --csv or --parquet")

    if len(closes) < ctx:
        raise SystemExit(f"need at least {ctx} closes, got {len(closes)}")
    closes = closes[-ctx:]

    from safetensors.torch import load_file
    model = PriceLSTM()
    model.load_state_dict(load_file(str(model_dir / "model.safetensors")))
    model.eval()

    x = torch.FloatTensor(((closes - mean) / std)[None, :, None])
    with torch.no_grad():
        pred_norm = model(x).item()
    pred = pred_norm * std + mean
    print(f"last observed close: {closes[-1]:.4f}")
    print(f"predicted next close: {pred:.4f} ({(pred / closes[-1] - 1) * 100:+.2f}%)")


def pd_read_csv(path):
    import pandas as pd
    return pd.read_csv(path)


if __name__ == "__main__":
    main()
