"""Tests for audit 003 step 9: causal fixes in phase2/phase3 modules.

Covers:
- Look-ahead bias eliminated via position shift (F01)
- Sharpe computed from NET returns differs from gross when costs > 0
- Regime classification is causal (appending future data preserves earlier labels)
- No fictitious zero Sharpe (undefined -> None, not 0.0)
"""

import numpy as np
import pandas as pd
import pytest


# ─────────────────────────────────────────────
# Synthetic OHLC fixture for deterministic tests
# ─────────────────────────────────────────────

@pytest.fixture
def synthetic_ohlc():
    """Minimal synthetic dataset with clear up/down patterns."""
    dates = pd.date_range("2020-01-01", periods=60, freq="D")
    # Simple zigzag: 30 days up, 30 days down (creates momentum/mean-rev signals)
    close = np.concatenate([np.linspace(100, 130, 30), np.linspace(130, 100, 30)])
    df = pd.DataFrame({
        "Open": close * 0.99,
        "High": close * 1.02,
        "Low": close * 0.98,
        "Close": close,
    }, index=dates)
    return df


# ─────────────────────────────────────────────
# Test: look-ahead bias eliminated (F01 fix)
# ─────────────────────────────────────────────

def test_signal_shifted_before_earning_returns():
    """A signal at close t must NOT earn the return of day t (F01 fix)."""
    from phase2_quanttrading_classics import causal_positions_from_signals, evaluate_causal_strategy

    # Create a simple dataset where we can trace exactly which returns are earned.
    dates = pd.date_range("2020-01-01", periods=5, freq="D")
    close = [100, 105, 110, 108, 112]  # up, up, down, up

    df = pd.DataFrame({
        "Open": close,
        "High": [c * 1.02 for c in close],
        "Low": [c * 0.98 for c in close],
        "Close": close,
    }, index=dates)

    # Create a signal: go long ONLY on day 1 (index 1).
    # A non-causal backtest would earn the return of day 1 itself.
    # A causal backtest must NOT earn that return; it earns day 2's return instead.
    targets = pd.Series([0, 1, 0, 0, 0], index=df.index)

    ev = evaluate_causal_strategy(df, targets, cost_bps=0.0)  # zero costs for clarity

    positions_executed = ev["positions_executed"]
    gross_returns = ev["gross_returns"]

    # The position on day t is the target from day t-1 (shifted by 1).
    assert positions_executed.iloc[0] == 0, "Day 0 has no prior signal"
    assert positions_executed.iloc[1] == targets.iloc[0], "Day 1 uses day 0's target"
    assert positions_executed.iloc[2] == targets.iloc[1], "Day 2 uses day 1's target (the long)"
    assert positions_executed.iloc[3] == targets.iloc[2], "Day 3 uses day 2's target"

    # The signal was long on day 1, so it should earn the return from day 1 to day 2.
    daily_returns = df["Close"].pct_change()
    ret_day1_to_2 = float(daily_returns.iloc[2])  # (110 -> 108) / 110

    # Gross return on day 2 should be exactly that one-day return.
    assert abs(float(gross_returns.iloc[2]) - ret_day1_to_2) < 1e-9, (
        f"Day 2 gross {gross_returns.iloc[2]} should equal day 1→2 return {ret_day1_to_2}")

    # Crucially: the signal on day 1 must NOT earn day 0→1's return.
    ret_day0_to_1 = float(daily_returns.iloc[1])  # (100 -> 105) / 100
    assert abs(float(gross_returns.iloc[1])) < 1e-9, (
        f"Day 1 gross {gross_returns.iloc[1]} should be ~0 (signal not yet active), "
        f"not the day 0→1 return {ret_day0_to_1}")

    # Compare to a NON-causal version that would use same-day signals.
    non_causal_gross = daily_returns * targets
    cum_non_causal = float((1 + non_causal_gross.fillna(0)).prod() - 1)
    cum_causal = float((1 + gross_returns).prod() - 1)

    # The non-causal version earns day 0→1's return (5%); causal does not.
    assert cum_non_causal > cum_causal, (
        f"Non-causal {cum_non_causal:.4f} should exceed causal {cum_causal:.4f}")


# ─────────────────────────────────────────────
# Test: Sharpe from net returns differs from gross when costs > 0
# ─────────────────────────────────────────────

