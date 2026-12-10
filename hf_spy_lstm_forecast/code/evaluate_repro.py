#!/usr/bin/env python3
"""Reproduce the audited retrospective metrics from this package's checkpoint.

Requires YOUR OWN reconstructed SPY snapshot (recipe + expected SHA-256 in README / docs).
Verifies the snapshot hash, reloads model/model.safetensors, recomputes predictions for the
100 wheels 2026-07-20..2026-12-08 and prints directional hits vs references plus MAE/RMSE.

Usage: python evaluate_repro.py --data /path/to/spy_daily_1993.parquet [--expect-sha256 <hash>]
"""
import argparse, hashlib, json
from pathlib import Path

import numpy as np
import pandas as pd
import torch

PKG = Path(__file__).resolve().parent.parent
EXPECTED_MODEL_SHA = "dddab7ecb8bd54375c52725587dcc066a85d51792b9343e8b6510dc0857ea411"
TRAIN_END = pd.Timestamp("2026-07-17")
TEST_START, TEST_END = pd.Timestamp("2026-07-20"), pd.Timestamp("2026-12-08")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--expect-sha256", default=None)
    args = ap.parse_args()

    # verify checkpoint identity
    model_sha = sha256(PKG / "model" / "model.safetensors")
    assert model_sha == EXPECTED_MODEL_SHA, f"checkpoint hash mismatch: {model_sha}"
    if args.expect_sha256:
        got = sha256(args.data)
        assert got == args.expect_sha256, f"data hash mismatch: {got} != {args.expect_sha256}"

    import sys
    sys.path.insert(0, str(PKG / "code"))
    from infer_one_day import PriceLSTM
    from safetensors.torch import load_file

    cfg = json.load(open(PKG / "model" / "config.json"))
    mean, std = cfg["normalization"]["mean"], cfg["normalization"]["std"]
    model = PriceLSTM(); model.load_state_dict(load_file(str(PKG / "model" / "model.safetensors"))); model.eval()

    df = pd.read_parquet(args.data)
    prices = df["Close"].values.astype(np.float64); dates = df.index
    nz = (prices - mean) / std

    test_idx = np.where((dates >= TEST_START) & (dates <= TEST_END))[0]
    assert len(test_idx) == 100, f"expected 100 test wheels, got {len(test_idx)}"

    preds, acts, lasts = [], [], []
    with torch.no_grad():
        for i in test_idx:
            p = model(torch.FloatTensor(nz[i-60:i])[None, :, None]).item() * std + mean
            preds.append(p); acts.append(prices[i]); lasts.append(prices[i-1])
    preds, acts, lasts = map(np.array, (preds, acts, lasts))

    pd_dir = np.sign(preds - lasts); ac_dir = np.sign(acts - lasts)
    hits = int((pd_dir == ac_dir).sum())
    print(f"directional hits: {hits}/100")
    print(f"always-down: {int((ac_dir==-1).sum())} | always-up: {int((ac_dir==1).sum())}")
    # repeat previous direction needs the close before each origin:
    rep = np.array([np.sign(prices[i-1] - prices[i-2]) for i in test_idx])
    print(f"repeat-prev-dir: {int((rep==ac_dir).sum())}")
    print(f"MAE model: {np.abs(preds-acts).mean():.4f} | RMSE: {np.sqrt(((preds-acts)**2).mean()):.4f} | MAE last-close: {np.abs(lasts-acts).mean():.4f}")


if __name__ == "__main__":
    main()
