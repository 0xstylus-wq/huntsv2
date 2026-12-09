"""
Comprehensive Multi-Source Strategy Analysis Report
Generates detailed comparison of all strategies from multiple sources.
"""

import json
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime


def load_all_results():
    """Load results from orchestrator and external sources."""
    
    # Load orchestrator report
    with open('results/top50_strategies_report.json') as f:
        orchestrator_report = json.load(f)
    
    # Load external strategies collected
    with open('external_strategies_collected.json') as f:
        external_strats = json.load(f)
    
    return orchestrator_report, external_strats


def analyze_local_strategies(report):
    """Analyze the 100 local strategies from research.db."""
    
    print("\n" + "="*80)
    print("ANÁLISIS DE ESTRATEGIAS LOCALES (research.db)")
    print("="*80 + "\n")
    
    top_strategies = report['top_50_strategies']
    
    # Filter successful ones with positive returns
    profitable = [s for s in top_strategies if s['total_return_pct'] > 0]
    
    print(f"Estrategias evaluadas: {len(top_strategies)}")
    print(f"Estrategias rentables: {len(profitable)}\n")
    
    # Top performers by return
    sorted_by_return = sorted(top_strategies, key=lambda x: x['total_return_pct'], reverse=True)
    
    print("TOP 10 POR RETORNO TOTAL:")
    print("-"*80)
    for i, strat in enumerate(sorted_by_return[:10], 1):
        ret = strat['total_return_pct']
        dd = strat['max_drawdown_pct']
        trades = strat['n_trades']
        
        # Try to decode strategy ID to get config info
        config_id = strat.get('config_hash', 'unknown')[:16]
        
        print(f"{i:2d}. {config_id}... | Return: {ret:>7.2f}% | MaxDD: {dd:>6.2f}% | Trades: {trades}")
    
    # Best risk-adjusted (using return/drawdown ratio)
    for strat in top_strategies:
        if strat['max_drawdown_pct'] != 0:
            strat['return_dd_ratio'] = abs(strat['total_return_pct'] / strat['max_drawdown_pct'])
        else:
            strat['return_dd_ratio'] = 0
    
    sorted_by_ratio = sorted(top_strategies, key=lambda x: x.get('return_dd_ratio', 0), reverse=True)
    
    print("\nTOP 10 POR RATIO RETORNO/DRAWDOWN:")
    print("-"*80)
    for i, strat in enumerate(sorted_by_ratio[:10], 1):
        ret = strat['total_return_pct']
        dd = strat['max_drawdown_pct']
        ratio = strat.get('return_dd_ratio', 0)
        
        print(f"{i:2d}. Return/DD Ratio: {ratio:>6.2f} | Return: {ret:>7.2f}% | MaxDD: {dd:>6.2f}%")
    
    return sorted_by_return, sorted_by_ratio


def analyze_external_strategies(external_strats):
    """Analyze strategies from GitHub and papers."""
    
    print("\n" + "="*80)
    print("ANÁLISIS DE ESTRATEGIAS EXTERNAS (GitHub/Papers)")
    print("="*80 + "\n")
    
    # Group by source type
    freqtrade = [s for s in external_strats if 'freqtrade' in s['source_name']]
    quant_trading = [s for s in external_strats if 'quant-trading' in s['source_name']]
    papers = [s for s in external_strats if s['source_type'] == 'paper']
    
    print(f"FreqTrade strategies: {len(freqtrade)}")
    print(f"QuantTrading strategies: {len(quant_trading)}")
    print(f"Paper-based strategies: {len(papers)}\n")
    
    # Show sample of each type
    print("MUESTRA DE ESTRATEGIAS FREQTRADE:")
    print("-"*80)
    for strat in freqtrade[:5]:
        name = strat['source_name'].split('/')[-1]
        indicators = ', '.join(strat['raw_data'].get('indicators', []))
        timeframe = strat['raw_data'].get('timeframe', 'N/A')
        print(f"  • {name:30s} | TF: {timeframe:5s} | Indicators: {indicators}")
    
    print("\nMUESTRA DE ESTRATEGIAS QUANTTRADING:")
    print("-"*80)
    for strat in quant_trading[:5]:
        name = strat['source_name'].split('/')[-1]
        stype = strat['raw_data'].get('strategy_type', 'N/A')
        params = strat['raw_data'].get('parameters', {})
        param_str = ', '.join(f"{k}={v}" for k, v in list(params.items())[:2]) if params else "custom"
        print(f"  • {name:30s} | Type: {stype:20s} | Params: {param_str}")
    
    print("\nMUESTRA DE PAPERS ACADÉMICOS:")
    print("-"*80)
    for strat in papers[:10]:
        title = strat['raw_data'].get('paper_title', 'Unknown')[:60]
        print(f"  • {title}...")
    
    return freqtrade, quant_trading, papers


