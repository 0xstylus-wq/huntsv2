# spy-lstm-forecast

A small PyTorch LSTM that predicts the **next trading day's closing price of SPY** from the last 60
daily closes. Published as a reproducible experiment under `0xlean`. The model estimates a price;
direction is obtained by comparing that predicted price with the last observed close.

> **Honest summary.** On its retrospective evaluation block (100 wheels, 2026-07-20 → 2026-12-08)
> this model scored **59/100** on direction versus the last observed close, beating always-down (54)
> and always-up (46), but its price error is worse than simply using the last close (MAE $9.84 vs
> $5.50). The +5-wheel edge over always-down is within sampling noise for n=100, always-down was the
> best constant rule *after* seeing that block, and **no prospective results exist yet**. No trading
> skill is claimed. See `docs/AUDIT_REPORT.md` and `docs/PROSPECTIVE_PROTOCOL.md`.

## Model

| Field | Value |
|---|---|
| Architecture | PriceLSTM: 2-layer LSTM (hidden=64, dropout=0.2) + Linear(64→1); identical to the original `simple_lstm_baseline.py` experiment in the source repo |
| Input | Last 60 daily closes of SPY, standardized with frozen train-only mean/std |
| Output | Predicted close of the **next** trading day (same price units as input) |
| Parameters | ~35k |
| Checkpoint | `model/model.safetensors` (SHA-256 `dddab7ecb8bd54375c52725587dcc066a85d51792b9343e8b6510dc0857ea411`) |
| Config | `model/config.json` — architecture, normalization constants, seed, data hash |

## Training and data provenance

- Trained on a **RECONSTRUCTED** daily snapshot of SPY from 1993 (the exact file used by the original
  experiment was lost; see `docs/reconstruction_meta.json`). Source: Yahoo Finance via
  `yfinance.Ticker("SPY").history(period="max", auto_adjust=True)` — closes adjusted for dividends and
  splits, same criterion as the original run. Rebuilt snapshot SHA-256:
  `8427be4542bd83452c521a059576a071514fd0ee84579a4e3ac98d7bd26dd2c6` (8,524 rows, 1993-01-29 →
  2026-12-09). Validated against the surviving 2015+ parquet of the source repo: 3,001 overlapping
  days, max |close diff| 0.000183 (float rounding) → same adjustment confirmed. **The data provider's
  history can drift; re-verify overlaps before trusting reproduced numbers.**
- Train segment: through **2026-07-17 inclusive**. Normalization (mean=172.326626, std=161.829004)
  fitted on that segment only. Seed declared: 20261213. Adam lr=0.001, MSE, batch 32, 10 epochs, CPU.
- Market data is **not** included in this package (redistribution rights not verified). Reconstruction
  recipe below.

### Reconstructing the snapshot locally

```python
import yfinance as yf
df = yf.Ticker("SPY").history(period="max", auto_adjust=True)
df.index = df.index.tz_localize(None).normalize()   # naive midnight, matching the audited snapshot
df.to_parquet("spy_daily_1993.parquet")
```

Expected SHA-256 of the audited snapshot: `8427be45…2c6` (full value in `docs/reconstruction_meta.json`).
Your rebuild may differ by trailing sessions or ≤0.0002 price revisions; compare overlaps before use.

## Retrospective evaluation (verified against artifacts before publishing)

Window: 100 wheels, target dates **2026-07-20 → 2026-12-08**, frozen weights, rolling origin using
known closes of earlier test wheels as input. Direction = sign(predicted − last observed close).

| Strategy | Hits / 100 |
|---|---|
| **This checkpoint** | **59** |
| Always-down (best constant rule in this block, known post hoc) | 54 |
| Always-up | 46 |
| Repeat previous wheel's direction | 53 |

Price error on the same dates: model MAE **$9.8391**, RMSE **$12.5163**; last-close MAE **$5.4980**.
Ties (actual == last close): 0.

An earlier, unseeded run of the same architecture on the same window scored **61/100** (MAE $14.81);
that number belongs to the original CSV in the source repo and shares these exact 100 dates — it is a
retrospective consistency check, **not** a result of this published checkpoint.

## Installation and usage

Requirements: Python ≥3.10, `torch==2.15.0`, `numpy==2.5.5`, `pandas==3.1.2`, `safetensors==0.8.0`
(versions used for the audited run; see `requirements.txt`). CPU-only is fine.

```bash
pip install -r requirements.txt
python code/infer_one_day.py --closes 700.1 702.3 ... # ≥60 closes, oldest first
# or from a parquet/CSV with a Close column:
python code/infer_one_day.py --parquet your_spy_closes.parquet
```

The example loads weights from `model/` inside this package only; it needs no network access and no
other repo files. A synthetic-sequence smoke test is provided in `code/smoke_test.py`.

Reproduce the audited metrics (requires your own reconstructed snapshot at the recorded path/hash):

```bash
python code/evaluate_repro.py --data /path/to/spy_daily_1993.parquet
```

## Prospective evaluation plan (not yet executed)

`docs/PROSPECTIVE_PROTOCOL.md` freezes this checkpoint by hash and defines, before any new prediction:
primary metric (directional accuracy vs last observed close), secondary references (always-up /
always-down), tie/holiday rules, append-only logging, and a pre-registered success criterion (≥55% and
strictly above both constants over 100 future evaluable wheels). **No prospective results are verified
at publication time.**

## Limitations

1. Retrospective block only; n=100 noise ≈ ±5 pp swallows the observed edge over always-down.
2. Price error worse than last-close persistence on the same block.
3. Reconstructed snapshot ≠ original file (validated on overlaps; provider history can drift).
4. The 61/100 figure comes from an unseeded earlier run sharing the same dates; not this checkpoint.
5. Daily closes only; no covariates, costs, or transaction modeling.

## Attribution and license

- Original experiment and architecture: `simple_lstm_baseline.py` in 0xstylus-wq/huntsv2.
- Market data: Yahoo Finance via yfinance — **not redistributed here**; see reconstruction recipe.
- Code license: MIT (see `LICENSE`; applies to the code and documentation in this package only).
