"""
Phase 2: Backtest QuantTrading Classic Strategies (AUDIT 003 STEP 9 — CAUSAL)

This script implements and backtests the classic strategies from
je-suis-tm/quant-trading repository with proper validation.

Strategies implemented:
1. Pairs Trading - Statistical arbitrage between correlated assets
2. London Breakout - Session-based breakout strategy
3. Bollinger Bands Mean Reversion - Standard parameters (20, 2)
4. MACD Crossover - Trend following with moving average convergence
5. RSI Divergence - Momentum divergence detection

CAUSAL EXECUTION FIX (audit finding F01 / audit 003 step 9):
- Previously each strategy computed a signal at the CLOSE of day t and earned
  the SAME day's return (`daily_returns * positions`), which is look-ahead bias.
- Now every target position decided at close of day t only earns returns from
  day t+1 onward: `strategy_returns = daily_returns * positions.shift(1, fill_value=0)`.
- Costs are charged causally on turnover (position changes executed the next
  session): cost per day = |Δtarget| * cost_bps / 1e4. The initial entry and a
  final liquidation of any open position at the last close are both counted, so
  a reversal correctly pays two legs.
- Metrics use NET returns (after costs). Sharpe is computed from net returns;
  undefined metrics return None instead of fictitious zeros.

Execution conventions (documented, optimistic where noted):
- Signal computed at close of day t; position effective for the return of day
  t+1 (close-to-close approximation of "enter at next open"). The final signal
  is liquidated at the last observed close.
- Commission `COST_BPS` per side on traded notional (turnover). Slippage zero.
- Short selling modeled WITHOUT borrow cost or financing (OPTIMISTIC; flagged
  in every result record and report, as required by audit F05/step 9).

Each strategy is:
- Implemented with causal signal execution where possible
- Backtested on SPY daily data (2016-2025)
- Compared against Buy & Hold benchmark
- Documented with full metrics and trade details
"""

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
import json

# Reuse the validated loader from the locked causal module (audit step 9:
# "reuse, do not reimplement").
try:
    from week1_macd_refinement import load_data_file
except Exception:  # pragma: no cover - fallback keeps script standalone
    def load_data_file(path):
        df = pd.read_csv(path, parse_dates=["Date"], index_col="Date")
        return df

from comparison_env import compute_metrics as _legacy_compute_metrics


# ─────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────

COST_BPS = 5.0          # commission per side, in basis points (on traded notional)
TRADING_DAYS_PER_YEAR = 252

SHORT_NOTE = ("Short selling modeled WITHOUT borrow cost or financing "
              "(OPTIMISTIC).")


# ─────────────────────────────────────────────
# Data loading and benchmark
# ─────────────────────────────────────────────

def load_spy_data():
    """Load SPY daily OHLCV data (validated loader from week1 module)."""

    df = load_data_file('data/spy_ohlcv_adjusted_2016_2025.csv')

    print(f"Loaded SPY data: {df.index[0].date()} to {df.index[-1].date()}")
    print(f"Total days: {len(df)}")

    return df


def compute_buy_and_hold_metrics(df):
    """Compute Buy & Hold benchmark metrics (no costs, no trading)."""

    initial_price = float(df['Close'].iloc[0])
    final_price = float(df['Close'].iloc[-1])
    total_return = (final_price / initial_price - 1) * 100

    # Calculate MaxDD
    cummax = df['Close'].cummax()
    drawdown = (df['Close'] - cummax) / cummax * 100
    max_dd = abs(drawdown.min())

    # Sharpe from daily returns; undefined -> None (no fictitious zeros).
    daily_returns = df['Close'].pct_change().dropna()
    std = float(np.std(daily_returns))
    sharpe = (float(np.mean(daily_returns)) / std * np.sqrt(TRADING_DAYS_PER_YEAR)
              if std > 0 else None)

    return {
        "total_return_pct": total_return,
        "max_drawdown_pct": max_dd,
        "sharpe_ratio": sharpe,
        "return_dd_ratio": (total_return / max_dd if max_dd > 0 else None),
    }


# ─────────────────────────────────────────────
# Causal evaluation helpers (F01 fix)
# ─────────────────────────────────────────────

