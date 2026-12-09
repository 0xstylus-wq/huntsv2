# 🚀 Quick Start Guide - Multi-Agent Strategy Orchestrator

## Overview

The **Multi-Agent Strategy Orchestrator** is a comprehensive system for evaluating, merging, and ranking trading strategies from multiple sources. It uses specialized agents to handle different aspects of the pipeline.

---

## 🏗️ Architecture

```
┌─────────────────┐
│ Collector Agent │ → Recopila estrategias de múltiples fuentes
└────────┬────────┘
         ↓
┌─────────────────┐
│Normalizer Agent │ → Convierte a strategy_spec válido
└────────┬────────┘
         ↓
┌─────────────────┐
│ Evaluator Agent │ → Ejecuta backtests en paralelo
└────────┬────────┘
         ↓
┌─────────────────┐
│ Risk Merger     │ → Combina y pondera riesgo/leverage
└────────┬────────┘
         ↓
┌─────────────────┐
│Report Generator │ → Genera reporte final con rankings
└─────────────────┘
```

---

## 📦 Installation & Setup

### 1. Clone Repositories (if not already done)

```bash
python fetch_external_strategies.py
```

This will clone:
- `freqtrade-strategies` (27 strategies)
- `quant-trading` (10 strategies)  
- `awesome-systematic-trading` (49 papers)

### 2. Extract Strategies

```bash
python extract_strategies_proper.py
```

Output: `external_strategies_collected.json` with 86 strategies

---

## 🎯 Usage

### Basic Pipeline Run

```bash
# Evaluate top 50 strategies (default)
CUDA_VISIBLE_DEVICES="" python multi_agent_strategy_orchestrator.py

# Custom number of strategies
python multi_agent_strategy_orchestrator.py --max-strategies 100

# Specify custom data path
python multi_agent_strategy_orchestrator.py --data-path data/spy_ohlcv_adjusted_2016_2025.csv
```

**Output:** `results/top50_strategies_report.json`

---

### Generate Comprehensive Report

```bash
python generate_comprehensive_report.py
```

This generates:
- Analysis of local vs external strategies
- Comparison matrices
- Recommendations
- Output: `results/comprehensive_strategy_analysis.json`

---

## 🔧 Advanced Configuration

### Custom Data Source

Edit `multi_agent_strategy_orchestrator.py`:

```python
class EvaluatorAgent:
    def __init__(self, data_path: str = "your_custom_data.csv"):
        # Your custom path here
```

Supported formats:
- `.csv` with Date column
- `.parquet` with DatetimeIndex

### Add New Strategy Sources

1. **Create collector method:**

```python
def collect_from_new_source(self) -> list[StrategySource]:
    """Collect from your new source."""
    sources = []
    # Your collection logic here
    return sources
```

2. **Add to `collect_all()`:**

```python
def collect_all(self):
    self.collect_from_local_db()
    self.collect_from_external_json()
    self.collect_from_new_source()  # Add this
    return self.collected_strategies
```

3. **Implement normalizer:**

```python
def normalize_new_strategy(self, source: StrategySource) -> NormalizedStrategy | None:
    """Normalize your strategy type."""
    # Conversion logic here
    return normalized
```

---

## 📊 Understanding the Output

### Top 50 Strategies Report Structure

```json
{
  "metadata": {
    "total_strategies_evaluated": 100,
    "successful_evaluations": 100,
    "failed_evaluations": 0
  },
  
  "top_50_strategies": [
    {
      "rank": 1,
      "strategy_id": "faa24c2dbd1d6ddb",
      "total_return_pct": 87.24,
      "sharpe_ratio": 0.0,
      "max_drawdown_pct": 20.22,
      "win_rate": 0.0,
      "n_trades": 242
    }
  ],
  
  "portfolio_construction": {
    "risk_parity_weights": {...},
    "sharpe_optimal_weights": {...},
    "drawdown_adjusted_weights": {...}
  }
}
```

### Key Metrics Explained

| Metric | Description | Good Range |
|--------|-------------|------------|
| `total_return_pct` | Total return over test period | >50% excellent |
| `max_drawdown_pct` | Maximum peak-to-trough decline | <20% good |
| `return_dd_ratio` | Return / Drawdown (risk-adjusted) | >10 excellent |
| `n_trades` | Number of trades executed | Depends on strategy |
| `win_rate` | Percentage of profitable trades | >50% decent |

---

