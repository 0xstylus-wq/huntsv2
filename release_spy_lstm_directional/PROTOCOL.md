# PROTOCOL — SPY next-day DIRECTIONAL model (run 2)

Status: FIXED BEFORE TRAINING. Do not change dates, horizon, features or metrics after seeing test results.

## Goal

Predict whether SPY goes UP or DOWN on the next trading day (binary classification).
This is a separate run from the absolute-price LSTM release (`release_spy_lstm/`), which stays untouched.

## Data

- Snapshot: `data/daily/spy_daily.parquet`, SHA-256
  `ea7c32c2ca15b8e634e377b068a0486e5a4d3158bb981d04f523e2f51ba1cfe7`,
  3,001 rows, 2015-01-02 → 2026-12-08, yfinance auto-adjusted OHLCV.
- Market data is NOT redistributed; reconstruction recipe documented in the package README of run 1.

## Features and target (fixed)

- For sample with origin date `d` (last observed close):
  - inputs: the last **60 daily log returns** up to and including `d`:
    `r_t = ln(C_t / C_{t-1})` for the 60 wheels ending at `d`. Returns only — no price levels.
  - target: sign of the return of the NEXT wheel: `y = sign(ln(C_{d+1} / C_d))`.
    - `y = +1` (up) if `C_{d+1} > C_d`
    - `y = -1` (down) if `C_{d+1} < C_d`
    - **ties**: `C_{d+1} == C_d` exactly. Handling: tie samples are EXCLUDED from training and
      validation losses, and counted as misses for the model in evaluation while also being
      excluded from baseline denominators where noted (reported explicitly per segment).
- Origin→target alignment verified with small cases before training: origin row `i`, target row `i+1`
  must be adjacent rows of the trading calendar; feature window ends at origin.

## Normalization (train-only)

- Standardize the 60-return input vector using mean/std computed ONLY on return samples whose
  ORIGIN date is within the training segment(s) of each fold. Frozen per fold; never refit on val/test.
- Verified: perturbing future prices leaves scaler and train inputs unchanged (same test as run 1).

## Model and selection

- Architecture: 2-layer LSTM (hidden=32, dropout=0.2) + Linear(32→1) → sigmoid; binary cross entropy.
  Small on purpose: directional signal is weak; avoid overfitting with capacity.
- Checkpoint selection: best **validation balanced accuracy** (macro-averaged recall of up/down),
  early stopping patience=8, max epochs=25, seed declared in config.
- Decision threshold: default 0.5. Any alternative threshold is chosen ONLY on validation and frozen
  before test evaluation; if no validation-selected threshold beats 0.5, use 0.5.

## Walk-forward retrospective evaluation (several chronological segments)

Expanding-window walk-forward with K=4 folds over target dates:

| Fold | Train origins (dates)              | Val origins (dates)               | Test segment (target dates)     |
|------|------------------------------------|-----------------------------------|---------------------------------|
| 1    | up to 2019-12-31                   | 2020-01 → 2020-06                 | 2020-07 → 2020-12               |
| 2    | up to 2020-12-31                   | 2021-01 → 2021-06                 | 2021-07 → 2021-12               |
| 3    | up to 2021-12-31                   | 2022-01 → 2022-06                 | 2022-07 → 2022-12               |
| 4    | up to 2022-12-31                   | 2023-01 → 2023-06                 | 2023-07 → 2023-12               |

Rules per fold:
- Train and validation use ONLY dates strictly before the test segment.
- Normalization fitted on train origins only; checkpoint chosen on val balanced accuracy.
- Test evaluated once, with the frozen model/threshold. No peeking, no re-tuning after seeing test.
- Report per fold AND pooled: hits/total, accuracy, balanced accuracy, confusion matrix (up/down),
  tie count and treatment.

## Baselines (same dates as each fold's test)

1. always-up
2. always-down
3. repeat-last-direction: predict the sign of the most recent wheel return at origin date
   (ties in that reference counted per the same rule; reported).
4. logistic regression with the SAME 60-return inputs (sklearn-free implementation: torch linear
   model, sigmoid + BCE, trained on the fold's train segment with same seed/epochs budget as LSTM
   for fairness), threshold 0.5 fixed a priori.

## Previously analyzed segments (declared)

- The year-2023 target dates were used as the test block of run 1 (absolute-price LSTM release).
  Fold 4's test (2023-07 → 2023-12) OVERLAPS that previously inspected block. Declared here; fold 4
  results are labeled "partially retrospective (overlap with run-1 test)". Folds 1–3 target dates
  (2020-H2, 2021-H2, 2022-H2) were never scored in any prior artifact of this repo.
- The old "61/100" exploratory observation (last 100 predictions of the leaky baseline CSV,
  2026-07-20 → 2026-12-08) is treated as EXPLORATORY ONLY: not a test segment here, dates excluded
  from all folds' training? No — those dates ARE inside fold windows only if folds extended there;
  they do not (folds end 2023-12). The 61/100 remains an exploratory data point cited for motivation.

## Outputs

- `release_spy_lstm_directional/run/`: per-fold checkpoints (safetensors), configs, predictions CSV
  with origin date / target date / last close / prev-wheel direction / prediction prob / predicted class /
  actual class / hit flag, metrics JSON per fold and pooled.
- Final frozen model = the one from the LAST fold only if a pre-registered confirmation criterion is met;
  otherwise nothing is frozen for future wheels (stated explicitly in results).

## Pre-registered confirmation criterion (for freezing a model)

A model/protocol is "improved" and eligible to freeze ONLY IF, pooled across folds 1–4:
- directional accuracy > always-up AND > repeat-last-direction by a margin of ≥ 2 percentage points, AND
- balanced accuracy ≥ 0.52, AND
- the advantage is positive in at least 3 of 4 folds (sign of accuracy minus best baseline per fold).
If not met: report that references win; do NOT freeze anything for future wheels.
