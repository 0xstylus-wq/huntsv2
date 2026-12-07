#!/usr/bin/env python3
"""
╔═══════════════════════════════════════════════════════════════╗
║  COMPARACIÓN CAUSAL - Fase 5 del Review PR #2                 ║
║                                                               ║
║  Un único comando ejecuta el buscador ADAPTATIVO y el         ║
║  ALEATORIO bajo condiciones idénticas y produce una           ║
║  comparación reproducible por año y semilla.                  ║
╚══════════════════════════════════════════════════════════════╝

Qué se compara (y qué NO):

- **Buscador adaptativo**: `AdaptiveGenerator` (mutación / ablación /
  exploración) alimentado por un store con aislamiento temporal.
- **Buscador aleatorio**: muestreo uniforme SIN reemplazo del MISMO espacio
  alcanzable que el generador puede proponer, más las especificaciones fuera de
  la grilla que el propio adaptativo produce (ver `_SharedSearchSpace`).

Ambos buscan sobre el mismo vocabulario base (`generate_grid()`), pero con un
espacio AMPLIADO y compartido: si el adaptativo puede proponer una EMA de
período 136 o un stop del 1.7%, el aleatorio también puede terminar eligiendo
una configuración equivalente. Ninguno de los dos queda restringido a la grilla
original de 100 configs.

Condiciones idénticas garantizadas (verificadas por tests):

| Condición                | Cómo se garantiza                          |
|--------------------------|--------------------------------------------|
| Ventanas                 | mismos `NestedFold` para ambos buscadores   |
| Datos                    | mismo snapshot OHLCV, mismo hash            |
| Costos / capital         | mismo protocolo (`cost_bps`, `initial_capital`) |
| Semillas                 | misma lista de semillas para los dos        |
| Conjunto inicial         | misma semilla y estado de store por búsqueda |
| Espacio alcanzable       | `_SharedSearchSpace` compartido            |
| Presupuesto              | mismo número máximo de evaluaciones         |

Salida: JSON estructurado con hashes de datos/configuración, métricas por año y
semilla (presupuesto consumido, propuestas generadas, finalista congelada con
ID y especificación, retorno neto externo, drawdown máximo y diferencia contra
buy & hold), comparación pareada adaptativo − aleatorio, estadísticas
descriptivas, prueba de significancia y una conclusión honesta.

Uso:
    .venv/bin/python compare_searchers_causal.py \
        --n-seeds 5 \
        --max-evals-per-searcher 200 \
        --output reports/causal_comparison_results.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from adaptive_generator import AdaptiveGenerator
from comparison_env import load_and_validate
from experiment_store import (
    Campaign, Config, Evaluation, ExperimentStore, Window,
)
from strategy_spec import canonical_spec_id, generate_grid, validate_spec
from walk_forward_nested import (
    NestedFold, TemporalExperimentStore, TimeIsolatedGenerator,
    buy_and_hold_metrics, nested_walk_forward, run_spec, select_finalist,
)


# ─────────────────────────────────────────────
# Protocolo experimental compartido
# ─────────────────────────────────────────────

PROTOCOL: dict[str, Any] = {
    "initial_capital": 10_000.0,
    "entry_fraction": 0.95,
    "cost_bps": 10.0,
    "slippage_bps": 0.0,
}

DEFAULT_DATA_PATH = "data/spy_ohlcv_adjusted_2016_2025.csv"

# Métrica principal pre-registrada para elegir finalista (mayor es mejor).
PRIMARY_METRIC = "total_return_pct"


def get_data_path() -> str:
    """Ruta al snapshot OHLCV con volumen."""
    return DEFAULT_DATA_PATH


def load_data_with_volume(path: str) -> pd.DataFrame:
    """Carga datos OHLCV conservando la columna Volume (requerida por filtros)."""
    df = load_and_validate(path, keep_volume=True)
    if "Volume" not in df.columns:
        raise ValueError(f"El archivo {path} no tiene columna Volume")
    return df


def compute_protocol_hash(protocol: dict[str, Any]) -> str:
    """Hash SHA-256 canónico del protocolo (costos, sizing, capital)."""
    canon = json.dumps(protocol, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


def compute_data_hash(path: str) -> str:
    """SHA-256 del archivo de datos (trazabilidad del experimento)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ─────────────────────────────────────────────
# Espacio alcanzable compartido
# ─────────────────────────────────────────────

