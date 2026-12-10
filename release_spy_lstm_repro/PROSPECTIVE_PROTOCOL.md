# PROSPECTIVE EVALUATION PROTOCOL — frozen SPY LSTM (0xlean candidate)

Status: **FROZEN before the first prospective prediction.** Weights, inference code, config,
preprocessing, reference metric and success criterion are fixed by SHA-256 below. No backfilling of
past dates. Changes to any frozen item invalidate the protocol.

## Frozen artifacts (SHA-256)

| Artifact | Path | SHA-256 |
|---|---|---|
| Checkpoint | `release_spy_lstm_repro/model.safetensors` | `dddab7ecb8bd54375c52725587dcc066a85d51792b9343e8b6510dc0857ea411` |
| Config (architecture + normalization) | `release_spy_lstm_repro/config.json` | `a951679fc15e7d4c6008c0605457b5b75020d39811d34afd0f288020d5a5dae1` |
| Inference/scoring harness | `release_spy_lstm_repro/prospective_predict.py` | (hash recorded in AUDIT_REPORT.md at freeze time) |
| Training snapshot used to fit weights | `release_spy_lstm_repro/spy_daily_1993_reconstructed_naive.parquet` | `8427be4542bd83452c521a059576a071514fd0ee84579a4e3ac98d7bd26dd2c6` |

Preprocessing (fixed): last 60 daily closes ending at the ORIGIN date, standardized with
mean=172.326626 / std=161.829004 fitted on rows ≤ 2026-07-17 of the snapshot above; model output
denormalized with the same constants. Direction = sign(predicted_close − last_observed_close).

## Prediction schedule and first wheel

- The snapshot ends 2026-12-09 (close known). **First prospective prediction**: emitted after the
  2026-12-09 close, predicting the close of the NEXT trading session (target unknown at emission).
- One prediction per trading session; origin = most recent session with a known close.
- No historical dates are backfilled. The retrospective 100-wheel window (2026-07-20..2026-12-08)
  is reported separately and does NOT count toward the prospective 100.

## Metric, references and success criterion (fixed before first prediction)

- **Primary metric**: directional accuracy vs the LAST OBSERVED CLOSE before each target date
  (hits / evaluable wheels).
- Secondary references reported alongside: always-up, always-down on the same dates.
- Ties (actual == last observed): counted as a MISS for the model; reported separately with counts.
- Price error reported secondarily: MAE/RMSE of predicted vs actual close, and MAE of last-close.
- **Success criterion** (pre-registered): the frozen model is declared to have prospective skill
  only if, over the first 100 evaluable wheels, directional accuracy ≥ 55% AND strictly greater than
  BOTH always-up and always-down on those same dates. Otherwise the result is reported as no skill,
  consistent with the retrospective finding (59/100 vs 54/46 references; see AUDIT_REPORT.md).

## Data handling rules

- Holidays / missing sessions: if the next session's close is not available when expected, the row
  remains unscored until the close appears; scoring happens as soon as data arrives. No skipping to
  "fill" gaps with future information.
- Missing origin closes: a wheel cannot be emitted without ≥60 consecutive known closes ending at
  the origin date; if the source has gaps, use the most recent 60 available and record their dates
  in `data_source`.
- Data source per prediction is recorded (parquet path or CSV) plus the model SHA-256.

## Logging format (append-only)

`release_spy_lstm_repro/prospective/predictions_log.csv`, columns:

```
emitted_at_utc, origin_date, target_date, last_observed_close, predicted_close,
pred_direction_vs_last_close, model_sha256, data_source, actual_close, hit, scored_at_utc
```

- `emit` writes the prediction row IMMEDIATELY after the origin close is known and BEFORE the target
  close exists; duplicate emissions for the same origin are refused (verified in simulation).
- `attach` fills `actual_close`, `hit`, `scored_at_utc` only once the target close is known; it never
  rewrites emitted fields.
- Verified locally with synthetic data: emit → duplicate-refusal → attach → scored row, all without
  overwriting (see AUDIT_REPORT.md §3 for the simulation transcript).

## Commands (tested)

```bash
# emit one prediction after origin close is known:
CUDA_VISIBLE_DEVICES="" python release_spy_lstm_repro/prospective_predict.py emit \
    --closes-parquet <path_with_closes_up_to_origin> --target-date <next_session_date> \
    --log release_spy_lstm_repro/prospective/predictions_log.csv

# score once the target close is available:
CUDA_VISIBLE_DEVICES="" python release_spy_lstm_repro/prospective_predict.py attach \
    --target-date <date> --actual-close <close> \
    --log release_spy_lstm_repro/prospective/predictions_log.csv
```

## Freeze duration

Weights, rule and metrics stay fixed until 100 evaluable wheels are completed. Any retraining or
threshold change starts a NEW protocol version with its own freeze hash.