def causal_positions_from_signals(signal_long, signal_short, index):
    """Convert boolean long/short signals into a target position series.

    +1 long, -1 short, 0 flat. The returned targets are DESIRED positions at
    each close; they must be shifted by one day before earning returns so the
    signal never earns the return it helped produce (F01).
    """
    sl = np.asarray(signal_long.fillna(False), dtype=bool) if hasattr(signal_long, 'fillna') else np.nan_to_num(np.asarray(signal_long, dtype=float)) != 0
    ss = np.asarray(signal_short.fillna(False), dtype=bool) if hasattr(signal_short, 'fillna') else np.nan_to_num(np.asarray(signal_short, dtype=float)) != 0
    position = pd.Series(0, index=index, dtype=int)
    position[sl] = 1
    position[ss & ~sl] = -1
    return position


def evaluate_causal_strategy(df, targets, cost_bps=COST_BPS):
    """Evaluate target positions using the SHARED causal engine (audit 004 A04-16).

    Delegates to `week1_macd_refinement.CausalBacktester` so that Week 1, Phase 2
    and Phase 3 all share one execution clock, fill model, cost accounting and
    metrics. This fixes:
      - A04-03: the new position no longer captures the gap from signal-close to
        entry-open (it only earns variation AFTER the open fill).
      - A04-04: costs are charged only on EXECUTED notional, never on a signal
        that has not yet been filled.

    `targets[i]` is the desired direction (+1/-1/0) decided at close of day i;
    it is executed at the OPEN of day i+1 by the engine.

    Returns dict compatible with prior callers (gross/net return series, metrics
    from NET returns, trade counts and total costs).
    """
    from week1_macd_refinement import CausalBacktester, compute_metrics as _engine_metrics

    targets = pd.Series(targets, index=df.index, dtype=float)

    # Run the shared causal engine (no stops; phase 2 strategies are signal-only).
    bt = CausalBacktester(df, cost_bps=cost_bps, slippage_bps=0.0,
                          initial_capital=10_000.0, stop_mode="none")
    
    # A05-07 FIX: Pass continuous targets to engine (not just int direction).
    # Engine should handle fractional weights with absolute limit 1x.
    result = bt.run(targets, warmup=0)

    # Reconstruct daily net-return series from the engine's equity curve so that
    # downstream code (plotting, aggregation) keeps working unchanged.
    equity = result.equity_curve()
    if len(equity) >= 2:
        net_returns = equity.pct_change().fillna(0.0)
    else:
        net_returns = pd.Series(0.0, index=df.index)

    # A05-08 FIX: Properly separate gross and net using P&L of same executed positions.
    # Gross returns = price movement only (no costs).
    # Net returns = price movement - costs (what engine reports in equity curve).
    
    if len(result.records) > 0:
        # Build actual executed position series from engine records (signed shares).
        record_dates = [r.date for r in result.records]
        
        # Positions are signed shares; normalize by initial capital to get weight-like values.
        positions_series = pd.Series(
            [r.shares_close / 10_000.0 for r in result.records],
            index=record_dates)
        
        # Daily returns from prices (close-to-close).
        daily_price_returns = df['Close'].pct_change().reindex(record_dates).fillna(0.0)
        
        # Gross return per day = position * price_return (before costs).
        gross_returns = positions_series.shift(1, fill_value=0.0) * daily_price_returns
        
    else:
        # No records - edge case.
        gross_returns = pd.Series(0.0, index=df.index)

    cumulative_net = float((1 + net_returns).prod() - 1)
    cum_series = (1 + net_returns).cumprod()
    running_max = cum_series.cummax()
    drawdown = (cum_series - running_max) / running_max
    max_drawdown = abs(float(drawdown.min()))

    # Metrics from the engine's own equity curve (net of costs), undefined -> None.
    metrics = _engine_metrics(equity, 10_000.0)

    n_trades = result.n_fills
    total_costs_pct = float(result.total_costs_paid / 10_000.0 * 100)

    # A05-06 FIX: Use effective index from records, not df.index.
    # When insolvency halts the simulation early, engine returns fewer records than df has dates.
    # We must use the actual record dates to avoid length mismatch ValueError.
    if len(result.records) > 0:
        record_dates = [r.date for r in result.records]
        positions_executed = pd.Series(
            [int(r.shares_close > 0) - int(r.shares_close < 0) for r in result.records],
            index=record_dates)
    else:
        # Edge case: no records at all (shouldn't happen, but be defensive)
        positions_executed = pd.Series(dtype=float)

    # Compute cumulative gross return from gross_returns series.
    cumulative_gross = float((1 + gross_returns).prod() - 1) if len(gross_returns) > 0 else 0.0

    return {
        "gross_returns": gross_returns,
        "net_returns": net_returns,
        "positions_executed": positions_executed,
        "total_return_gross_pct": cumulative_gross * 100,  # A05-08: actual gross before costs
        "total_return_net_pct": cumulative_net * 100,      # Net after costs (primary honest figure)
        "max_drawdown_pct": max_drawdown * 100,
        "sharpe_ratio": metrics.get("sharpe_ratio"),
        "n_trades": n_trades,
        "total_costs_pct": total_costs_pct,
        "return_dd_ratio": ((cumulative_net * 100) / (max_drawdown * 100)
                            if max_drawdown > 0 else None),
    }


