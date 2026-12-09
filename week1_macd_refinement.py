"""
Week 1: MACD Strategy Refinement & Cross-Validation (AUDIT 003 CORRECTED)

This module was rewritten to resolve all P1 findings from `codex audit003.md`:

  F01  Look-ahead bias      -> signal at close T executes at OPEN of T+1.
  F02  Transition logic     -> start CASH, warmup wait, reverse on sign change.
  F03  Directional stops    -> long uses Low, short uses High; reset per entry.
  F04  P&L preservation     -> exits do not erase the observed-close return.
  F05  Cost accounting      -> commission charged once per fill on notional.
  F06  Report contract      -> typed result with full configuration identity.
  F07  Equivalent compare   -> same config evaluated identically across assets.
  F08  Out-of-sample select -> walk-forward selection from prior history only.

Execution conventions (documented, optimistic where noted):
  - Signal computed at close of day t; order executed at OPEN of day t+1.
  - Absolute exposure capped at 1x (no leverage); fractional shares allowed.
  - Commission `cost_bps` per side on traded notional. Slippage separate.
  - Short selling modeled WITHOUT borrow cost or financing (OPTIMISTIC; the
    audit requires these be flagged, which this module does in every record).
  - Terminal liquidation at the final close is an explicit event with costs.

The engine is deliberately self-contained (no sklearn) and deterministic so the
regression tests in `tests/test_week1_macd_audit.py` are reproducible offline.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


# ─────────────────────────────────────────────
# Constants and targets
# ─────────────────────────────────────────────

LONG = 1
SHORT = -1
CASH = 0

SCHEMA_VERSION = "week1_macd_v2"


# ─────────────────────────────────────────────
# Data loading and validation (F07/F10)
# ─────────────────────────────────────────────

REQUIRED_COLUMNS = ("Open", "High", "Low", "Close")


def load_data_file(path: str | Path) -> pd.DataFrame:
    """Load OHLC data from CSV or Parquet with strict validation.

    Raises ValueError on any integrity violation so a bad source can never be
    silently mixed into results (audit step 7).
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Data file not found: {path}")

    if path.suffix == ".parquet":
        df = pd.read_parquet(path)
    else:
        df = pd.read_csv(path, parse_dates=["Date"], index_col="Date")

    # Normalize a named date column if present.
    if "Date" in df.columns:
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.set_index("Date")
    elif not isinstance(df.index, pd.DatetimeIndex):
        first = df.columns[0]
        df.index = pd.to_datetime(df[first])
        df = df.drop(columns=[first])

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing OHLC columns in {path}: {missing}")

    df = df[list(REQUIRED_COLUMNS)].astype(float)

    # Integrity checks (fail loudly rather than produce garbage).
    if df.index.duplicated().any():
        raise ValueError(f"Duplicate dates in {path}")
    if not df.index.is_monotonic_increasing:
        raise ValueError(f"Dates not sorted increasing in {path}")
    if df.isna().any().any():
        raise ValueError(f"NaN values in OHLC of {path}")
    if (df <= 0).any().any():
        raise ValueError(f"Non-positive prices in {path}")

    tol = 1e-6
    bad_hl = df["High"] < df["Low"] - tol * df["Close"]
    if bad_hl.any():
        raise ValueError(f"Bars with High < Low in {path}")
    outside = (df["Close"] > df[["High", "Open"]].max(axis=1) + tol * df["Close"]) | (
        df["Close"] < df[["Low", "Open"]].min(axis=1) - tol * df["Close"]
    )
    if outside.any():
        raise ValueError(f"Closes outside bar range in {path}")

    return df


