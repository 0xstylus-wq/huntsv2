"""
Tests para el Walk-Forward Anidado (Fase 3) con aislamiento temporal estricto.

Cubren los criterios de aceptación:

1. Para año Y, el generador solo accede a datos < Y (verificado en tests).
2. La memoria de generaciones anteriores está filtrada por fecha.
3. No se reutiliza memoria construida con fechas posteriores al corte.
4. El finalista se congela antes de observar los datos nuevos.
5. Alterar el año externo no cambia las propuestas previas (reproducibilidad).

Además verifican:
- Pre-registro de benchmark y métrica principal ANTES de abrir la ventana.
- Que `nested_walk_forward()` produce folds sin fuga temporal.
- Que el store aislado rechaza lecturas posteriores al corte.

Ejecutar: python -m pytest tests/test_walk_forward_nested.py -v
      o:  python -m unittest tests.test_walk_forward_nested -v
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from comparison_env import load_and_validate  # noqa: E402
from experiment_store import (  # noqa: E402
    Campaign, Config, Evaluation, ExperimentStore, Window,
)
from walk_forward_nested import (  # noqa: E402
    FrozenFinalist, GenerationMemory, MemoryRecord, NestedFold,
    TemporalExperimentStore, TimeIsolatedGenerator,
    buy_and_hold_metrics, build_memory, evaluate_fold, freeze_finalist,
    nested_walk_forward, pre_register_window, run_nested_campaign, run_spec,
    select_finalist,
)


# ─────────────────────────────────────────────
# Fixtures: datos sintéticos deterministas
# ─────────────────────────────────────────────

def make_ohlcv(start: str = "2015-01-01", end: str = "2025-12-31",
               seed: int = 7) -> pd.DataFrame:
    """Serie OHLCV sintética con tendencia y ruido reproducibles."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, end)
    n = len(idx)

    # Tendencia alcista suave + ciclo anual + ruido gaussiano.
    t = np.arange(n, dtype=float)
    trend = 100.0 * (1 + 0.05 * t / n)
    seasonal = 3.0 * np.sin(2 * np.pi * t / 252.0)
    noise = rng.normal(0.0, 0.8, size=n)
    close = trend + seasonal + noise

    open_ = close * (1 + rng.normal(0, 0.002, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    volume = rng.integers(500_000, 2_000_000, size=n).astype(float)

    return pd.DataFrame({
        "Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume,
    }, index=idx)


def base_spec(ma: str = "sma", period: int = 50, stop: float | None = 0.02) -> dict:
    """Especificación mínima válida para pruebas."""
    spec = {
        "schema_version": 1,
        "entry": {"rule": "close_above_ma", "ma": ma, "period": period},
        "exit": {"rule": "close_below_or_equal_ma"},
    }
    if stop is not None:
        spec["stop"] = {"rule": "fixed_from_fill", "fraction": stop}
    return spec


def make_campaign(store: ExperimentStore, campaign_id: str) -> None:
    """Crea una campaña mínima con su ventana de referencia."""
    store.create_campaign(Campaign(
        campaign_id=campaign_id, name="Nested Test", created_at=time.time(),
        protocol_hash="nested_test", data_hash="data", code_version="v1",
        status="active",
    ))


def add_window_eval(store: ExperimentStore, campaign_id: str, window_id: str,
                    start: str, end: str, config_hash: str, ret_pct: float) -> None:
    """Registra una ventana y una evaluación completada con su retorno.

    `create_evaluation` no persiste result_json (quirk conocido del store), así
    que se escribe el resultado con `mark_evaluation_completed` tras obtener el
    eval_id asignado, igual que hace research.py.
    """
    store.save_window(Window(
        window_id=window_id, campaign_id=campaign_id,
        start_date=start, end_date=end, is_development=1, created_at=time.time(),
    ))
    store.save_config(Config(
        config_hash=config_hash, spec_json=json.dumps(base_spec()),
        config_id=f"cfg_{config_hash}", created_at=time.time(),
    ))
    eval_ = Evaluation(
        campaign_id=campaign_id, config_hash=config_hash, window_id=window_id,
        protocol_hash="nested_test", seed=0, status="completed",
    )
    store.create_evaluation(eval_)

    conn = store._get_conn()
    row = conn.execute(
        "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ? "
        "AND window_id = ? AND protocol_hash = ? AND seed = ?",
        (campaign_id, config_hash, window_id, "nested_test", 0),
    ).fetchone()
    if row is not None:
        store.mark_evaluation_completed(
            row["eval_id"], json.dumps({"metrics": {"total_return_pct": ret_pct}}))


# ─────────────────────────────────────────────
# 1. Folds con aislamiento temporal estricto
# ─────────────────────────────────────────────

class TestNestedWalkForwardFolds(unittest.TestCase):
    """Criterio: para año Y, el generador solo accede a datos < Y."""

    def setUp(self):
        self.data = make_ohlcv("2015-01-01", "2025-12-31")

    def test_folds_cover_expected_years(self):
        folds = nested_walk_forward(self.data, first_test_year=2019, end_year=2025)
        years = [f.year for f in folds]
        self.assertEqual(years, list(range(2019, 2026)))

    def test_train_is_strictly_before_test_year(self):
        """Ninguna fecha de train puede ser >= al 1/01 del año Y."""
        for fold in nested_walk_forward(self.data, first_test_year=2019, end_year=2025):
            self.assertLess(fold.train_end, fold.cutoff,
                            f"train_end {fold.train_end} >= cutoff {fold.cutoff}")
            self.assertTrue((fold.train.index < fold.cutoff).all(),
                            f"Fold {fold.year}: hay sesiones de train >= cutoff")

    def test_test_is_exactly_the_test_year(self):
        for fold in nested_walk_forward(self.data, first_test_year=2019, end_year=2025):
            self.assertEqual(fold.test_start.year, fold.year)
            self.assertTrue((fold.test.index >= pd.Timestamp(fold.year, 1, 1)).all())
            self.assertTrue((fold.test.index < pd.Timestamp(fold.year + 1, 1, 1)).all())

    def test_no_overlap_between_train_and_test(self):
        """Train y test nunca comparten sesión (sin solapamiento temporal)."""
        for fold in nested_walk_forward(self.data, first_test_year=2019, end_year=2025):
            overlap = fold.train.index.intersection(fold.test.index)
            self.assertEqual(len(overlap), 0,
                             f"Fold {fold.year}: train y test se solapan")

    def test_train_years_window_respected(self):
        """Con train_years=N el bloque de desarrollo dura <= N años."""
        folds = nested_walk_forward(self.data, first_test_year=2021, end_year=2023,
                                    train_years=3)
        for fold in folds:
            # El desarrollo empieza en Y-N y termina antes del 1/01 de Y.
            self.assertEqual(fold.train_start.year, fold.year - 3)
            self.assertLess(fold.train_end, pd.Timestamp(fold.year, 1, 1))

    def test_train_years_zero_uses_full_history(self):
        """train_years=0 deja todo el historial previo al año Y."""
        folds = nested_walk_forward(self.data, first_test_year=2020, end_year=2020,
                                    train_years=0)
        self.assertEqual(len(folds), 1)
        fold = folds[0]
        expected_start = self.data.index[0]
        self.assertEqual(fold.train_start, expected_start)

    def test_assert_isolated_rejects_future_data(self):
        """`assert_isolated` detecta fuga temporal y lanza ValueError."""
        fold = nested_walk_forward(self.data, first_test_year=2020, end_year=2020)[0]
        leaky = self.data.loc["2020-06-01":"2020-06-30"]   # dentro del año de prueba
        with self.assertRaises(ValueError):
            fold.assert_isolated(leaky)

    def test_empty_data_returns_no_folds(self):
        empty = pd.DataFrame(columns=["Open", "High", "Low", "Close"])
        empty.index = pd.DatetimeIndex([])
        self.assertEqual(nested_walk_forward(empty), [])

    def test_requires_datetime_index(self):
        bad = pd.DataFrame({"a": [1, 2]})
        with self.assertRaises(ValueError):
            nested_walk_forward(bad)


# ─────────────────────────────────────────────
# 2. Memoria filtrada por fecha
# ─────────────────────────────────────────────

class TestGenerationMemory(unittest.TestCase):
    """Criterio: memoria de generaciones anteriores filtrada por fecha."""

    def setUp(self):
        self.cutoff = pd.Timestamp("2021-01-01")
        self.memory = GenerationMemory(cutoff=self.cutoff)

    def _rec(self, end: str, ret: float = 1.0) -> MemoryRecord:
        return MemoryRecord(
            kind="evaluation", window_id=f"w_{end}", config_hash=f"c{ret}",
            result={"metrics": {"total_return_pct": ret}},
            start_date=pd.Timestamp(end) - pd.Timedelta(days=365),
            end_date=pd.Timestamp(end),
        )

    def test_past_record_is_visible(self):
        rec = self._rec("2020-12-31")          # último día anterior al corte
        self.assertTrue(self.memory.add(rec))
        self.assertEqual(len(self.memory), 1)

    def test_future_record_is_rejected(self):
        """Un registro con fecha >= corte NUNCA entra en la memoria."""
        rec = self._rec("2021-06-30")          # dentro del año de prueba
        self.assertFalse(self.memory.add(rec))
        self.assertEqual(len(self.memory), 0)

    def test_boundary_record_on_cutoff_is_rejected(self):
        """El corte es exclusivo: fecha == cutoff se descarta."""
        rec = self._rec("2021-01-01")
        self.assertFalse(self.memory.add(rec))
        self.assertEqual(len(self.memory), 0)

    def test_record_without_date_is_rejected(self):
        """Sin fecha observable no se puede garantizar aislamiento."""
        rec = MemoryRecord(kind="evaluation", window_id="w", config_hash="c",
                           result={"metrics": {}})
        self.assertFalse(self.memory.add(rec))

    def test_reads_are_filtered_by_current_cutoff(self):
        """Las lecturas re-filtran con el corte vigente."""
        past = self._rec("2019-06-30")
        future = self._rec("2022-06-30")
        # Se ingesta con un corte permisivo, luego se endurece.
        loose = GenerationMemory(cutoff=pd.Timestamp("2023-01-01"))
        loose.add(past)
        loose.add(future)
        self.assertEqual(len(loose), 2)

        loose.set_cutoff(self.cutoff)          # corte estricto para 2021
        visible = loose.records
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0].config_hash, past.config_hash)

    def test_results_by_config_only_visible(self):
        """`results_by_config` solo agrupa memoria visible."""
        self.memory.add(self._rec("2019-12-31", ret=5.0))
        self.memory.add(self._rec("2020-12-31", ret=7.0))
        grouped = self.memory.results_by_config()
        total = sum(len(v) for v in grouped.values())
        self.assertEqual(total, 2)

    def test_freeze_is_independent_copy(self):
        """`freeze()` produce una copia que no muta con la original."""
        self.memory.add(self._rec("2019-12-31"))
        frozen = self.memory.freeze()
        self.memory.add(self._rec("2020-12-31"))
        self.assertEqual(len(frozen), 1)
        self.assertEqual(len(self.memory), 2)

    def test_cutoff_advances_with_walk_forward(self):
        """El corte avanza año a año sin perder el aislamiento de registros."""
        mem = GenerationMemory(pd.Timestamp("2019-01-01"))
        mem.add(self._rec("2018-12-31", ret=1.0))
        self.assertEqual(len(mem), 1)

        mem.set_cutoff(pd.Timestamp("2020-01-01"))   # avance legítimo del WF
        self.assertEqual(len(mem), 1)                 # el registro sigue visible

        mem.add(self._rec("2019-12-31", ret=2.0))    # nuevo pasado disponible
        self.assertEqual(len(mem), 2)