def generate_comparison_matrix(local_top, external_all):
    """Generate comparison matrix between local and external strategies."""
    
    print("\n" + "="*80)
    print("MATRIZ DE COMPARACIÓN: LOCALES VS EXTERNAS")
    print("="*80 + "\n")
    
    # Local strategy characteristics (from research.db)
    local_characteristics = {
        "total_strategies": 100,
        "ma_types": ["SMA", "EMA"],
        "periods": [20, 50, 100, 150, 200],
        "filters": ["none", "volume_20d"],
        "stops": ["none", "1%", "2%", "3%", "5%"],
        "best_return": max(s['total_return_pct'] for s in local_top),
        "median_return": np.median([s['total_return_pct'] for s in local_top]),
    }
    
    # External strategy characteristics
    external_characteristics = {
        "freqtrade_count": len([s for s in external_all if 'freqtrade' in s['source_name']]),
        "quant_trading_count": len([s for s in external_all if 'quant-trading' in s['source_name']]),
        "papers_count": len([s for s in external_all if s['source_type'] == 'paper']),
        "indicator_types": set(),
        "timeframes": set(),
    }
    
    # Extract indicators and timeframes from external strategies
    for strat in external_all:
        indicators = strat['raw_data'].get('indicators', [])
        for ind in indicators:
            external_characteristics["indicator_types"].add(ind)
        
        tf = strat['raw_data'].get('timeframe')
        if tf:
            external_characteristics["timeframes"].add(tf)
    
    print("CARACTERÍSTICAS COMPARADAS:")
    print("-"*80)
    print(f"\n{'Métrica':<30} {'Locales':<25} {'Externas':<25}")
    print("-"*80)
    print(f"{'Total estrategias':<30} {local_characteristics['total_strategies']:<25} {len(external_all):<25}")
    print(f"{'Tipos de indicadores':<30} {'SMA, EMA':<25} {', '.join(sorted(external_characteristics['indicator_types'])):<25}")
    print(f"{'Timeframes':<30} {'Daily only':<25} {', '.join(sorted(external_characteristics['timeframes'])) if external_characteristics['timeframes'] else 'Mixed':<25}")
    print(f"{'Mejor retorno':<30} {local_characteristics['best_return']:>6.2f}%{'':<18} {'N/A (no evaluadas)':<25}")
    print(f"{'Retorno mediano':<30} {local_characteristics['median_return']:>6.2f}%{'':<18} {'N/A':<25}")
    
    return local_characteristics, external_characteristics


