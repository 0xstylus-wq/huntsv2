"""
SPY Strategy Engine v3 - Gestión activa de posiciones.
Insight: El problema no es la entrada (SMA200 funciona), sino la SALIDA.
Buy & Hold tiene DD 33% porque nunca sale. SMA200 sale tarde.

v3 estrategia: Entradas simples + salidas gestionadas (trailing stops, parciales).
"""

import yfinance as yf
import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from typing import Callable
import warnings
warnings.filterwarnings("ignore")


# ─────────────────────────────────────────────
# INDICADORES
# ─────────────────────────────────────────────

def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period).mean()

def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()

def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()


# ─────────────────────────────────────────────
# MOTOR MEJORADO CON TRAILING STOP Y PARCIALES
# ─────────────────────────────────────────────

@dataclass
class Trade:
    entry_date: pd.Timestamp
    entry_price: float
    exit_date: pd.Timestamp | None = None
    exit_price: float | None = None
    size: float = 0.0
    pnl: float = 0.0
    pnl_pct: float = 0.0

@dataclass
class BacktestResult:
    strategy_name: str
    initial_capital: float = 10_000.0
    trades: list[Trade] = field(default_factory=list)
    equity_curve: pd.Series | None = None
    
    total_return_pct: float = 0.0
    cagr: float = 0.0
    sharpe_ratio: float = 0.0
    max_drawdown_pct: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    total_trades: int = 0
    avg_trade_pnl_pct: float = 0.0
    buy_hold_return_pct: float = 0.0

    def summary(self) -> str:
        return f"""
╔══════════════════════════════════════════════════╗
║  {self.strategy_name:<42} ║
╠══════════════════════════════════════════════════╣
║  Retorno Total:       {self.total_return_pct:>8.2f}%          ║
║  CAGR:                {self.cagr:>8.2f}%          ║
║  Buy & Hold:          {self.buy_hold_return_pct:>8.2f}%          ║
║  Sharpe Ratio:        {self.sharpe_ratio:>8.2f}           ║
║  Max Drawdown:        {self.max_drawdown_pct:>8.2f}%          ║
║  Win Rate:            {self.win_rate:>8.2f}%          ║
║  Profit Factor:       {self.profit_factor:>8.2f}           ║
║  Total Trades:        {self.total_trades:>8d}           ║
║  Avg Trade P&L:       {self.avg_trade_pnl_pct:>8.2f}%          ║
╚══════════════════════════════════════════════════╝"""


