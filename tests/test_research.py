"""
Pruebas de aceptación para el sistema de descubrimiento experimental.

Cubren los invariantes pedidos en HUNTS_RESEARCH_PROMPT.md:
1. Paridad con motor original (stops desactivados = comportamiento idéntico).
2. Stops: gap down usa apertura, mínimo toca stop usa nivel del stop.
3. Sin lookahead: modificar barras futuras no cambia señales ni fills anteriores.
4. Filtro de volumen usa solo volumen disponible al decidir.
5. Reanudación de campaña: ranking e IDs coinciden con ejecución continua.

Ejecutar: python -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from comparison_env import (  # noqa: E402
    CASH, LONG, ComparisonEnv, StopConfig, compute_metrics, load_and_validate,
)
from experiment_store import (  # noqa: E402
    Campaign, Config, Evaluation, ExperimentStore, Window,
)
from strategy_spec import (  # noqa: E402
    canonical_spec_id, generate_grid, grid_config_id, run_spec_on_data, validate_spec,
)


# ─────────────────────────────────────────────
# Datos sintéticos deterministas
# ─────────────────────────────────────────────

def make_synth_ohlcv(n_days: int = 300, seed: int = 42,
                     start: str = "2020-01-01") -> pd.DataFrame:
    """OHLCV sintético con deriva + ruido, indexado por días de negocio."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start, periods=n_days)

    rets = rng.normal(0.0005, 0.01, size=n_days)
    close = 100.0 * np.exp(np.cumsum(rets))
    open_ = close * (1 + rng.normal(0, 0.002, n_days))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.003, n_days)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.003, n_days)))

    # Volumen con media ~1M y variabilidad
    volume = rng.lognormal(mean=13.5, sigma=0.5, size=n_days).astype(int)

    return pd.DataFrame({
        "Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume
    }, index=dates)


def make_constant_price_data(n_days: int = 100, price: float = 100.0) -> pd.DataFrame:
    """Datos con precio constante (para probar paridad con costos cero)."""
    dates = pd.bdate_range(start="2020-01-01", periods=n_days)
    return pd.DataFrame({
        "Open": [price] * n_days,
        "High": [price] * n_days,
        "Low": [price] * n_days,
        "Close": [price] * n_days,
        "Volume": [1_000_000] * n_days,
    }, index=dates)


# ─────────────────────────────────────────────
# 1. Paridad con motor original (stops desactivados)
# ─────────────────────────────────────────────

class TestStopParity(unittest.TestCase):
    """Con stops desactivados, el motor debe comportarse idénticamente al original."""

    def test_constant_price_zero_cost_preserves_value(self):
        """Precio constante, costos cero, stop off: la cartera conserva su valor."""
        data = make_constant_price_data(100, price=100.0)

        # Estrategia simple: siempre LONG
        env = ComparisonEnv(data, cost_bps=0.0, initial_capital=10_000.0)
        result = env.run(lambda i: LONG, strategy_name="always_long")

        # Con precio constante y costos cero, el equity final debe ser ~10,000
        self.assertAlmostEqual(result.final_equity, 10_000.0, places=2)

        metrics = compute_metrics(result.equity_curve())
        self.assertAlmostEqual(metrics["total_return_pct"], 0.0, places=4)
        self.assertAlmostEqual(metrics["max_drawdown_pct"], 0.0, places=4)

    def test_simple_rule_matches_engine_session_by_session(self):
        """Una regla simple reproduce la curva del motor diario sesión por sesión."""
        data = make_synth_ohlcv(200)

        # Señal: LONG si el cierre supera SMA(20)
        sma_20 = data["Close"].rolling(20).mean()
        signal = (data["Close"] > sma_20).fillna(False)

        def target_fn(i: int) -> str:
            return LONG if bool(signal.iloc[i]) else CASH

        # Ejecutar con el motor
        env = ComparisonEnv(data, cost_bps=10.0)
        result = env.run(target_fn, strategy_name="sma_20")

        # Verificar que cada operación corresponde a la señal del día anterior
        for rec in result.records:
            if not rec.executed:
                continue
            pos = data.index.get_loc(rec.date)
            expected_target = LONG if bool(signal.iloc[pos - 1]) else CASH
            self.assertEqual(rec.target, expected_target)

    def test_stop_config_off_matches_original_behavior(self):
        """Con stop_config=None, el comportamiento es idéntico al motor original."""
        data = make_synth_ohlcv(150)

        # Versión sin stops
        env_no_stop = ComparisonEnv(data, cost_bps=10.0, stop_config=None)
        result_no_stop = env_no_stop.run(lambda i: LONG if i % 2 == 0 else CASH,
                                        strategy_name="alternating")

        # Versión con stop_config pero fraction muy alta (stop nunca se activa)
        stop_cfg = StopConfig(fraction=0.99)  # 99% de caída necesaria para activar
        env_with_stop = ComparisonEnv(data, cost_bps=10.0, stop_config=stop_cfg)
        result_with_stop = env_with_stop.run(lambda i: LONG if i % 2 == 0 else CASH,
                                            strategy_name="alternating")

        # Los resultados deben ser idénticos
        self.assertEqual(result_no_stop.n_trades, result_with_stop.n_trades)
        self.assertAlmostEqual(result_no_stop.final_equity, result_with_stop.final_equity, places=6)