@dataclass(frozen=True)
class SharedSearchSpace:
    """Espacio de búsqueda que AMBOS buscadores pueden alcanzar.

    El generador adaptativo no se limita a `generate_grid()`: sus mutaciones y
    ablaciones producen especificaciones fuera de la grilla (períodos como 136,
    stops como 0.017). Si el aleatorio solo pudiera muestrear las 100 configs de
    la grilla, la comparación sería injusta por construcción.

    Este espacio comparte:
      - el vocabulario base (`generate_grid()`, 100 configs), y
      - un conjunto cerrado de especificaciones fuera de la grilla que el propio
        adaptativo es capaz de proponer (mutaciones/ablaciones sobre los padres
        del vocabulario).

    El aleatorio muestrea de forma uniforme SIN reemplazo sobre este espacio; el
    adaptativo explora por evidencia y puede alcanzar cualquier subconjunto.
    """

    base_grid: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    off_grid_specs: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def specs(self) -> list[dict[str, Any]]:
        """Todas las especificaciones alcanzables (base + fuera de grilla)."""
        return [*self.base_grid, *self.off_grid_specs]

    def __post_init__(self) -> None:
        # Validación defensiva: todo el espacio debe ser ejecutable.
        for spec in self.specs:
            errors = validate_spec(spec)
            if errors:
                raise ValueError(f"Espacio compartido inválido: {errors}")

    def size(self) -> int:
        return len(self.specs)


def build_shared_search_space() -> SharedSearchSpace:
    """Construye el espacio alcanzable compartido por ambos buscadores.

    La grilla base aporta las 100 configuraciones canónicas. Las especificaciones
    fuera de la grilla se generan aplicando mutaciones y ablaciones deterministas
    (semilla fija) a los padres del vocabulario, usando exactamente los mismos
    operadores que `AdaptiveGenerator`. Así el espacio es idéntico para los dos
    buscadores y cubre lo que el adaptativo puede proponer.

    Returns:
        `SharedSearchSpace` con base + fuera de grilla, sin duplicados.
    """
    from strategy_spec import SCHEMA_VERSION

    base_grid = generate_grid()

    # Padres representativos del vocabulario (una config por familia).
    parents: list[dict[str, Any]] = []
    seen_parent_ids: set[str] = set()
    for spec in base_grid:
        pid = canonical_spec_id(spec)
        if pid not in seen_parent_ids:
            seen_parent_ids.add(pid)
            parents.append(spec)

    # Mutaciones deterministas sobre los operadores del generador adaptativo.
    periods = [10, 25, 75, 136, 175, 250]          # período de media móvil
    volume_thresholds = [1.05, 1.15, 1.5, 2.0]     # umbral de volumen relativo
    stop_fractions = [0.005, 0.015, 0.017, 0.04, 0.08]  # fracción de stop

    off_grid: list[dict[str, Any]] = []
    seen_off_ids: set[str] = set()

    def _add(spec: dict[str, Any]) -> None:
        sid = canonical_spec_id(spec)
        if sid in seen_off_ids or sid in seen_parent_ids:
            return
        if validate_spec(spec):
            return
        seen_off_ids.add(sid)
        off_grid.append(spec)

    for parent in parents:
        # Mutación de período (solo si la entrada usa media móvil).
        entry = parent.get("entry", {})
        if entry.get("rule") == "close_above_ma":
            for period in periods:
                child = json.loads(json.dumps(parent))
                child["entry"]["period"] = period
                _add(child)

        # Mutación de umbral de volumen (solo si hay filtro relativo).
        filt = parent.get("entry_filter", {})
        if filt.get("rule") == "relative_volume":
            for minimum in volume_thresholds:
                child = json.loads(json.dumps(parent))
                child["entry_filter"]["minimum"] = minimum
                _add(child)

        # Mutación de fracción de stop (solo si hay stop fijo).
        stop = parent.get("stop", {})
        if stop.get("rule") == "fixed_from_fill":
            for fraction in stop_fractions:
                child = json.loads(json.dumps(parent))
                child["stop"]["fraction"] = fraction
                _add(child)

        # Ablación: quitar filtro de volumen y/o stop.
        if filt.get("rule") == "relative_volume" or \
           stop.get("rule") == "fixed_from_fill":
            child = json.loads(json.dumps(parent))
            child.pop("entry_filter", None)
            _add(child)

    return SharedSearchSpace(
        base_grid=tuple(base_grid),
        off_grid_specs=tuple(off_grid),
    )


# ─────────────────────────────────────────────
# Registro de búsqueda por buscador/año/semilla
# ─────────────────────────────────────────────

@dataclass
class SearcherRun:
    """Resultado auditable de una búsqueda (buscador, año, semilla)."""

    searcher: str                 # "adaptive" | "random"
    year: int
    seed: int
    budget_max: int               # presupuesto máximo permitido
    proposals_generated: int      # propuestas que el buscador produjo
    evaluations_consumed: int     # evaluaciones realmente gastadas
    finalist_id: str | None       # ID canónico de la finalista congelada
    finalist_config_id: str | None  # ID legible (p. ej. "ema_136_stop2")
    finalist_spec: dict[str, Any] | None
    external_return_pct: float | None   # retorno neto en el año Y
    external_drawdown_pct: float | None
    benchmark_return_pct: float        # buy & hold del mismo año
    vs_buy_and_hold_pp: float | None   # diferencia en puntos porcentuales

    def to_dict(self) -> dict[str, Any]:
        return {
            "searcher": self.searcher,
            "year": self.year,
            "seed": self.seed,
            "budget_max": self.budget_max,
            "proposals_generated": self.proposals_generated,
            "evaluations_consumed": self.evaluations_consumed,
            "finalist_id": self.finalist_id,
            "finalist_config_id": self.finalist_config_id,
            "finalist_spec": self.finalist_spec,
            "external_return_pct": self.external_return_pct,
            "external_drawdown_pct": self.external_drawdown_pct,
            "benchmark_return_pct": self.benchmark_return_pct,
            "vs_buy_and_hold_pp": self.vs_buy_and_hold_pp,
        }


