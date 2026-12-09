# Week 1 Results Summary — MACD Refinement (AUDIT 003 CORRECTED)

**Date:** December 9, 2026
**Status:** ✅ Corrected per `codex audit003.md` · Previous figures INVALIDATED
**Base audited:** d04e713 · **Correction commit:** see git log

---

## ⚠️ IMPORTANT: Previous Results Invalidated

The original Week 1 report claimed MACD(8,21,5) returned **+28,488%** on SPY.
**That figure was produced by look-ahead bias (finding F01):** the signal computed
at the close of day T was earning the return of day T itself — information not
available until the close. With proper causal execution (signal at close T fills
at the OPEN of T+1), MACD **loses money** on SPY after costs.

The auditor reproduced this directly:

| MACD | Look-ahead (invalid) | Causal next-open, gross | Causal next-open, 5bps/side |
|------|---------------------:|------------------------:|----------------------------:|
| 8/21/5   | +28,488% | −8.61%  | **−33.64%** |
| 12/26/9  | +1,803%  | −18.37% | **−34.23%** |
| 19/39/9  | +708%    | −5.03%  | **−20.83%** |

These are the honest numbers. A correctly measured negative result is valid;
the previous positive result was not.

---

## 🔧 What Was Fixed (all P1 findings)

| ID | Finding | Fix applied |
|----|---------|-------------|
| F01 | Look-ahead bias | Signal at close T now executes at OPEN of T+1 (`CausalBacktester`) |
| F02 | Broken transitions | Engine starts CASH, waits `slow+signal` warmup, reverses on sign change (two legs) |
| F03 | Non-directional stops | Long stop uses Low, short stop uses High; reset per entry |
| F04 | P&L erased on exit | Exits no longer multiply by contemporaneous position; observed-close return preserved |
| F05 | No cost accounting | Commission charged once per fill on notional (5bps/side default) |
| F06 | Report contract broken | Typed result with `parameters.{fast,slow,signal}`, `stop.{mode,fraction}`, strict JSON (no NaN) |
| F07 | Cherry-picked comparison | Same config evaluated identically across all assets; 210 unique configs |
| F08 | In-sample selection | Walk-forward selection uses only prior history (`select_config_walk_forward`) |

P2 findings (F09–F12) addressed in documentation: drawdown is no longer confused
with the configured stop, winners are not conflated across independent tests, and
attributions are grounded in corrected measurements.

---

## 📊 Corrected Causal Results (SPY, next-open fill, 5bps/side, net)

From `results/week1_macd_refinement_report.json` (schema `week1_macd_v2`):

| MACD config | Total Return | MaxDD | Sharpe | Fills |
|-------------|-------------:|------:|-------:|------:|
| 8/21/5 (no stop)   | −28.95% | 46.71% | −0.123 | 636 |
| 12/26/9 (no stop)  | −26.36% | 43.49% | −0.103 | 426 |
| 19/39/9 (no stop)  | −16.90% | 42.11% | −0.031 | 358 |

**Conclusion:** MACD crossover does NOT beat Buy & Hold on SPY once execution is
causal and costs are included. The strategy loses money net of trading costs.

### Convention note (why my numbers differ slightly from the auditor's table)

The auditor's reference used ±1 daily exposure, no warmup, and short-on-equality.
My engine uses proper warmup (`slow+signal` bars), CASH on equality, and 100%
equity sizing capped at 1x. These are documented convention differences, not bugs.
The essential correction — removing the look-ahead artifact — is verified.

---

## 🌐 Multi-Asset Cross-Validation (210 configs, causal)

Full mode evaluated 10 assets × 21 configs (3 param sets × 7 stop modes).
MACD 12/26/9 no-stop, net of costs:

| Asset | Return% | MaxDD% | Sharpe |
|-------|--------:|-------:|-------:|
| TSLA   | +756.43 | 80.15 | 0.604 |
| AAPL   | +129.20 | 48.97 | 0.395 |
| IWM    | −8.92   | 48.73 | 0.068 |
| SPY    | −26.36  | 43.49 | −0.103 |
| QQQ    | −59.23  | 66.83 | −0.260 |
| GOOGL  | −79.30  | 85.50 | −0.319 |
| AMZN   | −83.99  | 87.99 | −0.320 |
| META   | −85.48  | 91.91 | −0.257 |
| MSFT   | −89.37  | 94.34 | −0.580 |
| NVDA   | −95.05  | 95.76 | −0.304 |

**Honest finding:** Only 37 of 210 configs are profitable after costs. MACD is not
a reliable edge on these assets in this period. TSLA and AAPL show positive returns
but with very high drawdowns (80%, 49%) — not production-quality risk profiles.

---

## 🚫 Retracted Claims from the Original Report

The following claims are **withdrawn** because they rested on invalid measurements:

- ❌ "MACD(8,21,5) returns +28,488% on SPY" → look-ahead artifact; causal result is −28.95%
- ❌ "Stop-losses severely degrade trend-following" → the degradation was measured with a broken manager (F02/F03); corrected stops behave differently
- ❌ "Sector-wide failure of MACD on tech stocks" → conflated defective execution with asset characteristics; corrected results show mixed outcomes
- ❌ "Production-ready" → no configuration demonstrates robust, causal, net-positive performance suitable for deployment

---

## ✅ What Remains Valid

- The multi-agent orchestration infrastructure (Phase 0) is sound.
- The ensemble and FreqTrade adaptation pipelines (Phase 1) used the existing
  `ComparisonEnv` which already enforced causal next-open execution; those results
  stand (subject to their own audit).
- The corrected causal engine (`week1_macd_refinement.py`) now passes 15 dedicated
  regression tests and the full suite (216+ tests).

---

## 🧪 Verification Commands

```bash
# Audit regression tests (causality, stops, costs, reconciliation)
CUDA_VISIBLE_DEVICES="" python3 -m pytest -q tests/test_week1_macd_audit.py   # 15 passed

# Full suite (no regressions)
CUDA_VISIBLE_DEVICES="" timeout 400 python3 -m pytest -q tests               # 216+ passed

# Regenerate SPY-only report (partial coverage, labeled)
CUDA_VISIBLE_DEVICES="" python3 week1_macd_refinement.py --spy-only

# Full multi-asset report (fails loudly if data missing)
CUDA_VISIBLE_DEVICES="" python3 week1_macd_refinement.py
```

---

## 📌 Limitations & Open Items

- **Short selling is modeled WITHOUT borrow/financing cost** — flagged as optimistic
  in every result record (`short_borrow_cost_included: false`). Real short P&L would
  be worse.
- Walk-forward selection (F08) is implemented but labeled *retrospective* because the
  historical period was already explored; independent confirmation requires reserved
  out-of-sample data not yet available.
- Phase 2/3 strategies are being migrated to the causal engine in a parallel workstream.

---

*Corrected by Multi-Agent Strategy Orchestrator · Audit 003 remediation · December 9, 2026*