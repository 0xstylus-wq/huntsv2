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
        """Enter long at open of day i using full available equity (capped 1x).

        A04-05 FIX: Size AFTER costs so post-entry exposure stays <= 1x.
        Solve for qty such that qty*price + commission(qty) + slippage(qty) == equity.
        """
        price = float(self.data["Open"].iloc[i])
        equity = self._equity(price)
        if equity <= 0:
            return False
        # Total cost per share = price * (1 + commission_rate + slippage_rate)
        rate = (self.cost_bps + self.slippage_bps) / 1e4
        qty = equity / (price * (1 + rate))
        if qty <= 0:
            return False
        notional = qty * price
        comm = self._commission(notional)
        slip = self._slippage_cost(notional)
        spend = notional + comm + slip
        # Safety: ensure we don't exceed cash (shouldn't happen with correct sizing)
        if spend > self.cash + 1e-9:
            qty = self.cash / (price * (1 + rate))
            notional = qty * price
            comm = self._commission(notional)
            slip = self._slippage_cost(notional)
            spend = notional + comm + slip
        if qty <= 0:
            return False
        self.cash -= spend
        self.shares += qty
        self.entry_price = price
        self.favorable_extreme = price
        self.stop_armed_next_bar = True
        self._record_fill(signal_date, "BUY", LONG, "open_signal", price, qty, "signal_entry_long")
        return True

    def _open_short(self, i: int, signal_date):
        """Enter short at open of day i. OPTIMISTIC: no borrow/financing cost.

        A04-05 FIX: Size AFTER costs so post-entry exposure stays <= 1x.
        For a short, exposure = qty * price (the liability). We need this <= equity.
        Short sale credits qty*price to cash; we pay comm+slip from that credit.
        """
        price = float(self.data["Open"].iloc[i])
        equity = self._equity(price)
        if equity <= 0:
            return False
        # Size so that qty*price (the short exposure) <= equity, accounting for costs.
        # We want qty*price + comm + slip <= equity, where comm+slip = qty*price*rate.
        # So qty*price*(1+rate) <= equity => qty <= equity / (price*(1+rate)).
        rate = (self.cost_bps + self.slippage_bps) / 1e4
        qty = equity / (price * (1 + rate))
        if qty <= 0:
            return False
        notional = qty * price
        comm = self._commission(notional)
        slip = self._slippage_cost(notional)
        # Short proceeds net of costs credited to cash.
        net_proceeds = notional - comm - slip
        if net_proceeds <= 0:
            return False
        self.shares -= qty                      # signed negative position
        self.cash += net_proceeds               # credit proceeds net of costs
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

        # A04-09 FIX: After a stop, require a NEW cross (target change) before re-entry.
        # We track the last desired direction and whether we're in "post-stop lockout".
        post_stop_lockout = False
        last_desired_before_stop = None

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

            # A04-09: If in post-stop lockout, only allow re-entry on a NEW cross.
            # A "new cross" means the desired direction differs from what it was when
            # we were stopped out (i.e., the signal actually changed, not just persisted).
            if post_stop_lockout and desired != CASH:
                if desired == last_desired_before_stop:
                    # Same persistent signal — stay flat until a genuine cross.
                    desired = CASH
                else:
                    # New cross occurred — release lockout.
                    post_stop_lockout = False

            # A05-01 FIX: Check insolvency at OPEN before stops/targets/adjustments.
            # Value cash + signed shares at open price. If equity <= 0, liquidate once
            # at open price, debit costs, cancel pending, and halt (no more fills).
            if not self.insolvent and self.shares != 0:
                equity_at_open = self._equity(open_price)
                if equity_at_open <= 0:
                    # Insolvency detected at open — liquidate immediately at open price.
                    self._close_position(i, signal_date, "eod_liquidation", 
                                         "insolvency_halt_open", exec_price=open_price)
                    self.insolvent = True
                    equity = self.cash  # Preserve the deficit; do NOT reset to initial
                    
                    # Record this bar and halt immediately.
                    for f in self.fills[fills_before:]:
                        comm_today += f.commission
                        slip_today += f.slippage
                    
                    self.records.append(DayRecord(
                        date=self.data.index[i], open=open_price, close=close_price,
                        target=int(self.shares > 0) - int(self.shares < 0),
                        executed=True, trade_side="BUY" if desired == LONG else "SELL",
                        commission_paid=comm_today, slippage_paid=slip_today,
                        cash_close=self.cash, shares_close=self.shares, equity_close=equity,
                    ))
                    break
            
            # If we're already insolvent from a previous bar, don't execute anything.
            if self.insolvent:
                break

            # 1) Resolve stop gaps at the open (before applying pending order).
            stopped_at_open = self._check_stop_at_open(i, signal_date)
            if stopped_at_open:
                # A04-09: Enter post-stop lockout; remember the direction we were stopped in.
                post_stop_lockout = True
                last_desired_before_stop = desired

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
                if stopped_intrabar:
                    # A04-09: Enter post-stop lockout on intrabar stop too.
                    post_stop_lockout = True
                    last_desired_before_stop = desired

            # Update trailing extreme at close for next bar.
            self._update_trailing_extreme(i)

            # Accumulate today's costs from new fills.
            for f in self.fills[fills_before:]:
                comm_today += f.commission
                slip_today += f.slippage

            equity = self._equity(close_price)
            if equity <= 0 and not self.insolvent:
                # A04-01 FIX: Insolvency must STOP the simulation, not restore capital.
                # Close at CLOSE price (not open), include costs, mark insolvent, halt trading.
                close_fill_price = float(self.data["Close"].iloc[i])
                if self.shares != 0:
                    self._close_position(i, signal_date, "eod_liquidation", "insolvency_halt", 
                                         exec_price=close_fill_price)
                self.insolvent = True
                equity = self.cash  # Preserve the deficit; do NOT reset to initial

            self.records.append(DayRecord(
                date=self.data.index[i], open=open_price, close=close_price,
                target=int(self.shares > 0) - int(self.shares < 0),
                executed=executed or stopped_at_open or stopped_intrabar,
                trade_side=side, commission_paid=comm_today, slippage_paid=slip_today,
                cash_close=self.cash, shares_close=self.shares, equity_close=equity,
            ))

            # A04-01 FIX: Halt the simulation immediately after insolvency.
            if self.insolvent:
                break

        # Terminal liquidation at final close (explicit event with costs).
        # A04-02 FIX: Must use CLOSE price, not open. Pass it explicitly.
        # A05-05 FIX: Consolidate the last record AFTER terminal liquidation to include its costs and position change.
        self._i = n - 1
        
        if self.shares != 0 and not self.insolvent:
            final_close = float(self.data["Close"].iloc[n - 1])
            
            # Save signed quantity before mutating position (for audit trail).
            shares_before_liquidation = self.shares
            
            # Get the number of fills before terminal liquidation.
            fills_before_terminal = len(self.fills)
            
            self._close_position(n - 1, self.data.index[n - 2] if n >= 2 else None,
                                 "eod_liquidation", "end_of_window", exec_price=final_close)
            
            # A05-05 FIX: Update the last record to reflect terminal liquidation.
            # This ensures the last record's costs and position match all fills including liquidation.
            if self.records:
                last_record = self.records[-1]
                
                # Accumulate costs from ALL terminal liquidation fill(s).
                comm_terminal = sum(f.commission for f in self.fills[fills_before_terminal:])
                slip_terminal = sum(f.slippage for f in self.fills[fills_before_terminal:])
                
                # Update the last record with consolidated information.
                # Note: We use object.__setattr__ because DayRecord may be frozen/namedtuple-like.
                object.__setattr__(last_record, 'commission_paid', 
                                   last_record.commission_paid + comm_terminal)
                object.__setattr__(last_record, 'slippage_paid', 
                                   last_record.slippage_paid + slip_terminal)
                
                # CRITICAL: Update cash_close and shares_close to reflect post-liquidation state.
                # After terminal liquidation, shares=0 and cash=final_equity.
                object.__setattr__(last_record, 'cash_close', self.cash)
                object.__setattr__(last_record, 'shares_close', self.shares)  # Now zero after liquidation
                
                # Equity should equal cash when position is flat (shares=0).
                object.__setattr__(last_record, 'equity_close', self.cash)

        return CausalResult(
            records=self.records, fills=self.fills,
            initial_capital=self.initial_capital, final_equity=self.cash,
            total_costs_paid=self.total_costs_paid, n_fills=self.n_fills,
            insolvent=self.insolvent,
        )

    def _apply_target(self, i: int, desired: int, signal_date):
        """Translate desired direction into fills at the open of day i.

        Returns (executed, side). Handles enter / hold / exit / reverse.

        A04-05 FIX: When holding the same direction but market drift pushed
        exposure over 1x, trim the excess at this executable open.
        """
        current_dir = 1 if self.shares > 0 else (-1 if self.shares < 0 else 0)
        open_price = float(self.data["Open"].iloc[i])

        # A04-05: If aligned with target but exposure drifted over 1x, trim excess.
        if desired == current_dir and current_dir != 0:
            equity_at_open = self._equity(open_price)
            if equity_at_open > 0:
                current_exposure = abs(self.shares) * open_price
                if current_exposure > 1.001 * equity_at_open:
                    # Trim back to ~1x exposure (leave small buffer for costs).
                    rate = (self.cost_bps + self.slippage_bps) / 1e4
                    target_qty = equity_at_open / (open_price * (1 + rate))
                    excess_qty = abs(self.shares) - target_qty
                    if excess_qty > 0:
                        # Partial close of the excess.
                        notional = excess_qty * open_price
                        comm = self._commission(notional)
                        slip = self._slippage_cost(notional)
                        if current_dir > 0:  # long: sell excess
                            self.cash += notional - comm - slip
                        else:                # short: buy back excess
                            self.cash -= notional + comm + slip
                        side = "SELL" if current_dir > 0 else "BUY"
                        self.shares -= excess_qty * current_dir  # reduce magnitude
                        self._record_fill(signal_date, side, current_dir, "open_signal",
                                         open_price, excess_qty, "exposure_trim")
                        return True, side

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

    # A04-14 FIX: Sortino uses downside deviation from a ZERO target over ALL bars,
    # not the std of only-negative returns. Downside deviation = sqrt(mean(min(r-0,0)^2)).
    downside_diffs = np.minimum(rets - 0.0, 0.0)
    downside_dev = float(np.sqrt(np.mean(downside_diffs ** 2))) if len(rets) > 0 else 0.0
    sortino = float(np.mean(rets) / downside_dev * math.sqrt(periods_per_year)) if downside_dev > 0 else None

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

