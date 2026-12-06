"""
SPY Strategy Engine v2 - Iteraciones basadas en resultados de v1.
Hallazgos clave:
  - SMA 200 Filter: mejor Sharpe (0.81), DD reducido a 20%
  - Buy & Hold: máximo retorno pero DD brutal (33%)
  - Estrategias de mean reversion puras: no funcionan bien en SPY

Estrategia v2: combinar trend filter + momentum + gestión de riesgo
"""

import yfinance as yf
import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from typing import Callable
import warnings
warnings.filterwarnings("ignore")


# ─────────────────────────────────────────────
# INDICADORES (reutilizados)
# ─────────────────────────────────────────────

def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period).mean()

def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()

def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(window=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()


# ─────────────────────────────────────────────
# MOTOR DE BACKTESTING (mejorado con trailing stop)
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


def run_backtest(
    data: pd.DataFrame,
    signal_func: Callable[[pd.DataFrame], pd.Series],
    strategy_name: str = "Strategy",
    initial_capital: float = 10_000.0,
    commission_pct: float = 0.001,
) -> BacktestResult:
    signals = signal_func(data)
    
    valid_signals = signals.dropna()
    data_aligned = data.loc[valid_signals.index]
    signals_clean = valid_signals
    
    capital = initial_capital
    position = 0.0
    entry_price = 0.0
    trades: list[Trade] = []
    equity_values = []
    
    in_position = False
    current_trade_entry_date = None
    
    for i in range(len(data_aligned)):
        date = data_aligned.index[i]
        close = data_aligned["Close"].iloc[i]
        signal = signals_clean.iloc[i]
        
        if in_position:
            current_equity = capital + (position * close)
        else:
            current_equity = capital
        
        equity_values.append(current_equity)
        
        if signal == 1 and not in_position:
            position_size_dollars = capital * 0.95
            commission = position_size_dollars * commission_pct
            shares_bought = (position_size_dollars - commission) / close
            
            capital -= position_size_dollars
            position = shares_bought
            entry_price = close
            in_position = True
            current_trade_entry_date = date
            
        elif signal == 0 and in_position:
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
# ESTRATEGIAS V2 - ITERACIONES MEJORADAS
# ─────────────────────────────────────────────

def strategy_sma200_with_rsi_filter(data: pd.DataFrame) -> pd.Series:
    """
    v2.1: SMA 200 + Filtro RSI
    Compra solo si precio > SMA200 Y RSI < 70 (evita comprar en sobrecompra).
    Sale cuando precio cae bajo SMA200 O RSI > 80.
    """
    sma_200 = sma(data["Close"], 200)
    rsi_values = rsi(data["Close"], 14)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    in_position = False
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]) or np.isnan(rsi_values.iloc[i]):
            continue
        
        close = data["Close"].iloc[i]
        above_sma = close > sma_200.iloc[i]
        
        if above_sma and rsi_values.iloc[i] < 70 and not in_position:
            signals.iloc[i] = 1
            in_position = True
        elif (not above_sma or rsi_values.iloc[i] > 80) and in_position:
            signals.iloc[i] = 0
            in_position = False
    
    return signals


def strategy_dual_momentum(data: pd.DataFrame) -> pd.Series:
    """
    v2.2: Momentum Dual (1 mes + 3 meses)
    Compra si retorno a 1 mes > 0 Y retorno a 3 meses > 0.
    Sale si cualquiera de los dos diventa negativo.
    Basado en investigación de momentum en índices.
    """
    mom_1m = data["Close"].pct_change(21)   # ~1 mes
    mom_3m = data["Close"].pct_change(63)   # ~3 meses
    
    signals = pd.Series(0, index=data.index, dtype=float)
    
    for i in range(len(data)):
        if np.isnan(mom_1m.iloc[i]) or np.isnan(mom_3m.iloc[i]):
            continue
        
        positive_1m = mom_1m.iloc[i] > 0
        positive_3m = mom_3m.iloc[i] > 0
        
        signals.iloc[i] = 1 if (positive_1m and positive_3m) else 0
    
    return signals


def strategy_sma200_plus_momentum(data: pd.DataFrame) -> pd.Series:
    """
    v2.3: SMA 200 + Momentum combinados
    Filtro de tendencia (SMA200) + confirmación de momentum.
    Solo entra si ambas condiciones se cumplen.
    """
    sma_200 = sma(data["Close"], 200)
    mom_3m = data["Close"].pct_change(63)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]) or np.isnan(mom_3m.iloc[i]):
            continue
        
        above_sma = data["Close"].iloc[i] > sma_200.iloc[i]
        positive_momentum = mom_3m.iloc[i] > 0
        
        signals.iloc[i] = 1 if (above_sma and positive_momentum) else 0
    
    return signals


def strategy_vol_adjusted_trend(data: pd.DataFrame) -> pd.Series:
    """
    v2.4: Trend + Ajuste por Volatilidad
    Usa SMA200 como filtro, pero reduce posición cuando la volatilidad (ATR%) es alta.
    Señal proporcional a la fuerza de la tendencia.
    """
    sma_200 = sma(data["Close"], 200)
    atr_values = atr(data["High"], data["Low"], data["Close"], 14)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]) or np.isnan(atr_values.iloc[i]):
            continue
        
        close = data["Close"].iloc[i]
        atr_pct = (atr_values.iloc[i] / close) * 100
        
        # Si estamos sobre SMA200 y volatilidad no es extrema (< 3%)
        if close > sma_200.iloc[i] and atr_pct < 3.0:
            signals.iloc[i] = 1
        else:
            signals.iloc[i] = 0
    
    return signals