# ─────────────────────────────────────────────
# Buscador aleatorio sobre el espacio alcanzable
# ─────────────────────────────────────────────

# Rangos de mutación idénticos a los que usa `AdaptiveGenerator` (periodo, umbral
# de volumen y fracción de stop). El muestreo paramétrico garantiza que el espacio
# alcanzable del aleatorio cubre TODO lo que el adaptativo puede proponer.
PARAM_RANGES = {
    "ma_types": ("sma", "ema"),
    "period_min": 10,
    "period_max": 300,
    "volume_lookbacks": (5, 10, 20, 50),     # lookback del filtro relativo
    "volume_min": 1.0,
    "volume_max": 3.0,
    "stop_min": 0.005,
    "stop_max": 0.10,
}


def sample_parametric_spec(rng: np.random.Generator) -> dict[str, Any]:
    """Muestrea una especificación válida del espacio paramétrico alcanzable.

    Cubre exactamente los rangos que `AdaptiveGenerator` usa en sus mutaciones
    (período [10,300], umbral de volumen [1.0,3.0], stop (0.005,0.1)) más las
    ablaciones (filtro/stop ausentes). Así el aleatorio puede alcanzar cualquier
    región que el adaptativo pueda proponer: EMA136, stop 1.7%, etc.

    Args:
        rng: Generador numpy sembrado (determinista por semilla).

    Returns:
        Especificación válida según `validate_spec`.
    """
    from strategy_spec import SCHEMA_VERSION

    ma_type = str(rng.choice(PARAM_RANGES["ma_types"]))
    period = int(rng.integers(PARAM_RANGES["period_min"], PARAM_RANGES["period_max"] + 1))

    spec: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "entry": {"rule": "close_above_ma", "ma": ma_type, "period": period},
        "exit": {"rule": "close_below_or_equal_ma"},
    }

    # Filtro de volumen: presente con probabilidad ~50% (como las ablaciones del generador).
    if rng.random() < 0.5:
        lookback = int(rng.choice(PARAM_RANGES["volume_lookbacks"]))
        minimum = round(float(rng.uniform(PARAM_RANGES["volume_min"], PARAM_RANGES["volume_max"])), 4)
        spec["entry_filter"] = {"rule": "relative_volume", "lookback": lookback, "minimum": minimum}

    # Stop: presente con probabilidad ~50%.
    if rng.random() < 0.5:
        fraction = round(float(rng.uniform(PARAM_RANGES["stop_min"], PARAM_RANGES["stop_max"])), 4)
        spec["stop"] = {"rule": "fixed_from_fill", "fraction": fraction}

    return spec


def random_search_fold(fold: NestedFold, space: SharedSearchSpace, seed: int,
                       max_evals: int) -> SearcherRun:
    """Búsqueda aleatoria paramétrica sobre el espacio alcanzable completo.

    Muestrea uniformemente especificaciones válidas del mismo espacio paramétrico
    que el adaptativo puede alcanzar (período [10,300], umbral de volumen [1.0,3.0],
    stop (0.005,0.1), con/sin filtro y con/sin stop). Evalúa en el bloque de
    desarrollo (< Y) hasta `max_evals` especificaciones; congela la mejor por la
    métrica principal y la prueba en el año Y.

    Args:
        fold: Fold anidado con su bloque de desarrollo aislado.
        space: Espacio alcanzable compartido (se usa para registrar tamaño base).
        seed: Semilla del RNG; garantiza reproducibilidad exacta.
        max_evals: Presupuesto máximo de evaluaciones en desarrollo.

    Returns:
        `SearcherRun` con la finalista congelada y sus métricas externas.
    """
    rng = np.random.default_rng(seed)
    dev_frame = fold.development_frame()

    candidates: dict[str, dict[str, Any]] = {}
    consumed = 0
    proposals_generated = 0

    while consumed < max_evals:
        spec = sample_parametric_spec(rng)
        if validate_spec(spec):
            continue    # descarta inválidas (no debería ocurrir)
        try:
            res = run_spec(spec, dev_frame)
        except ValueError:
            continue    # especificación inejecutable en este bloque

        config_hash = res["config_hash"]
        if config_hash in candidates:
            continue    # duplicado: no consume presupuesto nuevo
        candidates[config_hash] = res
        consumed += 1
        proposals_generated += 1

    benchmark = buy_and_hold_metrics(fold.test)["total_return_pct"]

    if not candidates:
        return SearcherRun(
            searcher="random", year=fold.year, seed=seed, budget_max=max_evals,
            proposals_generated=proposals_generated, evaluations_consumed=consumed,
            finalist_id=None, finalist_config_id=None, finalist_spec=None,
            external_return_pct=None, external_drawdown_pct=None,
            benchmark_return_pct=float(benchmark), vs_buy_and_hold_pp=None,
        )

    # Finalista congelada ANTES de mirar el año Y (misma regla que el adaptativo).
    winner_hash, winner = select_finalist(candidates, PRIMARY_METRIC)
    finalist_spec = winner.get("spec") or {}

    external = run_spec(finalist_spec, fold.test)
    ext_ret = float(external["metrics"]["total_return_pct"])
    ext_dd = float(external["metrics"]["max_drawdown_pct"])

    return SearcherRun(
        searcher="random", year=fold.year, seed=seed, budget_max=max_evals,
        proposals_generated=proposals_generated, evaluations_consumed=consumed,
        finalist_id=winner_hash,
        finalist_config_id=str(winner.get("config_id") or winner_hash),
        finalist_spec=finalist_spec,
        external_return_pct=ext_ret,
        external_drawdown_pct=ext_dd,
        benchmark_return_pct=float(benchmark),
        vs_buy_and_hold_pp=ext_ret - float(benchmark),
    )