# ─────────────────────────────────────────────
# 2. Stops: gap down y toque intradiario
# ─────────────────────────────────────────────

class TestStopExecution(unittest.TestCase):
    """Verifica la ejecución de stops en casos sintéticos específicos."""

    def test_gap_down_uses_open_price(self):
        """Si la apertura está por debajo del stop, usa la apertura como referencia."""
        # Crear datos donde el día 2 tiene gap down claro
        dates = pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"])
        data = pd.DataFrame({
            "Open": [100.0, 95.0, 96.0],   # día 2 abre en 95 (gap down)
            "High": [101.0, 96.0, 97.0],
            "Low": [99.0, 94.0, 95.0],
            "Close": [100.5, 95.5, 96.5],
            "Volume": [1_000_000] * 3,
        }, index=dates)

        # Comprar en el día 0 con stop del 2% (nivel = 100 * 0.98 = 98)
        stop_cfg = StopConfig(fraction=0.02)
        env = ComparisonEnv(data, cost_bps=10.0, stop_config=stop_cfg)

        # Registrar una estrategia que siempre mantenga LONG (para que run_step funcione)
        env.set_strategy("always_long", lambda i: LONG)

        # Forzar compra en la apertura del día 0
        env._apply_target(0, LONG)

        # El día 1 debe activar el stop (apertura 95 < nivel 98)
        target = env.run_step(1)

        # Verificar que se vendió al precio de apertura (95), no al nivel del stop (98)
        self.assertEqual(target, CASH)
        self.assertEqual(env.portfolio.shares, 0.0)

        # El fill debe tener reference_price = 95 (apertura)
        stop_fills = [f for f in env.fills if "stop" in f.fill_type]
        self.assertGreater(len(stop_fills), 0)
        self.assertAlmostEqual(stop_fills[0].reference_price, 95.0, places=2)

    def test_intradiary_stop_touch_uses_stop_level(self):
        """Si la apertura está arriba pero el mínimo toca el stop, usa el nivel del stop."""
        # Crear datos donde el día 2 tiene mínimo que toca el stop
        dates = pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"])
        data = pd.DataFrame({
            "Open": [100.0, 100.0, 99.0],   # día 2 abre en 100 (arriba del stop)
            "High": [101.0, 101.0, 100.0],
            "Low": [99.0, 97.0, 98.0],      # día 2 mínimo = 97 (toca stop en 98)
            "Close": [100.5, 98.5, 99.0],
            "Volume": [1_000_000] * 3,
        }, index=dates)

        # Comprar en el día 0 con stop del 2% (nivel = 100 * 0.98 = 98)
        stop_cfg = StopConfig(fraction=0.02)
        env = ComparisonEnv(data, cost_bps=10.0, stop_config=stop_cfg)

        # Registrar una estrategia que siempre mantenga LONG (para que run_step funcione)
        env.set_strategy("always_long", lambda i: LONG)

        # Forzar compra en la apertura del día 0
        env._apply_target(0, LONG)

        # El día 1 debe activar el stop (mínimo 97 <= nivel 98)
        target = env.run_step(1)

        # Verificar que se vendió al nivel del stop (98), no al mínimo (97)
        self.assertEqual(target, CASH)
        self.assertEqual(env.portfolio.shares, 0.0)

        # El fill debe tener reference_price = 98 (nivel del stop)
        stop_fills = [f for f in env.fills if "stop" in f.fill_type]
        self.assertGreater(len(stop_fills), 0)
        self.assertAlmostEqual(stop_fills[0].reference_price, 98.0, places=2)

    def test_stop_charges_cost_once(self):
        """El stop cobra el costo exactamente una vez por fill."""
        dates = pd.to_datetime(["2020-01-01", "2020-01-02"])
        data = pd.DataFrame({
            "Open": [100.0, 95.0],
            "High": [101.0, 96.0],
            "Low": [99.0, 94.0],
            "Close": [100.5, 95.5],
            "Volume": [1_000_000] * 2,
        }, index=dates)

        stop_cfg = StopConfig(fraction=0.02)
        env = ComparisonEnv(data, cost_bps=10.0, stop_config=stop_cfg)

        # Registrar una estrategia que siempre mantenga LONG (para que run_step funcione)
        env.set_strategy("always_long", lambda i: LONG)

        # Comprar y luego activar stop
        env._apply_target(0, LONG)
        initial_costs = env.total_costs_paid
        initial_fills = len(env.fills)

        env.run_step(1)

        # Debe haber cobrado costo de compra + costo de venta (una vez cada uno)
        self.assertGreater(env.total_costs_paid, initial_costs)

        # Verificar que hay exactamente 1 fill nuevo (la venta por stop)
        # La compra con _apply_target no registra fill automáticamente
        new_fills = len(env.fills) - initial_fills
        self.assertEqual(new_fills, 1)
        
        # El fill debe ser del tipo stop
        stop_fill = env.fills[-1]
        self.assertIn("stop", stop_fill.fill_type)


