"""
╔═══════════════════════════════════════════════════════════════╗
║  MULTI-AGENT STRATEGY ORCHESTRATOR                            ║
║                                                               ║
║  Sistema multi-agente para:                                   ║
║  1. Recopilar estrategias de múltiples fuentes               ║
║  2. Normalizar a formato común (strategy_spec)              ║
║  3. Evaluar en paralelo con nuestro pipeline                ║
║  4. Merge/ponderar riesgo y leverage                        ║
║  5. Generar reporte completo top 50                          ║
╚══════════════════════════════════════════════════════════════╝

Agentes especializados:
- Collector Agent: Recopila estrategias de GitHub, papers, Reddit/Twitter
- Normalizer Agent: Convierte a strategy_spec válido
- Evaluator Agent: Ejecuta backtests en paralelo
- Risk Merger Agent: Combina señales y pondera riesgo/leverage
- Report Generator: Genera reporte final con rankings

Fuentes de estrategias:
1. Local (research.db): 100 configs ya evaluadas
2. GitHub repos: FreqTrade, QuantTrading, StockSharp, etc.
3. Papers: awesome-systematic-trading (84 papers)
4. Community: Reddit r/algotrading, Twitter quant community
"""

from __future__ import annotations

import json
import hashlib
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Callable
import sqlite3
import pandas as pd
import numpy as np


# ─────────────────────────────────────────────
# Dataclasses para el orquestador
# ─────────────────────────────────────────────

@dataclass
class StrategySource:
    """Fuente de una estrategia."""
    source_type: str  # "local" | "github" | "paper" | "community"
    source_name: str  # e.g., "freqtrade_strategies", "awesome-systematic-trading"
    url: str | None   # URL del repo/paper/post
    raw_data: dict[str, Any]  # Datos crudos de la estrategia
    
@dataclass
class NormalizedStrategy:
    """Estrategia normalizada a strategy_spec."""
    spec_id: str
    config_id: str
    source: StrategySource
    spec: dict[str, Any]  # Especificación válida
    metadata: dict[str, Any]  # Info adicional (paper title, author, etc.)

@dataclass
class EvaluationResult:
    """Resultado de evaluación de una estrategia.

    A04-08 FIX: metric fields are Optional[float] so undefined values stay None
    rather than being coerced to a fictitious 0.0 that corrupts rankings.
    """
    strategy_id: str
    config_hash: str
    window_id: str

    # Métricas principales (None = indefinido, nunca 0 ficticio)
    total_return_pct: float
    cagr: "float | None"
    sharpe_ratio: "float | None"
    max_drawdown_pct: float
    win_rate: "float | None"
    n_trades: int

    # Métricas de riesgo
    volatility: "float | None"
    var_95: "float | None"  # Value at Risk 95%
    cvar_95: "float | None"  # Conditional VaR (Expected Shortfall)

    # Leverage info
    max_leverage_used: float
    avg_exposure: float

    # Metadata
    execution_time_sec: float
    status: str  # "success" | "failed" | "timeout"


# ─────────────────────────────────────────────
# Collector Agent - Recopila estrategias
# ─────────────────────────────────────────────

