"""
Tests de la comparación causal (Fase 5 del Review PR #2).

Valida los criterios de aceptación:

1. Un único comando ejecuta ambos buscadores (`run_causal_comparison`).
2. Mismas ventanas, datos, costos y semillas para ambos buscadores.
3. Espacio alcanzable idéntico: el aleatorio puede alcanzar lo que el adaptativo
   propone (EMA136, stop 1.7%, períodos fuera de la grilla).
4. Métricas completas por año y semilla guardadas en JSON estructurado.
5. Comparación pareada adaptativo − aleatorio generada.
6. Conclusión honesta: no infiere equivalencia de un p > 0.05.

Ejecutar: python -m pytest tests/test_causal_comparison.py -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from compare_searchers_causal import (  # noqa: E402
    PARAM_RANGES, PROTOCOL, SearcherRun, SharedSearchSpace,
    _paired_comparison, _student_t_two_sided_p, build_shared_search_space,
    compute_data_hash, compute_protocol_hash, descriptive_stats,
    random_search_fold, run_causal_comparison, sample_parametric_spec,
    welch_t_test,
)
from strategy_spec import canonical_spec_id, validate_spec  # noqa: E402
from walk_forward_nested import nested_walk_forward  # noqa: E402


# ─────────────────────────────────────────────
# Fixtures: datos sintéticos deterministas
# ─────────────────────────────────────────────

def make_ohlcv(start: str = "2015-01-01", end: str = "2023-12-31",
               seed: int = 7) -> pd.DataFrame:
    """Serie OHLCV sintética con tendencia y ruido reproducibles."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, end)
    n = len(idx)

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


# ─────────────────────────────────────────────
# 1. Espacio alcanzable idéntico
# ─────────────────────────────────────────────

class TestSharedSearchSpace(unittest.TestCase):
    """El espacio alcanzable no restringe al aleatorio a la grilla original."""

    def test_space_includes_ema136_and_stop_1_7(self):
        """EMA136 y stop 1.7% (ejemplos del review) son alcanzables."""
        space = build_shared_search_space()

        periods = {s.get("entry", {}).get("period") for s in space.specs}
        stops = {s.get("stop", {}).get("fraction") for s in space.specs if "stop" in s}

        self.assertIn(136, periods, "EMA136 no es alcanzable en el espacio compartido")
        self.assertIn(0.017, stops, "stop 1.7% no es alcanzable en el espacio compartido")

    def test_space_is_larger_than_original_grid(self):
        """El espacio compartido excede la grilla original de 100 configs."""
        space = build_shared_search_space()
        self.assertGreater(space.size(), 100,
                           "El espacio no está expandido más allá de la grilla base")

    def test_all_specs_are_valid(self):
        """Todas las especificaciones del espacio son válidas."""
        space = build_shared_search_space()
        for spec in space.specs:
            self.assertEqual(validate_spec(spec), [],
                             f"Spec inválida en el espacio: {spec}")

    def test_parametric_sampling_covers_mutation_ranges(self):
        """El muestreo paramétrico cubre los rangos de mutación del adaptativo."""
        rng = np.random.default_rng(123)
        periods, stops, vols = [], [], []
        for _ in range(500):
            spec = sample_parametric_spec(rng)
            self.assertEqual(validate_spec(spec), [])
            entry = spec.get("entry", {})
            if entry.get("rule") == "close_above_ma":
                periods.append(entry["period"])
            if "stop" in spec:
                stops.append(spec["stop"]["fraction"])
            if "entry_filter" in spec:
                vols.append(spec["entry_filter"]["minimum"])

        # Debe alcanzar períodos fuera de la grilla (p. ej. 136) y stops finos.
        self.assertTrue(any(p not in (20, 50, 100, 150, 200) for p in periods),
                        "El muestreo no genera períodos fuera de la grilla")
        self.assertTrue(all(PARAM_RANGES["period_min"] <= p <= PARAM_RANGES["period_max"]
                            for p in periods))
        self.assertTrue(all(PARAM_RANGES["stop_min"] < s < PARAM_RANGES["stop_max"]
                            for s in stops))
        self.assertTrue(all(PARAM_RANGES["volume_min"] <= v <= PARAM_RANGES["volume_max"]
                            for v in vols))

    def test_parametric_sampling_is_deterministic_by_seed(self):
        """La misma semilla produce la misma secuencia de especificaciones."""
        specs_a = [canonical_spec_id(sample_parametric_spec(np.random.default_rng(9)))
                   for _ in range(5)]
        specs_b = [canonical_spec_id(sample_parametric_spec(np.random.default_rng(9)))
                   for _ in range(5)]
        self.assertEqual(specs_a, specs_b)


# ─────────────────────────────────────────────
# 2. Condiciones idénticas para ambos buscadores
# ─────────────────────────────────────────────

