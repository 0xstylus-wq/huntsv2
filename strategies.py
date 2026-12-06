"""
╔═══════════════════════════════════════════════════════════════╗
║  ESTRATEGIAS DEL SELECTOR SEMANAL                              ║
║                                                               ║
║  Cuatro reglas que devuelven un objetivo común LONG o CASH:   ║
║    - Buy & Hold : siempre LONG                                ║
║    - SMA        : LONG si el cierre supera su media móvil     ║
║    - Momentum   : LONG si el retorno de las últimas N          ║
║                   sesiones es positivo                        ║
║    - Efectivo   : siempre CASH                                ║
║                                                               ║
║  Cada estrategia recibe un DataFrame OHLC y devuelve una       ║
║  Serie booleana (True = LONG) alineada con el índice. La      ║
║  señal del día t usa solo información hasta el cierre de t;    ║
║  la ejecución ocurre en la apertura siguiente (motor).         ║
╚═══════════════════════════════════════════════════════════════╝

Nombres canónicos usados por el selector y los experimentos:
    "buy_hold", "cash", "sma_<n>", "momentum_<n>"
"""

from __future__ import annotations

import pandas as pd

from comparison_env import CASH, LONG


# ─────────────────────────────────────────────
# Señales (booleanas por sesión)
# ─────────────────────────────────────────────

def buy_hold_signal(data: pd.DataFrame) -> pd.Series:
    """Siempre LONG."""
    return pd.Series(True, index=data.index)


def cash_signal(data: pd.DataFrame) -> pd.Series:
    """Siempre CASH."""
    return pd.Series(False, index=data.index)


def sma_signal(data: pd.DataFrame, period: int) -> pd.Series:
    """LONG si el cierre supera la SMA de `period` sesiones.

    Las primeras `period-1` sesiones (media no definida) son CASH.
    """
    if period < 2:
        raise ValueError("El período de la SMA debe ser >= 2")
    close = data["Close"]
    sma = close.rolling(period).mean()
    return (close > sma).fillna(False)


def momentum_signal(data: pd.DataFrame, lookback: int) -> pd.Series:
    """LONG si el retorno acumulado de las últimas `lookback` sesiones es positivo.

    Las primeras `lookback` sesiones son CASH.
    """
    if lookback < 1:
        raise ValueError("El lookback del momentum debe ser >= 1")
    close = data["Close"]
    mom = close / close.shift(lookback) - 1.0
    return (mom > 0).fillna(False)


# ─────────────────────────────────────────────
# Catálogo de variantes y menú fijo
# ─────────────────────────────────────────────

SMA_VARIANTS = (100, 150, 200)        # sesiones
MOMENTUM_VARIANTS = (21, 63, 126)     # sesiones


def variant_signal(name: str, data: pd.DataFrame) -> pd.Series:
    """Señal de una variante por nombre canónico."""
    if name == "buy_hold":
        return buy_hold_signal(data)
    if name == "cash":
        return cash_signal(data)
    if name.startswith("sma_"):
        return sma_signal(data, int(name.split("_", 1)[1]))
    if name.startswith("momentum_"):
        return momentum_signal(data, int(name.split("_", 1)[1]))
    raise KeyError(f"Variante desconocida: {name}")


def all_variant_names() -> list[str]:
    """Todas las variantes evaluables en la ventana de train."""
    return (
        ["buy_hold"]
        + [f"sma_{n}" for n in SMA_VARIANTS]
        + [f"momentum_{n}" for n in MOMENTUM_VARIANTS]
        + ["cash"]
    )


def menu_names() -> list[str]:
    """El menú de 4 estrategias del selector (Discrete(4)).

    Orden fijo: 0=buy_hold, 1=sma_200, 2=momentum_63, 3=cash.
    Las variantes concretas de sma/momentum se fijan en train y se
    registran; los índices del menú son estables entre ventanas.
    """
    return ["buy_hold", "sma_200", "momentum_63", "cash"]


def signal_to_target(sig: pd.Series) -> str:
    """Convierte una señal booleana puntual en objetivo LONG/CASH."""
    return LONG if bool(sig) else CASH


# ─────────────────────────────────────────────
# Fábrica de target_fn para el motor diario
# ─────────────────────────────────────────────

def make_target_fn(name: str, data: pd.DataFrame):
    """Devuelve target_fn(i) -> LONG|CASH para el ComparisonEnv.

    `i` es el índice de la última vela cerrada; la señal se precalcula
    sobre todo el bloque y se indexa sin mirar el futuro (la señal en i
    solo usa datos <= i).
    """
    sig = variant_signal(name, data)
    values = sig.values

    def target_fn(i: int) -> str:
        return LONG if bool(values[i]) else CASH

    return target_fn