#!/usr/bin/env python3
"""
Phase 3, part 4a: longer daily history — recent window vs expanding window.

Same folds/val/test as the main experiment; only the TRAINING window length changes:
- "expanding": all available origins up to train_end (as in run_phase3_main).
- "recent504": only the last 504 trading days of origins before train_end.
Validation and test segments are IDENTICAL for both variants. Models: logreg + LSTM, same protocol.

Usage: python run_phase3_windows.py --out release_spy_phase3/run_windows
"""
import argparse, json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np, pandas as pd, torch, torch.nn as nn
from sklearn.metrics import roc_auc_score
from run_phase3_main import (SEED, CTX, HIDDEN, EPOCHS, BATCH, LR, PATIENCE, FOLDS,
                             LSTMDir, LogRegDir, balanced_acc, confusion, set_seed)

RECENT_WINDOW = 504


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/daily/spy_daily.parquet")
    ap.add_argument("--out", default="release_spy_phase3/run_windows")
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)

    df = pd.read_parquet(args.data)
    prices = df["Close"].values.astype(np.float64); dates = df.index; n = len(prices)
    D0, D1 = CTX, n - 2

    def idx_of(s): return int(dates.searchsorted(pd.Timestamp(s)))
    y_all = np.array([1 if prices[d+1] > prices[d] else (-1 if prices[d+1] < prices[d] else 0) for d in range(D0, D1+1)])

    def seq_of(p): return np.log(prices[D0+p-CTX+1:D0+p+1] / prices[D0+p-CTX:D0+p])

    folds_out = []; rows = []
    for fi, (tr_end, va_s, va_e, te_s, te_e) in enumerate(FOLDS, 1):
        tr_end_i, va_s_i, va_e_i, te_s_i, te_e_i = map(idx_of, [tr_end, va_s, va_e, te_s, te_e])
        def pos(lo, hi):
            lo = max(idx_of(lo), D0); hi = min(idx_of(hi), D1)
            return np.arange(lo, hi+1) - D0
        va_pos, te_pos = pos(va_s, va_e), pos(te_s, te_e)
        full_tr = pos(dates[D0], tr_end)

        fold_res = {"fold": fi, "test_from_to": [str(dates[te_s_i+1].date()), str(dates[min(te_e_i+1, D1)].date())]}
        for wname, tr_pos in [("expanding", full_tr), ("recent504", full_tr[-RECENT_WINDOW:])]:
            # assemble & normalize (train-only)
            Xtr = np.stack([seq_of(p) for p in tr_pos]); ytr_raw = y_all[tr_pos]; mtr = ytr_raw != 0
            Xva = np.stack([seq_of(p) for p in va_pos]); yva_raw = y_all[va_pos]; mva = yva_raw != 0
            Xte = np.stack([seq_of(p) for p in te_pos]); yte = y_all[te_pos]
            mu = np.asarray(Xtr[mtr].mean(axis=(0,1)), dtype=float)
            sd = np.asarray(Xtr[mtr].std(axis=(0,1)), dtype=float); sd[sd==0]=1
            nrm = lambda X: (X-mu)/sd
            Xtr_n, Xva_n, Xte_n = nrm(Xtr[mtr]), nrm(Xva), nrm(Xte)
            ytr = torch.FloatTensor((ytr_raw[mtr]+1)/2); yv = (yva_raw[mva]+1)//2

            for mname, cls in [("logreg", LogRegDir), ("lstm", LSTMDir)]:
                set_seed(SEED+fi)
                model = cls(0); crit = nn.BCEWithLogitsLoss(); opt = torch.optim.Adam(model.parameters(), lr=LR)
                Xt = torch.FloatTensor(Xtr_n)
                best, bad = -1, 0; best_state=None
                nb=(len(Xt)+BATCH-1)//BATCH
                for ep in range(EPOCHS):
                    model.train(); perm=torch.randperm(len(Xt))
                    for b in range(nb):
                        i=perm[b*BATCH:(b+1)*BATCH]; opt.zero_grad()
                        crit(model(Xt[i],None),ytr[i]).backward(); nn.utils.clip_grad_norm_(model.parameters(),1.0); opt.step()
                    model.eval()
                    with torch.no_grad(): prob=torch.sigmoid(model(torch.FloatTensor(Xva_n),None)).numpy()
                    bacc=balanced_acc((prob>=0.5).astype(int),yv)
                    if bacc>best+1e-9: best, bad, best_state = bacc, 0, {k:v.clone() for k,v in model.state_dict().items()}
                    else:
                        bad+=1
                        if bad>=PATIENCE: break
                model.load_state_dict(best_state)
                with torch.no_grad(): p_te=torch.sigmoid(model(torch.FloatTensor(Xte_n),None)).numpy()
                valid=yte!=0; act=((yte[valid]+1)//2); pred=(p_te[valid]>=0.5).astype(int)
                fold_res.setdefault(wname,{})[mname]={
                    "hits":int((pred==act).sum()),"total":int(valid.sum()),
                    "accuracy_pct":round((pred==act).mean()*100,2),
                    "balanced_accuracy_pct":round(balanced_acc(pred,act)*100,2),
                    "roc_auc":round(float(roc_auc_score(act,p_te[valid])),4)}
                for j,p in enumerate(te_pos):
                    rows.append({"fold":fi,"window":wname,"model":mname,
                                 "origin_date":str(dates[D0+p].date()),"target_date":str(dates[D0+p+1].date()),
                                 "p_up":float(p_te[j]),"pred":int((p_te[j]>=0.5)) if yte[j]!=0 else -1,
                                 "actual_sign":int(yte[j]),"tie":int(yte[j]==0)})
        print(f"fold {fi}: " + " | ".join(f"{w}/{m} acc={fold_res[w][m]['accuracy_pct']}% auc={fold_res[w][m]['roc_auc']}"
                                          for w in ["expanding","recent504"] for m in ["logreg","lstm"]))
        folds_out.append(fold_res)

    rdf=pd.DataFrame(rows); rv=rdf[rdf.tie==0]
    pooled=[]
    for w in ["expanding","recent504"]:
        for m in ["logreg","lstm"]:
            sub=rv[(rv.window==w)&(rv.model==m)]
            act=((sub.actual_sign+1)//2).values; pred=sub.pred.values
            pooled.append({"window":w,"model":m,"hits":int((pred==act).sum()),"total":len(sub),
                           "accuracy_pct":round((pred==act).mean()*100,2),
                           "balanced_accuracy_pct":round(balanced_acc(pred,act)*100,2),
                           "roc_auc":round(float(roc_auc_score(act,sub.p_up.values)),4)})
    summary={"run":"phase3-windows-v1","seed":SEED,"recent_window":RECENT_WINDOW,"folds":folds_out,"pooled":pooled,
             "notes":{"identical_val_test":"validation and test segments identical between windows; only training length differs",
                      "fold4_overlap":"2023-H2 test overlaps previously inspected blocks (retrospective)"},
             "environment":{"torch":torch.__version__,"run_at_utc":datetime.now(timezone.utc).isoformat()}}
    json.dump(summary,open(out/"results.json","w"),indent=2)
    rdf.to_csv(out/"predictions_all.csv",index=False)
    print("\nPOOLED:"); [print(" ",p) for p in pooled]


if __name__ == "__main__":
    main()