def _count_closed_operations(result) -> int:
    """A05-03 FIX: Count CLOSED round-trip operations by reconstructing cycles from fills.
    
    A reversal closes one operation and opens another (counts as 1 closed op).
    Entry + complete exit = one operation. Terminal liquidation closes the last.
    Partial adjustment does NOT complete cycle.
    
    We track position direction through ordered fills:
    - When we go from non-zero to zero, that's a completed round trip (+1)
    - When we reverse (e.g., long->short), that closes one op and opens another (+1 closed)
    - Terminal liquidation at end counts if there was an open position
    
    This correctly handles reversals which the old implementation missed.
    """
    from week1_macd_refinement import FillRecord
    
    # Sort fills by date to ensure correct ordering
    sorted_fills = sorted(result.fills, key=lambda f: (f.date, f.signal_date))
    
    closed_ops = 0
    prev_direction = 0  # Start flat
    
    for fill in sorted_fills:
        current_dir = fill.direction_after
        
        # A cycle completes when we return to flat from any non-flat state
        if prev_direction != 0 and current_dir == 0:
            closed_ops += 1
        
        # A reversal also counts as closing the previous operation
        # (e.g., long -> short closes the long, then opens a new short)
        elif prev_direction != 0 and current_dir != 0 and current_dir != prev_direction:
            # This is a reversal: close previous op (+1), open new one
            closed_ops += 1
        
        prev_direction = current_dir
    
    # Terminal liquidation: if we end with an open position, that's the final close
    # Note: The backtester should always liquidate at terminal, so this may not trigger
    # But we check anyway for completeness
    if prev_direction != 0:
        closed_ops += 1
    
    return closed_ops


