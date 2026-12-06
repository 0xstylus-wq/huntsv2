"""
SPY Strategy Engine v4 - Rotación de Activos y Combinaciones.
Insight final: SPY solo no basta para batter Buy & Hold en un bull market largo.

Estrategias v4:
1. Rotación SPY ↔ TLT (bonos) — cuando SPY cae, ir a bonos
2. Rotación SPY ↔ Cash + Momentum — ir a cash si momentum negativo
3. Portfolio 60/40 rebalanceado mensualmente
4. Risk Paragement simple (SPY + Bonos ponderado por volatilidad)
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


# ─────────────────────────────────────────────
# MOTOR DE BACKTESTING MULTI-ASSET
# ─────────────────────────────────────────────

@dataclass
class BacktestResult:
    strategy_name: str
    initial_capital: float = 10_000.0
    equity_curve: pd.Series | None = None
    
    total_return_pct: float = 0.0
    cagr: float = 0.0
    sharpe_ratio: float = 0.0
    max_drawdown_pct: float = 0.0
    buy_hold_spy_pct: float = 0.0

    def summary(self) -> str:
        return f"""
╔══════════════════════════════════════════════════╗
║  {self.strategy_name:<42} ║
╠══════════════════════════════════════════════════╣
║  Retorno Total:       {self.total_return_pct:>8.2f}%          ║
║  CAGR:                {self.cagr:>8.2f}%          ║
║  Buy&Hold SPY:        {self.buy_hold_spy_pct:>8.2f}%          ║
║  Sharpe Ratio:        {self.sharpe_ratio:>8.2f}           ║
║  Max Drawdown:        {self.max_drawdown_pct:>8.2f}%          ║
╚══════════════════════════════════════════════════╝"""


def run_multi_asset_backtest(
    data_dict: dict[str, pd.DataFrame],
    allocation_func: Callable[[pd.DataFrame, dict[str, pd.DataFrame]], dict[str, float]],
    strategy_name: str = "Strategy",
    initial_capital: float = 10_000.0,
    rebalance_freq: int = 21,  # días entre rebalanceos
) -> BacktestResult:
    """
    allocation_func devuelve dict {ticker: peso} que suma 1.0
    Se recalcula cada `rebalance_freq` días.
    """
    
    # Alinear todos los datos por fecha
    all_dates = None
    for df in data_dict.values():
        if all_dates is None:
            all_dates = df.index
        else:
            all_dates = all_dates.intersection(df.index)
    
    aligned_data = {ticker: df.loc[all_dates] for ticker, df in data_dict.items()}
    
    capital = initial_capital
    current_alloc = {}  # {ticker: valor_en_dolares}
    equity_values = []
    
    tickers = list(aligned_data.keys())
    
    for i, date in enumerate(all_dates):
        # Rebalanceo periódico
        if i % rebalance_freq == 0 or not current_alloc:
            weights = allocation_func(aligned_data[tickers[0]], aligned_data)
            
            # Validar que las ponderaciones sumen ~1
            total_weight = sum(weights.values())
            if abs(total_weight - 1.0) > 0.01:
                # Normalizar
                weights = {k: v/total_weight for k, v in weights.items()}
            
            current_alloc = {ticker: capital * weight for ticker, weight in weights.items()}
        
        # Calcular equity actual basado en precios actuales
        current_equity = 0.0
        for ticker in tickers:
            if ticker in current_alloc and ticker in aligned_data:
                price = aligned_data[ticker]["Close"].iloc[i]
                # Asumimos que la asignación se mantiene proporcionalmente
                # (simplificación: no trackeamos shares, solo valor)
                current_equity += current_alloc[ticker] * (price / aligned_data[ticker]["Close"].iloc[0])
        
        equity_values.append(current_equity)
    
    equity_curve = pd.Series(equity_values, index=all_dates)
    
    result = BacktestResult(strategy_name=strategy_name, initial_capital=initial_capital, equity_curve=equity_curve)
    
    final_value = equity_curve.iloc[-1]
    result.total_return_pct = ((final_value / initial_capital) - 1) * 100
    
    years = (all_dates[-1] - all_dates[0]).days / 365.25
    if years > 0 and final_value > 0:
        result.cagr = (((final_value / initial_capital) ** (1 / years)) - 1) * 100
    
    # Buy & Hold SPY como referencia
    spy_data = aligned_data.get("SPY")
    if spy_data is not None:
        bh_return = ((spy_data["Close"].iloc[-1] / spy_data["Close"].iloc[0]) - 1) * 100
        result.buy_hold_spy_pct = bh_return
    
    daily_returns = equity_curve.pct_change().dropna()
    if len(daily_returns) > 0 and daily_returns.std() > 0:
        result.sharpe_ratio = (daily_returns.mean() / daily_returns.std()) * np.sqrt(252)
    
    rolling_max = equity_curve.cummax()
    drawdown = (equity_curve - rolling_max) / rolling_max
    result.max_drawdown_pct = abs(drawdown.min()) * 100
    
    return result


# ─────────────────────────────────────────────
# ESTRATEGIAS V4 - ROTACIÓN Y DIVERSIFICACIÓN
# ─────────────────────────────────────────────

def load_multi_data(tickers: list[str], start: str = "2010-01-01") -> dict[str, pd.DataFrame]:
    """Descarga múltiples tickers."""
    print(f"📥 Descargando {', '.join(tickers)} desde {start}...")
    
    data_dict = {}
    for ticker in tickers:
        data = yf.download(ticker, start=start, progress=False)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        data_dict[ticker] = data
        print(f"   ✅ {ticker}: {len(data)} velas")
    
    return data_dict


def alloc_always_spy(spy_data: pd.DataFrame, all_data: dict[str, pd.DataFrame]) -> dict[str, float]:
    """Siempre 100% SPY (control)."""
    return {"SPY": 1.0}


def alloc_60_40(spy_data: pd.DataFrame, all_data: dict[str, pd.DataFrame]) -> dict[str, float]:
    """Portfolio 60/40 clásico."""
    return {"SPY": 0.6, "TLT": 0.4}


def alloc_risk_parity(spy_data: pd.DataFrame, all_data: dict[str, pd.DataFrame]) -> dict[str, float]:
    """
    Risk Paragement simple: pondera por inverso de volatilidad.
    Activo más volátil recibe menos peso.
    """
    spy_vol = spy_data["Close"].pct_change().rolling(60).std().iloc[-1]
    tlt_vol = all_data["TLT"]["Close"].pct_change().rolling(60).std().iloc[-1]
    
    if pd.isna(spy_vol) or pd.isna(tlt_vol) or spy_vol == 0 or tlt_vol == 0:
        return {"SPY": 0.5, "TLT": 0.5}
    
    # Peso inverso a volatilidad
    spy_weight = (1/spy_vol) / ((1/spy_vol) + (1/tlt_vol))
    tlt_weight = 1 - spy_weight
    
    return {"SPY": spy_weight, "TLT": tlt_weight}


def alloc_momentum_rotation(spy_data: pd.DataFrame, all_data: dict[str, pd.DataFrame]) -> dict[str, float]:
    """
    Rotación por momentum: 
    - Si SPY tiene momentum positivo (retorno 3m > 0): 100% SPY
    - Si SPY momentum negativo: 100% TLT (bonos como refugio)
    """
    spy_momentum = spy_data["Close"].pct_change(63).iloc[-1]  # 3 meses
    
    if pd.isna(spy_momentum):
        return {"SPY": 0.5, "TLT": 0.5}
    
    if spy_momentum > 0:
        return {"SPY": 1.0, "TLT": 0.0}
    else:
        return {"SPY": 0.0, "TLT": 1.0}


def alloc_dual_momentum_with_cash(spy_data: pd.DataFrame, all_data: dict[str, pd.DataFrame]) -> dict[str, float]:
    """
    Momentum dual + Cash:
    - SPY momentum > 0 Y TLT momentum > 0: 60/40
    - Solo SPY positivo: 100% SPY  
    - Solo TLT positivo: 100% TLT
    - Ninguno positivo: 50% cash (simulado como 0% retorno)
    """
    spy_mom = spy_data["Close"].pct_change(63).iloc[-1]
    tlt_mom = all_data["TLT"]["Close"].pct_change(63).iloc[-1]
    
    if pd.isna(spy_mom) or pd.isna(tlt_mom):
        return {"SPY": 0.5, "TLT": 0.5}
    
    spy_positive = spy_mom > 0
    tlt_positive = tlt_mom > 0
    
    if spy_positive and tlt_positive:
        return {"SPY": 0.6, "TLT": 0.4}
    elif spy_positive:
        return {"SPY": 1.0, "TLT": 0.0}
    elif tlt_positive:
        return {"SPY": 0.0, "TLT": 1.0}
    else:
        # Ambos negativos → cash (simplificado: 50% cada uno para no perder todo)
        return {"SPY": 0.25, "TLT": 0.25}


def alloc_trend_filter_rotation(spy_data: pd.DataFrame, all_data: dict[str, pd.DataFrame]) -> dict[str, float]:
    """
    Filtro de tendencia + rotación:
    - SPY > SMA200: 80% SPY, 20% TLT
    - SPY < SMA200: 20% SPY, 80% TLT
    """
    sma_200 = sma(spy_data["Close"], 200)
    
    if pd.isna(sma_200.iloc[-1]):
        return {"SPY": 0.5, "TLT": 0.5}
    
    current_price = spy_data["Close"].iloc[-1]
    
    if current_price > sma_200.iloc[-1]:
        return {"SPY": 0.8, "TLT": 0.2}
    else:
        return {"SPY": 0.2, "TLT": 0.8}


# ─────────────────────────────────────────────
# EJECUCIÓN
# ─────────────────────────────────────────────

def run_all_v4(initial_capital: float = 10_000.0):
    
    # Descargar SPY y TLT (bonos del tesoro a 20+ años)
    data_dict = load_multi_data(["SPY", "TLT"], start="2010-01-01")
    
    print("\n" + "=" * 60)
    print("  BACKTEST v4 — ROTACIÓN Y DIVERSIFICACIÓN")
    print("=" * 60)
    
    strategies = {
        "v4.0 Always SPY (control)": alloc_always_spy,
        "v4.1 Portfolio 60/40": alloc_60_40,
        "v4.2 Risk Parity (SPY+TLT)": alloc_risk_parity,
        "v4.3 Momentum Rotation": alloc_momentum_rotation,
        "v4.4 Dual Momentum + Cash": alloc_dual_momentum_with_cash,
        "v4.5 Trend Filter Rotation": alloc_trend_filter_rotation,
    }
    
    results = []
    
    for name, alloc_func in strategies.items():
        result = run_multi_asset_backtest(
            data_dict=data_dict,
            allocation_func=alloc_func,
            strategy_name=name,
            initial_capital=initial_capital,
            rebalance_freq=21  # mensual
        )
        results.append(result)
        print(f"\n{result.summary()}")
    
    # Tabla comparativa
    print("\n" + "=" * 60)
    print("  TABLA COMPARATIVA v4 (ordenada por Sharpe)")
    print("=" * 60)
    
    comparison = pd.DataFrame({
        "Estrategia": [r.strategy_name for r in results],
        "Retorno %": [round(r.total_return_pct, 2) for r in results],
        "CAGR %": [round(r.cagr, 2) for r in results],
        "Sharpe": [round(r.sharpe_ratio, 2) for r in results],
        "Max DD %": [round(r.max_drawdown_pct, 2) for r in results],
    })
    
    comparison = comparison.sort_values("Sharpe", ascending=False).reset_index(drop=True)
    print(comparison.to_string(index=False))
    
    # Referencia histórica
    print("\n📌 Mejores estrategias anteriores (SPY solo):")
    print(f"   Buy & Hold SPY:   Retorno 724%, CAGR 13.3%, Sharpe 0.83, DD 33.2%")
    print(f"   SMA 200 Filter:   Retorno 311%, CAGR 8.7%,  Sharpe 0.81, DD 20.7%")
    
    return results


if __name__ == "__main__":
    results = run_all_v4()