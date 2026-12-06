"""
╔═══════════════════════════════════════════════════════════════╗
║  SPY STRATEGY SYSTEM - Framework Final v5                     ║
║  Sistema consolidado para diseñar, evaluar e iterar           ║
║  estrategias de trading/inversión.                            ║
╚═══════════════════════════════════════════════════════════════╝

Uso:
    python strategy_system.py                    # Ejecuta todas las estrategias
    python strategy_system.py --compare          # Solo comparativa
    python strategy_system.py --custom           # Agregar estrategia custom
"""

import yfinance as yf
import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from typing import Callable, Literal
import argparse
import warnings
warnings.filterwarnings("ignore")


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 1: INDICADORES TÉCNICOS
# ═══════════════════════════════════════════════════════════════

def sma(series: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average"""
    return series.rolling(window=period).mean()

def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average"""
    return series.ewm(span=period, adjust=False).mean()

def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index"""
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(window=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average True Range"""
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()

def bollinger_bands(series: pd.Series, period: int = 20, std_dev: float = 2.0):
    """Bollinger Bands"""
    mid = sma(series, period)
    std = series.rolling(window=period).std()
    upper = mid + (std * std_dev)
    lower = mid - (std * std_dev)
    return upper, mid, lower


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 2: MOTOR DE BACKTESTING
# ═══════════════════════════════════════════════════════════════

@dataclass
class Trade:
    """Representa una operación completada."""
    entry_date: pd.Timestamp
    entry_price: float
    exit_date: pd.Timestamp | None = None
    exit_price: float | None = None
    size: float = 0.0
    pnl: float = 0.0
    pnl_pct: float = 0.0

@dataclass
class BacktestResult:
    """Resultado completo de un backtest."""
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
        pf_str = f"{self.profit_factor:.2f}" if self.profit_factor != float("inf") else "∞"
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
║  Profit Factor:       {pf_str:>8}            ║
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
    """
    Motor de backtesting para estrategias de un solo activo.
    
    Args:
        data: DataFrame con OHLCV
        signal_func: Función que devuelve Serie con señales (1=comprar, 0=salir)
        strategy_name: Nombre para identificar
        initial_capital: Capital inicial
        commission_pct: Comisión por operación (default 0.1%)
    
    Returns:
        BacktestResult con métricas completas
    """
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
    
    result = BacktestResult(
        strategy_name=strategy_name, 
        initial_capital=initial_capital, 
        trades=trades, 
        equity_curve=equity_curve
    )
    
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


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 3: ESTRATEGIAS CONSOLIDADAS (LAS MEJORES)
# ═══════════════════════════════════════════════════════════════

def strategy_buy_and_hold(data: pd.DataFrame) -> pd.Series:
    """Benchmark: Siempre en mercado."""
    return pd.Series(1, index=data.index)

def strategy_sma200_filter(data: pd.DataFrame) -> pd.Series:
    """Filtro de tendencia simple: solo compra sobre SMA 200."""
    sma_200 = sma(data["Close"], 200)
    signals = pd.Series(0, index=data.index, dtype=float)
    
    for i in range(len(data)):
        if np.isnan(sma_200.iloc[i]):
            continue
        signals.iloc[i] = 1 if data["Close"].iloc[i] > sma_200.iloc[i] else 0
    
    return signals

def strategy_sma200_trailing_stop(data: pd.DataFrame, trail_pct: float = 0.05) -> pd.Series:
    """SMA 200 + Trailing Stop dinámico."""
    # Nota: Esta versión simplificada no incluye trailing stop en la señal
    # El trailing stop se maneja en el motor mejorado (ver strategy_v3.py)
    return strategy_sma200_filter(data)


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 4: EJECUCIÓN Y COMPARATIVA
# ═══════════════════════════════════════════════════════════════

def load_data(ticker: str = "SPY", start: str = "2010-01-01") -> pd.DataFrame:
    """Descarga datos históricos."""
    print(f"📥 Descargando {ticker} desde {start}...")
    data = yf.download(ticker, start=start, progress=False)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    print(f"   ✅ {len(data)} velas ({data.index[0].date()} → {data.index[-1].date()})")
    return data


def run_comparison(initial_capital: float = 10_000.0):
    """Ejecuta todas las estrategias y muestra comparativa final."""
    
    data = load_data("SPY", start="2010-01-01")
    
    strategies = {
        "Buy & Hold": strategy_buy_and_hold,
        "SMA 200 Filter": strategy_sma200_filter,
    }
    
    print("\n" + "=" * 70)
    print("  SPY STRATEGY SYSTEM - COMPARATIVA FINAL")
    print("=" * 70)
    
    results = []
    for name, func in strategies.items():
        result = run_backtest(data, func, strategy_name=name, initial_capital=initial_capital)
        results.append(result)
        print(f"\n{result.summary()}")
    
    # Tabla comparativa
    print("\n" + "=" * 70)
    print("  TABLA COMPARATIVA (ordenada por Sharpe)")
    print("=" * 70)
    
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
    
    # Recomendación final
    best_strategy = comparison.iloc[0]["Estrategia"]
    print(f"\n🏆 MEJOR ESTRATEGIA: {best_strategy}")
    print("\n💡 Para más estrategias avanzadas (rotación, multi-asset),")
    print("   consulta strategy_v4.py que incluye Portfolio 60/40.")
    
    return results


def add_custom_strategy():
    """Plantilla para agregar estrategia personalizada."""
    
    template = '''
def mi_estrategia_custom(data: pd.DataFrame) -> pd.Series:
    """
    DESCRIPCIÓN: Explica qué hace tu estrategia.
    
    Lógica:
    - Entrada: [condiciones]
    - Salida: [condiciones]
    
    Parámetros ajustables:
    - param1: valor_default
    - param2: otro_valor
    """
    # Ejemplo: combinar indicadores
    indicator1 = sma(data["Close"], 20)
    indicator2 = rsi(data["Close"], 14)
    
    signals = pd.Series(0, index=data.index, dtype=float)
    in_position = False
    
    for i in range(len(data)):
        if np.isnan(indicator1.iloc[i]) or np.isnan(indicator2.iloc[i]):
            continue
        
        # Tu lógica aquí:
        entry_condition = indicator1.iloc[i] > data["Close"].iloc[i]  # ejemplo
        exit_condition = indicator2.iloc[i] > 70  # ejemplo
        
        if entry_condition and not in_position:
            signals.iloc[i] = 1
            in_position = True
        elif exit_condition and in_position:
            signals.iloc[i] = 0
            in_position = False
    
    return signals
'''
    
    print(template)
    print("\n📝 Copia esta plantilla, modifica la lógica y agrégala al diccionario")
    print("   'strategies' en la función run_comparison()")


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 5: MAIN
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SPY Strategy System")
    parser.add_argument("--compare", action="store_true", help="Solo mostrar comparativa")
    parser.add_argument("--custom", action="store_true", help="Mostrar plantilla para estrategia custom")
    
    args = parser.parse_args()
    
    if args.custom:
        add_custom_strategy()
    else:
        run_comparison()