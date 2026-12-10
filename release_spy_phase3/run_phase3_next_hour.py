#!/usr/bin/env python3
"""
Phase 3, part 4b: NEXT-HOUR direction — separate experiment from the daily forecast.

Uses ONLY complete pairs of hourly candles within the SAME session (no cross-session pairs).
For each origin hour h in a day with >=2 completed RTH buckets... design decision fixed here:
- Origin = close of an hourly bucket k (k=0..5 for full days; early-close days have fewer).
- Target = direction of the NEXT bucket's return within the same session (close[k+1] vs close[k]).
  Only pairs where BOTH buckets are complete (60 minutes) and in the same session are used.
- Features: log returns of the previous up to 6 hourly buckets (padded with NaN->0 mask? simpler: require
  full 6-bucket history within the session; sessions have >=7 buckets on normal days so most origins qualify).
  To keep it simple and leak-free: features = last min(6, available) bucket returns ending at origin bucket,
  standardized per-fold on train only. Model: logistic regression (primary; small data) + LSTM secondary.
- Walk-forward by YEAR of session date: train <= Y, val = next H1 sessions, test = next H2 sessions,
  same fold boundaries as daily experiment where dates allow (Syncster starts 2016-01-04).
- Baselines on identical pairs: always-up, always-down, repeat-last-bucket-direction.
- Report per hour-of-day bucket of the ORIGIN candle and pooled; label retrospective overlaps.

Usage: python run_phase3_next_hour.py --out release_spy_phase3/run_next_hour
"""
import argparse, json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np, pandas as pd, torch, torch.nn as nn
from sklearn.metrics import roc_auc_score

SEED = 20261212
HIST = 3          # hourly-bucket history length (complete same-session buckets only; with 6 complete buckets/day this yields 2 origins per normal day)
EPOCHS_LR = 30
LR = 0.005

FOLD_YEARS = [(2019, "2020"), (2020, "2021"), (2021, "2022"), (2022, "2023")]
# train: sessions with date <= Dec-31 of first year; val: H1 of second year; test: H2 of second year.

class LogRegH(nn.Module):
    def __init__(self, d):
        super().__init__(); self.lin = nn.Linear(d, 1)
    def forward(self, x): return self.lin(x).squeeze(-1)