def compute_metrics(net_returns: pd.Series, cost_bps: float = COST_BPS) -> dict:
    """Compute strategy metrics from NET daily returns.

    Key contract fix (audit 003 step 9): the legacy `comparison_env.compute_metrics`
    returned a `"sharpe"` key and fictitious zeros for undefined values, while
    newer code expects `"sharpe_ratio"`. This function:
      - computes volatility/Sharpe from NET returns (after costs), not gross;
      - emits BOTH `"sharpe"` and `"sharpe_ratio"` keys with the same value so
        either consumer reads it correctly;
      - returns None for undefined metrics instead of fictitious zeros.
    """
    r = pd.Series(net_returns).dropna()
    if len(r) < 2:
        return {"total_return_pct": None, "sharpe_ratio": None, "sharpe": None,
                "max_drawdown_pct": None}

    std = float(np.std(r))
    sharpe = (float(np.mean(r)) / std * np.sqrt(TRADING_DAYS_PER_YEAR)
              if std > 0 else None)

    cum = (1 + r).cumprod()
    running_max = cum.cummax()
    dd = ((cum - running_max) / running_max).min()
    max_dd = abs(float(dd)) if not np.isnan(dd) else None

    total_return = float(cum.iloc[-1] - 1.0) * 100

    def _r(x):
        return round(float(x), 6) if x is not None else None

    out = {
        "total_return_pct": _r(total_return),
        "sharpe_ratio": _r(sharpe),
        "max_drawdown_pct": _r(max_dd * 100) if max_dd is not None else None,
    }
    # Dual key so legacy `comparison_env` consumers ("sharpe") and new code
    # ("sharpe_ratio") read the same value; undefined stays None (no fake 0).
    out["sharpe"] = out["sharpe_ratio"]
    return out


# ─────────────────────────────────────────────
# Strategy signal generators (pure indicators)
# Each returns a target position series decided at each close. Evaluation is
# causal via `evaluate_causal_strategy` (shift + turnover costs).
# ─────────────────────────────────────────────

def pairs_trading_signals(df):
    """Pairs Trading (simplified single-asset z-score version).

    Long when price < mean - 1σ over 20d, short when > mean + 1σ.
    Target decided at close; executed causally from the next session.
    """
    print("\n📊 Implementing Pairs Trading (Simplified Version)...")

    window = 20
    rolling_mean = df['Close'].rolling(window=window).mean()
    rolling_std = df['Close'].rolling(window=window).std()
    z_score = (df['Close'] - rolling_mean) / rolling_std

    signal_long = z_score < -1.0
    signal_short = z_score > 1.0
    return causal_positions_from_signals(signal_long, signal_short, df.index)


def london_breakout_signals(df):
    """London Breakout (simplified for daily bars).

    Long when close breaks above previous day's high; short below its low.
    """
    print("\n📊 Implementing London Breakout (Simplified for Daily)...")

    prev_high = df['High'].shift(1)
    prev_low = df['Low'].shift(1)

    signal_long = df['Close'] > prev_high
    signal_short = df['Close'] < prev_low
    return causal_positions_from_signals(signal_long, signal_short, df.index)


def bollinger_bands_signals(df, period=20, num_std=2.0):
    """Bollinger Bands Mean Reversion signals (period=20, 2σ)."""
    print("\n📊 Implementing Bollinger Bands Mean Reversion...")

    ma = df['Close'].rolling(window=period).mean()
    std = df['Close'].rolling(window=period).std()

    upper_band = ma + (num_std * std)
    lower_band = ma - (num_std * std)

    signal_long = df['Close'] <= lower_band
    signal_short = df['Close'] >= upper_band
    return causal_positions_from_signals(signal_long, signal_short, df.index)


