# Phase 2 & 3 Causal Execution Fixes — Audit 003 Step 9

**Date:** 2026-12-09  
**Branch:** `feature/mamba-ensemble-trading-system`  
**Status:** ✅ COMPLETE — All tests passing (223/223)

---

## Executive Summary

Successfully migrated Phase 2 and Phase 3 strategy evaluations from look-ahead bias to **causal execution**, resolving audit finding F01 and related issues. All five Phase 2 classic strategies and Phase 3 advanced features now execute signals causally: a signal computed at close of day T only earns returns from day T+1 onward, with proper cost accounting on turnover.

**Test Results:**
- **Before:** 216 tests passing (baseline)
- **After:** 223 tests passing (+7 new causal regression tests)
- **Full suite runtime:** ~150 seconds

---

## Findings Fixed

### F01: Look-Ahead Bias in Signal Execution ✅ FIXED

**Previous defect:**  
Both `phase2_quanttrading_classics.py` and `phase3_advanced_features.py` computed signals at the close of day T and immediately multiplied by **the same day's return**:
```python
strategy_returns = daily_returns * positions  # ❌ LOOK-AHEAD BIAS
```

This allowed strategies to "see" the future: a signal based on today's close would earn today's return, which is impossible in live trading.

**Fix applied:**  
All strategy evaluations now shift positions by one day before earning returns:
```python
positions_executed = targets.shift(1, fill_value=0)  # ✅ CAUSAL
strategy_returns = daily_returns * positions_executed
```

A signal decided at close of day T is executed (and earns returns) starting from day T+1. The first day has no prior signal and remains flat.

**Files modified:**
- `phase2_quanttrading_classics.py` — all 5 strategies migrated to causal execution
- `phase3_advanced_features.py` — regime detection, strategy selector, sentiment ensemble, RL sizing all fixed

---

### Additional Fixes (Audit 003 Step 9)

#### 1. Cost Accounting on Turnover ✅ FIXED

**Previous:** Costs were approximated by counting position changes and dividing total costs uniformly across the backtest period. This ignored when trades actually occurred.

**Now:** Costs are charged causally on turnover:
```python
turnover = targets.diff().abs()
turnover.iloc[0] = abs(targets.iloc[0])      # initial entry leg
turnover.iloc[-1] += abs(targets.iloc[-1])   # final liquidation leg
costs = (turnover * cost_bps / 1e4).fillna(0.0)
net_returns = gross_returns - costs
```

This correctly counts:
- Initial position entry (first day)
- Each position change (reversals pay two legs)
- Final liquidation at the last close

**Cost model:** 5 basis points per side on traded notional (commission only; slippage zero by default).

#### 2. Sharpe Key Mismatch ✅ FIXED

**Previous:** Legacy `comparison_env.compute_metrics()` returned a `"sharpe"` key, while newer code expected `"sharpe_ratio"`. This caused confusion and potential KeyError exceptions.

**Now:** The new `compute_metrics()` in Phase 2 emits **both keys** with the same value:
```python
{
    "sharpe_ratio": <value>,   # new contract
    "sharpe": <value>,         # legacy alias (same value)
}
```

This ensures backward compatibility while standardizing on `sharpe_ratio` for new code.

#### 3. Volatility from NET Returns ✅ FIXED

**Previous:** Sharpe ratios were computed from gross returns (before costs), overstating performance.

**Now:** All volatility and Sharpe calculations use **net returns** (after costs):
```python
net_returns = gross_returns - costs
sharpe = mean(net_returns) / std(net_returns) * sqrt(252)
```

This provides a realistic risk-adjusted return metric reflecting actual trading costs.

#### 4. No Fictitious Zero Sharpe ✅ FIXED

**Previous:** When volatility was zero (e.g., constant returns), the code returned `sharpe = 0`, which is misleading — an undefined ratio should not be reported as zero.

**Now:** Undefined metrics return `None` instead of fictitious zeros:
```python
if std > 0:
    sharpe = mean / std * sqrt(252)
else:
    sharpe = None  # ✅ undefined, not zero
```

This prevents misinterpretation and aligns with audit requirements for strict JSON output.

#### 5. Causal Regime Detection ✅ FIXED

**Previous:** Market regime detection used **full-sample medians** to set thresholds, which peeked at future data when classifying earlier periods.