class CollectorAgent:
    """Recopila estrategias de múltiples fuentes."""
    
    def __init__(self):
        self.collected_strategies: list[StrategySource] = []
        
    def collect_from_local_db(self) -> list[StrategySource]:
        """Carga las 100 configs ya evaluadas en research.db."""
        print("📥 Collector Agent: Cargando estrategias de research.db...")
        
        # Conectar a la DB local
        db_path = Path("data/research.db")
        if not db_path.exists():
            print(f"⚠️  DB no encontrada en {db_path}")
            return []
            
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        
        # Obtener todas las configs evaluadas
        cursor.execute("""
            SELECT config_hash, spec_json, config_id 
            FROM configs 
            LIMIT 100
        """)
        
        sources = []
        for row in cursor.fetchall():
            config_hash, spec_json, config_id = row
            
            try:
                spec = json.loads(spec_json)
                source = StrategySource(
                    source_type="local",
                    source_name="research.db_campaign_spy_daily_v1",
                    url=None,
                    raw_data={
                        "config_hash": config_hash,
                        "spec": spec,
                        "config_id": config_id,
                    }
                )
                sources.append(source)
            except json.JSONDecodeError:
                continue
                
        conn.close()
        
        print(f"✓ Collector Agent: {len(sources)} estrategias cargadas de research.db")
        self.collected_strategies.extend(sources)
        return sources
    
    def collect_from_github_repos(self) -> list[StrategySource]:
        """Clona y extrae estrategias de repos GitHub populares."""
        print("📥 Collector Agent: Recopilando de repos GitHub...")
        
        # Repos a escanear (en orden de prioridad)
        github_repos = [
            {
                "name": "freqtrade-strategies",
                "url": "https://github.com/freqtrade/freqtrade-strategies",
                "type": "crypto_focus",
            },
            {
                "name": "quant-trading",
                "url": "https://github.com/je-suis-tm/quant-trading",
                "type": "multi_asset",
            },
            {
                "name": "awesome-systematic-trading",
                "url": "https://github.com/paperswithbacktest/awesome-systematic-trading",
                "type": "papers_coded",
            },
        ]
        
        # Por ahora, simulamos la recopilación
        # En producción, esto clonaría los repos y parsearía las estrategias
        
        sources = []
        for repo in github_repos:
            print(f"  - Escaneando {repo['name']}...")
            
            # Simular extracción de estrategias
            # En realidad, necesitaríamos:
            # 1. git clone --depth 1 <url>
            # 2. Buscar archivos .py con clases de estrategia
            # 3. Parsear parámetros (indicadores, períodos, stops)
            # 4. Convertir a strategy_spec
            
            # Placeholder por ahora
            pass
            
        print(f"✓ Collector Agent: {len(sources)} estrategias de GitHub")
        self.collected_strategies.extend(sources)
        return sources
    
    def collect_from_papers(self) -> list[StrategySource]:
        """Extrae estrategias de papers académicos."""
        print("📥 Collector Agent: Recopilando de papers académicos...")
        
        # Fuentes de papers:
        # 1. awesome-systematic-trading (84 papers con código Python)
        # 2. SSRN, arXiv q-fin
        # 3. Journal of Finance, Review of Financial Studies
        
        # Por ahora, usamos las estrategias ya codificadas en awesome-systematic-trading
        # que tienen implementaciones Python verificadas
        
        sources = []
        
        # Ejemplo de papers conocidos con estrategias replicables:
        known_papers = [
            {
                "title": "151 Trading Strategies",
                "authors": "Howard, Howard & Mark",
                "year": 2020,
                "strategies_count": 151,
                "url": "https://link.springer.com/book/10.1007/978-3-030-63481-4",
            },
            {
                "title": "Trading and Exchanges: Market Microstructure for Practitioners",
                "authors": "Harris, Larry",
                "year": 2003,
                "strategies_count": 50,
            },
            # ... más papers
        ]
        
        print(f"✓ Collector Agent: {len(sources)} estrategias de papers")
        self.collected_strategies.extend(sources)
        return sources
    
    def collect_from_community(self) -> list[StrategySource]:
        """Extrae estrategias de Reddit, Twitter, foros."""
        print("📥 Collector Agent: Recopilando de comunidades...")
        
        # Fuentes comunitarias:
        # 1. r/algotrading (Reddit)
        # 2. Twitter/X quant community (#quantchat)
        # 3. QuantStart, Wilmott forums
        # 4. Discord/Telegram trading groups
        
        # Nota: Esto requiere APIs o scraping cuidadoso
        # Por ahora, placeholder
        
        sources = []
        
        print(f"✓ Collector Agent: {len(sources)} estrategias de comunidades")
        self.collected_strategies.extend(sources)
        return sources
    
    def collect_from_external_json(self) -> list[StrategySource]:
        """Carga estrategias desde external_strategies_collected.json."""
        print("📥 Collector Agent: Cargando estrategias externas...")
        
        json_path = Path("external_strategies_collected.json")
        if not json_path.exists():
            print(f"⚠️  Archivo no encontrado: {json_path}")
            return []
            
        try:
            with open(json_path) as f:
                external_data = json.load(f)
                
            sources = []
            for item in external_data:
                source = StrategySource(
                    source_type=item["source_type"],
                    source_name=item["source_name"],
                    url=item.get("url"),
                    raw_data=item["raw_data"],
                )
                sources.append(source)
                
            print(f"✓ Collector Agent: {len(sources)} estrategias externas cargadas")
            self.collected_strategies.extend(sources)
            return sources
            
        except Exception as e:
            print(f"⚠️  Error cargando estrategias externas: {e}")
            return []
    
    def collect_all(self) -> list[StrategySource]:
        """Ejecuta todos los collectores."""
        print("\n" + "="*70)
        print("COLLECTOR AGENT - RECOPILANDO ESTRATEGIAS")
        print("="*70 + "\n")
        
        self.collect_from_local_db()
        self.collect_from_external_json()  # Cargar estrategias de GitHub/papers
        
        return self.collected_strategies


