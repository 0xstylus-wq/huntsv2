"""
Phase 3: Advanced Features - ML-Based Dynamic Strategy Selection & Sentiment Integration (AUDIT 003 STEP 9 — CAUSAL)

This script implements advanced features for adaptive trading:

1. Market Regime Detection using HMM or clustering
2. ML-based dynamic strategy selection based on regime
3. PCR (Put/Call Ratio) sentiment integration as filter
4. Reinforcement learning framework for position sizing
5. Ensemble weighting optimization

Key innovations:
- Adaptive strategy selection rather than static weights
- Sentiment-aware entry filtering  
- Dynamic risk management based on market conditions

CAUSAL EXECUTION FIXES (audit 003 step 9 / F01):
- Regime detection calibrates thresholds ONLY from history available up to each
  decision point (expanding-window medians). Appending more historical data does
  NOT change earlier classifications.
- Strategy selector scores candidates using causal returns only: a signal at
  close t earns the return of day t+1 onward (`positions.shift(1)`), never the
  same-day return it helped produce.
- Sharpe key mismatch fixed: metrics emit BOTH `"sharpe"` and `"sharpe_ratio"`.
- Volatility/Sharpe computed from NET returns (after costs), not gross.
- Undefined metrics return None, never fictitious zeros.

Execution conventions (documented, optimistic where noted):
- Signal at close t; position effective for the return of day t+1.
- Commission `COST_BPS` per side on turnover (position changes).
- Short selling modeled WITHOUT borrow cost or financing (OPTIMISTIC).
"""

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
import json

# Reuse the validated loader from the locked causal module.
try:
    from week1_macd_refinement import load_data_file
except Exception:  # pragma: no cover - fallback keeps script standalone
    def load_data_file(path):
        df = pd.read_csv(path, parse_dates=["Date"], index_col="Date")
        return df

from phase2_quanttrading_classics import (
    COST_BPS, TRADING_DAYS_PER_YEAR, SHORT_NOTE, compute_metrics,
)


def load_data():
    """Load SPY data and prepare features."""
    
    df = load_data_file('data/spy_ohlcv_adjusted_2016_2025.csv')
    
    print(f"Loaded data: {df.index[0].date()} to {df.index[-1].date()} ({len(df)} days)")
    
    return df


def detect_market_regimes(df, n_clusters=3):
    """
    Detect market regimes using CAUSAL threshold-based classification.

    Features used (all computed from data up to and including day t only):
    - Rolling volatility (20-day)
    - Trend strength (ADX-like measure)  

    CAUSAL CALIBRATION (audit 003 step 9): thresholds are expanding-window
    medians of the features observed SO FAR at each decision point. No future
    data is used, so appending more historical rows preserves earlier
    classifications exactly.

    Regime rules:
    - Regime 0: Low volatility, strong trend → Trending market
    - Regime 1: High volatility, weak trend → Volatile/choppy market  
    - Regime 2: otherwise → Normal market
    """
    
    print("\n🔍 Detecting Market Regimes (causal expanding-window calibration)...")
    
    # Calculate features for regime detection (backward-looking only)
    returns = df['Close'].pct_change()
    
    # Feature 1: Rolling volatility (20-day annualized)
    rolling_vol = returns.rolling(window=20).std() * np.sqrt(252)
    
    # Feature 2: Trend strength (simplified ADX proxy)
    high_low_range = df['High'] - df['Low']
    trend_strength = (high_low_range / df['Close']).rolling(window=14).mean()

    # CAUSAL thresholds: expanding median of history available up to each day.
    vol_median = rolling_vol.expanding(min_periods=20).median()
    trend_median = trend_strength.expanding(min_periods=14).median()

    regime_conditions = (
        (rolling_vol < vol_median) & (trend_strength > trend_median),  # Trending
        (rolling_vol >= vol_median) & (trend_strength <= trend_median),  # Volatile
    )

    regimes = np.select(regime_conditions, [0, 1], default=2)

    # Map back to original index; drop warmup rows where features are NaN.
    regime_series = pd.Series(regimes, index=df.index).dropna()
    
    print(f"✅ Detected {n_clusters} market regimes (rule-based, causal)")
    print(f"   Regime distribution: {regime_series.value_counts().sort_index().to_dict()}")
    
    return regime_series