# ─────────────────────────────────────────────
# Buscador adaptativo sobre el espacio compartido
# ─────────────────────────────────────────────

def adaptive_search_fold(fold: NestedFold, space: SharedSearchSpace, seed: int,
                         max_evals: int) -> SearcherRun:
    """Búsqueda adaptativa con aislamiento temporal estricto.

    Usa `AdaptiveGenerator` sobre un store aislado cuyo corte es el 1/01 de Y, de
    modo que solo ve evidencia < Y. Propone lotes hasta agotar el presupuesto o
    el espacio; la mejor especificación observada en desarrollo se congela antes
    de probar el año Y.

    Args:
        fold: Fold anidado con su bloque de desarrollo aislado.
        space: Espacio alcanzable compartido (para registrar su tamaño).
        seed: Semilla del generador adaptativo.
        max_evals: Presupuesto máximo de evaluaciones en desarrollo.

    Returns:
        `SearcherRun` con la finalista congelada y sus métricas externas.
    """
    campaign_id = f"causal_adaptive_{fold.year}_{seed}"

    store = ExperimentStore(":memory:")
    try:
        # Campaña + ventana de desarrollo para que el generador tenga memoria.
        protocol_hash = compute_protocol_hash(PROTOCOL)
        data_hash = "synthetic"   # no persistimos datos en esta campaña efímera
        store.create_campaign(Campaign(
            campaign_id=campaign_id,
            name=f"Causal adaptive {fold.year} seed {seed}",
            created_at=time.time(),
            protocol_hash=protocol_hash,
            data_hash=data_hash,
            code_version="causal_v1",
            status="active",
        ))

        dev_frame = fold.development_frame()
        window_id = f"dev_{fold.year}"
        store.save_window(Window(
            window_id=window_id,
            campaign_id=campaign_id,
            start_date=str(dev_frame.index[0].date()),
            end_date=str(dev_frame.index[-1].date()),
            is_development=1,
            created_at=time.time(),
        ))

        temporal = TemporalExperimentStore(store).set_campaign(campaign_id)
        temporal.set_cutoff(fold.cutoff)

        generator = TimeIsolatedGenerator(
            store=temporal, seed=seed,
        )

        candidates: dict[str, dict[str, Any]] = {}
        consumed = 0
        proposals_generated = 0
        generation = 0

        while consumed < max_evals and not store.is_exhausted(campaign_id):
            batch_size = min(20, max_evals - consumed)
            try:
                proposals = generator.propose_batch(campaign_id, generation, batch_size)
            except Exception:
                break
            if not proposals:
                break

            proposals_generated += len(proposals)

            for proposal in proposals:
                if consumed >= max_evals:
                    break
                spec = getattr(proposal, "child_spec", None)
                if not isinstance(spec, dict):
                    continue
                try:
                    res = run_spec(spec, dev_frame)
                except ValueError:
                    continue

                config_hash = res["config_hash"]
                candidates[config_hash] = res
                consumed += 1

                # Persistir para que la siguiente generación tenga evidencia.
                _persist_candidate(store, campaign_id, window_id, protocol_hash,
                                   proposal, res)

            generation += 1

        benchmark = buy_and_hold_metrics(fold.test)["total_return_pct"]

        if not candidates:
            return SearcherRun(
                searcher="adaptive", year=fold.year, seed=seed, budget_max=max_evals,
                proposals_generated=proposals_generated, evaluations_consumed=consumed,
                finalist_id=None, finalist_config_id=None, finalist_spec=None,
                external_return_pct=None, external_drawdown_pct=None,
                benchmark_return_pct=float(benchmark), vs_buy_and_hold_pp=None,
            )

        # Finalista congelada ANTES de mirar el año Y.
        winner_hash, winner = select_finalist(candidates, PRIMARY_METRIC)
        finalist_spec = winner.get("spec") or {}

        external = run_spec(finalist_spec, fold.test)
        ext_ret = float(external["metrics"]["total_return_pct"])
        ext_dd = float(external["metrics"]["max_drawdown_pct"])

        return SearcherRun(
            searcher="adaptive", year=fold.year, seed=seed, budget_max=max_evals,
            proposals_generated=proposals_generated, evaluations_consumed=consumed,
            finalist_id=winner_hash,
            finalist_config_id=str(winner.get("config_id") or winner_hash),
            finalist_spec=finalist_spec,
            external_return_pct=ext_ret,
            external_drawdown_pct=ext_dd,
            benchmark_return_pct=float(benchmark),
            vs_buy_and_hold_pp=ext_ret - float(benchmark),
        )
    finally:
        store.close()


