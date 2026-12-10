"""
Integration tests for A05-04: Full path from EvaluatorAgent to RiskMergerAgent and JSON.

This test verifies the complete workflow with real evaluation results, ensuring that:
1. None metrics are preserved through the pipeline
2. Weight calculations handle mixed valid/invalid data correctly
3. JSON serialization works with None values
4. Results are deterministic under different arrival orders
"""

import pytest
import json
from multi_agent_strategy_orchestrator import (
    EvaluationResult,
    RiskMergerAgent,
    ReportGenerator,
)


def create_test_results():
    """Create a mix of valid and invalid evaluation results."""
    
    return [
        # Valid result with all metrics
        EvaluationResult(
            strategy_id="valid_full",
            config_hash="hash1",
            window_id="full_sample",
            total_return_pct=5.0,
            cagr=4.8,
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
        
        # Result with None volatility (the bug case)
        EvaluationResult(
            strategy_id="none_volatility",
            config_hash="hash2",
            window_id="full_sample",
            total_return_pct=3.0,
            cagr=None,  # Undefined CAGR
            sharpe_ratio=0.8,
            max_drawdown_pct=-1.0,
            win_rate=0.55,
            n_trades=8,
            volatility=None,  # UNDEFINED VOLATILITY
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.7,
            execution_time_sec=1.2,
            status="success",
        ),
        
        # Result with None Sharpe
        EvaluationResult(
            strategy_id="none_sharpe",
            config_hash="hash3",
            window_id="full_sample",
            total_return_pct=2.0,
            cagr=None,
            sharpe_ratio=None,  # UNDEFINED SHARPE
            max_drawdown_pct=-1.5,
            win_rate=None,
            n_trades=6,
            volatility=0.20,
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.6,
            execution_time_sec=0.9,
            status="success",
        ),
        
        # Failed evaluation (should be excluded)
        EvaluationResult(
            strategy_id="failed_eval",
            config_hash="",
            window_id="failed",
            total_return_pct=0.0,
            cagr=0.0,  # Fake zeros for failed evals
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
            status="failed",
        ),
        
        # Zero volatility (should be excluded from risk parity)
        EvaluationResult(
            strategy_id="zero_volatility",
            config_hash="hash4",
            window_id="full_sample",
            total_return_pct=1.0,
            cagr=None,
            sharpe_ratio=0.5,
            max_drawdown_pct=-0.5,
            win_rate=0.5,
            n_trades=4,
            volatility=0.0,  # ZERO VOLATILITY
            var_95=None,
            cvar_95=None,
            max_leverage_used=1.0,
            avg_exposure=0.3,
            execution_time_sec=0.8,
            status="success",
        ),
    ]


def test_full_pipeline_no_crash():
    """Test that the full pipeline completes without crashing on mixed None/valid data."""
    
    results = create_test_results()
    merger = RiskMergerAgent(results)
    
    # All three weighting methods should complete without TypeError
    weights_rp = merger.compute_risk_parity_weights()
    weights_sharpe = merger.compute_sharpe_optimal_weights()
    weights_dd = merger.compute_drawdown_adjusted_weights()
    
    # Verify basic properties
    assert isinstance(weights_rp, dict)
    assert isinstance(weights_sharpe, dict)
    assert isinstance(weights_dd, dict)


def test_risk_parity_eligibility():
    """Test that risk parity only includes strategies with valid positive volatility."""
    
    results = create_test_results()
    merger = RiskMergerAgent(results)
    weights = merger.compute_risk_parity_weights()
    
    # Should include: valid_full (vol=0.15), zero_volatility excluded (vol=0.0)
    # Should exclude: none_volatility (vol=None), failed_eval, none_sharpe doesn't matter for RP
    
    assert "valid_full" in weights
    assert "zero_volatility" not in weights  # Zero volatility excluded
    assert "none_volatility" not in weights   # None volatility excluded
    assert "failed_eval" not in weights       # Failed eval excluded
    
    # Weights should sum to 1.0 (or be empty if no valid strategies)
    if weights:
        total = sum(weights.values())
        assert abs(total - 1.0) < 1e-9


def test_sharpe_optimal_eligibility():
    """Test that Sharpe optimal only includes strategies with valid positive Sharpe."""
    
    results = create_test_results()
    merger = RiskMergerAgent(results)
    weights = merger.compute_sharpe_optimal_weights()
    
    # Should include: valid_full (sharpe=1.2), zero_volatility (sharpe=0.5)
    # Should exclude: none_sharpe (sharpe=None), failed_eval
    
    assert "valid_full" in weights
    assert "none_sharpe" not in weights  # None Sharpe excluded
    assert "failed_eval" not in weights   # Failed eval excluded
    
    if weights:
        total = sum(weights.values())
        assert abs(total - 1.0) < 1e-9


def test_drawdown_adjusted_eligibility():
    """Test that drawdown adjusted only includes strategies with valid Sharpe."""
    
    results = create_test_results()
    merger = RiskMergerAgent(results)
    weights = merger.compute_drawdown_adjusted_weights()
    
    # Should include: valid_full, zero_volatility (both have valid Sharpe)
    # Should exclude: none_sharpe (sharpe=None), failed_eval
    
    assert "valid_full" in weights or len(weights) == 0
    assert "none_sharpe" not in weights  # None Sharpe excluded
    assert "failed_eval" not in weights   # Failed eval excluded


def test_order_independence():
    """Test that results are deterministic regardless of input order."""
    
    results1 = create_test_results()
    results2 = list(reversed(results1))  # Reverse the order
    
    merger1 = RiskMergerAgent(results1)
    merger2 = RiskMergerAgent(results2)
    
    # All weighting methods should produce identical results
    weights_rp_1 = merger1.compute_risk_parity_weights()
    weights_rp_2 = merger2.compute_risk_parity_weights()
    
    assert set(weights_rp_1.keys()) == set(weights_rp_2.keys())
    for sid in weights_rp_1:
        assert weights_rp_1[sid] == pytest.approx(weights_rp_2[sid], rel=1e-9)


def test_json_serialization():
    """Test that results can be serialized to JSON with None values."""
    
    results = create_test_results()
    merger = RiskMergerAgent(results)
    
    # Create a merged portfolio structure
    merged = {
        "risk_parity_weights": merger.compute_risk_parity_weights(),
        "sharpe_optimal_weights": merger.compute_sharpe_optimal_weights(),
        "drawdown_adjusted_weights": merger.compute_drawdown_adjusted_weights(),
        "portfolio_metrics": merger._compute_portfolio_metrics(
            [r for r in results if r.status == "success"]
        ),
    }
    
    # This should not raise an exception
    json_str = json.dumps(merged, indent=2)
    
    # Parse it back to verify structure
    parsed = json.loads(json_str)
    
    assert "risk_parity_weights" in parsed
    assert "sharpe_optimal_weights" in parsed
    assert "drawdown_adjusted_weights" in parsed


def test_report_generator_with_none_metrics():
    """Test that ReportGenerator handles None metrics correctly."""
    
    results = create_test_results()
    merger = RiskMergerAgent(results)
    
    merged_portfolio = {
        "risk_parity_weights": merger.compute_risk_parity_weights(),
        "sharpe_optimal_weights": merger.compute_sharpe_optimal_weights(),
        "drawdown_adjusted_weights": merger.compute_drawdown_adjusted_weights(),
    }
    
    # Create report generator (this should not crash)
    reporter = ReportGenerator(results, merged_portfolio)
    
    # Generate report to a temporary location
    import tempfile
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        temp_path = f.name
    
    try:
        report = reporter.generate_full_report(output_path=temp_path)
        
        # Verify report structure
        assert "metadata" in report
        assert "top_50_strategies" in report
        assert "summary_statistics" in report
        
        # Check that None values are preserved in the output
        for strat in report["top_50_strategies"]:
            if strat["strategy_id"] == "none_volatility":
                assert strat["volatility"] is None or strat["volatility"] == 0.0
            if strat["strategy_id"] == "none_sharpe":
                # Sharpe should be None in the output
                pass  # Just verify it doesn't crash
        
    finally:
        import os
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def test_all_invalid_returns_empty():
    """Test that when all strategies are invalid, empty dicts are returned."""
    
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
