"""
SPY Strategy Engine - Framework para diseñar, evaluar e iterar estrategias.
Uso: python strategy_engine.py
"""

import yfinance as yf
import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from typing import Callable
import warnings
warnings.filterwarnings("ignore")

# ─────────────────────────────────────────────
# 1. DESCARGA DE DATOS
# ─────────────────────────────────────────────

def load_data(ticker: str = "SPY", start: str = "2010-01-01") -> pd.DataFrame:
    """Descarga datos históricos OHLCV."""
    print(f"📥 Descargando {ticker} desde {start}...")
    data = yf.download(ticker, start=start, progress=False)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    print(f"   ✅ {len(data)} velas cargadas ({data.index[0].date()} → {data.index[-1].date()})")
    return data


# ─────────────────────────────────────────────
# 2. INDICADORES TÉCNICOS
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

def bollinger_bands(series: pd.Series, period: int = 20, std_dev: float = 2.0):
    mid = sma(series, period)
    std = series.rolling(window=period).std()
    upper = mid + (std * std_dev)
    lower = mid - (std * std_dev)
    return upper, mid, lower

def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()


# ─────────────────────────────────────────────
# 3. MOTOR DE BACKTESTING
# ─────────────────────────────────────────────

@dataclass
class Trade:
    entry_date: pd.Timestamp
    entry_price: float
    exit_date: pd.Timestamp | None = None
    exit_price: float | None = None
    size: float = 0.0          # posición en $ (capital invertido)
    pnl: float = 0.0           # ganancia/pérdida en $
    pnl_pct: float = 0.0       # ganancia/pérdida en %

@dataclass
class BacktestResult:
    strategy_name: str
    initial_capital: float = 10_000.0
    trades: list[Trade] = field(default_factory=list)
    equity_curve: pd.Series | None = None
    
    # Métricas calculadas automáticamente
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
    commission_pct: float = 0.001,   # 0.1% por operación (comisión + slippage)
) -> BacktestResult:
    """
    signal_func debe devolver una Serie con:
      1  = comprar / mantener largo
      0  = fuera del mercado (cash)
     -1  = vender corto (opcional, soportado pero no usado por defecto)
    """
    signals = signal_func(data)
    
    # Eliminar NaN en señales iniciales
    valid_signals = signals.dropna()
    data_aligned = data.loc[valid_signals.index]
    signals_clean = valid_signals
    
    capital = initial_capital
    position = 0.0        # cantidad de acciones
    entry_price = 0.0
    trades: list[Trade] = []
    equity_values = []
    
    in_position = False
    current_trade_entry_date = None
    
    for i in range(len(data_aligned)):
        date = data_aligned.index[i]
        close = data_aligned["Close"].iloc[i]
        signal = signals_clean.iloc[i]
        
        # Calcular equity actual
        if in_position:
            current_equity = capital + (position * close)
        else:
            current_equity = capital
        
        equity_values.append(current_equity)
        
        # Lógica de entrada/salida
        if signal == 1 and not in_position:
            # COMPRAR
            position_size_dollars = capital * 0.95  # usar 95% del capital (dejar margen)
            commission = position_size_dollars * commission_pct
            shares_bought = (position_size_dollars - commission) / close
            
            capital -= position_size_dollars
            position = shares_bought
            entry_price = close
            in_position = True
            current_trade_entry_date = date
            
        elif signal == 0 and in_position:
            # VENDER
            sale_value = position * close
            commission = sale_value * commission_pct
            capital += sale_value - commission
            
            pnl_dollars = (sale_value - commission) - (position * entry_price + (position * entry_price * commission_pct))
            pnl_pct = ((sale_value - commission) / (position * entry_price) - 1) * 100
            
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
    
    # Forzar cierre al final si hay posición abierta
    if in_position:
        last_close = data_aligned["Close"].iloc[-1]
        sale_value = position * last_close
        commission = sale_value * commission_pct
        capital += sale_value - commission
        
        pnl_dollars = (sale_value - commission) - (position * entry_price + (position * entry_price * commission_pct))
        pnl_pct = ((sale_value - commission) / (position * entry_price) - 1) * 100
        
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
    
    # ── Calcular métricas ──
    result = BacktestResult(strategy_name=strategy_name, initial_capital=initial_capital, trades=trades, equity_curve=equity_curve)
    
    final_value = equity_curve.iloc[-1]
    result.total_return_pct = ((final_value / initial_capital) - 1) * 100
    
    years = (data_aligned.index[-1] - data_aligned.index[0]).days / 365.25
    if years > 0 and final_value > 0:
        result.cagr = (((final_value / initial_capital) ** (1 / years)) - 1) * 100
    
    # Buy & Hold comparison
    bh_return = ((data_aligned["Close"].iloc[-1] / data_aligned["Close"].iloc[0]) - 1) * 100
    result.buy_hold_return_pct = bh_return
    
    # Sharpe Ratio (daily returns, anualizado, rf=0 para simplificar)
    daily_returns = equity_curve.pct_change().dropna()
    if len(daily_returns) > 0 and daily_returns.std() > 0:
        result.sharpe_ratio = (daily_returns.mean() / daily_returns.std()) * np.sqrt(252)
    
    # Max Drawdown
    rolling_max = equity_curve.cummax()
    drawdown = (equity_curve - rolling_max) / rolling_max
    result.max_drawdown_pct = abs(drawdown.min()) * 100
    
    # Trade stats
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
# 4. ESTRATEGIAS PREDEFINIDAS (para iterar)
# ─────────────────────────────────────────────

