#!/usr/bin/env python3
"""
Phase 3, part 1: corrected ROC-AUC for Run 2 using sklearn.metrics.roc_auc_score.

- Reads release_spy_lstm_directional/run/predictions_all_folds.csv (511 rows expected).
- Positive class = UP (actual_sign == +1); ties (actual_sign == 0) excluded.
- Control cases: perfect ranking = 1.0, inverted = 0.0, constant scores = 0.5.
- Reports per-fold AUC for LSTM and logistic regression, n up/down per fold, simple average.
- No threshold tuning anywhere.

Writes release_spy_phase3/auc_correction.json + prints report.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parent.parent
CSV = ROOT / "release_spy_lstm_directional" / "run" / "predictions_all_folds.csv"
OUT = Path(__file__).resolve().parent / "auc_correction.json"


def control_cases():
    # Use a case where every positive outranks every negative (no interleaving), so the expected
    # values are exactly 1.0 / 0.0 / 0.5. The previous example interleaved classes and gave
    # 2/3, 1/3 — correct for sklearn but not the intended "perfect/inverted" control.
    y = np.array([1, 1, 1, 0, 0, 0])
    perfect = roc_auc_score(y, np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.4]))
    inverted = roc_auc_score(y, np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6]))
    constant = roc_auc_score(y, np.full(6, 0.5))
    return {"perfect_ranking": float(perfect), "inverted_ranking": float(inverted),
            "constant_scores": float(constant)}


def main():
    df = pd.read_csv(CSV)
    report = {"source_csv": str(CSV), "n_rows_total": int(len(df))}

    # --- structural checks ---------------------------------------------------
    ties = df[df.actual_sign == 0]
    report["n_ties"] = int(len(ties))
    report["tie_dates"] = ties.target_date.tolist()
    v = df[df.actual_sign != 0].copy()
    report["n_non_tie"] = int(len(v))
    assert len(df) == 511, f"expected 511 rows, got {len(df)}"
    assert len(v) == 509, f"expected 509 non-tie rows, got {len(v)}"

    # --- control cases -------------------------------------------------------
    report["control_cases"] = control_cases()
    cc = report["control_cases"]
    assert abs(cc["perfect_ranking"] - 1.0) < 1e-12
    assert abs(cc["inverted_ranking"] - 0.0) < 1e-12
    assert abs(cc["constant_scores"] - 0.5) < 1e-12

    # --- per-fold AUC ---------------------------------------------------------
    folds = []
    for f in sorted(v.fold.unique()):
        sub = v[v.fold == f]
        y_up = (sub.actual_sign == 1).astype(int)          # positive class = UP
        n_up = int(y_up.sum()); n_down = int((y_up == 0).sum())
        auc_lstm = float(roc_auc_score(y_up, sub.p_lstm_up))
        auc_lr = float(roc_auc_score(y_up, sub.p_logreg_up))
        folds.append({"fold": int(f), "n": int(len(sub)), "n_up": n_up, "n_down": n_down,
                      "auc_lstm": round(auc_lstm, 4), "auc_logreg": round(auc_lr, 4)})
    report["per_fold"] = folds
    report["mean_auc_lstm"] = round(float(np.mean([f["auc_lstm"] for f in folds])), 4)
    report["mean_auc_logreg"] = round(float(np.mean([f["auc_logreg"] for f in folds])), 4)

    # --- why were previous values negative? ----------------------------------
    # Root cause identified by reproduction: the hand-rolled AUC summed the ranks of POSITIVE samples
    # using `r[y == 1]`, i.e. it indexed the rank array (built over SORTED scores) with labels in their
    # ORIGINAL order. The Mann-Whitney statistic requires summing r[order][y[order] == 1]. Mixing the two
    # orders scrambles which ranks are attributed to positives, producing arbitrary values — here small
    # negatives like -0.073 for fold 1. With the corrected indexing the same data gives exactly sklearn's
    # value (verified: fixed rank-sum 0.46314465408805033 vs roc_auc_score 0.4631446540880504).
    # The stored probabilities have NO exact duplicates within any fold, so tie handling was never the issue.
    dup_counts = {int(f): int(v[v.fold == f].p_lstm_up.duplicated().sum()) for f in sorted(v.fold.unique())}
    report["duplicate_probability_values_per_fold"] = dup_counts
    report["negative_value_explanation"] = (
        "Previous per-fold AUCs (-0.073, +0.0075, +0.0784, -0.0181) came from a hand-rolled Mann-Whitney "
        "implementation with an indexing bug: it summed ranks built over sorted scores using labels in their "
        "original order (r[y==1] instead of r[order][y[order]==1]). That scrambles the rank-to-label mapping "
        "and yields arbitrary statistics, including negatives. Reproduction confirms: with corrected indexing "
        "the same fold-1 data gives 0.46314465408805033, matching sklearn.metrics.roc_auc_score to machine "
        "precision. There are no duplicate probability values within any fold (see counts), so tie handling "
        "was not a factor."
    )

    with open(OUT, "w") as f:
        json.dump(report, f, indent=2)

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