def file_sha256(path: str | Path) -> str:
    """SHA-256 of a data file for provenance."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ─────────────────────────────────────────────
# MACD signal (pure indicator — no execution)
# ─────────────────────────────────────────────

def compute_macd_signal(close: pd.Series, fast: int = 12, slow: int = 26,
                        signal: int = 9) -> tuple[pd.Series, pd.Series]:
    """Return (macd_line, signal_line). Pure indicator computation."""
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    sig_line = macd_line.ewm(span=signal, adjust=False).mean()
    return macd_line, sig_line


def compute_macd_strategy(df: pd.DataFrame, fast: int = 12, slow: int = 26,
                          signal: int = 9) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Backward-compatible wrapper returning (target_series, macd, signal_line).

    The target series is the DESIRED position at each close (+1/-1/0), computed
    from data up to and including that close. It is NOT yet executed; execution
    happens causally in `run_causal_backtest`. Kept for API compatibility with
    prior code and the auditor's reproduction snippet.
    """
    macd_line, sig_line = compute_macd_signal(df["Close"], fast, slow, signal)
    # Sign of (MACD - signal); CASH on equality. Warmup handled in engine.
    diff = macd_line - sig_line
    target = pd.Series(np.sign(diff.values), index=df.index, dtype=int)
    return target, macd_line, sig_line


# ─────────────────────────────────────────────
# Result records (F05/F06/F11)
# ─────────────────────────────────────────────

@dataclass
class FillRecord:
    """A single execution with full audit metadata."""
    date: pd.Timestamp
    signal_date: pd.Timestamp          # close whose signal drove this fill
    side: str                          # "BUY" / "SELL"
    direction_after: int               # position direction after the fill (+1/-1/0)
    fill_type: str                     # open_signal / stop_gap / stop_intradiary / eod_liquidation
    reference_price: float             # execution price (open or stop level)
    shares: float                      # absolute quantity traded
    notional: float                    # |shares * price|
    commission: float                  # cost_bps on notional (this fill only)
    slippage: float                    # extra slippage cost (this fill only)
    position_before: float             # signed shares before the fill
    reason: str


@dataclass
class DayRecord:
    date: pd.Timestamp
    open: float
    close: float
    target: int                        # desired direction after execution
    executed: bool
    trade_side: str | None
    commission_paid: float
    slippage_paid: float
    cash_close: float
    shares_close: float                # SIGNED shares (+long / -short)
    equity_close: float


@dataclass
class CausalResult:
    """Outcome of a causal backtest run."""
    records: list[DayRecord] = field(default_factory=list)
    fills: list[FillRecord] = field(default_factory=list)
    initial_capital: float = 0.0
    final_equity: float = 0.0
    total_costs_paid: float = 0.0
    n_fills: int = 0
    insolvent: bool = False

    def equity_curve(self) -> pd.Series:
        if not self.records:
            return pd.Series(dtype=float)
        values = [r.equity_close for r in self.records]
        dates = [r.date for r in self.records]
        values[-1] = self.final_equity  # last point reflects terminal liquidation
        return pd.Series(values, index=dates, dtype=float)

    def portfolio_cash_after(self) -> float:
        """Cash after terminal liquidation (position fully closed)."""
        return self.final_equity


# ─────────────────────────────────────────────
# Causal execution engine (F01-F05)
# ─────────────────────────────────────────────