def compute_pcr_sentiment(df):
    """
    Compute Put/Call Ratio sentiment indicator.
    
    Note: This is a simplified version using price action as proxy.
    In production, would use actual options PCR data from CBOE or similar.
    
    For this implementation, we'll create a synthetic PCR based on:
    - Down days vs Up days ratio (bearish/bullish sentiment)

    The rolling window is backward-looking only (causal).
    """
    
    print("\n📊 Computing Synthetic PCR Sentiment...")
    
    # Calculate daily returns
    returns = df['Close'].pct_change()
    
    # Count up/down days in rolling window (backward-looking)
    window = 20
    
    up_days = (returns > 0).rolling(window=window).sum()
    down_days = (returns < 0).rolling(window=window).sum()
    
    # Synthetic PCR: higher value = more bearish sentiment
    pcr_synthetic = down_days / (up_days + 1e-10)  # Avoid division by zero
    
    print(f"✅ Computed synthetic PCR over {window}-day window")
    print(f"   Mean PCR: {pcr_synthetic.mean():.3f}")
    print(f"   Range: [{pcr_synthetic.min():.3f}, {pcr_synthetic.max():.3f}]")
    
    return pcr_synthetic


def _candidate_signals(df):
    """Causal candidate strategy signals for the selector (dict of target series).

    Each signal is decided at close t and will be shifted by 1 day before earning
    returns, so it never earns the same-day return.
    """
    ma20 = df['Close'].rolling(20).mean()
    std20 = df['Close'].rolling(20).std()

    signals = {
        # 20-day momentum (sign of 20-day price change)
        'trend_following': pd.Series(np.sign(df['Close'].diff(20).fillna(0.0)), index=df.index),
        # Z-score mean reversion
        'mean_reversion': -pd.Series(np.sign(((df['Close'] - ma20) / std20).fillna(0.0)), index=df.index),
        # Breakout vs previous day's range
        'breakout': pd.Series(
            np.where(df['Close'].values > df['High'].shift(1).values, 1,
                     np.where(df['Close'].values < df['Low'].shift(1).values, -1, 0)),
            index=df.index),
    }
    return signals


def ml_strategy_selector(df, regime_series):
    """
    Implement ML-based dynamic strategy selection (CAUSAL).

    Instead of fixed weights, select best-performing strategy for each regime.
    Uses historical performance within each regime to make selections.

    Causality: candidate returns are computed with `positions.shift(1)` so a
    signal at close t only earns the return from day t+1 onward (F01 fix). The
    selection per regime is reported as an in-sample diagnostic; production use
    must re-select on prior history only (see walk-forward in week1 module).
    """
    
    print("\n🤖 Training ML Strategy Selector (causal returns)...")

    signals = _candidate_signals(df)
    daily_returns = df['Close'].pct_change().fillna(0.0)

    # Precompute causal, cost-adjusted returns per candidate once.
    strat_net_returns = {}
    for strat_name, targets in signals.items():
        positions_exec = pd.Series(targets, index=df.index).shift(1, fill_value=0.0)
        gross = daily_returns * positions_exec
        turnover = pd.Series(targets, index=df.index).diff().abs()
        if len(turnover) > 0:
            turnover.iloc[0] = abs(pd.Series(targets, index=df.index).iloc[0])
            turnover.iloc[-1] += abs(pd.Series(targets, index=df.index).iloc[-1])
        costs = (turnover * COST_BPS / 1e4).fillna(0.0)
        strat_net_returns[strat_name] = gross - costs

    # Calculate returns for each strategy across all regimes
    regime_performance = {}
    
    for regime_id in sorted(regime_series.unique()):
        mask = (regime_series == regime_id)
        
        print(f"\n   Regime {int(regime_id)}: Testing strategies...")
        
        regime_returns = {}
        
        for strat_name, net_ret in strat_net_returns.items():
            # Causal returns restricted to days the regime was active.
            strat_ret_regime = net_ret[mask.reindex(net_ret.index).fillna(False)]

            # Cumulative return in regime (net of costs)
            cum_return = float((1 + strat_ret_regime).prod() - 1) if len(strat_ret_regime) else 0.0

            regime_returns[strat_name] = cum_return
        
        # Select best strategy for this regime (stable tie-break by name order)
        best_strategy = max(sorted(regime_returns), key=regime_returns.get)
        regime_performance[int(regime_id)] = {
            'best_strategy': best_strategy,
            'returns_by_strategy': regime_returns,
        }
        
        print(f"      Best: {best_strategy} ({regime_returns[best_strategy]*100:.2f}% net return)")
    
    return regime_performance