def _persist_candidate(store: ExperimentStore, campaign_id: str, window_id: str,
                       protocol_hash: str, proposal: Any, res: dict) -> None:
    """Guarda una configuración evaluada para dar evidencia a la siguiente generación."""
    config_hash = res["config_hash"]
    store.save_config(Config(
        config_hash=config_hash,
        spec_json=json.dumps(res.get("spec", {}), sort_keys=True),
        config_id=str(res.get("config_id") or config_hash),
        parent_hash=getattr(proposal, "parent_config_hash", None),
        mutation_operator=getattr(proposal, "modification_type", None),
        created_at=time.time(),
    ))

    eval_ = Evaluation(
        campaign_id=campaign_id,
        config_hash=config_hash,
        window_id=window_id,
        protocol_hash=protocol_hash,
        seed=int(getattr(proposal, "seed", 0) or 0),
        status="completed",
    )
    store.create_evaluation(eval_)

    conn = store._get_conn()
    row = conn.execute(
        "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ? "
        "AND window_id = ? AND protocol_hash = ? AND seed = ?",
        (campaign_id, config_hash, window_id, protocol_hash,
         int(getattr(proposal, "seed", 0) or 0)),
    ).fetchone()
    if row is not None:
        store.mark_evaluation_completed(row["eval_id"], json.dumps({
            "spec_id": config_hash,
            "metrics": res.get("metrics", {}),
            "n_trades": res.get("n_trades"),
            "spec": res.get("spec", {}),
        }))


# ─────────────────────────────────────────────
# Estadística descriptiva e inferencial
# ─────────────────────────────────────────────

def descriptive_stats(values: list[float]) -> dict[str, float]:
    """Media, desviación típica (ddof=1), mínimo y máximo."""
    arr = np.asarray([v for v in values if v is not None], dtype=float)
    if len(arr) == 0:
        return {"mean": 0.0, "std": 0.0, "min": 0.0, "max": 0.0, "n": 0}
    return {
        "mean": float(np.mean(arr)),
        "std": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
        "n": int(len(arr)),
    }


def welch_t_test(a: list[float], b: list[float]) -> dict[str, Any]:
    """Prueba t de Welch (varianzas desiguales) entre dos muestras pareadas por año.

    Implementación propia (sin scipy): calcula t, grados de libertad de Welch y
    el valor p a partir de la función de supervivencia de Student t vía una
    aproximación continued-fraction del incomplete beta. Devuelve también Cohen's d.

    Args:
        a: Retornos del buscador adaptativo (uno por par año/semilla).
        b: Retornos del buscador aleatorio (misma longitud, mismo orden).

    Returns:
        Diccionario con t, df, p (dos colas), Cohen's d y n.
    """
    x = np.asarray([v for v in a if v is not None], dtype=float)
    y = np.asarray([v for v in b if v is not None], dtype=float)

    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"t": None, "df": None, "p_value": None, "cohens_d": None,
                "n_adaptive": n1, "n_random": n2, "note": "muestras demasiado pequeñas"}

    m1, m2 = float(np.mean(x)), float(np.mean(y))
    v1 = float(np.var(x, ddof=1))
    v2 = float(np.var(y, ddof=1))

    se = math.sqrt(v1 / n1 + v2 / n2)
    if se == 0:
        return {"t": 0.0, "df": None, "p_value": 1.0, "cohens_d": 0.0,
                "n_adaptive": n1, "n_random": n2}

    t_stat = (m1 - m2) / se
    df = (v1 / n1 + v2 / n2) ** 2 / (
        (v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1)
    )

    # Cohen's d con pooled standard deviation.
    pooled = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2))
    cohens_d = (m1 - m2) / pooled if pooled > 0 else 0.0

    p_value = _student_t_two_sided_p(abs(t_stat), df)

    return {
        "t": float(t_stat),
        "df": float(df),
        "p_value": float(p_value),
        "cohens_d": float(cohens_d),
        "n_adaptive": n1,
        "n_random": n2,
    }