def strategy_ma_stack(data: pd.DataFrame) -> pd.Series:
    """
    v2.5: Apilamiento de Medias Móviles (SMA 20 > 50 > 200)
    Compra solo cuando las tres medias están alineadas alcistas.
    Sale cuando se rompe la alineación (precio < SMA 50).
    """
    sma_20 = sma(data["Close"], 20)
    sma_50 = sma(data["Close"], 50)
    sma_200 = sma(data["Close"], 200)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    in_position = False
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]):
            continue
        
        close = data["Close"].iloc[i]
        
        # Alineación alcista: SMA20 > SMA50 > SMA200
        bullish_stack = (sma_20.iloc[i] > sma_50.iloc[i]) and (sma_50.iloc[i] > sma_200.iloc[i])
        
        if bullish_stack and not in_position:
            signals.iloc[i] = 1
            in_position = True
        elif close < sma_50.iloc[i] and in_position:  # salida cuando rompe SMA50
            signals.iloc[i] = 0
            in_position = False
    
    return signals


def strategy_consecutive_gains_filter(data: pd.DataFrame) -> pd.Series:
    """
    v2.6: Filtro de días consecutivos positivos + SMA200
    Compra si el mercado lleva 3+ días negativos seguidos (rebote) 
    o si está en tendencia alcista sobre SMA200.
    """
    sma_200 = sma(data["Close"], 200)
    
    # Contar días consecutivos negativos
    daily_change = data["Close"].diff()
    negative_streak = pd.Series(0, index=data.index)
    streak = 0
    
    for i in range(len(daily_change)):
        if daily_change.iloc[i] < 0:
            streak += 1
        else:
            streak = 0
        negative_streak.iloc[i] = streak
    
    signals = pd.Series(0, index=data.index, dtype=float)
    in_position = False
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]):
            continue
        
        close = data["Close"].iloc[i]
        above_sma = close > sma_200.iloc[i]
        
        # Entrada: tendencia alcista O rebote después de 3+ días negativos
        entry_signal = above_sma or (negative_streak.iloc[i] >= 3)
        
        if entry_signal and not in_position:
            signals.iloc[i] = 1
            in_position = True
        elif not above_sma and negative_streak.iloc[i] < 5 and in_position:
            # Salir solo si pierde SMA200 Y no está en pánico de caída libre
            signals.iloc[i] = 0
            in_position = False
    
    return signals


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


def run_all_v2(data: pd.DataFrame, initial_capital: float = 10_000.0):
    
    strategies = {
        "v2.1 SMA200 + RSI Filter": lambda d: strategy_sma200_with_rsi_filter(d),
        "v2.2 Dual Momentum (1M+3M)": lambda d: strategy_dual_momentum(d),
        "v2.3 SMA200 + Momentum": lambda d: strategy_sma200_plus_momentum(d),
        "v2.4 Vol-Adjusted Trend": lambda d: strategy_vol_adjusted_trend(d),
        "v2.5 MA Stack (20>50>200)": lambda d: strategy_ma_stack(d),
        "v2.6 Consecutive Gains + SMA200": lambda d: strategy_consecutive_gains_filter(d),
    }
    
    results = []
    print("\n" + "=" * 60)
    print("  BACKTEST v2 — ITERACIONES MEJORADAS")
    print("=" * 60)
    
    for name, func in strategies.items():
        result = run_backtest(data, func, strategy_name=name, initial_capital=initial_capital)
        results.append(result)
        print(f"\n{result.summary()}")
    
    # Tabla comparativa
    print("\n" + "=" * 60)
    print("  TABLA COMPARATIVA v2 (ordenada por Sharpe)")
    print("=" * 60)
    
    comparison = pd.DataFrame({
        "Estrategia": [r.strategy_name for r in results],
        "Retorno %": [round(r.total_return_pct, 2) for r in results],
        "CAGR %": [round(r.cagr, 2) for r in results],
        "Sharpe": [round(r.sharpe_ratio, 2) for r in results],
        "Max DD %": [round(r.max_drawdown_pct, 2) for r in results],
        "Win Rate %": [round(r.win_rate, 1) for r in results],
        "PF": [round(r.profit_factor, 2) for r in results],
        "Trades": [r.total_trades for r in results],
    })
    
    comparison = comparison.sort_values("Sharpe", ascending=False).reset_index(drop=True)
    print(comparison.to_string(index=False))
    
    # Referencia: Buy & Hold y SMA200 de v1
    print("\n📌 Referencia v1:")
    print(f"   Buy & Hold:     Retorno 724%, CAGR 13.3%, Sharpe 0.83, DD 33.2%")
    print(f"   SMA 200 Filter: Retorno 311%, CAGR 8.7%,  Sharpe 0.81, DD 20.7%")
    
    return results


if __name__ == "__main__":
    data = load_data("SPY", start="2010-01-01")
    results = run_all_v2(data)