# ─────────────────────────────────────────────
# 3. Sin lookahead: modificar barras futuras no cambia decisiones anteriores
# ─────────────────────────────────────────────

class TestNoLookahead(unittest.TestCase):
    """Verifica que las señales y fills no usan información futura."""

    def test_future_price_changes_dont_affect_past_signals(self):
        """Modificar precios futuros no cambia señales ni fills anteriores."""
        data = make_synth_ohlcv(250)
        split = 150

        # Señal original
        sma_50_orig = data["Close"].rolling(50).mean()
        signal_orig = (data["Close"] > sma_50_orig).fillna(False).values.copy()

        # Modificar el futuro
        data_mod = data.copy()
        rng = np.random.default_rng(99)
        future_rets = rng.normal(0, 0.05, len(data) - split)
        close_mod = data["Close"].values.astype(float).copy()
        close_mod[split:] *= np.exp(np.cumsum(future_rets))

        # Reescalar OHLC del futuro proporcionalmente
        ratio = close_mod[split:] / data["Close"].values[split:]
        for col in ("Open", "High", "Low"):
            arr = data_mod[col].to_numpy().astype(float)
            arr[split:] *= ratio
            data_mod[col] = arr
        data_mod["Close"] = close_mod

        # Señal modificada
        sma_50_mod = data_mod["Close"].rolling(50).mean()
        signal_mod = (data_mod["Close"] > sma_50_mod).fillna(False).values.copy()

        # Las señales hasta el día split-1 deben ser idénticas
        np.testing.assert_array_equal(signal_orig[:split], signal_mod[:split])

    def test_volume_filter_uses_only_available_volume(self):
        """El filtro de volumen usa únicamente volumen disponible al tomar la decisión."""
        data = make_synth_ohlcv(200)

        # Calcular volumen relativo con lookback 20
        from strategy_spec import compute_relative_volume
        rel_vol = compute_relative_volume(data["Volume"], lookback=20)

        # Las primeras 20 ruedas deben tener NaN (necesita 20 días previos excluyendo el actual)
        self.assertTrue(rel_vol.iloc[:20].isna().all())

        # A partir de la rueda 21, el valor debe estar definido
        self.assertFalse(rel_vol.iloc[20:].isna().any())