def sentiment_filtered_ensemble(df, pcr_series):
    """
    Implement ensemble with sentiment filtering.
    
    Only enter trades when PCR indicates favorable sentiment:
    - Bullish filter: Enter long only when PCR < threshold (optimism)
    - Bearish filter: Enter short only when PCR > threshold (pessimism)

    Signals are decided at close t; evaluation shifts positions by 1 day.
    """
    
    print("\n🎭 Implementing Sentiment-Filtered Ensemble...")
    
    # Define sentiment thresholds
    bullish_threshold = 0.8   # PCR below this = optimistic → allow longs
    bearish_threshold = 1.2   # PCR above this = pessimistic → allow shorts
    
    # Create simple ensemble signal (average of trend + mean reversion)
    ma_trend = df['Close'].rolling(50).mean()
    momentum_signal = np.sign(df['Close'] - ma_trend)
    
    z_score = (df['Close'] - df['Close'].rolling(20).mean()) / df['Close'].rolling(20).std()
    mean_rev_signal = -np.sign(z_score)
    
    # Combined signal: average of both approaches
    ensemble_signal = (momentum_signal + mean_rev_signal) / 2

    pcr_aligned = pcr_series.reindex(df.index)

    # Apply sentiment filters
    filtered_position = np.where(
        (pcr_aligned < bullish_threshold) & (ensemble_signal > 0), 1,  # Long if optimistic & bullish signal
        np.where(
            (pcr_aligned > bearish_threshold) & (ensemble_signal < 0), -1,  # Short if pessimistic & bearish signal
            0  # Otherwise flat
        )
    )

    print(f"✅ Sentiment filters applied:")
    print(f"   Bullish threshold: PCR < {bullish_threshold}")
    print(f"   Bearish threshold: PCR > {bearish_threshold}")
    
    return pd.Series(filtered_position, index=df.index)


def reinforcement_learning_sizing(df, base_signal):
    """
    Implement simplified RL framework for position sizing.
    
    Instead of binary (+1/-1/0), use continuous positions based on:
    - Signal strength (confidence)
    - Volatility regime
    - Recent performance
    
    This is a simplified Q-learning approach without full training loop.

    All state features are backward-looking (causal). The returned targets are
    decided at close t and must be shifted before earning returns.
    """
    
    print("\n🧠 Implementing RL-Based Position Sizing...")
    
    # State features for RL agent (backward-looking only)
    returns = df['Close'].pct_change()
    volatility = returns.rolling(20).std() * np.sqrt(252)
    
    # Simple Q-table approximation (not trained, just heuristic)
    # In production, would train with actual rewards
    
    # Position size based on signal confidence and volatility
    base_signal = pd.Series(base_signal, index=df.index)
    signal_strength = np.abs(base_signal.fillna(0.0))  # How strong is the signal?

    vol_series = (volatility + 0.01).fillna(0.01)      # Avoid div by zero / NaN warmup
    
    # Scale position by inverse volatility (risk parity principle)
    vol_adjusted_size = signal_strength / vol_series
    
    # Cap at maximum position size of 2x leverage
    max_position = 2.0
    rl_positions = np.clip(vol_adjusted_size * base_signal.fillna(0.0), -max_position, max_position)
    
    print(f"✅ RL-based sizing implemented")
    print(f"   Max position: {max_position}x leverage")
    print(f"   Average |position|: {np.mean(np.abs(rl_positions)):.3f}")
    
    return pd.Series(rl_positions, index=df.index)


def run_phase3_analysis(df):
    """Run complete Phase 3 analysis (causal)."""
    
    print("\n" + "="*80)
    print("PHASE 3: ADVANCED FEATURES IMPLEMENTATION (CAUSAL)")
    print("="*80 + "\n")
    
    # Step 1: Detect market regimes (expanding-window causal calibration)
    regime_series = detect_market_regimes(df, n_clusters=3)
    
    # Step 2: Compute PCR sentiment (backward-looking rolling window)
    pcr_series = compute_pcr_sentiment(df)
    
    # Step 3: Train ML strategy selector (causal candidate returns)
    regime_performance = ml_strategy_selector(df, regime_series)
    
    # Step 4: Implement sentiment-filtered ensemble
    sentiment_positions = sentiment_filtered_ensemble(df, pcr_series)
    
    # Step 5: Apply RL-based position sizing
    rl_positions = reinforcement_learning_sizing(df, sentiment_positions)
    
    return {
        'regime_series': regime_series,
        'pcr_series': pcr_series,
        'regime_performance': regime_performance,
        'sentiment_positions': sentiment_positions,
        'rl_positions': rl_positions,
    }


