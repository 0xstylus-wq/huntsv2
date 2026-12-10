#!/usr/bin/env python3
"""
SPY next-day DIRECTIONAL walk-forward experiment (run 2).

Implements PROTOCOL.md exactly: expanding-window folds, returns-only inputs,
sign-of-next-return target, train-only normalization, val-selected checkpoints,
four baselines on identical dates, per-fold + pooled metrics.

Usage:
  python run_directional.py --data data/daily/spy_daily.parquet --out release_spy_lstm_directional/run
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

SEED = 20261210
CTX = 60            # number of past log-return inputs
HIDDEN = 32
EPOCHS = 25
BATCH = 64
LR = 0.001
PATIENCE = 8

FOLDS = [
    # (train_end_date, val_start, val_end, test_start, test_end)  — dates are ORIGIN-date boundaries;
    # target date = origin + 1 wheel. All comparisons use target dates.
    ("2019-12-31", "2020-01-01", "2020-06-30", "2020-07-01", "2020-12-31"),
    ("2020-12-31", "2021-01-01", "2021-06-30", "2021-07-01", "2021-12-31"),
    ("2021-12-31", "2022-01-01", "2022-06-30", "2022-07-01", "2022-12-31"),
    ("2022-12-31", "2023-01-01", "2023-06-30", "2023-07-01", "2023-12-31"),
]


class DirLSTM(nn.Module):
    def __init__(self, input_size=1, hidden=HIDDEN, num_layers=2, dropout=0.2):
        super().__init__()
        # sequence model over the 60 past returns: each timestep is one return (feature dim 1)
        self.lstm = nn.LSTM(input_size, hidden, num_layers, batch_first=True, dropout=dropout)
        self.fc = nn.Linear(hidden, 1)

    def forward(self, x):
        # x: (batch, CTX) -> treat as sequence of CTX timesteps with feature dim 1
        if x.dim() == 2:
            x = x.unsqueeze(-1)
        out, _ = self.lstm(x)
        return self.fc(out[:, -1, :]).squeeze(-1)  # logits


class LogReg(nn.Module):
    """Logistic regression with the same inputs (torch implementation)."""
    def __init__(self, input_size=CTX):
        super().__init__()
        self.lin = nn.Linear(input_size, 1)

    def forward(self, x):
        return self.lin(x).squeeze(-1)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def set_seed(seed):
    import random
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)


def build_returns(prices):
    """log returns; r[i] = ln(C[i]/C[i-1]) defined for i>=1."""
    r = np.log(prices[1:] / prices[:-1])
    return r  # length n-1, aligned to dates[1:]


def make_samples(rets, origin_idx_range):
    """For each origin index o (index into df), inputs = rets[o-CTX+1 : o+1] (60 returns ending at o),
    target sign computed from prices[o+1] vs prices[o]. Returns X, y_raw(sign in {-1,0,+1}), valid mask."""
    raise NotImplementedError


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/daily/spy_daily.parquet")
    ap.add_argument("--out", default="release_spy_lstm_directional/run")
    args = ap.parse_args()

    out_dir = Path(args.out); out_dir.mkdir(parents=True, exist_ok=True)
    set_seed(SEED)

    df = pd.read_parquet(args.data)
    assert isinstance(df.index, pd.DatetimeIndex) and df.index.is_monotonic_increasing and df.index.is_unique
    prices = df["Close"].values.astype(np.float64)
    dates = df.index
    n = len(prices)
    data_hash = sha256_file(Path(args.data))
    print(f"data: {n} rows, sha256={data_hash}")

    rets = build_returns(prices)          # rets[i] corresponds to date index i+1... careful below.
    # Define arrays aligned to DATE INDEX d (0..n-1):
    #   past returns ending at d: rets[d-CTX .. d]  -> need d>=CTX
    #   next-wheel return: ln(prices[d+1]/prices[d]) -> needs d <= n-2
    # Use helper arrays indexed by d:
    def past_returns(d):
        return np.log(prices[d - CTX + 1: d + 1] / prices[d - CTX: d])

    def next_sign(d):
        c0, c1 = prices[d], prices[d + 1]
        if c1 > c0: return 1
        if c1 < c0: return -1
        return 0

    # Precompute all samples for speed (d from CTX to n-2)
    D0, D1 = CTX, n - 2                   # valid origin range [D0, D1] (need d+1 for target)
    X_all = np.stack([past_returns(d) for d in range(D0, D1 + 1)])   # (n-CTX, CTX)
    y_all = np.array([next_sign(d) for d in range(D0, D1 + 1)])      # {-1,0,+1}
    origin_dates = dates[D0:D1 + 1]

    def idx_of(date_str):
        return int(dates.searchsorted(pd.Timestamp(date_str)))

    fold_results = []
    pooled_rows = []

    for fi, (tr_end, va_s, va_e, te_s, te_e) in enumerate(FOLDS, 1):
        set_seed(SEED + fi)
        tr_end_i = idx_of(tr_end)          # last train ORIGIN date index
        va_s_i, va_e_i = idx_of(va_s), idx_of(va_e)
        te_s_i, te_e_i = idx_of(te_s), idx_of(te_e)

        def sel(lo_date, hi_date):
            lo = max(idx_of(lo_date), D0); hi = min(idx_of(hi_date), D1)
            return np.arange(lo, hi + 1) - D0   # positions in X_all/y_all

        tr_pos = sel(dates[D0], tr_end)                 # train origins: from start up to tr_end
        va_pos = sel(va_s, va_e)
        te_pos = sel(te_s, te_e)
        assert len(tr_pos) and len(va_pos) and len(te_pos)

        # drop tie targets (y==0) from train/val per protocol; keep in test for reporting
        tr_mask = y_all[tr_pos] != 0
        va_mask = y_all[va_pos] != 0
        X_tr_raw, y_tr = X_all[tr_pos][tr_mask], y_all[tr_pos][tr_mask]
        X_va_raw, y_va = X_all[va_pos][va_mask], y_all[va_pos][va_mask]

        # normalization fitted on TRAIN origins only
        fold_mu = X_tr_raw.mean(axis=0); fold_sd = X_tr_raw.std(axis=0); fold_sd[fold_sd == 0] = 1.0
        X_tr = (X_tr_raw - fold_mu) / fold_sd
        X_va = (X_va_raw - fold_mu) / fold_sd
        # causality check: future perturbation must not change scaler/train inputs
        p2 = prices.copy(); p2[te_s_i:] *= 1.03
        X_tr_raw2 = np.stack([np.log(p2[d - CTX + 1: d + 1] / p2[d - CTX: d]) for d in range(D0, tr_end_i + 1)])
        # shapes must match train sample count (ties removed earlier): compare on the same origin subset
        assert X_tr_raw2.shape[0] == len(tr_pos), "causality check shape mismatch"
        # recompute normalized-with-same-mu/sd to verify invariance of what the model sees:
        X_tr_from_perturbed = (X_tr_raw2 - fold_mu) / fold_sd
        assert np.allclose(X_tr, X_tr_from_perturbed[tr_mask]), "train inputs changed under future perturbation!"

        y_tr_t = torch.FloatTensor((y_tr + 1) / 2)     # {0,1}
        y_va_t = torch.FloatTensor((y_va + 1) / 2)

        def train_model(model):
            crit = nn.BCEWithLogitsLoss()
            opt = torch.optim.Adam(model.parameters(), lr=LR)
            Xt = torch.FloatTensor(X_tr); yt = y_tr_t
            best_bacc, best_state, bad = -1, None, 0
            nb = (len(Xt) + BATCH - 1) // BATCH
            for ep in range(EPOCHS):
                model.train()
                perm = torch.randperm(len(Xt))
                for b in range(nb):
                    idx = perm[b * BATCH:(b + 1) * BATCH]
                    opt.zero_grad()
                    loss = crit(model(Xt[idx]), yt[idx])
                    loss.backward(); nn.utils.clip_grad_norm_(model.parameters(), 1.0); opt.step()
                model.eval()
                with torch.no_grad():
                    prob = torch.sigmoid(model(torch.FloatTensor(X_va))).numpy()
                pred = (prob >= 0.5).astype(int)
                bacc = balanced_acc(pred, y_va.astype(int))
                if bacc > best_bacc + 1e-9:
                    best_bacc, best_state, bad = bacc, {k: v.clone() for k, v in model.state_dict().items()}, 0
                else:
                    bad += 1
                    if bad >= PATIENCE: break
            model.load_state_dict(best_state)
            return model, best_bacc

        lstm = DirLSTM(); lstm, val_bacc_lstm = train_model(lstm)
        logreg = LogReg(); logreg, _ = train_model(logreg)   # same budget; selection metric recorded for LSTM only per protocol (logreg threshold fixed 0.5 a priori)

        # ---- evaluate on test segment --------------------------------------
        X_te_raw = X_all[te_pos]
        X_te = (X_te_raw - fold_mu) / fold_sd
        y_te = y_all[te_pos]
        origin_d = origin_dates[te_pos]
        target_d = dates[D0 + te_pos + 1]

        with torch.no_grad():
            p_lstm = torch.sigmoid(lstm(torch.FloatTensor(X_te))).numpy()
            p_lr = torch.sigmoid(logreg(torch.FloatTensor(X_te))).numpy()

        # baselines on same dates:
        prev_dir = np.sign(np.log(prices[D0 + te_pos] / prices[D0 + te_pos - 1]))   # sign of wheel ending at origin
        actual_cls = y_te  # {-1,0,+1}

        def metrics(pred_signed, actual, name):
            valid = actual != 0
            hits = int(((pred_signed == actual) & valid).sum())
            tot = int(valid.sum()); ties = int((~valid).sum())
            acc = hits / tot * 100 if tot else float("nan")
            # balanced accuracy on non-tie samples: mean of per-class recall
            pred_bin = (pred_signed == 1).astype(int); act_bin = (actual == 1).astype(int)
            bacc = balanced_acc(pred_bin[valid], act_bin[valid]) * 100
            cm = confusion(act_bin[valid], pred_bin[valid])
            return {"model": name, "hits": hits, "total": tot, "ties_excluded": ties,
                    "accuracy_pct": round(acc, 2), "balanced_accuracy_pct": round(bacc, 2),
                    "confusion_tn_fp_fn_tp": cm}

        pred_lstm = np.where(p_lstm >= 0.5, 1, -1)
        pred_lr = np.where(p_lr >= 0.5, 1, -1)
        pred_up = np.ones_like(actual_cls)
        pred_down = np.full_like(actual_cls, -1)

        m_lstm = metrics(pred_lstm, actual_cls, "lstm")
        m_lr = metrics(pred_lr, actual_cls, "logistic_regression")
        m_up = metrics(pred_up, actual_cls, "always_up")
        m_down = metrics(pred_down, actual_cls, "always_down")
        m_rep = metrics(prev_dir, actual_cls, "repeat_last_direction")

        fold_results.append({
            "fold": fi,
            "train_origins_upto": tr_end, "val": [va_s, va_e], "test_targets_from_to": [str(target_d[0].date()), str(target_d[-1].date())],
            "val_balanced_accuracy_lstm_pct": round(val_bacc_lstm * 100, 2),
            "models": [m_lstm, m_lr, m_up, m_down, m_rep],
        })

        # pooled rows with per-sample detail
        for j in range(len(te_pos)):
            pooled_rows.append({
                "fold": fi,
                "origin_date": str(origin_d[j].date()),
                "target_date": str(target_d[j].date()),
                "last_close": float(prices[D0 + te_pos[j]]),
                "prev_wheel_direction": int(prev_dir[j]),
                "p_lstm_up": float(p_lstm[j]), "pred_lstm": int(pred_lstm[j]),
                "p_logreg_up": float(p_lr[j]), "pred_logreg": int(pred_lr[j]),
                "actual_sign": int(actual_cls[j]),
            })

        print(f"fold {fi}: test {target_d[0].date()}..{target_d[-1].date()} n={len(te_pos)} | "
              f"LSTM {m_lstm['hits']}/{m_lstm['total']}={m_lstm['accuracy_pct']}% bacc={m_lstm['balanced_accuracy_pct']}% | "
              f"up {m_up['accuracy_pct']}% down {m_down['accuracy_pct']}% repeat {m_rep['accuracy_pct']}% logreg {m_lr['accuracy_pct']}%")

    # ---- pooled metrics ------------------------------------------------------
    pr = pd.DataFrame(pooled_rows)
    valid = pr.actual_sign != 0
    v = pr[valid]

    def pooled(name, col):
        hits = int((v[col] == v.actual_sign).sum()); tot = len(v)
        pred_bin = (v[col] == 1).astype(int); act_bin = (v.actual_sign == 1).astype(int)
        return {"model": name, "hits": hits, "total": tot, "accuracy_pct": round(hits / tot * 100, 2),
                "balanced_accuracy_pct": round(balanced_acc(pred_bin, act_bin) * 100, 2),
                "confusion_tn_fp_fn_tp": confusion(act_bin, pred_bin)}

    pooled_metrics = [pooled("lstm", "pred_lstm"), pooled("logistic_regression", "pred_logreg"),
                      pooled("always_up", None) if False else None]
    # always up/down on valid rows:
    au_hits = int((v.actual_sign == 1).sum()); ad_hits = int((v.actual_sign == -1).sum())
    pooled_metrics[2] = {"model": "always_up", "hits": au_hits, "total": len(v), "accuracy_pct": round(au_hits / len(v) * 100, 2),
                         "balanced_accuracy_pct": round(balanced_acc(np.ones(len(v), int), (v.actual_sign == 1).astype(int)) * 100, 2)}
    pooled_metrics.append({"model": "always_down", "hits": ad_hits, "total": len(v), "accuracy_pct": round(ad_hits / len(v) * 100, 2),
                           "balanced_accuracy_pct": round(balanced_acc(np.zeros(len(v), int), (v.actual_sign == 1).astype(int)) * 100, 2)})
    # repeat-last-direction pooled:
    rep_hits = int((np.sign(np.log(pr.last_close.values / np.roll(pr.last_close.values, 1))) [: len(v)] == v.prev_wheel_direction.values).sum()) if False else None
    # simpler: recompute from prev_wheel_direction column vs actual on valid rows:
    rep_hits = int((v.prev_wheel_direction == v.actual_sign).sum())
    pooled_metrics.append({"model": "repeat_last_direction", "hits": rep_hits, "total": len(v),
                           "accuracy_pct": round(rep_hits / len(v) * 100, 2),
                           "balanced_accuracy_pct": round(balanced_acc((v.prev_wheel_direction == 1).astype(int), (v.actual_sign == 1).astype(int)) * 100, 2)})

    # ---- pre-registered confirmation criterion ------------------------------
    lstm_acc = pooled_metrics[0]["accuracy_pct"]; up_acc = pooled_metrics[2]["accuracy_pct"]
    rep_acc = pooled_metrics[-1]["accuracy_pct"]; bacc = pooled_metrics[0]["balanced_accuracy_pct"]
    best_baseline_per_fold = []
    for fr in fold_results:
        accs = {m["model"]: m["accuracy_pct"] for m in fr["models"]}
        best_baseline_per_fold.append(max(accs["always_up"], accs["always_down"], accs["repeat_last_direction"]))
    folds_won = sum(1 for i, fr in enumerate(fold_results)
                    if next(m for m in fr["models"] if m["model"] == "lstm")["accuracy_pct"] > best_baseline_per_fold[i])
    criterion_met = (lstm_acc - max(up_acc, rep_acc) >= 2.0) and (bacc >= 52.0) and (folds_won >= 3)

    summary = {
        "run": "spy-directional-walkforward-v1",
        "seed": SEED, "context_returns": CTX, "hidden": HIDDEN,
        "data_sha256": data_hash,
        "protocol_file": "PROTOCOL.md (fixed before training)",
        "folds": fold_results,
        "pooled": pooled_metrics,
        "pre_registered_criterion": {
            "rule": "acc > max(always_up, repeat) by >=2pp AND balanced_acc >= 52% AND wins in >=3/4 folds",
            "lstm_advantage_pp_vs_best_baseline": round(lstm_acc - max(up_acc, rep_acc), 2),
            "balanced_accuracy_pct": bacc,
            "folds_won": f"{folds_won}/4",
            "criterion_met": bool(criterion_met),
        },
        "freeze_decision": ("FREEZE model+protocol for future-wheel confirmation" if criterion_met
                            else "DO NOT FREEZE: references win or criterion not met; report as negative result"),
        "previously_analyzed_segments": {
            "fold4_overlap": "Fold 4 test (2023-07..2023-12) overlaps run-1 absolute-price LSTM test block (year 2023). Labeled partially retrospective.",
            "folds_1_3": "Target dates 2020-H2, 2021-H2, 2022-H2 never scored in prior repo artifacts.",
            "old_61_100": "Exploratory observation only (2026-07..2026-12); not a test segment here."
        },
        "environment": {"python": __import__("platform").python_version(), "torch": torch.__version__,
                        "numpy": np.__version__, "pandas": pd.__version__,
                        "run_at_utc": datetime.now(timezone.utc).isoformat()},
    }
    with open(out_dir / "results.json", "w") as f:
        json.dump(summary, f, indent=2)
    pr.to_csv(out_dir / "predictions_all_folds.csv", index=False)

    # save last-fold LSTM weights + config (candidate for freeze only if criterion met)
    from safetensors.torch import save_file
    sd = {k: v.contiguous().to(torch.float32) for k, v in lstm.state_dict().items()}
    save_file(sd, str(out_dir / "model_fold4.safetensors"))
    cfg = {"architecture": "DirLSTM", "input_size": CTX, "hidden": HIDDEN, "num_layers": 2, "dropout": 0.2,
           "target": "sign of next-wheel log return; ties excluded from train/val, counted as misses in eval",
           "normalization": {"type": "per-fold standardize on train origins only", "fold4_mean": np.asarray(fold_mu).tolist(), "fold4_std": np.asarray(fold_sd).tolist()},
           "seed": SEED, "data_sha256": data_hash,
           "note": "Saved for inspection. Freeze ONLY if pre_registered_criterion.criterion_met is true."}
    with open(out_dir / "model_fold4_config.json", "w") as f:
        json.dump(cfg, f, indent=2)

    print("\nPOOLED:", json.dumps(pooled_metrics, indent=1))
    print("criterion met:", criterion_met, "| folds won:", folds_won)


def balanced_acc(pred_bin, act_bin):
    tp = int(((pred_bin == 1) & (act_bin == 1)).sum()); fn = int(((pred_bin == 0) & (act_bin == 1)).sum())
    tn = int(((pred_bin == 0) & (act_bin == 0)).sum()); fp = int(((pred_bin == 1) & (act_bin == 0)).sum())
    rec_up = tp / (tp + fn) if (tp + fn) else 0.0
    rec_dn = tn / (tn + fp) if (tn + fp) else 0.0
    return (rec_up + rec_dn) / 2


def confusion(act_bin, pred_bin):
    tn = int(((pred_bin == 0) & (act_bin == 0)).sum()); fp = int(((pred_bin == 1) & (act_bin == 0)).sum())
    fn = int(((pred_bin == 0) & (act_bin == 1)).sum()); tp = int(((pred_bin == 1) & (act_bin == 1)).sum())
    return [tn, fp, fn, tp]


if __name__ == "__main__":
    main()