def generate_recommendations(local_analysis, external_analysis):
    """Generate recommendations based on analysis."""
    
    print("\n" + "="*80)
    print("RECOMENDACIONES Y PRÓXIMOS PASOS")
    print("="*80 + "\n")
    
    recommendations = [
        {
            "category": "Estrategias Locales",
            "priority": "ALTA",
            "recommendation": "Las estrategias SMA/EMA con períodos largos (150-200) muestran mejor consistencia.",
            "action": "Implementar ensemble de las top 10 estrategias locales con risk parity weighting."
        },
        {
            "category": "FreqTrade Strategies",
            "priority": "MEDIA", 
            "recommendation": "Las 27 estrategias FreqTrade requieren adaptación a daily timeframe y validación.",
            "action": "Normalizar parámetros (timeframe, stoploss) y evaluar en nuestro pipeline."
        },
        {
            "category": "QuantTrading",
            "priority": "MEDIA",
            "recommendation": "Estrategias como Pairs Trading y London Breakout necesitan datos adicionales.",
            "action": "Implementar versiones simplificadas para backtesting inicial."
        },
        {
            "category": "Papers Académicos",
            "priority": "BAJA (exploratoria)",
            "recommendation": "49 papers identificados, pero mayoría requieren implementación compleja.",
            "action": "Seleccionar 5-10 papers con estrategias simples y replicables para prueba de concepto."
        },
        {
            "category": "Gestión de Riesgo",
            "priority": "ALTA",
            "recommendation": "Combinar múltiples estrategias reduce drawdown pero también retorno esperado.",
            "action": "Usar weighting por Sharpe óptimo con límite de 5% por estrategia individual."
        },
    ]
    
    for rec in recommendations:
        print(f"\n[{rec['priority']}] {rec['category']}")
        print(f"  💡 {rec['recommendation']}")
        print(f"  → {rec['action']}")


def save_comprehensive_report(output_path="results/comprehensive_strategy_analysis.json"):
    """Save comprehensive analysis report."""
    
    # Load all data
    orchestrator_report, external_strats = load_all_results()
    
    # Analyze both sources
    local_sorted_return, local_sorted_ratio = analyze_local_strategies(orchestrator_report)
    freqtrade, quant_trading, papers = analyze_external_strategies(external_strats)
    
    # Generate comparison
    local_chars, external_chars = generate_comparison_matrix(local_sorted_return, external_strats)
    
    # Recommendations
    generate_recommendations((local_sorted_return, local_sorted_ratio), external_strats)
    
    # Build comprehensive report
    comprehensive_report = {
        "metadata": {
            "generated_at": datetime.now().isoformat(),
            "total_local_strategies": 100,
            "total_external_strategies": len(external_strats),
            "sources": ["research.db", "freqtrade-strategies", "quant-trading", "awesome-systematic-trading"],
        },
        
        "local_strategies_analysis": {
            "top_10_by_return": local_sorted_return[:10],
            "top_10_by_risk_adjusted": [
                {**s, "return_dd_ratio": s.get('return_dd_ratio', 0)} 
                for s in local_sorted_ratio[:10]
            ],
            "characteristics": local_chars,
        },
        
        "external_strategies_analysis": {
            "freqtrade_sample": freqtrade[:10],
            "quant_trading_sample": quant_trading[:5],
            "papers_sample": papers[:10],
            "characteristics": {
                **external_chars,
                "indicator_types": list(external_chars["indicator_types"]),
                "timeframes": list(external_chars["timeframes"]),
            }
        },
        
        "recommendations": [
            {
                "category": "Implementación inmediata",
                "items": [
                    "Ensemble de top 10 estrategias locales con risk parity",
                    "Adaptar FreqTrade strategies a daily timeframe",
                    "Backtest de Pair Trading y London Breakout"
                ]
            },
            {
                "category": "Investigación futura", 
                "items": [
                    "Replicar 5 papers académicos seleccionados",
                    "Explorar machine learning para optimización dinámica",
                    "Integrar señales de sentimiento (PCR, Twitter)"
                ]
            }
        ]
    }
    
    # Save report
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(comprehensive_report, f, indent=2, default=str)
    
    print(f"\n{'='*80}")
    print(f"✅ REPORTE COMPLETO GUARDADO EN: {output_file}")
    print(f"{'='*80}\n")
    
    return comprehensive_report


if __name__ == "__main__":
    report = save_comprehensive_report()