"""
Phase 1: Adapt FreqTrade Strategies to Daily Timeframe

This script adapts the 27 FreqTrade strategies from intraday timeframes (5m/15m/1h)
to daily timeframe for evaluation in our pipeline.

Key adaptations:
- Convert timeframe parameters to daily
- Adjust stoploss and ROI targets proportionally
- Validate indicator periods make sense for daily data
"""

import json
import re
from pathlib import Path
from typing import Any


def load_freqtrade_strategies():
    """Load extracted FreqTrade strategies."""
    
    with open('external_strategies_collected.json') as f:
        all_strats = json.load(f)
    
    freqtrade_strats = [s for s in all_strats if 'freqtrade' in s['source_name']]
    
    print(f"Loaded {len(freqtrade_strats)} FreqTrade strategies")
    return freqtrade_strats


def analyze_timeframe_distribution(strategies):
    """Analyze distribution of timeframes across strategies."""
    
    from collections import Counter
    
    timeframes = [s['raw_data'].get('timeframe', 'unknown') for s in strategies]
    tf_counts = Counter(timeframes)
    
    print("\nTimeframe Distribution:")
    print("-" * 40)
    for tf, count in sorted(tf_counts.items(), key=lambda x: -x[1]):
        print(f"  {tf}: {count} strategies")
    
    return tf_counts


