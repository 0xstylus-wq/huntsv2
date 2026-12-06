"""
Pruebas con datos sintéticos para el selector semanal de estrategias.

Cubren los invariantes pedidos:
1. Cambiar precios futuros no altera una decisión anterior (no lookahead).
2. La señal se ejecuta en la apertura siguiente, incluso tras feriado/finde.
3. Cambiar de estrategia con el mismo objetivo conserva la posición y no cobra
   costos; una compra o venta efectiva sí cobra costos.
4. Un selector obligado a usar siempre la misma regla produce la misma curva
   que ejecutar esa regla directamente en el motor diario.
5. Train, selección de variantes y test respetan los límites temporales.

Ejecutar: python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from comparison_env import (  # noqa: E402
    CASH, LONG, ComparisonEnv, calendar_weeks, load_and_validate,
    make_walk_forward_folds,
)
from strategies import (  # noqa: E402
    buy_hold_signal, cash_signal, momentum_signal, sma_signal, variant_signal,
)
from weekly_selector import (  # noqa: E402
    WeeklySelectorEnv, evaluate_fixed_rule, evaluate_selector,
    select_variants, _simple_choice,
)


# ─────────────────────────────────────────────
# Datos sintéticos deterministas
# ─────────────────────────────────────────────

def make_synth_data(n_days: int = 400, seed: int = 7,
                    start: str = "2020-01-01") -> pd.DataFrame:
    """OHLCV sintético con deriva + ruido, indexado por días de negocio.

    Solo usa información pasada por construcción (paseo aleatorio causal).
    """
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start, periods=n_days)
    rets = rng.normal(0.0005, 0.01, size=n_days)
    close = 100.0 * np.exp(np.cumsum(rets))
    open_ = close * (1 + rng.normal(0, 0.002, n_days))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.003, n_days)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.003, n_days)))
    return pd.DataFrame(
        {"Open": open_, "High": high, "Low": low, "Close": close}, index=dates)


def write_csv(df: pd.DataFrame) -> str:
    fd, path = tempfile.mkstemp(suffix=".csv")
    os.close(fd)
    df.to_csv(path)
    return path


# ─────────────────────────────────────────────
# 1. Sin lookahead: decisiones anteriores invariantes
# ─────────────────────────────────────────────

class TestNoLookahead(unittest.TestCase):

    def test_future_prices_do_not_change_past_decisions(self):
        """Alterar precios futuros no cambia señales ni operaciones pasadas."""
        data = make_synth_data(300)
        split = 200

        # Señales sobre el dataset original vs. uno con el futuro modificado.
        sig_orig = sma_signal(data, 100).values.copy()
        mom_orig = momentum_signal(data, 63).values.copy()

        data_mod = data.copy()
        rng = np.random.default_rng(99)
        future_rets = rng.normal(0, 0.05, len(data) - split)
        close_mod = data["Close"].values.astype(float).copy()
        close_mod[split:] *= np.exp(np.cumsum(future_rets))
        # Reescalar OHLC del futuro proporcionalmente (consistente).
        ratio = close_mod[split:] / data["Close"].values[split:]
        for col in ("Open", "High", "Low"):
            arr = data_mod[col].to_numpy().astype(float)
            arr[split:] *= ratio
            data_mod[col] = arr
        data_mod["Close"] = close_mod

        sig_mod = sma_signal(data_mod, 100).values.copy()
        mom_mod = momentum_signal(data_mod, 63).values.copy()

        # Las señales hasta el día split-1 (inclusive) deben ser idénticas.
        np.testing.assert_array_equal(sig_orig[:split], sig_mod[:split])
        np.testing.assert_array_equal(mom_orig[:split], mom_mod[:split])

    def test_engine_trades_use_only_past_signal(self):
        """En el motor, la orden del día i usa la señal del día i-1 (cierre)."""
        data = make_synth_data(250)
        sig = sma_signal(data, 100).values.astype(bool)

        env = ComparisonEnv(data, cost_bps=10)
        result = env.run(lambda i: LONG if sig[i] else CASH, strategy_name="sma_100")

        # Cada operación del día i debe corresponder a la señal de i-1.
        for rec in result.records:
            if not rec.executed:
                continue
            pos = data.index.get_loc(rec.date)
            expected_target = LONG if sig[pos - 1] else CASH
            self.assertEqual(rec.target, expected_target)


# ─────────────────────────────────────────────
# 2. Ejecución en la apertura siguiente (feriados/fins de semana)
# ─────────────────────────────────────────────

class TestExecutionTiming(unittest.TestCase):

    def test_fill_at_next_open_after_weekend(self):
        """La señal del viernes se ejecuta en la apertura del lunes."""
        # Datos con hueco de fin de semana: 2024-11-27 (mié) -> 2024-12-02 (lun).
        dates = pd.to_datetime(["2024-11-26", "2024-11-27", "2024-12-02", "2024-12-03"])
        data = pd.DataFrame({
            "Open":  [100.0, 101.0, 105.0, 106.0],
            "High":  [101.0, 102.0, 106.0, 107.0],
            "Low":   [99.5, 100.5, 104.0, 105.5],
            "Close": [100.5, 101.5, 105.5, 106.5],
        }, index=dates)

        # Señal: LONG solo desde el cierre del 27/11 (índice 1).
        sig = np.array([False, True, True, True])
        env = ComparisonEnv(data, cost_bps=0)
        result = env.run(lambda i: LONG if sig[i] else CASH, strategy_name="test")

        buys = [r for r in result.records if r.trade_side == "BUY"]
        self.assertEqual(len(buys), 1)
        # El fill debe ser la APERTURA del día siguiente al de la señal (lunes).
        self.assertEqual(buys[0].date, pd.Timestamp("2024-12-02"))
        self.assertAlmostEqual(buys[0].fill_price, 105.0)

    def test_fill_at_next_open_after_holiday(self):
        """Tras un feriado (viernes cerrado), la señal se ejecuta el lunes."""
        # Thanksgiving 2024: 28/11 y 29/11 cerrados; última sesión 27/11.
        dates = pd.to_datetime(["2024-11-26", "2024-11-27", "2024-12-02"])
        data = pd.DataFrame({
            "Open":  [100.0, 101.0, 104.0],
            "High":  [101.0, 102.0, 105.0],
            "Low":   [99.5, 100.5, 103.0],
            "Close": [100.5, 101.5, 104.5],
        }, index=dates)

        sig = np.array([False, True])   # señal LONG al cierre del 27/11
        env = ComparisonEnv(data, cost_bps=0)
        result = env.run(lambda i: LONG if (i < len(sig) and sig[i]) else CASH,
                         strategy_name="test")

        buys = [r for r in result.records if r.trade_side == "BUY"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0].date, pd.Timestamp("2024-12-02"))
        self.assertAlmostEqual(buys[0].fill_price, 104.0)


# ─────────────────────────────────────────────
# 3. Cambio de estrategia: mismo objetivo vs operación real
# ─────────────────────────────────────────────

class TestStrategySwitching(unittest.TestCase):

    def test_switch_same_target_keeps_position_no_cost(self):
        """Cambiar LONG->LONG no genera operación ni costo; la cartera se conserva."""
        data = make_synth_data(150)

        # Cartera con posición abierta (entrada forzada en la apertura del día 1).
        env = ComparisonEnv(data, cost_bps=10)
        env.set_strategy("buy_hold", lambda i: LONG)
        env._apply_target(1, LONG)
        cash_before, shares_before = env.portfolio.cash, env.portfolio.shares
        eq_before = env.portfolio.equity(float(data["Close"].iloc[1]))
        trades_before = env.n_trades

        # Cambiar a momentum (que devuelve LONG con señal verdadera): la cartera
        # debe conservarse intacta y no cobrarse ningún costo adicional.
        sig_m2 = momentum_signal(data, 5).values.astype(bool)
        env.set_strategy("momentum_5", lambda i: LONG if sig_m2[i] else CASH)

        self.assertEqual(env.portfolio.cash, cash_before)
        self.assertEqual(env.portfolio.shares, shares_before)
        self.assertAlmostEqual(
            env.portfolio.equity(float(data["Close"].iloc[1])), eq_before)
        self.assertEqual(env.n_trades, trades_before)  # sin operación nueva

        # Y ejecutar una sesión más con objetivo LONG no genera costo.
        cost_before = env.total_costs_paid
        executed, side, _, cost = env._apply_target(2, LONG)
        self.assertFalse(executed)
        self.assertEqual(cost, 0.0)
        self.assertEqual(env.total_costs_paid, cost_before)

    def test_real_trade_charges_cost(self):
        """Una compra y una venta efectivas cobran 10 bps por lado."""
        data = make_synth_data(60)
        # Señal: LONG las primeras 30 sesiones, CASH el resto.
        sig = np.array([True] * 30 + [False] * 30)

        env = ComparisonEnv(data, cost_bps=10)
        result = env.run(lambda i: LONG if (i < len(sig) and sig[i]) else CASH,
                         strategy_name="test")

        buys = [r for r in result.records if r.trade_side == "BUY"]
        sells = [r for r in result.records if r.trade_side == "SELL"]
        self.assertGreaterEqual(len(buys), 1)
        self.assertGreaterEqual(len(sells), 1)

        # Costo de la compra ≈ 0.95 * capital * 10bps (fill en apertura día 1).
        open1 = float(data["Open"].iloc[1])
        expected_buy_cost = (10_000 * 0.95 / open1) * open1 * 10 / 1e4
        self.assertAlmostEqual(buys[0].cost_paid, expected_buy_cost, places=6)

        # Compra y venta efectivas cobran costo > 0.
        self.assertGreater(buys[0].cost_paid, 0)
        self.assertGreater(sells[0].cost_paid, 0)

        # El costo total del motor es la suma de los costos registrados.
        recorded = sum(r.cost_paid for r in result.records)
        self.assertAlmostEqual(result.total_costs_paid, recorded, places=6)


# ─────────────────────────────────────────────
# 4. Selector obligado = regla fija directa
# ─────────────────────────────────────────────

class TestSelectorEquivalence(unittest.TestCase):

    def test_forced_selector_matches_direct_rule(self):
        """Un selector que siempre elige la misma regla reproduce la curva fija."""
        data = make_synth_data(300)
        menu = ["buy_hold", "sma_100", "momentum_63", "cash"]
        rule = "sma_100"

        # Curva directa en el motor diario.
        direct = evaluate_fixed_rule(data, rule, cost_bps=10, initial_capital=10_000)

        # Selector obligado: todas las semanas eligen el índice de `rule`.
        weeks = calendar_weeks(data.index)
        forced_actions = [menu.index(rule)] * len(weeks)
        sel = evaluate_selector(data, menu, forced_actions, cost_bps=10,
                                initial_capital=10_000, fallback_rule=rule)

        self.assertAlmostEqual(sel["net_return_pct"], direct["net_return_pct"], places=6)
        self.assertAlmostEqual(sel["final_equity"], direct["final_equity"], places=2)
        # El selector puede tener una operación extra de liquidación de fin de
        # semana vs. el motor diario; la curva de equity debe coincidir.
        self.assertLessEqual(abs(sel["n_trades"] - direct["n_trades"]), 1)


# ─────────────────────────────────────────────
# 5. Límites temporales train/test
# ─────────────────────────────────────────────

class TestTemporalSplits(unittest.TestCase):

    def test_folds_do_not_overlap(self):
        """Train y test de cada fold no se solapan y respetan el orden."""
        data = make_synth_data(1500, start="2013-01-01")
        folds = make_walk_forward_folds(data, first_test_year=2016)

        self.assertGreater(len(folds), 0)
        for fold in folds:
            year = fold["year"]
            train, test = fold["train"], fold["test"]
            # Train termina antes del año de prueba.
            self.assertLess(train.index[-1], pd.Timestamp(year, 1, 1))
            # Test empieza el 1 de enero del año de prueba.
            self.assertEqual(test.index[0].year, year)
            self.assertGreaterEqual(test.index[0], pd.Timestamp(year, 1, 1))
            # Sin solapamiento.
            self.assertTrue(train.index.intersection(test.index).empty)

    def test_variant_selection_uses_only_train(self):
        """La selección de variantes solo usa datos del bloque de train."""
        data = make_synth_data(1200, start="2013-01-01")
        folds = make_walk_forward_folds(data, first_test_year=2016)
        fold = folds[0]
        year = fold["year"]

        # Modificar TODO el año de prueba: la selección no debe cambiar.
        sel_before = select_variants(fold["train"], data, cost_bps=10,
                                     initial_capital=10_000)

        data_mod = data.copy()
        test_mask = data.index.year == year
        ratio = 3.0   # triplica el precio del año de prueba
        for col in ("Open", "High", "Low", "Close"):
            data_mod.loc[test_mask, col] *= ratio

        sel_after = select_variants(fold["train"], data_mod, cost_bps=10,
                                    initial_capital=10_000)

        self.assertEqual(sel_before["best_sma"], sel_after["best_sma"])
        self.assertEqual(sel_before["best_momentum"], sel_after["best_momentum"])


# ─────────────────────────────────────────────
# Extras: entorno semanal y validación de CSV
# ─────────────────────────────────────────────

class TestWeeklyEnv(unittest.TestCase):

    def test_env_steps_cover_all_sessions(self):
        """Las semanas del entorno cubren todas las sesiones sin huecos."""
        data = make_synth_data(200)
        menu = ["buy_hold", "sma_100", "momentum_63", "cash"]
        env = WeeklySelectorEnv(data, menu, cost_bps=10)

        covered = [i for week in env.weeks for i in week]
        self.assertEqual(covered, list(range(len(data))))

    def test_env_reward_is_log_equity_ratio(self):
        """La recompensa es log(equity_final/equity_inicial) de la semana."""
        data = make_synth_data(120)
        menu = ["buy_hold", "sma_100", "momentum_63", "cash"]
        env = WeeklySelectorEnv(data, menu, cost_bps=10)

        obs, _ = env.reset()
        # Forzar buy & hold: la recompensa debe ser log del ratio de equity.
        week = env.weeks[0]
        ref_i = week[0] - 1
        eq_inicial = env.initial_capital if ref_i < 0 else \
            env._engine.portfolio.cash + env._engine.portfolio.shares * \
            float(data["Close"].iloc[ref_i])

        obs, reward, terminated, truncated, info = env.step(0)  # buy_hold
        eq_final = info["equity"]
        self.assertAlmostEqual(reward, np.log(eq_final / eq_inicial), places=10)


class TestCSVValidation(unittest.TestCase):

    def test_load_and_validate_ok(self):
        data = make_synth_data(50)
        path = write_csv(data)
        try:
            loaded = load_and_validate(path)
            self.assertEqual(len(loaded), 50)
            self.assertTrue(loaded.index.is_monotonic_increasing)
        finally:
            os.remove(path)

    def test_load_rejects_unsorted(self):
        data = make_synth_data(30).iloc[::-1]
        path = write_csv(data)
        try:
            with self.assertRaises(ValueError):
                load_and_validate(path)
        finally:
            os.remove(path)

    def test_load_rejects_nan(self):
        data = make_synth_data(30)
        data.iloc[5, 0] = np.nan
        path = write_csv(data)
        try:
            with self.assertRaises(ValueError):
                load_and_validate(path)
        finally:
            os.remove(path)


class TestSimpleChoice(unittest.TestCase):

    def test_fallback_when_insufficient_history(self):
        """Con menos de 8 semanas cerradas usa la regla fija de train."""
        menu = ["buy_hold", "sma_100", "momentum_63", "cash"]
        ref_eq = {name: [100.0] * 20 for name in menu}
        weeks = [[i] for i in range(20)]
        chosen, reason = _simple_choice(menu, ref_eq, weeks, 3, "buy_hold", "cash")
        self.assertEqual(chosen, "cash")
        self.assertEqual(reason, "fallback_train")

    def test_tie_keeps_active(self):
        """En empate de puntajes mantiene la estrategia activa."""
        menu = ["buy_hold", "sma_100", "momentum_63", "cash"]
        ref_eq = {name: [100.0] * 20 for name in menu}   # todas con retorno 0
        weeks = [[i] for i in range(20)]
        chosen, reason = _simple_choice(menu, ref_eq, weeks, 10, "momentum_63", "cash")
        self.assertEqual(chosen, "momentum_63")
        self.assertEqual(reason, "tie_keep_active")


if __name__ == "__main__":
    unittest.main()