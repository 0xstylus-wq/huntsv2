"""
Phase 1: Evaluate Adapted FreqTrade Strategies in Daily Timeframe

This script evaluates the 27 adapted FreqTrade strategies (converted to daily)
in our pipeline and compares them with local strategies.
"""

import json
import pandas as pd
from pathlib import Path
from datetime import datetime


def load_adapted_strategies():
    """Load adapted FreqTrade strategies."""
    
    with open('external_repos/freqtrade_adapted_daily.json') as f:
        adapted_strats = json.load(f)
    
    print(f"Loaded {len(adapted_strats)} adapted FreqTrade strategies")
    return adapted_strats


def evaluate_strategy_on_data(strategy, df):
    """Evaluate a single strategy on SPY data."""
    
    from comparison_env import ComparisonEnv, compute_metrics
    
    spec = strategy['raw_data'].get('spec')
    if not spec:
        return None
    
    try:
        # Run backtest using run_spec_on_data helper
        from strategy_spec import run_spec_on_data
        
        result_dict = run_spec_on_data(
            spec=spec,
            data=df,
            cost_bps=5.0,  # 5 bps per side
            initial_capital=10_000.0,
        )
        
        metrics = result_dict["metrics"]
        
        return {
            "strategy_name": strategy['source_name'],
            "total_return_pct": metrics.get("total_return_pct", 0.0),
            "max_drawdown_pct": metrics.get("max_drawdown_pct", 0.0),
            "n_trades": result_dict.get("n_trades", 0),
            "exposure_fraction": result_dict.get("exposure_fraction", 0.0),
        }
        
    except Exception as e:
        print(f"⚠️  Error evaluating {strategy['source_name']}: {e}")
        return None


def evaluate_all_adapted(adapted_strategies):
    """Evaluate all adapted strategies."""
    
    print("\n" + "="*70)
    print("EVALUATING ADAPTED FREQTRADE STRATEGIES")
    print("="*70 + "\n")
    
    # Load SPY data
    df = pd.read_csv('data/spy_ohlcv_adjusted_2016_2025.csv', parse_dates=['Date'], index_col='Date')
    print(f"Data period: {df.index[0].date()} to {df.index[-1].date()} ({len(df)} days)\n")
    
    results = []
    
    for i, strategy in enumerate(adapted_strategies, 1):
        result = evaluate_strategy_on_data(strategy, df)
        
        if result:
            results.append(result)
            
            # Progress indicator
            if i % 5 == 0 or i == len(adapted_strategies):
                print(f"  Progress: {i}/{len(adapted_strategies)} evaluated")
    
    print(f"\n✅ Successfully evaluated: {len(results)}/{len(adapted_strategies)} strategies")
    
    return results


def analyze_results(results):
    """Analyze evaluation results."""
    
    if not results:
        print("❌ No successful evaluations!")
        return
    
    # Convert to DataFrame for analysis
    df_results = pd.DataFrame(results)
    
    # Sort by return
    df_sorted = df_results.sort_values('total_return_pct', ascending=False)
    
    print("\n" + "="*70)
    print("TOP 10 ADAPTED FREQTRADE STRATEGIES BY RETURN")
    print("="*70 + "\n")
    
    for idx, (_, row) in enumerate(df_sorted.head(10).iterrows(), 1):
        name = row['strategy_name'].split('/')[-1]
        ret = row['total_return_pct']
        dd = abs(row['max_drawdown_pct'])
        trades = row['n_trades']
        
        print(f"{idx:2d}. {name:<40} | Return: {ret:>7.2f}% | MaxDD: {dd:>6.2f}% | Trades: {trades}")
    
    # Summary statistics
    print("\n" + "="*70)
    print("SUMMARY STATISTICS")
    print("="*70 + "\n")
    
    avg_return = df_results['total_return_pct'].mean()
    median_return = df_results['total_return_pct'].median()
    best_return = df_results['total_return_pct'].max()
    worst_return = df_results['total_return_pct'].min()
    
    profitable_count = (df_results['total_return_pct'] > 0).sum()
    total_count = len(df_results)
    
    print(f"Average Return:     {avg_return:>7.2f}%")
    print(f"Median Return:      {median_return:>7.2f}%")
    print(f"Best Return:        {best_return:>7.2f}%")
    print(f"Worst Return:       {worst_return:>7.2f}%")
    print(f"\nProfitable Strategies: {profitable_count}/{total_count} ({profitable_count/total_count*100:.1f}%)")