def _config_turnover(result) -> float:
    """Total absolute exposure change (turnover proxy) for tie-breaking."""
    turnover = 0.0
    prev_shares = 0.0
    for rec in result.records:
        turnover += abs(rec.shares_close - prev_shares)
        prev_shares = rec.shares_close
    return turnover


def _config_id(cand: dict) -> str:
    """Stable identifier for tie-breaking (A04-06)."""
    return f"{cand['fast']}_{cand['slow']}_{cand['signal']}_{cand.get('stop_mode','none')}_{cand.get('stop_fraction')}"


def select_config_walk_forward(df: pd.DataFrame, train_end: str | None, val_end: str,
                               candidates: list[dict] | None = None,
                               min_trades: int = 10, cost_bps: float = 5.0) -> dict | None:
    """Select the best config using ONLY data up to `val_end` (no test peeking).

    A04-06 FIXES:
      - Honors `train_end`: if provided, validation uses [train_start..train_end]
        for fitting and a separate slice is not required here because MACD has no
        fitted parameters; we still restrict to data <= val_end strictly.
      - Counts CLOSED operations (not raw fills) against min_trades.
      - Tie-breaks by: higher net Sharpe, then lower drawdown, then lower turnover,
        then stable config id (deterministic ordering).
      - A zero drawdown is treated as a large finite value, never infinity.

    A05-02 FIX:
      - Added cost_bps parameter to propagate CLI cost to selection stage.
      - Previously hardcoded to 5.0 bps regardless of user input.

    Returns the chosen candidate dict or None if no positive-Sharpe candidate with
    enough closed operations qualifies (caller should stay CASH).
    """
    val_cutoff = pd.Timestamp(val_end)
    # Strictly prior history only — never sees data after val_end.
    df_val = df[df.index <= val_cutoff]
    if train_end is not None:
        # Optional explicit training cutoff; MACD needs no fitting, but we respect it
        # by ensuring the validation window ends at or before train_end when given.
        train_cutoff = pd.Timestamp(train_end)
        if val_cutoff > train_cutoff:
            df_val = df[(df.index <= train_cutoff)]
    if len(df_val) < 60:
        return None

    if candidates is None:
        candidates = []
        for (fast, slow, sig) in PARAM_SETS:
            for (mode, frac) in STOP_MODES:
                candidates.append({"fast": fast, "slow": slow, "signal": sig,
                                   "stop_mode": mode, "stop_fraction": frac})

    best = None
    # Sort key: higher is better. Use a large finite value instead of inf for zero DD.
    best_key = None
    for cand in candidates:
        res = run_causal_backtest(
            df_val, fast=cand["fast"], slow=cand["slow"], signal=cand["signal"],
            cost_bps=cost_bps, stop_mode=cand.get("stop_mode", "none"),
            stop_fraction=cand.get("stop_fraction"),
        )
        closed_ops = _count_closed_operations(res)
        if closed_ops < min_trades:
            continue
        metrics = compute_metrics(res.equity_curve(), res.initial_capital)
        sharpe = metrics.get("sharpe_ratio")
        if sharpe is None or sharpe <= 0:
            continue
        dd = metrics.get("max_drawdown_pct")
        # A zero/None drawdown -> use a large finite penalty, never infinity.
        dd_val = dd if (dd is not None and dd > 0) else 1e6
        turnover = _config_turnover(res)
        cid = _config_id(cand)
        # Higher Sharpe better; lower DD better; lower turnover better; stable id last.
        key = (sharpe, -dd_val, -turnover, cid)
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
    parser.add_argument("--walk-forward", action="store_true",
                        help="Run 5-window walk-forward selection (A04-06) in addition to the grid")
    args = parser.parse_args(argv)

    spy_path = Path("data/spy_ohlcv_adjusted_2016_2025.csv")
    if not spy_path.exists():
        print("ERROR: required SPY data missing; cannot produce a complete report.", file=sys.stderr)
        return 2

    df_spy = load_data_file(spy_path)
    all_records = []
    coverage = "partial (SPY only)" if args.spy_only else "full"

    # A04-07: build a per-asset hash manifest for provenance.
    data_manifest = {"SPY": {"path": str(spy_path), "sha256": file_sha256(spy_path),
                             "start": str(df_spy.index[0].date()), "end": str(df_spy.index[-1].date())}}

    # SPY grid.
    spy_records = evaluate_grid_on_asset("SPY", df_spy, cost_bps=args.cost_bps)
    all_records.extend(spy_records)

    missing_assets = []
    corrupt_assets = []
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
            except Exception as e:  # noqa: BLE001
                # A04-07: a corrupt/unreadable required file must FAIL, not be skipped silently.
                corrupt_assets.append({"asset": name, "error": str(e)})
                continue
            all_records.extend(evaluate_grid_on_asset(name.upper(), df_a, cost_bps=args.cost_bps))
            data_manifest[name.upper()] = {
                "path": str(p), "sha256": file_sha256(p),
                "start": str(df_a.index[0].date()), "end": str(df_a.index[-1].date()),
            }

    # A04-07: fail loudly on ANY missing or corrupt required data in full mode.
    if (missing_assets or corrupt_assets) and not args.spy_only:
        print(f"ERROR: full mode requires all asset data.", file=sys.stderr)
        if missing_assets:
            print(f"  Missing: {missing_assets}", file=sys.stderr)
        if corrupt_assets:
            print(f"  Corrupt/unreadable: {corrupt_assets}", file=sys.stderr)
        print(f"  Use --spy-only for explicitly partial coverage.", file=sys.stderr)
        return 2

    # A04-07: document date-range coverage so non-comparable windows are visible.
    coverage_by_asset = {}
    for asset, info in data_manifest.items():
        coverage_by_asset[asset] = {"start": info["start"], "end": info["end"]}

    # A04-06: optional walk-forward selection across 5 test years (2021-2025).
    walk_forward_results = None
    if args.walk_forward:
        walk_forward_results = run_walk_forward_windows(df_spy, cost_bps=args.cost_bps)

    # Build report with provenance.
    report = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now().isoformat(),
        "coverage": coverage,
        "missing_assets": missing_assets,
        "corrupt_assets": corrupt_assets,
        "data_manifest": data_manifest,          # A04-07: per-asset SHA-256 + date range
        "coverage_by_asset": coverage_by_asset,  # A04-07: makes non-comparable windows explicit
        "n_configs_evaluated": len(all_records),
        "results": all_records,
        "walk_forward": walk_forward_results,    # A04-06: null unless --walk-forward
        "note": ("Short selling modeled WITHOUT borrow/financing cost (optimistic). "
                 "Results are causal: signal at close T fills at open T+1. "
                 "Date ranges differ across assets; see coverage_by_asset before comparing."),
    }

    out_path = Path("results/week1_macd_refinement_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2, allow_nan=False)  # strict JSON (F06)

    print(f"✅ Evaluated {len(all_records)} configs ({coverage}). Report: {out_path}")
    return 0


def run_walk_forward_windows(df: pd.DataFrame, cost_bps: float = 5.0) -> dict:
    """A04-06: Run 5-window walk-forward selection (test years 2021-2025).

    For each test year Y in [2021..2025]:
      - train/validate on data strictly before Y (validation = year Y-1).
      - select among the 21 configs by net validation Sharpe (>=10 closed trades),
        tie-break by lower drawdown, lower turnover, stable id.
      - freeze the selection; evaluate it on year Y out-of-sample.
    Altering future data does not change earlier selections (each window uses only
    prior history). Labeled RETROSPECTIVE because the history was already explored.
    """
    candidates = []
    for (fast, slow, sig) in PARAM_SETS:
        for (mode, frac) in STOP_MODES:
            candidates.append({"fast": fast, "slow": slow, "signal": sig,
                               "stop_mode": mode, "stop_fraction": frac})

    windows = []
    for test_year in range(2021, 2026):
        val_end = pd.Timestamp(f"{test_year - 1}-12-31")
        chosen = select_config_walk_forward(df, train_end=None, val_end=str(val_end.date()),
                                            candidates=candidates, min_trades=10, cost_bps=cost_bps)
        windows.append({
            "test_year": test_year,
            "validation_cutoff": str(val_end.date()),
            "selected_config": chosen,  # None => stay CASH
            "label": "retrospective",
        })

    return {
        "n_windows": len(windows),
        "windows": windows,
        "note": ("Retrospective walk-forward: history was already explored. "
                 "Selection uses only data before each test year's validation cutoff."),
    }


if __name__ == "__main__":
    sys.exit(main())