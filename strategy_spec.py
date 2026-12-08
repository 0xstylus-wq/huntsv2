"""
╔═══════════════════════════════════════════════════════════════╗
║  STRATEGY SPEC - Especificación JSON de estrategias           ║
║                                                               ║
║  Contrato tipado para proponer hipótesis y configuraciones.   ║
║  Python valida, calcula indicadores y ejecuta órdenes.        ║
╚══════════════════════════════════════════════════════════════╝

Ejemplo de especificación válida:
{
  "schema_version": 1,
  "entry": {"rule": "close_above_ma", "ma": "ema", "period": 100},
  "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
  "exit": {"rule": "close_below_or_equal_ma"},
  "stop": {"rule": "fixed_from_fill", "fraction": 0.02}
}

Operaciones admitidas:
- entry.rule: close_above_ma | always_long
- entry.ma: sma | ema
- entry_filter.rule: relative_volume | none
- exit.rule: close_below_or_equal_ma | never
- stop.rule: fixed_from_fill | none
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd


# ─────────────────────────────────────────────
# Esquema JSON (validación manual sin dependencias externas)
# ─────────────────────────────────────────────

SCHEMA_VERSION = 1

VALID_ENTRY_RULES = ("close_above_ma", "always_long")
VALID_MA_TYPES = ("sma", "ema")
VALID_FILTER_RULES = ("relative_volume", "none")
VALID_EXIT_RULES = ("close_below_or_equal_ma", "never")
VALID_STOP_RULES = ("fixed_from_fill", "none")


@dataclass
class SpecValidationError:
    """Error de validación con razón legible."""
    field: str
    message: str

    def __str__(self) -> str:
        return f"{self.field}: {self.message}"


def validate_spec(spec: dict[str, Any]) -> list[SpecValidationError]:
    """Valida una especificación de estrategia contra el esquema.

    Returns:
        Lista vacía si es válida; lista de errores si no lo es.
    """
    errors: list[SpecValidationError] = []

    # schema_version
    if "schema_version" not in spec:
        errors.append(SpecValidationError("schema_version", "Campo requerido faltante"))
    elif spec["schema_version"] != SCHEMA_VERSION:
        errors.append(SpecValidationError(
            "schema_version", f"Debe ser {SCHEMA_VERSION}, recibido {spec['schema_version']}"))

    # entry (requerido)
    if "entry" not in spec:
        errors.append(SpecValidationError("entry", "Campo requerido faltante"))
    else:
        entry = spec["entry"]
        if not isinstance(entry, dict):
            errors.append(SpecValidationError("entry", "Debe ser un objeto"))
        else:
            if "rule" not in entry:
                errors.append(SpecValidationError("entry.rule", "Campo requerido faltante"))
            elif entry["rule"] not in VALID_ENTRY_RULES:
                errors.append(SpecValidationError(
                    "entry.rule", f"Debe ser uno de {VALID_ENTRY_RULES}"))

            if entry.get("rule") == "close_above_ma":
                if "ma" not in entry:
                    errors.append(SpecValidationError("entry.ma", "Requerido para close_above_ma"))
                elif entry["ma"] not in VALID_MA_TYPES:
                    errors.append(SpecValidationError(
                        "entry.ma", f"Debe ser uno de {VALID_MA_TYPES}"))

                if "period" not in entry:
                    errors.append(SpecValidationError("entry.period", "Requerido para close_above_ma"))
                elif not isinstance(entry["period"], int) or entry["period"] < 2:
                    errors.append(SpecValidationError(
                        "entry.period", "Debe ser un entero >= 2"))

    # exit (requerido)
    if "exit" not in spec:
        errors.append(SpecValidationError("exit", "Campo requerido faltante"))
    else:
        exit_ = spec["exit"]
        if not isinstance(exit_, dict):
            errors.append(SpecValidationError("exit", "Debe ser un objeto"))
        else:
            if "rule" not in exit_:
                errors.append(SpecValidationError("exit.rule", "Campo requerido faltante"))
            elif exit_["rule"] not in VALID_EXIT_RULES:
                errors.append(SpecValidationError(
                    "exit.rule", f"Debe ser uno de {VALID_EXIT_RULES}"))

    # entry_filter (opcional, default none)
    if "entry_filter" in spec:
        filt = spec["entry_filter"]
        if not isinstance(filt, dict):
            errors.append(SpecValidationError("entry_filter", "Debe ser un objeto"))
        else:
            if "rule" not in filt:
                errors.append(SpecValidationError("entry_filter.rule", "Campo requerido faltante"))
            elif filt["rule"] not in VALID_FILTER_RULES:
                errors.append(SpecValidationError(
                    "entry_filter.rule", f"Debe ser uno de {VALID_FILTER_RULES}"))

            if filt.get("rule") == "relative_volume":
                if "lookback" not in filt:
                    errors.append(SpecValidationError(
                        "entry_filter.lookback", "Requerido para relative_volume"))
                elif not isinstance(filt["lookback"], int) or filt["lookback"] < 1:
                    errors.append(SpecValidationError(
                        "entry_filter.lookback", "Debe ser un entero >= 1"))

                if "minimum" not in filt:
                    errors.append(SpecValidationError(
                        "entry_filter.minimum", "Requerido para relative_volume"))
                elif not isinstance(filt["minimum"], (int, float)) or filt["minimum"] <= 0:
                    errors.append(SpecValidationError(
                        "entry_filter.minimum", "Debe ser un número > 0"))

    # stop (opcional, default none)
    if "stop" in spec:
        stop = spec["stop"]
        if not isinstance(stop, dict):
            errors.append(SpecValidationError("stop", "Debe ser un objeto"))
        else:
            if "rule" not in stop:
                errors.append(SpecValidationError("stop.rule", "Campo requerido faltante"))
            elif stop["rule"] not in VALID_STOP_RULES:
                errors.append(SpecValidationError(
                    "stop.rule", f"Debe ser uno de {VALID_STOP_RULES}"))

            if stop.get("rule") == "fixed_from_fill":
                if "fraction" not in stop:
                    errors.append(SpecValidationError(
                        "stop.fraction", "Requerido para fixed_from_fill"))
                elif not isinstance(stop["fraction"], (int, float)) or \
                     not (0 < stop["fraction"] < 1):
                    errors.append(SpecValidationError(
                        "stop.fraction", "Debe ser un número en (0, 1)"))

    return errors


def spec_to_dict(spec: dict[str, Any]) -> str:
    """Convierte una especificación a JSON canónico (ordenado, sin espacios)."""
    return json.dumps(spec, sort_keys=True, separators=(",", ":"))


def canonical_spec_id(spec: dict[str, Any]) -> str:
    """ID canónico determinista basado en el contenido de la especificación."""
    import hashlib
    canon = spec_to_dict(spec)
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


# ─────────────────────────────────────────────
# Cálculo de indicadores y señales
# ─────────────────────────────────────────────

def compute_ma(close: pd.Series, ma_type: str, period: int) -> pd.Series:
    """Calcula SMA o EMA según el tipo especificado."""
    if ma_type == "sma":
        return close.rolling(period).mean()
    elif ma_type == "ema":
        return close.ewm(span=period, adjust=False).mean()
    else:
        raise ValueError(f"Tipo de media desconocido: {ma_type}")


def compute_relative_volume(volume: pd.Series, lookback: int) -> pd.Series:
    """Calcula el volumen relativo: volumen actual / media de las últimas `lookback` ruedas.

    El denominador EXCLUYE la rueda actual (usa solo las N ruedas anteriores).
    La primera rueda - lookback+1 sesiones tiene NaN (media no definida).
    
    Ejemplo con lookback=2:
        rel_vol[0] = NaN  (no hay suficientes ruedas previas)
        rel_vol[1] = NaN  (solo 1 rueda previa, necesita 2)
        rel_vol[2] = volume[2] / mean(volume[0:2])
    """
    if lookback < 1:
        raise ValueError("lookback debe ser >= 1")
    
    # Desplazar la serie una posición para excluir el día actual del denominador
    # y luego calcular la media móvil de las N ruedas anteriores
    volume_shifted = volume.shift(1)
    ma_volume = volume_shifted.rolling(lookback).mean()
    
    return volume / ma_volume


def compute_entry_signal(spec: dict[str, Any], data: pd.DataFrame) -> pd.Series:
    """Calcula la señal de entrada booleana según la especificación.

    Returns:
        Serie booleana donde True = señal de entrada activa.
    """
    entry = spec["entry"]
    close = data["Close"]

    if entry["rule"] == "always_long":
        return pd.Series(True, index=data.index)

    elif entry["rule"] == "close_above_ma":
        ma = compute_ma(close, entry["ma"], entry["period"])
        signal = (close > ma).fillna(False)
        return signal

    else:
        raise ValueError(f"Regla de entrada desconocida: {entry['rule']}")


def compute_exit_signal(spec: dict[str, Any], data: pd.DataFrame) -> pd.Series:
    """Calcula la señal de salida booleana según la especificación.

    Returns:
        Serie booleana donde True = señal de salida activa.
    """
    exit_ = spec["exit"]

    if exit_["rule"] == "never":
        return pd.Series(False, index=data.index)

    elif exit_["rule"] == "close_below_or_equal_ma":
        # Usa la misma media que la entrada
        entry = spec["entry"]
        if entry["rule"] != "close_above_ma":
            raise ValueError("close_below_or_equal_ma requiere entry.rule=close_above_ma")

        ma = compute_ma(data["Close"], entry["ma"], entry["period"])
        signal = (data["Close"] <= ma).fillna(False)
        return signal

    else:
        raise ValueError(f"Regla de salida desconocida: {exit_['rule']}")


def compute_filter_signal(spec: dict[str, Any], data: pd.DataFrame) -> pd.Series:
    """Calcula la señal del filtro de entrada (si existe).

    Returns:
        Serie booleana donde True = filtro permite entrada.
        Si no hay filtro, devuelve siempre True.
    """
    if "entry_filter" not in spec or spec["entry_filter"]["rule"] == "none":
        return pd.Series(True, index=data.index)

    filt = spec["entry_filter"]

    if filt["rule"] == "relative_volume":
        rel_vol = compute_relative_volume(data["Volume"], filt["lookback"])
        # El filtro permite entrada si el volumen relativo >= minimum
        signal = (rel_vol >= filt["minimum"]).fillna(False)
        return signal

    else:
        raise ValueError(f"Regla de filtro desconocida: {filt['rule']}")


# ─────────────────────────────────────────────
# Generación de la grilla experimental
# ─────────────────────────────────────────────

def generate_grid() -> list[dict[str, Any]]:
    """Genera las 100 configuraciones de la primera grilla.

    SMA o EMA × períodos {20, 50, 100, 150, 200} × filtro apagado o volumen ≥ 1.25
    × stop apagado o {1%, 2%, 3%, 5%}.

    Returns:
        Lista de 100 especificaciones válidas.
    """
    specs = []

    ma_types = ["sma", "ema"]
    periods = [20, 50, 100, 150, 200]
    filters = [
        {"rule": "none"},
        {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
    ]
    stops = [
        {"rule": "none"},
        {"rule": "fixed_from_fill", "fraction": 0.01},
        {"rule": "fixed_from_fill", "fraction": 0.02},
        {"rule": "fixed_from_fill", "fraction": 0.03},
        {"rule": "fixed_from_fill", "fraction": 0.05},
    ]

    for ma_type in ma_types:
        for period in periods:
            for filt in filters:
                for stop in stops:
                    spec = {
                        "schema_version": SCHEMA_VERSION,
                        "entry": {
                            "rule": "close_above_ma",
                            "ma": ma_type,
                            "period": period,
                        },
                        "exit": {"rule": "close_below_or_equal_ma"},
                    }

                    if filt["rule"] != "none":
                        spec["entry_filter"] = filt

                    if stop["rule"] != "none":
                        spec["stop"] = stop

                    specs.append(spec)

    return specs


def grid_config_id(spec: dict[str, Any]) -> str:
    """ID legible para una configuración de la grilla.

    Ejemplo: "sma_100_vol20_stop2" o "ema_50_base" o "always_long_stop2"
    """
    entry = spec["entry"]
    
    # Si es always_long, no hay media móvil
    if entry["rule"] == "always_long":
        parts = ["always_long"]
    else:
        ma_type = entry.get("ma", "unknown")
        period = entry.get("period", 0)
        parts = [f"{ma_type}_{period}"]

    if "entry_filter" in spec and spec["entry_filter"]["rule"] == "relative_volume":
        filt = spec["entry_filter"]
        parts.append(f"vol{filt['lookback']}")

    if "stop" in spec and spec["stop"]["rule"] == "fixed_from_fill":
        stop = spec["stop"]
        pct = int(stop["fraction"] * 100)
        parts.append(f"stop{pct}")

    return "_".join(parts)


# ─────────────────────────────────────────────
# Ejecución de una especificación sobre datos
# ─────────────────────────────────────────────

def run_spec_on_data(spec: dict[str, Any], data: pd.DataFrame,
                     cost_bps: float = 10.0, initial_capital: float = 10_000.0) -> dict:
    """Ejecuta una especificación de estrategia sobre datos OHLCV.

    Returns:
        Diccionario con métricas y registro de fills.
    """
    from comparison_env import ComparisonEnv, StopConfig, LONG, CASH, compute_metrics

    # Validar antes de ejecutar
    errors = validate_spec(spec)
    if errors:
        raise ValueError(f"Especificación inválida: {errors}")

    # Calcular señales sobre el bloque completo (con historia para warmup natural)
    entry_sig = compute_entry_signal(spec, data)
    exit_sig = compute_exit_signal(spec, data)
    filter_sig = compute_filter_signal(spec, data)


    # Combinar: entrada = entry_sig AND filter_sig; salida = exit_sig
    # La lógica de reentrada se maneja en el motor vía target_fn
    def target_fn(i: int) -> str:
        if i < 0 or i >= len(data):
            return CASH

        # Señal de entrada: entry y filtro ambos verdaderos
        can_enter = bool(entry_sig.iloc[i]) and bool(filter_sig.iloc[i])
        should_exit = bool(exit_sig.iloc[i])

        if should_exit:
            return CASH
        elif can_enter:
            return LONG
        else:
            # Si no hay señal de entrada válida ni salida, devolver CASH.
            # El motor (ComparisonEnv) mantendrá la posición si ya está abierta,
            # pero NO abrirá nuevas posiciones porque can_enter es False.
            return CASH

    # Configurar stop si existe
    stop_cfg = None
    if "stop" in spec and spec["stop"]["rule"] == "fixed_from_fill":
        stop_cfg = StopConfig(fraction=spec["stop"]["fraction"])

    env = ComparisonEnv(
        data, cost_bps=cost_bps, initial_capital=initial_capital,
        stop_config=stop_cfg,
    )

    result = env.run(target_fn, strategy_name=canonical_spec_id(spec))
    metrics = compute_metrics(result.equity_curve())

    return {
        "spec_id": canonical_spec_id(spec),
        "config_id": grid_config_id(spec),
        "metrics": metrics,
        "n_trades": result.n_trades,
        "total_costs_paid": result.total_costs_paid,
        "final_equity": result.final_equity,
        "exposure_fraction": result.exposure_fraction(),
        "fills": [
            {
                "date": str(f.date.date()),
                "side": f.side,
                "fill_type": f.fill_type,
                "reference_price": f.reference_price,
                "simulated_price": f.simulated_price,
                "shares": f.shares,
                "cost_paid": f.cost_paid,
                "reason": f.reason,
            }
            for f in result.fills
        ],
    }


# ─────────────────────────────────────────────
# CLI para validar especificaciones
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Uso: python strategy_spec.py <archivo_json>")
        print("     python strategy_spec.py --grid  # muestra la grilla completa")
        sys.exit(1)

    if sys.argv[1] == "--grid":
        grid = generate_grid()
        print(f"Grilla generada: {len(grid)} configuraciones\n")
        for spec in grid[:10]:  # mostrar las primeras 10
            print(f"{grid_config_id(spec)}: {json.dumps(spec, indent=2)}")
        if len(grid) > 10:
            print(f"... y {len(grid) - 10} más")
    else:
        with open(sys.argv[1]) as f:
            spec = json.load(f)

        errors = validate_spec(spec)
        if errors:
            print("ESPECIFICACIÓN INVÁLIDA:")
            for err in errors:
                print(f"  - {err}")
            sys.exit(1)
        else:
            print("ESPECIFICACIÓN VÁLIDA")
            print(f"ID canónico: {canonical_spec_id(spec)}")
            print(f"Config ID: {grid_config_id(spec)}")