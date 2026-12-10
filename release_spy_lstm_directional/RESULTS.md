# SPY next-day DIRECTIONAL experiment — results (run 2)

Status: **negative result. Nothing frozen.** Protocol in `PROTOCOL.md` was fixed before training;
results below are reported as they came out, including where references win.

## Setup recap

- Target: sign of the next wheel's log return (`+1` up / `-1` down); exact ties excluded from
  train/val and counted as misses in evaluation. **2 tie targets occurred across all folds**
  (2022-08-11 in fold 3, 2023-07-21 in fold 4). The predictions CSV contains all 511 test rows;
  the headline table below uses the 509 non-tie rows. If ties are counted as misses for every model
  (denominator 511), accuracies become: LSTM 274/511 = 53.62%, logistic 263/511 = 51.47%,
  always-up 274/511 = 53.62%, always-down 235/511 = 45.99%, repeat-last-direction 258/511 = 50.49%;
  the ranking of models is unchanged.
- Inputs: last 60 daily log returns; standardization fitted per fold on TRAIN origins only;
  causality verified (perturbing future prices leaves scaler/train inputs unchanged).
- Model: 2-layer LSTM hidden=32 + sigmoid, BCE; checkpoint by validation balanced accuracy;
  seed 20261210. Logistic regression with identical inputs and a fixed 0.5 threshold as fairness baseline.
- Walk-forward folds (train ≤ end-of-year, val = next H1, test = next H2), expanding window:
  fold tests 2020-H2, 2021-H2, 2022-H2, 2023-H2. Fold 4 overlaps the run-1 absolute-price test
  block (year 2023) — declared; folds 1–3 were never scored in prior repo artifacts.

## Headline numbers (pooled over the 509 non-tie test forecasts, 2020-H2 → 2024-01-03)

| Model | Hits/Total | Accuracy | Balanced acc | Confusion (TN,FP,FN,TP) |
|---|---|---|---|---|
| LSTM | 274/509 | **53.83%** | 50.00% | (0, 235, 0, 274) — degenerate: predicts UP every day |
| Logistic regression | 263/509 | 51.67% | 50.66% | (88, 147, 99, 175) |
| Always-up | 274/509 | **53.83%** | 50.00% | — |
| Always-down | 235/509 | 46.17% | 50.00% | — |
| Repeat-last-direction | 258/509 | 50.69% | **50.38%** | — |

Note on balanced accuracy: repeat-last-direction (50.38%) is *below* logistic regression (50.66%);
both are within noise of the 50% coin-flip floor, and neither reaches the pre-registered 52% bar.
The main table uses the 509 non-tie rows; see the tie-handling note above for the 511-row variant.

### ROC-AUC of the stored LSTM probabilities (ties excluded, no threshold tuning)

Computed from `p_lstm_up` in `predictions_all_folds.csv`; ranks with average ties:

| Fold | n | ROC-AUC | Prob range | p < 0.5 | p > 0.5 |
|---|---|---|---|---|---|
| 1 (2020-H2) | 128 | −0.0730 | [0.5378, 0.5402] | 0 | 128 |
| 2 (2021-H2) | 128 | +0.0075 | [0.5446, 0.5484] | 0 | 128 |
| 3 (2022-H2) | 127 | +0.0784 | [0.5492, 0.5653] | 0 | 127 |
| 4 (2023-H2) | 126 | −0.0181 | [0.5428, 0.5525] | 0 | 126 |

Pooled AUC across folds is not meaningful here (fold-level probability offsets dominate; the raw
pooled value is 0.2498, an artifact of comparing probabilities calibrated differently per fold).
Within-fold centered AUCs equal the per-fold values above. Every fold's AUC sits within ±0.08 of
random, and **all predicted probabilities lie in [0.5378, 0.5653]** — a narrow band around the base
rate with zero examples below 0.5 in any fold. The model never expresses a down-side opinion, so no
threshold on these probabilities could recover directional skill; this is consistent with the
degenerate confusion matrices above. Logistic regression per-fold AUCs for context: −0.03, −0.07,
+0.21, +0.03 — also indistinguishable from random.

Per-fold accuracy (LSTM vs best baseline): fold1 58.59 vs 58.59 (tie), fold2 58.59 vs 58.59 (tie),
fold3 42.52 vs 57.48 (**loss**), fold4 55.56 vs 55.56 (tie). The LSTM never beat any baseline;
in folds 1/2/4 it exactly mimicked always-up because it collapsed to predicting the majority class.

## Pre-registered confirmation criterion — NOT met

Rule: accuracy ≥ best-baseline + 2pp AND balanced accuracy ≥ 52% AND wins in ≥3/4 folds.
Result: advantage vs best baseline = **0.0 pp**, balanced accuracy **50.0%**, folds won **0/4**.
**Decision per protocol: DO NOT FREEZE.** No model or protocol is submitted for future-wheel
confirmation. The saved `model_fold4.safetensors` + config are kept for inspection only.

## Interpretation

- **Do the probabilities show a signal that repeats across folds? No.** Per-fold ROC-AUC ranges from
  −0.073 to +0.078 (random = 0), with no consistent sign: fold 1 and fold 4 are slightly below random,
  folds 2 and 3 slightly above, and the spread between folds (±0.08) is larger than any fold's distance
  from zero. The stored probabilities occupy a narrow band [0.5378, 0.5653] around the up-base-rate in
  every fold, with **zero** predictions below 0.5 anywhere — the model expresses no down-side opinion at
  any confidence, so there is no ranking information to exploit and no threshold (chosen or not) that
  could turn these probabilities into skill. Conclusion limited to this model, its 60-return inputs,
  this protocol and these four folds: **no repeating directional signal**.
- 60 past daily returns carry no exploitable directional signal for next-day SPY at this capacity;
  the best the network found was the base rate (predict up). This matches the run-1 finding that
  price levels also fail to beat last-close persistence, and is consistent with daily-market efficiency.
- The old "61/100" remains an exploratory observation on inspected dates (2026-07→12); it is not
  reproduced or extended here, per protocol.
- Logistic regression with the same inputs also fails to beat always-up pooled (51.67% vs 53.83%),
  though its balanced accuracy (50.66%) shows it at least uses both classes.

## Artifacts

- `run/results.json` — full per-fold + pooled metrics, criterion evaluation, environment versions.
- `run/predictions_all_folds.csv` — one row per forecast: fold, origin date, target date, last close,
  prev-wheel direction, probabilities (LSTM & logreg), predicted class, actual sign.
- `run/model_fold4.safetensors`, `run/model_fold4_config.json` — inspection only; NOT frozen.
- Reload verification: fresh CPU process reproduced fold-4 probabilities with max abs diff 6×10⁻⁸.

## Data attribution / redistribution

Snapshot SHA-256 `ea7c32c2…ba1cfe7` (yfinance auto-adjusted SPY, 2015-01-02→2026-12-08).
Market data not redistributed; reconstruction recipe in the run-1 package README.