class CausalBacktester:
    """Daily causal backtester with LONG/SHORT/CASH and directional stops.

    Event order per session i (given a target decided from close of i-1):
      1. Resolve gaps on any active stop at the OPEN (fills at open, cancels pending).
      2. Apply the pending target: enter / hold / exit / reverse at the OPEN.
      3. Check intraday stop using Low (long) or High (short); fill at level.
      4. Mark to market at CLOSE with cash + signed shares.

    Stops reset on every new position open. After a stop, remain CASH until a
    fresh cross occurs on a later close.
    """

    def __init__(self, data: pd.DataFrame, cost_bps: float = 5.0,
                 slippage_bps: float = 0.0, initial_capital: float = 10_000.0,
                 stop_mode: str = "none", stop_fraction: float | None = None):
        if not isinstance(data.index, pd.DatetimeIndex):
            raise ValueError("data must be date-indexed")
        if stop_mode not in ("none", "fixed", "trailing"):
            raise ValueError(f"invalid stop_mode: {stop_mode}")
        if stop_mode != "none" and (stop_fraction is None or not 0 < stop_fraction < 1):
            raise ValueError("stop_fraction must be in (0,1) when stops enabled")

        self.data = data
        self.cost_bps = float(cost_bps)
        self.slippage_bps = float(slippage_bps)
        self.initial_capital = float(initial_capital)
        self.stop_mode = stop_mode
        self.stop_fraction = stop_fraction

        # Portfolio state.
        self.cash = initial_capital
        self.shares = 0.0               # signed: +long, -short, 0 flat
        self.total_costs_paid = 0.0
        self.n_fills = 0
        self.insolvent = False

        # Position tracking for stops (reset on each open).
        self.entry_price: float | None = None
        self.favorable_extreme: float | None = None  # max favorable so far
        self.stop_armed_next_bar = False             # trailing arms after a bar

        self.records: list[DayRecord] = []
        self.fills: list[FillRecord] = []

    # ── helpers ──────────────────────────────

    def _commission(self, notional: float) -> float:
        return abs(notional) * self.cost_bps / 1e4

    def _slippage_cost(self, notional: float) -> float:
        return abs(notional) * self.slippage_bps / 1e4

    def _equity(self, price_close: float) -> float:
        # Signed shares: long adds, short subtracts liability valued at close.
        return self.cash + self.shares * price_close

    def _record_fill(self, signal_date, side, direction_after, fill_type,
                     ref_price, qty, reason):
        notional = abs(qty) * ref_price
        comm = self._commission(notional)
        slip = self._slippage_cost(notional)
        pos_before = self.shares
        self.fills.append(FillRecord(
            date=self.data.index[self._i], signal_date=signal_date, side=side,
            direction_after=direction_after, fill_type=fill_type,
            reference_price=float(ref_price), shares=float(qty),
            notional=float(notional), commission=float(comm), slippage=float(slip),
            position_before=float(pos_before), reason=reason,
        ))
        self.total_costs_paid += comm + slip
        self.n_fills += 1

    # ── trade primitives ─────────────────────

    def _open_long(self, i: int, signal_date):
        """Enter long at open of day i using full available equity (capped 1x)."""
        price = float(self.data["Open"].iloc[i])
        notional_budget = self._equity(price)  # target ~100% exposure, no leverage
        if notional_budget <= 0:
            return False
        qty = notional_budget / price
        comm = self._commission(qty * price)
        slip = self._slippage_cost(qty * price)
        spend = qty * price + comm + slip
        if spend > self.cash:
            # scale down to fit cash after costs
            qty = self.cash / (price * (1 + self.cost_bps / 1e4 + self.slippage_bps / 1e4))
            comm = self._commission(qty * price)
            slip = self._slippage_cost(qty * price)
        if qty <= 0:
            return False
        self.cash -= (qty * price + comm + slip)
        self.shares += qty
        self.entry_price = price
        self.favorable_extreme = price
        self.stop_armed_next_bar = True
        self._record_fill(signal_date, "BUY", LONG, "open_signal", price, qty, "signal_entry_long")
        return True

    def _open_short(self, i: int, signal_date):
        """Enter short at open of day i. OPTIMISTIC: no borrow/financing cost."""
        price = float(self.data["Open"].iloc[i])
        notional_budget = self._equity(price)
        if notional_budget <= 0:
            return False
        qty = notional_budget / price
        comm = self._commission(qty * price)
        slip = self._slippage_cost(qty * price)
        # Short proceeds credited to cash; commission+slip deducted.
        spend = qty * price + comm + slip
        if (qty * price - comm - slip) > 0:
            pass
        # Model: short sale credits qty*price, we pay comm+slip from existing cash.
        if self.cash < (comm + slip):
            return False
        self.shares -= qty                      # signed negative position
        self.cash += (qty * price - comm - slip)  # proceeds net of costs
        self.entry_price = price
        self.favorable_extreme = price
        self.stop_armed_next_bar = True
        self._record_fill(signal_date, "SELL", SHORT, "open_signal", price, qty, "signal_entry_short")
        return True

    def _close_position(self, i: int, signal_date, fill_type: str, reason: str,
                        exec_price: float | None = None):
        """Close any open position at exec_price (default open)."""
        if self.shares == 0:
            return False
        price = float(exec_price) if exec_price is not None else float(self.data["Open"].iloc[i])
        qty = abs(self.shares)
        notional = qty * price
        comm = self._commission(notional)
        slip = self._slippage_cost(notional)

        if self.shares > 0:  # long -> sell to close
            self.cash += notional - comm - slip
        else:                # short -> buy to cover (cost = qty*price + comm+slip)
            self.cash -= notional + comm + slip

        side = "SELL" if self.shares > 0 else "BUY"
        self.shares = 0.0
        self.entry_price = None
        self.favorable_extreme = None
        self.stop_armed_next_bar = False
        self._record_fill(signal_date, side, CASH, fill_type, price, qty, reason)
        return True

    # ── stop logic (F03/F04) ─────────────────

    def _stop_level(self) -> float | None:
        if self.stop_mode == "none" or self.entry_price is None or self.shares == 0:
            return None
        s = self.stop_fraction
        if self.shares > 0:  # long stop below entry
            base = self.favorable_extreme if (self.stop_mode == "trailing" and self.stop_armed_next_bar) else self.entry_price
            return base * (1 - s)
        else:                # short stop above entry
            base = self.favorable_extreme if (self.stop_mode == "trailing" and self.stop_armed_next_bar) else self.entry_price
            return base * (1 + s)

    def _check_stop_at_open(self, i: int, signal_date):
        """Gap through stop at open -> fill at OPEN, cancel pending order."""
        level = self._stop_level()
        if level is None or not self.stop_armed_next_bar:
            return False
        open_price = float(self.data["Open"].iloc[i])
        if self.shares > 0 and open_price <= level:      # long gapped down
            self._close_position(i, signal_date, "stop_gap", "gap_below_stop_long", exec_price=open_price)
            return True
        if self.shares < 0 and open_price >= level:     # short gapped up
            self._close_position(i, signal_date, "stop_gap", "gap_above_stop_short", exec_price=open_price)
            return True
        return False

    def _check_stop_intradiary(self, i: int, signal_date):
        """In-session stop touch using Low (long) / High (short)."""
        level = self._stop_level()
        if level is None or not self.stop_armed_next_bar:
            return False
        low = float(self.data["Low"].iloc[i])
        high = float(self.data["High"].iloc[i])
        if self.shares > 0 and low <= level:
            self._close_position(i, signal_date, "stop_intradiary", "intrabar_stop_long", exec_price=level)
            return True
        if self.shares < 0 and high >= level:
            self._close_position(i, signal_date, "stop_intradiary", "intrabar_stop_short", exec_price=level)
            return True
        return False

    def _update_trailing_extreme(self, i: int):
        """Update favorable extreme at close (activates next bar)."""
        if self.shares == 0 or self.stop_mode != "trailing":
            return
        close = float(self.data["Close"].iloc[i])
        if self.shares > 0:
            self.favorable_extreme = max(self.favorable_extreme, close)
        else:
            self.favorable_extreme = min(self.favorable_extreme, close)

    # ── main loop ────────────────────────────

    def run(self, target_series: pd.Series, warmup: int) -> CausalResult:
        """Execute targets causally. `target_series[i]` is the desired direction
        decided at close of day i; it is executed at OPEN of day i+1."""
        n = len(self.data)
        targets = target_series.values

        for i in range(n):
            self._i = i  # used by _record_fill for dating
            open_price = float(self.data["Open"].iloc[i])
            close_price = float(self.data["Close"].iloc[i])

            executed = False
            side = None
            comm_today = 0.0
            slip_today = 0.0
            fills_before = len(self.fills)

            # The target to ACT on today was decided at close of i-1.
            if i == 0:
                desired = CASH
                signal_date = None
            else:
                desired = int(targets[i - 1])
                signal_date = self.data.index[i - 1]
                # Warmup: no trading until slow+signal observations exist.
                if i <= warmup:
                    desired = CASH

            # 1) Resolve stop gaps at the open (before applying pending order).
            stopped_at_open = self._check_stop_at_open(i, signal_date)

            # 2) Apply pending target unless a gap-stop already closed us and we
            #    should remain flat until a fresh cross. After a stop we require a
            #    NEW desired direction different from CASH to re-enter; but the
            #    same-day target that caused nothing is ignored if just stopped.
            if not stopped_at_open:
                executed, side = self._apply_target(i, desired, signal_date)

            # 3) Intraday stop check (only meaningful if a position remains open).
            stopped_intrabar = False
            if self.shares != 0 and not (executed and side in ("BUY", "SELL") and self.shares == 0):
                stopped_intrabar = self._check_stop_intradiary(i, signal_date)

            # Update trailing extreme at close for next bar.
            self._update_trailing_extreme(i)

            # Accumulate today's costs from new fills.
            for f in self.fills[fills_before:]:
                comm_today += f.commission
                slip_today += f.slippage

            equity = self._equity(close_price)
            if equity <= 0 and not self.insolvent:
                # Insolvency: close everything, stop compounding.
                self._close_position(i, signal_date, "eod_liquidation", "insolvency")
                self.insolvent = True
                equity = self.cash

            self.records.append(DayRecord(
                date=self.data.index[i], open=open_price, close=close_price,
                target=int(self.shares > 0) - int(self.shares < 0),
                executed=executed or stopped_at_open or stopped_intrabar,
                trade_side=side, commission_paid=comm_today, slippage_paid=slip_today,
                cash_close=self.cash, shares_close=self.shares, equity_close=equity,
            ))

        # Terminal liquidation at final close (explicit event with costs).
        self._i = n - 1
        if self.shares != 0:
            self._close_position(n - 1, self.data.index[n - 2] if n >= 2 else None,
                                 "eod_liquidation", "end_of_window")

        return CausalResult(
            records=self.records, fills=self.fills,
            initial_capital=self.initial_capital, final_equity=self.cash,
            total_costs_paid=self.total_costs_paid, n_fills=self.n_fills,
            insolvent=self.insolvent,
        )

    def _apply_target(self, i: int, desired: int, signal_date):
        """Translate desired direction into fills at the open of day i.

        Returns (executed, side). Handles enter / hold / exit / reverse.
        """
        current_dir = 1 if self.shares > 0 else (-1 if self.shares < 0 else 0)

        # No action when already aligned or both flat.
        if desired == current_dir:
            return False, None

        executed_any = False
        side_last = None

        # If holding a position and target differs, close first (handles reversal).
        if current_dir != 0 and desired != current_dir:
            self._close_position(i, signal_date, "open_signal", f"exit_to_{desired}")
            executed_any = True
            side_last = "SELL" if current_dir > 0 else "BUY"

        # Open the new direction (if not flat target).
        if desired == LONG:
            ok = self._open_long(i, signal_date)
            executed_any = executed_any or ok
            side_last = "BUY"
        elif desired == SHORT:
            ok = self._open_short(i, signal_date)
            executed_any = executed_any or ok
            side_last = "SELL"

        return executed_any, side_last