def strategy_buy_and_hold(data: pd.DataFrame) -> pd.Series:
    """Siempre en mercado."""
    return pd.Series(1, index=data.index)

def strategy_sma_crossover(data: pd.DataFrame, fast: int = 20, slow: int = 50) -> pd.Series:
    """Cruce de SMA rápida/lenta. Compra cuando la rápida cruza hacia arriba."""
    sma_fast = sma(data["Close"], fast)
    sma_slow = sma(data["Close"], slow)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    in_position = False
    
    for i in range(len(data)):
        if np.isnan(sma_fast.iloc[i]) or np.isnan(sma_slow.iloc[i]):
            continue
        
        if sma_fast.iloc[i] > sma_slow.iloc[i] and not in_position:
            signals.iloc[i] = 1
            in_position = True
        elif sma_fast.iloc[i] < sma_slow.iloc[i] and in_position:
            signals.iloc[i] = 0
            in_position = False
    
    return signals

def strategy_sma200_filter(data: pd.DataFrame) -> pd.Series:
    """Solo compra cuando el precio está por encima de la SMA 200."""
    sma_200 = sma(data["Close"], 200)
    signals = pd.Series(0, index=data.index, dtype=float)
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]):
            continue
        signals.iloc[i] = 1 if data["Close"].iloc[i] > sma_200.iloc[i] else 0
    
    return signals

def strategy_rsi_mean_reversion(data: pd.DataFrame, oversold: int = 30, overbought: int = 70) -> pd.Series:
    """Mean reversion con RSI. Compra en sobreventa, vende en sobrecompra."""
    rsi_values = rsi(data["Close"], 14)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    in_position = False
    
    for i in range(len(data)):
        if np.isnan(rsi_values.iloc[i]):
            continue
        
        if rsi_values.iloc[i] < oversold and not in_position:
            signals.iloc[i] = 1
            in_position = True
        elif rsi_values.iloc[i] > overbought and in_position:
            signals.iloc[i] = 0
            in_position = False
    
    return signals

