# AUDIT REPORT — SPY LSTM reproduction (published as 0xlean/spy-lstm-forecast)

Audit date: 2026-12-10. Mode: local, read-only on existing artifacts; new files added are this report,
`PROSPECTIVE_PROTOCOL.md`, `prospective_predict.py`. No retraining, no weight/threshold changes, no
publishing, no push. All pre-existing artifact hashes verified unchanged after the audit.

## Verdict on the release

**Publishable as a reproducible experiment under 0xlean, WITH the caveats below.** The checkpoint is
fully verifiable from disk (weights reload bit-exact, normalization and cutoffs confirmed against the
snapshot), the protocol is documented, and the prospective harness is written and simulated. It must
NOT be presented as evidence of trading skill: the retrospective advantage over constant references
(+5 pp vs always-down) is within noise for n=100, price error loses to last-close persistence, and the
prospective test has not been run.

## 1. Verification of the 59/100 from the weights (executed today)

SHA-256 (full):

| Artifact | SHA-256 |
|---|---|
| `model.safetensors` | `dddab7ecb8bd54375c52725587dcc066a85d51792b9343e8b6510dc0857ea411` |
| training snapshot (naive) | `8427be4542bd83452c521a059576a071514fd0ee84579a4e3ac98d7bd26dd2c6` |
| `config.json` | `a951679fc15e7d4c6008c0605457b5b75020d39811d34afd0f288020d5a5dae1` |
| `predictions_100.csv` | `3f0b0a4fd59e051f80bf58226faac8b196aef658dc9ee6c822a55de32f6a7e5b` |
| `run_repro.py` | `4e9384faf9cf0cda24825ba60de6a047cc77911e979e74e083c31dfe2277617f` |

