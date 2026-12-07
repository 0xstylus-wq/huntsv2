#!/usr/bin/env python3
"""
╔═══════════════════════════════════════════════════════════════╗
║  BENCHMARK COMPARISON - Fase 4: búsqueda aleatoria vs grilla   ║
║                                                               ║
║  Compara de forma justa y reproducible la búsqueda adaptativa  ║
║  (representada por una línea base de búsqueda aleatoria) con  ║
║  referencias fijas sobre los mismos datos y presupuesto.      ║
╚══════════════════════════════════════════════════════════════╝

Diseño del experimento:

- **Búsqueda aleatoria (random search)**: muestrea `budget` configuraciones
  SIN reemplazo del mismo vocabulario que usa el generador adaptativo
  (`generate_grid()` de strategy_spec.py), con un RNG numpy sembrado.
- **Referencias fijas**: buy & hold, SMA simple y la grilla original completa.
- **Presupuesto igual**: todas las búsquedas evalúan exactamente `budget`
  configuraciones (la búsqueda aleatoria recibe el presupuesto; la grilla se
  trunca a `min(budget, len(grid))` para no gastar de más).
- **Variabilidad entre semillas**: la búsqueda aleatoria se repite con ≥5
  semillas y se reportan estadísticas descriptivas (media, desviación típica,
  mínimo, máximo) del mejor resultado encontrado.

Toda la ejecución es determinista dado el mismo `seed`: los muestreos usan
`numpy.random.default_rng(seed)` y las evaluaciones son funciones puras de la
configuración y los datos. Los resultados se persisten en SQLite vía
ExperimentStore y el informe comparativo se emite como JSON.

Uso:
    python benchmark_comparison.py --budget 200 --seeds 5 \
        --output reports/benchmark_report.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from comparison_env import load_and_validate
from experiment_store import (
    Campaign, Config, Evaluation, ExperimentStore, Window,
    compute_code_version, compute_data_hash, compute_protocol_hash,
)
from strategy_spec import (
    canonical_spec_id, generate_grid, grid_config_id, run_spec_on_data,
    validate_spec,
)


# ─────────────────────────────────────────────
# Protocolo experimental (idéntico al de research.py)
# ─────────────────────────────────────────────

PROTOCOL = {
    "initial_capital": 10_000.0,
    "entry_fraction": 0.95,
    "cost_bps": 10.0,
    "slippage_bps": 0.0,
}


def get_data_path() -> str:
    """Ruta al snapshot OHLCV con volumen."""
    return "data/spy_ohlcv_adjusted_2016_2025.csv"


def load_data_with_volume(path: str) -> pd.DataFrame:
    """Carga datos OHLCV conservando la columna Volume (requerida por filtros)."""
    df = load_and_validate(path, keep_volume=True)
    if "Volume" not in df.columns:
        raise ValueError(f"El archivo {path} no tiene columna Volume")
    return df


# ─────────────────────────────────────────────
# Referencias fijas (buy & hold y SMA simple)
# ─────────────────────────────────────────────

def buy_and_hold_spec() -> dict[str, Any]:
    """Especificación de buy & hold: entrar siempre, salir nunca."""
    return {
        "schema_version": 1,
        "entry": {"rule": "always_long"},
        "exit": {"rule": "never"},
    }


def simple_sma_spec(period: int = 200) -> dict[str, Any]:
    """Especificación de SMA simple: entrar por encima, salir por debajo."""
    return {
        "schema_version": 1,
        "entry": {"rule": "close_above_ma", "ma": "sma", "period": period},
        "exit": {"rule": "close_below_or_equal_ma"},
    }


# ─────────────────────────────────────────────
# Búsqueda aleatoria (random search baseline)
# ─────────────────────────────────────────────

def random_search(store: ExperimentStore, campaign_id: str, budget: int = 200,
                  seed: int = 42) -> dict[str, Any]:
    """Búsqueda aleatoria sobre el mismo vocabulario que el generador adaptativo.

    Muestrea `budget` configuraciones SIN reemplazo de la grilla completa
    (`generate_grid()`, 100 configs). Si `budget` supera el tamaño del
    vocabulario, se muestrean todas y se repiten las restantes con reemplazo
    (el RNG sigue siendo determinista por semilla).

    Args:
        store: ExperimentStore para persistir configuraciones y evaluaciones.
        campaign_id: ID de la campaña donde registrar los resultados.
        budget: Número de configuraciones a evaluar (presupuesto igual al de
            las demás búsquedas comparadas).
        seed: Semilla del RNG numpy; garantiza reproducibilidad exacta.

    Returns:
        Diccionario con el mejor resultado encontrado, el ranking completo y
        metadatos de la búsqueda (semilla, presupuesto, vocabulario).
    """
    if budget <= 0:
        raise ValueError("El presupuesto debe ser > 0")

    rng = np.random.default_rng(seed)
    vocabulary = generate_grid()
    n_vocab = len(vocabulary)

    # Muestreo sin reemplazo; si el presupuesto excede el vocabulario, se
    # completan con reemplazo para respetar exactamente `budget` evaluaciones.
    if budget <= n_vocab:
        selected_indices = rng.choice(n_vocab, size=budget, replace=False)
    else:
        first_pass = rng.permutation(n_vocab)
        extra = rng.integers(0, n_vocab, size=budget - n_vocab)
        selected_indices = np.concatenate([first_pass, extra])

    results: list[dict[str, Any]] = []
    protocol_hash = compute_protocol_hash(PROTOCOL)
    data = _load_full_data_cached()

    # Asegurar que la ventana existe (FK constraint de evaluations.window_id).
    _ensure_window(store, campaign_id, data)

    for idx in selected_indices:
        spec = vocabulary[int(idx)]

        # Validar antes de ejecutar (defensivo; la grilla ya es válida).
        errors = validate_spec(spec)
        if errors:
            raise ValueError(f"Configuración del vocabulario inválida: {errors}")

        config_hash = canonical_spec_id(spec)

        # Persistir configuración si aún no existe.
        existing = store.get_config(config_hash)
        if existing is None:
            store.save_config(Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec, sort_keys=True),
                config_id=grid_config_id(spec),
                created_at=time.time(),
            ))

        # Ejecutar y persistir la evaluación (seed = semilla de esta búsqueda).
        result = run_spec_on_data(
            spec, data,
            cost_bps=PROTOCOL["cost_bps"],
            initial_capital=PROTOCOL["initial_capital"],
        )

        eval_ = Evaluation(
            campaign_id=campaign_id,
            config_hash=config_hash,
            window_id="window_all",
            protocol_hash=protocol_hash,
            seed=seed,
            status="completed",
            result_json=json.dumps(result),
        )
        store.create_evaluation(eval_)

        conn = store._get_conn()
        row = conn.execute(
            "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ? "
            "AND window_id = ? AND protocol_hash = ? AND seed = ?",
            (campaign_id, config_hash, "window_all", protocol_hash, seed),
        ).fetchone()
        if row is not None:
            store.mark_evaluation_completed(row["eval_id"], json.dumps(result))

        results.append({
            "config_id": grid_config_id(spec),
            "config_hash": config_hash,
            "spec": spec,
            "metrics": result["metrics"],
            "n_trades": result["n_trades"],
            "final_equity": result["final_equity"],
        })

    # Ranking por retorno neto total (criterio de la búsqueda).
    results.sort(key=lambda r: -r["metrics"]["total_return_pct"])

    return {
        "searcher": "random_search",
        "seed": seed,
        "budget": budget,
        "vocabulary_size": n_vocab,
        "n_evaluated": len(results),
        "best_config_id": results[0]["config_id"] if results else None,
        "best_metrics": results[0]["metrics"] if results else None,
        "results": results,
    }


# ─────────────────────────────────────────────
# Evaluación de referencias fijas y grilla original
# ─────────────────────────────────────────────

def evaluate_fixed_specs(store: ExperimentStore, campaign_id: str) -> dict[str, Any]:
    """Evalúa las referencias fijas: buy & hold y SMA simple.

    Estas configuraciones no dependen de ninguna semilla (son deterministas),
    por lo que se registran con seed=0.

    Returns:
        Diccionario con los resultados de cada referencia fija.
    """
    protocol_hash = compute_protocol_hash(PROTOCOL)
    data = _load_full_data_cached()

    # Asegurar que la ventana existe (FK constraint de evaluations.window_id).
    _ensure_window(store, campaign_id, data)

    references = {
        "buy_and_hold": buy_and_hold_spec(),
        "simple_sma_200": simple_sma_spec(200),
    }

    out: dict[str, Any] = {}
    for name, spec in references.items():
        errors = validate_spec(spec)
        if errors:
            raise ValueError(f"Referencia fija '{name}' inválida: {errors}")

        config_hash = canonical_spec_id(spec)
        existing = store.get_config(config_hash)
        if existing is None:
            store.save_config(Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec, sort_keys=True),
                config_id=name,
                created_at=time.time(),
            ))

        result = run_spec_on_data(
            spec, data,
            cost_bps=PROTOCOL["cost_bps"],
            initial_capital=PROTOCOL["initial_capital"],
        )

        eval_ = Evaluation(
            campaign_id=campaign_id,
            config_hash=config_hash,
            window_id="window_all",
            protocol_hash=protocol_hash,
            seed=0,
            status="completed",
            result_json=json.dumps(result),
        )
        store.create_evaluation(eval_)

        conn = store._get_conn()
        row = conn.execute(
            "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ? "
            "AND window_id = ? AND protocol_hash = ? AND seed = ?",
            (campaign_id, config_hash, "window_all", protocol_hash, 0),
        ).fetchone()
        if row is not None:
            store.mark_evaluation_completed(row["eval_id"], json.dumps(result))

        out[name] = {
            "config_id": name,
            "config_hash": config_hash,
            "spec": spec,
            "metrics": result["metrics"],
            "n_trades": result["n_trades"],
            "final_equity": result["final_equity"],
        }

    return out


def evaluate_original_grid(store: ExperimentStore, campaign_id: str,
                           budget: int) -> dict[str, Any]:
    """Evalúa la grilla original completa (baseline de búsqueda exhaustiva).

    La grilla tiene 100 configuraciones. Para mantener el presupuesto igual al
    de las búsquedas aleatorias, se trunca a `min(budget, len(grid))` configs;
    si el presupuesto es mayor que la grilla, se evalúan todas (la grilla no
    puede inventar configuraciones nuevas).

    Returns:
        Diccionario con el mejor resultado y el ranking de la grilla.
    """
    protocol_hash = compute_protocol_hash(PROTOCOL)
    data = _load_full_data_cached()
    grid = generate_grid()

    # Asegurar que la ventana existe (FK constraint de evaluations.window_id).
    _ensure_window(store, campaign_id, data)

    n_eval = min(budget, len(grid))
    results: list[dict[str, Any]] = []

    for spec in grid[:n_eval]:
        config_hash = canonical_spec_id(spec)
        existing = store.get_config(config_hash)
        if existing is None:
            store.save_config(Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec, sort_keys=True),
                config_id=grid_config_id(spec),
                created_at=time.time(),
            ))

        result = run_spec_on_data(
            spec, data,
            cost_bps=PROTOCOL["cost_bps"],
            initial_capital=PROTOCOL["initial_capital"],
        )

        eval_ = Evaluation(
            campaign_id=campaign_id,
            config_hash=config_hash,
            window_id="window_all",
            protocol_hash=protocol_hash,
            seed=0,  # la grilla original es determinista (sin semilla de búsqueda)
            status="completed",
            result_json=json.dumps(result),
        )
        store.create_evaluation(eval_)

        conn = store._get_conn()
        row = conn.execute(
            "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ? "
            "AND window_id = ? AND protocol_hash = ? AND seed = ?",
            (campaign_id, config_hash, "window_all", protocol_hash, 0),
        ).fetchone()
        if row is not None:
            store.mark_evaluation_completed(row["eval_id"], json.dumps(result))

        results.append({
            "config_id": grid_config_id(spec),
            "config_hash": config_hash,
            "metrics": result["metrics"],
            "n_trades": result["n_trades"],
            "final_equity": result["final_equity"],
        })

    results.sort(key=lambda r: -r["metrics"]["total_return_pct"])

    return {
        "searcher": "original_grid",
        "budget_requested": budget,
        "grid_size": len(grid),
        "n_evaluated": n_eval,
        "best_config_id": results[0]["config_id"] if results else None,
        "best_metrics": results[0]["metrics"] if results else None,
        "results": results,
    }


# ─────────────────────────────────────────────
# Análisis de variabilidad entre semillas
# ─────────────────────────────────────────────

def _descriptive_stats(values: list[float]) -> dict[str, float]:
    """Estadísticas descriptivas básicas (media, std, min, max)."""
    arr = np.asarray(values, dtype=float)
    return {
        "mean": float(np.mean(arr)),
        "std": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
    }


def analyze_seed_variability(store: ExperimentStore, campaign_id: str,
                             budget: int = 200, seeds: list[int] | None = None,
                             data: pd.DataFrame | None = None) -> dict[str, Any]:
    """Repite la búsqueda aleatoria con varias semillas y mide su variabilidad.

    Para cada semilla ejecuta `random_search` y registra el mejor retorno neto
    total encontrado. Con ≥5 semillas se reportan estadísticas descriptivas
    (media, desviación típica, mínimo, máximo) del mejor resultado.

    Args:
        store: ExperimentStore para persistir cada búsqueda por semilla.
        campaign_id: ID de la campaña.
        budget: Presupuesto de evaluaciones por búsqueda (igual para todas).
        seeds: Lista de semillas; por defecto [42, 43, 44, 45, 46] (5 semillas).
        data: Datos OHLCV opcionales (se cachean si no se pasan).

    Returns:
        Diccionario con el mejor retorno por semilla y las estadísticas de
        variabilidad.
    """
    if seeds is None:
        seeds = [42, 43, 44, 45, 46]

    if len(seeds) < 5:
        raise ValueError("Se requieren al menos 5 semillas para el análisis "
                         f"de variabilidad (recibidas: {len(seeds)})")

    per_seed: list[dict[str, Any]] = []
    best_returns: list[float] = []

    for seed in seeds:
        search_result = random_search(store, campaign_id, budget=budget, seed=seed)
        best_return = search_result["best_metrics"]["total_return_pct"]
        best_returns.append(best_return)
        per_seed.append({
            "seed": seed,
            "best_config_id": search_result["best_config_id"],
            "best_return_pct": best_return,
            "n_evaluated": search_result["n_evaluated"],
        })

    return {
        "metric": "total_return_pct",
        "n_seeds": len(seeds),
        "seeds": seeds,
        "per_seed": per_seed,
        "variability_stats": _descriptive_stats(best_returns),
    }


# ─────────────────────────────────────────────
# Informe comparativo completo
# ─────────────────────────────────────────────

def generate_comparison_report(store: ExperimentStore, campaign_id: str,
                               budget: int = 200, seeds: list[int] | None = None,
                               data_path: str | None = None) -> dict[str, Any]:
    """Genera el informe comparativo completo de la Fase 4.

    Ejecuta (o reutiliza si ya existen en el store):
      - Búsqueda aleatoria con las semillas dadas (variabilidad).
      - Referencias fijas: buy & hold y SMA simple.
      - Grilla original completa (truncada al presupuesto).

    Returns:
        Diccionario JSON-serializable con toda la comparación.
    """
    if seeds is None:
        seeds = [42, 43, 44, 45, 46]

    data = _load_full_data_cached(data_path)

    # Asegurar campaña y ventana única para el informe.
    campaign = store.get_campaign(campaign_id)
    if campaign is None:
        protocol_hash = compute_protocol_hash(PROTOCOL)
        store.create_campaign(Campaign(
            campaign_id=campaign_id,
            name=f"Benchmark comparison {campaign_id}",
            created_at=time.time(),
            protocol_hash=protocol_hash,
            data_hash=compute_data_hash(data_path or get_data_path()),
            code_version=compute_code_version(),
            status="active",
            notes=("Fase 4: random search vs buy&hold / SMA / grilla original "
                   f"con presupuesto {budget} y {len(seeds)} semillas"),
        ))

    window = Window(
        window_id="window_all",
        campaign_id=campaign_id,
        start_date=str(data.index[0].date()),
        end_date=str(data.index[-1].date()),
        is_development=1,
        created_at=time.time(),
    )
    store.save_window(window)

    # 1. Variabilidad entre semillas (random search repetido).
    variability = analyze_seed_variability(
        store, campaign_id, budget=budget, seeds=seeds, data=data)

    # 2. Referencias fijas.
    fixed_results = evaluate_fixed_specs(store, campaign_id)

    # 3. Grilla original (baseline exhaustivo).
    grid_result = evaluate_original_grid(store, campaign_id, budget=budget)

    # 4. Resumen comparativo: mejor retorno de cada enfoque.
    comparison: dict[str, Any] = {
        "random_search": {
            "best_return_pct_mean": variability["variability_stats"]["mean"],
            "best_return_pct_std": variability["variability_stats"]["std"],
            "best_return_pct_min": variability["variability_stats"]["min"],
            "best_return_pct_max": variability["variability_stats"]["max"],
            "n_seeds": variability["n_seeds"],
        },
        "buy_and_hold": {
            "total_return_pct": fixed_results["buy_and_hold"]["metrics"]["total_return_pct"],
            "sharpe": fixed_results["buy_and_hold"]["metrics"]["sharpe"],
            "max_drawdown_pct": fixed_results["buy_and_hold"]["metrics"]["max_drawdown_pct"],
        },
        "simple_sma_200": {
            "total_return_pct": fixed_results["simple_sma_200"]["metrics"]["total_return_pct"],
            "sharpe": fixed_results["simple_sma_200"]["metrics"]["sharpe"],
            "max_drawdown_pct": fixed_results["simple_sma_200"]["metrics"]["max_drawdown_pct"],
        },
        "original_grid": {
            "best_return_pct": grid_result["best_metrics"]["total_return_pct"] if grid_result["results"] else None,
            "n_evaluated": grid_result["n_evaluated"],
        },
    }

    report = {
        "campaign_id": campaign_id,
        "generated_at": time.time(),
        "protocol": PROTOCOL,
        "budget_per_searcher": budget,
        "vocabulary_source": "strategy_spec.generate_grid()",
        "n_seeds": len(seeds),
        "seeds": seeds,
        "comparison_summary": comparison,
        "seed_variability": variability,
        "fixed_references": fixed_results,
        "original_grid": grid_result,
    }

    return report


def print_comparison_report(report: dict[str, Any]) -> None:
    """Imprime el informe comparativo de forma legible."""
    print("=" * 72)
    print(f"  INFORME COMPARATIVO DE BENCHMARKS: {report['campaign_id']}")
    print("=" * 72)

    print(f"\n💰 Presupuesto por buscador: {report['budget_per_searcher']} evaluaciones")
    print(f"🌱 Semillas: {report['seeds']} ({report['n_seeds']} semillas)")
    print(f"📖 Vocabulario: {report['vocabulary_source']}")

    summary = report["comparison_summary"]

    print("\n📊 Resumen comparativo (mejor retorno neto total %):")
    rs = summary["random_search"]
    print(f"   Búsqueda aleatoria (media±std sobre {rs['n_seeds']} semillas): "
          f"{rs['best_return_pct_mean']:+.2f} ± {rs['best_return_pct_std']:.2f}")
    print(f"     rango: [{rs['best_return_pct_min']:+.2f}, {rs['best_return_pct_max']:+.2f}]")

    bh = summary["buy_and_hold"]
    print(f"   Buy & hold: {bh['total_return_pct']:+.2f}% "
          f"(sharpe={bh['sharpe']:.2f}, maxDD={bh['max_drawdown_pct']:.2f}%)")

    sma = summary["simple_sma_200"]
    print(f"   SMA simple 200: {sma['total_return_pct']:+.2f}% "
          f"(sharpe={sma['sharpe']:.2f}, maxDD={sma['max_drawdown_pct']:.2f}%)")

    grid = summary["original_grid"]
    print(f"   Grilla original ({grid['n_evaluated']} configs): "
          f"{grid['best_return_pct']:+.2f}%")

    print("\n🌱 Variabilidad por semilla (random search):")
    for entry in report["seed_variability"]["per_seed"]:
        print(f"   seed={entry['seed']:3d}: mejor={entry['best_config_id']:20s} "
              f"retorno={entry['best_return_pct']:+7.2f}%")

    stats = report["seed_variability"]["variability_stats"]
    print(f"\n   Estadísticas: media={stats['mean']:.2f}  std={stats['std']:.2f}  "
          f"min={stats['min']:.2f}  max={stats['max']:.2f}")

    print("\n" + "=" * 72)


# ─────────────────────────────────────────────
# Caché de datos (carga una sola vez por proceso)
# ─────────────────────────────────────────────

_DATA_CACHE: dict[str, pd.DataFrame] = {}


def _load_full_data_cached(data_path: str | None = None) -> pd.DataFrame:
    """Carga los datos OHLCV con caché por ruta (evita releer el CSV)."""
    path = data_path or get_data_path()
    if path not in _DATA_CACHE:
        _DATA_CACHE[path] = load_data_with_volume(path)
    return _DATA_CACHE[path]


def _ensure_window(store: ExperimentStore, campaign_id: str,
                   data: pd.DataFrame) -> None:
    """Asegura que exista la ventana 'window_all' para la campaña.

    Las evaluaciones de benchmark usan una única ventana que abarca todos los
    datos disponibles. Esta función la crea si no existe (idempotente).
    """
    window = Window(
        window_id="window_all",
        campaign_id=campaign_id,
        start_date=str(data.index[0].date()),
        end_date=str(data.index[-1].date()),
        is_development=1,
        created_at=time.time(),
    )
    store.save_window(window)  # INSERT OR IGNORE, idempotente


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Comparación de benchmarks: random search vs referencias fijas"
    )
    parser.add_argument("--campaign", default="benchmark_v1",
                        help="ID de la campaña (default: benchmark_v1)")
    parser.add_argument("--budget", type=int, default=200,
                        help="Presupuesto de evaluaciones por buscador (default: 200)")
    parser.add_argument("--seeds", type=int, nargs="+", default=[42, 43, 44, 45, 46],
                        help="Semillas para el análisis de variabilidad (≥5)")
    parser.add_argument("--output", help="Archivo JSON de salida del informe")

    args = parser.parse_args()

    store = ExperimentStore(Path("data/research.db"))
    try:
        report = generate_comparison_report(
            store, args.campaign, budget=args.budget, seeds=args.seeds)
        print_comparison_report(report)

        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with open(out_path, "w") as f:
                json.dump(report, f, indent=2, default=str)
            print(f"\n💾 Informe guardado en: {args.output}")
    finally:
        store.close()


if __name__ == "__main__":
    main()
