"""
Week 1: MACD Strategy Refinement & Cross-Validation

This script implements the immediate actions from our roadmap:
1. Test different MACD parameter sets (8/21/5, 12/26/9, 19/39/9)
2. Implement proper position management with stop-losses
3. Cross-validate on multiple assets (QQQ, IWM, sector ETFs)

Goal: Ensure MACD strategy is robust across different market conditions and not overfit to SPY.
"""

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
import json


def load_multi_asset_data():
    """Load data for multiple assets."""
    
    # List of available parquet files in data/daily/
    asset_files = list(Path('data/daily').glob('*_daily.parquet'))
    
    print(f"Found {len(asset_files)} asset data files:")
    for f in sorted(asset_files):
        print(f"   • {f.stem}")
    
    return asset_files


def compute_macd_strategy(df, fast_period=12, slow_period=26, signal_period=9):
    """Compute MACD crossover strategy with given parameters."""
    
    # Calculate EMAs  
    ema_fast = df['Close'].ewm(span=fast_period, adjust=False).mean()
    ema_slow = df['Close'].ewm(span=slow_period, adjust=False).mean()
    
    # MACD line and signal line
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()
    
    # Generate signals: Long when MACD > Signal, Short otherwise
    # Ensure we have full length series aligned with df.index
    position_array = np.where(macd_line.values > signal_line.values, 1, -1)
    positions = pd.Series(position_array, index=df.index)
    
    return positions, macd_line, signal_line


def compute_macd_with_stop_loss(df, fast_period=12, slow_period=26, signal_period=9, 
                                 stop_loss_pct=0.05):
    """
    Compute MACD strategy with proper position management including stop-losses.
    
    Features:
    - Entry on crossover signals
    - Stop-loss at specified percentage below entry price  
    - Trailing stop to protect profits
    """
    
    # Get base MACD positions
    macd_positions, macd_line, signal_line = compute_macd_strategy(
        df, fast_period, slow_period, signal_period
    )
    
    # Implement position management with stops
    managed_positions = []
    entry_price = None
    stop_loss_price = None
    trailing_stop_price = None
    
    for i in range(len(df)):
        current_price = df['Close'].iloc[i]
        desired_position = macd_positions.iloc[i]
        
        # Check if we should exit due to stop-loss or trailing stop
        if entry_price is not None:
            # Update trailing stop (move up only, never down)
            new_trailing_stop = current_price * (1 - stop_loss_pct)
            if trailing_stop_price is None or new_trailing_stop > trailing_stop_price:
                trailing_stop_price = new_trailing_stop
            
            # Check stop-loss conditions
            if desired_position == 0:  # Signal says exit
                managed_positions.append(0)
                entry_price = None
                stop_loss_price = None
                trailing_stop_price = None
                continue
                
            elif current_price <= stop_loss_price or current_price <= trailing_stop_price:
                # Stop triggered - force exit
                managed_positions.append(0)
                entry_price = None
                stop_loss_price = None  
                trailing_stop_price = None
                continue
        
        # Handle new entries or position changes
        if desired_position != 0 and entry_price is None:
            # New entry
            entry_price = current_price
            stop_loss_price = entry_price * (1 - stop_loss_pct)
            trailing_stop_price = stop_loss_price
            managed_positions.append(desired_position)
            
        elif desired_position == 0 and entry_price is not None:
            # Exit signal without hitting stops
            managed_positions.append(0)
            entry_price = None
            stop_loss_price = None
            trailing_stop_price = None
            
        else:
            # Hold current position or no action needed
            if len(managed_positions) > 0 and managed_positions[-1] != 0:
                managed_positions.append(managed_positions[-1])  # Continue holding
            else:
                managed_positions.append(0)
    
    return pd.Series(managed_positions[:len(df)], index=df.index)


def load_data_file(file_path):
    """Load data from CSV or Parquet file."""
    
    if str(file_path).endswith('.parquet'):
        return pd.read_parquet(file_path)
    else:  # CSV
        return pd.read_csv(file_path, parse_dates=['Date'], index_col='Date')


