"""
╔═══════════════════════════════════════════════════════════════╗
║  SELECTOR SEMANAL DE ESTRATEGIAS PARA SPY                      ║
║                                                               ║
║  Pregunta: ¿cambiar de estrategia según el contexto agrega     ║
║  valor neto frente a mantener una regla fija?                  ║
║                                                               ║
║  Diseño walk-forward por año de prueba (2016..2025):           ║
║    - Train : 3 años previos completos.                         ║
║    - Selección de variantes: los últimos 12 meses del train,    ║
║      comparando SMA(100/150/200) y Momentum(21/63/126) con el   ║
║      mismo motor, capital, fechas y costos.                    ║
║    - Menú de 4 estrategias fijado ANTES del primer día test:   ║
║      buy_hold + mejor SMA + mejor momentum + cash.             ║
║    - Test : año de prueba completo, fuera de muestra.          ║
║                                                               ║
║  Selectores evaluados en test (misma cartera, capital,         ║
║  sesiones y costos):                                           ║
║    - Las 4 reglas fijas del menú + la mejor regla fija elegida ║
║      en train (referencias).                                   ║
║    - Selector simple: mayor retorno neto compuesto de las      ║
║      últimas 8 semanas cerradas, medido en carteras de          ║
║      referencia separadas; fallback = mejor regla fija train.  ║
║    - PPO (semillas configurables) sobre entorno Gymnasium      ║
║      semanal con Discrete(4), MLP [32,32].                     ║
╚═══════════════════════════════════════════════════════════════╝

Uso:
    python weekly_selector.py --data data/spy_2011_2025-12-31.csv \
        --first-test-year 2016 --end 2025-12-31 --seeds 11 29 47 \
        --timesteps 4096 --cost-bps 10 --output data/weekly_selector_2016_2025.json

Compatibilidad: `python walk_forward.py` sigue funcionando igual.
"""

from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd

from comparison_env import (
    CASH, LONG, ComparisonEnv, calendar_weeks, compute_metrics, csv_sha256,
    load_and_validate, make_walk_forward_folds,
)
from strategies import (
    SMA_VARIANTS, MOMENTUM_VARIANTS, variant_signal,
)

# Calentamiento máximo de indicadores: SMA 200 -> 199 sesiones previas.
MAX_WARMUP_SESSIONS = 200


# ═══════════════════════════════════════════════════════════════
# Helpers de ejecución sobre un bloque con warmup
# ═══════════════════════════════════════════════════════════════

def _block_with_warmup(block: pd.DataFrame, full_data: pd.DataFrame) -> pd.DataFrame:
    """Concatena hasta MAX_WARMUP_SESSIONS previas al inicio de `block`.

    Las señales se calculan sobre el bloque completo (con warmup); la
    evaluación del motor corre solo desde el inicio de `block`, pero todas
    las variantes comparten fechas, capital y costos.
    """
    start = block.index[0]
    prior = full_data.loc[:start - pd.Timedelta(days=1)].iloc[-MAX_WARMUP_SESSIONS:]
    if len(prior):
        return pd.concat([prior, block])
    return block