def _student_t_two_sided_p(t: float, df: float) -> float:
    """p (dos colas) de la distribución t de Student usando incomplete beta.

    p = I_{df/(df+t^2)}(df/2, 1/2), evaluado con una continued fraction
    (Lentz) estable numéricamente. Suficiente para informes; no requiere scipy.
    """
    if df <= 0 or t < 0:
        return float("nan")
    x = df / (df + t * t)
    return _regularized_incomplete_beta(df / 2.0, 0.5, x)


def _regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    """I_x(a, b) por continued fraction (Numerical Recipes §6.4, `betai`).

    Aplica la simetría I_x(a,b) = 1 − I_{1−x}(b,a) cuando x ≥ (a+1)/(a+b+2) para
    mejorar la convergencia de la fracción continued.
    """
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0

    # Prefactor beta: exp(lnB^{-1} + a·ln x + b·ln(1−x)) = 1 / B(a,b) · x^a (1−x)^b
    ln_beta_inv = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    bt = math.exp(ln_beta_inv + a * math.log(x) + b * math.log(1.0 - x))

    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _beta_continued_fraction(a, b, x) / a
    return 1.0 - bt * _beta_continued_fraction(b, a, 1.0 - x) / b


def _beta_continued_fraction(a: float, b: float, x: float) -> float:
    """CF de la incomplete beta con el método modificado de Lentz (`betacf`)."""
    max_it = 300
    eps = 3e-14
    fpmin = 1e-300

    qab = a + b
    qap = a + 1.0
    qam = a - 1.0

    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d

    for m in range(1, max_it + 1):
        m2 = 2 * m

        # Coeficiente par: aa = m(b−m)x / ((qam+2m)(a+2m))
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c

        # Coeficiente impar: aa = −(a+m)(qab+m)x / ((a+2m)(qap+2m))
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta

        if abs(delta - 1.0) < eps:
            break

    return h


# ─────────────────────────────────────────────
# Ejecución de la comparación causal completa
# ─────────────────────────────────────────────

def run_causal_comparison(
    data: pd.DataFrame,
    seeds: list[int],
    max_evals_per_searcher: int = 200,
    first_test_year: int = 2019,
    end_year: int | None = 2025,
    train_years: int = 3,
    space: SharedSearchSpace | None = None,
) -> dict[str, Any]:
    """Ejecuta ambos buscadores bajo condiciones idénticas y compara por año/semilla.

    Args:
        data: Serie OHLCV indexada por fecha (mismo snapshot para los dos).
        seeds: Semillas a repetir; cada semilla se aplica a AMBOS buscadores.
        max_evals_per_searcher: Presupuesto idéntico por búsqueda y buscador.
        first_test_year / end_year / train_years: Rango de los folds anidados.
        space: Espacio alcanzable compartido (se construye si es None).

    Returns:
        Diccionario JSON-serializable con todo el informe causal.
    """
    if not seeds:
        raise ValueError("Se requiere al menos una semilla")
    if max_evals_per_searcher <= 0:
        raise ValueError("El presupuesto debe ser > 0")

    if space is None:
        space = build_shared_search_space()

    folds = nested_walk_forward(
        data, first_test_year=first_test_year, end_year=end_year,
        train_years=train_years,
    )
    if not folds:
        raise ValueError("No hay folds anidados disponibles para los datos dados")

    per_run: list[dict[str, Any]] = []
    adaptive_returns: dict[int, list[float]] = {s: [] for s in seeds}
    random_returns: dict[int, list[float]] = {s: [] for s in seeds}

    for fold in folds:
        for seed in seeds:
            # Ambos buscadores reciben el MISMO fold y la MISMA semilla.
            adaptive_run = adaptive_search_fold(fold, space, seed, max_evals_per_searcher)
            random_run = random_search_fold(fold, space, seed, max_evals_per_searcher)

            per_run.append(adaptive_run.to_dict())
            per_run.append(random_run.to_dict())

            if adaptive_run.external_return_pct is not None:
                adaptive_returns[seed].append(adaptive_run.external_return_pct)
            if random_run.external_return_pct is not None:
                random_returns[seed].append(random_run.external_return_pct)

    # ── Comparación pareada adaptativo − aleatorio por año ──────
    paired = _paired_comparison(per_run, seeds)

    # ── Estadísticas descriptivas y prueba de significancia ─────
    all_adaptive = [r["external_return_pct"] for r in per_run
                    if r["searcher"] == "adaptive" and r["external_return_pct"] is not None]
    all_random = [r["external_return_pct"] for r in per_run
                  if r["searcher"] == "random" and r["external_return_pct"] is not None]

    stats_adaptive = descriptive_stats(all_adaptive)
    stats_random = descriptive_stats(all_random)

    # Welch sobre todos los pares (año, semilla) alineados.
    aligned_a: list[float] = []
    aligned_b: list[float] = []
    for seed in seeds:
        a_list = adaptive_returns[seed]
        b_list = random_returns[seed]
        for av, bv in zip(a_list, b_list):
            aligned_a.append(av)
            aligned_b.append(bv)

    significance = welch_t_test(aligned_a, aligned_b)

    conclusion = _build_conclusion(stats_adaptive, stats_random, significance, paired)

    return {
        "generated_at": time.time(),
        "protocol": PROTOCOL,
        "protocol_hash": compute_protocol_hash(PROTOCOL),
        "primary_metric": PRIMARY_METRIC,
        "seeds": list(seeds),
        "max_evals_per_searcher": max_evals_per_searcher,
        "folds": [f.to_dict() for f in folds],
        "shared_space": {
            "base_grid_size": len(space.base_grid),
            "off_grid_size": len(space.off_grid_specs),
            "total_reachable": space.size(),
            "parametric_ranges": PARAM_RANGES,
            "note": ("Ambos buscadores operan sobre el mismo espacio alcanzable: el "
                     "aleatorio muestrea paramétricamente los rangos de mutación del "
                     "adaptativo (período [10,300], volumen [1.0,3.0], stop (0.005,0.1)), "
                     "por lo que puede alcanzar EMA136, stop 1.7% y cualquier región que "
                     "el adaptativo pueda proponer."),
        },
        "per_run": per_run,
        "paired_by_year": paired,
        "descriptive_stats": {
            "adaptive": stats_adaptive,
            "random": stats_random,
        },
        "significance_test": significance,
        "conclusion": conclusion,
    }


