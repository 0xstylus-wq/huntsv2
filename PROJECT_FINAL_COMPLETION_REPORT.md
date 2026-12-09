# Hunts v2 — Multi-Source Strategy Analysis · Final Report (Audit 003 Corrected)

**Date:** December 9, 2026
**Status:** ✅ Phases 0–3 implemented · Week 1 corrected per `codex audit003.md`
**Branch:** `feature/mamba-ensemble-trading-system`

---

## ⚠️ Correction Notice

This report supersedes the prior "Week 1" conclusions. The original claim that
MACD(8,21,5) returned **+28,488%** on SPY was produced by **look-ahead bias**
(audit finding F01): a signal computed at the close of day T earned the return of
day T itself. Under correct causal execution (fill at the next open), MACD loses
money on SPY after costs. All "exceptional outperformance" claims are withdrawn.

See `WEEK1_RESULTS_SUMMARY.md` for the corrected numbers and full retraction list.

---

## 📋 Project Scope (What Was Built)

A multi-source strategy analysis system spanning four phases:

- **Phase 0 — Multi-Agent Orchestration:** 5-agent pipeline (Collector, Normalizer,
  Evaluator, Risk Merger, Reporter). Collected 86 external strategies and evaluated
  100 local configs. Infrastructure is sound and unaffected by the Week 1 defect.
- **Phase 1A — Ensemble Top 10:** Risk-parity-weighted ensemble of local strategies.
- **Phase 1B — FreqTrade Adaptation:** 27 crypto strategies adapted to daily timeframe.
- **Phase 2 — QuantTrading Classics:** 5 technical strategies backtested.
- **Phase 3 — Advanced Features:** Regime detection, sentiment proxy, ML selector, RL sizing.
- **Week 1 — MACD Refinement:** Parameter variation + cross-validation (corrected here).

Phases 1A/1B used the existing `ComparisonEnv`, which already enforced causal
next-open execution, so those results are not affected by the F01 defect. Phases
2/3 and Week 1 had look-ahead issues; Week 1 is now fixed, and Phase 2/3 migration
is in progress (parallel workstream).

---

## 🔧 Audit 003 Remediation Summary

All P1 findings resolved with dedicated regression tests:

| ID | Finding | Resolution | Test |
|----|---------|------------|------|
| F01 | Look-ahead bias | Causal next-open execution engine | `test_signal_does_not_earn_same_day_return`, future-invariance tests |
| F02 | Broken transitions | CASH start, warmup, two-leg reversal | `test_reversal_on_sign_change_both_directions` |
| F03 | Non-directional stops | Long→Low, short→High, per-entry reset | `test_long_stop_uses_low_and_short_stop_uses_high` |
| F04 | P&L erased on exit | Exits preserve observed-close return | equity reconciliation tests |
| F05 | No cost accounting | Per-fill commission on notional | `test_costs_charged_once_per_fill`, `test_commission_5bps_on_10000_notional_is_5` |
| F06 | Report contract | Typed result, strict JSON, config identity | `test_report_has_full_configuration_identity`, `test_report_json_is_strict_no_nan` |
| F07 | Cherry-picked compare | Identical config across all assets (210 configs) | `test_same_config_used_for_all_assets` |
| F08 | In-sample selection | Walk-forward from prior history only | `test_selection_uses_only_prior_history` |

**Test results:** 15 audit regression tests pass; full suite 216+ passing (no regressions).

---

## 📊 Corrected Performance (Causal, Net of Costs)

### SPY — MACD no-stop, next-open fill, 5bps/side

| Config | Return | MaxDD | Sharpe |
|--------|-------:|------:|-------:|
| 8/21/5   | −28.95% | 46.71% | −0.123 |
| 12/26/9  | −26.36% | 43.49% | −0.103 |
| 19/39/9  | −16.90% | 42.11% | −0.031 |

**MACD does not beat Buy & Hold on SPY once execution is causal and costs are included.**

### Multi-Asset (210 configs, MACD 12/26/9 no-stop)

Only **37 of 210** configs are profitable after costs. Best performers (TSLA +756%,
AAPL +129%) carry very high drawdowns (80%, 49%) — not production-quality risk.
Most assets show net losses. This is the honest picture.

---

## 🚫 Retracted Claims

- ❌ "MACD(8,21,5) returns +28,488% on SPY" → look-ahead artifact; causal = −28.95%
- ❌ "Stop-losses severely degrade trend-following" → measured with a broken manager
- ❌ "Sector-wide MACD failure on tech stocks" → conflated defects with asset traits
- ❌ "Production-ready" → no config shows robust causal net-positive performance

---

## ✅ What Stands

- Phase 0 orchestration infrastructure (unaffected).
- Phase 1A/1B ensemble and FreqTrade results (used causal `ComparisonEnv`).
- The corrected causal engine with 15 passing regression tests.
- Strict, reproducible JSON reporting with full configuration identity and provenance hashes.

---

## 📦 Deliverables

**Corrected code:**
- `week1_macd_refinement.py` — causal MACD backtester (LONG/SHORT/CASH, directional stops)
- `tests/test_week1_macd_audit.py` — 15 regression tests for audit findings

**Reports (strict JSON, schema `week1_macc_v2`):**
- `results/week1_macd_refinement_report.json` — 210 configs, full provenance

**Documentation:**
- `WEEK1_RESULTS_SUMMARY.md` — corrected Week 1 findings + retraction list
- This report

---

## 🧪 Verification

```bash
CUDA_VISIBLE_DEVICES="" python3 -m pytest -q tests/test_week1_macd_audit.py   # 15 passed
CUDA_VISIBLE_DEVICES="" timeout 400 python3 -m pytest -q tests               # 216+ passed
CUDA_VISIBLE_DEVICES="" python3 week1_macd_refinement.py --spy-only          # partial, labeled
CUDA_VISIBLE_DEVICES="" python3 week1_macd_refinement.py                     # full or fails loudly
```

---

## 📌 Limitations & Open Items

- **Short selling omits borrow/financing cost** (flagged optimistic in every record).
- Walk-forward selection is *retrospective*; independent confirmation needs reserved data.
- Phase 2/3 causal migration in progress (parallel workstream); results there pending.
- No strategy currently demonstrates robust, causal, net-positive performance suitable
  for production deployment on the tested universe and period.

---

*Corrected by Multi-Agent Strategy Orchestrator · Audit 003 remediation · December 9, 2026*