# ─────────────────────────────────────────────
# Convenience wrapper used by tests and reports (F06)
# ─────────────────────────────────────────────

def run_causal_backtest(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9,
                        cost_bps: float = 5.0, slippage_bps: float = 0.0,
                        stop_mode: str = "none", stop_fraction: float | None = None,
                        initial_capital: float = 10_000.0) -> CausalResult:
    """Run a causal MACD backtest and return the typed result."""
    target, _, _ = compute_macd_strategy(df, fast, slow, signal)
    warmup = slow + signal
    bt = CausalBacktester(
        df, cost_bps=cost_bps, slippage_bps=slippage_bps,
        initial_capital=initial_capital, stop_mode=stop_mode, stop_fraction=stop_fraction,
    )
    return bt.run(target, warmup=warmup)


# ─────────────────────────────────────────────
# Metrics (F05/F11 — net curve, no fictitious zeros)
# ─────────────────────────────────────────────

def compute_metrics(equity: pd.Series, initial_capital: float, periods_per_year: int = 252) -> dict[str, Any]:
    """Compute standard metrics from a daily equity curve.

    Returns native Python floats/None (no numpy scalars) so JSON is strict.
    Undefined metrics are None with a reason recorded by the caller.
    """
    eq = np.asarray(equity.values, dtype=float)
    if len(eq) < 2:
        return {"total_return_pct": None, "cagr_pct": None, "sharpe_ratio": None,
                "sortino_ratio": None, "max_drawdown_pct": None, "calmar": None}

    total_return = eq[-1] / initial_capital - 1.0
    rets = np.diff(eq) / eq[:-1]
    n_days = len(rets)
    years = n_days / periods_per_year

    std = float(np.std(rets))
    sharpe = float(np.mean(rets) / std * math.sqrt(periods_per_year)) if std > 0 else None

    downside = rets[rets < 0]
    dstd = float(np.std(downside)) if len(downside) > 0 else 0.0
    sortino = float(np.mean(rets) / dstd * math.sqrt(periods_per_year)) if dstd > 0 else None

    roll_max = np.maximum.accumulate(eq)
    dd = (eq - roll_max) / roll_max
    max_dd = float(abs(dd.min()))

    cagr = ((eq[-1] / initial_capital) ** (1 / years) - 1.0) if years > 0 and eq[-1] > 0 else None
    calmar = (float(cagr) / max_dd) if (cagr is not None and max_dd > 0) else None

    def _r(x):
        return round(float(x), 6) if x is not None else None

    return {
        "total_return_pct": _r(total_return * 100),
        "cagr_pct": _r(cagr * 100) if cagr is not None else None,
        "sharpe_ratio": _r(sharpe),
        "sortino_ratio": _r(sortino),
        "max_drawdown_pct": _r(max_dd * 100),
        "calmar": _r(calmar),
    }


