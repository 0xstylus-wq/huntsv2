"""
╔═══════════════════════════════════════════════════════════════╗
║  COMPARISON ENV - Motor de ejecución compartido               ║
║                                                               ║
║  Motor diario reutilizable para comparar estrategias sobre    ║
║  la misma cartera: señal con la última vela cerrada,          ║
║  ejecución en la apertura siguiente y valoración al cierre.   ║
╚══════════════════════════════════════════════════════════════╝

Convenciones (idénticas para todas las estrategias evaluadas):
- La señal usa información disponible al cierre del día t.
- La orden se ejecuta en la APERTURA del día t+1.
- La cartera se valora al CIERRE de cada día.
- Sizing: una entrada destina el 95% del efectivo disponible;
  una salida liquida el 100% de la posición (misma regla que usa
  ComparisonEnv para cualquier estrategia).
- Costo proporcional (bps) sobre el valor nocional operado, por lado.
- Fin de ventana: se cierra toda posición al cierre del último día
  (liquidación forzada con costo), para que las curvas terminen en
  efectivo y sean comparables entre sí.

Las estrategias devuelven un objetivo común LONG o CASH; el motor
convierte ese objetivo en órdenes. Cambiar de estrategia entre dos
reglas que devuelven el mismo objetivo NO genera compraventa: la
cartera (efectivo, posición y valor) se conserva intacta.

API principal:
    env = ComparisonEnv(data, cost_bps=10)
    env.set_strategy("sma_200", target_fn)   # conserva cartera al cambiar
    result = env.run()                       # ejecuta todas las sesiones
    result.equity_curve / metrics(result)
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

# ─────────────────────────────────────────────
# Objetivos comunes de las estrategias
# ─────────────────────────────────────────────

LONG = "LONG"   # exposición al activo (95% del efectivo en la entrada)
CASH = "CASH"   # sin posición


# ─────────────────────────────────────────────
# Carga y validación de datos
# ─────────────────────────────────────────────

REQUIRED_COLUMNS = ("Open", "High", "Low", "Close")


def load_and_validate(path: str, keep_volume: bool = False) -> pd.DataFrame:
    """Carga un CSV OHLCV diario y lo valida.

    Reglas de validación (fallan con ValueError si no se cumplen):
    - Columnas Open/High/Low/Close presentes.
    - Índice temporal, estrictamente creciente y sin duplicados.
    - Sin NaN en OHLC; precios positivos.
    - High >= Low; Close dentro de [min(Low,Open), max(High,Open)] con
      tolerancia pequeña (redondeos de la fuente de datos).

    Args:
        path: Ruta al CSV.
        keep_volume: Si True y existe columna Volume, la conserva en el resultado.

    Returns:
        DataFrame indexado por Timestamps con columnas Open/High/Low/Close
        (y Volume si keep_volume=True y la columna existe).
    """
    df = pd.read_csv(path)

    # Aceptar índice nombrado o primera columna como fecha
    if "Date" in df.columns:
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.set_index("Date")
    else:
        first = df.columns[0]
        df.index = pd.to_datetime(df[first])
        df = df.drop(columns=[first])

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas OHLC en {path}: {missing}")

    cols_to_keep = list(REQUIRED_COLUMNS)
    has_volume = "Volume" in df.columns
    if keep_volume and has_volume:
        cols_to_keep.append("Volume")

    df = df[cols_to_keep].astype(float)

    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("El índice del CSV debe ser una fecha")
    if df.index.duplicated().any():
        raise ValueError("Fechas duplicadas en el CSV")
    if not df.index.is_monotonic_increasing:
        raise ValueError("El CSV no está ordenado por fecha creciente")
    if df.isna().any().any():
        raise ValueError("Hay valores NaN en OHLC")
    if (df <= 0).any().any():
        raise ValueError("Hay precios no positivos en OHLC")

    tol = 1e-6
    bad_hl = df["High"] < df["Low"] - tol * df["Close"]
    if bad_hl.any():
        raise ValueError("Hay velas con High < Low")
    outside = (df["Close"] > df[["High", "Open"]].max(axis=1) + tol * df["Close"]) | (
        df["Close"] < df[["Low", "Open"]].min(axis=1) - tol * df["Close"]
    )
    if outside.any():
        raise ValueError("Hay cierres fuera del rango de la vela")

    return df


def csv_sha256(path: str) -> str:
    """SHA-256 del archivo CSV (trazabilidad del experimento)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ─────────────────────────────────────────────
