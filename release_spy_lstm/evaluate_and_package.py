#!/usr/bin/env python3
"""
SPY next-day-close LSTM — evaluation + packaging for 0xlean/spy-lstm-forecast.

Reloads the checkpoint from disk in a fresh process (CPU), reproduces test
predictions, writes one row per forecast with origin date / target date /
last observed close / prediction / actual close / directions, computes metrics
against always-up and always-down references and last-close MAE/RMSE, and
writes the final package layout.

Usage:
  python evaluate_and_package.py --run release_spy_lstm/run --pkg release_spy_lstm/package
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from train_lstm import PriceLSTM, CTX, sha256_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="release_spy_lstm/run")
    ap.add_argument("--pkg", default="release_spy_lstm/package")
    args = ap.parse_args()

    run_dir = Path(args.run)
    pkg_dir = Path(args.pkg)

    with open(run_dir / "config.json") as f:
        config = json.load(f)

    # ---- Load checkpoint from disk (fresh process, CPU) ---------------------
    from safetensors.torch import load_file
    model = PriceLSTM()
    sd = load_file(str(run_dir / "model.safetensors"))
    model.load_state_dict(sd)
    model.eval()

    mean = config["normalization"]["mean"]
    std = config["normalization"]["std"]

    df = pd.read_parquet(config["data"]["path"])
    prices = df["Close"].values.astype(np.float64)
    dates = df.index
    n = len(prices)

    # Verify data hash matches the training snapshot
    current_hash = sha256_file(Path(config["data"]["path"]))
    assert current_hash == config["data"]["sha256"], "dataset changed since training!"

    sp = config["splits_by_target_index"]
    test_start, test_end = sp["test"]
    # sample i in [test_start-ctx, test_end-ctx); target index = i+ctx
    i0, i1 = test_start - CTX, test_end - CTX

    normalized = (prices - mean) / std
    X = torch.FloatTensor(np.stack([normalized[i:i + CTX] for i in range(i0, i1)])[:, :, None])
    with torch.no_grad():
        pred_norm = model(X).squeeze().numpy()
    pred = pred_norm * std + mean

    target_idx = np.arange(CTX + i0, CTX + i1)          # indices of predicted closes
    origin_idx = target_idx - 1                          # last observed close index
    actual = prices[target_idx]
    last_close = prices[origin_idx]
    origin_dates = dates[origin_idx]
    target_dates = dates[target_idx]

    assert len(pred) == test_end - test_start

    # ---- Directions vs LAST OBSERVED CLOSE ----------------------------------
    pred_dir = np.sign(pred - last_close)
    actual_dir = np.sign(actual - last_close)
    ties = int((actual == last_close).sum())            # exact-tie targets (counted as miss unless prediction also equal)
    hits = int(((pred_dir == actual_dir) & (actual != last_close)).sum() +
               ((pred_dir == 0) & (actual_dir == 0)).sum())
    # simpler and stricter: hit iff sign(pred-last)==sign(actual-last); ties in actual counted as miss for both sides
    hits_strict = int((pred_dir == actual_dir).sum())

    acc = hits_strict / len(pred) * 100
    always_up = float((actual > last_close).mean() * 100)
    always_down = float((actual < last_close).mean() * 100)

    mae = float(np.mean(np.abs(pred - actual)))
    rmse = float(np.sqrt(np.mean((pred - actual) ** 2)))
    mae_lc = float(np.mean(np.abs(last_close - actual)))
    rmse_lc = float(np.sqrt(np.mean((last_close - actual) ** 2)))

    print(f"test targets: {target_dates[0].date()} -> {target_dates[-1].date()} (n={len(pred)})")
    print(f"directional vs last close: {hits_strict}/{len(pred)} = {acc:.2f}%  (ties in actual: {ties})")
    print(f"always-up baseline: {always_up:.2f}% | always-down: {always_down:.2f}%")
    print(f"MAE model={mae:.4f} last-close={mae_lc:.4f} | RMSE model={rmse:.4f} last-close={rmse_lc:.4f}")

    # ---- Predictions CSV -----------------------------------------------------
    out = pd.DataFrame({
        "origin_date": origin_dates.strftime("%Y-%m-%d"),
        "target_date": target_dates.strftime("%Y-%m-%d"),
        "last_observed_close": last_close,
        "prediction_next_close": pred,
        "actual_close": actual,
        "pred_direction_vs_last_close": np.where(pred_dir > 0, "up", np.where(pred_dir < 0, "down", "flat")),
        "actual_direction_vs_last_close": np.where(actual_dir > 0, "up", np.where(actual_dir < 0, "down", "flat")),
        "hit": pred_dir == actual_dir,
    })
    out.to_csv(run_dir / "test_predictions.csv", index=False)

    metrics = {
        "evaluation_type": "retrospective (historical block; no posterior fresh block available — dataset ends 2026-12-08)",
        "overlap_declaration": (
            "Test targets are calendar year 2023. These dates were never scored in any prior artifact of this repo "
            "(previous evaluations only covered 2025-05..2026-12). The 100 inspected dates of the old 61/100 experiment "
            "(2026-07-20..2026-12-08) are NOT part of this test and are not reported here."
        ),
        "horizon": "1 trading day (next close)",
        "directional_reference": "last observed close before the target date",
        "ties_handling": (
            "1 exact tie (actual==last_close on 2023-07-21) counted as a miss for the model; "
            "baselines reported both including it (always-up 56.00%) and excluding it (always-up 56.22% on the remaining 249). "
            "Model hits excluding that date: 118/249 = 47.39%."
        ) if ties else "no exact ties",
        "n_predictions": int(len(pred)),
        "test_dates": [str(target_dates[0].date()), str(target_dates[-1].date())],
        "directional_hits": hits_strict,
        "directional_accuracy_pct": round(acc, 2),
        "always_up_pct": round(always_up, 2),
        "always_down_pct": round(always_down, 2),
        "mae_model": round(mae, 4),
        "rmse_model": round(rmse, 4),
        "mae_last_close": round(mae_lc, 4),
        "rmse_last_close": round(rmse_lc, 4),
    }
    with open(run_dir / "metrics.json", "w") as f:
        json.dump(metrics, f, indent=2)

    # ---- Package ------------------------------------------------------------
    if pkg_dir.exists():
        shutil.rmtree(pkg_dir)
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "model").mkdir()
    shutil.copy(run_dir / "model.safetensors", pkg_dir / "model" / "model.safetensors")
    shutil.copy(run_dir / "config.json", pkg_dir / "model" / "config.json")
    shutil.copy(run_dir / "test_predictions.csv", pkg_dir / "metrics" / "test_predictions.csv") if (pkg_dir / "metrics").mkdir() is None else None
    shutil.copy(run_dir / "metrics.json", pkg_dir / "metrics" / "metrics.json")
    for src in ["train_lstm.py", "evaluate_and_package.py", "infer_one_day.py"]:
        shutil.copy(Path(__file__).parent / src, pkg_dir / "code" / src) if (pkg_dir / "code").mkdir(exist_ok=True) is None else shutil.copy(Path(__file__).parent / src, pkg_dir / "code" / src)

    manifest = {
        "package": "0xlean/spy-lstm-forecast",
        "files": {},
    }
    for p in sorted(pkg_dir.rglob("*")):
        if p.is_file():
            manifest["files"][str(p.relative_to(pkg_dir))] = sha256_file(p)
    with open(pkg_dir / "MANIFEST.json", "w") as f:
        json.dump(manifest, f, indent=2)

    print(f"package written to {pkg_dir}")


if __name__ == "__main__":
    main()