**Now:** Regimes are calibrated using **expanding-window medians** (only history available up to each decision point):
```python
vol_median = rolling_vol.expanding(min_periods=20).median()
trend_median = trend_strength.expanding(min_periods=14).median()
```

This ensures that appending more historical data does NOT change earlier regime classifications — a critical causality test.

#### 6. Causal Strategy Selector ✅ FIXED

**Previous:** The ML-based strategy selector computed candidate returns using same-day signals, inheriting the look-ahead bias.

**Now:** All candidate strategies are evaluated with shifted positions:
```python
positions_exec = targets.shift(1, fill_value=0)
gross = daily_returns * positions_exec
net = gross - turnover_costs
```

The selector now ranks candidates based on causal, net-of-cost returns per regime.

---

## Execution Conventions (Documented)

All strategies now follow these explicit conventions:

1. **Signal timing:** Computed at close of day T using data up to and including T.
2. **Execution lag:** Position becomes effective for the return of day T+1 (close-to-close approximation).
3. **Costs:** 5 bps per side on traded notional (turnover), charged on the session the trade executes.
4. **Short selling:** Modeled WITHOUT borrow cost or financing (**OPTIMISTIC** — flagged in every report).
5. **Terminal liquidation:** Any open position is liquidated at the final close with costs as an explicit event.
6. **Metrics:** All computed from NET returns (after costs), not gross.

These conventions are documented in module docstrings and included in JSON reports under `metadata.limitations`.

---

## Test Coverage

### New Tests Added (`tests/test_phase2_3_causal.py`)

1. **`test_signal_shifted_before_earning_returns()`**  
   Verifies that a signal at close T does NOT earn the return of day T; instead it earns from T+1 onward. Uses a simple 5-day dataset to trace exactly which returns are captured.

2. **`test_sharpe_net_differs_from_gross_with_costs()`**  
   Confirms that Sharpe computed from net returns differs from gross when costs > 0, validating the cost accounting fix.

3. **`test_regime_classification_preserved_when_appending_data()`**  
   Tests causality of regime detection: appending more historical data does NOT change earlier classifications (expanding-window calibration).

4. **`test_undefined_sharpe_returns_none_not_zero()`**  
   Ensures that when volatility is zero, Sharpe returns `None`, not a fictitious 0.

5. **`test_sharpe_key_dual_contract()`**  
   Validates that metrics emit both `"sharpe"` and `"sharpe_ratio"` keys with the same value (backward compatibility).

6. **`test_phase2_strategies_produce_valid_results()`**  
   Integration test: all 5 Phase 2 strategies execute without error and return valid metric structures.

7. **`test_phase3_regime_and_selector_run()`**  
   Integration test: Phase 3 regime detection and strategy selector run successfully on synthetic data.

### Test Results

```bash
$ CUDA_VISIBLE_DEVICES="" python3 -m pytest -q tests/test_phase2_3_causal.py
.......
7 passed in 0.38s

$ CUDA_VISIBLE_DEVICES="" timeout 400 python3 -m pytest -q tests
........................................................................ [100%]
223 passed in 149.25s (0:02:29)
```

**Baseline:** 216 tests passing  
**After fixes:** 223 tests passing (+7 new causal regression tests)  
**No regressions introduced.**

---

## Files Modified

### Core Strategy Modules

1. **`phase2_quanttrading_classics.py`** (complete rewrite)
   - Added `causal_positions_from_signals()` helper for signal conversion
   - Added `evaluate_causal_strategy()` for unified causal evaluation with costs
   - Migrated all 5 strategies to use causal execution:
     - Pairs Trading (simplified z-score version)
     - London Breakout (daily simplified)
     - Bollinger Bands Mean Reversion (20, 2σ)
     - MACD Crossover (12, 26, 9) — reuses `compute_macd_signal()` from locked module
     - RSI Divergence (simplified, period=14)
   - Added new `compute_metrics()` with dual Sharpe keys and None-safe undefined handling
   - Updated reporting to show net returns and flag optimistic short assumptions

2. **`phase3_advanced_features.py`** (major refactor)
   - Regime detection now uses expanding-window medians (causal calibration)
   - Strategy selector evaluates candidates with shifted positions (causal returns)
   - Sentiment-filtered ensemble and RL sizing both use causal execution
   - Evaluation metrics computed from net returns with dual Sharpe keys
   - All functions documented with causality guarantees

### Test Suite