# Cartera (estado compartido del selector)
# ─────────────────────────────────────────────

@dataclass
class PortfolioState:
    """Estado de la cartera del selector.

    Se conserva intacto al cambiar de estrategia: efectivo, posición y
    valor se heredan por la nueva regla sin generar operaciones.
    """

    cash: float = 0.0
    shares: float = 0.0           # unidades del activo en cartera
    cost_bps: float = 10.0        # costo por lado, puntos básicos (10 bps)
    entry_fraction: float = 0.95  # % del efectivo destinado a una entrada

    def equity(self, price_close: float) -> float:
        return self.cash + self.shares * price_close


# ─────────────────────────────────────────────
# Registro diario y resultado
# ─────────────────────────────────────────────

@dataclass
class DayRecord:
    date: pd.Timestamp
    open: float
    close: float
    target: str                   # objetivo vigente tras la ejecución del día
    strategy_name: str            # estrategia activa ese día
    executed: bool                # hubo operación en esta sesión
    trade_side: str | None        # "BUY" / "SELL" / None
    fill_price: float | None      # apertura donde se ejecutó (si operó)
    cost_paid: float              # costo pagado en la apertura (0 si no operó)
    equity_close: float           # valor de cartera al cierre
    cash_close: float
    shares_close: float
    fill_reason: str = ""         # motivo del fill: "signal", "stop_gap", "stop_intradiary", "eod_liquidation"


@dataclass
class FillRecord:
    """Registro detallado de cada ejecución (fill) para auditoría."""
    date: pd.Timestamp
    side: str                     # "BUY" / "SELL"
    fill_type: str                # "open_signal", "stop_gap", "stop_intradiary", "eod_liquidation"
    reference_price: float        # precio de referencia usado (apertura o stop)
    simulated_price: float        # precio simulado final (con deslizamiento si aplica)
    shares: float                 # cantidad operada
    cost_paid: float              # costo pagado en este fill
    reason: str                   # motivo legible del fill


@dataclass
class ComparisonResult:
    records: list[DayRecord] = field(default_factory=list)
    initial_capital: float = 0.0
    final_equity: float = 0.0     # tras la liquidación de fin de ventana
    n_trades: int = 0
    total_costs_paid: float = 0.0
    fills: list[FillRecord] = field(default_factory=list)  # registro detallado de ejecuciones

    def equity_curve(self) -> pd.Series:
        """Curva de equity al cierre (el último punto incluye la liquidación)."""
        if not self.records:
            return pd.Series(dtype=float)
        values = [r.equity_close for r in self.records]
        dates = [r.date for r in self.records]
        # El registro del último día ya refleja la posición antes de liquidar;
        # reemplazamos el último valor por el equity final liquidado.
        values[-1] = self.final_equity
        return pd.Series(values, index=dates, dtype=float)

    def exposure_fraction(self) -> float:
        """Fracción de sesiones cerradas con posición abierta."""
        if not self.records:
            return 0.0
        invested = sum(1 for r in self.records if r.shares_close > 0)
        return invested / len(self.records)

    def n_strategy_switches(self) -> int:
        """Veces que cambió la estrategia activa entre sesiones."""
        switches = 0
        prev = None
        for r in self.records:
            if prev is not None and r.strategy_name != prev:
                switches += 1
            prev = r.strategy_name
        return switches


