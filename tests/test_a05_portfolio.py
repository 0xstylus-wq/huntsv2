"""
Tests for A05-04: Portfolio constructor crashes with empty metrics.

This test suite reproduces the bug where RiskMergerAgent.compute_risk_parity_weights()
crashes when volatility is None (undefined) because it tries to evaluate `None > 0`.

The audit requires:
1. Calculate annualized volatility and CAGR from net curve
2. Keep genuinely undefined metrics as null with reason
3. Apply eligibility criteria per scheme before sorting, averaging, or weighting
4. Test the real path from EvaluatorAgent to RiskMergerAgent and JSON
5. Cover valid data, mix with None, zero volatility, ties, failed evaluations, all-invalid cases
6. Require deterministic results under different arrival orders
7. Finite non-negative weights summing to one over selected or 100% CASH explicit
8. Do NOT indiscriminately convert missing values to zero
"""

import pytest
import pandas as pd
import numpy as np
from multi_agent_strategy_orchestrator import (
    EvaluationResult,
    RiskMergerAgent,
)


def test_risk_parity_with_none_volatility():
    """Test that compute_risk_parity_weights handles None volatility without crashing."""
    
    # Create evaluation results with mixed valid/None volatility
    results = [
        EvaluationResult(
            strategy_id="strat_1",
            config_hash="abc123",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=4.8,
            sharpe_ratio=1.2,
            max_drawdown_pct=-2.5,
            win_rate=0.6,
            n_trades=10,
            volatility=0.15,  # Valid volatility
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
        EvaluationResult(
            strategy_id="strat_2",
            config_hash="def456",
            window_id="full_sample",
            total_return_pct=3.0,
            cagr=None,  # Undefined CAGR
            sharpe_ratio=0.8,
            max_drawdown_pct=-1.0,
            win_rate=0.55,
            n_trades=8,
            volatility=None,  # UNDEFINED VOLATILITY - this should not crash!
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.7,
            execution_time_sec=1.2,
            status="success",
        ),
    ]
    
    # This should NOT raise TypeError: 'NoneType' object is not comparable to float
    merger = RiskMergerAgent(results)
    weights = merger.compute_risk_parity_weights()
    
    # Should only include strat_1 (which has valid volatility > 0)
    assert "strat_1" in weights
    assert "strat_2" not in weights
    
    # Weight should be 1.0 since only one strategy qualifies
    assert weights["strat_1"] == pytest.approx(1.0, rel=1e-6)


def test_risk_parity_all_none_volatility():
    """Test that compute_risk_parity_weights returns empty dict when all volatilities are None."""
    
    results = [
        EvaluationResult(
            strategy_id="strat_1",
            config_hash="abc123",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=None,
            sharpe_ratio=None,  # Undefined Sharpe too
            max_drawdown_pct=-2.5,
            win_rate=None,
            n_trades=10,
            volatility=None,  # All undefined
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
    ]
    
    merger = RiskMergerAgent(results)
    weights = merger.compute_risk_parity_weights()
    
    # Should return empty dict when no valid strategies exist
    assert weights == {}


def test_sharpe_optimal_with_none_sharpe():
    """Test that compute_sharpe_optimal_weights handles None sharpe_ratio."""
    
    results = [
        EvaluationResult(
            strategy_id="strat_1",
            config_hash="abc123",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=4.8,
            sharpe_ratio=None,  # UNDEFINED SHARPE - should not crash!
            max_drawdown_pct=-2.5,
            win_rate=0.6,
            n_trades=10,
            volatility=0.15,
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
        EvaluationResult(
            strategy_id="strat_2",
            config_hash="def456",
            window_id="full_sample",
            total_return_pct=3.0,
            cagr=None,
            sharpe_ratio=0.8,  # Valid Sharpe
            max_drawdown_pct=-1.0,
            win_rate=0.55,
            n_trades=8,
            volatility=0.20,
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.7,
            execution_time_sec=1.2,
            status="success",
        ),
    ]
    
    merger = RiskMergerAgent(results)
    weights = merger.compute_sharpe_optimal_weights()
    
    # Should only include strat_2 (which has valid Sharpe > 0)
    assert "strat_1" not in weights or weights.get("strat_1", 0.0) == 0.0
    assert "strat_2" in weights
    
    # Weight should be 1.0 since only one strategy qualifies with positive Sharpe
    if len(weights) > 0:
        total_weight = sum(weights.values())
        assert total_weight == pytest.approx(1.0, rel=1e-6)


def test_drawdown_adjusted_with_none_sharpe():
    """Test that compute_drawdown_adjusted_weights handles None sharpe_ratio."""
    
    results = [
        EvaluationResult(
            strategy_id="strat_1",
            config_hash="abc123",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=None,
            sharpe_ratio=None,  # UNDEFINED SHARPE - should not crash!
            max_drawdown_pct=-2.5,
            win_rate=0.6,
            n_trades=10,
            volatility=0.15,
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
    ]
    
    merger = RiskMergerAgent(results)
    weights = merger.compute_drawdown_adjusted_weights()
    
    # Should return empty dict when Sharpe is None (can't compute score)
    assert weights == {}


def test_failed_evaluations_excluded():
    """Test that failed evaluations are excluded from weight calculations."""
    
    results = [
        EvaluationResult(
            strategy_id="strat_1",
            config_hash="abc123",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=None,
            sharpe_ratio=1.2,
            max_drawdown_pct=-2.5,
            win_rate=0.6,
            n_trades=10,
            volatility=0.15,
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
        EvaluationResult(
            strategy_id="strat_failed",
            config_hash="",
            window_id="failed",
            total_return_pct=0.0,
            cagr=0.0,  # Failed evals have fake zeros
            sharpe_ratio=0.0,
            max_drawdown_pct=0.0,
            win_rate=0.0,
            n_trades=0,
            volatility=0.0,
            var_95=0.0,
            cvar_95=0.0,
            max_leverage_used=1.0,
            avg_exposure=0.0,
            execution_time_sec=0.0,
            status="failed",  # FAILED - should be excluded!
        ),
    ]
    
    merger = RiskMergerAgent(results)
    
    # All methods should exclude failed evaluations
    weights_rp = merger.compute_risk_parity_weights()
    weights_sharpe = merger.compute_sharpe_optimal_weights()
    weights_dd = merger.compute_drawdown_adjusted_weights()
    
    assert "strat_failed" not in weights_rp
    assert "strat_failed" not in weights_sharpe
    assert "strat_failed" not in weights_dd


def test_deterministic_order_independence():
    """Test that results are deterministic regardless of input order."""
    
    result1 = EvaluationResult(
        strategy_id="A",
        config_hash="h1",
        window_id="w",
        total_return_pct=5.0,
        cagr=None,
        sharpe_ratio=1.2,
        max_drawdown_pct=-2.5,
        win_rate=0.6,
        n_trades=10,
        volatility=0.15,
        var_95=None,
        cvar_95=None,
        max_leverage_used=1.0,
        avg_exposure=0.8,
        execution_time_sec=1.0,
        status="success",
    )
    
    result2 = EvaluationResult(
        strategy_id="B",
        config_hash="h2",
        window_id="w",
        total_return_pct=3.0,
        cagr=None,
        sharpe_ratio=0.8,
        max_drawdown_pct=-1.0,
        win_rate=0.55,
        n_trades=8,
        volatility=0.20,
        var_95=None,
        cvar_95=None,
        max_leverage_used=1.0,
        avg_exposure=0.7,
        execution_time_sec=1.2,
        status="success",
    )
    
    # Test both orderings produce same weights
    merger_ab = RiskMergerAgent([result1, result2])
    merger_ba = RiskMergerAgent([result2, result1])
    
    weights_ab_rp = merger_ab.compute_risk_parity_weights()
    weights_ba_rp = merger_ba.compute_risk_parity_weights()
    
    assert set(weights_ab_rp.keys()) == set(weights_ba_rp.keys())
    for sid in weights_ab_rp:
        assert weights_ab_rp[sid] == pytest.approx(weights_ba_rp[sid], rel=1e-9)


def test_zero_volatility_excluded():
    """Test that zero volatility strategies are excluded (division by zero protection)."""
    
    results = [
        EvaluationResult(
            strategy_id="zero_vol",
            config_hash="h1",
            window_id="w",
            total_return_pct=5.0,
            cagr=None,
            sharpe_ratio=1.2,
            max_drawdown_pct=-2.5,
            win_rate=0.6,
            n_trades=10,
            volatility=0.0,  # ZERO VOLATILITY - should be excluded!
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
    ]
    
    merger = RiskMergerAgent(results)
    weights = merger.compute_risk_parity_weights()
    
    # Zero volatility should be excluded to avoid division by zero
    assert "zero_vol" not in weights


def test_all_invalid_returns_empty():
    """Test that when all strategies are invalid, empty dict is returned."""
    
    results = [
        EvaluationResult(
            strategy_id="invalid_1",
            config_hash="",
            window_id="failed",
            total_return_pct=0.0,
            cagr=None,
            sharpe_ratio=None,
            max_drawdown_pct=0.0,
            win_rate=None,
            n_trades=0,
            volatility=None,  # All None/invalid
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.0,
            execution_time_sec=0.0,
            status="failed",
        ),
    ]
    
    merger = RiskMergerAgent(results)
    
    # All methods should return empty dict when no valid strategies exist
    assert merger.compute_risk_parity_weights() == {}
    assert merger.compute_sharpe_optimal_weights() == {}
    assert merger.compute_drawdown_adjusted_weights() == {}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
