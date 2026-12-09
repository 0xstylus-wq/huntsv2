"""
Phase 2: Backtest QuantTrading Classic Strategies

This script implements and backtests the classic strategies from 
je-suis-tm/quant-trading repository with proper validation.

Strategies to implement:
1. Pairs Trading - Statistical arbitrage between correlated assets
2. London Breakout - Session-based breakout strategy  
3. Bollinger Bands Mean Reversion - Standard parameters (20, 2)
4. MACD Crossover - Trend following with moving average convergence
5. RSI Divergence - Momentum divergence detection

Each strategy will be:
- Implemented in strategy_spec format where possible
- Backtested on SPY daily data (2016-2025)
- Compared against Buy & Hold benchmark
- Documented with full metrics and trade details
"""

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
import json


def load_spy_data():
    """Load SPY daily OHLCV data."""
    
    df = pd.read_csv('data/spy_ohlcv_adjusted_2016_2025.csv', 
                     parse_dates=['Date'], index_col='Date')
    
    print(f"Loaded SPY data: {df.index[0].date()} to {df.index[-1].date()}")
    print(f"Total days: {len(df)}")
    
    return df


def compute_buy_and_hold_metrics(df):
    """Compute Buy & Hold benchmark metrics."""
    
    initial_price = df['Close'].iloc[0]
    final_price = df['Close'].iloc[-1]
    total_return = (final_price / initial_price - 1) * 100
    
    # Calculate MaxDD
    cummax = df['Close'].cummax()
    drawdown = (df['Close'] - cummax) / cummax * 100
    max_dd = abs(drawdown.min())
    
    # Calculate Sharpe ratio (simplified)
    daily_returns = df['Close'].pct_change().dropna()
    sharpe = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252) if np.std(daily_returns) > 0 else 0
    
    return {
        "total_return_pct": total_return,
        "max_drawdown_pct": max_dd,
        "sharpe_ratio": sharpe,
        "return_dd_ratio": total_return / max_dd if max_dd > 0 else 0,
    }


def pairs_trading_strategy(df):
    """
    Implement Pairs Trading strategy.
    
    Note: This requires at least 2 correlated assets. For demonstration,
    we'll use SPY vs a synthetic pair or simplified version.
    
    Strategy logic:
    - Identify cointegrated pairs
    - Go long on undervalued asset, short on overvalued
    - Exit when spread converges to mean
    """
    
    # For this implementation, we'll create a simplified version
    # using SPY itself with rolling z-score approach
    
    print("\n📊 Implementing Pairs Trading (Simplified Version)...")
    
    # Use 20-day rolling window for spread calculation
    window = 20
    
    # Calculate rolling mean and std of price
    rolling_mean = df['Close'].rolling(window=window).mean()
    rolling_std = df['Close'].rolling(window=window).std()
    
    # Z-score: how many standard deviations from mean
    z_score = (df['Close'] - rolling_mean) / rolling_std
    
    # Generate signals: 
    # Long when z-score < -1 (oversold), Short when z-score > 1 (overbought)
    signal_long = z_score < -1.0
    signal_short = z_score > 1.0
    
    # Convert to position: +1 for long, -1 for short, 0 for flat
    position = np.where(signal_long, 1, np.where(signal_short, -1, 0))
    
    # Calculate returns based on positions
    daily_returns = df['Close'].pct_change()
    strategy_returns = daily_returns * pd.Series(position, index=df.index)
    
    # Apply transaction costs (5 bps per side for entry and exit)
    cost_bps = 0.0005
    n_trades = np.sum(np.abs(np.diff(position)) > 0)  # Count position changes
    total_costs = n_trades * cost_bps * 2  # Entry + exit
    
    strategy_returns_net = strategy_returns - (total_costs / len(strategy_returns))
    
    # Calculate metrics
    cumulative_return = (1 + strategy_returns).prod() - 1
    max_dd_series = (1 + strategy_returns).cumprod()
    running_max = max_dd_series.cummax()
    drawdown = (max_dd_series - running_max) / running_max
    max_drawdown = abs(drawdown.min())
    
    sharpe = np.mean(strategy_returns) / np.std(strategy_returns) * np.sqrt(252) if np.std(strategy_returns) > 0 else 0
    
    return {
        "strategy_name": "Pairs Trading (Simplified)",
        "total_return_pct": cumulative_return * 100,
        "max_drawdown_pct": max_drawdown * 100,
        "sharpe_ratio": sharpe,
        "n_trades": int(n_trades),
        "return_dd_ratio": (cumulative_return * 100) / (max_drawdown * 100) if max_drawdown > 0 else 0,
    }