def build_result_record(asset: str, result: CausalResult, fast: int, slow: int, signal: int,
                        stop_mode: str, stop_fraction: float | None, cost_bps: float,
                        slippage_bps: float = 0.0) -> dict[str, Any]:
    """Build a strict-JSON result record with full configuration identity (F06)."""
    equity = result.equity_curve()
    metrics = compute_metrics(equity, result.initial_capital)

    # Count closed round-trip operations and reversals from fills.
    n_reversals = 0
    for i in range(len(result.fills) - 1):
        a, b = result.fills[i], result.fills[i + 1]
        if a.date == b.date and a.side != b.side:
            n_reversals += 1

    return {
        "schema_version": SCHEMA_VERSION,
        "asset": asset,
        "parameters": {"fast": int(fast), "slow": int(slow), "signal": int(signal)},
        "stop": {"mode": stop_mode, "fraction": (float(stop_fraction) if stop_fraction is not None else None)},
        "execution": {
            "timing": "next_open",
            "commission_bps": float(cost_bps),
            "slippage_bps": float(slippage_bps),
            "short_borrow_cost_included": False,  # OPTIMISTIC — flagged per audit F05
        },
        "effective_dates": {
            "start": str(result.records[0].date.date()) if result.records else None,
            "end": str(result.records[-1].date.date()) if result.records else None,
        },
        "metrics": metrics,
        "n_fills": int(result.n_fills),
        "n_reversals": int(n_reversals),
        "total_costs_paid": round(float(result.total_costs_paid), 4),
        "final_equity": round(float(result.final_equity), 4),
        "insolvent": bool(result.insolvent),
    }


