"""
Exact reproduction of A05-04 bug scenario from audit document.

This test demonstrates the specific case mentioned in the audit:
"La evaluación devuelve Sharpe 0,6799 y volatilidad ausente. 
RiskMergerAgent evalúa `None > 0` y lanza TypeError."

Translation: "The evaluation returns Sharpe 0.6799 and missing volatility.
RiskMergerAgent evaluates `None > 0` and raises TypeError."
"""

import pytest
from multi_agent_strategy_orchestrator import (
    EvaluationResult,
    RiskMergerAgent,
)


def test_audit_exact_scenario():
    """Reproduce the exact scenario from audit A05-04."""
    
    # Create a result with Sharpe 0.6799 and None volatility (as described in audit)
    results = [
        EvaluationResult(
            strategy_id="faa24c2dbd1d6ddb",  # Config hash from audit
            config_hash="faa24c2dbd1d6ddb",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=None,
            sharpe_ratio=0.6799,  # Exact value from audit
            max_drawdown_pct=-2.5,
            win_rate=0.6,
            n_trades=10,
            volatility=None,  # MISSING VOLATILITY - this was the bug!
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
    ]
    
    # This should NOT raise: TypeError: '>' not supported between instances of 'NoneType' and 'int'
    merger = RiskMergerAgent(results)
    
    # Before fix, this would crash at line 496: if r.status == "success" and r.volatility > 0
    weights = merger.compute_risk_parity_weights()
    
    # Should return empty dict since volatility is None (not eligible for risk parity)
    assert weights == {}
    
    # But Sharpe optimal should work fine since Sharpe is defined
    sharpe_weights = merger.compute_sharpe_optimal_weights()
    assert "faa24c2dbd1d6ddb" in sharpe_weights
    assert sharpe_weights["faa24c2dbd1d6ddb"] == pytest.approx(1.0, rel=1e-6)


def test_mixed_scenario_from_audit():
    """Test mixed scenario with multiple strategies as would occur in real pipeline."""
    
    results = [
        # Strategy with valid everything
        EvaluationResult(
            strategy_id="valid_strategy",
            config_hash="hash_valid",
            window_id="full_sample",
            total_return_pct=8.0,
            cagr=7.5,
            sharpe_ratio=1.5,
            max_drawdown_pct=-3.0,
            win_rate=0.65,
            n_trades=12,
            volatility=0.18,
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.85,
            execution_time_sec=1.1,
            status="success",
        ),
        
        # Strategy with missing volatility (the audit case)
        EvaluationResult(
            strategy_id="faa24c2dbd1d6ddb",
            config_hash="faa24c2dbd1d6ddb",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=None,
            sharpe_ratio=0.6799,  # From audit
            max_drawdown_pct=-2.5,
            win_rate=0.6,
            n_trades=10,
            volatility=None,  # Missing - this was the bug!
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.8,
            execution_time_sec=1.0,
            status="success",
        ),
        
        # Another valid strategy
        EvaluationResult(
            strategy_id="another_valid",
            config_hash="hash_another",
            window_id="full_sample",
            total_return_pct=6.0,
            cagr=5.8,
            sharpe_ratio=1.2,
            max_drawdown_pct=-2.0,
            win_rate=0.62,
            n_trades=11,
            volatility=0.22,
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.75,
            execution_time_sec=0.95,
            status="success",
        ),
    ]
    
    merger = RiskMergerAgent(results)
    
    # Risk parity should only include strategies with valid volatility
    rp_weights = merger.compute_risk_parity_weights()
    assert "valid_strategy" in rp_weights
    assert "another_valid" in rp_weights
    assert "faa24c2dbd1d6ddb" not in rp_weights  # Excluded due to None volatility
    
    # Weights should sum to 1.0
    if rp_weights:
        total = sum(rp_weights.values())
        assert abs(total - 1.0) < 1e-9
    
    # Sharpe optimal should include all strategies with valid Sharpe
    sharpe_weights = merger.compute_sharpe_optimal_weights()
    assert "valid_strategy" in sharpe_weights
    assert "another_valid" in sharpe_weights
    assert "faa24c2dbd1d6ddb" in sharpe_weights  # Included because Sharpe is defined
    
    # All weights should sum to 1.0
    if sharpe_weights:
        total = sum(sharpe_weights.values())
        assert abs(total - 1.0) < 1e-9


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