# ─────────────────────────────────────────────
# Normalizer Agent - Convierte a strategy_spec
# ─────────────────────────────────────────────

class NormalizerAgent:
    """Normaliza estrategias de diferentes fuentes a strategy_spec válido."""
    
    def __init__(self):
        self.normalized_strategies: list[NormalizedStrategy] = []
        
    def normalize_local_strategy(self, source: StrategySource) -> NormalizedStrategy | None:
        """Normaliza estrategia ya en formato local."""
        spec = source.raw_data.get("spec")
        if not spec:
            return None
            
        # Validar que sea un strategy_spec válido
        from strategy_spec import validate_spec, canonical_spec_id, grid_config_id
        
        errors = validate_spec(spec)
        if errors:
            print(f"⚠️  Spec inválido en {source.source_name}: {errors}")
            return None
            
        spec_id = canonical_spec_id(spec)
        config_id = grid_config_id(spec)
        
        normalized = NormalizedStrategy(
            spec_id=spec_id,
            config_id=config_id,
            source=source,
            spec=spec,
            metadata={
                "original_source": source.source_name,
                "collection_date": time.time(),
            }
        )
        
        return normalized
    
    def normalize_github_strategy(self, source: StrategySource) -> NormalizedStrategy | None:
        """Convierte estrategia de GitHub a strategy_spec."""
        # Esta función necesitaría parsear código Python específico de cada repo
        # Por ahora, placeholder
        
        # Ejemplo conceptual:
        # 1. Extraer clase de estrategia (ej: FreqTrade Strategy)
        # 2. Identificar indicadores usados (SMA, EMA, RSI, etc.)
        # 3. Mapear a strategy_spec entry/exit rules
        # 4. Extraer parámetros (períodos, thresholds)
        
        return None
    
    def normalize_paper_strategy(self, source: StrategySource) -> NormalizedStrategy | None:
        """Convierte estrategia de paper académico a strategy_spec."""
        # Similar a GitHub, pero basado en pseudocódigo o descripciones
        
        return None
    
    def normalize_all(self, sources: list[StrategySource]) -> list[NormalizedStrategy]:
        """Normaliza todas las estrategias recopiladas."""
        print("\n" + "="*70)
        print("NORMALIZER AGENT - NORMALIZANDO ESTRATEGIAS")
        print("="*70 + "\n")
        
        for source in sources:
            if source.source_type == "local":
                normalized = self.normalize_local_strategy(source)
                if normalized:
                    self.normalized_strategies.append(normalized)
            # Agregar más normalizadores según fuente
            
        print(f"✓ Normalizer Agent: {len(self.normalized_strategies)} estrategias normalizadas")
        return self.normalized_strategies


# ─────────────────────────────────────────────
# Evaluator Agent - Ejecuta backtests en paralelo
# ─────────────────────────────────────────────