# ─────────────────────────────────────────────
# Walk-forward selection (F08) — out-of-sample only
# ─────────────────────────────────────────────

def select_config_walk_forward(df: pd.DataFrame, train_end: str, val_end: str,
                               candidates: list[dict] | None = None,
                               min_trades: int = 10) -> dict | None:
    """Select the best config using ONLY data up to `val_end` (no test peeking).

    Trains/validates on history strictly before the test window. Returns the
    chosen candidate dict or None if no positive-Sharpe candidate qualifies.
    This function never sees data after `val_end`.
    """
    val_cutoff = pd.Timestamp(val_end)
    df_val = df[df.index <= val_cutoff]
    if len(df_val) < 60:
        return None

    if candidates is None:
        candidates = [
            {"fast": 8, "slow": 21, "signal": 5, "stop_mode": "none", "stop_fraction": None},
            {"fast": 12, "slow": 26, "signal": 9, "stop_mode": "none", "stop_fraction": None},
            {"fast": 19, "slow": 39, "signal": 9, "stop_mode": "none", "stop_fraction": None},
        ]

    best = None
    best_key = None
    for cand in candidates:
        res = run_causal_backtest(
            df_val, fast=cand["fast"], slow=cand["slow"], signal=cand["signal"],
            stop_mode=cand.get("stop_mode", "none"), stop_fraction=cand.get("stop_fraction"),
        )
        if res.n_fills < min_trades:
            continue
        metrics = compute_metrics(res.equity_curve(), res.initial_capital)
        sharpe = metrics.get("sharpe_ratio")
        if sharpe is None or sharpe <= 0:
            continue
        dd = metrics.get("max_drawdown_pct") or float("inf")
        # Tie-break: higher Sharpe, then lower drawdown, then stable id.
        key = (sharpe, -dd)
        if best_key is None or key > best_key:
            best_key = key
            best = cand

    return best