def compute_metrics(equity: pd.Series, periods_per_year: int = 252) -> dict:
    """Métricas estándar sobre una curva de equity al cierre.

    A04-08 FIX: Emite BOTH `"sharpe"` (legacy contract used by existing tests and
    the strategy_spec pipeline) AND `"sharpe_ratio"` (the contract expected by the
    multi-agent orchestrator and newer reports), so a single value reaches every
    caller without loss. Undefined Sharpe is reported as None, never a fictitious 0.
    """
    eq = np.asarray(equity.values, dtype=float)
    if len(eq) < 2:
        return {"total_return_pct": 0.0, "sharpe": None, "sharpe_ratio": None,
                "max_drawdown_pct": 0.0}

    total_return = (eq[-1] / eq[0]) - 1.0
    rets = np.diff(eq) / eq[:-1]
    std = float(np.std(rets))
    sharpe = float(np.mean(rets) / std * np.sqrt(periods_per_year)) if std > 0 else None

    roll_max = np.maximum.accumulate(eq)
    dd = (eq - roll_max) / roll_max
    max_dd = float(abs(dd.min()))

    sharpe_rounded = round(sharpe, 4) if sharpe is not None else None
    return {
        "total_return_pct": round(total_return * 100, 4),
        "sharpe": sharpe_rounded,          # legacy key (backward compatible)
        "sharpe_ratio": sharpe_rounded,   # new contract key (A04-08)
        "max_drawdown_pct": round(max_dd * 100, 4),
    }


# ─────────────────────────────────────────────
# Motor de ejecución diario
# ─────────────────────────────────────────────

