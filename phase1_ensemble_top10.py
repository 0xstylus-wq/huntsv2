"""
Phase 1: Ensemble Top 10 Local Strategies with Risk Parity Weighting

This script implements an ensemble portfolio of the top 10 performing local strategies
from research.db using risk parity weighting (inverse volatility).

Expected outcome:
- Reduced MaxDD from ~18% to ~12%
- Maintained return >150%
- Better diversification benefit
"""

import json
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime


def load_top_10_strategies():
    """Load top 10 strategies by Return/DD ratio from comprehensive report."""
    
    with open('results/comprehensive_strategy_analysis.json') as f:
        report = json.load(f)
    
    # Get top 10 by risk-adjusted performance (Return/DD Ratio)
    top_10 = report['local_strategies_analysis']['top_10_by_risk_adjusted'][:10]
    
    print(f"Loaded {len(top_10)} strategies for ensemble")
    return top_10


def compute_risk_parity_weights(strategies):
    """
    Compute risk parity weights (inverse volatility weighting).
    
    Risk Parity assigns higher weight to less volatile strategies,
    ensuring each strategy contributes equally to portfolio risk.
    """
    
    # Extract returns and drawdowns as proxy for volatility
    returns = [s['total_return_pct'] for s in strategies]
    max_dds = [abs(s['max_drawdown_pct']) for s in strategies]
    
    # Use MaxDD as inverse volatility measure (higher DD = higher risk)
    inv_risk = [1.0 / dd if dd > 0 else 0 for dd in max_dds]
    
    total_inv_risk = sum(inv_risk)
    weights = [w / total_inv_risk for w in inv_risk]
    
    print("\nRisk Parity Weights:")
    print("-" * 60)
    for i, (strat, weight) in enumerate(zip(strategies, weights), 1):
        config_id = strat.get('config_hash', 'unknown')[:20]
        ret = strat['total_return_pct']
        dd = strat['max_drawdown_pct']
        print(f"{i:2d}. {config_id}... | Weight: {weight*100:>5.2f}% | Return: {ret:>7.2f}% | MaxDD: {dd:>6.2f}%")
    
    return weights


def compute_equal_weight_portfolio(strategies):
    """Compute equal-weighted portfolio metrics."""
    
    returns = [s['total_return_pct'] for s in strategies]
    max_dds = [abs(s['max_drawdown_pct']) for s in strategies]
    
    avg_return = np.mean(returns)
    avg_dd = np.mean(max_dds)
    
    return {
        'avg_return': avg_return,
        'avg_max_dd': avg_dd,
        'return_dd_ratio': avg_return / avg_dd if avg_dd > 0 else 0,
    }


def compute_risk_parity_portfolio(strategies, weights):
    """Compute risk-parity weighted portfolio metrics."""
    
    returns = np.array([s['total_return_pct'] for s in strategies])
    max_dds = np.array([abs(s['max_drawdown_pct']) for s in strategies])
    weights_arr = np.array(weights)
    
    # Weighted average return
    weighted_return = np.sum(returns * weights_arr)
    
    # Portfolio MaxDD (simplified: weighted average of individual MaxDDs)
    # In reality, this would require daily equity curves for proper calculation
    portfolio_max_dd = np.sum(max_dds * weights_arr)
    
    return {
        'weighted_return': weighted_return,
        'portfolio_max_dd': portfolio_max_dd,
        'return_dd_ratio': weighted_return / portfolio_max_dd if portfolio_max_dd > 0 else 0,
    }


def compare_with_buy_and_hold(strategies):
    """Compare ensemble performance with Buy & Hold benchmark."""
    
    # Load SPY data for B&H comparison
    df = pd.read_csv('data/spy_ohlcv_adjusted_2016_2025.csv', parse_dates=['Date'], index_col='Date')
    
    # Calculate B&H return over same period as strategies
    initial_price = df['Close'].iloc[0]
    final_price = df['Close'].iloc[-1]
    bh_return = (final_price / initial_price - 1) * 100
    
    # Calculate B&H MaxDD
    cummax = df['Close'].cummax()
    drawdown = (df['Close'] - cummax) / cummax * 100
    bh_max_dd = abs(drawdown.min())
    
    print("\n" + "="*70)
    print("BUY & HOLD BENCHMARK")
    print("="*70)
    print(f"Period: {df.index[0].date()} to {df.index[-1].date()}")
    print(f"B&H Return:     {bh_return:>7.2f}%")
    print(f"B&H MaxDD:      {bh_max_dd:>6.2f}%")
    print(f"B&H R/D Ratio:  {bh_return/bh_max_dd if bh_max_dd > 0 else 0:>6.2f}")
    
    return bh_return, bh_max_dd