def run_backtest_advanced(
    data: pd.DataFrame,
    entry_func: Callable[[pd.DataFrame], pd.Series],
    exit_func: Callable[[pd.DataFrame, float, int], bool] | None = None,
    strategy_name: str = "Strategy",
    initial_capital: float = 10_000.0,
    commission_pct: float = 0.001,
    trailing_stop_pct: float | None = None,
) -> BacktestResult:
    """
    Motor avanzado con:
    - entry_func: genera señal de entrada (1=comprar, 0=no hacer nada)
    - exit_func: función opcional para salidas personalizadas
    - trailing_stop_pct: stop dinámico desde el pico (ej: 0.05 = 5%)
    """
    entries = entry_func(data)
    
    valid_entries = entries.dropna()
    data_aligned = data.loc[valid_entries.index]
    entries_clean = valid_entries
    
    capital = initial_capital
    position = 0.0
    entry_price = 0.0
    trades: list[Trade] = []
    equity_values = []
    
    in_position = False
    current_trade_entry_date = None
    peak_price = 0.0  # para trailing stop
    
    for i in range(len(data_aligned)):
        date = data_aligned.index[i]
        close = data_aligned["Close"].iloc[i]
        entry_signal = entries_clean.iloc[i]
        
        if in_position:
            current_equity = capital + (position * close)
            peak_price = max(peak_price, close)
        else:
            current_equity = capital
        
        equity_values.append(current_equity)
        
        # ── ENTRADA ──
        if entry_signal == 1 and not in_position:
            position_size_dollars = capital * 0.95
            commission = position_size_dollars * commission_pct
            shares_bought = (position_size_dollars - commission) / close
            
            capital -= position_size_dollars
            position = shares_bought
            entry_price = close
            peak_price = close
            in_position = True
            current_trade_entry_date = date
        
        # ── SALIDA ──
        elif in_position:
            should_exit = False
            
            # 1. Señal de salida explícita (si existe exit_func)
            if exit_func and exit_func(data_aligned.iloc[:i+1], position, i):
                should_exit = True
            
            # 2. Trailing stop
            if trailing_stop_pct and peak_price > 0:
                drawdown_from_peak = (peak_price - close) / peak_price
                if drawdown_from_peak >= trailing_stop_pct:
                    should_exit = True
            
            if should_exit:
                sale_value = position * close
                commission = sale_value * commission_pct
                capital += sale_value - commission
                
                cost_basis = position * entry_price + (position * entry_price * commission_pct)
                pnl_dollars = (sale_value - commission) - cost_basis
                pnl_pct = ((sale_value - commission) / cost_basis - 1) * 100
                
                trades.append(Trade(
                    entry_date=current_trade_entry_date,
                    entry_price=entry_price,
                    exit_date=date,
                    exit_price=close,
                    size=position * entry_price,
                    pnl=pnl_dollars,
                    pnl_pct=pnl_pct,
                ))
                
                position = 0.0
                in_position = False
                peak_price = 0.0
    
    # Cierre forzoso al final
    if in_position:
        last_close = data_aligned["Close"].iloc[-1]
        sale_value = position * last_close
        commission = sale_value * commission_pct
        capital += sale_value - commission
        
        cost_basis = position * entry_price + (position * entry_price * commission_pct)
        pnl_dollars = (sale_value - commission) - cost_basis
        pnl_pct = ((sale_value - commission) / cost_basis - 1) * 100
        
        trades.append(Trade(
            entry_date=current_trade_entry_date,
            entry_price=entry_price,
            exit_date=data_aligned.index[-1],
            exit_price=last_close,
            size=position * entry_price,
            pnl=pnl_dollars,
            pnl_pct=pnl_pct,
        ))
    
    equity_curve = pd.Series(equity_values, index=data_aligned.index)
    
    result = BacktestResult(strategy_name=strategy_name, initial_capital=initial_capital, trades=trades, equity_curve=equity_curve)
    
    final_value = equity_curve.iloc[-1]
    result.total_return_pct = ((final_value / initial_capital) - 1) * 100
    
    years = (data_aligned.index[-1] - data_aligned.index[0]).days / 365.25
    if years > 0 and final_value > 0:
        result.cagr = (((final_value / initial_capital) ** (1 / years)) - 1) * 100
    
    bh_return = ((data_aligned["Close"].iloc[-1] / data_aligned["Close"].iloc[0]) - 1) * 100
    result.buy_hold_return_pct = bh_return
    
    daily_returns = equity_curve.pct_change().dropna()
    if len(daily_returns) > 0 and daily_returns.std() > 0:
        result.sharpe_ratio = (daily_returns.mean() / daily_returns.std()) * np.sqrt(252)
    
    rolling_max = equity_curve.cummax()
    drawdown = (equity_curve - rolling_max) / rolling_max
    result.max_drawdown_pct = abs(drawdown.min()) * 100
    
    result.total_trades = len(trades)
    if trades:
        wins = [t for t in trades if t.pnl > 0]
        losses = [t for t in trades if t.pnl <= 0]
        result.win_rate = (len(wins) / len(trades)) * 100
        
        gross_profit = sum(t.pnl for t in wins) if wins else 0
        gross_loss = abs(sum(t.pnl for t in losses)) if losses else 0.001
        result.profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")
        
        result.avg_trade_pnl_pct = np.mean([t.pnl_pct for t in trades])
    
    return result


# ─────────────────────────────────────────────
# ESTRATEGIAS V3 - GESTIÓN ACTIVA
# ─────────────────────────────────────────────

def entry_sma200(data: pd.DataFrame) -> pd.Series:
    """Entrada simple: precio > SMA200."""
    sma_200 = sma(data["Close"], 200)
    signals = pd.Series(0, index=data.index, dtype=float)
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]):
            continue
        signals.iloc[i] = 1 if data["Close"].iloc[i] > sma_200.iloc[i] else 0
    
    return signals


def exit_on_sma_cross(data: pd.DataFrame, position: float, idx: int) -> bool:
    """Salida cuando el precio cruza por debajo de SMA 50."""
    if len(data) < 50 or idx < 50:
        return False
    
    sma_50 = data["Close"].rolling(50).mean().iloc[idx]
    close = data["Close"].iloc[idx]
    
    return pd.notna(sma_50) and close < sma_50


def strategy_sma200_trailing_5pct(data: pd.DataFrame) -> BacktestResult:
    """v3.1: SMA200 entrada + Trailing Stop 5%"""
    return run_backtest_advanced(
        data, 
        entry_func=entry_sma200,
        strategy_name="v3.1 SMA200 + Trail 5%",
        trailing_stop_pct=0.05
    )


def strategy_sma200_trailing_8pct(data: pd.DataFrame) -> BacktestResult:
    """v3.2: SMA200 entrada + Trailing Stop 8%"""
    return run_backtest_advanced(
        data, 
        entry_func=entry_sma200,
        strategy_name="v3.2 SMA200 + Trail 8%",
        trailing_stop_pct=0.08
    )


def strategy_sma200_trailing_12pct(data: pd.DataFrame) -> BacktestResult:
    """v3.3: SMA200 entrada + Trailing Stop 12%"""
    return run_backtest_advanced(
        data, 
        entry_func=entry_sma200,
        strategy_name="v3.3 SMA200 + Trail 12%",
        trailing_stop_pct=0.12
    )


def strategy_sma200_exit_sma50(data: pd.DataFrame) -> BacktestResult:
    """v3.4: Entrada SMA200, salida cuando precio < SMA50"""
    return run_backtest_advanced(
        data, 
        entry_func=entry_sma200,
        exit_func=exit_on_sma_cross,
        strategy_name="v3.4 SMA200 in / SMA50 out"
    )