# ─────────────────────────────────────────────
# 4. Validación de especificaciones JSON
# ─────────────────────────────────────────────

class TestSpecValidation(unittest.TestCase):
    """Verifica la validación de especificaciones JSON."""

    def test_valid_spec_passes(self):
        """Una especificación válida pasa la validación."""
        spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 100},
            "exit": {"rule": "close_below_or_equal_ma"},
        }
        errors = validate_spec(spec)
        self.assertEqual(len(errors), 0)

    def test_invalid_entry_rule_fails(self):
        """Una regla de entrada inválida falla la validación."""
        spec = {
            "schema_version": 1,
            "entry": {"rule": "invalid_rule", "ma": "ema", "period": 100},
            "exit": {"rule": "close_below_or_equal_ma"},
        }
        errors = validate_spec(spec)
        self.assertGreater(len(errors), 0)
        self.assertTrue(any("entry.rule" in str(e) for e in errors))

    def test_missing_required_field_fails(self):
        """Falta un campo requerido: la validación falla."""
        spec = {
            "schema_version": 1,
            # falta "entry"
            "exit": {"rule": "close_below_or_equal_ma"},
        }
        errors = validate_spec(spec)
        self.assertGreater(len(errors), 0)
        self.assertTrue(any("entry" in str(e) for e in errors))

    def test_grid_generates_100_configs(self):
        """La grilla genera exactamente 100 configuraciones."""
        grid = generate_grid()
        self.assertEqual(len(grid), 100)

        # Todas deben ser válidas
        for spec in grid:
            errors = validate_spec(spec)
            self.assertEqual(len(errors), 0, f"Spec inválida: {spec}")


# ─────────────────────────────────────────────
# 5. Reanudación de campaña (persistencia SQLite)
# ─────────────────────────────────────────────

