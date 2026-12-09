"""
Extract strategies from cloned GitHub repos with proper parsing.
"""

import json
import re
from pathlib import Path
from typing import Any


def extract_freqtrade_strategies() -> list[dict[str, Any]]:
    """Extract FreqTrade strategies from user_data/strategies/."""
    strategies = []
    
    repo_path = Path("external_repos/freqtrade-strategies")
    strategies_dir = repo_path / "user_data" / "strategies"
    
    if not strategies_dir.exists():
        print(f"⚠️  Strategies directory not found: {strategies_dir}")
        return strategies
        
    for py_file in sorted(strategies_dir.glob("*.py")):
        try:
            content = py_file.read_text()
            
            # Find class definition inheriting from IStrategy
            class_match = re.search(
                r'class\s+(\w+)\s*\([^)]*IStrategy[^)]*\):', 
                content
            )
            
            if not class_match:
                continue
                
            class_name = class_match.group(1)
            
            # Extract timeframe
            timeframe_match = re.search(r"timeframe\s*=\s*['\"](\w+)['\"]", content)
            timeframe = timeframe_match.group(1) if timeframe_match else "5m"
            
            # Extract stoploss
            stoploss_match = re.search(r"stoploss\s*=\s*([-\d.]+)", content)
            stoploss = float(stoploss_match.group(1)) if stoploss_match else -0.10
            
            # Extract minimal_roi (dictionary of ROI targets)
            roi_match = re.search(r"minimal_roi\s*=\s*\{([^}]+)\}", content, re.DOTALL)
            roi_dict = {}
            if roi_match:
                roi_content = roi_match.group(1)
                # Parse key-value pairs like "0: 0.1, '30': 0.05"
                for pair in roi_content.split(','):
                    if ':' in pair:
                        parts = pair.split(':', 1)
                        if len(parts) == 2:
                            try:
                                key = parts[0].strip().strip("'\"")
                                value = float(parts[1].strip())
                                roi_dict[key] = value
                            except:
                                pass
            
            # Detect indicators used
            indicators = []
            indicator_patterns = {
                'SMA': r'\.rolling\([^)]+\)\.mean\(\)|sma\(',
                'EMA': r'\.ewm\(.*\)\.mean\(\)|ema\(',
                'RSI': r'rsi\(|RSI',
                'BBANDS': r'bbands|Bollinger',
                'MACD': r'macd\(|MACD',
                'ATR': r'atr\(|ATR',
                'ADX': r'adx\(|ADX',
            }
            
            for ind_name, pattern in indicator_patterns.items():
                if re.search(pattern, content, re.IGNORECASE):
                    indicators.append(ind_name)
            
            # Try to extract MA period from rolling/ewm calls
            ma_period = None
            period_match = re.search(r'\.rolling\((\d+)\)|\.ewm\(span=(\d+)', content)
            if period_match:
                ma_period = int(period_match.group(1) or period_match.group(2))
            
            # Build strategy_spec based on detected indicators
            spec = {
                "schema_version": 1,
                "entry": {
                    "rule": "close_above_ma",
                    "ma": "ema" if 'EMA' in indicators else "sma",
                    "period": ma_period or 200,
                },
                "exit": {"rule": "close_below_or_equal_ma"},
            }
            
            # Add stop if present
            if stoploss and abs(stoploss) > 0.01:
                spec["stop"] = {
                    "rule": "fixed_from_fill",
                    "fraction": abs(stoploss),
                }
            
            strategies.append({
                "source_type": "github",
                "source_name": f"freqtrade/{py_file.stem}",
                "url": f"https://github.com/freqtrade/freqtrade-strategies/blob/master/user_data/strategies/{py_file.name}",
                "raw_data": {
                    "class_name": class_name,
                    "timeframe": timeframe,
                    "stoploss": stoploss,
                    "minimal_roi": roi_dict,
                    "indicators": indicators,
                    "ma_period": ma_period,
                    "spec": spec,
                }
            })
            
        except Exception as e:
            print(f"⚠️  Error processing {py_file.name}: {e}")
            continue
            
    return strategies