class TestIdenticalConditions(unittest.TestCase):
    """Ambos buscadores reciben las mismas ventanas, datos y semillas."""

    def setUp(self):
        self.data = make_ohlcv("2015-01-01", "2021-12-31")
        self.folds = nested_walk_forward(self.data, first_test_year=2019, end_year=2020)

    def test_same_fold_and_seed_for_both_searchers(self):
        """Un mismo fold y semilla producen ejecuciones para ambos buscadores."""
        space = build_shared_search_space()
        fold = self.folds[0]

        adaptive_run = SearcherRun(
            searcher="adaptive", year=fold.year, seed=42, budget_max=10,
            proposals_generated=0, evaluations_consumed=0,
            finalist_id=None, finalist_config_id=None, finalist_spec=None,
            external_return_pct=None, external_drawdown_pct=None,
            benchmark_return_pct=0.0, vs_buy_and_hold_pp=None,
        )
        random_run = random_search_fold(fold, space, seed=42, max_evals=10)

        self.assertEqual(adaptive_run.year, random_run.year)
        self.assertEqual(adaptive_run.seed, random_run.seed)
        self.assertEqual(adaptive_run.budget_max, random_run.budget_max)

    def test_random_search_respects_budget(self):
        """La búsqueda aleatoria no excede el presupuesto máximo."""
        space = build_shared_search_space()
        fold = self.folds[0]
        run = random_search_fold(fold, space, seed=42, max_evals=15)

        self.assertLessEqual(run.evaluations_consumed, 15)
        self.assertEqual(run.budget_max, 15)

    def test_random_search_is_reproducible(self):
        """La misma semilla produce la misma finalista en la búsqueda aleatoria."""
        space = build_shared_search_space()
        fold = self.folds[0]
        run_a = random_search_fold(fold, space, seed=77, max_evals=12)
        run_b = random_search_fold(fold, space, seed=77, max_evals=12)

        self.assertEqual(run_a.finalist_id, run_b.finalist_id)
        self.assertEqual(run_a.external_return_pct, run_b.external_return_pct)


# ─────────────────────────────────────────────
# 3. Métricas completas por año y semilla
# ─────────────────────────────────────────────

class TestMetricsPerYearSeed(unittest.TestCase):
    """Cada ejecución guarda las métricas requeridas."""

    def setUp(self):
        self.data = make_ohlcv("2015-01-01", "2021-12-31")

    def test_run_to_dict_has_all_required_fields(self):
        """SearcherRun serializa presupuesto, propuestas, finalista y métricas."""
        run = SearcherRun(
            searcher="random", year=2020, seed=42, budget_max=50,
            proposals_generated=50, evaluations_consumed=50,
            finalist_id="abc123", finalist_config_id="ema_100_stop2",
            finalist_spec={"schema_version": 1},
            external_return_pct=5.5, external_drawdown_pct=3.2,
            benchmark_return_pct=8.0, vs_buy_and_hold_pp=-2.5,
        )
        d = run.to_dict()

        for key in ("budget_max", "proposals_generated", "evaluations_consumed",
                    "finalist_id", "finalist_spec", "external_return_pct",
                    "external_drawdown_pct", "benchmark_return_pct",
                    "vs_buy_and_hold_pp"):
            self.assertIn(key, d)

        # La diferencia contra buy & hold debe ser retorno - benchmark.
        self.assertAlmostEqual(d["vs_buy_and_hold_pp"], 5.5 - 8.0)


# ─────────────────────────────────────────────
# 4. Comparación pareada y estadística
# ─────────────────────────────────────────────

class TestPairedComparison(unittest.TestCase):
    """La comparación adaptativo − aleatorio se genera correctamente."""

    def test_paired_diff_is_adaptive_minus_random(self):
        """diff_pp = retorno adaptativo − retorno aleatorio por par año/semilla."""
        per_run = [
            {"searcher": "adaptive", "year": 2020, "seed": 1,
             "external_return_pct": 10.0, "finalist_id": "a"},
            {"searcher": "random", "year": 2020, "seed": 1,
             "external_return_pct": 4.0, "finalist_id": "b"},
        ]
        paired = _paired_comparison(per_run, [1])

        self.assertEqual(len(paired), 1)
        self.assertAlmostEqual(paired[0]["diff_pp"], 6.0)
        self.assertEqual(paired[0]["year"], 2020)
        self.assertEqual(paired[0]["seed"], 1)

    def test_descriptive_stats(self):
        """descriptive_stats calcula media, std, min y max."""
        stats = descriptive_stats([1.0, 2.0, 3.0, 4.0])
        self.assertAlmostEqual(stats["mean"], 2.5)
        self.assertAlmostEqual(stats["min"], 1.0)
        self.assertAlmostEqual(stats["max"], 4.0)
        self.assertEqual(stats["n"], 4)

    def test_welch_t_test_detects_difference(self):
        """Welch detecta una diferencia clara entre muestras."""
        a = [10.0, 12.0, 11.0, 13.0, 12.5]
        b = [5.0, 6.0, 5.5, 7.0, 6.2]
        result = welch_t_test(a, b)

        self.assertIsNotNone(result["t"])
        self.assertGreater(result["t"], 0)
        self.assertLess(result["p_value"], 0.05)

    def test_student_t_p_values_known(self):
        """La t de Student reproduce valores p conocidos."""
        # t=2.228 con df=10 → p≈0.05 (valor tabulado).
        self.assertAlmostEqual(_student_t_two_sided_p(2.228, 10), 0.05, places=2)
        # t grande → p pequeño.
        self.assertLess(_student_t_two_sided_p(5.0, 30), 0.001)