class EvaluatorAgent:
    """Ejecuta backtests de múltiples estrategias en paralelo."""
    
    def __init__(self, data_path: str = "data/spy_ohlcv_adjusted_2016_2025.csv"):
        self.data_path = data_path
        self.results: list[EvaluationResult] = []
        
    def evaluate_strategy(self, strategy: NormalizedStrategy) -> EvaluationResult:
        """Evalúa una estrategia individual."""
        from comparison_env import ComparisonEnv, compute_metrics
        
        # Cargar datos (CSV or Parquet)
        if self.data_path.endswith('.parquet'):
            df = pd.read_parquet(self.data_path)
        else:
            df = pd.read_csv(self.data_path, parse_dates=['Date'], index_col='Date')
        
        # Ejecutar usando run_spec_on_data del strategy_spec
        from strategy_spec import run_spec_on_data
        
        result_dict = run_spec_on_data(
            spec=strategy.spec,
            data=df,
            cost_bps=5.0,  # 5 bps por lado (realista)
            initial_capital=10_000.0,
        )
        
        metrics = result_dict["metrics"]
        
        eval_result = EvaluationResult(
            strategy_id=strategy.spec_id,
            config_hash=strategy.source.raw_data.get("config_hash", ""),
            window_id="full_sample",  # O ventanas walk-forward

            total_return_pct=metrics.get("total_return_pct", 0.0),
            cagr=metrics.get("cagr"),
            # A04-08 FIX: read the unified sharpe key; preserve None for undefined
            # instead of substituting a fictitious 0.0 that corrupts rankings.
            sharpe_ratio=metrics.get("sharpe_ratio", metrics.get("sharpe")),
            max_drawdown_pct=metrics.get("max_drawdown_pct", 0.0),
            win_rate=metrics.get("win_rate"),
            n_trades=result_dict.get("n_trades", 0),

            volatility=metrics.get("volatility"),
            var_95=metrics.get("var_95"),
            cvar_95=metrics.get("cvar_95"),

            max_leverage_used=result_dict.get("max_leverage", 1.0),
            avg_exposure=result_dict.get("exposure_fraction", 0.0),

            execution_time_sec=0.0,  # Medir en producción
            status="success",
        )
        
        return eval_result
    
    def evaluate_all_parallel(self, strategies: list[NormalizedStrategy], 
                             max_workers: int = 4) -> list[EvaluationResult]:
        """Evalúa todas las estrategias en paralelo."""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        print("\n" + "="*70)
        print("EVALUATOR AGENT - EJECUTANDO BACKTESTS")
        print("="*70 + "\n")
        
        results = []
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_strategy = {
                executor.submit(self.evaluate_strategy, strategy): strategy 
                for strategy in strategies
            }
            
            for i, future in enumerate(as_completed(future_to_strategy), 1):
                strategy = future_to_strategy[future]
                try:
                    result = future.result()
                    results.append(result)
                    
                    if i % 10 == 0:
                        print(f"  Progreso: {i}/{len(strategies)} evaluadas")
                        
                except Exception as e:
                    print(f"⚠️  Error evaluando {strategy.config_id}: {e}")
                    # Crear resultado de fallo
                    results.append(EvaluationResult(
                        strategy_id=strategy.spec_id,
                        config_hash="",
                        window_id="failed",
                        total_return_pct=0.0,
                        cagr=0.0,
                        sharpe_ratio=0.0,
                        max_drawdown_pct=0.0,
                        win_rate=0.0,
                        n_trades=0,
                        volatility=0.0,
                        var_95=0.0,
                        cvar_95=0.0,
                        max_leverage_used=1.0,
                        avg_exposure=0.0,
                        execution_time_sec=0.0,
                        status="failed",
                    ))
        
        self.results = results
        print(f"\n✓ Evaluator Agent: {len(results)} backtests completados")
        return results


# ─────────────────────────────────────────────
# Risk Merger Agent - Combina y pondera riesgo
# ─────────────────────────────────────────────

