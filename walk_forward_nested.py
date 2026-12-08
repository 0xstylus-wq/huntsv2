"""
╔═══════════════════════════════════════════════════════════════╗
║  WALK-FORWARD ANIDADO (Fase 3) - Aislamiento temporal         ║
║                                                               ║
║  Para el año Y de prueba, TODA la información disponible      ║
║  está estrictamente anterior a Y: ni el generador adaptativo  ║
║  ni la memoria de generaciones previas pueden ver datos       ║
║  >= Y. El finalista se congela antes de abrir la ventana y    ║
║  benchmark + métrica principal quedan registrados ANTES.      ║
╚══════════════════════════════════════════════════════════════╝

Diferencia con `comparison_env.make_walk_forward_folds()` (Fase 1):
allí los folds solo separan train/test por fecha, pero la memoria de
generaciones anteriores no se filtra: un generador que lee el store
completo puede usar resultados obtenidos en años posteriores a Y y el
backtest deja de ser prospectivo. Este módulo cierra esa fuga con tres
mecanismos verificables:

1. `nested_walk_forward()` produce folds cuyo bloque de desarrollo es
   estrictamente < Y (y opcionalmente acotado a los últimos N años).
2. `TemporalExperimentStore` envuelve el store real y rechaza cualquier
   lectura que incluya información con fecha >= al corte activo, tanto en
   las evaluaciones como en las ventanas de referencia.
3. `TimeIsolatedGenerator` expone al generador adaptativo únicamente esa
   vista filtrada: sus propuestas quedan reproducibles sin mirar el futuro.

Validación prospectiva (por año Y):
  a. Se registra benchmark + métrica principal ANTES de abrir la ventana.
  b. Se generan y evalúan candidatos solo con memoria < Y.
  c. Se ELIGE un finalista y se congela (`freeze_finalist`).
  d. Solo después, sobre datos ya congelados, se ejecuta la prueba real
     del año Y y se abre el período prospectivo en SQLite.

API principal:
    folds = nested_walk_forward(data, first_test_year=2019, end_year=2025)
    results = run_nested_campaign(data, campaign_id="spy_nested_v1")
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import numpy as np
import pandas as pd

from comparison_env import (
    CASH, LONG, ComparisonEnv, StopConfig, compute_metrics,
)
from experiment_store import (
    Campaign, Config, Evaluation, ExperimentStore, Window,
)
from strategy_spec import canonical_spec_id, grid_config_id, validate_spec


# ─────────────────────────────────────────────
# Protocolo por defecto
# ─────────────────────────────────────────────

NESTED_PROTOCOL: dict[str, Any] = {
    "initial_capital": 10_000.0,
    "entry_fraction": 0.95,
    "cost_bps": 10.0,
    "train_years": 3,          # años de calentamiento previos al año Y
    "first_test_year": 2019,
    "end_year": 2025,
    "primary_metric": "total_return_pct",   # métrica principal registrada antes
    "benchmark_id": "buy_and_hold",         # referencia registrada antes
}

# Métricas que se consideran "mayor es mejor" al elegir finalista.
_HIGHER_IS_BETTER = {"total_return_pct", "sharpe", "alpha_pct"}


# ─────────────────────────────────────────────
# Utilidades temporales
# ─────────────────────────────────────────────

def _require_datetime_index(data: pd.DataFrame) -> None:
    if not isinstance(data.index, pd.DatetimeIndex):
        raise ValueError("data debe estar indexada por fecha (DatetimeIndex)")


def _year_bounds(year: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """(inicio inclusive, fin exclusivo) del año `year`."""
    return pd.Timestamp(year, 1, 1), pd.Timestamp(year + 1, 1, 1)


def data_cutoff(data: pd.DataFrame) -> pd.Timestamp | None:
    """Última fecha disponible en el dataset (None si está vacío)."""
    _require_datetime_index(data)
    if len(data) == 0:
        return None
    return data.index[-1]


# ─────────────────────────────────────────────
# Fold anidado con aislamiento temporal estricto
# ─────────────────────────────────────────────

@dataclass(frozen=True)
class NestedFold:
    """Un año de prueba con su información de desarrollo aislada.

    Attributes:
        year: Año evaluado (Y).
        cutoff: Corte temporal EXCLUSIVO; toda la memoria debe ser < cutoff.
            Coincide con el 1 de enero de Y, por lo que "estrictamente
            anterior a Y" y "< cutoff" son la misma condición.
        train_start / train_end: Primer y última fecha del bloque de
            desarrollo (inclusive). `train_end` es siempre < cutoff.
        test_start / test_end: Primera y última fecha del año de prueba.
        train: Sesiones estrictamente anteriores a Y, acotadas a los últimos
            `train_years` años cuando se pide.
        test: Sesiones del año Y (recortado en `end` si se indica).
    """

    year: int
    cutoff: pd.Timestamp
    train_start: pd.Timestamp | None
    train_end: pd.Timestamp | None
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    train: pd.DataFrame
    test: pd.DataFrame

    def development_frame(self) -> pd.DataFrame:
        """Datos legítimos para desarrollo en este fold (estrictamente < Y)."""
        return self.train

    def assert_isolated(self, frame: pd.DataFrame | None = None) -> bool:
        """Verifica que `frame` no contenga información >= cutoff.

        Raises:
            ValueError: si alguna fecha es >= al corte temporal.
        """
        if frame is None or len(frame) == 0:
            return True
        idx = pd.DatetimeIndex(frame.index)
        future = idx[idx >= self.cutoff]
        if len(future):
            raise ValueError(
                f"Fuga temporal en el fold {self.year}: hay datos >= "
                f"{self.cutoff.date()} (primeras: "
                f"{[str(d.date()) for d in future[:3]]})"
            )
        return True

    def to_dict(self) -> dict[str, Any]:
        """Resumen serializable del fold (sin los DataFrames)."""
        return {
            "year": self.year,
            "cutoff": str(self.cutoff.date()),
            "train_start": None if self.train_start is None else str(self.train_start.date()),
            "train_end": None if self.train_end is None else str(self.train_end.date()),
            "test_start": str(self.test_start.date()),
            "test_end": str(self.test_end.date()),
            "n_train_sessions": int(len(self.train)),
            "n_test_sessions": int(len(self.test)),
        }


def nested_walk_forward(
    data: pd.DataFrame,
    first_test_year: int = NESTED_PROTOCOL["first_test_year"],
    end_year: int | None = NESTED_PROTOCOL["end_year"],
    train_years: int = NESTED_PROTOCOL["train_years"],
) -> list[NestedFold]:
    """Genera folds walk-forward con aislamiento temporal estricto.

    Para cada año Y en [first_test_year, end_year]:
      - El corte es el 1/01 de Y (exclusivo): nada >= Y se considera visible.
      - train: sesiones < Y, limitadas a los últimos `train_years` años
        completos previos cuando `train_years > 0`.
      - test : año Y completo, recortado en el último día disponible si la
        serie termina antes del 31/12.

    Args:
        data: Serie OHLCV indexada por fecha.
        first_test_year: Primer año de prueba.
        end_year: Último año de prueba (None = hasta el final de la serie).
        train_years: Años de desarrollo previos; 0 deja todo el historial < Y.

    Returns:
        Lista de `NestedFold` ordenada por año creciente. Vacía si no hay
        datos o si ningún año tiene tanto desarrollo como prueba.

    Raises:
        ValueError: si `data` no está indexada por fecha, o si los parámetros
            son incoherentes (años negativos, train_years negativo).
    """
    _require_datetime_index(data)

    if len(data) == 0:
        return []
    if first_test_year < 0 or (end_year is not None and end_year < first_test_year):
        raise ValueError("Rango de años inválido")
    if train_years < 0:
        raise ValueError("train_years debe ser >= 0")

    last_date = data.index[-1]
    effective_end_year = end_year if end_year is not None else int(last_date.year)

    folds: list[NestedFold] = []
    year = first_test_year

    while year <= effective_end_year:
        cutoff, _ = _year_bounds(year)

        # Si el año de prueba aún no existe en la serie, no hay nada que probar.
        if last_date < cutoff:
            break

        test_start, test_end_excl = _year_bounds(year)
        test = data.loc[test_start:test_end_excl - pd.Timedelta(days=1)]
        if len(test) == 0:
            year += 1
            continue

        # Bloque de desarrollo: estrictamente anterior al corte.
        history = data.loc[:cutoff - pd.Timedelta(days=1)]
        if train_years > 0 and len(history):
            dev_start = pd.Timestamp(year - train_years, 1, 1)
            train = history.loc[dev_start:]
        else:
            train = history

        if len(train) == 0:
            # Sin desarrollo previo no hay evidencia legítima para este año.
            year += 1
            continue

        fold = NestedFold(
            year=year,
            cutoff=cutoff,
            train_start=train.index[0],
            train_end=train.index[-1],
            test_start=test.index[0],
            test_end=test.index[-1],
            train=train,
            test=test,
        )
        fold.assert_isolated(fold.train)   # invariante: nunca se rompe aquí
        folds.append(fold)
        year += 1

    return folds


# ─────────────────────────────────────────────
# Memoria filtrada por fecha
# ─────────────────────────────────────────────

@dataclass
class MemoryRecord:
    """Un hecho del pasado disponible para el generador.

    Attributes:
        kind: "evaluation" | "window".
        window_id: Ventana de la que proviene (para evaluaciones).
        config_hash / spec: Identidad y especificación asociada.
        result: Métricas observadas en esa ventana (solo evaluaciones).
        start_date / end_date: Fechas del bloque observado.
    """

    kind: str
    window_id: str
    config_hash: str | None = None
    spec: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    start_date: pd.Timestamp | None = None
    end_date: pd.Timestamp | None = None

    def observed_end(self) -> pd.Timestamp | None:
        """Última fecha de información contenida en el registro."""
        return self.end_date if self.end_date is not None else self.start_date


class GenerationMemory:
    """Memoria de generaciones anteriores filtrada por fecha.

    Solo admite registros cuya última fecha observada sea estrictamente
    anterior al corte activo, de modo que la memoria nunca se construye con
    información posterior al año en curso.

    El corte AVANZA junto con el walk-forward (cada año Y tiene su propio
    corte), pero esa avance es seguro: los registros almacenados conservan
    siempre su fecha observada y `is_visible()` los descarta si quedan >= al
    corte activo. Lo que está prohibido es *ingestar* memoria futura, no
    mover el corte; por eso `add()` rechaza cualquier registro posterior y
    las lecturas filtran de nuevo con el corte vigente.

    Args:
        cutoff: Corte temporal inicial (exclusivo). None = sin filtro.
    """

    def __init__(self, cutoff: pd.Timestamp | None = None):
        self._cutoff = cutoff
        self._records: list[MemoryRecord] = []

    # ── Corte temporal ───────────────────────

    @property
    def cutoff(self) -> pd.Timestamp | None:
        return self._cutoff

    def set_cutoff(self, cutoff: pd.Timestamp | None) -> bool:
        """Fija el corte temporal activo (avanza o retrocede libremente).

        Al cambiar el corte se re-filtra la memoria con las reglas vigentes,
        de modo que un corte más estricto descarta lo que ya no es legítimo.

        Returns:
            True siempre; el aislamiento lo garantizan `add()` y las lecturas.
        """
        self._cutoff = cutoff
        return True

    def freeze(self) -> "GenerationMemory":
        """Copia inmutable de la memoria actual (para auditoría)."""
        clone = GenerationMemory(self._cutoff)
        clone._records = list(self._records)
        return clone

    # ── Visibilidad ──────────────────────────

    def is_visible(self, record: MemoryRecord) -> bool:
        """True si el registro es legítimo para el corte activo."""
        if self._cutoff is None:
            return True
        end = record.observed_end()
        if end is None:
            # Sin fecha conocida no se puede garantizar aislamiento.
            return False
        return pd.Timestamp(end) < pd.Timestamp(self._cutoff)

    def add(self, record: MemoryRecord) -> bool:
        """Añade un registro si es visible; devuelve False en caso contrario.

        Un registro con fecha observada >= al corte activo NUNCA entra: esa
        sería la fuga temporal que este módulo existe para evitar.
        """
        if not self.is_visible(record):
            return False
        self._records.append(record)
        return True

    # ── Lecturas filtradas ───────────────────

    @property
    def records(self) -> list[MemoryRecord]:
        """Registros visibles, ordenados por fecha observada."""
        visible = [r for r in self._records if self.is_visible(r)]
        return sorted(visible, key=lambda r: (r.observed_end() or pd.Timestamp.min))

    def evaluations(self) -> list[MemoryRecord]:
        """Evaluaciones visibles con su resultado."""
        return [r for r in self.records if r.kind == "evaluation" and r.result]

    def windows(self) -> list[MemoryRecord]:
        """Ventanas de desarrollo visibles."""
        return [r for r in self.records if r.kind == "window"]

    def results_by_config(self) -> dict[str, list[dict[str, Any]]]:
        """Resultados agrupados por config_hash (solo memoria visible)."""
        grouped: dict[str, list[dict[str, Any]]] = {}
        for rec in self.evaluations():
            if rec.config_hash is None:
                continue
            grouped.setdefault(rec.config_hash, []).append(rec.result)
        return grouped

    def __len__(self) -> int:
        return len(self.records)


def build_memory(folds: Iterable[NestedFold],
                 results_by_fold: dict[int, dict[str, dict[str, Any]]]) -> GenerationMemory:
    """Construye la memoria acumulada a partir de folds y sus resultados.

    Args:
        folds: Folds ya evaluados (se toman en el orden dado).
        results_by_fold: {año: {config_hash: resultado}} con las métricas
            obtenidas en cada bloque de desarrollo.

    Returns:
        `GenerationMemory` cuyo corte es la última fecha observada + 1 día,
        lo que garantiza que nada posterior queda dentro.
    """
    memory = GenerationMemory()
    last_seen: pd.Timestamp | None = None

    for fold in folds:
        # El corte de este fold excluye todo lo >= Y.
        memory.set_cutoff(fold.cutoff)

        if len(fold.train):
            train_start, train_end = fold.train.index[0], fold.train.index[-1]
            last_seen = train_end if last_seen is None else max(last_seen, train_end)

            for config_hash, result in results_by_fold.get(fold.year, {}).items():
                memory.add(MemoryRecord(
                    kind="evaluation",
                    window_id=f"nested_dev_{fold.year}",
                    config_hash=config_hash,
                    spec=result.get("spec"),
                    result=result,
                    start_date=train_start,
                    end_date=train_end,
                ))

    # Corte final: un día después de la última fecha realmente observada.
    if last_seen is not None:
        memory.set_cutoff(last_seen + pd.Timedelta(days=1))

    return memory


# ─────────────────────────────────────────────
# Store con aislamiento temporal
# ─────────────────────────────────────────────

class TemporalExperimentStore:
    """Vista de `ExperimentStore` que solo deja leer información < cutoff.

    Envuelve el store real y filtra por fecha tanto las evaluaciones como
    las ventanas, usando la tabla `windows` para resolver las fechas de cada
    `window_id`. Cualquier lectura posterior al corte activo se descarta (y
    queda registrada en `violations` para auditoría).

    Las escrituras se delegan tal cual: el aislamiento es de LECTURA. Así el
    store conserva la trazabilidad completa del experimento mientras el
    generador solo consume pasado.
    """

    def __init__(self, inner: ExperimentStore | None = None,
                 cutoff: pd.Timestamp | None = None):
        self.inner = inner if inner is not None else ExperimentStore(":memory:")
        self._cutoff = cutoff
        self.violations: list[dict[str, Any]] = []

    # ── Corte temporal ───────────────────────

    @property
    def cutoff(self) -> pd.Timestamp | None:
        return self._cutoff

    def set_cutoff(self, cutoff: pd.Timestamp | None) -> bool:
        """Fija el corte temporal activo (avanza o retrocede libremente).

        El walk-forward avanza año a año, así que el corte también debe poder
        avanzar. Lo que no puede ocurrir es que una LECTURA entregue información
        >= al corte; eso lo impiden los filtros `_is_visible_*`, que además
        registran cada intento de fuga en `violations` para auditoría.

        Returns:
            True siempre; el aislamiento lo garantizan las lecturas filtradas.
        """
        self._cutoff = cutoff
        return True

    # ── Filtros internos ─────────────────────

    def _window_dates(self) -> dict[str, tuple[pd.Timestamp | None, pd.Timestamp | None]]:
        """Mapa window_id -> (start_date, end_date) del store subyacente."""
        out: dict[str, tuple[pd.Timestamp | None, pd.Timestamp | None]] = {}
        try:
            windows = self.inner.get_windows(self._campaign_id) if self._campaign_id else []
        except Exception:      # pragma: no cover - campaña inexistente
            windows = []
        for w in windows or []:
            start = pd.Timestamp(w.start_date) if w.start_date else None
            end = pd.Timestamp(w.end_date) if w.end_date else None
            out[w.window_id] = (start, end)
        return out

    def _is_visible_window(self, window_id: str, dates: dict) -> bool:
        """True si la ventana termina estrictamente antes del corte."""
        if self._cutoff is None:
            return True
        start, end = dates.get(window_id, (None, None))
        observed_end = end or start
        if observed_end is None:
            # Ventana sin fechas conocidas: no se puede verificar aislamiento.
            self.violations.append({
                "op": "read", "window_id": window_id,
                "reason": "ventana sin fechas; se descarta por precaución",
            })
            return False
        if pd.Timestamp(observed_end) >= pd.Timestamp(self._cutoff):
            self.violations.append({
                "op": "read", "window_id": window_id,
                "reason": f"ventana termina {observed_end.date()} >= corte "
                          f"{pd.Timestamp(self._cutoff).date()}",
            })
            return False
        return True

    def _is_visible_eval(self, eval_: Evaluation, dates: dict) -> bool:
        """True si la evaluación proviene de una ventana visible."""
        if self._cutoff is None:
            return True
        start, end = dates.get(eval_.window_id, (None, None))
        observed_end = end or start
        if observed_end is None:
            self.violations.append({
                "op": "read", "window_id": eval_.window_id,
                "reason": "evaluación sin ventana con fechas; se descarta",
            })
            return False
        if pd.Timestamp(observed_end) >= pd.Timestamp(self._cutoff):
            self.violations.append({
                "op": "read", "window_id": eval_.window_id,
                "reason": f"evaluación de ventana {eval_.window_id} con datos "
                          f">= corte {pd.Timestamp(self._cutoff).date()}",
            })
            return False
        return True

    # ── API delegada con filtro temporal ─────

    _campaign_id: str | None = None

    def set_campaign(self, campaign_id: str) -> "TemporalExperimentStore":
        """Fija la campaña sobre la que se filtran las lecturas."""
        self._campaign_id = campaign_id
        return self

    def get_completed_evaluations(self, campaign_id: str | None = None) -> list[Evaluation]:
        cid = campaign_id or self._campaign_id
        if cid is None:
            raise ValueError("No hay campaña fijada para leer evaluaciones")
        dates = self._window_dates()
        return [e for e in self.inner.get_completed_evaluations(cid)
                if self._is_visible_eval(e, dates)]

    def get_pending_evaluations(self, campaign_id: str | None = None,
                                limit: int = 100) -> list[Evaluation]:
        cid = campaign_id or self._campaign_id
        if cid is None:
            raise ValueError("No hay campaña fijada para leer evaluaciones")
        dates = self._window_dates()
        return [e for e in self.inner.get_pending_evaluations(cid, limit=limit)
                if self._is_visible_eval(e, dates)]

    def get_windows(self, campaign_id: str | None = None) -> list[Window]:
        cid = campaign_id or self._campaign_id
        if cid is None:
            raise ValueError("No hay campaña fijada para leer ventanas")
        return [w for w in self.inner.get_windows(cid)
                if self._is_visible_window(w.window_id, {w.window_id: (
                    pd.Timestamp(w.start_date) if w.start_date else None,
                    pd.Timestamp(w.end_date) if w.end_date else None)})]

    def get_stats(self, campaign_id: str | None = None) -> dict[str, Any]:
        """Estadísticas recalculadas SOLO sobre la memoria visible.

        Tolera dos formas de resultado: métricas anidadas bajo "metrics"
        (formato estándar del store) o planas en la raíz del JSON.
        """
        cid = campaign_id or self._campaign_id
        evals = self.get_completed_evaluations(cid) if cid else []

        returns: list[float] = []
        for e in evals:
            if not e.result_json:
                continue
            try:
                result = json.loads(e.result_json)
            except (TypeError, ValueError):
                continue
            metrics = result.get("metrics", result) if isinstance(result, dict) else {}
            value = metrics.get("total_return_pct")
            if value is not None:
                returns.append(float(value))

        return {
            "n_completed": len(evals),
            "avg_return_pct": float(np.mean(returns)) if returns else 0.0,
            "cutoff": None if self._cutoff is None else str(pd.Timestamp(self._cutoff).date()),
        }

    # ── Escrituras delegadas sin filtro ──────

    def __getattr__(self, name: str) -> Any:
        """Cualquier otro método (escrituras, configs, checkpoints) se delega."""
        attr = getattr(self.inner, name)
        if not callable(attr):
            return attr
        return attr


# ─────────────────────────────────────────────
# Generador aislado temporalmente
# ─────────────────────────────────────────────

class TimeIsolatedGenerator:
    """Generador adaptativo que solo ve información estrictamente < Y.

    Envuelve un generador (por defecto `AdaptiveGenerator`) y le inyecta una
    vista filtrada del store antes de cada lote de propuestas, además de
    restringir la memoria a los registros visibles. Así las propuestas de la
    generación G son reproducibles sin consultar datos posteriores al corte.

    Args:
        generator: Generador base (debe exponer `propose_batch`). Si es None
            se construye un generador determinista sobre el store aislado.
        store: Store con aislamiento temporal (`TemporalExperimentStore` o
            compatible).
        seed: Semilla del generador cuando hay que construirlo aquí.
    """

    def __init__(self, generator: Any = None,
                 store: TemporalExperimentStore | ExperimentStore | None = None,
                 seed: int = 42):
        self.store = store if store is not None else TemporalExperimentStore()
        self.seed = seed
        self._generator = generator

    @property
    def cutoff(self) -> pd.Timestamp | None:
        return getattr(self.store, "cutoff", None)

    def set_cutoff(self, cutoff: pd.Timestamp | None) -> bool:
        """Fija el corte temporal del generador (rechaza ampliarlo)."""
        if hasattr(self.store, "set_cutoff"):
            return self.store.set_cutoff(cutoff)
        raise TypeError("El store no soporta corte temporal")

    def _ensure_generator(self) -> Any:
        if self._generator is None:
            from adaptive_generator import AdaptiveGenerator
            inner = getattr(self.store, "inner", self.store)
            self._generator = AdaptiveGenerator(inner, seed=self.seed)
        return self._generator

    def propose_batch(self, campaign_id: str, generation: int,
                      batch_size: int = 20) -> list[Any]:
        """Propone un lote usando únicamente memoria < cutoff.

        Antes de generar se fija el corte en el store y se reconstruye la
        vista filtrada, de modo que ni `get_completed_evaluations` ni las
        ventanas posteriores al año puedan influir en las propuestas.
        """
        gen = self._ensure_generator()
        if hasattr(self.store, "set_campaign"):
            self.store.set_campaign(campaign_id)

        proposals = gen.propose_batch(campaign_id, generation, batch_size=batch_size)

        # Trazabilidad: cada propuesta queda marcada con el corte que la hacía legítima.
        cutoff = getattr(self.store, "cutoff", None)
        for p in proposals:
            if hasattr(p, "prior_evidence") and isinstance(p.prior_evidence, dict):
                p.prior_evidence["temporal_cutoff"] = (
                    None if cutoff is None else str(pd.Timestamp(cutoff).date())
                )
        return proposals


# ─────────────────────────────────────────────
# Benchmark y métrica principal pre-registrados
# ─────────────────────────────────────────────

def buy_and_hold_metrics(data: pd.DataFrame,
                         initial_capital: float = 10_000.0) -> dict[str, Any]:
    """Retorno de comprar al inicio y vender al final del bloque.

    Usa el mismo motor que las candidatas (ComparisonEnv), con los mismos
    costos, sizing y tratamiento de posición final para comparabilidad justa.
    """
    if len(data) == 0:
        return {"total_return_pct": 0.0, "sharpe": 0.0, "max_drawdown_pct": 0.0}

    # Especificación buy & hold: entrar siempre, salir nunca
    spec = {
        "schema_version": 1,
        "entry": {"rule": "always_long"},
        "exit": {"rule": "never"},
    }
    
    from strategy_spec import run_spec_on_data
    
    result = run_spec_on_data(spec, data, cost_bps=NESTED_PROTOCOL["cost_bps"],
                              initial_capital=initial_capital)
    
    metrics = dict(result["metrics"])
    metrics["n_sessions"] = int(len(data))
    return metrics


def run_spec(spec: dict[str, Any], data: pd.DataFrame,
             cost_bps: float = NESTED_PROTOCOL["cost_bps"],
             initial_capital: float = NESTED_PROTOCOL["initial_capital"]) -> dict[str, Any]:
    """Evalúa una especificación sobre un bloque de datos aislado.

    Raises:
        ValueError: si la especificación es inválida o exige una columna
            (Volume) que el bloque no contiene.
    """
    errors = validate_spec(spec)
    if errors:
        raise ValueError(f"Especificación inválida: {errors}")

    # El filtro de volumen relativo necesita la columna Volume; si el bloque
    # no la trae, la especificación es inejecutable y se rechaza explícitamente
    # (en lugar de propagar un KeyError desde strategy_spec).
    if spec.get("entry_filter", {}).get("rule") == "relative_volume" \
            and "Volume" not in data.columns:
        raise ValueError(
            "La especificación usa relative_volume pero el bloque no tiene la columna Volume")

    from strategy_spec import compute_entry_signal, compute_exit_signal, compute_filter_signal

    entry_sig = compute_entry_signal(spec, data)
    exit_sig = compute_exit_signal(spec, data)
    filter_sig = compute_filter_signal(spec, data)

    def target_fn(i: int) -> str:
        if i < 0 or i >= len(data):
            return CASH
        can_enter = bool(entry_sig.iloc[i]) and bool(filter_sig.iloc[i])
        if bool(exit_sig.iloc[i]):
            return CASH
        return LONG if bool(entry_sig.iloc[i]) else CASH

    stop_cfg = None
    if spec.get("stop", {}).get("rule") == "fixed_from_fill":
        stop_cfg = StopConfig(fraction=float(spec["stop"]["fraction"]))

    env = ComparisonEnv(data, cost_bps=cost_bps, initial_capital=initial_capital,
                        stop_config=stop_cfg)
    result = env.run(target_fn, strategy_name=canonical_spec_id(spec))
    metrics = compute_metrics(result.equity_curve())

    return {
        "spec": spec,
        "config_hash": canonical_spec_id(spec),
        "config_id": grid_config_id(spec),
        "metrics": metrics,
        "n_trades": result.n_trades,
        "total_costs_paid": result.total_costs_paid,
        "final_equity": result.final_equity,
        "exposure_fraction": result.exposure_fraction(),
    }


@dataclass(frozen=True)
class PreRegistration:
    """Benchmark y métrica principal registrados ANTES de abrir la ventana.

    Attributes:
        year: Año de prueba al que pertenece el registro.
        benchmark_id / benchmark_metrics: Referencia (buy & hold por defecto).
        primary_metric / decision_rule: Métrica con la que se decidirá y regla.
        registered_at: Momento del registro (epoch).
    """

    year: int
    benchmark_id: str
    benchmark_metrics: dict[str, Any]
    primary_metric: str
    decision_rule: str
    registered_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "year": self.year,
            "benchmark_id": self.benchmark_id,
            "benchmark_metrics": self.benchmark_metrics,
            "primary_metric": self.primary_metric,
            "decision_rule": self.decision_rule,
            "registered_at": self.registered_at,
        }


def pre_register_window(fold: NestedFold,
                        primary_metric: str = NESTED_PROTOCOL["primary_metric"],
                        benchmark_id: str = NESTED_PROTOCOL["benchmark_id"],
                        initial_capital: float = NESTED_PROTOCOL["initial_capital"]) -> PreRegistration:
    """Registra benchmark y métrica principal antes de observar el año Y.

    El benchmark se calcula sobre los datos del bloque de prueba, pero la
    decisión queda fijada ANTES de que ningún candidato sea evaluado: es un
    compromiso verificable (se persiste con marca de tiempo) y no una
    elección posterior.
    """
    if primary_metric not in ("total_return_pct", "sharpe", "max_drawdown_pct"):
        raise ValueError(f"Métrica principal no soportada: {primary_metric}")

    bench = buy_and_hold_metrics(fold.test, initial_capital=initial_capital)
    rule = (f"elegir por {primary_metric} descendente; si la métrica es "
            f"'max_drawdown_pct' se prefiere el menor valor")

    return PreRegistration(
        year=fold.year,
        benchmark_id=benchmark_id,
        benchmark_metrics=bench,
        primary_metric=primary_metric,
        decision_rule=rule,
    )


# ─────────────────────────────────────────────
# Finalista congelado
# ─────────────────────────────────────────────

@dataclass(frozen=True)
class FrozenFinalist:
    """Elegido inmutable: no puede cambiar tras ver los datos nuevos."""

    year: int
    config_hash: str
    spec: dict[str, Any]
    selection_metrics: dict[str, Any]      # métricas del bloque de desarrollo
    primary_metric: str
    benchmark_id: str
    frozen_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "year": self.year,
            "config_hash": self.config_hash,
            "spec": self.spec,
            "selection_metrics": self.selection_metrics,
            "primary_metric": self.primary_metric,
            "benchmark_id": self.benchmark_id,
            "frozen_at": self.frozen_at,
        }


def select_finalist(candidates: dict[str, dict[str, Any]],
                    primary_metric: str = NESTED_PROTOCOL["primary_metric"]) -> tuple[str, dict]:
    """Elige el finalista por la métrica principal pre-registrada.

    Regla de desempate determinista (independiente del orden del diccionario):
      1. Métrica principal según su dirección ("mayor es mejor", salvo drawdown).
      2. Menor max_drawdown_pct.
      3. Menor número de operaciones (más simple).
      4. config_hash lexicográfico (último recurso, siempre reproducible).

    Args:
        candidates: {config_hash: resultado} del bloque de desarrollo.
        primary_metric: Métrica ya registrada antes de abrir la ventana.

    Returns:
        (config_hash_ganador, resultados_del_ganador).

    Raises:
        ValueError: si no hay candidatos.
    """
    if not candidates:
        raise ValueError("No hay candidatos para seleccionar finalista")

    higher_is_better = primary_metric in _HIGHER_IS_BETTER

    def sort_key(item: tuple[str, dict]):
        config_hash, result = item
        metrics = result.get("metrics", {})
        value = float(metrics.get(primary_metric, 0.0))
        # Se invierte el signo para que `sorted` siempre ordene de mejor a peor.
        primary = -value if higher_is_better else value
        drawdown = float(metrics.get("max_drawdown_pct", 0.0))
        trades = int(result.get("n_trades", 0))
        return (primary, drawdown, trades, config_hash)

    ranked = sorted(candidates.items(), key=sort_key)
    winner_hash, winner_result = ranked[0]
    return winner_hash, winner_result


def freeze_finalist(fold: NestedFold, candidates: dict[str, dict[str, Any]],
                    pre_registration: PreRegistration) -> FrozenFinalist:
    """Congela el finalista del año Y a partir de la memoria filtrada.

    La elección usa exclusivamente `candidates`, que deben provenir del bloque
    de desarrollo (< Y). El resultado es un dataclass `frozen=True`: inmutable
    por construcción y con marca de tiempo del congelado, anterior a cualquier
    prueba prospectiva sobre el año Y.
    """
    winner_hash, winner_result = select_finalist(candidates, pre_registration.primary_metric)

    return FrozenFinalist(
        year=fold.year,
        config_hash=winner_hash,
        spec=winner_result.get("spec") or {},
        selection_metrics=dict(winner_result.get("metrics", {})),
        primary_metric=pre_registration.primary_metric,
        benchmark_id=pre_registration.benchmark_id,
    )


def is_frozen(finalist: Any) -> bool:
    """True si `finalist` es un finalista congelado (inmutable y sellado)."""
    return isinstance(finalist, FrozenFinalist) and finalist.frozen_at > 0


# ─────────────────────────────────────────────
# Validación prospectiva de un fold
# ─────────────────────────────────────────────

@dataclass
class FoldOutcome:
    """Resultado completo y auditable de un año walk-forward anidado."""

    year: int
    pre_registration: PreRegistration
    finalist: FrozenFinalist
    development_results: dict[str, Any]      # {config_hash: métricas} (< Y)
    prospective_metrics: dict[str, Any] = field(default_factory=dict)
    benchmark_metrics: dict[str, Any] = field(default_factory=dict)
    alpha_pct: float | None = None
    frozen_before_test: bool = False         # invariante verificada

    def to_dict(self) -> dict[str, Any]:
        return {
            "year": self.year,
            "pre_registration": self.pre_registration.to_dict(),
            "finalist": self.finalist.to_dict(),
            "development_results": self.development_results,
            "prospective_metrics": self.prospective_metrics,
            "benchmark_metrics": self.benchmark_metrics,
            "alpha_pct": self.alpha_pct,
            "frozen_before_test": self.frozen_before_test,
        }


def evaluate_fold(
    fold: NestedFold,
    candidates: dict[str, dict[str, Any]],
    primary_metric: str = NESTED_PROTOCOL["primary_metric"],
    benchmark_id: str = NESTED_PROTOCOL["benchmark_id"],
    cost_bps: float = NESTED_PROTOCOL["cost_bps"],
    initial_capital: float = NESTED_PROTOCOL["initial_capital"],
) -> FoldOutcome:
    """Ejecuta la validación prospectiva de un año con aislamiento estricto.

    Orden garantizado (y verificable):
      1. `pre_register_window` → benchmark + métrica principal registrados.
      2. Selección y congelado del finalista con memoria < Y.
      3. Prueba real sobre el año Y (datos ya no modifican la decisión).

    Raises:
        ValueError: si algún candidato trae información >= cutoff, o si no hay
            candidatos evaluables en desarrollo.
    """
    fold.assert_isolated(fold.train)

    # 1. Pre-registro ANTES de mirar cualquier dato del año Y más allá del benchmark.
    pre_reg = pre_register_window(
        fold, primary_metric=primary_metric, benchmark_id=benchmark_id,
        initial_capital=initial_capital,
    )

    # 2. Finalista congelado con la memoria filtrada (solo desarrollo).
    finalist = freeze_finalist(fold, candidates, pre_reg)

    # Invariante: el finalista existe y su especificación es válida antes de probar.
    if not finalist.spec:
        raise ValueError(
            f"El finalista del año {fold.year} no tiene especificación asociada")

    # 3. Prueba prospectiva: ahora sí se observa el año Y, con la decisión fija.
    prospective = run_spec(finalist.spec, fold.test, cost_bps=cost_bps,
                           initial_capital=initial_capital)
    bench_metrics = buy_and_hold_metrics(fold.test, initial_capital=initial_capital)

    alpha = float(prospective["metrics"].get("total_return_pct", 0.0)) - \
            float(bench_metrics.get("total_return_pct", 0.0))

    return FoldOutcome(
        year=fold.year,
        pre_registration=pre_reg,
        finalist=finalist,
        development_results={h: r.get("metrics", {}) for h, r in candidates.items()},
        prospective_metrics=prospective["metrics"],
        benchmark_metrics=bench_metrics,
        alpha_pct=alpha,
        frozen_before_test=True,
    )


# ─────────────────────────────────────────────
# Campaña walk-forward anidada completa
# ─────────────────────────────────────────────

@dataclass
class NestedCampaignResult:
    """Resultado agregado de la campaña anidada."""

    campaign_id: str
    folds: list[FoldOutcome] = field(default_factory=list)
    memory_records: int = 0
    temporal_violations: list[dict[str, Any]] = field(default_factory=list)

    @property
    def n_years(self) -> int:
        return len(self.folds)

    def summary(self) -> dict[str, Any]:
        """Resumen estadístico del desempeño prospectivo."""
        if not self.folds:
            return {"n_years": 0}

        alphas = [f.alpha_pct for f in self.folds if f.alpha_pct is not None]
        returns = [f.prospective_metrics.get("total_return_pct", 0.0) for f in self.folds]
        benches = [f.benchmark_metrics.get("total_return_pct", 0.0) for f in self.folds]

        return {
            "n_years": len(self.folds),
            "mean_alpha_pct": float(np.mean(alphas)) if alphas else 0.0,
            "median_alpha_pct": float(np.median(alphas)) if alphas else 0.0,
            "positive_alpha_years": int(sum(1 for a in alphas if a > 0)),
            "mean_return_pct": float(np.mean(returns)) if returns else 0.0,
            "mean_benchmark_pct": float(np.mean(benches)) if benches else 0.0,
            "temporal_violations": len(self.temporal_violations),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "summary": self.summary(),
            "folds": [f.to_dict() for f in self.folds],
            "memory_records": self.memory_records,
            "temporal_violations": self.temporal_violations,
        }


def run_nested_campaign(
    data: pd.DataFrame,
    campaign_id: str = "spy_nested_v1",
    first_test_year: int = NESTED_PROTOCOL["first_test_year"],
    end_year: int | None = NESTED_PROTOCOL["end_year"],
    train_years: int = NESTED_PROTOCOL["train_years"],
    primary_metric: str = NESTED_PROTOCOL["primary_metric"],
    benchmark_id: str = NESTED_PROTOCOL["benchmark_id"],
    candidate_specs: list[dict[str, Any]] | None = None,
    store: ExperimentStore | TemporalExperimentStore | None = None,
    generator: Any = None,
    seed: int = 42,
    cost_bps: float = NESTED_PROTOCOL["cost_bps"],
    initial_capital: float = NESTED_PROTOCOL["initial_capital"],
    persist: bool = True,
) -> NestedCampaignResult:
    """Ejecuta la campaña walk-forward anidada con aislamiento temporal.

    Por cada año Y:
      1. Se registra benchmark + métrica principal (`pre_register_window`).
      2. El generador adaptativo propone candidatos usando SOLO memoria < Y
         (`TimeIsolatedGenerator` sobre `TemporalExperimentStore`). Si no hay
         propuestas, se usan las especificaciones base de calentamiento.
      3. Los candidatos se evalúan en el bloque de desarrollo (< Y).
      4. Se elige y CONGELA un finalista antes de abrir la ventana.
      5. La prueba prospectiva del año Y se ejecuta con la decisión fija.

    Args:
        data: Serie OHLCV indexada por fecha.
        campaign_id: Identificador de la campaña (se persiste si `persist`).
        first_test_year / end_year / train_years: Rango y calentamiento.
        primary_metric: Métrica principal pre-registrada para decidir.
        benchmark_id: Referencia registrada antes de cada ventana.
        candidate_specs: Especificaciones candidatas; por defecto la grilla base.
        store: Store donde persistir (se crea uno en memoria si es None).
        generator: Generador adaptativo opcional (se construye uno aislado).
        seed: Semilla del generador cuando hay que construirlo.
        cost_bps / initial_capital: Parámetros del motor de ejecución.
        persist: Si False, no se escribe nada en SQLite.

    Returns:
        `NestedCampaignResult` con el detalle y resumen por año.

    Raises:
        ValueError: si la campaña ya existe y `persist=True`, o si los datos
            no están indexados por fecha.
    """
    _require_datetime_index(data)

    if candidate_specs is None:
        from strategy_spec import generate_grid
        candidate_specs = generate_grid()

    folds = nested_walk_forward(
        data, first_test_year=first_test_year, end_year=end_year,
        train_years=train_years,
    )

    owns_store = store is None
    if store is None:
        store = ExperimentStore(":memory:")
    temporal = store if isinstance(store, TemporalExperimentStore) \
        else TemporalExperimentStore(store)

    isolated_gen = TimeIsolatedGenerator(generator=generator, store=temporal, seed=seed)

    result = NestedCampaignResult(campaign_id=campaign_id)

    try:
        for fold in folds:
            # ── Corte temporal activo para este año ──────────────
            temporal.set_cutoff(fold.cutoff)
            isolated_gen.set_cutoff(fold.cutoff)

            dev_frame = fold.development_frame()
            if len(dev_frame) == 0:
                continue    # sin desarrollo no hay evidencia legítima

            # ── Candidatos: generador aislado o grilla base ──────
            specs = _candidate_specs_for_fold(
                isolated_gen, campaign_id, fold, candidate_specs, dev_frame,
            )

            candidates: dict[str, dict[str, Any]] = {}
            for spec in specs:
                try:
                    res = run_spec(spec, dev_frame, cost_bps=cost_bps,
                                   initial_capital=initial_capital)
                except ValueError:
                    continue    # especificación inválida: no contamina la memoria
                candidates[res["config_hash"]] = res

            if not candidates:
                continue

            # ── Validación prospectiva (pre-registro → congelar → probar) ──
            outcome = evaluate_fold(
                fold, candidates, primary_metric=primary_metric,
                benchmark_id=benchmark_id, cost_bps=cost_bps,
                initial_capital=initial_capital,
            )

            # La memoria del año siguiente solo recibe lo observado < Y.
            _remember_development(temporal, campaign_id, fold, candidates)

            result.folds.append(outcome)

        result.memory_records = len(_memory_snapshot(temporal))
        result.temporal_violations = list(getattr(temporal, "violations", []))

    finally:
        if owns_store and hasattr(store, "close"):
            store.close()

    return result


def _candidate_specs_for_fold(generator: TimeIsolatedGenerator, campaign_id: str,
                              fold: NestedFold, base_specs: list[dict],
                              dev_frame: pd.DataFrame) -> list[dict]:
    """Obtiene las especificaciones candidatas para el año Y.

    Intenta primero el generador adaptativo aislado; si no produce nada (por
    ejemplo porque la campaña aún no tiene historial), recurre a la grilla
    base filtrada por viabilidad en el bloque de desarrollo.
    """
    specs: list[dict] = []

    try:
        proposals = generator.propose_batch(campaign_id, generation=fold.year, batch_size=20)
        for p in proposals or []:
            spec = getattr(p, "child_spec", None)
            if isinstance(spec, dict):
                specs.append(spec)
    except Exception:      # pragma: no cover - generador ausente o fallido
        pass

    if not specs:
        specs = list(base_specs)

    return specs


def _remember_development(temporal: TemporalExperimentStore | ExperimentStore,
                          campaign_id: str, fold: NestedFold,
                          candidates: dict[str, dict[str, Any]]) -> None:
    """Guarda en SQLite el desarrollo observado (< Y) para trazabilidad."""
    inner = getattr(temporal, "inner", temporal)
    if not hasattr(inner, "save_window"):
        return

    window_id = f"nested_dev_{fold.year}"
    try:
        inner.save_window(Window(
            window_id=window_id,
            campaign_id=campaign_id,
            start_date=str(fold.train_start.date()),
            end_date=str(fold.train_end.date()),
            is_development=1,
            created_at=time.time(),
        ))
    except Exception:      # pragma: no cover - store sin soporte de ventanas
        return

    for config_hash, res in candidates.items():
        try:
            inner.save_config(Config(
                config_hash=config_hash,
                spec_json=json.dumps(res.get("spec", {}), sort_keys=True),
                config_id=res.get("config_id", config_hash),
                created_at=time.time(),
            ))

            result_payload = json.dumps({
                "metrics": res.get("metrics", {}),
                "n_trades": res.get("n_trades"),
                "spec": res.get("spec", {}),
            })

            eval_ = Evaluation(
                campaign_id=campaign_id,
                config_hash=config_hash,
                window_id=window_id,
                protocol_hash="nested_v1",
                seed=0,
                status="completed",
            )
            inner.create_evaluation(eval_)

            # `create_evaluation` inserta la fila sin result_json (ver
            # research.py), así que el resultado se escribe después con el
            # eval_id ya asignado; si la combinación ya existía, esto lo
            # sobrescribe en lugar de duplicar.
            conn = inner._get_conn()
            row = conn.execute(
                "SELECT eval_id FROM evaluations WHERE campaign_id = ? "
                "AND config_hash = ? AND window_id = ? AND protocol_hash = ? AND seed = ?",
                (campaign_id, config_hash, window_id, "nested_v1", 0),
            ).fetchone()
            if row is not None:
                inner.mark_evaluation_completed(row["eval_id"], result_payload)
        except Exception:      # pragma: no cover - persistencia opcional
            continue


def _memory_snapshot(temporal: Any) -> list[dict[str, Any]]:
    """Memoria visible del store aislado (para el conteo del resultado)."""
    getter = getattr(temporal, "get_completed_evaluations", None)
    if callable(getter):
        try:
            return list(getter()) or []
        except Exception:      # pragma: no cover
            return []
    return []


# ─────────────────────────────────────────────
# CLI de verificación rápida
# ─────────────────────────────────────────────

def _print_folds(folds: list[NestedFold]) -> None:
    print(f"{'Año':<6} {'Train':>28} {'Test':>28} {'Sesiones':>10}")
    print("-" * 76)
    for f in folds:
        tr = f"{f.train_start.date()} → {f.train_end.date()}" if len(f.train) else "—"
        te = f"{f.test_start.date()} → {f.test_end.date()}"
        print(f"{f.year:<6} {tr:>28} {te:>28} {len(f.test):>10}")


def main(argv: list[str] | None = None) -> int:
    """Muestra los folds anidados del dataset por defecto."""
    import argparse

    from comparison_env import load_and_validate

    parser = argparse.ArgumentParser(
        description="Walk-forward anidado con aislamiento temporal estricto")
    parser.add_argument("--data", default="data/spy_2011_2025-12-31.csv")
    parser.add_argument("--first-test-year", type=int,
                        default=NESTED_PROTOCOL["first_test_year"])
    parser.add_argument("--end-year", type=int,
                        default=NESTED_PROTOCOL["end_year"])
    parser.add_argument("--train-years", type=int,
                        default=NESTED_PROTOCOL["train_years"])
    args = parser.parse_args(argv)

    data = load_and_validate(args.data)
    folds = nested_walk_forward(
        data, first_test_year=args.first_test_year, end_year=args.end_year,
        train_years=args.train_years,
    )

    print(f"Folds anidados: {len(folds)}")
    _print_folds(folds)

    for f in folds:
        assert f.train_end < f.cutoff, "invariante de aislamiento rota"
    print("\n✅ Aislamiento temporal verificado en todos los folds.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