def macd_crossover_signals(df, fast_period=12, slow_period=26, signal_period=9):
    """MACD Crossover signals: long when MACD > signal line, short below.

    Reuses the pure indicator from the locked causal module (no reimplementation).
    """
    print("\n📊 Implementing MACD Crossover...")

    try:
        from week1_macd_refinement import compute_macd_signal
        macd_line, signal_line = compute_macd_signal(df['Close'], fast_period,
                                                     slow_period, signal_period)
    except Exception:  # pragma: no cover - fallback identical computation
        ema_fast = df['Close'].ewm(span=fast_period, adjust=False).mean()
        ema_slow = df['Close'].ewm(span=slow_period, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()

    signal_long = macd_line > signal_line
    signal_short = macd_line < signal_line
    return causal_positions_from_signals(signal_long, signal_short, df.index)


def rsi_divergence_signals(df, rsi_period=14):
    """RSI Divergence (simplified): oversold+below MA long; overbought+above MA short."""
    print("\n📊 Implementing RSI Divergence (Simplified)...")

    delta = df['Close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=rsi_period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=rsi_period).mean()

    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))

    price_ma20 = df['Close'].rolling(window=20).mean()

    signal_long = (rsi < 30) & (df['Close'] < price_ma20)   # oversold + below MA
    signal_short = (rsi > 70) & (df['Close'] > price_ma20)  # overbought + above MA
    return causal_positions_from_signals(signal_long, signal_short, df.index)


# ─────────────────────────────────────────────
# Strategy wrappers: signals -> causal evaluation
# ─────────────────────────────────────────────

def pairs_trading_strategy(df):
    """Pairs Trading strategy evaluated causally with costs."""
    targets = pairs_trading_signals(df)
    ev = evaluate_causal_strategy(df, targets)
    return {
        "strategy_name": "Pairs Trading (Simplified)",
        "total_return_pct": ev["total_return_net_pct"],
        "max_drawdown_pct": ev["max_drawdown_pct"],
        "sharpe_ratio": ev["sharpe_ratio"],
        "n_trades": ev["n_trades"],
        "return_dd_ratio": ev["return_dd_ratio"],
    }


def london_breakout_strategy(df):
    """London Breakout strategy evaluated causally with costs."""
    targets = london_breakout_signals(df)
    ev = evaluate_causal_strategy(df, targets)
    return {
        "strategy_name": "London Breakout (Daily Simplified)",
        "total_return_pct": ev["total_return_net_pct"],
        "max_drawdown_pct": ev["max_drawdown_pct"],
        "sharpe_ratio": ev["sharpe_ratio"],
        "n_trades": ev["n_trades"],
        "return_dd_ratio": ev["return_dd_ratio"],
    }


def bollinger_bands_mean_reversion(df):
    """Bollinger Bands Mean Reversion evaluated causally with costs."""
    period, num_std = 20, 2.0
    targets = bollinger_bands_signals(df, period=period, num_std=num_std)
    ev = evaluate_causal_strategy(df, targets)
    return {
        "strategy_name": f"Bollinger Bands Mean Reversion ({period}, {num_std})",
        "total_return_pct": ev["total_return_net_pct"],
        "max_drawdown_pct": ev["max_drawdown_pct"],
        "sharpe_ratio": ev["sharpe_ratio"],
        "n_trades": ev["n_trades"],
        "return_dd_ratio": ev["return_dd_ratio"],
    }


def macd_crossover_strategy(df):
    """MACD Crossover evaluated causally with costs."""
    fast_period, slow_period, signal_period = 12, 26, 9
    targets = macd_crossover_signals(df, fast_period, slow_period, signal_period)
    ev = evaluate_causal_strategy(df, targets)
    return {
        "strategy_name": f"MACD Crossover ({fast_period}, {slow_period}, {signal_period})",
        "total_return_pct": ev["total_return_net_pct"],
        "max_drawdown_pct": ev["max_drawdown_pct"],
        "sharpe_ratio": ev["sharpe_ratio"],
        "n_trades": ev["n_trades"],
        "return_dd_ratio": ev["return_dd_ratio"],
    }


def rsi_divergence_strategy(df):
    """RSI Divergence evaluated causally with costs."""
    targets = rsi_divergence_signals(df)
    ev = evaluate_causal_strategy(df, targets)
    return {
        "strategy_name": f"RSI Divergence (Simplified, RSI=14)",
        "total_return_pct": ev["total_return_net_pct"],
        "max_drawdown_pct": ev["max_drawdown_pct"],
        "sharpe_ratio": ev["sharpe_ratio"],
        "n_trades": ev["n_trades"],
        "return_dd_ratio": ev["return_dd_ratio"],
    }