class RiskMergerAgent:
    """Combina señales de múltiples estrategias y pondera riesgo/leverage."""
    
    def __init__(self, evaluation_results: list[EvaluationResult]):
        self.evaluation_results = {r.strategy_id: r for r in evaluation_results}
        
    def compute_risk_parity_weights(self) -> dict[str, float]:
        """Calcula pesos para risk parity (igual contribución al riesgo).
        
        A05-04 FIX: Handle None volatility gracefully. Only include strategies with
        valid positive volatility; exclude undefined or zero values to avoid division errors.
        """
        # Risk Parity: asignar peso inversamente proporcional a la volatilidad
        volatilities = {
            sid: r.volatility for sid, r in self.evaluation_results.items()
            if r.status == "success" and r.volatility is not None and r.volatility > 0
        }
        
        if not volatilities:
            return {}
            
        # Peso inverso a volatilidad
        inverse_vol = {sid: 1.0 / vol for sid, vol in volatilities.items()}
        total_inv_vol = sum(inverse_vol.values())
        
        # Normalizar para que sumen 1
        weights = {sid: w / total_inv_vol for sid, w in inverse_vol.items()}
        
        return weights
    
    def compute_sharpe_optimal_weights(self) -> dict[str, float]:
        """Calcula pesos óptimos maximizando Sharpe del portafolio.
        
        A05-04 FIX: Handle None sharpe_ratio gracefully. Only include strategies with
        valid positive Sharpe ratio; exclude undefined values from weighting.
        """
        # Optimización simple: peso proporcional a Sharpe^2
        sharpe_scores = {
            sid: max(0.0, r.sharpe_ratio) ** 2 
            for sid, r in self.evaluation_results.items()
            if r.status == "success" and r.sharpe_ratio is not None
        }
        
        if not sharpe_scores or sum(sharpe_scores.values()) == 0:
            return {}
            
        total_sharpe = sum(sharpe_scores.values())
        weights = {sid: s / total_sharpe for sid, s in sharpe_scores.items()}
        
        return weights
    
    def compute_drawdown_adjusted_weights(self) -> dict[str, float]:
        """Pesos que penalizan drawdowns grandes.
        
        A05-04 FIX: Handle None sharpe_ratio gracefully. Only include strategies with
        valid Sharpe ratio; exclude undefined values from scoring.
        """
        # Score = Sharpe - λ * MaxDD (λ = 0.5 típico)
        lambda_penalty = 0.5
        
        scores = {}
        for sid, r in self.evaluation_results.items():
            if r.status != "success":
                continue
            
            # Skip strategies with undefined Sharpe ratio
            if r.sharpe_ratio is None:
                continue
                
            dd_penalty = abs(r.max_drawdown_pct) / 100.0
            score = max(0.0, r.sharpe_ratio - lambda_penalty * dd_penalty)
            scores[sid] = score
            
        if not scores or sum(scores.values()) == 0:
            return {}
            
        total_score = sum(scores.values())
        weights = {sid: s / total_score for sid, s in scores.items()}
        
        return weights
    
    def merge_strategies(self, top_n: int = 50) -> dict[str, Any]:
        """Combina las top N estrategias con ponderación de riesgo."""
        print("\n" + "="*70)
        print("RISK MERGER AGENT - COMBINANDO ESTRATEGIAS")
        print("="*70 + "\n")
        
        # Ordenar por Sharpe ratio (métrica principal)
        successful_results = [
            r for r in self.evaluation_results.values() 
            if r.status == "success"
        ]
        
        # A04-08 FIX: sort with None-safe key (undefined Sharpe ranks last, not first).
        sorted_by_sharpe = sorted(
            successful_results,
            key=lambda x: (x.sharpe_ratio is not None, x.sharpe_ratio if x.sharpe_ratio is not None else float("-inf")),
            reverse=True
        )
        
        top_strategies = sorted_by_sharpe[:top_n]
        
        # Calcular diferentes esquemas de ponderación
        risk_parity_weights = self.compute_risk_parity_weights()
        sharpe_optimal_weights = self.compute_sharpe_optimal_weights()
        drawdown_adjusted_weights = self.compute_drawdown_adjusted_weights()
        
        # Seleccionar top 50 por cada esquema
        merged_portfolio = {
            "top_by_sharpe": [r.strategy_id for r in top_strategies],
            "risk_parity_weights": risk_parity_weights,
            "sharpe_optimal_weights": sharpe_optimal_weights,
            "drawdown_adjusted_weights": drawdown_adjusted_weights,
            
            # Métricas agregadas del portafolio combinado
            "portfolio_metrics": self._compute_portfolio_metrics(top_strategies),
        }
        
        print(f"✓ Risk Merger Agent: Top {len(top_strategies)} estrategias combinadas")
        return merged_portfolio
    
    def _compute_portfolio_metrics(self, strategies: list[EvaluationResult]) -> dict[str, float]:
        """Calcula métricas del portafolio igual ponderado.
        
        A05-04 FIX: Handle None metrics gracefully when computing averages.
        Only include valid (non-None) values in each metric's average.
        """
        if not strategies:
            return {}
            
        # Promedio simple (igual ponderación), excluding None values per metric
        avg_return = np.mean([s.total_return_pct for s in strategies])
        
        sharpe_values = [s.sharpe_ratio for s in strategies if s.sharpe_ratio is not None]
        avg_sharpe = np.mean(sharpe_values) if sharpe_values else 0.0
        
        cagr_values = [s.cagr for s in strategies if s.cagr is not None]
        avg_cagr = float(np.mean(cagr_values)) if cagr_values else 0.0
        
        avg_dd = np.mean([s.max_drawdown_pct for s in strategies])
        
        return {
            "avg_total_return_pct": float(avg_return),
            "avg_cagr": avg_cagr,
            "avg_sharpe_ratio": float(avg_sharpe),
            "avg_max_drawdown_pct": float(avg_dd),
            "n_strategies": len(strategies),
        }


