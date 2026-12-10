# Phase 3 — SPY direction: intraday features, window length, next-hour (results)

All runs retrospective on historical data; fold 4 / 2023-H2 blocks overlap previously inspected
periods from runs 1–2 and are labeled as such. Nothing published, nothing pushed. Previous run
directories (`release_spy_lstm/`, `release_spy_lstm_directional/`) untouched.

## 1. ROC-AUC correction for Run 2 (sklearn.metrics.roc_auc_score)

Script: `auc_correction.py` → `auc_correction.json`. Source: Run 2 `predictions_all_folds.csv`.
Verified structure: **511 rows total, 2 ties (2022-08-11, 2023-07-21), 509 non-tie**. Positive class = UP.

Control cases passed: perfect ranking = 1.0, inverted = 0.0, constant scores = 0.5.
(Note: the first control example interleaved classes and gave 2/3–1/3; replaced with a strictly
separated case so the controls are exactly 1.0/0.0/0.5.)

| Fold | n | up / down | AUC LSTM | AUC logreg |
|---|---|---|---|---|
| 1 (2020-H2) | 128 | 75 / 53 | 0.4631 | 0.5753 |
| 2 (2021-H2) | 128 | 75 / 53 | 0.5208 | 0.4687 |
| 3 (2022-H2) | 127 | 54 / 73 | 0.5294 | 0.5332 |
| 4 (2023-H2)* | 126 | 70 / 56 | 0.4158 | 0.4173 |

Simple average: **LSTM 0.4823**, logreg 0.4986. *Fold 4 overlaps inspected blocks (retrospective).

**Why the old values were negative**: reproduction showed the hand-rolled Mann–Whitney code summed
ranks built over sorted scores using labels in original order (`r[y==1]` instead of
`r[order][y[order]==1]`). That scrambles rank-to-label attribution and yields arbitrary statistics,
including negatives. With corrected indexing the same fold-1 data gives 0.46314465408805033 vs
sklearn's 0.4631446540880504 — machine-precision match. There are no duplicate probability values
within any fold, so tie handling was never the issue. No threshold was tuned anywhere.

## 2. Intraday data audit (Syncster 1-minute SPY)

Source: `data/syncster/raw/data/stocks/1m/S/SPY.parquet` (HF `syncster-data/historical-market-data`,
downloaded 2026-12-07). Details in `intraday_audit.json`; 1h candles built in `spy_1h_candles_rth.parquet`.

- Rows: 1,114,594; range 2016-01-04 14:30 UTC → 2026-10-23 19:59 UTC; stored in **UTC**, session
  logic converted to America/New_York. Zero duplicate timestamps.
- Regular trading hours (09:30–16:00 NY): 1,057,528 bars over 2,718 days. 20 days have interior
  missing minutes (669 total); **14 true early-close sessions** end before 15:59; 16 more days are
  full-span but gapped. No cross-session contamination after filtering to RTH.
- **Adjustment**: Syncster prices are UNADJUSTED. The sync/parquet close ratio steps at ex-dividend
  dates (47 steps >0.3%, 37 within ±2 days of approximate ex-div Fridays). Daily log-returns agree
  with the adjusted parquet: mean |Δ| = 0.00025, max 0.0101 on crash days (close-time differences).
  Therefore level comparisons require adjustment; return/range/volume features are invariant.
- 1h candles anchored at the 09:30 NY open: 18,996 candles, of which 2,753 are partial (<60 min,
  final bucket of shortened sessions). Partial candles excluded from next-hour experiments.

## 3. Main experiment — daily returns vs returns + session-known-at-close information

Script: `run_phase3_main.py` → `run_main/`. Same dates/labels for both variants; walk-forward folds
identical to Run 2 (tests 2020-H2 … 2023-H2); normalization train-only per fold; checkpoint by
validation balanced accuracy; threshold fixed at 0.5 a priori; seed 20261211. Variant A = 60 daily
log returns. Variant B = A + hourly-bucket path returns (fixed-width padded), day range/close,
volume vs trailing-20d median — all known at the origin close.

Per fold (accuracy % | balanced acc % | ROC-AUC):

| Fold | A/logreg | A/LSTM | B/logreg | B/LSTM | baselines up/down/repeat |
|---|---|---|---|---|---|
| 1 | 44.53 / 42.98 / 0.406 | 58.59 / 50.00 / 0.544 | 39.06 / 38.59 / 0.387 | 57.03 / 50.33 / 0.545 | 58.59 / 41.41 / 46.09 |
| 2 | 56.25 / 57.41 / 0.542 | 58.59 / 50.00 / 0.515 | 52.34 / 50.48 / 0.521 | 56.25 / 50.21 / 0.457 | 58.59 / 41.41 / 51.56 |
| 3 | 59.06 / 59.08 / 0.563 | 42.52 / 50.00 / 0.527 | 57.48 / 57.47 / 0.580 | 44.09 / 51.13 / 0.588 | 42.52 / 57.48 / 51.97 |
| 4* | 55.56 / 53.04 / 0.511 | 55.56 / 50.00 / 0.418 | 50.79 / 47.86 / 0.513 | 53.17 / 48.04 / 0.504 | 55.56 / 44.44 / 53.17 |