# ─────────────────────────────────────────────
# 3. No se reutiliza memoria de fechas posteriores
# ─────────────────────────────────────────────

class TestNoFutureMemoryReuse(unittest.TestCase):
    """Criterio: no se reutiliza memoria construida con fechas posteriores."""

    def setUp(self):
        self.data = make_ohlcv("2015-01-01", "2025-12-31")
        self.folds = nested_walk_forward(self.data, first_test_year=2019, end_year=2022)

    def test_build_memory_excludes_future_results(self):
        """`build_memory` no incluye resultados de años >= corte."""
        results_by_fold = {
            2019: {"c_a": {"metrics": {"total_return_pct": 1.0}}},
            2020: {"c_b": {"metrics": {"total_return_pct": 2.0}}},
            2021: {"c_c": {"metrics": {"total_return_pct": 3.0}}},
        }
        # Memoria construida solo con los folds 2019 y 2020 (desarrollo < 2021).
        mem = build_memory(self.folds[:2], results_by_fold)

        hashes = {r.config_hash for r in mem.evaluations()}
        self.assertIn("c_a", hashes)
        self.assertIn("c_b", hashes)
        self.assertNotIn("c_c", hashes, "Memoria filtró el año posterior al corte")

    def test_memory_cutoff_never_exceeds_test_year(self):
        """La memoria nunca contiene resultados del año de prueba en curso."""
        results_by_fold = {f.year: {} for f in self.folds}
        mem = build_memory(self.folds, results_by_fold)
        # Ningún registro puede tener fecha observada >= al corte del último fold.
        last_cutoff = self.folds[-1].cutoff
        for rec in mem.records:
            end = rec.observed_end()
            if end is not None:
                self.assertLess(end, last_cutoff,
                                f"Registro con fecha {end} >= corte {last_cutoff}")

    def test_temporal_store_blocks_future_evaluations(self):
        """El store aislado oculta evaluaciones de ventanas posteriores."""
        with tempfile.TemporaryDirectory() as tmp:
            store = ExperimentStore(Path(tmp) / "nested.db")
            make_campaign(store, "camp_x")

            # Ventana de desarrollo (termina 2018-12-31 < corte) y ventana
            # futura que termina DENTRO del año de prueba 2021.
            add_window_eval(store, "camp_x", "wf_2019", "2016-01-01", "2018-12-31",
                            "hash_past", 5.0)
            add_window_eval(store, "camp_x", "wf_2021", "2021-01-01", "2021-12-31",
                            "hash_future", 9.0)

            temporal = TemporalExperimentStore(store).set_campaign("camp_x")
            temporal.set_cutoff(pd.Timestamp("2021-01-01"))   # año de prueba 2021

            visible = temporal.get_completed_evaluations()
            hashes = {e.config_hash for e in visible}
            self.assertIn("hash_past", hashes)
            self.assertNotIn("hash_future", hashes,
                             "El store filtró la evaluación con datos >= corte")
            store.close()