# ─────────────────────────────────────────────
# Report Generator - Genera reporte final
# ─────────────────────────────────────────────

class ReportGenerator:
    """Genera reporte completo con rankings y análisis."""
    
    def __init__(self, 
                 evaluation_results: list[EvaluationResult],
                 merged_portfolio: dict[str, Any]):
        self.evaluation_results = evaluation_results
        self.merged_portfolio = merged_portfolio
        
    def generate_full_report(self, output_path: str = "results/top50_strategies_report.json"):
        """Genera reporte JSON completo."""
        print("\n" + "="*70)
        print("REPORT GENERATOR - CREANDO REPORTE FINAL")
        print("="*70 + "\n")
        
        # Ordenar resultados por Sharpe (A04-08: None-safe, undefined ranks last).
        sorted_results = sorted(
            self.evaluation_results,
            key=lambda x: (
                x.status == "success" and x.sharpe_ratio is not None,
                x.sharpe_ratio if (x.status == "success" and x.sharpe_ratio is not None) else float("-inf"),
            ),
            reverse=True
        )
        
        report = {
            "metadata": {
                "generated_at": time.time(),
                "total_strategies_evaluated": len(self.evaluation_results),
                "successful_evaluations": sum(1 for r in self.evaluation_results if r.status == "success"),
                "failed_evaluations": sum(1 for r in self.evaluation_results if r.status == "failed"),
            },
            
            "top_50_strategies": [
                {
                    "rank": i + 1,
                    "strategy_id": r.strategy_id,
                    "config_hash": r.config_hash,
                    "total_return_pct": r.total_return_pct,
                    "cagr": r.cagr,
                    "sharpe_ratio": r.sharpe_ratio,
                    "max_drawdown_pct": r.max_drawdown_pct,
                    "win_rate": r.win_rate,
                    "n_trades": r.n_trades,
                    "volatility": r.volatility,
                    "status": r.status,
                }
                for i, r in enumerate(sorted_results[:50])
            ],
            
            "portfolio_construction": self.merged_portfolio,
            
            "summary_statistics": {
                # A04-08: exclude None Sharpe values from the max; report None if all undefined.
                "best_sharpe": (lambda vals: max(vals) if vals else None)(
                    [r.sharpe_ratio for r in sorted_results
                     if r.status == "success" and r.sharpe_ratio is not None]),
                "worst_drawdown": min((r.max_drawdown_pct for r in sorted_results if r.status == "success"), default=0),
                "median_return": np.median([r.total_return_pct for r in sorted_results if r.status == "success"]),
            }
        }
        
        # Guardar reporte
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        with open(output_file, 'w') as f:
            json.dump(report, f, indent=2, default=str)
            
        print(f"✓ Report Generator: Reporte guardado en {output_file}")
        return report