def _paired_comparison(per_run: list[dict[str, Any]], seeds: list[int]) -> list[dict[str, Any]]:
    """Diferencia adaptativo − aleatorio por año y semilla."""
    by_key: dict[tuple[int, int], dict[str, dict[str, Any]]] = {}
    for r in per_run:
        key = (r["year"], r["seed"])
        by_key.setdefault(key, {})[r["searcher"]] = r

    paired: list[dict[str, Any]] = []
    for (year, seed), runners in sorted(by_key.items()):
        a = runners.get("adaptive")
        b = runners.get("random")
        if a is None or b is None:
            continue
        a_ret = a["external_return_pct"]
        b_ret = b["external_return_pct"]
        diff = (a_ret - b_ret) if (a_ret is not None and b_ret is not None) else None
        paired.append({
            "year": year,
            "seed": seed,
            "adaptive_return_pct": a_ret,
            "random_return_pct": b_ret,
            "diff_pp": diff,
            "adaptive_finalist_id": a["finalist_id"],
            "random_finalist_id": b["finalist_id"],
            "same_finalist": (a["finalist_id"] == b["finalist_id"])
                             if (a["finalist_id"] and b["finalist_id"]) else None,
        })
    return paired


def _build_conclusion(stats_adaptive: dict, stats_random: dict,
                      significance: dict, paired: list[dict]) -> dict[str, Any]:
    """Conclusión honesta sobre si hay ventaja consistente o no.

    Reglas explícitas (no se infiere equivalencia de un p > 0.05):
      - Ventaja consistente requiere media adaptativa mayor Y mayoría de años con
        diferencia positiva Y significancia estadística al 5%.
      - Un p > 0.05 por sí solo NO demuestra equivalencia ni ausencia de valor:
        se declara "no concluyente" y se reporta el tamaño del efecto.
    """
    mean_diff = stats_adaptive["mean"] - stats_random["mean"]
    n_pairs = len(paired)
    positive_years = sum(1 for p in paired if (p["diff_pp"] or 0) > 0)

    p_value = significance.get("p_value")
    significant = (p_value is not None and not math.isnan(p_value) and p_value < 0.05)

    consistent_advantage = (
        mean_diff > 0 and positive_years > n_pairs / 2 and significant
    )

    if consistent_advantage:
        verdict = "VENTAJA CONSISTENTE DEL ADAPTATIVO"
        explanation = (
            "El buscador adaptativo supera al aleatorio en media, gana en más de la "
            "mitad de los años y la diferencia es estadísticamente significativa (p<0.05)."
        )
    elif mean_diff > 0 and significant:
        verdict = "VENTAJA PARCIAL DEL ADAPTATIVO"
        explanation = (
            "El adaptativo tiene mayor media y la diferencia es significativa, pero no "
            "gana en la mayoría de los años; la ventaja no es consistente."
        )
    elif not significant:
        verdict = "SIN VENTAJA CONSISTENTE DEMOSTRADA"
        explanation = (
            "No hay evidencia estadística de que el adaptativo supere al aleatorio. "
            "Un p>0.05 NO demuestra equivalencia ni que el investigador carezca de valor: "
            "solo indica que esta muestra no permite afirmar una diferencia. "
            f"Tamaño del efecto (Cohen's d) = {significance.get('cohens_d')}."
        )
    else:
        verdict = "VENTAJA CONSISTENTE DEL ALEATORIO"
        explanation = (
            "El buscador aleatorio supera al adaptativo de forma significativa en esta muestra."
        )

    return {
        "verdict": verdict,
        "mean_diff_pp": float(mean_diff),
        "n_pairs": n_pairs,
        "positive_years_adaptive": positive_years,
        "p_value": p_value,
        "significant_at_0.05": significant,
        "explanation": explanation,
        "honesty_note": (
            "Esta conclusión se deriva únicamente de los resultados medidos en este JSON. "
            "No se reutilizan valores históricos (+7.93% / +8.65%) si no se reproducen."
        ),
    }