# ─────────────────────────────────────────────
# 4. Finalista congelado antes de observar datos nuevos
# ─────────────────────────────────────────────

class TestFinalistFrozenBeforeTest(unittest.TestCase):
    """Criterio: el finalista se congela antes de observar datos nuevos."""

    def setUp(self):
        self.data = make_ohlcv("2015-01-01", "2025-12-31")
        self.fold = nested_walk_forward(self.data, first_test_year=2020, end_year=2020)[0]

    def _candidates(self) -> dict:
        """Candidatos evaluados solo en el bloque de desarrollo."""
        out = {}
        for period in (20, 50, 100):
            spec = base_spec(period=period)
            res = run_spec(spec, self.fold.train)
            out[res["config_hash"]] = res
        return out

    def test_freeze_happens_before_prospective_metrics(self):
        """`evaluate_fold` marca frozen_before_test=True y el orden es correcto."""
        candidates = self._candidates()
        outcome = evaluate_fold(self.fold, candidates)

        self.assertTrue(outcome.frozen_before_test)
        # El finalista existe ANTES de cualquier métrica prospectiva.
        self.assertIsNotNone(outcome.finalist)
        self.assertNotEqual(outcome.prospective_metrics, {})

    def test_frozen_finalist_is_immutable(self):
        """El objeto congelado no admite reasignación de atributos."""
        candidates = self._candidates()
        pre_reg = pre_register_window(self.fold)
        finalist = freeze_finalist(self.fold, candidates, pre_reg)

        with self.assertRaises(Exception):
            finalist.config_hash = "otro"     # frozen=True impide la mutación

    def test_selection_uses_only_development_data(self):
        """La elección se hace con métricas de desarrollo (< Y), no del test."""
        candidates = self._candidates()
        pre_reg = pre_register_window(self.fold)
        finalist = freeze_finalist(self.fold, candidates, pre_reg)

        # El finalista debe ser uno de los candidatos evaluados en desarrollo.
        self.assertIn(finalist.config_hash, candidates)
        # Y sus métricas de selección son las del bloque de desarrollo.
        self.assertEqual(
            finalist.selection_metrics,
            candidates[finalist.config_hash]["metrics"],
        )

    def test_pre_registration_before_window_open(self):
        """El pre-registro lleva marca de tiempo anterior a la prueba."""
        before = time.time()
        pre_reg = pre_register_window(self.fold)
        after = time.time()
        self.assertGreaterEqual(pre_reg.registered_at, before)
        self.assertLessEqual(pre_reg.registered_at, after)
        self.assertEqual(pre_reg.primary_metric, "total_return_pct")
        self.assertIn("benchmark_metrics", pre_reg.to_dict())

    def test_select_finalist_picks_best_primary_metric(self):
        """`select_finalist` elige por la métrica principal registrada."""
        candidates = {
            "a": {"metrics": {"total_return_pct": 1.0, "max_drawdown_pct": 5.0}},
            "b": {"metrics": {"total_return_pct": 9.0, "max_drawdown_pct": 8.0}},
            "c": {"metrics": {"total_return_pct": 4.0, "max_drawdown_pct": 2.0}},
        }
        winner, _ = select_finalist(candidates, primary_metric="total_return_pct")
        self.assertEqual(winner, "b")

    def test_select_finalist_empty_raises(self):
        with self.assertRaises(ValueError):
            select_finalist({}, primary_metric="total_return_pct")