# ─────────────────────────────────────────────
# Reporting
# ─────────────────────────────────────────────

def run_all_strategies(df):
    """Run all QuantTrading classic strategies (causal execution)."""

    print("\n" + "="*80)
    print("PHASE 2: QUANTTRADING CLASSICS BACKTESTING (CAUSAL)")
    print("="*80 + "\n")

    # Compute Buy & Hold benchmark first
    bh_metrics = compute_buy_and_hold_metrics(df)
    print(f"\n📈 BUY & HOLD BENCHMARK:")
    print(f"   Return:     {bh_metrics['total_return_pct']:>7.2f}%")
    print(f"   MaxDD:      {bh_metrics['max_drawdown_pct']:>6.2f}%")
    sharpe_str = f"{bh_metrics['sharpe_ratio']:.3f}" if bh_metrics['sharpe_ratio'] is not None else "N/A"
    print(f"   Sharpe:     {sharpe_str:>6}")
    rd_str = f"{bh_metrics['return_dd_ratio']:.2f}" if bh_metrics['return_dd_ratio'] is not None else "N/A"
    print(f"   R/D Ratio:  {rd_str:>6}")

    results = []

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
        print(f"   Return (net): {result['total_return_pct']:>7.2f}%")
        print(f"   MaxDD:      {result['max_drawdown_pct']:>6.2f}%")
        sharpe_str = f"{result['sharpe_ratio']:.3f}" if result['sharpe_ratio'] is not None else "N/A"
        print(f"   Sharpe (net): {sharpe_str:>6}")
        print(f"   Trades:     {result['n_trades']}")

    return results, bh_metrics


def generate_comparison_report(results, bh_metrics):
    """Generate comprehensive comparison report."""

    print("\n" + "="*80)
    print("COMPARISON REPORT (NET OF COSTS)")
    print("="*80 + "\n")

    df_results = pd.DataFrame(results)
    df_sorted = df_results.sort_values('total_return_pct', ascending=False,
                                       kind='mergesort')  # stable: order-independent ranking

    print(f"{'Strategy':<45} {'Return':>10} {'MaxDD':>10} {'Sharpe':>10} {'Trades':>8}")
    print("-"*90)

    bh_sharpe = (f"{bh_metrics['sharpe_ratio']:.3f}"
                 if bh_metrics['sharpe_ratio'] is not None else "N/A")
    print(f"{'Buy & Hold (Benchmark)':<45} {bh_metrics['total_return_pct']:>9.2f}% "
          f"{bh_metrics['max_drawdown_pct']:>9.2f}% {bh_sharpe:>10} {'N/A':>8}")

    for _, row in df_sorted.iterrows():
        name = str(row['strategy_name'])[:44]
        sharpe_str = (f"{row['sharpe_ratio']:.3f}"
                      if pd.notna(row['sharpe_ratio']) else "N/A")
        print(f"{name:<45} {row['total_return_pct']:>9.2f}% "
              f"{row['max_drawdown_pct']:>9.2f}% {sharpe_str:>10} {int(row['n_trades']):>8}")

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
    """Save Phase 2 report to JSON (strict; no NaN)."""

    report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "phase": "Phase 2 - QuantTrading Classics",
            "data_period": "2016-2025 (SPY daily)",
            "n_strategies_tested": len(results),
            "execution_model": ("causal: signal at close t earns return from t+1; "
                                f"{COST_BPS} bps per side on turnover"),
            "limitations": [SHORT_NOTE,
                            "Close-to-close approximation of next-open execution."],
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
        json.dump(report, f, indent=2, default=str, allow_nan=False)

    print(f"\n✅ Phase 2 report saved to: {output_file}")


def main():
    """Main execution function."""

    # Load data (validated loader from the locked causal module).
    df = load_spy_data()

    # Run all strategies (causal execution, net-of-cost metrics)
    results, bh_metrics = run_all_strategies(df)

    # Generate comparison report
    generate_comparison_report(results, bh_metrics)

    # Save report
    save_phase2_report(results, bh_metrics)

    print("\n" + "="*80)
    print("✅ PHASE 2 COMPLETE!")
    print("="*80)
    print(f"\nTested {len(results)} QuantTrading classic strategies (causal)")
    print(SHORT_NOTE)


if __name__ == "__main__":
    main()