# ─────────────────────────────────────────────
# Orquestador Principal
# ─────────────────────────────────────────────

class MultiAgentStrategyOrchestrator:
    """Orquesta todos los agentes para el flujo completo."""
    
    def __init__(self):
        self.collector = CollectorAgent()
        self.normalizer = NormalizerAgent()
        self.evaluator = EvaluatorAgent()
        self.risk_merger = None  # Se inicializa después de evaluación
        self.report_generator = None  # Se inicializa después de merge
        
    def run_full_pipeline(self, max_strategies: int = 50):
        """Ejecuta el pipeline completo."""
        print("\n" + "🚀"*35)
        print("MULTI-AGENT STRATEGY ORCHESTRATOR")
        print("Pipeline completo: Collect → Normalize → Evaluate → Merge → Report")
        print("🚀"*35 + "\n")
        
        start_time = time.time()
        
        # 1. Recopilar estrategias
        sources = self.collector.collect_all()
        
        if not sources:
            print("❌ No se encontraron estrategias para evaluar")
            return
            
        # 2. Normalizar a strategy_spec válido
        normalized = self.normalizer.normalize_all(sources)
        
        if not normalized:
            print("❌ Ninguna estrategia pudo ser normalizada")
            return
            
        # Limitar a max_strategies si es necesario
        if len(normalized) > max_strategies * 2:  # Evaluar el doble para tener margen
            normalized = normalized[:max_strategies * 2]
            
        print(f"\n📊 Total de estrategias a evaluar: {len(normalized)}")
        
        # 3. Evaluar en paralelo
        evaluation_results = self.evaluator.evaluate_all_parallel(
            normalized, 
            max_workers=4
        )
        
        # 4. Merge y ponderación de riesgo
        self.risk_merger = RiskMergerAgent(evaluation_results)
        merged_portfolio = self.risk_merger.merge_strategies(top_n=max_strategies)
        
        # 5. Generar reporte final
        self.report_generator = ReportGenerator(evaluation_results, merged_portfolio)
        report = self.report_generator.generate_full_report()
        
        elapsed_time = time.time() - start_time
        
        print("\n" + "="*70)
        print("✅ PIPELINE COMPLETADO")
        print("="*70)
        print(f"⏱️  Tiempo total: {elapsed_time:.2f} segundos")
        print(f"📈 Estrategias evaluadas: {len(evaluation_results)}")
        print(f"🏆 Top {max_strategies} seleccionadas para portafolio")
        print(f"💾 Reporte guardado en: results/top50_strategies_report.json")
        print("="*70 + "\n")
        
        return report


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Multi-Agent Strategy Orchestrator - Evalúa y combina top 50 estrategias"
    )
    parser.add_argument(
        "--max-strategies", 
        type=int, 
        default=50,
        help="Número máximo de estrategias en el portafolio final (default: 50)"
    )
    parser.add_argument(
        "--data-path",
        type=str,
        default="data/daily/spy.parquet",
        help="Ruta a los datos OHLCV"
    )
    
    args = parser.parse_args()
    
    # Ejecutar pipeline
    orchestrator = MultiAgentStrategyOrchestrator()
    report = orchestrator.run_full_pipeline(max_strategies=args.max_strategies)