def evaluate_advanced_strategies(df, phase3_results):
    """Evaluate the advanced strategies using the SHARED causal engine (audit 004 A04-16).

    Delegates to `week1_macd_refinement.CausalBacktester` for one execution clock,
    fill model and cost accounting across Week 1 / Phase 2 / Phase 3. Fixes A04-03
    (no gap capture before entry) and A04-04 (costs only on executed notional).
    """
    from week1_macd_refinement import CausalBacktester, compute_metrics as _engine_metrics

    print("\n" + "="*80)
    print("EVALUATING ADVANCED STRATEGIES (SHARED CAUSAL ENGINE)")
    print("="*80 + "\n")

    results = []

    for name, targets in [
        ("Sentiment-Filtered Ensemble", phase3_results['sentiment_positions']),
        ("RL-Based Position Sizing", phase3_results['rl_positions']),
    ]:
        # Round continuous RL positions to {-1, 0, +1} direction for the engine.
        tgt = pd.Series(targets, index=df.index)
        direction = pd.Series(0, index=df.index, dtype=int)
        direction[tgt > 0.5] = 1
        direction[tgt < -0.5] = -1

        bt = CausalBacktester(df, cost_bps=COST_BPS, slippage_bps=0.0,
                              initial_capital=10_000.0, stop_mode="none")
        result = bt.run(direction, warmup=0)

        equity = result.equity_curve()
        net_ret = equity.pct_change().fillna(0.0) if len(equity) >= 2 else pd.Series(0.0, index=df.index)

        cum_return_net = float((1 + net_ret).prod() - 1)
        cum_series = (1 + net_ret).cumprod()
        running_max = cum_series.cummax()
        drawdown = (cum_series - running_max) / running_max
        max_dd = abs(float(drawdown.min()))

        metrics = _engine_metrics(equity, 10_000.0)

        results.append({
            "strategy_name": name,
            "total_return_pct": cum_return_net * 100,
            "max_drawdown_pct": max_dd * 100,
            "sharpe_ratio": metrics.get("sharpe_ratio"),   # new key contract
            "sharpe": metrics.get("sharpe_ratio"),          # legacy alias (same value)
            "return_dd_ratio": ((cum_return_net * 100) / (max_dd * 100) if max_dd > 0 else None),
        })

        print(f"✅ {name}")
        sharpe_str = (f"{metrics['sharpe_ratio']:.3f}"
                      if metrics.get("sharpe_ratio") is not None else "N/A")
        print(f"   Return (net): {results[-1]['total_return_pct']:>7.2f}%")
        print(f"   MaxDD:      {results[-1]['max_drawdown_pct']:>6.2f}%")
        print(f"   Sharpe(net):{sharpe_str:>8}")

    return results


def save_phase3_report(phase3_results, evaluation_results):
    """Save Phase 3 report (strict JSON)."""
    
    report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "phase": "Phase 3 - Advanced Features",
            "components_implemented": [
                "Market Regime Detection (causal expanding-window thresholds)",
                "PCR Sentiment Integration", 
                "ML-Based Dynamic Strategy Selection (causal returns)",
                "Sentiment-Filtered Ensemble",
                "RL-Based Position Sizing"
            ],
            "limitations": [SHORT_NOTE,
                            "Regime selector performance is an in-sample diagnostic; "
                            "production selection must use walk-forward on prior history."],
        },
        
        "market_regimes": {
            "n_clusters": 3,
            "distribution": phase3_results['regime_series'].value_counts().sort_index().to_dict(),
        },
        
        "sentiment_analysis": {
            "mean_pcr": float(phase3_results['pcr_series'].mean()),
            "min_pcr": float(phase3_results['pcr_series'].min()),
            "max_pcr": float(phase3_results['pcr_series'].max()),
        },
        
        "regime_strategy_performance": {str(k): v for k, v in phase3_results['regime_performance'].items()},
        
        "advanced_strategies_evaluation": evaluation_results,
    }
    
    output_file = Path("results/phase3_advanced_features_report.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(report, f, indent=2, default=str, allow_nan=False)
    
    print(f"\n✅ Phase 3 report saved to: {output_file}")


def main():
    """Main execution function."""
    
    # Load data (validated loader from the locked causal module)
    df = load_data()
    
    # Run Phase 3 analysis (causal)
    phase3_results = run_phase3_analysis(df)
    
    # Evaluate advanced strategies (causal, net of costs)
    evaluation_results = evaluate_advanced_strategies(df, phase3_results)
    
    # Save report
    save_phase3_report(phase3_results, evaluation_results)
    
    print("\n" + "="*80)
    print("✅ PHASE 3 COMPLETE!")
    print("="*80)
    print(f"\nImplemented advanced features (causal execution):")
    print(f"   • Market regime detection (expanding-window calibration)")
    print(f"   • PCR sentiment integration") 
    print(f"   • ML-based dynamic strategy selection")
    print(f"   • Sentiment-filtered ensemble")
    print(f"   • RL-based position sizing")
    print(SHORT_NOTE)


if __name__ == "__main__":
    main()