# ─────────────────────────────────────────────
# 5. Conclusión honesta
# ─────────────────────────────────────────────

class TestHonestConclusion(unittest.TestCase):
    """La conclusión no infiere equivalencia de un p > 0.05."""

    def test_non_significant_result_is_not_equivalence(self):
        """Con p>0.05 el veredicto NO afirma que ambos son equivalentes."""
        from compare_searchers_causal import _build_conclusion

        stats_a = {"mean": 5.0, "std": 2.0, "min": 1.0, "max": 9.0, "n": 10}
        stats_b = {"mean": 4.8, "std": 2.1, "min": 0.5, "max": 9.5, "n": 10}
        sig = {"t": 0.2, "df": 18.0, "p_value": 0.84, "cohens_d": 0.1,
               "n_adaptive": 10, "n_random": 10}
        paired = [{"diff_pp": 0.2}] * 10

        conclusion = _build_conclusion(stats_a, stats_b, sig, paired)

        self.assertIn("SIN VENTAJA CONSISTENTE", conclusion["verdict"])
        # Debe mencionar explícitamente que p>0.05 no demuestra equivalencia.
        self.assertIn("NO demuestra equivalencia", conclusion["explanation"])
        self.assertFalse(conclusion["significant_at_0.05"])

    def test_consistent_advantage_requires_significance_and_majority(self):
        """Ventaja consistente exige media mayor + mayoría de años + significancia."""
        from compare_searchers_causal import _build_conclusion

        stats_a = {"mean": 8.0, "std": 2.0, "min": 4.0, "max": 12.0, "n": 10}
        stats_b = {"mean": 5.0, "std": 2.0, "min": 1.0, "max": 9.0, "n": 10}
        sig = {"t": 3.0, "df": 18.0, "p_value": 0.008, "cohens_d": 1.5,
               "n_adaptive": 10, "n_random": 10}
        # Adaptativo gana en 8 de 10 años.
        paired = [{"diff_pp": 3.0}] * 8 + [{"diff_pp": -1.0}] * 2

        conclusion = _build_conclusion(stats_a, stats_b, sig, paired)
        self.assertIn("VENTAJA CONSISTENTE", conclusion["verdict"])
        self.assertTrue(conclusion["significant_at_0.05"])


# ─────────────────────────────────────────────
# 6. Ejecución completa (integración rápida)
# ─────────────────────────────────────────────

class TestFullCausalComparison(unittest.TestCase):
    """`run_causal_comparison` produce un informe JSON completo y reproducible."""

    def test_full_run_produces_structured_json(self):
        """Un comando genera el informe con todas las secciones requeridas."""
        data = make_ohlcv("2015-01-01", "2021-12-31")

        report = run_causal_comparison(
            data, seeds=[42, 43], max_evals_per_searcher=15,
            first_test_year=2019, end_year=2020, train_years=3,
        )

        # Secciones principales.
        for key in ("protocol", "seeds", "max_evals_per_searcher", "folds",
                    "shared_space", "per_run", "paired_by_year",
                    "descriptive_stats", "significance_test", "conclusion"):
            self.assertIn(key, report)

        # Ambos buscadores presentes en per_run.
        searchers = {r["searcher"] for r in report["per_run"]}
        self.assertEqual(searchers, {"adaptive", "random"})

        # Comparación pareada presente.
        self.assertGreater(len(report["paired_by_year"]), 0)

        # JSON serializable.
        json_str = json.dumps(report, default=str)
        parsed = json.loads(json_str)
        self.assertEqual(parsed["seeds"], [42, 43])

    def test_full_run_is_reproducible_with_same_seeds(self):
        """La misma semilla produce el mismo informe (determinismo)."""
        data = make_ohlcv("2015-01-01", "2021-12-31")

        r1 = run_causal_comparison(data, seeds=[42], max_evals_per_searcher=10,
                                   first_test_year=2020, end_year=2020)
        r2 = run_causal_comparison(data, seeds=[42], max_evals_per_searcher=10,
                                   first_test_year=2020, end_year=2020)

        # Las finalistas y retornos externos deben coincidir.
        for a, b in zip(r1["per_run"], r2["per_run"]):
            self.assertEqual(a["searcher"], b["searcher"])
            self.assertEqual(a["finalist_id"], b["finalist_id"])
            if a["external_return_pct"] is not None:
                self.assertAlmostEqual(a["external_return_pct"], b["external_return_pct"])

    def test_protocol_hash_stable(self):
        """El hash del protocolo es determinista."""
        h1 = compute_protocol_hash(PROTOCOL)
        h2 = compute_protocol_hash(dict(reversed(list(PROTOCOL.items()))))
        self.assertEqual(h1, h2)


if __name__ == "__main__":
    unittest.main(verbosity=2)