def test_sharpe_net_differs_from_gross_with_costs(synthetic_ohlc):
    """Volatility and Sharpe computed from NET returns, not gross."""
    from phase2_quanttrading_classics import causal_positions_from_signals, evaluate_causal_strategy

    # Use a simple alternating signal to generate turnover.
    targets = pd.Series([1 if i % 3 == 0 else -1 for i in range(len(synthetic_ohlc))],
                        index=synthetic_ohlc.index)
    ev = evaluate_causal_strategy(synthetic_ohlc, targets, cost_bps=5.0)

    # Recompute gross and net Sharpe manually to verify they differ.
    daily_returns = synthetic_ohlc["Close"].pct_change().fillna(0.0)
    positions_executed = ev["positions_executed"]  # already shifted by 1 day

    gross_ret = daily_returns * positions_executed
    net_ret = ev["net_returns"]

    std_gross = float(np.std(gross_ret))
    std_net = float(np.std(net_ret))
    sharpe_gross = (float(np.mean(gross_ret)) / std_gross * np.sqrt(252) if std_gross > 0 else None)
    sharpe_net = ev["sharpe_ratio"]

    # With non-zero costs, net Sharpe must differ from gross.
    assert sharpe_net is not None and sharpe_gross is not None, "Both Sharpes should be defined"
    assert abs(sharpe_net - sharpe_gross) > 1e-6, (
        f"Net Sharpe {sharpe_net} must differ from gross {sharpe_gross} when costs > 0")


# ─────────────────────────────────────────────
# Test: regime classification is causal (no future peeking)
# ─────────────────────────────────────────────

def test_regime_classification_preserved_when_appending_data(synthetic_ohlc):
    """Appending more historical data does NOT change earlier regime labels."""
    from phase3_advanced_features import detect_market_regimes

    # Detect regimes on the first 40 days.
    df_short = synthetic_ohlc.iloc[:40]
    regimes_short = detect_market_regimes(df_short, n_clusters=3)

    # Now append 20 more days and re-detect.
    regimes_full = detect_market_regimes(synthetic_ohlc, n_clusters=3)

    # The first 40 classifications must be IDENTICAL (causal calibration).
    common_dates = regimes_short.index.intersection(regimes_full.index)
    assert len(common_dates) > 0, "Must have overlapping dates"

    for date in common_dates:
        label_short = regimes_short.loc[date]
        label_full = regimes_full.loc[date]
        assert label_short == label_full, (
            f"Regime at {date} changed from {label_short} to {label_full} "
            f"when future data was appended — violates causality")


# ─────────────────────────────────────────────
# Test: no fictitious zero Sharpe (undefined -> None)
# ─────────────────────────────────────────────

def test_undefined_sharpe_returns_none_not_zero():
    """When volatility is zero, Sharpe must be None, not a fictitious 0."""
    from phase2_quanttrading_classics import compute_metrics

    # Constant returns -> std = 0 -> Sharpe undefined.
    flat_returns = pd.Series([0.0] * 10)
    metrics = compute_metrics(flat_returns, cost_bps=5.0)

    assert metrics["sharpe_ratio"] is None, "Undefined Sharpe must be None, not 0"
    assert metrics["sharpe"] is None, "Legacy 'sharpe' key must also be None"


def test_sharpe_key_dual_contract():
    """Metrics emit BOTH 'sharpe' and 'sharpe_ratio' with the same value."""
    from phase2_quanttrading_classics import compute_metrics

    # Non-zero volatility -> Sharpe defined.
    returns = pd.Series([0.01, -0.005, 0.015, -0.01] * 10)
    metrics = compute_metrics(returns, cost_bps=5.0)

    assert "sharpe_ratio" in metrics and "sharpe" in metrics, (
        "Both keys must be present for backward compatibility")
    assert metrics["sharpe_ratio"] == metrics["sharpe"], (
        "Dual keys must have the same value")


# ─────────────────────────────────────────────
# Integration: phase2 strategies run without error and produce valid JSON
# ─────────────────────────────────────────────

def test_phase2_strategies_produce_valid_results(synthetic_ohlc):
    """All 5 phase2 strategies execute causally and return valid metrics."""
    from phase2_quanttrading_classics import (
        pairs_trading_strategy, london_breakout_strategy,
        bollinger_bands_mean_reversion, macd_crossover_strategy, rsi_divergence_strategy,
    )

    strategies = [
        pairs_trading_strategy,
        london_breakout_strategy,
        bollinger_bands_mean_reversion,
        macd_crossover_strategy,
        rsi_divergence_strategy,
    ]

    for strat_func in strategies:
        result = strat_func(synthetic_ohlc)

        # Must have required keys.
        assert "strategy_name" in result
        assert "total_return_pct" in result
        assert "sharpe_ratio" in result  # new key contract (not 'sharpe')

        # Sharpe can be None but must not be NaN or inf.
        sharpe = result["sharpe_ratio"]
        if sharpe is not None:
            assert np.isfinite(sharpe), f"Sharpe {sharpe} is not finite"


def test_phase3_regime_and_selector_run(synthetic_ohlc):
    """Phase3 regime detection and selector execute without error."""
    from phase3_advanced_features import detect_market_regimes, ml_strategy_selector

    regimes = detect_market_regimes(synthetic_ohlc, n_clusters=3)
    assert len(regimes) > 0, "Must detect at least one regime"

    perf = ml_strategy_selector(synthetic_ohlc, regimes)
    assert isinstance(perf, dict), "Selector must return a dict"
    for regime_id in sorted(regimes.unique()):
        assert int(regime_id) in perf, f"Regime {regime_id} missing from selector output"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
