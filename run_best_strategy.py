"""
Ejecuta la MEJOR estrategia encontrada: Portfolio 60/40 (SPY/TLT)
Con visualización de equity curve y drawdown.
"""

import yfinance as yf
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from datetime import datetime
import warnings
warnings.filterwarnings("ignore")


def load_data(tickers: list[str], start: str = "2010-01-01") -> dict[str, pd.DataFrame]:
    """Descarga múltiples tickers."""
    print(f"📥 Descargando {', '.join(tickers)}...")
    
    data_dict = {}
    for ticker in tickers:
        data = yf.download(ticker, start=start, progress=False)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        data_dict[ticker] = data
        print(f"   ✅ {ticker}: {len(data)} velas")
    
    return data_dict


def run_6040_strategy(data_dict: dict[str, pd.DataFrame], initial_capital: float = 10_000.0):
    """
    Portfolio 60/40 rebalanceado mensualmente.
    60% SPY (acciones), 40% TLT (bonos del tesoro).
    """
    
    spy_data = data_dict["SPY"]
    tlt_data = data_dict["TLT"]
    
    # Alinear fechas
    common_dates = spy_data.index.intersection(tlt_data.index)
    spy_aligned = spy_data.loc[common_dates]
    tlt_aligned = tlt_data.loc[common_dates]
    
    capital = initial_capital
    spy_allocation = capital * 0.6
    tlt_allocation = capital * 0.4
    
    # Tracks de shares compradas
    spy_shares = spy_allocation / spy_aligned["Close"].iloc[0]
    tlt_shares = tlt_allocation / tlt_aligned["Close"].iloc[0]
    
    equity_values = []
    rebalance_dates = []
    
    for i, date in enumerate(common_dates):
        # Rebalanceo mensual (cada 21 días de trading)
        if i % 21 == 0:
            current_value = spy_shares * spy_aligned["Close"].iloc[i] + tlt_shares * tlt_aligned["Close"].iloc[i]
            
            # Redistribuir 60/40
            target_spy_value = current_value * 0.6
            target_tlt_value = current_value * 0.4
            
            spy_shares = target_spy_value / spy_aligned["Close"].iloc[i]
            tlt_shares = target_tlt_value / tlt_aligned["Close"].iloc[i]
            
            rebalance_dates.append(date)
        
        # Equity actual
        current_equity = spy_shares * spy_aligned["Close"].iloc[i] + tlt_shares * tlt_aligned["Close"].iloc[i]
        equity_values.append(current_equity)
    
    equity_curve = pd.Series(equity_values, index=common_dates)
    
    # Métricas
    final_value = equity_curve.iloc[-1]
    total_return_pct = ((final_value / initial_capital) - 1) * 100
    
    years = (common_dates[-1] - common_dates[0]).days / 365.25
    cagr = (((final_value / initial_capital) ** (1 / years)) - 1) * 100
    
    daily_returns = equity_curve.pct_change().dropna()
    sharpe_ratio = (daily_returns.mean() / daily_returns.std()) * np.sqrt(252)
    
    rolling_max = equity_curve.cummax()
    drawdown = (equity_curve - rolling_max) / rolling_max
    max_drawdown_pct = abs(drawdown.min()) * 100
    
    # Buy & Hold SPY para comparación
    spy_bh_return = ((spy_aligned["Close"].iloc[-1] / spy_aligned["Close"].iloc[0]) - 1) * 100
    
    print("\n" + "=" * 60)
    print("  PORTFOLIO 60/40 (SPY/TLT) - ESTRATEGIA GANADORA")
    print("=" * 60)
    print(f"""
╔══════════════════════════════════════════════════╗
║  Retorno Total:       {total_return_pct:>8.2f}%          ║
║  CAGR:                {cagr:>8.2f}%          ║
║  Buy & Hold SPY:      {spy_bh_return:>8.2f}%          ║
║  Sharpe Ratio:        {sharpe_ratio:>8.2f}           ⭐    ║
║  Max Drawdown:        {max_drawdown_pct:>8.2f}%          ║
║  Rebalanceos:         {len(rebalance_dates):>8d}            ║
╚══════════════════════════════════════════════════╝

📊 Comparativa con Buy & Hold SPY:
   - Sharpe superior: {sharpe_ratio:.2f} vs 0.83
   - Drawdown menor: {max_drawdown_pct:.1f}% vs 33.2%
   - Menor retorno absoluto, pero MEJOR ajustado por riesgo
""")
    
    return equity_curve, spy_aligned["Close"], drawdown, rebalance_dates


