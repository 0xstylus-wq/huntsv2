#!/usr/bin/env python3
"""
Phase 3, part 3: main experiment — daily direction with and without intraday session information.

Question: does adding information known at the close of the session (path of the 1h candles, range, volume)
to the 60 past daily log returns improve next-day direction prediction for SPY?

Design (fixed before training):
- Same dates and labels for both variants. Label = sign of next wheel's return (ties excluded from train/val,
  counted as misses in eval). Variant A: 60 daily log returns only. Variant B: same 60 returns + session features
  known at close: per-1h-candle path summary (returns of each completed hourly bucket), day range (high-low)/close,
  volume relative to its trailing median. All features use data available AT OR BEFORE the origin day's close.
- Models: logistic regression first (fixed capacity, threshold 0.5 a priori), then LSTM (hidden=32, 2 layers).
- Walk-forward identical to Run 2 folds (train <= Y-end, val = next H1, test = next H2; tests 2020-H2..2023-H2).
  Fold 4 overlaps run-1/run-2 inspected blocks -> labeled retrospective. Folds 1-3 never scored before.
- Normalization fitted per fold on TRAIN origins only (per-feature standardization). Checkpoint by validation
  balanced accuracy; seed declared. No threshold tuning on test.
- Baselines on identical dates: always-up, always-down, repeat-last-direction.
- Metrics per segment: hits/total, accuracy, balanced accuracy, ROC-AUC (sklearn), confusion matrix.

Intraday source: release_spy_phase3/spy_1h_candles_rth.parquet (built from Syncster 1m RTH bars; UNADJUSTED prices —
session features are ratios/ranges/volume which are adjustment-invariant within a day; daily returns come from the
adjusted parquet as in previous runs).

Usage: python run_phase3_main.py --out release_spy_phase3/run_main
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.metrics import roc_auc_score

SEED = 20261211
CTX = 60            # daily returns context
HIDDEN = 32
EPOCHS = 25
BATCH = 64
LR = 0.001
PATIENCE = 8

FOLDS = [
    ("2019-12-31", "2020-01-01", "2020-06-30", "2020-07-01", "2020-12-31"),
    ("2020-12-31", "2021-01-01", "2021-06-30", "2021-07-01", "2021-12-31"),
    ("2021-12-31", "2022-01-01", "2022-06-30", "2022-07-01", "2022-12-31"),
    ("2022-12-31", "2023-01-01", "2023-06-30", "2023-07-01", "2023-12-31"),
]


class LSTMDir(nn.Module):
    def __init__(self, in_dim, hidden=HIDDEN, layers=2, dropout=0.2):
        super().__init__()
        # sequence over CTX timesteps of (daily return + session features broadcast per day? No:)
        # Design: sequence = last CTX daily returns (1 feature); session features enter as a static vector
        # concatenated to the final hidden state before the classifier head. This keeps "same inputs" semantics:
        # variant A uses only the sequence; variant B adds the static block.
        self.lstm = nn.LSTM(1, hidden, layers, batch_first=True, dropout=dropout)
        self.head_in = hidden + in_dim          # in_dim = number of extra static features (0 for A, >0 for B)
        self.fc = nn.Linear(self.head_in, 1)

    def forward(self, seq, static=None):
        out, _ = self.lstm(seq.unsqueeze(-1))
        h = out[:, -1, :]
        if static is not None and static.shape[1] > 0:
            h = torch.cat([h, static], dim=1)
        return self.fc(h).squeeze(-1)


class LogRegDir(nn.Module):
    def __init__(self, in_dim):
        super().__init__()
        # input dim = CTX (flattened sequence) + in_dim static features
        self.lin = nn.Linear(CTX + in_dim, 1)

    def forward(self, seq, static=None):
        x = seq.reshape(len(seq), -1)
        if static is not None and static.shape[1] > 0:
            x = torch.cat([x, static], dim=1)
        return self.lin(x).squeeze(-1)


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def set_seed(s):
    import random
    random.seed(s); np.random.seed(s); torch.manual_seed(s)


def balanced_acc(pred_bin, act_bin):
    tp = int(((pred_bin == 1) & (act_bin == 1)).sum()); fn = int(((pred_bin == 0) & (act_bin == 1)).sum())
    tn = int(((pred_bin == 0) & (act_bin == 0)).sum()); fp = int(((pred_bin == 1) & (act_bin == 0)).sum())
    ru = tp / (tp + fn) if tp + fn else 0.0
    rd = tn / (tn + fp) if tn + fp else 0.0
    return (ru + rd) / 2


def confusion(act, pred):
    return [int(((pred == 0) & (act == 0)).sum()), int(((pred == 1) & (act == 0)).sum()),
            int(((pred == 0) & (act == 1)).sum()), int(((pred == 1) & (act == 1)).sum())]


def build_session_features(candles_path, dates_index):
    """Per calendar day: list of completed-hourly-bucket log returns within RTH (known at close),
    day range, volume vs trailing 20-day median. Returns dict date -> feature vector (fixed length via padding mask)."""
    c = pd.read_parquet(candles_path)
    c.index = pd.to_datetime(c.index)
    days = sorted(set(c.index.normalize()))
    # hourly bucket returns within each day: close-to-close of consecutive buckets in same day + open->first close
    feats = {}
    vol_hist = []
    for d in days:
        day_c = c[c.index.normalize() == d].sort_index()
        if len(day_c) == 0:
            continue
        # path: returns between consecutive bucket closes (within the day), plus first bucket open->close
        prices = [day_c['open'].iloc[0]] + list(day_c['close'].values)
        rets = [np.log(prices[i + 1] / prices[i]) for i in range(len(prices) - 1)]
        rng = (day_c['high'].max() - day_c['low'].min()) / day_c['close'].iloc[-1]
        vol = float(day_c['volume'].sum())
        vol_hist.append(vol)
        med20 = float(np.median(vol_hist[-20:])) if len(vol_hist) >= 5 else vol
        vol_rel = vol / med20 if med20 > 0 else 1.0
        feats[pd.Timestamp(d)] = {"hourly_rets": rets, "range": rng, "vol_rel": vol_rel}
    return feats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/daily/spy_daily.parquet")
    ap.add_argument("--candles", default="release_spy_phase3/spy_1h_candles_rth.parquet")
    ap.add_argument("--out", default="release_spy_phase3/run_main")
    args = ap.parse_args()
    out_dir = Path(args.out); out_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_parquet(args.data)
    prices = df["Close"].values.astype(np.float64)
    dates = df.index
    n = len(prices)
    data_hash = sha256_file(Path(args.data))
    candles_hash = sha256_file(Path(args.candles))

    sess = build_session_features(Path(args.candles), dates)
    # max hourly buckets per day observed (for fixed-width vector): compute
    max_buckets = max(len(v["hourly_rets"]) for v in sess.values())
    print(f"session features: {len(sess)} days, max hourly-bucket returns/day = {max_buckets}")

    D0, D1 = CTX, n - 2   # valid origin range (need d+1 target)

    def daily_returns(d):
        return np.log(prices[d - CTX + 1: d + 1] / prices[d - CTX: d])

    def next_sign(d):
        c0, c1 = prices[d], prices[d + 1]
        return 1 if c1 > c0 else (-1 if c1 < c0 else 0)

    def session_vec(d_date, variant_b=True):
        f = sess.get(pd.Timestamp(d_date))
        if f is None or not variant_b:
            return np.zeros(0)
        hr = f["hourly_rets"]
        padded = np.zeros(max_buckets); padded[:len(hr)] = hr
        return np.concatenate([padded, [f["range"], f["vol_rel"]]])

    def idx_of(s):
        return int(dates.searchsorted(pd.Timestamp(s)))

    results_folds = []
    all_rows = []

    for fi, (tr_end, va_s, va_e, te_s, te_e) in enumerate(FOLDS, 1):
        set_seed(SEED + fi)
        tr_end_i, va_s_i, va_e_i, te_s_i, te_e_i = map(idx_of, [tr_end, va_s, va_e, te_s, te_e])

        def positions(lo, hi):
            lo = max(idx_of(lo), D0); hi = min(idx_of(hi), D1)
            return np.arange(lo, hi + 1) - D0

        tr_pos = positions(dates[D0], tr_end)
        va_pos = positions(va_s, va_e)
        te_pos = positions(te_s, te_e)

        y_all = np.array([next_sign(d) for d in range(D0, D1 + 1)])
        # variant A inputs: daily returns only; variant B adds session vector per origin day
        seqA = {p: daily_returns(D0 + p) for p in tr_pos.tolist() + va_pos.tolist() + te_pos.tolist()}
        sessB = {p: session_vec(dates[D0 + p]) for p in tr_pos.tolist() + va_pos.tolist() + te_pos.tolist()}

        def assemble(pos, variant):
            Xs = np.stack([seqA[p] for p in pos])
            if variant == "B":
                S = np.stack([sessB[p] for p in pos]) if len(sessB[tr_pos[0]]) else None
                # ensure consistent width: some days may lack session data (pre-2016); use zeros with same width
                width = max((len(sessB[p]) for p in pos), default=0)
                S = np.stack([np.concatenate([sessB[p], np.zeros(width - len(sessB[p]))]) if len(sessB[p]) < width else sessB[p] for p in pos]) if width else None
            else:
                S = None
            ys = y_all[pos]
            m = ys != 0
            return Xs, S, ys, m

        fold_res = {"fold": fi, "train_upto": tr_end, "val": [va_s, va_e],
                    "test_from_to": [str(dates[te_s_i + 1].date()), str(dates[min(te_e_i + 1, D1)].date())]}

        for variant in ["A", "B"]:
            Xs_raw, S_raw, ys_all_pos, mask = assemble(tr_pos, variant) if False else (None,)*4
            # recompute cleanly per split:
            def get_split(pos):
                X = np.stack([seqA[p] for p in pos])
                width = max((len(sessB[p]) for p in tr_pos), default=0) if variant == "B" else 0
                if variant == "B" and width > 0:
                    S = np.stack([np.concatenate([sessB[p], np.zeros(width - len(sessB[p]))])[:width] for p in pos])
                else:
                    S = None
                y = y_all[pos]; m = y != 0
                return X, S, y, m

            Xtr, Str, ytr_raw, mtr = get_split(tr_pos)
            Xva, Sva, yva_raw, mva = get_split(va_pos)
            Xte, Ste, yte, _ = get_split(te_pos)

            # drop ties for train/val
            Xtr_t, ytr = Xtr[mtr], ytr_raw[mtr]
            Str_t = Str[mtr] if Str is not None else None
            Xva_t, yva = Xva[mva], yva_raw[mva]
            Sva_t = Sva[mva] if Sva is not None else None

            # per-feature standardization fitted on TRAIN only (sequence features standardized jointly across timesteps)
            mu_seq = Xtr_t.mean(axis=(0, 1)) if Xtr_t.ndim == 2 else float(Xtr_t.mean())
            sd_arr = Xtr_t.std(axis=(0, 1)) if Xtr_t.ndim == 2 else np.array([Xtr_t.std()])
            sd_arr = np.asarray(sd_arr, dtype=float); sd_arr[sd_arr == 0] = 1.0
            mu_seq = np.asarray(mu_seq, dtype=float)
            def norm_seq(X): return (X - mu_seq) / sd_arr
            Xtr_n, Xva_n, Xte_n = norm_seq(Xtr_t), norm_seq(Xva), norm_seq(Xte)

            if Str_t is not None:
                mu_s = Str_t.mean(axis=0); sd_s = Str_t.std(axis=0); sd_s[sd_s == 0] = 1
                def norm_s(S): return (S - mu_s) / sd_s
                Str_n, Sva_n, Ste_n = norm_s(Str_t), norm_s(Sva), norm_s(Ste)
            else:
                Str_n = Sva_n = Ste_n = None

            in_dim_static = 0 if Str_t is None else Str_t.shape[1]

            def train_eval(model_cls):
                set_seed(SEED + fi)
                model = model_cls(in_dim_static)
                crit = nn.BCEWithLogitsLoss()
                opt = torch.optim.Adam(model.parameters(), lr=LR)
                Xt = torch.FloatTensor(Xtr_n); St = None if Str_n is None else torch.FloatTensor(Str_n)
                yt = torch.FloatTensor((ytr + 1) / 2)
                Xv = torch.FloatTensor(Xva_n); Sv = None if Sva_n is None else torch.FloatTensor(Sva_n)
                yv = (yva + 1) // 2   # {0,1} for bacc on non-tie val samples
                best_bacc, best_state, bad = -1, None, 0
                nb = (len(Xt) + BATCH - 1) // BATCH
                for ep in range(EPOCHS):
                    model.train()
                    perm = torch.randperm(len(Xt))
                    for b in range(nb):
                        i = perm[b * BATCH:(b + 1) * BATCH]
                        opt.zero_grad()
                        loss = crit(model(Xt[i], None if St is None else St[i]), yt[i])
                        loss.backward(); nn.utils.clip_grad_norm_(model.parameters(), 1.0); opt.step()
                    model.eval()
                    with torch.no_grad():
                        prob = torch.sigmoid(model(Xv, Sv)).numpy()
                    bacc = balanced_acc((prob >= 0.5).astype(int), yv)
                    if bacc > best_bacc + 1e-9:
                        best_bacc, best_state, bad = bacc, {k: v.clone() for k, v in model.state_dict().items()}, 0
                    else:
                        bad += 1
                        if bad >= PATIENCE: break
                model.load_state_dict(best_state)
                with torch.no_grad():
                    p_te = torch.sigmoid(model(torch.FloatTensor(Xte_n), None if Ste_n is None else torch.FloatTensor(Ste_n))).numpy()
                return model, best_bacc, p_te

            for mname, cls in [("logreg", LogRegDir), ("lstm", LSTMDir)]:
                model, val_bacc, p_te = train_eval(cls)
                pred = (p_te >= 0.5).astype(int)          # threshold fixed a priori at 0.5
                act = (yte + 1) // 2                       # {0,1}; ties (0->0) counted as misses for both classes? 
                # careful: yte includes ties mapped to 0; exclude them from metrics but keep rows for CSV with flag
                valid = yte != 0
                act_v = act[valid]; pred_v = pred[valid]; p_v = p_te[valid]
                hits = int((pred_v == act_v).sum()); tot = int(valid.sum())
                auc = float(roc_auc_score(act_v, p_v)) if len(np.unique(act_v)) > 1 else float("nan")
                fold_res.setdefault(variant, {})[mname] = {
                    "hits": hits, "total": tot, "accuracy_pct": round(hits / tot * 100, 2),
                    "balanced_accuracy_pct": round(balanced_acc(pred_v, act_v) * 100, 2),
                    "roc_auc": round(auc, 4), "confusion_tn_fp_fn_tp": confusion(act_v, pred_v),
                    "val_balanced_accuracy_pct": round(val_bacc * 100, 2),
                }
                # baselines on same valid rows:
                origin_dates = [dates[D0 + p] for p in te_pos]
                prev_dir = np.array([np.sign(np.log(prices[D0 + p] / prices[D0 + p - 1])) for p in te_pos])
                act_signed = yte[valid]; pred_signed = np.where(pred_v == 1, 1, -1)
                up_hits = int((act_signed == 1).sum()); down_hits = int((act_signed == -1).sum())
                rep_hits = int((prev_dir[valid] == act_signed).sum())
                fold_res.setdefault("baselines", {})[f"fold{fi}"] = {
                    "always_up": {"hits": up_hits, "total": tot, "accuracy_pct": round(up_hits / tot * 100, 2)},
                    "always_down": {"hits": down_hits, "total": tot, "accuracy_pct": round(down_hits / tot * 100, 2)},
                    "repeat_last_direction": {"hits": rep_hits, "total": tot, "accuracy_pct": round(rep_hits / tot * 100, 2)},
                }
                # store rows for CSV (all test origins incl ties)
                for j, p in enumerate(te_pos):
                    all_rows.append({
                        "fold": fi, "variant": variant, "model": mname,
                        "origin_date": str(dates[D0 + p].date()),
                        "target_date": str(dates[D0 + p + 1].date()),
                        "p_up": float(p_te[j]), "pred": int(pred[j]),
                        "actual_sign": int(yte[j]), "tie": int(yte[j] == 0),
                    })

        print(f"fold {fi} done: " + " | ".join(
            f"{v}/{m}: acc={fold_res[v][m]['accuracy_pct']}% auc={fold_res[v][m]['roc_auc']}"
            for v in ["A", "B"] for m in ["logreg", "lstm"]))
        results_folds.append(fold_res)

    # pooled metrics across folds per variant/model (concatenate valid rows):
    rdf = pd.DataFrame(all_rows)
    rv = rdf[rdf.tie == 0]
    pooled = []
    for variant in ["A", "B"]:
        for mname in ["logreg", "lstm"]:
            sub = rv[(rv.variant == variant) & (rv.model == mname)]
            act = ((sub.actual_sign + 1) // 2).values; pred = sub.pred.values; p = sub.p_up.values
            pooled.append({"variant": variant, "model": mname, "hits": int((pred == act).sum()), "total": len(sub),
                           "accuracy_pct": round((pred == act).mean() * 100, 2),
                           "balanced_accuracy_pct": round(balanced_acc(pred, act) * 100, 2),
                           "roc_auc": round(float(roc_auc_score(act, p)), 4)})
    # baselines pooled:
    subA = rv[(rv.variant == "A") & (rv.model == "logreg")]
    act_s = ((subA.actual_sign + 1) // 2).values
    pooled.append({"variant": "-", "model": "always_up", "hits": int((act_s == 1).sum()), "total": len(subA),
                   "accuracy_pct": round((act_s == 1).mean() * 100, 2)})
    pooled.append({"variant": "-", "model": "always_down", "hits": int((act_s == 0).sum()), "total": len(subA),
                   "accuracy_pct": round((act_s == 0).mean() * 100, 2)})

    summary = {
        "run": "phase3-main-daily-direction-intraday-features-v1",
        "seed": SEED, "data_sha256": data_hash, "candles_sha256": candles_hash,
        "folds": results_folds, "pooled": pooled,
        "notes": {
            "variant_A": "60 daily log returns only",
            "variant_B": "A + session-known-at-close features: hourly bucket path returns (fixed-width padded), day range/close, volume vs trailing-20d median",
            "threshold": "0.5 fixed a priori for all models; no test tuning",
            "fold4_overlap": "test 2023-H2 overlaps previously inspected blocks (run1/run2); labeled retrospective",
            "intraday_adjustment": "Syncster unadjusted; features are within-day ratios/ranges/volume (adjustment-invariant); daily returns from adjusted parquet",
        },
        "environment": {"python": __import__("platform").python_version(), "torch": torch.__version__,
                        "numpy": np.__version__, "pandas": pd.__version__,
                        "sklearn": __import__("sklearn").__version__,
                        "run_at_utc": datetime.now(timezone.utc).isoformat()},
    }
    with open(out_dir / "results.json", "w") as f:
        json.dump(summary, f, indent=2)
    rdf.to_csv(out_dir / "predictions_all.csv", index=False)
    print("\nPOOLED:")
    for p in pooled:
        print(" ", p)


if __name__ == "__main__":
    main()