Checks executed (commands in this session's transcript):

- Normalization cutoff: recomputed mean/std over snapshot rows ≤ 2026-07-17 → matches config exactly
  (mean=172.326626, std=161.829004). Last train date in snapshot = 2026-07-17; first test date = 2026-07-20. ✓
- `predictions_100.csv`: exactly 100 rows, targets 2026-07-20 → 2026-12-08. ✓
- Causality: each prediction's input window is the 60 closes ending at the wheel BEFORE the target
  (index i−1), all known before that target's close. ✓ by construction and code review of `run_repro.py`.
- Clean-process reload: reproduced all 100 predictions with **max |diff| = 0** vs saved CSV. ✓
- Recomputed on same dates: **59/100 = 59.0%** directional vs last observed close; ties = 0.
  - References on identical dates: always-down **54**, always-up **46**, repeat-previous-direction **53**.
  - Price error: model MAE $9.8391 / RMSE $12.5163 vs last-close MAE $5.4980.
- LSTM-only vs always-down decomposition: LSTM-only hits = **16**, rule-only hits = **11**, both = 43 →
  net advantage **+5 wheels**. This is an observed difference on one historical block, NOT evidence of a
  sustained advantage; with n=100 the sampling noise on accuracy is ≈ ±5 pp at 1σ.
- **Always-down was the best constant rule in this block once results were known** (54 > 46). Selecting
  it post hoc would be data snooping; the prospective protocol pre-registers both constants as references.

## 2. Audit of the original 61/100 and release text

- Recomputed from `results/lstm_baseline/lstm_predictions.csv`: on the same 100 wheels
  (2026-07-20..2026-12-08) the original CSV scores **61/100** directional vs last close; its MAE on
  this window is $14.8104. ✓ matches prior reports.
- **Correction to earlier framing**: the original split was `df[:-100]` on an 8,523-row dataset ending
  2026-12-08; its last 100 excluded sessions are exactly 2026-07-20..2026-12-08 (verified against the
  current parquet's last-100 sessions). So those 100 window rows were **held out** by the original
  training split — they are out-of-sample dates for the original model. The "304/404 overlap" figure
  refers to the OTHER predictions of that CSV (2025-05-01..2026-07-17), which were scored in-sample;
  those rows are not part of the 61/100 claim. `RESULTS_REPRO.md` wording ("leaky split" applied to the
  window) is imprecise on this point and should be read with this correction: the leak affected the
  original run's overall evaluation narrative, not the held-out status of these specific 100 dates.
- Remaining differences between the two runs on identical dates: (a) original run had **no seed** and no
  validation-based checkpoint selection (fixed 10 epochs); (b) rebuilt snapshot has one extra trailing
  session (2026-12-09, outside both windows) and Yahoo micro-revisions ≤0.0002 on overlapping dates;
  (c) declared seed 20261213 in the repro. The 59 vs 61 gap is consistent with run-to-run variability
  of an unseeded LSTM on a small block.
- Both results use the **same 100 dates**. The reproduction serves as a **retrospective check** of the
  original observation, not as independent proof: same market regime, same window, overlapping data
  lineage.

### Proposed model-card text (exact)

> **SPY next-close LSTM — reproducible experiment.** PriceLSTM (2-layer LSTM hidden=64, dropout 0.2 +
> linear head; 99k→35k params class), trained on Yahoo Finance auto-adjusted SPY daily closes from a
> RECONSTRUCTED snapshot (original file lost; rebuild validated to ≤0.0002 on overlaps), through
> 2026-07-17 inclusive, normalization fitted on that segment only, seed 20261213, 10 epochs, CPU.
> Retrospective evaluation on the 100 wheels 2026-07-20..2026-12-08 with frozen weights: directional
> accuracy vs last observed close **59/100 (59.0%)**; references on identical dates: always-down 54,
> always-up 46, repeat-previous-direction 53; price MAE $9.84 / RMSE $12.52 vs last-close MAE $5.50.
> An earlier unseeded run on the same window scored 61/100 (MAE $14.81); both share the same dates and
> data lineage, so this is a retrospective consistency check, not independent evidence. The +5 pp edge
> over always-down is within sampling noise for n=100 and price error loses to persistence; **no trading
> skill is claimed**. A frozen prospective protocol (see PROSPECTIVE_PROTOCOL.md) defines the success
> criterion (≥55% and > both constants over 100 future wheels) before any new prediction. Market data
> is not redistributed; reconstruction recipe included.

### Files to include in a package, and what's missing

Include: `model.safetensors`, `config.json`, `run_repro.py`, `prospective_predict.py`,
`predictions_100.csv`, `metrics.json`, `reconstruction_meta.json`, this report, the protocol, README.
Missing before packaging: (1) a LICENSE for the code; (2) pin dependency versions in a requirements file
(torch 2.15.0 / numpy 2.5.5 / pandas 3.1.2 / safetensors 0.8.0 recorded in metrics.json environment);
(3) fix the imprecise "leaky split" sentence in RESULTS_REPRO.md per §2; (4) decide whether to attach
the reconstructed snapshot or only the recipe (recommendation: recipe only — market data rights unverified).

## 3. Prospective test (written today; measurable only when new wheels arrive)

- Harness `prospective_predict.py` implements emit/attach with append-only logging, duplicate-emission
  refusal, hash verification of the frozen checkpoint at load time, and tie/holiday rules per protocol.
- **Local simulation executed** (synthetic closes in a temp dir, real log untouched): emit produced a
  row with UTC timestamp + model hash; a second emit for the same origin was refused (rc=1); attach
  filled actual_close/hit/scored_at_utc without rewriting emitted fields. Transcript in this session.
- First prospective wheel: emitted after the **2026-12-09** close, target = next trading session. No
  backfilling. Success criterion pre-registered: ≥55% directional AND > both constants over 100
  evaluable wheels; otherwise reported as no skill.

## Limitations

1. n=100 retrospective block; ±5 pp noise swallows the observed +5 pp edge.
2. Price error worse than last-close persistence on the same block.
3. Reconstructed snapshot ≠ original file (documented, validated on overlaps).
4. Original 61/100 run was unseeded and its broader evaluation mixed in-sample rows; only the window
   itself was held out.
5. Prospective evidence does not exist yet — everything in §3 is pending future sessions.

## What was executed today vs what remains future

Executed today: hash verification, normalization/cutoff checks, clean-process reload reproduction
(max diff 0), metric recomputation incl. references and LSTM-only/rule-only decomposition, original
61/100 recomputation + split-audit correction, harness simulation (emit/dup-refuse/attach).
Future only: any prospective prediction, scoring, and the ≥55% success-criterion outcome — measurable
only as new trading sessions close.