# ─────────────────────────────────────────────
# 5. Alterar año externo no cambia propuestas previas
# ─────────────────────────────────────────────

class TestExternalYearDoesNotChangePastProposals(unittest.TestCase):
    """Criterio: alterar el año externo no cambia propuestas previas."""

    def setUp(self):
        self.data = make_ohlcv("2015-01-01", "2025-12-31")

    def test_fold_proposals_stable_when_end_year_changes(self):
        """Los folds de años previos no cambian al ampliar `end_year`."""
        short = nested_walk_forward(self.data, first_test_year=2019, end_year=2021)
        long_ = nested_walk_forward(self.data, first_test_year=2019, end_year=2025)

        # Los folds comunes deben ser idénticos en contenido y fechas.
        self.assertEqual(len(short), 3)
        for s, l in zip(short, long_[:3]):
            self.assertEqual(s.year, l.year)
            self.assertEqual(s.cutoff, l.cutoff)
            self.assertEqual(s.train_start, l.train_start)
            self.assertEqual(s.train_end, l.train_end)
            self.assertTrue(s.train.equals(l.train))
            self.assertTrue(s.test.equals(l.test))

    def test_development_frame_stable_across_campaigns(self):
        """El bloque de desarrollo de un año no depende de años futuros."""
        folds_a = nested_walk_forward(self.data, first_test_year=2020, end_year=2021)
        folds_b = nested_walk_forward(self.data, first_test_year=2020, end_year=2025)

        dev_a = folds_a[0].development_frame()
        dev_b = folds_b[0].development_frame()
        self.assertTrue(dev_a.equals(dev_b),
                        "El desarrollo del año 2020 cambió al ampliar el horizonte")

    def test_generator_proposals_reproducible_under_isolation(self):
        """Con el mismo corte y semilla, las propuestas son idénticas."""
        from adaptive_generator import AdaptiveGenerator

        with tempfile.TemporaryDirectory() as tmp:
            store = ExperimentStore(Path(tmp) / "gen.db")
            make_campaign(store, "camp_gen")

            cutoff = pd.Timestamp("2021-01-01")
            temporal_a = TemporalExperimentStore(store).set_campaign("camp_gen")
            temporal_a.set_cutoff(cutoff)
            gen_a = TimeIsolatedGenerator(
                generator=AdaptiveGenerator(store, seed=123), store=temporal_a)

            temporal_b = TemporalExperimentStore(store).set_campaign("camp_gen")
            temporal_b.set_cutoff(cutoff)
            gen_b = TimeIsolatedGenerator(
                generator=AdaptiveGenerator(store, seed=123), store=temporal_b)

            props_a = gen_a.propose_batch("camp_gen", generation=0, batch_size=5)
            props_b = gen_b.propose_batch("camp_gen", generation=0, batch_size=5)

            specs_a = [p.child_spec for p in props_a]
            specs_b = [p.child_spec for p in props_b]
            self.assertEqual(specs_a, specs_b,
                             "Las propuestas difieren con el mismo corte y semilla")
            store.close()