class ComparisonEnv:
    """Motor diario para evaluar reglas LONG/CASH sobre una sola cartera.

    Uso con estrategia fija:
        env = ComparisonEnv(data, cost_bps=10)
        result = env.run(target_fn, strategy_name="sma_200")

    Uso con selector (cambio de estrategia intra-rutina):
        env.set_strategy("buy_hold", fn_bh)   # conserva la cartera
        ...env.run()...                       # decide por sesión

    Soporte de stops (opcional):
        stop_cfg = StopConfig(fraction=0.02, slippage_bps=5)
        env = ComparisonEnv(data, cost_bps=10, stop_config=stop_cfg)
        result = env.run(target_fn_with_stops, strategy_name="sma_200_stop")
    """

    def __init__(self, data: pd.DataFrame, cost_bps: float = 10.0,
                 initial_capital: float = 10_000.0, entry_fraction: float = 0.95,
                 stop_config: "StopConfig | None" = None):
        if not isinstance(data.index, pd.DatetimeIndex):
            raise ValueError("data debe estar indexada por fecha")
        self.data = data
        self.cost_bps = float(cost_bps)
        self.initial_capital = float(initial_capital)
        self.stop_config = stop_config  # None = stops desactivados (paridad con motor original)

        # Estado de la cartera (única para todas las estrategias del selector).
        self.portfolio = PortfolioState(
            cash=initial_capital, shares=0.0,
            cost_bps=self.cost_bps, entry_fraction=entry_fraction,
        )

        self.strategy_name: str | None = None
        self._target_fn: Callable[[int], str] | None = None
        self.records: list[DayRecord] = []
        self.fills: list[FillRecord] = []  # registro detallado de ejecuciones
        self.n_trades = 0
        self.total_costs_paid = 0.0

        # Estado interno para stops (posición abierta y precio de entrada)
        self._position_open_price: float | None = None

    # ── Gestión de estrategia ────────────────────────────────

    def set_strategy(self, name: str, target_fn: Callable[[int], str]) -> None:
        """Cambia la estrategia activa conservando efectivo/posición/valor.

        No genera ninguna operación ni costo: solo cambia quién decide el
        objetivo a partir de ahora. `target_fn(i)` recibe el índice de la
        última vela cerrada y devuelve LONG o CASH.
        """
        if not callable(target_fn):
            raise TypeError("target_fn debe ser callable(i) -> LONG|CASH")
        self.strategy_name = name
        self._target_fn = target_fn

    # ── Ejecución de órdenes con soporte de stops ───────────

    def _execute_buy(self, i: int, reason: str = "signal") -> tuple[bool, float, float]:
        """Ejecuta una compra en la apertura del día i.

        Returns: (executed, fill_price, cost_paid)
        """
        p = self.portfolio
        open_price = float(self.data["Open"].iloc[i])

        investment = p.cash * p.entry_fraction
        gross_cost = investment * (self.cost_bps / 1e4)
        spend = investment + gross_cost
        if spend > p.cash:                      # salvaguarda numérica
            spend = p.cash
            investment = spend / (1 + self.cost_bps / 1e4)
            gross_cost = spend - investment
        shares = investment / open_price
        p.cash -= spend
        p.shares += shares

        # Registrar precio de entrada para stops
        self._position_open_price = open_price

        self.n_trades += 1
        self.total_costs_paid += gross_cost

        fill = FillRecord(
            date=self.data.index[i], side="BUY", fill_type=f"open_{reason}",
            reference_price=open_price, simulated_price=open_price,
            shares=shares, cost_paid=gross_cost, reason=reason,
        )
        self.fills.append(fill)

        return True, open_price, gross_cost

    def _execute_sell(self, i: int, price: float, fill_type: str, reason: str) -> tuple[bool, float, float]:
        """Ejecuta una venta al precio dado (apertura o stop).

        Args:
            i: Índice del día.
            price: Precio de ejecución (apertura o nivel de stop).
            fill_type: Tipo de fill ("open_signal", "stop_gap", "stop_intradiary").
            reason: Motivo legible.

        Returns: (executed, fill_price, cost_paid)
        """
        p = self.portfolio
        if p.shares <= 0:
            return False, price, 0.0

        # Capturar shares ANTES de poner la posición en cero
        shares_sold = p.shares
        
        proceeds = shares_sold * price
        gross_cost = proceeds * (self.cost_bps / 1e4)
        p.cash += proceeds - gross_cost
        p.shares = 0.0

        # Limpiar estado de stop
        self._position_open_price = None

        self.n_trades += 1
        self.total_costs_paid += gross_cost

        fill = FillRecord(
            date=self.data.index[i], side="SELL", fill_type=fill_type,
            reference_price=price, simulated_price=price,
            shares=shares_sold, cost_paid=gross_cost, reason=reason,
        )
        self.fills.append(fill)

        return True, price, gross_cost

    def _check_stop(self, i: int) -> tuple[bool, float | None, str]:
        """Verifica si el stop se activó en el día i.

        Returns: (stop_triggered, stop_price, fill_type)
            - Si la apertura está por debajo del stop: usa la apertura (gap down).
            - Si el mínimo toca el stop durante la sesión: usa el nivel del stop.
        """
        if self.stop_config is None or self._position_open_price is None:
            return False, None, ""

        stop_level = self._position_open_price * (1 - self.stop_config.fraction)
        open_price = float(self.data["Open"].iloc[i])
        low_price = float(self.data["Low"].iloc[i])

        # Caso 1: Gap down - la apertura ya está por debajo del stop
        if open_price <= stop_level:
            return True, open_price, "stop_gap"

        # Caso 2: El mínimo de la sesión toca el stop
        if low_price <= stop_level:
            return True, stop_level, "stop_intradiary"

        return False, None, ""

    def _apply_target(self, i: int, target: str) -> tuple[bool, str | None, float, float]:
        """Ejecuta en la apertura del día i la orden implícita por `target`.

        Returns: (executed, side, fill_price, cost_paid)
        """
        p = self.portfolio
        open_price = float(self.data["Open"].iloc[i])
        executed, side, cost = False, None, 0.0

        if target == LONG and p.shares <= 0:
            # Entrada: 95% del efectivo al costo de la apertura; el costo se paga aparte.
            investment = p.cash * p.entry_fraction
            gross_cost = investment * (self.cost_bps / 1e4)
            spend = investment + gross_cost
            if spend > p.cash:                      # salvaguarda numérica
                spend = p.cash
                investment = spend / (1 + self.cost_bps / 1e4)
                gross_cost = spend - investment
            shares = investment / open_price
            p.cash -= spend
            p.shares += shares

            # Registrar precio de entrada para stops
            self._position_open_price = open_price

            executed, side, cost = True, "BUY", gross_cost
            
            # Registrar el fill de compra
            self.fills.append(FillRecord(
                date=self.data.index[i], side="BUY", fill_type="open_signal",
                reference_price=open_price, simulated_price=open_price,
                shares=shares, cost_paid=gross_cost, reason="signal_entry",
            ))

        elif target == CASH and p.shares > 0:
            # Salida: liquida el 100% de la posición al costo de la apertura.
            proceeds = p.shares * open_price
            gross_cost = proceeds * (self.cost_bps / 1e4)
            
            shares_sold = p.shares
            p.cash += proceeds - gross_cost
            p.shares = 0.0
            self._position_open_price = None  # limpiar estado de stop
            
            executed, side, cost = True, "SELL", gross_cost
            
            # Registrar el fill de venta
            self.fills.append(FillRecord(
                date=self.data.index[i], side="SELL", fill_type="open_signal",
                reference_price=open_price, simulated_price=open_price,
                shares=shares_sold, cost_paid=gross_cost, reason="signal_exit",
            ))

        # LONG->LONG o CASH->CASH: no hay operación ni costo.
        self.n_trades += int(executed)
        self.total_costs_paid += cost
        return executed, side, (open_price if executed else None), cost

    def _liquidate_at_close(self, i: int) -> float:
        """Cierra la posición al cierre del último día de la ventana.

        Tratamiento de fin de ventana idéntico para todas las curvas: el
        experimento termina en efectivo puro. Devuelve el costo pagado.
        """
        p = self.portfolio
        if p.shares <= 0:
            return 0.0
        close_price = float(self.data["Close"].iloc[i])
        proceeds = p.shares * close_price
        cost = proceeds * (self.cost_bps / 1e4)
        shares_sold = p.shares
        p.cash += proceeds - cost
        p.shares = 0.0
        self._position_open_price = None

        fill = FillRecord(
            date=self.data.index[i], side="SELL", fill_type="eod_liquidation",
            reference_price=close_price, simulated_price=close_price,
            shares=shares_sold, cost_paid=cost, reason="end_of_window",
        )
        self.fills.append(fill)

        self.n_trades += 1
        self.total_costs_paid += cost
        return cost

    def _record_day(self, i: int, target: str, executed: bool, side, fill_price, cost,
                    fill_reason: str = ""):
        """Registra la sesión i con el equity al cierre (misma convención que run())."""
        closes = self.data["Close"].values
        opens = self.data["Open"].values
        equity_close = float(self.portfolio.equity(closes[i]))
        self.records.append(DayRecord(
            date=self.data.index[i], open=float(opens[i]), close=float(closes[i]),
            target=target, strategy_name=self.strategy_name or "",
            executed=executed, trade_side=side, fill_price=fill_price,
            cost_paid=cost, equity_close=equity_close,
            cash_close=self.portfolio.cash, shares_close=self.portfolio.shares,
            fill_reason=fill_reason,
        ))

    def run_step(self, i: int) -> str:
        """Ejecuta UNA sesión del bucle diario (para selectores que avanzan por semanas).

        Orden de eventos correcto:
          1. Señal al cierre anterior (i-1) → objetivo vigente
          2. Ejecutar en la apertura de i si hay orden implícita
          3. Verificar stop intradiario SOLO si no hubo venta en la apertura

        Devuelve el objetivo vigente tras la ejecución del día.
        """
        if self._target_fn is None:
            raise RuntimeError("No hay estrategia registrada")

        # ── Paso 1: Determinar objetivo con señal de i-1 ───────────────
        if i == 0:
            target = CASH      # sin historia previa no hay señal posible
        else:
            target = self._target_fn(i - 1)
            if target not in (LONG, CASH):
                raise ValueError(f"Objetivo inválido devuelto por la estrategia: {target}")

        # ── Paso 2: Ejecutar orden en la apertura de i ────────────────
        executed, side, fill_price, cost = self._apply_target(i, target)

        # ── Paso 3: Verificar stop intradiario SOLO si no se vendió ───
        if not (executed and side == "SELL"):
            stop_triggered, stop_price, fill_type = self._check_stop(i)
            if stop_triggered and self.portfolio.shares > 0:
                # El stop se activó durante la sesión: vender al precio del stop o gap
                executed2, price2, cost2 = self._execute_sell(
                    i, stop_price, fill_type, f"stop_triggered_{fill_type}"
                )
                target = CASH  # después del stop, el objetivo es efectivo
                self._record_day(i, target, executed2, "SELL", price2, cost2, 
                               fill_reason=fill_type)
                return target

        # ── Registrar el día con equity al cierre ───────────────────────
        self._record_day(i, target, executed, side, fill_price, cost)
        return target

    # ── Bucle principal ─────────────────────────────────────

    def run(self, target_fn: Callable[[int], str] | None = None,
            strategy_name: str = "custom") -> ComparisonResult:
        """Ejecuta la rutina sobre todas las sesiones de `data`.

        Args:
            target_fn: callable(i) -> LONG|CASH, donde `i` es el índice de la
                ÚLTIMA VELA CERRADA disponible al decidir (la orden se ejecuta
                en la apertura del día i+1). Si es None, usa la registrada con
                set_strategy().
            strategy_name: nombre para los registros.
        """
        if target_fn is not None:
            self.set_strategy(strategy_name, target_fn)
        if self._target_fn is None:
            raise RuntimeError("No hay estrategia: pasá target_fn o usá set_strategy()")

        n = len(self.data)
        for i in range(n):
            self.run_step(i)

        # Fin de ventana: liquidar al cierre del último día.
        self._liquidate_at_close(n - 1)

        return ComparisonResult(
            records=self.records,
            initial_capital=self.initial_capital,
            final_equity=self.portfolio.cash,
            n_trades=self.n_trades,
            total_costs_paid=self.total_costs_paid,
            fills=self.fills,
        )