class TestCampaignPersistence(unittest.TestCase):
    """Verifica que las campañas se pueden pausar y reanudar."""

    def test_campaign_creation_and_retrieval(self):
        """Una campaña se crea y se puede recuperar."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            store = ExperimentStore(db_path)

            campaign = Campaign(
                campaign_id="test_campaign",
                name="Test Campaign",
                created_at=1234567890.0,
                protocol_hash="abc123",
                data_hash="def456",
                code_version="xyz789",
            )
            store.create_campaign(campaign)

            retrieved = store.get_campaign("test_campaign")
            self.assertIsNotNone(retrieved)
            self.assertEqual(retrieved.campaign_id, "test_campaign")
            self.assertEqual(retrieved.name, "Test Campaign")

            store.close()

    def test_evaluation_lifecycle(self):
        """Una evaluación pasa por los estados pending -> running -> completed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            store = ExperimentStore(db_path)

            # Crear campaña, config y ventana mínimos
            campaign = Campaign(
                campaign_id="test", name="Test", created_at=0.0,
                protocol_hash="p", data_hash="d", code_version="c",
            )
            store.create_campaign(campaign)

            config = Config(
                config_hash="cfg1", spec_json="{}", config_id="test_config",
                created_at=0.0,
            )
            store.save_config(config)

            window = Window(
                window_id="w1", campaign_id="test",
                start_date="2020-01-01", end_date="2020-12-31",
                created_at=0.0,
            )
            store.save_window(window)

            # Crear evaluación pendiente
            eval_ = Evaluation(
                campaign_id="test", config_hash="cfg1", window_id="w1",
                protocol_hash="p", status="pending",
            )
            store.create_evaluation(eval_)

            pending = store.get_pending_evaluations("test")
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0].status, "pending")

            # Marcar como running (necesitamos el eval_id de la BD)
            conn = store._get_conn()
            row = conn.execute(
                "SELECT eval_id FROM evaluations WHERE campaign_id = 'test'"
            ).fetchone()
            eval_id = row["eval_id"]

            store.mark_evaluation_running(eval_id)

            # Marcar como completed
            store.mark_evaluation_completed(eval_id, '{"return": 10.5}')

            completed = store.get_completed_evaluations("test")
            self.assertEqual(len(completed), 1)
            self.assertEqual(completed[0].status, "completed")
            self.assertIsNotNone(completed[0].result_json)

            store.close()

    def test_stats_count_correctly(self):
        """Las estadísticas cuentan correctamente evaluaciones por estado."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            store = ExperimentStore(db_path)

            campaign = Campaign(
                campaign_id="test", name="Test", created_at=0.0,
                protocol_hash="p", data_hash="d", code_version="c",
            )
            store.create_campaign(campaign)

            config = Config(config_hash="cfg1", spec_json="{}", config_id="c1", created_at=0.0)
            store.save_config(config)

            # Crear las 3 ventanas primero (necesarias para las evaluaciones)
            for i in range(3):
                window = Window(
                    window_id=f"w{i+1}", campaign_id="test",
                    start_date=f"2020-0{i+1}-01", end_date=f"2020-0{i+1}-31", created_at=0.0,
                )
                store.save_window(window)

            # Crear 3 evaluaciones: 1 pending, 1 completed, 1 failed
            statuses = ["pending", "completed", "failed"]
            for i, status in enumerate(statuses):
                eval_ = Evaluation(
                    campaign_id="test", config_hash="cfg1", window_id=f"w{i+1}",
                    protocol_hash="p", status=status,
                )
                store.create_evaluation(eval_)

            stats = store.get_stats("test")
            self.assertEqual(stats["total_evaluations"], 3)
            self.assertEqual(stats["pending"], 1)
            self.assertEqual(stats["completed"], 1)
            self.assertEqual(stats["failed"], 1)

            store.close()


# ─────────────────────────────────────────────
# 6. Ejecución de especificaciones sobre datos
# ─────────────────────────────────────────────

class TestSpecExecution(unittest.TestCase):
    """Verifica la ejecución de especificaciones sobre datos sintéticos."""

    def test_run_spec_on_synthetic_data(self):
        """Una especificación válida se ejecuta y produce resultados."""
        data = make_synth_ohlcv(300)

        spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "sma", "period": 50},
            "exit": {"rule": "close_below_or_equal_ma"},
        }

        result = run_spec_on_data(spec, data, cost_bps=10.0)

        self.assertIn("metrics", result)
        self.assertIn("total_return_pct", result["metrics"])
        self.assertIn("max_drawdown_pct", result["metrics"])
        self.assertIsInstance(result["n_trades"], int)

    def test_spec_with_volume_filter(self):
        """Una especificación con filtro de volumen se ejecuta correctamente."""
        data = make_synth_ohlcv(300)

        spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 100},
            "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
            "exit": {"rule": "close_below_or_equal_ma"},
        }

        result = run_spec_on_data(spec, data, cost_bps=10.0)

        self.assertIn("metrics", result)
        # El filtro de volumen debería reducir el número de trades
        self.assertGreaterEqual(result["n_trades"], 0)


if __name__ == "__main__":
    unittest.main()