def evaluate_strategy_on_asset(asset_file, strategy_func, **kwargs):
    """Evaluate a strategy on a single asset."""
    
    df = load_data_file(asset_file)
    
    # Run strategy - ensure it returns Series with same index as df
    positions_result = strategy_func(df, **kwargs)
    
    # Handle case where function might return tuple (positions, macd_line, signal_line)
    if isinstance(positions_result, tuple):
        positions = positions_result[0]  # Take first element (positions)
    else:
        positions = positions_result
    
    # Ensure positions is a Series with correct index
    if not isinstance(positions, pd.Series):
        positions = pd.Series(positions, index=df.index)
    
    # Calculate returns - align indices properly  
    daily_returns = df['Close'].pct_change()
    strategy_returns = daily_returns * positions
    
    # Drop NaN values from first row for calculations
    valid_mask = ~np.isnan(strategy_returns)
    strategy_returns_valid = strategy_returns[valid_mask]
    
    if len(strategy_returns_valid) == 0:
        raise ValueError("No valid returns after filtering NaN")
    
    # Metrics on valid data only
    cumulative_return = (1 + strategy_returns_valid).prod() - 1
    
    cum_series = (1 + strategy_returns_valid).cumprod()
    running_max = cum_series.cummax()
    drawdown = (cum_series - running_max) / running_max
    max_drawdown = abs(drawdown.min())
    
    sharpe = np.mean(strategy_returns_valid) / np.std(strategy_returns_valid) * np.sqrt(252) if np.std(strategy_returns_valid) > 0 else 0
    
    # Count trades (position changes) - use original positions including NaN handling
    position_changes = np.abs(np.diff(positions.values)) > 0
    n_trades = int(np.sum(position_changes[~np.isnan(position_changes)]))
    
    return {
        "asset": asset_file.stem.replace('_daily', '').upper() if hasattr(asset_file, 'stem') else str(asset_file),
        "total_return_pct": cumulative_return * 100,
        "max_drawdown_pct": max_drawdown * 100,
        "sharpe_ratio": sharpe,
        "n_trades": n_trades,
        "return_dd_ratio": (cumulative_return * 100) / (max_drawdown * 100) if max_drawdown > 0 else 0,
    }


def test_macd_parameter_variations():
    """Test different MACD parameter sets on SPY."""
    
    print("\n" + "="*80)
    print("TESTING MACD PARAMETER VARIATIONS ON SPY")
    print("="*80 + "\n")
    
    # Load SPY data
    spy_file = Path('data/spy_ohlcv_adjusted_2016_2025.csv')
    df = pd.read_csv(spy_file, parse_dates=['Date'], index_col='Date')
    
    # Parameter variations to test
    param_sets = [
        {"name": "MACD(8, 21, 5)", "fast": 8, "slow": 21, "signal": 5},
        {"name": "MACD(12, 26, 9) - Standard", "fast": 12, "slow": 26, "signal": 9},
        {"name": "MACD(19, 39, 9)", "fast": 19, "slow": 39, "signal": 9},
    ]
    
    results = []
    
    for params in param_sets:
        print(f"\n📊 Testing {params['name']}...")
        
        result = evaluate_strategy_on_asset(
            spy_file, 
            compute_macd_strategy,
            fast_period=params['fast'],
            slow_period=params['slow'], 
            signal_period=params['signal']
        )
        
        results.append(result)
        
        print(f"   Return:     {result['total_return_pct']:>7.2f}%")
        print(f"   MaxDD:      {result['max_drawdown_pct']:>6.2f}%")
        print(f"   Sharpe:     {result['sharpe_ratio']:>6.3f}")
        print(f"   Trades:     {result['n_trades']}")
    
    return results


def test_macd_with_stop_loss():
    """Test MACD with proper stop-loss management."""
    
    print("\n" + "="*80)
    print("TESTING MACD WITH STOP-LOSS MANAGEMENT")
    print("="*80 + "\n")
    
    spy_file = Path('data/spy_ohlcv_adjusted_2016_2025.csv')
    
    # Test different stop-loss levels
    stop_loss_levels = [0.03, 0.05, 0.08]  # 3%, 5%, 8%
    
    results = []
    
    for sl_pct in stop_loss_levels:
        print(f"\n📊 Testing MACD(12,26,9) with {sl_pct*100:.0f}% stop-loss...")
        
        result = evaluate_strategy_on_asset(
            spy_file,
            compute_macd_with_stop_loss,
            fast_period=12,
            slow_period=26,
            signal_period=9,
            stop_loss_pct=sl_pct
        )
        
        results.append(result)
        
        print(f"   Return:     {result['total_return_pct']:>7.2f}%")
        print(f"   MaxDD:      {result['max_drawdown_pct']:>6.2f}%")
        print(f"   Sharpe:     {result['sharpe_ratio']:>6.3f}")
        print(f"   Trades:     {result['n_trades']}")
    
    return results


