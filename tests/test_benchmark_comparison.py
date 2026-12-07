"""
Tests para la comparación de benchmarks (Fase 4).

Valida que:
- La búsqueda aleatoria use el mismo vocabulario que el generador adaptativo.
- El presupuesto sea igual para todos los buscadores.
- Las referencias fijas (buy & hold, SMA) se evalúen correctamente.
- La variabilidad entre ≥5 semillas se reporte con estadísticas descriptivas.
- El informe comparativo sea completo y reproducible.
"""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from benchmark_comparison import (
    buy_and_hold_spec,
    simple_sma_spec,
    random_search,
    evaluate_fixed_specs,
    evaluate_original_grid,
    analyze_seed_variability,
    generate_comparison_report,
    _descriptive_stats,
)
from experiment_store import ExperimentStore, Campaign
from strategy_spec import generate_grid, canonical_spec_id


class TestBenchmarkComparison(unittest.TestCase):
    """Tests de la comparación de benchmarks."""

    def setUp(self):
        """Crea un store temporal y datos sintéticos OHLCV."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_benchmark.db"
        self.store = ExperimentStore(str(self.db_path))

        # Crear campaña de prueba
        campaign = Campaign(
            campaign_id="test_benchmark",
            name="Test Benchmark Campaign",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)

        # Generar datos sintéticos OHLCV (3 años diarios con tendencia y ruido)
        np.random.seed(42)  # reproducibilidad en los tests
        n_days = 756  # ~3 años de ruedas bursátiles
        dates = pd.date_range(start="2020-01-01", periods=n_days, freq="B")
        
        # Precio con tendencia alcista y ruido
        trend = np.linspace(100, 150, n_days)
        noise = np.random.normal(0, 2, n_days)
        close = trend + noise
        
        # OHLC coherentes con el cierre
        high = close + np.abs(np.random.normal(0, 1, n_days))
        low = close - np.abs(np.random.normal(0, 1, n_days))
        open_ = close + np.random.normal(0, 0.5, n_days)
        volume = np.random.randint(1_000_000, 10_000_000, n_days)

        self.data = pd.DataFrame({
            "Open": open_,
            "High": high,
            "Low": low,
            "Close": close,
            "Volume": volume,
        }, index=dates)

    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()

    # ── Vocabulario compartido ────────────────────────────────

    def test_random_search_uses_generate_grid_vocabulary(self):
        """La búsqueda aleatoria muestrea del mismo vocabulario que generate_grid()."""
        grid = generate_grid()
        vocabulary_ids = {canonical_spec_id(spec) for spec in grid}

        # Ejecutar random search con presupuesto pequeño
        result = random_search(self.store, "test_benchmark", budget=10, seed=42)

        # Todas las configuraciones evaluadas deben pertenecer al vocabulario
        for entry in result["results"]:
            self.assertIn(entry["config_hash"], vocabulary_ids,
                          f"Config {entry['config_id']} no está en generate_grid()")

    def test_random_search_budget_respected(self):
        """La búsqueda aleatoria evalúa exactamente `budget` configuraciones."""
        budget = 15
        result = random_search(self.store, "test_benchmark", budget=budget, seed=42)

        self.assertEqual(result["n_evaluated"], budget)
        self.assertEqual(len(result["results"]), budget)

    def test_random_search_reproducible_with_same_seed(self):
        """La misma semilla produce exactamente la misma búsqueda."""
        result1 = random_search(self.store, "test_benchmark", budget=10, seed=99)
        result2 = random_search(self.store, "test_benchmark", budget=10, seed=99)

        # Los IDs de configuración deben ser idénticos en el mismo orden
        ids1 = [r["config_hash"] for r in result1["results"]]
        ids2 = [r["config_hash"] for r in result2["results"]]
        self.assertEqual(ids1, ids2)

    def test_random_search_different_seeds_differ(self):
        """Semillas diferentes producen búsquedas diferentes (probabilísticamente)."""
        result1 = random_search(self.store, "test_benchmark", budget=20, seed=42)
        result2 = random_search(self.store, "test_benchmark", budget=20, seed=43)

        ids1 = {r["config_hash"] for r in result1["results"]}
        ids2 = {r["config_hash"] for r in result2["results"]}

        # Con 20 de 100 configs, es muy improbable que coincidan exactamente
        # (aunque no se puede afirmar con certeza absoluta, la probabilidad de
        # colisión completa es despreciable)
        self.assertNotEqual(ids1, ids2)

    # ── Referencias fijas ─────────────────────────────────────

    def test_buy_and_hold_spec_valid(self):
        """La especificación de buy & hold es válida."""
        from strategy_spec import validate_spec
        spec = buy_and_hold_spec()
        errors = validate_spec(spec)
        self.assertEqual(len(errors), 0, f"Buy & hold inválida: {errors}")

    def test_simple_sma_spec_valid(self):
        """La especificación de SMA simple es válida."""
        from strategy_spec import validate_spec
        spec = simple_sma_spec(200)
        errors = validate_spec(spec)
        self.assertEqual(len(errors), 0, f"SMA simple inválida: {errors}")

    def test_evaluate_fixed_specs_returns_both_references(self):
        """evaluate_fixed_specs devuelve buy & hold y SMA simple."""
        # Patchear la carga de datos para usar los sintéticos
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            results = evaluate_fixed_specs(self.store, "test_benchmark")
            
            self.assertIn("buy_and_hold", results)
            self.assertIn("simple_sma_200", results)
            
            # Verificar que tienen métricas
            for name in ["buy_and_hold", "simple_sma_200"]:
                self.assertIn("metrics", results[name])
                self.assertIn("total_return_pct", results[name]["metrics"])
        finally:
            bc._load_full_data_cached = original_load

    # ── Grilla original ───────────────────────────────────────

    def test_original_grid_respects_budget(self):
        """La grilla original se trunca al presupuesto si es menor que 100."""
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            budget = 30
            result = evaluate_original_grid(self.store, "test_benchmark", budget=budget)
            
            self.assertEqual(result["n_evaluated"], budget)
            self.assertLessEqual(budget, result["grid_size"])
        finally:
            bc._load_full_data_cached = original_load

    def test_original_grid_uses_all_if_budget_exceeds(self):
        """Si el presupuesto supera la grilla, se evalúan las 100 configs."""
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            result = evaluate_original_grid(self.store, "test_benchmark", budget=200)
            
            self.assertEqual(result["n_evaluated"], 100)
            self.assertEqual(result["grid_size"], 100)
        finally:
            bc._load_full_data_cached = original_load

    # ── Variabilidad entre semillas ───────────────────────────

    def test_analyze_seed_variability_requires_at_least_5_seeds(self):
        """El análisis de variabilidad requiere ≥5 semillas."""
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            with self.assertRaises(ValueError) as ctx:
                analyze_seed_variability(
                    self.store, "test_benchmark", budget=10, seeds=[1, 2, 3]
                )
            
            self.assertIn("al menos 5 semillas", str(ctx.exception))
        finally:
            bc._load_full_data_cached = original_load

    def test_analyze_seed_variability_returns_stats(self):
        """El análisis devuelve estadísticas descriptivas completas."""
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            seeds = [42, 43, 44, 45, 46]
            result = analyze_seed_variability(
                self.store, "test_benchmark", budget=10, seeds=seeds
            )

            # Verificar estructura
            self.assertEqual(result["n_seeds"], 5)
            self.assertEqual(len(result["per_seed"]), 5)
            
            # Verificar estadísticas descriptivas
            stats = result["variability_stats"]
            self.assertIn("mean", stats)
            self.assertIn("std", stats)
            self.assertIn("min", stats)
            self.assertIn("max", stats)

            # min ≤ mean ≤ max (si hay varianza)
            if stats["std"] > 0:
                self.assertLessEqual(stats["min"], stats["mean"])
                self.assertLessEqual(stats["mean"], stats["max"])
        finally:
            bc._load_full_data_cached = original_load

    def test_descriptive_stats_correctness(self):
        """_descriptive_stats calcula correctamente media, std, min, max."""
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        stats = _descriptive_stats(values)

        self.assertAlmostEqual(stats["mean"], 3.0)
        self.assertAlmostEqual(stats["std"], np.std(values, ddof=1))
        self.assertEqual(stats["min"], 1.0)
        self.assertEqual(stats["max"], 5.0)

    def test_descriptive_stats_single_value(self):
        """Con un solo valor, std es 0."""
        stats = _descriptive_stats([42.0])
        self.assertEqual(stats["mean"], 42.0)
        self.assertEqual(stats["std"], 0.0)
        self.assertEqual(stats["min"], 42.0)
        self.assertEqual(stats["max"], 42.0)

    # ── Informe comparativo completo ──────────────────────────

    def test_generate_comparison_report_structure(self):
        """El informe comparativo tiene todas las secciones requeridas."""
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            report = generate_comparison_report(
                self.store, "test_benchmark", budget=20, seeds=[42, 43, 44, 45, 46]
            )

            # Secciones principales
            self.assertIn("campaign_id", report)
            self.assertIn("protocol", report)
            self.assertIn("budget_per_searcher", report)
            self.assertIn("comparison_summary", report)
            self.assertIn("seed_variability", report)
            self.assertIn("fixed_references", report)
            self.assertIn("original_grid", report)

            # Resumen comparativo
            summary = report["comparison_summary"]
            self.assertIn("random_search", summary)
            self.assertIn("buy_and_hold", summary)
            self.assertIn("simple_sma_200", summary)
            self.assertIn("original_grid", summary)

        finally:
            bc._load_full_data_cached = original_load

    def test_report_is_json_serializable(self):
        """El informe puede serializarse a JSON sin errores."""
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            report = generate_comparison_report(
                self.store, "test_benchmark", budget=10, seeds=[42, 43, 44, 45, 46]
            )

            # Debe poder serializarse
            json_str = json.dumps(report, default=str)
            self.assertIsInstance(json_str, str)
            
            # Y deserializarse
            parsed = json.loads(json_str)
            self.assertEqual(parsed["campaign_id"], "test_benchmark")
        finally:
            bc._load_full_data_cached = original_load

    def test_budget_equal_for_all_searchers(self):
        """Todos los buscadores reciben el mismo presupuesto."""
        import benchmark_comparison as bc
        original_load = bc._load_full_data_cached
        bc._load_full_data_cached = lambda path=None: self.data

        try:
            budget = 25
            report = generate_comparison_report(
                self.store, "test_benchmark", budget=budget, seeds=[42, 43, 44, 45, 46]
            )

            # Random search: cada semilla evalúa exactamente `budget`
            for entry in report["seed_variability"]["per_seed"]:
                self.assertEqual(entry["n_evaluated"], budget)

            # Grilla original: trunca a min(budget, 100)
            self.assertLessEqual(report["original_grid"]["n_evaluated"], budget)

        finally:
            bc._load_full_data_cached = original_load


if __name__ == "__main__":
    unittest.main()