# ─────────────────────────────────────────────
# 6. Store aislado: aislamiento de lectura verificable
# ─────────────────────────────────────────────

class TestTemporalExperimentStore(unittest.TestCase):
    """Verifica que el store filtrado rechaza información >= corte."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ExperimentStore(Path(self.tmp.name) / "t.db")
        make_campaign(self.store, "camp_t")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_windows_after_cutoff_are_hidden(self):
        add_window_eval(self.store, "camp_t", "wf_past", "2016-01-01", "2018-12-31",
                        "h1", 1.0)
        add_window_eval(self.store, "camp_t", "wf_future", "2021-01-01", "2021-12-31",
                        "h2", 2.0)

        temporal = TemporalExperimentStore(self.store).set_campaign("camp_t")
        temporal.set_cutoff(pd.Timestamp("2021-01-01"))

        windows = temporal.get_windows()
        ids = {w.window_id for w in windows}
        self.assertIn("wf_past", ids)
        self.assertNotIn("wf_future", ids)

    def test_violations_recorded_on_leak_attempt(self):
        """Un intento de lectura futura deja rastro auditable."""
        add_window_eval(self.store, "camp_t", "wf_future", "2021-06-01", "2021-06-30",
                        "h2", 2.0)
        temporal = TemporalExperimentStore(self.store).set_campaign("camp_t")
        temporal.set_cutoff(pd.Timestamp("2021-01-01"))

        temporal.get_completed_evaluations()
        self.assertTrue(len(temporal.violations) > 0,
                        "No se registró la violación temporal")

    def test_writes_still_delegated(self):
        """Las escrituras se delegan al store real sin filtro."""
        add_window_eval(self.store, "camp_t", "wf_x", "2019-01-01", "2019-12-31",
                        "hx", 3.0)
        # El store real conserva la información aunque el corte la oculte.
        raw = self.store.get_completed_evaluations("camp_t")
        self.assertEqual(len(raw), 1)

    def test_get_stats_uses_visible_only(self):
        add_window_eval(self.store, "camp_t", "wf_past", "2018-01-01", "2018-12-31",
                        "hp", 4.0)
        # Ventana que termina DENTRO del año de prueba (>= corte 2021-01-01).
        add_window_eval(self.store, "camp_t", "wf_future", "2021-06-01", "2021-12-31",
                        "hf", 99.0)

        temporal = TemporalExperimentStore(self.store).set_campaign("camp_t")
        temporal.set_cutoff(pd.Timestamp("2021-01-01"))
        stats = temporal.get_stats()
        self.assertEqual(stats["n_completed"], 1)
        self.assertAlmostEqual(stats["avg_return_pct"], 4.0)


# ─────────────────────────────────────────────
# 7. Campaña completa end-to-end
# ─────────────────────────────────────────────

class TestRunNestedCampaign(unittest.TestCase):
    """Integración: campaña anidada con aislamiento y pre-registro."""

    @classmethod
    def setUpClass(cls):
        cls.data = make_ohlcv("2015-01-01", "2023-12-31")
        # Grilla reducida para que la prueba sea rápida.
        cls.specs = [base_spec(period=p) for p in (20, 50)]

    def test_campaign_runs_and_freezes_every_year(self):
        result = run_nested_campaign(
            self.data, campaign_id="nested_it", first_test_year=2019, end_year=2021,
            candidate_specs=self.specs, persist=False,
        )
        self.assertEqual(result.n_years, 3)
        for fold in result.folds:
            self.assertTrue(fold.frozen_before_test)
            self.assertIsNotNone(fold.finalist)
            self.assertIn("total_return_pct", fold.prospective_metrics)

    def test_campaign_has_no_temporal_violations(self):
        result = run_nested_campaign(
            self.data, campaign_id="nested_it2", first_test_year=2019, end_year=2021,
            candidate_specs=self.specs, persist=False,
        )
        self.assertEqual(result.temporal_violations, [])

    def test_benchmark_registered_before_each_window(self):
        """Cada fold trae benchmark y métrica principal pre-registrados."""
        result = run_nested_campaign(
            self.data, campaign_id="nested_it3", first_test_year=2019, end_year=2021,
            candidate_specs=self.specs, persist=False,
        )
        for fold in result.folds:
            self.assertEqual(fold.pre_registration.year, fold.year)
            self.assertIn("benchmark_metrics", fold.pre_registration.to_dict())
            self.assertTrue(fold.pre_registration.primary_metric)

    def test_summary_aggregates_alpha(self):
        result = run_nested_campaign(
            self.data, campaign_id="nested_it4", first_test_year=2019, end_year=2021,
            candidate_specs=self.specs, persist=False,
        )
        summary = result.summary()
        self.assertEqual(summary["n_years"], 3)
        self.assertIn("mean_alpha_pct", summary)

    def test_campaign_persists_when_requested(self):
        """Con persist=True se escriben ventanas y evaluaciones en SQLite."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "persist.db"
            store = ExperimentStore(db)
            make_campaign(store, "nested_persist")
            try:
                run_nested_campaign(
                    self.data, campaign_id="nested_persist",
                    first_test_year=2019, end_year=2020,
                    candidate_specs=self.specs, store=store, persist=True,
                )
                windows = store.get_windows("nested_persist")
                dev_windows = [w for w in windows if w.window_id.startswith("nested_dev_")]
                self.assertTrue(len(dev_windows) >= 1,
                                "No se persistió ninguna ventana de desarrollo")
            finally:
                store.close()


# ─────────────────────────────────────────────
# 8. Benchmark y métricas auxiliares
# ─────────────────────────────────────────────

class TestBenchmark(unittest.TestCase):

    def test_buy_and_hold_metrics_empty(self):
        empty = pd.DataFrame(columns=["Open", "High", "Low", "Close"])
        empty.index = pd.DatetimeIndex([])
        m = buy_and_hold_metrics(empty)
        self.assertEqual(m["total_return_pct"], 0.0)

    def test_buy_and_hold_positive_on_uptrend(self):
        idx = pd.bdate_range("2020-01-01", "2020-12-31")
        close = np.linspace(100, 150, len(idx))     # +50% lineal
        
        # buy_and_hold_metrics ahora usa ComparisonEnv que requiere OHLC completo
        data = pd.DataFrame({
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close
        }, index=idx)
        
        m = buy_and_hold_metrics(data)
        self.assertGreater(m["total_return_pct"], 40.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