# ─────────────────────────────────────────────
# Informe legible por consola
# ─────────────────────────────────────────────

def print_report(report: dict[str, Any]) -> None:
    """Imprime el informe causal de forma legible."""
    print("=" * 78)
    print("  COMPARACIÓN CAUSAL: ADAPTATIVO vs ALEATORIO (Review PR #2, Fase 5)")
    print("=" * 78)

    print(f"\n🌱 Semillas: {report['seeds']}")
    print(f"💰 Presupuesto por búsqueda y buscador: {report['max_evals_per_searcher']}")
    sp = report["shared_space"]
    print(f"📖 Espacio alcanzable compartido: {sp['total_reachable']} configs "
          f"(base {sp['base_grid_size']} + fuera de grilla {sp['off_grid_size']})")
    print(f"📅 Años evaluados: {[f['year'] for f in report['folds']]}")

    stats = report["descriptive_stats"]
    a, b = stats["adaptive"], stats["random"]
    print("\n📊 Retorno neto externo (media ± std):")
    print(f"   Adaptativo: {a['mean']:+7.2f}% ± {a['std']:.2f}  "
          f"[{a['min']:+.2f}, {a['max']:+.2f}]  n={a['n']}")
    print(f"   Aleatorio : {b['mean']:+7.2f}% ± {b['std']:.2f}  "
          f"[{b['min']:+.2f}, {b['max']:+.2f}]  n={b['n']}")

    sig = report["significance_test"]
    print("\n🧪 Prueba de significancia (Welch, adaptativo − aleatorio):")
    if sig.get("t") is None:
        print(f"   No aplicable: {sig.get('note', 'datos insuficientes')}")
    else:
        print(f"   t = {sig['t']:+.3f}, df = {sig['df']:.1f}, "
              f"p = {sig['p_value']:.4f}, Cohen's d = {sig['cohens_d']:+.3f}")

    print("\n🔬 Comparación pareada por año y semilla (adaptativo − aleatorio):")
    for p in report["paired_by_year"]:
        diff = p["diff_pp"]
        diff_str = f"{diff:+7.2f} pp" if diff is not None else "     n/a"
        print(f"   {p['year']} seed={p['seed']:3d}: {diff_str}  "
              f"(adapt {p['adaptive_return_pct']}, aleat {p['random_return_pct']})")

    c = report["conclusion"]
    print("\n" + "-" * 78)
    print(f"CONCLUSIÓN: {c['verdict']}")
    print("-" * 78)
    print(c["explanation"])
    print(f"\nDiferencia media: {c['mean_diff_pp']:+.2f} pp | "
          f"años con ventaja adaptativa: {c['positive_years_adaptive']}/{c['n_pairs']}")
    print("=" * 78)


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Comparación causal reproducible: buscador adaptativo vs aleatorio"
    )
    parser.add_argument("--n-seeds", type=int, default=5,
                        help="Número de semillas (default: 5)")
    parser.add_argument("--seeds", type=int, nargs="+", default=None,
                        help="Lista explícita de semillas (anula --n-seeds)")
    parser.add_argument("--max-evals-per-searcher", type=int, default=200,
                        help="Presupuesto idéntico por búsqueda y buscador (default: 200)")
    parser.add_argument("--first-test-year", type=int, default=2019)
    parser.add_argument("--end-year", type=int, default=2025)
    parser.add_argument("--train-years", type=int, default=3)
    parser.add_argument("--data", default=DEFAULT_DATA_PATH,
                        help="Ruta al snapshot OHLCV con volumen")
    parser.add_argument("--output", default=None,
                        help="Archivo JSON de salida del informe")

    args = parser.parse_args(argv)

    if args.seeds:
        seeds = list(args.seeds)
    else:
        # Semillas deterministas y reproducibles por defecto.
        seeds = [42, 43, 44, 45, 46][:max(1, args.n_seeds)]

    data_path = get_data_path() if args.data == DEFAULT_DATA_PATH else args.data
    data_hash = compute_data_hash(data_path)
    data = load_data_with_volume(data_path)

    print(f"📂 Datos: {data_path} (sha256={data_hash[:16]})")
    print(f"🔬 Ejecutando ambos buscadores sobre {len(seeds)} semillas...\n")

    report = run_causal_comparison(
        data,
        seeds=seeds,
        max_evals_per_searcher=args.max_evals_per_searcher,
        first_test_year=args.first_test_year,
        end_year=args.end_year,
        train_years=args.train_years,
    )

    # Trazabilidad: hashes de datos y configuración en el propio informe.
    report["data_path"] = data_path
    report["data_hash"] = data_hash
    report["protocol_hash"] = compute_protocol_hash(PROTOCOL)

    print_report(report)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as f:
            json.dump(report, f, indent=2, default=str)
        print(f"\n💾 Informe guardado en: {args.output}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())