def strategy_chandelier_exit(data: pd.DataFrame) -> BacktestResult:
    """
    v3.5: Chandelier Exit (ATR-based trailing stop)
    Entrada: precio > SMA200
    Salida: precio cae 3x ATR desde el pico más alto
    """
    def chandelier_exit_func(data_slice: pd.DataFrame, position: float, idx: int) -> bool:
        if len(data_slice) < 14 or idx < 14:
            return False
        
        high_series = data_slice["High"]
        low_series = data_slice["Low"] 
        close_series = data_slice["Close"]
        
        atr_values = atr(high_series, low_series, close_series, 14)
        
        if pd.isna(atr_values.iloc[idx]):
            return False
        
        # Chandelier: máximo alto de las últimas 22 velas - 3*ATR
        lookback_high = high_series.iloc[max(0, idx-22):idx+1].max()
        chandelier_level = lookback_high - (3 * atr_values.iloc[idx])
        
        return close_series.iloc[idx] < chandelier_level
    
    return run_backtest_advanced(
        data,
        entry_func=entry_sma200,
        exit_func=chandelier_exit_func,
        strategy_name="v3.5 SMA200 + Chandelier Exit"
    )


def strategy_sma200_with_profit_target(data: pd.DataFrame) -> BacktestResult:
    """
    v3.6: SMA200 entrada + Take Profit parcial a 15%
    (Simulación simplificada: cierra todo al alcanzar 15% ganancia)
    """
    def profit_target_exit(data_slice: pd.DataFrame, position: float, idx: int) -> bool:
        # Necesitamos saber el precio de entrada - lo pasaremos via closure
        if not hasattr(profit_target_exit, 'entry_price'):
            return False
        
        current_price = data_slice["Close"].iloc[idx]
        gain_pct = (current_price / profit_target_exit.entry_price - 1) * 100
        
        return gain_pct >= 15.0
    
    # Wrapper para capturar entry price
    def entry_with_tracking(data: pd.DataFrame) -> pd.Series:
        signals = entry_sma200(data)
        # Guardar referencia al primer precio de entrada
        first_valid = signals[signals == 1]
        if len(first_valid) > 0:
            profit_target_exit.entry_price = data.loc[first_valid.index[0], "Close"]
        return signals
    
    return run_backtest_advanced(
        data,
        entry_func=entry_with_tracking,
        exit_func=profit_target_exit,
        strategy_name="v3.6 SMA200 + TP 15%"
    )


# ─────────────────────────────────────────────
# EJECUCIÓN
# ─────────────────────────────────────────────

def load_data(ticker: str = "SPY", start: str = "2010-01-01") -> pd.DataFrame:
    print(f"📥 Descargando {ticker} desde {start}...")
    data = yf.download(ticker, start=start, progress=False)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    print(f"   ✅ {len(data)} velas cargadas ({data.index[0].date()} → {data.index[-1].date()})")
    return data


def run_all_v3(data: pd.DataFrame, initial_capital: float = 10_000.0):
    
    print("\n" + "=" * 60)
    print("  BACKTEST v3 — GESTIÓN ACTIVA DE SALIDAS")
    print("=" * 60)
    
    results = []
    
    strategies = [
        lambda d: strategy_sma200_trailing_5pct(d),
        lambda d: strategy_sma200_trailing_8pct(d),
        lambda d: strategy_sma200_trailing_12pct(d),
        lambda d: strategy_sma200_exit_sma50(d),
        lambda d: strategy_chandelier_exit(d),
    ]
    
    for strat_func in strategies:
        result = strat_func(data)
        results.append(result)
        print(f"\n{result.summary()}")
    
    # Tabla comparativa
    print("\n" + "=" * 60)
    print("  TABLA COMPARATIVA v3 (ordenada por Sharpe)")
    print("=" * 60)
    
    comparison = pd.DataFrame({
        "Estrategia": [r.strategy_name for r in results],
        "Retorno %": [round(r.total_return_pct, 2) for r in results],
        "CAGR %": [round(r.cagr, 2) for r in results],
        "Sharpe": [round(r.sharpe_ratio, 2) for r in results],
        "Max DD %": [round(r.max_drawdown_pct, 2) for r in results],
        "Win Rate %": [round(r.win_rate, 1) for r in results],
        "PF": [round(r.profit_factor, 2) if r.profit_factor != float("inf") else "∞" for r in results],
        "Trades": [r.total_trades for r in results],
    })
    
    comparison = comparison.sort_values("Sharpe", ascending=False).reset_index(drop=True)
    print(comparison.to_string(index=False))
    
    # Referencia
    print("\n📌 Mejores de versiones anteriores:")
    print(f"   Buy & Hold:      Retorno 724%, CAGR 13.3%, Sharpe 0.83, DD 33.2%")
    print(f"   SMA 200 Filter:  Retorno 311%, CAGR 8.7%,  Sharpe 0.81, DD 20.7%")
    
    return results


if __name__ == "__main__":
    data = load_data("SPY", start="2010-01-01")
    results = run_all_v3(data)