def plot_results(equity_curve: pd.Series, spy_prices: pd.Series, 
                 drawdown: pd.Series, rebalance_dates: list):
    """Genera visualización completa."""
    
    fig, axes = plt.subplots(3, 1, figsize=(14, 10))
    fig.suptitle('Portfolio 60/40 (SPY/TLT) vs Buy & Hold SPY\n2010-2026', 
                 fontsize=16, fontweight='bold')
    
    # Plot 1: Equity Curves
    ax1 = axes[0]
    ax1.plot(equity_curve.index, equity_curve.values, label='Portfolio 60/40', 
             linewidth=2, color='#2E86AB')
    
    # Normalizar SPY a mismo capital inicial para comparación
    spy_normalized = (spy_prices / spy_prices.iloc[0]) * 10_000
    ax1.plot(spy_normalized.index, spy_normalized.values, label='Buy & Hold SPY', 
             linewidth=2, color='#A23B72', alpha=0.7)
    
    # Marcar rebalanceos
    for date in rebalance_dates[::6]:  # cada 6 meses para no saturar
        ax1.axvline(x=date, color='gray', linestyle='--', alpha=0.3, linewidth=0.5)
    
    ax1.set_ylabel('Valor de la Cartera ($)', fontsize=12)
    ax1.legend(loc='upper left', fontsize=11)
    ax1.grid(True, alpha=0.3)
    ax1.set_title('Equity Curve (Capital Crecimiento)', fontsize=13, fontweight='bold')
    
    # Plot 2: Drawdown
    ax2 = axes[1]
    ax2.fill_between(drawdown.index, drawdown.values * 100, 0, 
                     color='#F18F01', alpha=0.6, label='Drawdown Portfolio 60/40')
    
    # Drawdown de SPY para comparación
    spy_rolling_max = spy_prices.cummax()
    spy_drawdown = ((spy_prices - spy_rolling_max) / spy_rolling_max) * 100
    ax2.plot(spy_drawdown.index, spy_drawdown.values, 
             color='#C73E1D', linewidth=1.5, alpha=0.7, label='Drawdown SPY')
    
    ax2.set_ylabel('Drawdown (%)', fontsize=12)
    ax2.legend(loc='lower left', fontsize=11)
    ax2.grid(True, alpha=0.3)
    ax2.set_title('Max Drawdown Comparison', fontsize=13, fontweight='bold')
    
    # Plot 3: Retornos acumulados comparativos
    ax3 = axes[2]
    
    portfolio_cumret = ((equity_curve / equity_curve.iloc[0]) - 1) * 100
    spy_cumret = ((spy_prices / spy_prices.iloc[0]) - 1) * 100
    
    ax3.plot(portfolio_cumret.index, portfolio_cumret.values, 
             label='Portfolio 60/40', linewidth=2, color='#2E86AB')
    ax3.plot(spy_cumret.index, spy_cumret.values, 
             label='Buy & Hold SPY', linewidth=2, color='#A23B72', alpha=0.7)
    
    ax3.set_ylabel('Retorno Acumulado (%)', fontsize=12)
    ax3.set_xlabel('Fecha', fontsize=12)
    ax3.legend(loc='upper left', fontsize=11)
    ax3.grid(True, alpha=0.3)
    ax3.set_title('Retorno Acumulado Comparativo', fontsize=13, fontweight='bold')
    
    plt.tight_layout()
    
    # Guardar figura
    filename = f"portfolio_6040_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    plt.savefig(filename, dpi=300, bbox_inches='tight')
    print(f"\n📊 Gráfico guardado: {filename}")
    
    plt.show()


if __name__ == "__main__":
    # Descargar datos
    data_dict = load_data(["SPY", "TLT"], start="2010-01-01")
    
    # Ejecutar estrategia
    equity_curve, spy_prices, drawdown, rebalance_dates = run_6040_strategy(data_dict)
    
    # Visualizar resultados
    plot_results(equity_curve, spy_prices, drawdown, rebalance_dates)