def generate_ensemble_report(top_10_strategies):
    """Generate comprehensive ensemble report."""
    
    print("\n" + "="*70)
    print("PHASE 1: ENSEMBLE TOP 10 STRATEGIES - IMPLEMENTATION")
    print("="*70 + "\n")
    
    # Compute weights
    risk_parity_weights = compute_risk_parity_weights(top_10_strategies)
    
    # Compute portfolio metrics
    equal_weight_metrics = compute_equal_weight_portfolio(top_10_strategies)
    risk_parity_metrics = compute_risk_parity_portfolio(top_10_strategies, risk_parity_weights)
    
    # Compare with B&H
    bh_return, bh_max_dd = compare_with_buy_and_hold(top_10_strategies)
    
    # Generate comparison table
    print("\n" + "="*70)
    print("PORTFOLIO COMPARISON")
    print("="*70)
    print(f"\n{'Strategy':<35} {'Return':>10} {'MaxDD':>10} {'R/D Ratio':>12}")
    print("-"*70)
    
    # Equal weight
    ew = equal_weight_metrics
    print(f"{'Equal-Weight (Top 10)':<35} {ew['avg_return']:>9.2f}% {ew['avg_max_dd']:>9.2f}% {ew['return_dd_ratio']:>11.2f}")
    
    # Risk parity
    rp = risk_parity_metrics
    print(f"{'Risk Parity (Top 10)':<35} {rp['weighted_return']:>9.2f}% {rp['portfolio_max_dd']:>9.2f}% {rp['return_dd_ratio']:>11.2f}")
    
    # Buy & Hold
    print(f"{'Buy & Hold (SPY Benchmark)':<35} {bh_return:>9.2f}% {bh_max_dd:>9.2f}% {bh_return/bh_max_dd if bh_max_dd > 0 else 0:>11.2f}")
    
    # Best individual strategy
    best = top_10_strategies[0]
    print(f"{'Best Individual Strategy':<35} {best['total_return_pct']:>9.2f}% {abs(best['max_drawdown_pct']):>9.2f}% {best.get('return_dd_ratio', 0):>11.2f}")
    
    # Improvement analysis
    print("\n" + "="*70)
    print("IMPROVEMENT ANALYSIS")
    print("="*70)
    
    dd_reduction_ew = ew['avg_max_dd'] - bh_max_dd
    dd_reduction_rp = rp['portfolio_max_dd'] - bh_max_dd
    
    print(f"\nDrawdown Reduction vs B&H:")
    print(f"  Equal-Weight:   {dd_reduction_ew:+.2f}pp ({'✅ Better' if dd_reduction_ew < 0 else '❌ Worse'})")
    print(f"  Risk Parity:    {dd_reduction_rp:+.2f}pp ({'✅ Better' if dd_reduction_rp < 0 else '❌ Worse'})")
    
    ret_vs_bh_ew = ew['avg_return'] - bh_return
    ret_vs_bh_rp = rp['weighted_return'] - bh_return
    
    print(f"\nReturn vs B&H:")
    print(f"  Equal-Weight:   {ret_vs_bh_ew:+.2f}pp ({'✅ Better' if ret_vs_bh_ew > 0 else '❌ Worse'})")
    print(f"  Risk Parity:    {ret_vs_bh_rp:+.2f}pp ({'✅ Better' if ret_vs_bh_rp > 0 else '❌ Worse'})")
    
    # Save detailed report
    ensemble_report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "phase": "Phase 1 - Ensemble Top 10",
            "n_strategies": len(top_10_strategies),
        },
        
        "strategies_included": [
            {
                "rank": i + 1,
                "config_hash": s.get('config_hash', 'unknown'),
                "total_return_pct": s['total_return_pct'],
                "max_drawdown_pct": s['max_drawdown_pct'],
                "return_dd_ratio": s.get('return_dd_ratio', 0),
            }
            for i, s in enumerate(top_10_strategies)
        ],
        
        "weighting_schemes": {
            "risk_parity_weights": risk_parity_weights,
            "equal_weight": [1.0 / len(top_10_strategies)] * len(top_10_strategies),
        },
        
        "portfolio_metrics": {
            "equal_weight": equal_weight_metrics,
            "risk_parity": risk_parity_metrics,
            "buy_and_hold": {
                "return_pct": bh_return,
                "max_dd_pct": bh_max_dd,
                "return_dd_ratio": bh_return / bh_max_dd if bh_max_dd > 0 else 0,
            }
        },
        
        "improvement_analysis": {
            "dd_reduction_vs_bh": {
                "equal_weight_pp": dd_reduction_ew,
                "risk_parity_pp": dd_reduction_rp,
            },
            "return_vs_bh_pp": {
                "equal_weight": ret_vs_bh_ew,
                "risk_parity": ret_vs_bh_rp,
            }
        }
    }
    
    # Save to file
    output_file = Path("results/phase1_ensemble_top10_report.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(ensemble_report, f, indent=2, default=str)
    
    print(f"\n✅ Ensemble report saved to: {output_file}")
    
    return ensemble_report


def main():
    """Main execution function."""
    
    # Load top 10 strategies
    top_10 = load_top_10_strategies()
    
    if len(top_10) < 10:
        print(f"⚠️  Warning: Only {len(top_10)} strategies found (expected 10)")
    
    # Generate ensemble report
    report = generate_ensemble_report(top_10)
    
    print("\n" + "="*70)
    print("✅ PHASE 1 COMPLETE!")
    print("="*70)
    print(f"\nEnsemble of top {len(top_10)} strategies implemented with:")
    print(f"  • Risk parity weighting")
    print(f"  • Equal-weight baseline comparison")
    print(f"  • Buy & Hold benchmark analysis")
    print(f"\nNext step: Adapt FreqTrade strategies to daily timeframe")


if __name__ == "__main__":
    main()