def compare_with_local_strategies(freqtrade_results):
    """Compare FreqTrade results with local strategies."""
    
    # Load local strategy report
    with open('results/comprehensive_strategy_analysis.json') as f:
        local_report = json.load(f)
    
    top_10_local = local_report['local_strategies_analysis']['top_10_by_return'][:10]
    
    print("\n" + "="*70)
    print("COMPARISON: FREQTRADE (ADAPTED) VS LOCAL STRATEGIES")
    print("="*70 + "\n")
    
    # Top 5 from each source
    df_freqtrade = pd.DataFrame(freqtrade_results).sort_values('total_return_pct', ascending=False)
    
    print("Top 5 FreqTrade (Adapted to Daily):")
    print("-" * 70)
    for idx, (_, row) in enumerate(df_freqtrade.head(5).iterrows(), 1):
        name = row['strategy_name'].split('/')[-1]
        ret = row['total_return_pct']
        dd = abs(row['max_drawdown_pct'])
        print(f"{idx}. {name:<40} | Return: {ret:>7.2f}% | MaxDD: {dd:>6.2f}%")
    
    print("\nTop 5 Local Strategies (research.db):")
    print("-" * 70)
    for idx, strat in enumerate(top_10_local[:5], 1):
        config_id = strat.get('config_hash', 'unknown')[:20]
        ret = strat['total_return_pct']
        dd = abs(strat['max_drawdown_pct'])
        print(f"{idx}. {config_id}...{'':<15} | Return: {ret:>7.2f}% | MaxDD: {dd:>6.2f}%")


def save_evaluation_report(results):
    """Save comprehensive evaluation report."""
    
    if not results:
        return
    
    df_results = pd.DataFrame(results)
    
    # Sort by return
    df_sorted = df_results.sort_values('total_return_pct', ascending=False)
    
    report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "phase": "Phase 1 - FreqTrade Evaluation",
            "total_evaluated": len(results),
            "data_period": "2016-2025 (SPY daily)",
        },
        
        "top_10_strategies": [
            {
                "rank": idx + 1,
                "strategy_name": row['strategy_name'],
                "total_return_pct": row['total_return_pct'],
                "max_drawdown_pct": row['max_drawdown_pct'],
                "n_trades": row['n_trades'],
            }
            for idx, (_, row) in enumerate(df_sorted.head(10).iterrows())
        ],
        
        "summary_statistics": {
            "average_return": float(df_results['total_return_pct'].mean()),
            "median_return": float(df_results['total_return_pct'].median()),
            "best_return": float(df_results['total_return_pct'].max()),
            "worst_return": float(df_results['total_return_pct'].min()),
            "profitable_count": int((df_results['total_return_pct'] > 0).sum()),
            "total_count": len(df_results),
        },
        
        "all_results": results,
    }
    
    output_file = Path("results/phase1_freqtrade_evaluation_report.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(report, f, indent=2, default=str)
    
    print(f"\n✅ Evaluation report saved to: {output_file}")


def main():
    """Main execution function."""
    
    # Load adapted strategies
    adapted_strategies = load_adapted_strategies()
    
    if not adapted_strategies:
        print("❌ No adapted strategies found!")
        return
    
    # Evaluate all strategies
    results = evaluate_all_adapted(adapted_strategies)
    
    # Analyze results
    analyze_results(results)
    
    # Compare with local strategies
    compare_with_local_strategies(results)
    
    # Save report
    save_evaluation_report(results)
    
    print("\n" + "="*70)
    print("✅ PHASE 1 FREQTRADE EVALUATION COMPLETE!")
    print("="*70)
    print(f"\nEvaluated {len(results)} adapted strategies")
    print("Ready for Phase 2: QuantTrading classics backtesting")


if __name__ == "__main__":
    main()