def extract_quant_trading_strategies() -> list[dict[str, Any]]:
    """Extract QuantTrading strategies (je-suis-tm)."""
    strategies = []
    
    repo_path = Path("external_repos/quant-trading")
    
    # Map of known strategy files to their types
    strategy_map = {
        "Options Straddle backtest.py": {"name": "Options Straddle", "type": "volatility"},
        "Pair trading backtest.py": {"name": "Pairs Trading", "type": "statistical_arb"},
        "London Breakout backtest.py": {"name": "London Breakout", "type": "time_breakout"},
        "RSI Pattern Recognition backtest.py": {"name": "RSI Divergence", "type": "momentum"},
        "MACD Oscillator backtest.py": {"name": "MACD Crossover", "type": "trend_following"},
        "Parabolic SAR backtest.py": {"name": "Parabolic SAR", "type": "trend_reversal"},
        "Shooting Star backtest.py": {"name": "Shooting Star Pattern", "type": "candlestick"},
        "Awesome Oscillator backtest.py": {"name": "Awesome Oscillator", "type": "momentum"},
        "Dual Thrust backtest.py": {"name": "Dual Thrust", "type": "breakout"},
        "Bollinger Bands Pattern Recognition backtest.py": {"name": "Bollinger Bands", "type": "mean_reversion"},
    }
    
    for filename, info in strategy_map.items():
        file_path = repo_path / filename
        if not file_path.exists():
            continue
            
        try:
            content = file_path.read_text()
            
            # Extract parameters based on strategy type
            params = {}
            
            if "RSI" in info["type"]:
                rsi_match = re.search(r'rsi_period\s*=\s*(\d+)', content)
                if rsi_match:
                    params["rsi_period"] = int(rsi_match.group(1))
                    
            elif "MACD" in info["name"]:
                macd_fast = re.search(r'short_ema\s*=\s*(\d+)', content)
                macd_slow = re.search(r'long_ema\s*=\s*(\d+)', content)
                if macd_fast and macd_slow:
                    params["macd_fast"] = int(macd_fast.group(1))
                    params["macd_slow"] = int(macd_slow.group(1))
                    
            elif "Bollinger" in info["name"]:
                bb_period = re.search(r'window\s*=\s*(\d+)', content)
                bb_std = re.search(r'num_std\s*=\s*([\d.]+)', content)
                if bb_period:
                    params["bb_period"] = int(bb_period.group(1))
                if bb_std:
                    params["bb_std"] = float(bb_std.group(1))
            
            # Build basic spec (these are complex strategies, so we simplify)
            spec = {
                "schema_version": 1,
                "entry": {"rule": "always_long"},  # Most of these have custom entry logic
                "exit": {"rule": "never"},
            }
            
            strategies.append({
                "source_type": "github",
                "source_name": f"quant-trading/{info['name']}",
                "url": f"https://github.com/je-suis-tm/quant-trading/blob/master/{filename.replace(' ', '%20')}",
                "raw_data": {
                    "strategy_type": info["type"],
                    "parameters": params,
                    "spec": spec,
                }
            })
            
        except Exception as e:
            print(f"⚠️  Error processing {filename}: {e}")
            continue
            
    return strategies


def extract_papers_strategies() -> list[dict[str, Any]]:
    """Extract paper-based strategies from awesome-systematic-trading."""
    strategies = []
    
    repo_path = Path("external_repos/awesome-systematic-trading")
    readme_path = repo_path / "README.md"
    
    if not readme_path.exists():
        print(f"⚠️  README not found: {readme_path}")
        return strategies
        
    content = readme_path.read_text()
    
    # Parse the table of papers with links
    # Pattern: | Strategy Name | [Open](url) |
    paper_pattern = r'\|\s*([^\|]+)\s*\|\s*\[Open\]\(([^\)]+)\)'
    
    matches = re.findall(paper_pattern, content)
    
    for title, url in matches[:50]:  # Limit to first 50 papers
        title = title.strip()
        
        # Skip non-English or irrelevant entries
        if not title or len(title) < 10:
            continue
            
        # Create a basic spec (papers have complex strategies)
        spec = {
            "schema_version": 1,
            "entry": {"rule": "always_long"},
            "exit": {"rule": "never"},
        }
        
        strategies.append({
            "source_type": "paper",
            "source_name": f"awesome-systematic-trading/{title[:60]}",
            "url": url,
            "raw_data": {
                "paper_title": title,
                "spec": spec,
            }
        })
        
    return strategies


def main():
    """Main extraction function."""
    print("\n" + "="*70)
    print("EXTRACTING STRATEGIES FROM CLONED REPOS")
    print("="*70 + "\n")
    
    all_strategies = []
    
    # 1. FreqTrade strategies
    print("📦 [1/3] Extracting FreqTrade strategies...")
    freqtrade_strats = extract_freqtrade_strategies()
    print(f"  ✓ Found {len(freqtrade_strats)} FreqTrade strategies")
    all_strategies.extend(freqtrade_strats)
    
    # 2. QuantTrading strategies  
    print("\n📦 [2/3] Extracting QuantTrading strategies...")
    quant_strats = extract_quant_trading_strategies()
    print(f"  ✓ Found {len(quant_strats)} QuantTrading strategies")
    all_strategies.extend(quant_strats)
    
    # 3. Paper-based strategies
    print("\n📦 [3/3] Extracting paper-based strategies...")
    paper_strats = extract_papers_strategies()
    print(f"  ✓ Found {len(paper_strats)} paper-based strategies")
    all_strategies.extend(paper_strats)
    
    # Save to JSON
    output_file = Path("external_strategies_collected.json")
    with open(output_file, 'w') as f:
        json.dump(all_strategies, f, indent=2, default=str)
        
    print("\n" + "="*70)
    print(f"✅ TOTAL STRATEGIES EXTRACTED: {len(all_strategies)}")
    print(f"💾 Saved to: {output_file}")
    print("="*70 + "\n")
    
    # Print summary by source type
    from collections import Counter
    source_counts = Counter(s["source_type"] for s in all_strategies)
    print("\n📊 Breakdown by source:")
    for source_type, count in source_counts.most_common():
        print(f"  - {source_type}: {count}")


if __name__ == "__main__":
    main()