Pooled (509 non-tie): A/logreg 53.83% acc, bacc 53.39%, AUC 0.509; A/LSTM 53.83%, bacc 50.0%,
AUC 0.478; B/logreg 49.90%, bacc 49.20%, AUC 0.502; B/LSTM 52.65%, bacc 49.45%, AUC 0.506.
Baselines pooled: always-up 53.83%, always-down 46.17%.

**Conclusion**: adding session information does NOT improve daily direction. Variant B is equal or
worse than A in every pooled metric and in 3 of 4 folds for both models; nothing beats always-up,
and per-fold AUCs hover around 0.5 with no consistent sign. The LSTM again collapses toward the
majority class (bacc 50% in most folds).

## 4a. Window length — recent (504d) vs expanding

Script: `run_phase3_windows.py` → `run_windows/`. Identical val/test segments; only training length differs.

Pooled: expanding/logreg 53.83% acc, bacc 53.39%, AUC 0.509; recent504/logreg 53.63%, bacc 53.57%,
AUC 0.534; expanding/LSTM 53.83%, bacc 50.0%, AUC 0.478; recent504/LSTM 49.51%, bacc 47.59%, AUC 0.520.

**Conclusion**: no consistent winner. Recent-window logreg has slightly higher pooled AUC (0.534 vs
0.509) but lower accuracy; recent-window LSTM is worse on accuracy/bacc. Differences are within fold-to-fold noise; neither window produces skill above always-up.

## 4b. Next-hour direction (separate experiment, reported apart from daily)

Script: `run_phase3_next_hour.py` → `run_next_hour/`. Only COMPLETE same-session hourly bucket pairs
(60-min buckets); target = sign of the next bucket's return; features = last 3 complete-bucket returns
(with 6 complete buckets/day this yields 2 origins per normal day; HIST=6 was impossible — documented).
Logistic regression, walk-forward by year (tests 2020-H2 … 2023-H2), threshold 0.5 fixed, seed 20261212.

| Test year | n | acc % | bacc % | AUC | up/down/repeat % |
|---|---|---|---|---|---|
| 2020 | 250 | 52.40 | 49.67 | 0.481 | 52.8 / 47.2 / 54.8 |
| 2021 | 253 | 52.96 | 49.05 | 0.505 | 55.3 / 44.7 / 50.2 |
| 2022 | 252 | 48.41 | 46.44 | 0.436 | 54.0 / 46.0 / 53.6 |
| 2023* | 248 | 51.21 | 46.69 | 0.525 | 55.2 / 44.8 / 54.8 |

Pooled logreg: 514/1003 = 51.25% acc, bacc 47.92%, AUC 0.468. Per hour-of-day origin (hour of the
origin bucket's start): hour 12 origins ~50–57%, hour 13 origins ~46–52% — no stable hourly pattern.

**Conclusion**: next-hour direction also shows no exploitable signal; repeat-last-bucket-direction
beats the model in 3 of 4 years pooled-wise, and balanced accuracy is below 50% everywhere. This
result is reported separately from the daily forecast as required. *2023-H2 overlaps previously
inspected calendar blocks (different horizon/target).

## Overall phase-3 verdict

Across daily direction with/without intraday features, window-length variants, and next-hour pairs:
**no configuration beats the trivial always-up / repeat-direction references on balanced accuracy or
AUC in a way that repeats across folds.** All periods are retrospective; fold-4/2023 blocks overlap
previously inspected dates. Nothing is frozen for future-wheel confirmation.

## Artifacts

```
release_spy_phase3/
├── auc_correction.py / auc_correction.json      # part 1 (sklearn AUC + controls + root cause)
├── intraday_audit.json                          # part 2 audit numbers
├── spy_1h_candles_rth.parquet                   # built 1h RTH candles (partial flagged)
├── run_phase3_main.py / run_main/               # part 3: results.json + predictions_all.csv
├── run_phase3_windows.py / run_windows/         # part 4a
└── run_phase3_next_hour.py / run_next_hour/     # part 4b: results.json + predictions_next_hour.csv
```

Data attribution: daily closes from adjusted yfinance parquet (SHA-256 ea7c32c2…ba1cfe7, not
redistributed); intraday from Syncster HF dataset (unadjusted; see audit). Market data excluded from
any package; reconstruction recipes documented in run-1 README and `intraday_audit.json`.
