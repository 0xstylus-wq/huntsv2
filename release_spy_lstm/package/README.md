# spy-lstm-forecast

A small PyTorch LSTM that predicts the **next trading day's close of SPY** from
the last 60 daily closes. Published as a reproducible experiment under `0xlean`.

> **Honest summary:** on its reserved test block (calendar year 2023, 250 forecasts)
> this model is **worse than the trivial "last close" reference** in both directional
> accuracy and price error. It is published as-is because the point of the release is
> a reproducible baseline pipeline, not a profitable signal. See `metrics/metrics.json`.

## Model

| Field | Value |
|---|---|
| Architecture | 2-layer LSTM (hidden=64, dropout=0.2) + Linear(64→1), identical to the original `simple_lstm_baseline.py` experiment |
| Input | Last 60 daily closes of SPY, standardized with frozen train-only mean/std |
| Output | Predicted close of the **next** trading day (same price units as input) |
| Parameters | ~35k |
| Checkpoint | `model/model.safetensors` + `model/config.json` (architecture, normalization, splits, seed, versions, data hash) |

## Data

- Source: Yahoo Finance via `yfinance` (`auto_adjust=True`, default), downloaded by
  `download_multi_assets.py` in the source repository.
- Snapshot used for training: `data/daily/spy_daily.parquet`, SHA-256
  `ea7c32c2ca15b8e634e377b068a0486e5a4d3158bb981d04f523e2f51ba1cfe7`,
  3,001 rows, 2015-01-02 → 2026-12-08, columns `Open, High, Low, Close, Volume`
  (adjusted OHLCV).
- **Market data is NOT included in this package** (redistribution rights not verified).
  Reconstruct locally with:

  ```python
  import yfinance as yf
  df = yf.download("SPY", start="2015-01-01", end="2026-12-09", progress=False)
  # flatten MultiIndex columns if present, then df.to_parquet(...)
  ```

  Verify the SHA-256 of your snapshot against `model/config.json → data.sha256`
  before trusting reproduced numbers (yfinance revisions can change history).

## Protocol (fixed before training)

- **Target**: close of the next trading day. Sample *i* uses `prices[i:i+60]` and
  predicts `prices[i+60]`. Origin date = last observed close; target date = next row.
- **Splits by target index** (disjoint, verified): train targets `[60, 1888)`
  (2015-03 → 2022-07-01), validation `[1888, 2014)` (2022-07 → 2022-12, ~6 months),
  test `[2014, 2264)` (**calendar year 2023**, 250 forecasts).
- **Normalization** fitted only on `prices[:1888]` (train targets and their inputs);
  verified that perturbing future prices leaves the scaler and train inputs unchanged.
- **Checkpoint selection**: best validation MSE, early stopping patience 10, max 30 epochs.
- **Seed**: 20261209. Full config in `model/config.json`.

### Evaluation type: retrospective

No *posterior* fresh block exists (the local dataset ends 2026-12-08), so the test is a
**historical block labeled retrospective**. The year-2023 targets were never scored in any
prior artifact of the source repository (previous evaluations only covered 2025-05 → 2026-12).
The 100 dates inspected in the old "61/100" experiment (2026-07-20 → 2026-12-08) are **not**
part of this test and are not reported here. Overlap between test block and previously
inspected dates: **0**.

## Results (test = year 2023, n=250, horizon = 1 day)

Directional accuracy compares prediction vs actual **against the last observed close**
before each target date. One exact tie (2023-07-21) is counted as a miss for the model;
baselines are reported with and without it.

| Metric | Model | Always-up | Always-down | Last-close MAE/RMSE reference |
|---|---|---|---|---|
| Directional hits | **118/250 = 47.20%** (118/249 = 47.39% excl. tie) | 56.00% (56.22% excl.) | 43.60% (43.78% excl.) | — |
| MAE ($) | 4.1063 | — | — | **2.6243** |
| RMSE ($) | 5.0432 | — | — | **3.3213** |

The model loses to always-up by ~8.8 points and to last-close persistence on price error.
This is reported in full, as required by the protocol. Per-forecast rows (origin date,
target date, last observed close, prediction, actual close, directions, hit) are in
`metrics/test_predictions.csv`.

## Usage

Dependencies: Python 3.14, `torch==2.15.0`, `numpy==2.5.5`, `pandas==3.1.2`,
`safetensors==0.8.0` (see `model/config.json → environment` for exact versions used).

One-day inference from the package:

```bash
python code/infer_one_day.py --parquet /path/to/spy_daily.parquet
# or explicit closes, oldest first:
python code/infer_one_day.py --closes 720.1 722.5 ...   # >= 60 values
```

Reproduce the evaluation (requires the data snapshot at the path recorded in config):

```bash
python code/evaluate_and_package.py --run <dir-with-model.safetensors+config.json> --pkg <out>
```

Retrain from scratch:

```bash
python code/train_lstm.py --data /path/to/spy_daily.parquet --out <dir>
```

## Limitations

1. **Underperforms trivial references** on the reserved test block (see Results). Do not
   use for trading decisions.
2. The model was standardized on 2015–2022 SPY prices (mean ≈ 261, std ≈ 82). Current SPY
   (~724) is far outside that range; predictions extrapolate poorly there (e.g. a −21%
   "prediction" for the day after 2026-12-08). Expect degraded behavior on out-of-range inputs.
3. Retrospective evaluation on a historical block; not a forward walk-forward test.
4. Daily closes only; no volume/covariates, no transaction costs modeled.

## Attribution

- Original experiment and architecture: `simple_lstm_baseline.py` in the `huntsv2`
  repository (0xstylus-wq/huntsv2). This release reuses that architecture unchanged.
- Market data: Yahoo Finance via yfinance. Not redistributed here; see Data section for
  reconstruction. Redistribution rights of the snapshot are **not verified** — obtain your
  own copy before republishing derived artifacts.

## Package contents

```
model/model.safetensors   weights (float32)
model/config.json         architecture, normalization, splits, seed, versions, data sha256
code/train_lstm.py        training script (protocol encoded)
code/evaluate_and_package.py  evaluation + packaging script
code/infer_one_day.py     one-day inference CLI
metrics/metrics.json      headline metrics (this file's numbers, machine-readable)
metrics/test_predictions.csv  one row per forecast
MANIFEST.json             SHA-256 of every file in this package
```
