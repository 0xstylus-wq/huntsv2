"""
╔═══════════════════════════════════════════════════════════════╗
║  FETCH EXTERNAL STRATEGIES                                    ║
║                                                               ║
║  Descarga y normaliza estrategias de repos GitHub populares: ║
║  - FreqTrade Strategies (crypto focus)                       ║
║  - QuantTrading by je-suis-tm (multi-asset)                  ║
║  - Awesome Systematic Trading (papers coded)                 ║
╚══════════════════════════════════════════════════════════════╝

Este script:
1. Clona repositorios (shallow clone para velocidad)
2. Extrae clases de estrategia Python
3. Parsea indicadores y parámetros
4. Convierte a strategy_spec válido
5. Guarda en formato JSON para el orquestador
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any
import re


def clone_repo(url: str, target_dir: str = "external_repos") -> Path:
    """Clona un repositorio GitHub con depth=1."""
    repo_name = url.split("/")[-1].replace(".git", "")
    target_path = Path(target_dir) / repo_name
    
    if target_path.exists():
        print(f"  ✓ Repo ya existe: {target_path}")
        return target_path
        
    print(f"  📥 Clonando {repo_name}...")
    
    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", url, str(target_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        print(f"  ✓ Clonado exitosamente")
        return target_path
    except subprocess.CalledProcessError as e:
        print(f"  ❌ Error clonando: {e.stderr}")
        return None


def extract_freqtrade_strategies(repo_path: Path) -> list[dict[str, Any]]:
    """Extrae estrategias de FreqTrade (formato específico)."""
    strategies = []
    
    # Buscar archivos .py en strategies/
    strategies_dir = repo_path / "strategies"
    if not strategies_dir.exists():
        return strategies
        
    for py_file in strategies_dir.glob("*.py"):
        try:
            content = py_file.read_text()
            
            # Buscar clase que hereda de IStrategy
            class_match = re.search(
                r'class\s+(\w+)\s*\([^)]*IStrategy[^)]*\):', 
                content
            )
            
            if not class_match:
                continue
                
            class_name = class_match.group(1)
            
            # Extraer parámetros comunes
            # - timeframe
            # - stoploss
            # - minimal_roi
            
            timeframe_match = re.search(r"timeframe\s*=\s*['\"](\w+)['\"]", content)
            stoploss_match = re.search(r"stoploss\s*=\s*([-\d.]+)", content)
            
            # Extraer indicadores usados (SMA, EMA, RSI, etc.)
            indicators = []
            if "sma(" in content.lower() or "SMA" in content:
                indicators.append("SMA")
            if "ema(" in content.lower() or "EMA" in content:
                indicators.append("EMA")
            if "rsi(" in content.lower():
                indicators.append("RSI")
            if "bbands(" in content.lower() or "Bollinger" in content:
                indicators.append("BBANDS")
                
            # Convertir a strategy_spec básico
            spec = {
                "schema_version": 1,
                "entry": {
                    "rule": "close_above_ma",
                    "ma": "ema" if "EMA" in indicators else "sma",
                    "period": 200,  # Default, necesitaríamos parsear mejor
                },
                "exit": {"rule": "close_below_or_equal_ma"},
            }
            
            strategies.append({
                "source_type": "github",
                "source_name": f"freqtrade/{py_file.stem}",
                "url": f"https://github.com/freqtrade/freqtrade-strategies/blob/master/strategies/{py_file.name}",
                "raw_data": {
                    "class_name": class_name,
                    "timeframe": timeframe_match.group(1) if timeframe_match else None,
                    "stoploss": float(stoploss_match.group(1)) if stoploss_match else None,
                    "indicators": indicators,
                    "spec": spec,
                }
            })
            
        except Exception as e:
            print(f"  ⚠️  Error procesando {py_file.name}: {e}")
            continue
            
    return strategies


def extract_quant_trading_strategies(repo_path: Path) -> list[dict[str, Any]]:
    """Extrae estrategias de QuantTrading (je-suis-tm)."""
    strategies = []
    
    # Este repo tiene scripts individuales por estrategia
    # Ejemplo: VIX Calculator, Pattern Recognition, Monte Carlo, etc.
    
    strategy_files = {
        "VIX_Calculator.py": {"name": "VIX Strategy", "type": "volatility"},
        "Pattern_Recognition.py": {"name": "Candlestick Patterns", "type": "technical"},
        "Monte_Carlo_Simulation.py": {"name": "Monte Carlo Risk", "type": "risk_management"},
        "London_Breakout.py": {"name": "London Breakout", "type": "time_based"},
        "Heikin_Ashi.py": {"name": "Heikin-Ashi Trend", "type": "trend_following"},
        "Pairs_Trading.py": {"name": "Pairs Trading", "type": "statistical_arb"},
    }
    
    for filename, info in strategy_files.items():
        file_path = repo_path / filename
        if not file_path.exists():
            continue
            
        try:
            content = file_path.read_text()
            
            # Extraer parámetros específicos de cada estrategia
            # Esto requeriría parsing más sofisticado por estrategia
            
            spec = {
                "schema_version": 1,
                "entry": {"rule": "always_long"},  # Placeholder
                "exit": {"rule": "never"},
            }
            
            strategies.append({
                "source_type": "github",
                "source_name": f"quant-trading/{info['name']}",
                "url": f"https://github.com/je-suis-tm/quant-trading/blob/master/{filename}",
                "raw_data": {
                    "strategy_type": info["type"],
                    "spec": spec,
                }
            })
            
        except Exception as e:
            print(f"  ⚠️  Error procesando {filename}: {e}")
            continue
            
    return strategies


def extract_papers_with_backtest(repo_path: Path) -> list[dict[str, Any]]:
    """Extrae estrategias de Awesome Systematic Trading (papers coded)."""
    strategies = []
    
    # Este repo tiene carpetas por paper con código Python
    papers_dir = repo_path / "strategies"
    if not papers_dir.exists():
        return strategies
        
    for paper_dir in papers_dir.iterdir():
        if not paper_dir.is_dir():
            continue
            
        # Buscar archivo principal de estrategia
        py_files = list(paper_dir.glob("*.py"))
        if not py_files:
            continue
            
        main_file = py_files[0]  # Tomar el primero
        
        try:
            content = main_file.read_text()
            
            # Extraer nombre del paper del README o metadata
            readme_path = paper_dir / "README.md"
            paper_title = paper_dir.name if not readme_path.exists() else \
                         readme_path.read_text().split("\n")[0].replace("# ", "")
            
            # Parsear estrategia (muy básico por ahora)
            spec = {
                "schema_version": 1,
                "entry": {"rule": "always_long"},
                "exit": {"rule": "never"},
            }
            
            strategies.append({
                "source_type": "paper",
                "source_name": f"awesome-systematic-trading/{paper_title[:50]}",
                "url": f"https://github.com/paperswithbacktest/awesome-systematic-trading/tree/main/strategies/{paper_dir.name}",
                "raw_data": {
                    "paper_title": paper_title,
                    "spec": spec,
                }
            })
            
        except Exception as e:
            print(f"  ⚠️  Error procesando {paper_dir.name}: {e}")
            continue
            
    return strategies


def main():
    """Función principal."""
    print("\n" + "="*70)
    print("FETCHING EXTERNAL STRATEGIES FROM GITHUB")
    print("="*70 + "\n")
    
    all_strategies = []
    
    # 1. FreqTrade Strategies
    print("📦 [1/3] FreqTrade Strategies")
    freqtrade_url = "https://github.com/freqtrade/freqtrade-strategies"
    repo_path = clone_repo(freqtrade_url)
    if repo_path:
        strategies = extract_freqtrade_strategies(repo_path)
        print(f"  ✓ Extraídas {len(strategies)} estrategias")
        all_strategies.extend(strategies)
    
    # 2. QuantTrading
    print("\n📦 [2/3] QuantTrading (je-suis-tm)")
    quant_url = "https://github.com/je-suis-tm/quant-trading"
    repo_path = clone_repo(quant_url)
    if repo_path:
        strategies = extract_quant_trading_strategies(repo_path)
        print(f"  ✓ Extraídas {len(strategies)} estrategias")
        all_strategies.extend(strategies)
    
    # 3. Awesome Systematic Trading (papers)
    print("\n📦 [3/3] Awesome Systematic Trading (Papers)")
    papers_url = "https://github.com/paperswithbacktest/awesome-systematic-trading"
    repo_path = clone_repo(papers_url)
    if repo_path:
        strategies = extract_papers_with_backtest(repo_path)
        print(f"  ✓ Extraídas {len(strategies)} estrategias de papers")
        all_strategies.extend(strategies)
    
    # Guardar todas las estrategias
    output_file = Path("external_strategies_collected.json")
    with open(output_file, 'w') as f:
        json.dump(all_strategies, f, indent=2, default=str)
        
    print("\n" + "="*70)
    print(f"✅ TOTAL DE ESTRATEGIAS RECOPILADAS: {len(all_strategies)}")
    print(f"💾 Guardado en: {output_file}")
    print("="*70 + "\n")


if __name__ == "__main__":
    main()