def _run_variant_on(data: pd.DataFrame, name: str, cost_bps: float,
                    initial_capital: float) -> dict:
    """Corre una variante fija en el motor diario; métricas netas + turnover."""
    sig = variant_signal(name, data).values.astype(bool)

    def target_fn(i: int) -> str:
        return LONG if bool(sig[i]) else CASH

    env = ComparisonEnv(data, cost_bps=cost_bps, initial_capital=initial_capital)
    result = env.run(target_fn, strategy_name=name)
    m = compute_metrics(result.equity_curve())
    turnover = int(np.abs(np.diff(sig.astype(int))).sum())
    return {
        "name": name,
        "net_return_pct": m["total_return_pct"],
        "sharpe": m["sharpe"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "n_trades": result.n_trades,
        "turnover_flips": turnover,
        "costs_paid": round(result.total_costs_paid, 2),
    }


def _pick_best(candidates: list[dict]) -> dict:
    """Mayor retorno neto; empate (1e-9) -> menor drawdown; luego menor turnover."""
    return sorted(
        candidates,
        key=lambda r: (-round(r["net_return_pct"], 9), r["max_drawdown_pct"],
                       r["turnover_flips"]),
    )[0]


# ═══════════════════════════════════════════════════════════════
# 1. SELECCIÓN DE VARIANTES EN LA VENTANA DE TRAIN
# ═══════════════════════════════════════════════════════════════

def select_variants(train_block: pd.DataFrame, full_data: pd.DataFrame,
                    cost_bps: float, initial_capital: float) -> dict:
    """Selecciona una variante de SMA y otra de momentum por el último año del train.

    Compara las variantes fijas con el mismo motor, capital, fechas y costos
    sobre los últimos 12 meses del bloque de train (con historia anterior para
    calentar indicadores). Guarda los resultados de TODAS las variantes.
    """
    cutoff = train_block.index[-1] - pd.DateOffset(months=12)
    eval_slice = train_block.loc[cutoff:]
    data_warm = _block_with_warmup(eval_slice, full_data)

    results_sma = [_run_variant_on(data_warm, f"sma_{n}", cost_bps, initial_capital)
                   for n in SMA_VARIANTS]
    results_mom = [_run_variant_on(data_warm, f"momentum_{n}", cost_bps, initial_capital)
                   for n in MOMENTUM_VARIANTS]

    best_sma = _pick_best(results_sma)
    best_mom = _pick_best(results_mom)

    return {
        "eval_window": [str(eval_slice.index[0].date()), str(eval_slice.index[-1].date())],
        "all_variants": {"sma": results_sma, "momentum": results_mom},
        "best_sma": best_sma["name"],
        "best_momentum": best_mom["name"],
    }


def select_best_fixed_rule(train_block: pd.DataFrame, full_data: pd.DataFrame,
                           cost_bps: float, initial_capital: float,
                           menu: list[str]) -> str:
    """Mejor regla fija del menú según el último año de train (mismo criterio)."""
    cutoff = train_block.index[-1] - pd.DateOffset(months=12)
    eval_slice = train_block.loc[cutoff:]
    data_warm = _block_with_warmup(eval_slice, full_data)

    candidates = [_run_variant_on(data_warm, name, cost_bps, initial_capital)
                  for name in menu]
    return _pick_best(candidates)["name"]


# ═══════════════════════════════════════════════════════════════
# 2. ENTORNO GYMNASIUM SEMANAL (PPO)
# ═══════════════════════════════════════════════════════════════

import gymnasium as gym
from gymnasium import spaces


class WeeklySelectorEnv(gym.Env):
    """Entorno semanal: cada step ejecuta todas las sesiones de una semana.

    - Acción Discrete(4): elige la estrategia para la próxima semana bursátil.
    - Las sesiones se agrupan por semana de calendario (ISO).
    - La decisión se toma con datos al cierre anterior a la primera sesión del
      grupo; la estrategia elegida puede actualizar su señal cada día.
    - Recompensa: log(equity_final / equity_inicial) de la semana, donde
      equity_inicial se toma al cierre inmediatamente anterior al primer fill
      posible (los costos ya están descontados en el equity del motor).

    Estado (6 variables, todas con información disponible al decidir):
      [distancia a la SMA del menú, momentum 21, momentum 63,
       volatilidad 20 sesiones, exposición actual, estrategia activa]
    """

    metadata = {"render_modes": []}

    def __init__(self, data: pd.DataFrame, menu: list[str], cost_bps: float = 10.0,
                 initial_capital: float = 10_000.0):
        super().__init__()
        # Conservar el índice temporal (necesario para semanas de calendario);
        # los accesos posicionales usan .values / .iloc explícitamente.
        self.data = data.copy()
        self.menu = list(menu)          # 4 nombres de estrategias
        self.cost_bps = cost_bps
        self.initial_capital = initial_capital

        self.action_space = spaces.Discrete(len(self.menu))
        self.observation_space = spaces.Box(
            low=-np.inf, high=np.inf, shape=(6,), dtype=np.float32)

        # Indicadores precomputados (solo miran atrás).
        close = self.data["Close"]
        rets = close / close.shift(1) - 1.0
        self._mom21 = (close / close.shift(21) - 1.0).values
        self._mom63 = (close / close.shift(63) - 1.0).values
        self._vol20 = rets.rolling(20).std().values
        closes_arr = close.values

        # SMA del menú (índice 1): la variante elegida en train.
        sma_period = int(menu[1].split("_", 1)[1]) if menu[1].startswith("sma_") else 200
        self._menu_sma_period = sma_period
        self._menu_sma = close.rolling(sma_period).mean().values

        # Señales booleanas del menú (para ejecución diaria).
        self._sigs = {name: variant_signal(name, self.data).values.astype(bool)
                      for name in menu}

        # Semanas de calendario.
        self.weeks = calendar_weeks(self.data.index)

        # Estado mutable.
        self._engine: ComparisonEnv | None = None
        self._active_idx = 0
        self._week_ptr = 0

    # ── Observación ─────────────────────────────────────────

    def _obs_at(self, i: int) -> np.ndarray:
        """Estado con información disponible al cierre de la sesión i (i>=0)."""
        if i < 0:
            return np.zeros(6, dtype=np.float32)

        close_i = float(self.data["Close"].iloc[i])
        sma_val = self._menu_sma[i]
        dist_sma = (close_i / float(sma_val) - 1.0) if pd.notna(sma_val) else 0.0

        mom21 = float(self._mom21[i]) if pd.notna(self._mom21[i]) else 0.0
        mom63 = float(self._mom63[i]) if pd.notna(self._mom63[i]) else 0.0
        vol = float(self._vol20[i]) if pd.notna(self._vol20[i]) else 0.0

        exposure = 1.0 if (self._engine is not None and self._engine.portfolio.shares > 0) else 0.0
        active = float(self._active_idx) / max(len(self.menu) - 1, 1)

        obs = np.array([dist_sma, mom21, mom63, vol * 10.0, exposure, active],
                       dtype=np.float32)
        return np.nan_to_num(np.clip(obs, -5.0, 5.0), nan=0.0, posinf=5.0, neginf=-5.0)

    # ── Ciclo de vida ───────────────────────────────────────

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        self._week_ptr = 0
        self._active_idx = 0
        self._engine = ComparisonEnv(
            self.data, cost_bps=self.cost_bps, initial_capital=self.initial_capital)
        self._set_active(self._active_idx)   # estrategia inicial: menú[0]
        return self._obs_at(-1), {}

    def _set_active(self, menu_idx: int):
        """Cambia la estrategia activa conservando la cartera (sin costos)."""
        name = self.menu[menu_idx]
        sig = self._sigs[name]
        self._active_sig = sig
        self._active_idx = menu_idx

        def target_fn(i: int) -> str:
            return LONG if bool(sig[i]) else CASH

        # set_strategy conserva cash/shares/equity; no opera ni cobra.
        self._engine.set_strategy(name, target_fn)

    def step(self, action):
        """Ejecuta todas las sesiones de la semana `self._week_ptr`."""
        if self._week_ptr >= len(self.weeks):
            raise RuntimeError("Semana fuera de rango: llamá reset()")

        week = self.weeks[self._week_ptr]
        first_i = week[0]

        # equity_inicial: cierre inmediatamente anterior al primer fill posible.
        # El primer fill posible es la apertura de la primera sesión de la semana;
        # su señal se decide con el cierre del día anterior (first_i - 1).
        ref_i = first_i - 1
        if ref_i < 0:
            equity_inicial = self._engine.initial_capital
        else:
            equity_inicial = float(self.data["Close"].iloc[ref_i]) * \
                self._engine.portfolio.shares + self._engine.portfolio.cash

        # La acción elige la estrategia para TODA la semana (cambia solo el
        # decisor; la cartera se conserva intacta).
        self._set_active(int(action))

        # Ejecutar cada sesión de la semana con las mismas reglas del motor:
        # señal al cierre t -> fill en apertura t+1 -> valor al cierre.
        self._run_week(week)

        equity_final = self._engine.portfolio.equity(
            float(self.data["Close"].iloc[week[-1]]))
        reward = float(np.log(equity_final / equity_inicial)) if equity_inicial > 0 else 0.0

        self._week_ptr += 1
        terminated = self._week_ptr >= len(self.weeks)
        truncated = False

        obs = self._obs_at(week[-1]) if not terminated else np.zeros(6, dtype=np.float32)
        info = {"equity": equity_final, "week_index": self._week_ptr - 1}
        return obs, reward, terminated, truncated, info

    def _run_week(self, week: list[int]):
        """Ejecuta las sesiones de la semana en el motor conservando estado.

        Reutiliza la lógica de ejecución de ComparisonEnv sobre el slice
        semanal con la misma cartera y reglas de sizing/costos.
        """
        eng = self._engine
        p = eng.portfolio
        opens = self.data["Open"].values
        closes = self.data["Close"].values

        for i in week:
            # Señal con la última vela cerrada (i-1); se ejecuta en apertura de i.
            sig_i = bool(self._active_sig[i - 1]) if i >= 1 else False
            target = LONG if sig_i else CASH

            open_price = float(opens[i])
            if target == LONG and p.shares <= 0:
                investment = p.cash * p.entry_fraction
                gross_cost = investment * (eng.cost_bps / 1e4)
                spend = min(investment + gross_cost, p.cash)
                inv = spend / (1 + eng.cost_bps / 1e4)
                shares = inv / open_price
                p.cash -= spend
                p.shares += shares
                eng.n_trades += 1
                eng.total_costs_paid += spend - inv
            elif target == CASH and p.shares > 0:
                proceeds = p.shares * open_price
                cost = proceeds * (eng.cost_bps / 1e4)
                p.cash += proceeds - cost
                p.shares = 0.0
                eng.n_trades += 1
                eng.total_costs_paid += cost

    def get_weekly_actions(self, model) -> list[int]:
        """Rollout determinista: devuelve la acción elegida cada semana."""
        obs, _ = self.reset()
        actions = []
        done = False
        while not done:
            a, _ = model.predict(obs, deterministic=True)
            actions.append(int(a))
            obs, r, terminated, truncated, info = self.step(int(a))
            done = terminated or truncated
        return actions


# ═══════════════════════════════════════════════════════════════
# 3. EVALUACIÓN EN TEST (cartera única del selector)
# ═══════════════════════════════════════════════════════════════

def evaluate_fixed_rule(test_data: pd.DataFrame, rule_name: str, cost_bps: float,
                        initial_capital: float) -> dict:
    """Regla fija sobre el año de prueba (referencia)."""
    sig = variant_signal(rule_name, test_data).values.astype(bool)

    def target_fn(i: int) -> str:
        return LONG if bool(sig[i]) else CASH

    env = ComparisonEnv(test_data, cost_bps=cost_bps, initial_capital=initial_capital)
    res = env.run(target_fn, strategy_name=rule_name)
    m = compute_metrics(res.equity_curve())
    return {
        "strategy": rule_name,
        "net_return_pct": m["total_return_pct"],
        "sharpe": m["sharpe"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "n_trades": res.n_trades,
        "costs_paid": round(res.total_costs_paid, 2),
        "exposure_fraction": round(res.exposure_fraction(), 4),
        "final_equity": round(res.final_equity, 2),
    }


def evaluate_selector(test_data: pd.DataFrame, menu: list[str],
                      weekly_actions: list[int] | None, cost_bps: float,
                      initial_capital: float, fallback_rule: str) -> dict:
    """Evalúa un selector semanal sobre el año de prueba con cartera única.

    - weekly_actions=None  -> selector simple (8 semanas cerradas; fallback train).
    - weekly_actions=list  -> rollout determinista del modelo PPO.

    La estrategia elegida puede actualizar su señal cada día de la semana; las
    operaciones y costos los paga siempre la cartera del selector, nunca las
    carteras de referencia. Fin de ventana: liquidación al cierre (ComparisonEnv).
    """
    data = test_data.copy()   # conserva el índice temporal (semanas de calendario)
    eng = ComparisonEnv(data, cost_bps=cost_bps, initial_capital=initial_capital)

    weeks = calendar_weeks(data.index)
    sigs = {name: variant_signal(name, data).values.astype(bool) for name in menu}

    # Carteras de referencia separadas (solo insumos para el selector simple;
    # sus saldos NUNCA operan la cartera del selector).
    ref_equities: dict[str, list[float]] = {}
    if weekly_actions is None:
        for name in menu:
            sig = sigs[name]

            def tf(i: int, _sig=sig) -> str:
                return LONG if bool(_sig[i]) else CASH

            ref_env = ComparisonEnv(data, cost_bps=cost_bps, initial_capital=initial_capital)
            ref_res = ref_env.run(tf, strategy_name=name)
            ref_equities[name] = [r.equity_close for r in ref_res.records]

    active_name = fallback_rule if fallback_rule in sigs else menu[0]

    def set_active(name: str):
        sig = sigs[name]

        def target_fn(i: int) -> str:
            return LONG if bool(sig[i]) else CASH

        eng.set_strategy(name, target_fn)   # conserva cartera; sin costos

    weekly_log = []
    n_switches = 0
    prev_active = None

    for w_idx, week in enumerate(weeks):
        # Decisión con datos al cierre anterior a la primera sesión del grupo.
        if weekly_actions is not None:
            chosen = menu[int(weekly_actions[w_idx])] if w_idx < len(weekly_actions) else active_name
            reason = "ppo"
        else:
            chosen, reason = _simple_choice(menu, ref_equities, weeks, w_idx,
                                            active_name, fallback_rule)

        if prev_active is not None and chosen != prev_active:
            n_switches += 1
        prev_active = chosen
        set_active(chosen)

        # Ejecutar las sesiones de la semana con el motor (señal al cierre t ->
        # fill en apertura t+1 -> valor al cierre). run_step registra cada día.
        for i in week:
            eng.run_step(i)

        eq_close = eng.portfolio.equity(float(data["Close"].iloc[week[-1]]))
        weekly_log.append({
            "week": w_idx,
            "start": str(data.index[week[0]].date()),
            "end": str(data.index[week[-1]].date()),
            "strategy": chosen,
            "reason": reason,
            "equity_close": round(eq_close, 2),
        })

    # Fin de ventana: liquidación al cierre (tratamiento de ComparisonEnv).
    _liquidate_daily(eng, data, len(data) - 1)

    equity_curve = pd.Series([r.equity_close for r in eng.records], dtype=float)
    m = compute_metrics(equity_curve)

    return {
        "net_return_pct": m["total_return_pct"],
        "sharpe": m["sharpe"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "n_trades": eng.n_trades,
        "costs_paid": round(eng.total_costs_paid, 2),
        "exposure_fraction": round(sum(1 for r in eng.records if r.shares_close > 0) / len(eng.records), 4),
        "n_strategy_switches": n_switches,
        "final_equity": round(eng.portfolio.cash, 2),
        "weekly_log": weekly_log,
    }


def _simple_choice(menu: list[str], ref_equities: dict[str, list[float]],
                   weeks: list[list[int]], w_idx: int, active_name: str,
                   fallback_rule: str) -> tuple[str, str]:
    """Decisión del selector simple para la semana `w_idx`.

    Retorno neto compuesto de cada estrategia en las últimas 8 semanas ya
    cerradas (carteras de referencia). Empate -> mantener la activa. Si aún
    falta historial (< 8 semanas cerradas) -> mejor regla fija elegida en train.
    """
    if w_idx < 8:
        return fallback_rule, "fallback_train"

    end_i = weeks[w_idx - 1][-1]        # última sesión de la semana previa cerrada
    start_i = weeks[w_idx - 8][0]       # primera sesión de las 8 semanas previas
    base_i = start_i - 1                # cierre anterior a la ventana

    scores = {}
    for name in menu:
        eqs = ref_equities[name]
        base = eqs[base_i] if base_i >= 0 else eqs[0]
        scores[name] = eqs[end_i] / base - 1.0

    best_val = max(scores.values())
    tied = [k for k, v in scores.items() if abs(v - best_val) < 1e-12]
    if active_name in tied:
        return active_name, "tie_keep_active"
    # Mayor retorno; desempate determinista por orden del menú.
    return max(menu, key=lambda k: (scores[k], -menu.index(k))), "best_8w"


def _apply_target_daily(eng: ComparisonEnv, data: pd.DataFrame, i: int, target: str):
    """Orden del día i en la cartera del motor (misma regla que ComparisonEnv)."""
    p = eng.portfolio
    open_price = float(data["Open"].iloc[i])
    if target == LONG and p.shares <= 0:
        investment = p.cash * p.entry_fraction
        gross_cost = investment * (eng.cost_bps / 1e4)
        spend = min(investment + gross_cost, p.cash)
        inv = spend / (1 + eng.cost_bps / 1e4)
        shares = inv / open_price
        p.cash -= spend
        p.shares += shares
        eng.n_trades += 1
        eng.total_costs_paid += spend - inv
    elif target == CASH and p.shares > 0:
        proceeds = p.shares * open_price
        cost = proceeds * (eng.cost_bps / 1e4)
        p.cash += proceeds - cost
        p.shares = 0.0
        eng.n_trades += 1
        eng.total_costs_paid += cost


def _liquidate_daily(eng: ComparisonEnv, data: pd.DataFrame, i: int):
    """Liquidación de fin de ventana al cierre (con costo)."""
    p = eng.portfolio
    if p.shares <= 0:
        return
    close_price = float(data["Close"].iloc[i])
    proceeds = p.shares * close_price
    cost = proceeds * (eng.cost_bps / 1e4)
    p.cash += proceeds - cost
    p.shares = 0.0
    eng.n_trades += 1
    eng.total_costs_paid += cost


# ═══════════════════════════════════════════════════════════════
# 4. ENTRENAMIENTO PPO
# ═══════════════════════════════════════════════════════════════

def train_ppo_selector(train_data: pd.DataFrame, menu: list[str], cost_bps: float,
                       initial_capital: float, seed: int, timesteps: int) -> dict:
    """Entrena PPO (MLP 2x32) sobre los 3 años completos de train con el menú fijado.

    Returns: {"model", "effective_steps", "train_seconds"}
    """
    from stable_baselines3 import PPO

    env = WeeklySelectorEnv(train_data, menu, cost_bps=cost_bps,
                            initial_capital=initial_capital)

    policy_kwargs = dict(net_arch=dict(pi=[32, 32], vf=[32, 32]))
    model = PPO(
        "MlpPolicy", env,
        policy_kwargs=policy_kwargs,
        n_steps=128, batch_size=32, learning_rate=3e-4, gamma=0.97,
        seed=seed, verbose=0, device="cpu",
    )

    t0 = time.time()
    model.learn(total_timesteps=timesteps, progress_bar=False, reset_num_timesteps=True)
    elapsed = time.time() - t0

    return {
        "model": model,
        "effective_steps": int(model.num_timesteps),
        "train_seconds": round(elapsed, 1),
    }


# ═══════════════════════════════════════════════════════════════
# 5. EXPERIMENTO WALK-FORWARD COMPLETO
# ═══════════════════════════════════════════════════════════════

def run_experiment(data_path: str, first_test_year: int, end: str | None,
                   seeds: list[int], timesteps: int, cost_bps: float,
                   initial_capital: float, output_path: str) -> dict:
    """Ejecuta todo el experimento y devuelve (y guarda) el JSON de resultados."""

    print("=" * 72)
    print("  SELECTOR SEMANAL DE ESTRATEGIAS - WALK-FORWARD SPY")
    print("=" * 72)

    data = load_and_validate(data_path)
    sha = csv_sha256(data_path)
    print(f"📊 CSV: {data_path}")
    print(f"   SHA-256: {sha}")
    print(f"   Sesiones: {len(data)} ({data.index[0].date()} → {data.index[-1].date()})")

    folds = make_walk_forward_folds(data, first_test_year, end=end)
    if not folds:
        raise SystemExit("No hay folds generables con los datos/fechas dados.")

    results = {
        "experiment": "weekly_strategy_selector",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "data_file": data_path,
        "csv_sha256": sha,
        "n_sessions": len(data),
        "data_range": [str(data.index[0].date()), str(data.index[-1].date())],
        "params": {
            "first_test_year": first_test_year,
            "end": end,
            "seeds": seeds,
            "timesteps": timesteps,
            "cost_bps": cost_bps,
            "initial_capital": initial_capital,
            "train_years": 3,
            "sma_variants": list(SMA_VARIANTS),
            "momentum_variants": list(MOMENTUM_VARIANTS),
            "simple_selector_weeks": 8,
            "ppo_policy": "MLP [32, 32]",
            "ppo_n_steps": 128,
            "ppo_batch_size": 32,
            "ppo_learning_rate": 3e-4,
            "ppo_gamma": 0.97,
        },
        "folds": [],
    }

    for fold in folds:
        year = fold["year"]
        train_block = fold["train"]
        test_data = fold["test"]

        print(f"\n{'─'*72}")
        print(f"  FOLD {year}: train {train_block.index[0].date()} → "
              f"{train_block.index[-1].date()} | test {test_data.index[0].date()} → "
              f"{test_data.index[-1].date()}")
        print(f"{'─'*72}")

        # ── Selección de variantes (últimos 12 meses del train) ──
        sel = select_variants(train_block, data, cost_bps, initial_capital)
        menu = ["buy_hold", sel["best_sma"], sel["best_momentum"], "cash"]
        best_fixed = select_best_fixed_rule(train_block, data, cost_bps,
                                            initial_capital, menu)

        print("   Variantes SMA: " + ", ".join(
            f"{r['name']}={r['net_return_pct']:+.2f}%" for r in sel["all_variants"]["sma"]))
        print("   Variantes MOM: " + ", ".join(
            f"{r['name']}={r['net_return_pct']:+.2f}%" for r in sel["all_variants"]["momentum"]))
        print(f"   Menú fijado: {menu} | mejor regla fija train: {best_fixed}")

        fold_result = {
            "year": year,
            "train_range": [str(train_block.index[0].date()), str(train_block.index[-1].date())],
            "test_range": [str(test_data.index[0].date()), str(test_data.index[-1].date())],
            "variant_selection": sel,
            "menu": menu,
            "best_fixed_rule_train": best_fixed,
        }

        # ── Test: reglas fijas del menú + mejor fija elegida en train ──
        fixed_results = {}
        for name in dict.fromkeys(menu + [best_fixed]):
            key = f"fixed:{name}"
            if key not in fixed_results:
                fixed_results[key] = evaluate_fixed_rule(
                    test_data, name, cost_bps, initial_capital)
        fold_result["test_fixed_rules"] = fixed_results

        # ── Test: selector simple ──
        simple_res = evaluate_selector(test_data, menu, None, cost_bps,
                                       initial_capital, fallback_rule=best_fixed)
        fold_result["test_simple_selector"] = simple_res

        # ── Test: PPO por semilla ──
        ppo_results = []
        for seed in seeds:
            print(f"   🎓 Entrenando PPO semilla {seed} ({timesteps} pasos)...")
            trained = train_ppo_selector(train_block, menu, cost_bps,
                                         initial_capital, seed, timesteps)
            model = trained["model"]

            env_test = WeeklySelectorEnv(test_data, menu, cost_bps=cost_bps,
                                         initial_capital=initial_capital)
            actions = env_test.get_weekly_actions(model)

            ppo_res = evaluate_selector(test_data, menu, actions, cost_bps,
                                        initial_capital, fallback_rule=best_fixed)
            ppo_res["seed"] = seed
            ppo_res["effective_steps"] = trained["effective_steps"]
            ppo_res["train_seconds"] = trained["train_seconds"]
            ppo_results.append(ppo_res)
            print(f"      semilla {seed}: retorno neto {ppo_res['net_return_pct']:+.2f}% "
                  f"(pasos efectivos: {trained['effective_steps']})")

        fold_result["test_ppo_seeds"] = ppo_results
        results["folds"].append(fold_result)

    # ── Resumen agregado ──
    results["summary"] = build_summary(results)
    _print_summary(results["summary"])

    with open(output_path, "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"\n💾 Resultados guardados en: {output_path}")

    return results


def build_summary(results: dict) -> dict:
    """Mediana de las semillas por año + conteos ganados/empatados/perdidos."""
    per_year = []
    for fold in results["folds"]:
        ppo_rets = [p["net_return_pct"] for p in fold["test_ppo_seeds"]]
        simple_ret = fold["test_simple_selector"]["net_return_pct"]
        best_fixed_name = fold["best_fixed_rule_train"]
        fixed_ret = fold["test_fixed_rules"][f"fixed:{best_fixed_name}"]["net_return_pct"]

        med = float(np.median(ppo_rets)) if ppo_rets else 0.0
        per_year.append({
            "year": fold["year"],
            "ppo_median_net_return_pct": round(med, 4),
            "ppo_seed_returns_pct": {str(p["seed"]): p["net_return_pct"] for p in fold["test_ppo_seeds"]},
            "simple_selector_net_return_pct": simple_ret,
            "best_fixed_rule": best_fixed_name,
            "best_fixed_net_return_pct": fixed_ret,
            "ppo_vs_simple_pp": round(med - simple_ret, 4),
            "ppo_vs_best_fixed_pp": round(med - fixed_ret, 4),
        })

    wins = sum(1 for y in per_year if y["ppo_vs_simple_pp"] > 0.05)
    losses = sum(1 for y in per_year if y["ppo_vs_simple_pp"] < -0.05)
    ties = len(per_year) - wins - losses

    return {
        "per_year": per_year,
        "vs_simple_selector": {"wins": wins, "ties": ties, "losses": losses},
        "median_excess_vs_simple_pp": round(float(np.median(
            [y["ppo_vs_simple_pp"] for y in per_year])), 4) if per_year else 0.0,
        "median_excess_vs_best_fixed_pp": round(float(np.median(
            [y["ppo_vs_best_fixed_pp"] for y in per_year])), 4) if per_year else 0.0,
    }


def _print_summary(summary: dict):
    print(f"\n{'='*72}")
    print("  RESUMEN FUERA DE MUESTRA")
    print(f"{'='*72}")
    print(f"{'Año':<6} {'PPO mediana%':>13} {'Simple%':>9} {'Mejor fija%':>12} "
          f"{'PPO-Simple pp':>14} {'PPO-Fija pp':>12}")
    for y in summary["per_year"]:
        print(f"{y['year']:<6} {y['ppo_median_net_return_pct']:>13.2f} "
              f"{y['simple_selector_net_return_pct']:>9.2f} "
              f"{y['best_fixed_net_return_pct']:>12.2f} "
              f"{y['ppo_vs_simple_pp']:>+14.2f} {y['ppo_vs_best_fixed_pp']:>+12.2f}")
    v = summary["vs_simple_selector"]
    print(f"\nConteo PPO vs selector simple: {v['wins']} ganados / {v['ties']} empatados "
          f"/ {v['losses']} perdidos")
    print(f"Mediana del exceso PPO vs simple:     {summary['median_excess_vs_simple_pp']:+.2f} pp")
    print(f"Mediana del exceso PPO vs mejor fija: {summary['median_excess_vs_best_fixed_pp']:+.2f} pp")


# ═══════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Selector semanal de estrategias para SPY (walk-forward).")
    parser.add_argument("--data", required=True, help="CSV OHLCV diario")
    parser.add_argument("--first-test-year", type=int, required=True)
    parser.add_argument("--end", default=None, help="Fecha final YYYY-MM-DD")
    parser.add_argument("--seeds", type=int, nargs="+", default=[11])
    parser.add_argument("--timesteps", type=int, default=4096)
    parser.add_argument("--cost-bps", type=float, default=10.0)
    parser.add_argument("--initial-capital", type=float, default=10_000.0)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)

    run_experiment(
        data_path=args.data,
        first_test_year=args.first_test_year,
        end=args.end,
        seeds=args.seeds,
        timesteps=args.timesteps,
        cost_bps=args.cost_bps,
        initial_capital=args.initial_capital,
        output_path=args.output,
    )


if __name__ == "__main__":
    main()