def balanced_acc(pred, act):
    tp=int(((pred==1)&(act==1)).sum()); fn=int(((pred==0)&(act==1)).sum())
    tn=int(((pred==0)&(act==0)).sum()); fp=int(((pred==1)&(act==0)).sum())
    ru=tp/(tp+fn) if tp+fn else 0; rd=tn/(tn+fp) if tn+fp else 0
    return (ru+rd)/2

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candles", default="release_spy_phase3/spy_1h_candles_rth.parquet")
    ap.add_argument("--out", default="release_spy_phase3/run_next_hour")
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)

    c = pd.read_parquet(args.candles)
    c.index = pd.to_datetime(c.index)
    # keep only COMPLETE buckets (60 minutes), same-session by construction (anchored 09:30, <16:00):
    comp = c[c.n_minutes == 60].copy()
    print("complete hourly candles:", len(comp))

    # build per-day sequences of bucket closes and returns:
    days = sorted(set(comp.index.normalize()))
    samples = []   # dict per sample
    for d in days:
        day = comp[comp.index.normalize() == d].sort_index()
        if len(day) < 2 + HIST:      # need HIST history buckets + origin + next bucket
            continue
        closes = day['close'].values
        rets = np.log(closes[1:] / closes[:-1])     # rets[i] = return of bucket i+1 relative to bucket i close
        hours = [t.hour for t in day.index]         # hour label of each bucket's START (09,10,...)
        # origin at bucket k (close known): history = rets[k-HIST:k], target sign = rets[k] (return INTO bucket k+1? careful:)
        # closes[i] is close of bucket i; rets[i]=log(closes[i+1]/closes[i]) is the return realized during bucket i+1.
        # If origin = close of bucket k, the NEXT wheel's direction = sign(rets[k]) (return from close[k] to close[k+1]).
        for k in range(HIST, len(closes) - 1):
            hist = rets[k-HIST:k]
            tgt = np.sign(rets[k])
            if tgt == 0: 
                samples.append({"date": d, "hour": hours[k], "hist": hist, "target": 0, "prev_dir": np.sign(hist[-1])})
            else:
                samples.append({"date": d, "hour": hours[k], "hist": hist, "target": int(tgt), "prev_dir": int(np.sign(hist[-1]))})
    print("samples:", len(samples), "| ties:", sum(1 for s in samples if s["target"]==0))

    sdf = pd.DataFrame(samples)
    sdf["date"] = pd.to_datetime(sdf["date"])

    folds_out = []; rows = []
    for (y_train, y_test) in FOLD_YEARS:
        tr = sdf[sdf.date <= f"{y_train}-12-31"]
        va = sdf[(sdf.date >= f"{y_test}-01-01") & (sdf.date <= f"{y_test}-06-30")]
        te = sdf[(sdf.date >= f"{y_test}-07-01") & (sdf.date <= f"{y_test}-12-31")]
        tr_v = tr[tr.target != 0]; va_v = va[va.target != 0]; te_all = te
        Xtr = np.stack(tr_v["hist"].values); mu = Xtr.mean(0); sd = Xtr.std(0); sd[sd==0]=1
        nrm = lambda H: (np.stack(H) - mu) / sd
        Xt = torch.FloatTensor(nrm(tr_v["hist"].values)); yt = torch.FloatTensor((tr_v.target.values+1)/2)
        Xva_t = torch.FloatTensor(nrm(va_v["hist"].values)); yv = ((va_v.target.values+1)//2)

        # logistic regression with early stopping on val bacc:
        torch.manual_seed(SEED + y_train)
        model = LogRegH(HIST); crit = nn.BCEWithLogitsLoss(); opt = torch.optim.Adam(model.parameters(), lr=LR)
        best, bad, best_state = -1, 0, None
        nb = (len(Xt)+64-1)//64
        for ep in range(EPOCHS_LR):
            model.train(); perm = torch.randperm(len(Xt))
            for b in range(nb):
                i = perm[b*64:(b+1)*64]; opt.zero_grad()
                crit(model(Xt[i]), yt[i]).backward(); opt.step()
            model.eval()
            with torch.no_grad(): prob = torch.sigmoid(model(Xva_t)).numpy()
            bacc = balanced_acc((prob>=0.5).astype(int), yv)
            if bacc > best + 1e-9: best, bad, best_state = bacc, 0, {k:v.clone() for k,v in model.state_dict().items()}
            else:
                bad += 1
                if bad >= 8: break
        model.load_state_dict(best_state)

        # evaluate on test (all rows incl ties flagged):
        with torch.no_grad(): p_te = torch.sigmoid(model(torch.FloatTensor(nrm(te_all["hist"].values)))).numpy()
        valid = te_all.target.values != 0
        act = ((te_all.target.values[valid]+1)//2); pred = (p_te[valid]>=0.5).astype(int)
        auc = float(roc_auc_score(act, p_te[valid])) if len(np.unique(act))>1 else float('nan')
        up_hits=int((act==1).sum()); down_hits=int((act==0).sum())
        prev_dir=te_all.prev_dir.values[valid]
        rep_hits=int((prev_dir==te_all.target.values[valid]).sum())
        fold = {"train_year": y_train, "test_year": y_test,
                "n_test": int(valid.sum()), "n_ties_excluded": int((~valid).sum()),
                "model": {"hits": int((pred==act).sum()), "accuracy_pct": round((pred==act).mean()*100,2),
                          "balanced_accuracy_pct": round(balanced_acc(pred,act)*100,2), "roc_auc": round(auc,4)},
                "baselines": {"always_up_pct": round(up_hits/valid.sum()*100,2),
                              "always_down_pct": round(down_hits/valid.sum()*100,2),
                              "repeat_last_bucket_pct": round(rep_hits/valid.sum()*100,2)},
                "val_balanced_accuracy_pct": round(best*100,2)}
        # per hour-of-day breakdown:
        hours = te_all.hour.values[valid]
        per_hour = {}
        for h in sorted(set(hours)):
            m = hours == h
            if m.sum() >= 10:
                per_hour[int(h)] = {"n": int(m.sum()), "hits": int((pred[m]==act[m]).sum()),
                                    "accuracy_pct": round((pred[m]==act[m]).mean()*100,2)}
        fold["per_hour_origin"] = per_hour
        folds_out.append(fold)

        for j in range(len(te_all)):
            rows.append({"fold_year": y_test, "session_date": str(te_all.date.iloc[j].date()),
                         "origin_bucket_hour": int(te_all.hour.iloc[j]),
                         "p_up": float(p_te[j]), "pred": int((p_te[j]>=0.5)) if te_all.target.iloc[j]!=0 else -1,
                         "actual_sign": int(te_all.target.iloc[j]), "tie": int(te_all.target.iloc[j]==0)})
        print(f"fold {y_test}: n={valid.sum()} acc={fold['model']['accuracy_pct']}% bacc={fold['model']['balanced_accuracy_pct']}% auc={fold['model']['roc_auc']} | up={fold['baselines']['always_up_pct']}% down={fold['baselines']['always_down_pct']}% repeat={fold['baselines']['repeat_last_bucket_pct']}%")

    rdf = pd.DataFrame(rows); rv = rdf[rdf.tie==0]
    act_all = ((rv.actual_sign+1)//2).values; pred_all = rv.pred.values
    pooled = {"hits": int((pred_all==act_all).sum()), "total": len(rv),
              "accuracy_pct": round((pred_all==act_all).mean()*100,2),
              "balanced_accuracy_pct": round(balanced_acc(pred_all,act_all)*100,2),
              "roc_auc": round(float(roc_auc_score(act_all, rv.p_up.values)),4)}
    summary = {"run":"phase3-next-hour-v1","seed":SEED,"hist_buckets":HIST,
               "design":"complete same-session hourly bucket pairs only; target=sign of next bucket return; features=last 6 bucket returns",
               "folds":folds_out,"pooled_logreg":pooled,
               "notes":{"retrospective":"all folds historical (2020-2023); 2023-H2 overlaps previously inspected daily blocks at the calendar level but uses a different target/horizon",
                        "adjustment":"Syncster unadjusted; bucket returns are within-day ratios (adjustment-invariant)"},
               "environment":{"torch":torch.__version__,"run_at_utc":datetime.now(timezone.utc).isoformat()}}
    json.dump(summary, open(out/"results.json","w"), indent=2)
    rdf.to_csv(out/"predictions_next_hour.csv", index=False)
    print("\nPOOLED logreg:", pooled)

if __name__ == "__main__":
    main()
