# LSTM original — reproduction on reconstructed snapshot (run: release_spy_lstm_repro)

## What was lost and what this is

The exact dataset used by the original `simple_lstm_baseline.py` experiment (8,523 rows since
1993-01-29, per `lstm_evaluation.log`) was overwritten on 2026-12-09 by `download_multi_assets.py`
and never committed. **This directory contains a RECONSTRUCTED snapshot**, not the original file:

- Source: Yahoo Finance via `yfinance.Ticker("SPY").history(period="max", auto_adjust=True)`
  (same adjustment criterion as the original experiment: closes adjusted for dividends and splits).
- File: `spy_daily_1993_reconstructed_naive.parquet`, SHA-256
  `8427be4542bd83452c521a059576a071514fd0ee84579a4e3ac98d7bd26dd2c6`,
  8,524 rows, 1993-01-29 → 2026-12-09 (one extra session vs the original 8,523 — Yahoo history depth).
- Validation against the surviving 2015+ parquet: 3,001 overlapping days, max |close diff| 0.000183
  (float rounding) → same adjustment confirmed. Details in `reconstruction_meta.json`.

## Protocol (user-specified; differs from the original leaky split on purpose)

- Architecture/window/epochs identical to `simple_lstm_baseline.py`: PriceLSTM (LSTM 1→64, 2 layers,
  dropout 0.2 + Linear), 60-close window → next close, Adam lr=0.001, MSE, batch 32, **10 epochs**, CPU.
- Train through **2026-07-17 inclusive** (8,423 rows); normalization mean/std fitted on this segment only
  (mean=172.326626, std=161.829004). Seed declared: 20261213 (original script set none).
- Evaluate the **100 wheels 2026-07-20 → 2026-12-08** with frozen weights; rolling origin uses known
  closes of earlier test wheels as input (explicitly allowed by the task).
- Directional metric: predicted close vs actual close, each compared against the **last observed close**
  before the target date.

## Results (100 wheels)

| Strategy | Hits / 100 | % |
|---|---|---|
| **This reproduction (frozen weights)** | **59** | **59.0%** |
| Always-down reference | 54 | 54.0% |
| Always-up reference | 46 | 46.0% |
| Original CSV's last-100 predictions (leaky split, same window) | 61 | 61.0% |

Price error on the same 100 wheels: model MAE $9.84 / RMSE $12.52 vs last-close MAE $5.50
(original CSV's MAE on this window was $14.81). Ties (actual == last close): 0.

Interpretation, reported as it came out: the clean reproduction beats both constant references by
+5 and +13 points respectively, but lands **2 points below** the original leaky run's 61/100 on the
same window. The original number was computed retrospectively on dates that were inside its training
window (304 of its 404 predictions overlapped train), so it is not a fair out-of-sample estimate;
this reproduction is the honest comparable. Weights reload exactly in a fresh CPU process
(max |diff| = 0 vs saved predictions).

## Artifacts

```
release_spy_lstm_repro/
├── reconstruction_meta.json                  # provenance of the rebuilt snapshot (RECONSTRUCTED)
├── spy_daily_1993_reconstructed.parquet      # tz-aware original download
├── spy_daily_1993_reconstructed_naive.parquet# training snapshot (naive index, matches repo convention)
├── run_repro.py                              # training + evaluation script (protocol encoded)
├── model.safetensors                         # frozen weights from this run
├── config.json                               # architecture, normalization, seed, data hash
├── predictions_100.csv                       # one row per wheel: dates, closes, directions, hit
└── metrics.json                              # headline numbers + environment versions
```

Market data is not redistributed; reconstruction recipe above. Previous release directories untouched.