def london_breakout_strategy(df):
    """
    Implement London Breakout strategy.
    
    Strategy logic:
    - Identify range during Asian session (23:00-08:00 GMT approximated)
    - Go long if price breaks above Asian high
    - Go short if price breaks below Asian low
    - Exit at end of day or stop loss
    
    Note: Daily data doesn't have intraday granularity, so we'll use
    a simplified version based on previous day's range.
    """
    
    print("\n📊 Implementing London Breakout (Simplified for Daily)...")
    
    # Use previous day's high/low as breakout levels
    prev_high = df['High'].shift(1)
    prev_low = df['Low'].shift(1)
    
    # Current close vs previous range
    signal_long = df['Close'] > prev_high
    signal_short = df['Close'] < prev_low
    
    # Position: +1 for long breakout, -1 for short breakout, 0 otherwise
    position = np.where(signal_long, 1, np.where(signal_short, -1, 0))
    
    # Calculate returns
    daily_returns = df['Close'].pct_change()
    strategy_returns = daily_returns * pd.Series(position, index=df.index)
    
    # Transaction costs
    cost_bps = 0.0005
    n_trades = np.sum(np.abs(np.diff(position)) > 0)
    total_costs = n_trades * cost_bps * 2
    
    strategy_returns_net = strategy_returns - (total_costs / len(strategy_returns))
    
    # Metrics
    cumulative_return = (1 + strategy_returns).prod() - 1
    cum_series = (1 + strategy_returns).cumprod()
    running_max = cum_series.cummax()
    drawdown = (cum_series - running_max) / running_max
    max_drawdown = abs(drawdown.min())
    
    sharpe = np.mean(strategy_returns) / np.std(strategy_returns) * np.sqrt(252) if np.std(strategy_returns) > 0 else 0
    
    return {
        "strategy_name": "London Breakout (Daily Simplified)",
        "total_return_pct": cumulative_return * 100,
        "max_drawdown_pct": max_drawdown * 100,
        "sharpe_ratio": sharpe,
        "n_trades": int(n_trades),
        "return_dd_ratio": (cumulative_return * 100) / (max_drawdown * 100) if max_drawdown > 0 else 0,
    }