# ─────────────────────────────────────────────
# Configuración de stops
# ─────────────────────────────────────────────

@dataclass
class StopConfig:
    """Configuración de stop loss para una posición larga.

    Attributes:
        fraction: Fracción del precio de entrada que representa el stop (0.02 = 2%).
        slippage_bps: Deslizamiento adicional en puntos básicos aplicado al precio de salida.
    """
    fraction: float
    slippage_bps: float = 0.0

    def __post_init__(self):
        if self.fraction <= 0 or self.fraction >= 1:
            raise ValueError("fraction debe estar en (0, 1)")
        if self.slippage_bps < 0:
            raise ValueError("slippage_bps debe ser >= 0")


# ─────────────────────────────────────────────
# Splits temporales walk-forward (reutilizables)
# ─────────────────────────────────────────────

def make_walk_forward_folds(data: pd.DataFrame, first_test_year: int,
                            end: str | None = None, train_years: int = 3):
    """Genera folds (train de N años, test de 1 año) por año de prueba.

    Para el año Y en [first_test_year, ...]:
      - train: los `train_years` años completos previos a Y.
      - test : el año Y completo (recortado en `end` si se indica).

    Returns: lista de dicts {"year", "train", "test"}; vacía si no hay datos.
    """
    end_ts = pd.Timestamp(end) if end else None
    folds = []
    year = first_test_year
    while True:
        train_start = pd.Timestamp(year - train_years, 1, 1)
        test_start = pd.Timestamp(year, 1, 1)
        test_end_incl = pd.Timestamp(year, 12, 31)

        if end_ts is not None and test_start > end_ts:
            break

        train = data.loc[train_start:test_start - pd.Timedelta(days=1)]
        test = data.loc[test_start:test_end_incl]
        if end_ts is not None:
            test = test.loc[:end_ts]

        if len(train) == 0 or len(test) == 0:
            break

        folds.append({"year": year, "train": train, "test": test})
        year += 1

    return folds


def calendar_weeks(index: pd.DatetimeIndex) -> list[list[int]]:
    """Agrupa posiciones por semana de calendario ISO.

    Returns: lista de semanas; cada semana es la lista de índices posicionales
    de sus sesiones (en orden). La primera y última semana pueden ser parciales.
    """
    iso = index.isocalendar()
    week_keys = (iso["year"].astype(int) * 100 + iso["week"].astype(int)).values
    weeks: list[list[int]] = []
    start = 0
    for i in range(1, len(index)):
        if week_keys[i] != week_keys[start]:
            weeks.append(list(range(start, i)))
            start = i
    if start < len(index):
        weeks.append(list(range(start, len(index))))
    return weeks