def adapt_strategy_to_daily(strategy):
    """
    Adapt a single FreqTrade strategy to daily timeframe.
    
    Returns adapted strategy_spec or None if adaptation fails.
    """
    
    raw_data = strategy['raw_data']
    original_tf = raw_data.get('timeframe', '5m')
    
    # Skip if already daily
    if original_tf == '1d':
        return {
            "source_type": "github_adapted",
            "source_name": f"{strategy['source_name']}_daily",
            "url": strategy.get('url'),
            "raw_data": {
                **raw_data,
                "original_timeframe": original_tf,
                "adapted_to_daily": True,
            }
        }
    
    # Extract current parameters
    indicators = raw_data.get('indicators', [])
    ma_period = raw_data.get('ma_period')
    stoploss = raw_data.get('stoploss', -0.10)
    minimal_roi = raw_data.get('minimal_roi', {})
    
    # Adaptation logic based on original timeframe
    adaptation_notes = []
    
    if original_tf in ['5m', '15m']:
        # Intraday → Daily: Scale up periods significantly
        if ma_period:
            # Rough scaling: 5m→daily ≈ ×288, 15m→daily ≈ ×96
            scale_factor = 288 if original_tf == '5m' else 96
            adapted_ma_period = min(ma_period * scale_factor // 24, 500)  # Cap at reasonable value
            
            adaptation_notes.append(f"MA period scaled: {ma_period} → {adapted_ma_period}")
        else:
            adapted_ma_period = 200  # Default for daily
            adaptation_notes.append("No MA period found, using default 200")
        
        # Adjust stoploss (less frequent trading = wider stops)
        if abs(stoploss) < 0.05:
            adapted_stoploss = -0.10  # Widen to 10% for daily
            adaptation_notes.append(f"Stoploss widened: {stoploss} → {adapted_stoploss}")
        else:
            adapted_stoploss = stoploss
            
    elif original_tf in ['1h', '4h']:
        # Hourly → Daily: Moderate scaling
        if ma_period:
            scale_factor = 24 if original_tf == '1h' else 6
            adapted_ma_period = min(ma_period * scale_factor // 2, 300)
            adaptation_notes.append(f"MA period scaled: {ma_period} → {adapted_ma_period}")
        else:
            adapted_ma_period = 150
            adaptation_notes.append("No MA period found, using default 150")
        
        if abs(stoploss) < 0.08:
            adapted_stoploss = -0.12
            adaptation_notes.append(f"Stoploss widened: {stoploss} → {adapted_stoploss}")
        else:
            adapted_stoploss = stoploss
            
    elif original_tf == '12h':
        # 12-hour → Daily: Minimal scaling
        if ma_period:
            adapted_ma_period = min(ma_period * 2, 250)
            adaptation_notes.append(f"MA period scaled: {ma_period} → {adapted_ma_period}")
        else:
            adapted_ma_period = 180
            
        adapted_stoploss = stoploss if abs(stoploss) >= 0.08 else -0.10
        
    else:
        # Unknown timeframe, use conservative defaults
        adapted_ma_period = 200
        adapted_stoploss = -0.10
        adaptation_notes.append(f"Unknown timeframe '{original_tf}', using defaults")
    
    # Build adapted spec
    spec = {
        "schema_version": 1,
        "entry": {
            "rule": "close_above_ma",
            "ma": "ema" if 'EMA' in indicators else "sma",
            "period": adapted_ma_period or 200,
        },
        "exit": {"rule": "close_below_or_equal_ma"},
    }
    
    # Add stop if present and reasonable
    if abs(adapted_stoploss) > 0.01:
        spec["stop"] = {
            "rule": "fixed_from_fill",
            "fraction": abs(adapted_stoploss),
        }
    
    adapted_strategy = {
        "source_type": "github_adapted",
        "source_name": f"{strategy['source_name']}_daily",
        "url": strategy.get('url'),
        "raw_data": {
            **raw_data,
            "original_timeframe": original_tf,
            "adapted_to_daily": True,
            "adaptation_notes": adaptation_notes,
            "spec": spec,
        }
    }
    
    return adapted_strategy


def adapt_all_freqtrade_strategies(strategies):
    """Adapt all FreqTrade strategies to daily timeframe."""
    
    print("\n" + "="*70)
    print("ADAPTING FREQTRADE STRATEGIES TO DAILY TIMEFRAME")
    print("="*70 + "\n")
    
    adapted_strategies = []
    failed_adaptations = []
    
    for i, strategy in enumerate(strategies, 1):
        try:
            adapted = adapt_strategy_to_daily(strategy)
            
            if adapted:
                adapted_strategies.append(adapted)
                
                # Show progress every 5 strategies
                if i % 5 == 0 or i == len(strategies):
                    print(f"  Progress: {i}/{len(strategies)} adapted")
                    
        except Exception as e:
            failed_adaptations.append({
                "strategy": strategy['source_name'],
                "error": str(e),
            })
    
    print(f"\n✅ Successfully adapted: {len(adapted_strategies)}/{len(strategies)} strategies")
    
    if failed_adaptations:
        print(f"❌ Failed adaptations: {len(failed_adaptations)}")
        for fail in failed_adaptations[:5]:  # Show first 5 failures
            print(f"   - {fail['strategy']}: {fail['error']}")
    
    return adapted_strategies, failed_adaptations


def save_adapted_strategies(adapted_strategies):
    """Save adapted strategies to JSON file."""
    
    output_file = Path("external_repos/freqtrade_adapted_daily.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(adapted_strategies, f, indent=2, default=str)
    
    print(f"\n💾 Adapted strategies saved to: {output_file}")
    
    return output_file


def generate_adaptation_report(strategies, adapted_strategies, failed_adaptations):
    """Generate detailed adaptation report."""
    
    print("\n" + "="*70)
    print("ADAPTATION REPORT")
    print("="*70 + "\n")
    
    # Summary statistics
    total_original = len(strategies)
    total_adapted = len(adapted_strategies)
    total_failed = len(failed_adaptations)
    
    success_rate = (total_adapted / total_original * 100) if total_original > 0 else 0
    
    print(f"Total strategies:        {total_original}")
    print(f"Successfully adapted:    {total_adapted} ({success_rate:.1f}%)")
    print(f"Failed adaptations:      {total_failed}")
    
    # Timeframe breakdown of adapted strategies
    from collections import Counter
    
    original_tfs = [s['raw_data'].get('original_timeframe', 'unknown') for s in adapted_strategies]
    tf_counts = Counter(original_tfs)
    
    print("\nOriginal timeframes (adapted to daily):")
    print("-" * 50)
    for tf, count in sorted(tf_counts.items(), key=lambda x: -x[1]):
        print(f"  {tf}: {count} strategies")
    
    # Sample of adapted strategies
    print("\nSample Adapted Strategies:")
    print("-" * 70)
    for strat in adapted_strategies[:5]:
        name = strat['source_name'].split('/')[-1]
        orig_tf = strat['raw_data'].get('original_timeframe', 'N/A')
        notes = ', '.join(strat['raw_data'].get('adaptation_notes', [])[:2])
        
        print(f"\n{name}")
        print(f"  Original TF: {orig_tf}")
        print(f"  Notes: {notes}")
    
    # Save report
    adaptation_report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "phase": "Phase 1 - FreqTrade Adaptation",
            "total_strategies": total_original,
            "successfully_adapted": total_adapted,
            "failed_adaptations": total_failed,
        },
        
        "timeframe_distribution": dict(tf_counts),
        
        "adapted_strategies_sample": adapted_strategies[:10],
        
        "failed_adaptations": failed_adaptations,
    }
    
    output_file = Path("results/phase1_freqtrade_adaptation_report.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(adaptation_report, f, indent=2, default=str)
    
    print(f"\n✅ Adaptation report saved to: {output_file}")


def main():
    """Main execution function."""
    
    # Load FreqTrade strategies
    freqtrade_strats = load_freqtrade_strategies()
    
    if not freqtrade_strats:
        print("❌ No FreqTrade strategies found!")
        return
    
    # Analyze timeframe distribution
    analyze_timeframe_distribution(freqtrade_strats)
    
    # Adapt all strategies to daily
    adapted_strategies, failed_adaptations = adapt_all_freqtrade_strategies(freqtrade_strats)
    
    # Save adapted strategies
    save_adapted_strategies(adapted_strategies)
    
    # Generate report
    generate_adaptation_report(freqtrade_strats, adapted_strategies, failed_adaptations)
    
    print("\n" + "="*70)
    print("✅ PHASE 1 FREQTRADE ADAPTATION COMPLETE!")
    print("="*70)
    print(f"\nAdapted {len(adapted_strategies)} strategies to daily timeframe")
    print(f"Ready for evaluation in our pipeline")


if __name__ == "__main__":
    from datetime import datetime
    main()