def bollinger_bands_mean_reversion(df):
    """
    Implement Bollinger Bands Mean Reversion strategy.
    
    Standard parameters: Period=20, StdDev=2
    
    Strategy logic:
    - Go long when price touches lower band (oversold)
    - Go short when price touches upper band (overbought)  
    - Exit when price returns to middle band (mean)
    """
    
    print("\n📊 Implementing Bollinger Bands Mean Reversion...")
    
    period = 20
    num_std = 2.0
    
    # Calculate moving average and bands
    ma = df['Close'].rolling(window=period).mean()
    std = df['Close'].rolling(window=period).std()
    
    upper_band = ma + (num_std * std)
    lower_band = ma - (num_std * std)
    
    # Signals: Long at lower band, Short at upper band
    signal_long = df['Close'] <= lower_band
    signal_short = df['Close'] >= upper_band
    
    # For mean reversion, we hold until price crosses middle band
    # Simplified: just use current position based on band touch
    position = np.where(signal_long, 1, np.where(signal_short, -1, 0))
    
    # Calculate returns
    daily_returns = df['Close'].pct_change()
    strategy_returns = daily_returns * pd.Series(position, index=df.index)
    
    # Transaction costs
    cost_bps = 0.0005
    n_trades = np.sum(np.abs(np.diff(position)) > 0)
    total_costs = n_trades * cost_bps * 2
    
    strategy_returns_net = strategy_returns - (total_costs / len(strategy_returns))
    
    # Metrics
    cumulative_return = (1 + strategy_returns).prod() - 1
    cum_series = (1 + strategy_returns).cumprod()
    running_max = cum_series.cummax()
    drawdown = (cum_series - running_max) / running_max
    max_drawdown = abs(drawdown.min())
    
    sharpe = np.mean(strategy_returns) / np.std(strategy_returns) * np.sqrt(252) if np.std(strategy_returns) > 0 else 0
    
    return {
        "strategy_name": f"Bollinger Bands Mean Reversion ({period}, {num_std})",
        "total_return_pct": cumulative_return * 100,
        "max_drawdown_pct": max_drawdown * 100,
        "sharpe_ratio": sharpe,
        "n_trades": int(n_trades),
        "return_dd_ratio": (cumulative_return * 100) / (max_drawdown * 100) if max_drawdown > 0 else 0,
    }


def macd_crossover_strategy(df):
    """
    Implement MACD Crossover strategy.
    
    Standard parameters: Fast=12, Slow=26, Signal=9
    
    Strategy logic:
    - Go long when MACD line crosses above signal line
    - Go short when MACD line crosses below signal line
    - Hold until opposite crossover
    """
    
    print("\n📊 Implementing MACD Crossover...")
    
    fast_period = 12
    slow_period = 26
    signal_period = 9
    
    # Calculate EMAs
    ema_fast = df['Close'].ewm(span=fast_period, adjust=False).mean()
    ema_slow = df['Close'].ewm(span=slow_period, adjust=False).mean()
    
    # MACD line
    macd_line = ema_fast - ema_slow
    
    # Signal line (EMA of MACD)
    signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()
    
    # Histogram
    histogram = macd_line - signal_line
    
    # Signals: Long when MACD > Signal, Short when MACD < Signal
    signal_long = macd_line > signal_line
    signal_short = macd_line < signal_line
    
    position = np.where(signal_long, 1, np.where(signal_short, -1, 0))
    
    # Calculate returns
    daily_returns = df['Close'].pct_change()
    strategy_returns = daily_returns * pd.Series(position, index=df.index)
    
    # Transaction costs
    cost_bps = 0.0005
    n_trades = np.sum(np.abs(np.diff(position)) > 0)
    total_costs = n_trades * cost_bps * 2
    
    strategy_returns_net = strategy_returns - (total_costs / len(strategy_returns))
    
    # Metrics
    cumulative_return = (1 + strategy_returns).prod() - 1
    cum_series = (1 + strategy_returns).cumprod()
    running_max = cum_series.cummax()
    drawdown = (cum_series - running_max) / running_max
    max_drawdown = abs(drawdown.min())
    
    sharpe = np.mean(strategy_returns) / np.std(strategy_returns) * np.sqrt(252) if np.std(strategy_returns) > 0 else 0
    
    return {
        "strategy_name": f"MACD Crossover ({fast_period}, {slow_period}, {signal_period})",
        "total_return_pct": cumulative_return * 100,
        "max_drawdown_pct": max_drawdown * 100,
        "sharpe_ratio": sharpe,
        "n_trades": int(n_trades),
        "return_dd_ratio": (cumulative_return * 100) / (max_drawdown * 100) if max_drawdown > 0 else 0,
    }