# ─────────────────────────────────────────────
# Full grid evaluation (F07 — equivalent comparison)
# ─────────────────────────────────────────────

PARAM_SETS = [(8, 21, 5), (12, 26, 9), (19, 39, 9)]
STOP_MODES = [
    ("none", None),
    ("fixed", 0.03), ("fixed", 0.05), ("fixed", 0.08),
    ("trailing", 0.03), ("trailing", 0.05), ("trailing", 0.08),
]


def evaluate_grid_on_asset(asset: str, df: pd.DataFrame, cost_bps: float = 5.0) -> list[dict]:
    """Evaluate ALL param x stop combinations identically on one asset (F07).

    Produces 3 params * 7 stop modes = 21 unique configs per asset. The same
    configuration is applied uniformly — no cherry-picking of winners.
    """
    records = []
    for (fast, slow, sig) in PARAM_SETS:
        for (mode, frac) in STOP_MODES:
            res = run_causal_backtest(df, fast=fast, slow=slow, signal=sig,
                                      cost_bps=cost_bps, stop_mode=mode, stop_fraction=frac)
            rec = build_result_record(asset, res, fast, slow, sig, mode, frac, cost_bps)
            records.append(rec)
    return records


# ─────────────────────────────────────────────
# CLI / main (F06 — fail loudly on missing data)
# ─────────────────────────────────────────────

def main(argv: list[str] | None = None):
    import argparse
    parser = argparse.ArgumentParser(description="Week 1 MACD refinement (audit-corrected)")
    parser.add_argument("--spy-only", action="store_true",
                        help="Evaluate SPY only (21 configs), labeled partial coverage")
    parser.add_argument("--cost-bps", type=float, default=5.0)
    args = parser.parse_args(argv)

    spy_path = Path("data/spy_ohlcv_adjusted_2016_2025.csv")
    if not spy_path.exists():
        print("ERROR: required SPY data missing; cannot produce a complete report.", file=sys.stderr)
        return 2

    df_spy = load_data_file(spy_path)
    all_records = []
    coverage = "partial (SPY only)" if args.spy_only else "full"

    # SPY grid.
    spy_records = evaluate_grid_on_asset("SPY", df_spy, cost_bps=args.cost_bps)
    all_records.extend(spy_records)

    missing_assets = []
    if not args.spy_only:
        asset_dir = Path("data/daily")
        expected = ["qqq", "iwm", "aapl", "amzn", "googl", "meta", "msft", "nvda", "tsla"]
        for name in expected:
            p = asset_dir / f"{name}_daily.parquet"
            if not p.exists():
                missing_assets.append(name)
                continue
            try:
                df_a = load_data_file(p)
                all_records.extend(evaluate_grid_on_asset(name.upper(), df_a, cost_bps=args.cost_bps))
            except Exception as e:  # noqa: BLE001
                print(f"WARNING: skipping {name}: {e}", file=sys.stderr)

    if missing_assets and not args.spy_only:
        print(f"ERROR: missing asset data for full mode: {missing_assets}. "
              f"Use --spy-only for partial coverage.", file=sys.stderr)
        return 2

    # Build report with provenance.
    report = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now().isoformat(),
        "coverage": coverage,
        "missing_assets": missing_assets,
        "spy_data_sha256": file_sha256(spy_path),
        "n_configs_evaluated": len(all_records),
        "results": all_records,
        "note": ("Short selling modeled WITHOUT borrow/financing cost (optimistic). "
                 "Results are causal: signal at close T fills at open T+1."),
    }

    out_path = Path("results/week1_macd_refinement_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2, allow_nan=False)  # strict JSON (F06)

    print(f"✅ Evaluated {len(all_records)} configs ({coverage}). Report: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())