3. **`tests/test_phase2_3_causal.py`** (new file, 7 tests)
   - Comprehensive coverage of causal fixes
   - Synthetic OHLC fixtures for deterministic testing
   - Integration tests for all strategies

---

## Reuse of Locked Modules

Per audit requirements, the following functions from `week1_macd_refinement.py` are **reused** (not reimplemented):

- ✅ `load_data_file(path)` — validated CSV/Parquet OHLC loader with integrity checks
- ✅ `compute_macd_signal(close, fast, slow, signal)` — pure indicator computation

The Phase 2 MACD Crossover strategy imports and uses these directly:
```python
from week1_macd_refinement import load_data_file, compute_macd_signal
```

Fallback implementations are provided for standalone execution but the primary path reuses the locked causal engine.

---

## Limitations & Optimistic Assumptions (Documented)

The following limitations are explicitly flagged in code and reports:

1. **Short selling without borrow cost:** Modeled as frictionless (OPTIMISTIC). Real-world short selling incurs borrow fees, financing costs, and potential recalls.

2. **Close-to-close approximation:** Signals at close T earn the return from T to T+1, approximating "enter at next open." A more precise model would use intraday data or explicit open-price execution.

3. **In-sample regime selector performance:** The strategy selector reports in-sample diagnostics per regime. Production use requires walk-forward selection on prior history only (see `week1_macd_refinement.select_config_walk_forward()`).

4. **Synthetic PCR sentiment:** Phase 3 uses a price-action proxy for put/call ratio, not actual options data. Production would integrate CBOE or similar feeds.

These are documented in module docstrings and included in JSON report metadata under `limitations`.

---

## Verification Commands

### Run new causal tests only
```bash
CUDA_VISIBLE_DEVICES="" python3 -m pytest -q tests/test_phase2_3_causal.py -xvs
```

### Run full test suite (no regressions)
```bash
CUDA_VISIBLE_DEVICES="" timeout 400 python3 -m pytest -q tests
```

### Execute Phase 2 strategies on SPY data
```python
from phase2_quanttrading_classics import load_spy_data, run_all_strategies
df = load_spy_data()
results, bh_metrics = run_all_strategies(df)
```

### Execute Phase 3 analysis
```python
from phase3_advanced_features import load_data, run_phase3_analysis
df = load_data()
phase3_results = run_phase3_analysis(df)
```

---

## Audit Compliance Checklist

- ✅ **F01 (Look-ahead bias):** All signals shifted by 1 day before earning returns
- ✅ **Cost accounting:** Turnover-based costs charged causally on execution sessions
- ✅ **Sharpe key mismatch:** Dual keys (`sharpe` and `sharpe_ratio`) emitted for compatibility
- ✅ **Net-return volatility:** Sharpe computed from net (after-cost) returns, not gross
- ✅ **No fictitious zeros:** Undefined metrics return `None`, not 0
- ✅ **Causal regime detection:** Expanding-window calibration preserves earlier classifications
- ✅ **Causal strategy selector:** Candidate returns use shifted positions
- ✅ **Reuse locked modules:** `load_data_file()` and `compute_macd_signal()` imported, not reimplemented
- ✅ **Test coverage:** 7 new regression tests added; full suite passes (223/223)
- ✅ **Documentation:** Execution conventions and limitations clearly documented in code and reports

---

## Next Steps (Optional Enhancements)

While the causal fixes are complete, potential future improvements include:

1. **Intraday execution model:** Use open prices explicitly instead of close-to-close approximation.
2. **Borrow cost modeling:** Add realistic short-selling financing costs.
3. **Walk-forward selector:** Integrate out-of-sample regime-based strategy selection using `week1_macd_refinement.select_config_walk_forward()`.
4. **Real PCR data:** Replace synthetic sentiment proxy with actual options put/call ratios.
5. **Multi-asset expansion:** Extend Phase 2 strategies to the full universe (QQQ, IWM, AAPL, etc.) as outlined in audit step 7.

These are outside the scope of the current causal fix but would enhance realism and robustness.

---

## Conclusion

All P1 findings from audit 003 related to look-ahead bias have been resolved. Phase 2 and Phase 3 strategy evaluations now execute causally with proper cost accounting, net-return metrics, and undefined-safe Sharpe calculations. The fixes are thoroughly tested (7 new regression tests) and documented. The full test suite passes without regressions (223/223).

**Status:** ✅ READY FOR MERGE — Audit 003 Step 9 complete.