def strategy_bollinger_mean_reversion(data: pd.DataFrame, period: int = 20, std_dev: float = 2.0) -> pd.Series:
    """Compra cuando el precio toca la banda inferior, vende en la media."""
    upper, mid, lower = bollinger_bands(data["Close"], period, std_dev)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    in_position = False
    
    for i in range(len(data)):
        if np.isnan(lower.iloc[i]):
            continue
        
        close = data["Close"].iloc[i]
        
        if close <= lower.iloc[i] and not in_position:
            signals.iloc[i] = 1
            in_position = True
        elif close >= mid.iloc[i] and in_position:
            signals.iloc[i] = 0
            in_position = False
    
    return signals

def strategy_ema_trend_momentum(data: pd.DataFrame, ema_period: int = 50) -> pd.Series:
    """Compra cuando el precio está sobre la EMA y el momentum es positivo."""
    ema_val = ema(data["Close"], ema_period)
    momentum = data["Close"].pct_change(20)  # retorno a 20 días
    
    signals = pd.Series(0, index=data.index, dtype=float)
    
    for i in range(len(data)):
        if np.isnan(ema_val.iloc[i]) or np.isnan(momentum.iloc[i]):
            continue
        
        above_ema = data["Close"].iloc[i] > ema_val.iloc[i]
        positive_momentum = momentum.iloc[i] > 0
        
        signals.iloc[i] = 1 if (above_ema and positive_momentum) else 0
    
    return signals


# ─────────────────────────────────────────────
# 5. EJECUCIÓN PRINCIPAL - COMPARAR TODAS
# ─────────────────────────────────────────────

def run_all_strategies(data: pd.DataFrame, initial_capital: float = 10_000.0):
    """Ejecuta todas las estrategias y muestra comparativa."""
    
    strategies = {
        "Buy & Hold": lambda d: strategy_buy_and_hold(d),
        "SMA Crossover (20/50)": lambda d: strategy_sma_crossover(d, 20, 50),
        "SMA 200 Filter": lambda d: strategy_sma200_filter(d),
        "RSI Mean Reversion (30/70)": lambda d: strategy_rsi_mean_reversion(d),
        "Bollinger Mean Rev (20,2σ)": lambda d: strategy_bollinger_mean_reversion(d),
        "EMA Trend + Momentum": lambda d: strategy_ema_trend_momentum(d),
    }
    
    results = []
    print("\n" + "=" * 60)
    print("  EJECUTANDO BACKTESTS — SPY (2010 → hoy)")
    print("=" * 60)
    
    for name, func in strategies.items():
        result = run_backtest(data, func, strategy_name=name, initial_capital=initial_capital)
        results.append(result)
        print(f"\n{result.summary()}")
    
    # ── Tabla comparativa ──
    print("\n" + "=" * 60)
    print("  TABLA COMPARATIVA FINAL")
    print("=" * 60)
    
    comparison = pd.DataFrame({
        "Estrategia": [r.strategy_name for r in results],
        "Retorno %": [round(r.total_return_pct, 2) for r in results],
        "CAGR %": [round(r.cagr, 2) for r in results],
        "Sharpe": [round(r.sharpe_ratio, 2) for r in results],
        "Max DD %": [round(r.max_drawdown_pct, 2) for r in results],
        "Win Rate %": [round(r.win_rate, 1) for r in results],
        "Trades": [r.total_trades for r in results],
    })
    
    comparison = comparison.sort_values("Sharpe", ascending=False).reset_index(drop=True)
    print(comparison.to_string(index=False))
    
    return results


# ─────────────────────────────────────────────
# 6. MAIN
# ─────────────────────────────────────────────

if __name__ == "__main__":
    data = load_data("SPY", start="2010-01-01")
    results = run_all_strategies(data, initial_capital=10_000.0)
    
    print("\n💡 Próximos pasos:")
    print("   - Ajustar parámetros de las estrategias existentes")
    print("   - Crear nuevas combinando indicadores")
    print("   - Agregar filtros de volatilidad o volumen")
    print("   - Optimizar con walk-forward analysis")