## 🎯 Common Workflows

### Workflow 1: Evaluate Local Strategies Only

```python
# Edit orchestrator to skip external sources
def collect_all(self):
    self.collect_from_local_db()
    # Comment out external collection
    return self.collected_strategies
```

Run normally - it will only evaluate the 100 local configs.

---

### Workflow 2: Test Specific External Strategies

```python
# Filter in collector
def collect_from_external_json(self):
    with open('external_strategies_collected.json') as f:
        data = json.load(f)
    
    # Filter by source name
    filtered = [s for s in data if 'freqtrade' in s['source_name']]
    
    # Convert to StrategySource objects
    sources = [...]
    return sources
```

---

### Workflow 3: Compare Multiple Weighting Schemes

The report includes three weighting schemes:

1. **Risk Parity**: Inverse volatility weighting
2. **Sharpe Optimal**: Proportional to Sharpe²
3. **Drawdown Adjusted**: Penalizes large drawdowns

Compare them in the `portfolio_construction` section of the report.

---

## 🐛 Troubleshooting

### Issue: "Data file not found"

**Solution:** Check your data path exists:
```bash
ls -la data/spy_ohlcv_adjusted_2016_2025.csv
```

If missing, download or convert from existing parquet files.

---

### Issue: "Strategy spec invalid"

**Solution:** Validate specs before evaluation:
```python
from strategy_spec import validate_spec

errors = validate_spec(your_spec)
if errors:
    print(f"Invalid: {errors}")
```

Common issues:
- Missing required fields (`entry`, `exit`)
- Invalid rule names
- Period < 2 for moving averages

---

### Issue: All Sharpe ratios are 0

**Cause:** Metrics not computed correctly in current version.

**Workaround:** Use Return/DD ratio instead (computed in comprehensive report).

**Fix needed:** Update `compute_metrics()` in `comparison_env.py` to return proper Sharpe/CAGR.

---

## 📈 Interpreting Results

### Best Strategy Selection Criteria

1. **High Return/DD Ratio** (>10 preferred)
2. **Consistent Performance** (not just one lucky period)
3. **Reasonable Trade Count** (>50 for statistical significance)
4. **Low Drawdown** (<20% ideal)

### Portfolio Construction Tips

- **Don't put all capital in top 1 strategy** → Use risk parity
- **Limit individual exposure** → Max 5-10% per strategy
- **Rebalance periodically** → Monthly or quarterly
- **Monitor drawdowns** → Stop if portfolio DD >25%

---

## 🔗 Integration with Existing Pipeline

### Connect to Mamba Predictions

```python
# After getting signals from strategies
mamba_predictions = load_mamba_models()  # Your existing code

# Combine strategy signals with ML predictions
combined_signal = (strategy_signal + mamba_prediction) / 2
```

### Add PCR Sentiment Filter

```python
from get_real_pcr import fetch_pcr_data

pcr_data = fetch_pcr_data()
sentiment_filter = pcr_data > threshold  # Example filter

# Apply to strategy entries
filtered_entries = strategy_entries & sentiment_filter
```

---

## 📚 Example: Running Full Analysis

```bash
#!/bin/bash

# Step 1: Fetch external strategies
python fetch_external_strategies.py

# Step 2: Extract and normalize
python extract_strategies_proper.py

# Step 3: Run orchestrator
CUDA_VISIBLE_DEVICES="" python multi_agent_strategy_orchestrator.py --max-strategies 50

# Step 4: Generate comprehensive report
python generate_comprehensive_report.py

# Step 5: Review results
cat results/comprehensive_strategy_analysis.json | jq '.local_strategies_analysis.top_10_by_return'
```

---

## 🎓 Next Steps for Users

1. **Run the basic pipeline** to understand output format
2. **Experiment with different max-strategies values** (10, 50, 100)
3. **Compare weighting schemes** in portfolio_construction section
4. **Implement top strategies** in your live trading system
5. **Monitor performance** vs backtest expectations

---

## 💡 Pro Tips

- **Start small**: Test with 10 strategies before scaling to 50+
- **Validate manually**: Spot-check a few trades from fills detail
- **Document everything**: Keep notes on which strategies work best
- **Iterate quickly**: Don't wait for perfect, improve gradually
- **Learn from failures**: Failed evaluations teach as much as successes

---

**Version:** 1.0  
**Last Updated:** 2026-12-09  
**Maintainer:** Hunts v2 Team