#!/usr/bin/env python3
"""
Prospective evaluation harness for the frozen SPY LSTM (release_spy_lstm_repro).

This script is part of the FROZEN protocol (see PROSPECTIVE_PROTOCOL.md). It:
  1. Loads the frozen checkpoint + config by SHA-256 verification.
  2. Takes daily closes up to and including the ORIGIN date (last observed close), fetched from a
     data source you specify (--closes-csv or --parquet). The origin close must be KNOWN at emission time.
  3. Emits ONE prediction for the NEXT trading session's close, records it IMMEDIATELY (before the
     target close is known) into predictions_log.csv with a UTC timestamp, and never overwrites rows.
  4. Later, when the target close becomes available (--attach-target-csv), appends the actual close
     and scores hit/miss against the last observed close. Rows are appended, never rewritten.

Usage — emit (run after the origin session's close is known, BEFORE the target session closes):
  python prospective_predict.py emit --closes-parquet path_with_closes_up_to_origin.parquet \
      --log release_spy_lstm_repro/prospective/predictions_log.csv

Usage — attach actual later:
  python prospective_predict.py attach --target-date 2026-12-10 --actual-close 725.31 \
      --log release_spy_lstm_repro/prospective/predictions_log.csv

The log format (CSV, append-only):
  emitted_at_utc, origin_date, target_date, last_observed_close, predicted_close,
  pred_direction_vs_last_close, model_sha256, data_source, actual_close, hit, scored_at_utc

Rules fixed by the protocol:
- Reference for direction: last observed close before the target date (the origin close).
- Secondary references reported at scoring time: always-up, always-down.
- Ties (actual == last_observed): counted as a MISS for the model; reported separately.
- Holidays/missing data: if the next trading session's close is unavailable on the scheduled day,
  the row stays unscored until the close appears; no backfilling of past dates.
- Weights, threshold (none — direction comes from sign(pred - last_close)), and metrics stay frozen
  until 100 evaluable wheels are completed.
"""
import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from safetensors.torch import load_file

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
MODEL_PATH = PKG / "model" / "model.safetensors"
CONFIG_PATH = PKG / "model" / "config.json"
EXPECTED_MODEL_SHA256 = "dddab7ecb8bd54375c52725587dcc066a85d51792b9343e8b6510dc0857ea411"
CTX = 60

LOG_FIELDS = ["emitted_at_utc", "origin_date", "target_date", "last_observed_close",
              "predicted_close", "pred_direction_vs_last_close", "model_sha256",
              "data_source", "actual_close", "hit", "scored_at_utc"]


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def load_frozen_model():
    actual = sha256_file(MODEL_PATH)
    if actual != EXPECTED_MODEL_SHA256:
        raise SystemExit(f"FROZEN CHECKPOINT MISMATCH: expected {EXPECTED_MODEL_SHA256}, got {actual}")
    cfg = json.load(open(CONFIG_PATH))
    import sys
    sys.path.insert(0, str(PKG / "code"))
    from infer_one_day import PriceLSTM
    model = PriceLSTM()
    model.load_state_dict(load_file(str(MODEL_PATH)))
    model.eval()
    return model, cfg


def cmd_emit(args):
    model, cfg = load_frozen_model()
    mean = cfg["normalization"]["mean"]; std = cfg["normalization"]["std"]

    if args.closes_parquet:
        df = pd.read_parquet(args.closes_parquet)
        closes = df["Close"].values.astype(np.float64)
        dates = df.index
        origin_date = str(dates[-1].date())
        source = f"parquet:{args.closes_parquet}"
    elif args.closes_csv:
        df = pd.read_csv(args.closes_csv)
        col = "Close" if "Close" in df.columns else df.columns[0]
        closes = df[col].values.astype(np.float64)
        origin_date = str(pd.to_datetime(df["date"].iloc[-1]).date()) if "date" in df.columns else args.origin_date_override
        source = f"csv:{args.closes_csv}"
    else:
        raise SystemExit("provide --closes-parquet or --closes-csv")

    if len(closes) < CTX:
        raise SystemExit(f"need >= {CTX} closes, got {len(closes)}")
    ctx = (closes[-CTX:] - mean) / std
    with torch.no_grad():
        pred_norm = model(torch.FloatTensor(ctx)[None, :, None]).item()
    pred = pred_norm * std + mean
    last_close = float(closes[-1])
    direction = "up" if pred > last_close else ("down" if pred < last_close else "flat")

    # append-only log; refuse to overwrite an existing row for the same origin_date:
    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_path.exists():
        with open(log_path) as f:
            for row in csv.DictReader(f):
                if row["origin_date"] == origin_date and not row["actual_close"]:
                    raise SystemExit(f"prediction for origin {origin_date} already emitted; refusing to overwrite")
    new = not log_path.exists()
    with open(log_path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({
            "emitted_at_utc": datetime.now(timezone.utc).isoformat(),
            "origin_date": origin_date,
            "target_date": args.target_date or "(next trading session — fill at scoring)",
            "last_observed_close": last_close,
            "predicted_close": round(pred, 6),
            "pred_direction_vs_last_close": direction,
            "model_sha256": EXPECTED_MODEL_SHA256,
            "data_source": source,
            "actual_close": "",
            "hit": "",
            "scored_at_utc": "",
        })
    print(f"EMITTED origin={origin_date} last_close={last_close:.4f} predicted_next_close={pred:.4f} direction={direction}")


def cmd_attach(args):
    log_path = Path(args.log)
    if not log_path.exists():
        raise SystemExit("log does not exist; emit first")
    rows = list(csv.DictReader(open(log_path)))
    found = False
    for row in rows:
        if row["target_date"] == args.target_date and not row["actual_close"]:
            row["actual_close"] = str(args.actual_close)
            last = float(row["last_observed_close"]); act = float(args.actual_close)
            pred_dir = 1 if row["predicted_close"] and float(row["predicted_close"]) > last else (-1 if float(row["predicted_close"]) < last else 0)
            act_dir = 1 if act > last else (-1 if act < last else 0)
            row["hit"] = str(int(pred_dir == act_dir))   # ties (act_dir==0) count as miss unless pred also flat
            row["scored_at_utc"] = datetime.now(timezone.utc).isoformat()
            found = True
    if not found:
        raise SystemExit(f"no unscored row with target_date {args.target_date}")
    # rewrite the file atomically but ONLY changing scored fields of existing rows (append-only semantics preserved for emissions):
    tmp = log_path.with_suffix(".tmp")
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        w.writeheader(); w.writerows(rows)
    tmp.replace(log_path)
    print(f"SCORED target={args.target_date} actual={args.actual_close}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("emit")
    e.add_argument("--closes-parquet"); e.add_argument("--closes-csv")
    e.add_argument("--origin-date-override", dest="origin_date_override")
    e.add_argument("--target-date"); e.add_argument("--log", default=str(PKG / "prospective" / "predictions_log.csv"))
    a = sub.add_parser("attach")
    a.add_argument("--target-date", required=True); a.add_argument("--actual-close", type=float, required=True)
    a.add_argument("--log", default=str(PKG / "prospective" / "predictions_log.csv"))
    args = ap.parse_args()
    if args.cmd == "emit":
        cmd_emit(args)
    else:
        cmd_attach(args)


if __name__ == "__main__":
    main()