def cross_validate_on_multiple_assets():
    """Cross-validate best MACD configuration on multiple assets."""
    
    print("\n" + "="*80)
    print("CROSS-VALIDATING BEST MACD CONFIGURATION ON MULTIPLE ASSETS")
    print("="*80 + "\n")
    
    # Get list of available assets
    asset_files = load_multi_asset_data()
    
    if not asset_files:
        print("⚠️  No additional asset data found. Using SPY only.")
        return []
    
    # Use standard MACD parameters (12, 26, 9) with 5% stop-loss
    results = []
    
    for asset_file in sorted(asset_files):
        print(f"\n📊 Evaluating on {asset_file.stem.replace('_daily', '').upper()}...")
        
        result = evaluate_strategy_on_asset(
            asset_file,
            compute_macd_with_stop_loss,
            fast_period=12,
            slow_period=26,
            signal_period=9,
            stop_loss_pct=0.05
        )
        
        results.append(result)
        
        print(f"   Return:     {result['total_return_pct']:>7.2f}%")
        print(f"   MaxDD:      {result['max_drawdown_pct']:>6.2f}%")
        print(f"   Sharpe:     {result['sharpe_ratio']:>6.3f}")
    
    return results


def generate_week1_report(param_results, stoploss_results, crossval_results):
    """Generate comprehensive Week 1 report."""
    
    print("\n" + "="*80)
    print("WEEK 1 REFINEMENT REPORT")
    print("="*80 + "\n")
    
    # Best parameter set from variations test
    best_params = max(param_results, key=lambda x: x['sharpe_ratio'])
    print(f"🏆 BEST MACD PARAMETERS: {best_params}")
    
    # Best stop-loss level  
    best_stoploss = max(stoploss_results, key=lambda x: x['sharpe_ratio'])
    print(f"\n🛡️  BEST STOP-LOSS LEVEL: {best_stoploss}")
    
    # Cross-validation summary
    if crossval_results:
        avg_return = np.mean([r['total_return_pct'] for r in crossval_results])
        avg_sharpe = np.mean([r['sharpe_ratio'] for r in crossval_results])
        
        print(f"\n🌐 CROSS-VALIDATION SUMMARY ({len(crossval_results)} assets):")
        print(f"   Average Return: {avg_return:.2f}%")
        print(f"   Average Sharpe: {avg_sharpe:.3f}")
        
        # Show individual asset performance
        for r in crossval_results:
            print(f"      • {r['asset']}: {r['total_return_pct']:.2f}% return, "
                  f"{r['sharpe_ratio']:.3f} Sharpe")
    
    # Save report
    report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "week": 1,
            "focus": "MACD Refinement & Cross-Validation",
        },
        
        "parameter_variations_tested": param_results,
        "stop_loss_levels_tested": stoploss_results,
        "cross_validation_results": crossval_results,
        
        "best_configuration": {
            "parameters": best_params,
            "stop_loss": best_stoploss,
        },
        
        "recommendations": [
            f"Use MACD({best_params['fast']}, {best_params['slow']}, {best_params['signal']}) configuration",
            f"Apply {best_stoploss['max_drawdown_pct']/100*100:.0f}% stop-loss for risk management", 
            "Cross-validate on additional assets before production deployment" if crossval_results else "Limited to SPY validation only",
        ]
    }
    
    output_file = Path("results/week1_macd_refinement_report.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(report, f, indent=2, default=str)
    
    print(f"\n✅ Week 1 report saved to: {output_file}")


def main():
    """Main execution function."""
    
    # Test MACD parameter variations
    param_results = test_macd_parameter_variations()
    
    # Test MACD with stop-loss management  
    stoploss_results = test_macd_with_stop_loss()
    
    # Cross-validate on multiple assets (if available)
    crossval_results = cross_validate_on_multiple_assets()
    
    # Generate comprehensive report
    generate_week1_report(param_results, stoploss_results, crossval_results)
    
    print("\n" + "="*80)
    print("✅ WEEK 1 COMPLETE!")
    print("="*80)
    print(f"\nCompleted MACD refinement and validation")
    print("Ready for Week 2: Hybrid system development")


if __name__ == "__main__":
    main()