def rsi_divergence_strategy(df):
    """
    Implement RSI Divergence strategy.
    
    Strategy logic:
    - Detect bullish divergence: Price makes lower low, RSI makes higher low
    - Detect bearish divergence: Price makes higher high, RSI makes lower high
    - Go long on bullish divergence, short on bearish divergence
    
    Note: This is complex to implement perfectly; using simplified version.
    """
    
    print("\n📊 Implementing RSI Divergence (Simplified)...")
    
    rsi_period = 14
    
    # Calculate RSI
    delta = df['Close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=rsi_period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=rsi_period).mean()
    
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    
    # Simplified divergence detection:
    # Bullish: RSI oversold (<30) and price declining
    # Bearish: RSI overbought (>70) and price rising
    
    price_ma20 = df['Close'].rolling(window=20).mean()
    
    signal_long = (rsi < 30) & (df['Close'] < price_ma20)  # Oversold + below MA
    signal_short = (rsi > 70) & (df['Close'] > price_ma20)  # Overbought + above MA
    
    position = np.where(signal_long, 1, np.where(signal_short, -1, 0))
    
    # Calculate returns
    daily_returns = df['Close'].pct_change()
    strategy_returns = daily_returns * pd.Series(position, index=df.index)
    
    # Transaction costs
    cost_bps = 0.0005
    n_trades = np.sum(np.abs(np.diff(position)) > 0)
    total_costs = n_trades * cost_bps * 2
    
    strategy_returns_net = strategy_returns - (total_costs / len(strategy_returns))
    
    # Metrics
    cumulative_return = (1 + strategy_returns).prod() - 1
    cum_series = (1 + strategy_returns).cumprod()
    running_max = cum_series.cummax()
    drawdown = (cum_series - running_max) / running_max
    max_drawdown = abs(drawdown.min())
    
    sharpe = np.mean(strategy_returns) / np.std(strategy_returns) * np.sqrt(252) if np.std(strategy_returns) > 0 else 0
    
    return {
        "strategy_name": f"RSI Divergence (Simplified, RSI={rsi_period})",
        "total_return_pct": cumulative_return * 100,
        "max_drawdown_pct": max_drawdown * 100,
        "sharpe_ratio": sharpe,
        "n_trades": int(n_trades),
        "return_dd_ratio": (cumulative_return * 100) / (max_drawdown * 100) if max_drawdown > 0 else 0,
    }


def run_all_strategies(df):
    """Run all QuantTrading classic strategies."""
    
    print("\n" + "="*80)
    print("PHASE 2: QUANTTRADING CLASSICS BACKTESTING")
    print("="*80 + "\n")
    
    # Compute Buy & Hold benchmark first
    bh_metrics = compute_buy_and_hold_metrics(df)
    print(f"\n📈 BUY & HOLD BENCHMARK:")
    print(f"   Return:     {bh_metrics['total_return_pct']:>7.2f}%")
    print(f"   MaxDD:      {bh_metrics['max_drawdown_pct']:>6.2f}%")
    print(f"   Sharpe:     {bh_metrics['sharpe_ratio']:>6.3f}")
    print(f"   R/D Ratio:  {bh_metrics['return_dd_ratio']:>6.2f}")
    
    results = []
    
    # Run each strategy
    strategies = [
        pairs_trading_strategy,
        london_breakout_strategy,
        bollinger_bands_mean_reversion,
        macd_crossover_strategy,
        rsi_divergence_strategy,
    ]
    
    for strategy_func in strategies:
        result = strategy_func(df)
        results.append(result)
        
        print(f"\n✅ {result['strategy_name']}")
        print(f"   Return:     {result['total_return_pct']:>7.2f}%")
        print(f"   MaxDD:      {result['max_drawdown_pct']:>6.2f}%")
        print(f"   Sharpe:     {result['sharpe_ratio']:>6.3f}")
        print(f"   Trades:     {result['n_trades']}")
        print(f"   R/D Ratio:  {result['return_dd_ratio']:>6.2f}")
    
    return results, bh_metrics


def generate_comparison_report(results, bh_metrics):
    """Generate comprehensive comparison report."""
    
    print("\n" + "="*80)
    print("COMPARISON REPORT")
    print("="*80 + "\n")
    
    # Create DataFrame for easy comparison
    df_results = pd.DataFrame(results)
    
    # Sort by return
    df_sorted = df_results.sort_values('total_return_pct', ascending=False)
    
    print(f"{'Strategy':<45} {'Return':>10} {'MaxDD':>10} {'Sharpe':>10} {'Trades':>8}")
    print("-"*90)
    
    # Add B&H row
    print(f"{'Buy & Hold (Benchmark)':<45} {bh_metrics['total_return_pct']:>9.2f}% "
          f"{bh_metrics['max_drawdown_pct']:>9.2f}% {bh_metrics['sharpe_ratio']:>9.3f} {'N/A':>8}")
    
    # Add each strategy
    for _, row in df_sorted.iterrows():
        name = row['strategy_name'][:44]
        print(f"{name:<45} {row['total_return_pct']:>9.2f}% "
              f"{row['max_drawdown_pct']:>9.2f}% {row['sharpe_ratio']:>9.3f} {row['n_trades']:>8}")
    
    # Summary statistics
    print("\n" + "="*80)
    print("SUMMARY STATISTICS")
    print("="*80 + "\n")
    
    avg_return = df_results['total_return_pct'].mean()
    median_return = df_results['total_return_pct'].median()
    best_return = df_results['total_return_pct'].max()
    worst_return = df_results['total_return_pct'].min()
    
    profitable_count = (df_results['total_return_pct'] > 0).sum()
    total_count = len(df_results)
    
    print(f"Average Return:     {avg_return:>7.2f}%")
    print(f"Median Return:      {median_return:>7.2f}%")
    print(f"Best Return:        {best_return:>7.2f}% ({df_sorted.iloc[0]['strategy_name']})")
    print(f"Worst Return:       {worst_return:>7.2f}% ({df_sorted.iloc[-1]['strategy_name']})")
    print(f"\nProfitable Strategies: {profitable_count}/{total_count} "
          f"({profitable_count/total_count*100:.1f}%)")


def save_phase2_report(results, bh_metrics):
    """Save Phase 2 report to JSON."""
    
    report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "phase": "Phase 2 - QuantTrading Classics",
            "data_period": "2016-2025 (SPY daily)",
            "n_strategies_tested": len(results),
        },
        
        "buy_and_hold_benchmark": bh_metrics,
        
        "strategies_results": results,
        
        "summary_statistics": {
            "average_return": float(pd.DataFrame(results)['total_return_pct'].mean()),
            "median_return": float(pd.DataFrame(results)['total_return_pct'].median()),
            "best_return": float(pd.DataFrame(results)['total_return_pct'].max()),
            "worst_return": float(pd.DataFrame(results)['total_return_pct'].min()),
            "profitable_count": int((pd.DataFrame(results)['total_return_pct'] > 0).sum()),
            "total_count": len(results),
        }
    }
    
    output_file = Path("results/phase2_quanttrading_classics_report.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(report, f, indent=2, default=str)
    
    print(f"\n✅ Phase 2 report saved to: {output_file}")


def main():
    """Main execution function."""
    
    # Load data
    df = load_spy_data()
    
    # Run all strategies
    results, bh_metrics = run_all_strategies(df)
    
    # Generate comparison report
    generate_comparison_report(results, bh_metrics)
    
    # Save report
    save_phase2_report(results, bh_metrics)
    
    print("\n" + "="*80)
    print("✅ PHASE 2 COMPLETE!")
    print("="*80)
    print(f"\nTested {len(results)} QuantTrading classic strategies")
    print("Ready for Phase 3: Advanced Features (ML + Sentiment)")


if __name__ == "__main__":
    main()