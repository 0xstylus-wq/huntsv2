"""
Script simple para verificar si es momento de rebalancear el Portfolio 60/40.
Uso: python check_rebalance.py

Te dice:
- Cuánto tiempo ha pasado desde el último rebalanceo
- Si las ponderaciones se desviaron >5% del objetivo (60/40)
- Acción recomendada
"""

import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta
import warnings
warnings.filterwarnings("ignore")


def check_portfolio_status(initial_date: str = "2024-01-01", 
                          spy_pct: float = 0.6, 
                          tlt_pct: float = 0.4):
    """
    Verifica el estado actual del portfolio.
    
    Args:
        initial_date: Fecha de inicio/inversión inicial
        spy_pct: Porcentaje objetivo en SPY (default 60%)
        tlt_pct: Porcentaje objetivo en TLT (default 40%)
    """
    
    print("=" * 60)
    print("  VERIFICACIÓN DE PORTFOLIO 60/40")
    print("=" * 60)
    print(f"\n📅 Fecha de inicio: {initial_date}")
    print(f"🎯 Objetivo: {spy_pct*100:.0f}% SPY / {tlt_pct*100:.0f}% TLT\n")
    
    # Descargar datos
    spy = yf.download("SPY", start=initial_date, progress=False)
    tlt = yf.download("TLT", start=initial_date, progress=False)
    
    if isinstance(spy.columns, pd.MultiIndex):
        spy.columns = spy.columns.get_level_values(0)
    if isinstance(tlt.columns, pd.MultiIndex):
        tlt.columns = tlt.columns.get_level_values(0)
    
    # Precios actuales
    current_spy_price = spy["Close"].iloc[-1]
    current_tlt_price = tlt["Close"].iloc[-1]
    
    # Precios iniciales
    initial_spy_price = spy["Close"].iloc[0]
    initial_tlt_price = tlt["Close"].iloc[0]
    
    # Retornos desde inicio
    spy_return = ((current_spy_price / initial_spy_price) - 1) * 100
    tlt_return = ((current_tlt_price / initial_tlt_price) - 1) * 100
    
    print(f"📊 Rendimiento desde {initial_date}:")
    print(f"   SPY: {spy_return:+.2f}% (${initial_spy_price:.2f} → ${current_spy_price:.2f})")
    print(f"   TLT: {tlt_return:+.2f}% (${initial_tlt_price:.2f} → ${current_tlt_price:.2f})")
    
    # Calcular ponderaciones actuales (asumiendo inversión inicial 50/50 en $)
    initial_investment = 10_000  # ejemplo
    spy_value = (initial_investment * spy_pct) * (current_spy_price / initial_spy_price)
    tlt_value = (initial_investment * tlt_pct) * (current_tlt_price / initial_tlt_price)
    
    total_value = spy_value + tlt_value
    current_spy_weight = spy_value / total_value
    current_tlt_weight = tlt_value / total_value
    
    print(f"\n💼 Estado Actual del Portfolio:")
    print(f"   Valor SPY: ${spy_value:,.2f} ({current_spy_weight*100:.1f}%)")
    print(f"   Valor TLT: ${tlt_value:,.2f} ({current_tlt_weight*100:.1f}%)")
    print(f"   Total:     ${total_value:,.2f}")
    
    # Verificar desviación
    spy_deviation = abs(current_spy_weight - spy_pct) * 100
    tlt_deviation = abs(current_tlt_weight - tlt_pct) * 100
    
    print(f"\n📐 Desviación del Objetivo:")
    print(f"   SPY: {spy_deviation:.1f}% (objetivo: {spy_pct*100:.0f}%)")
    print(f"   TLT: {tlt_deviation:.1f}% (objetivo: {tlt_pct*100:.0f}%)")
    
    # Días desde el último rebalanceo (aproximado)
    days_since_start = (spy.index[-1] - spy.index[0]).days
    months_since_start = days_since_start / 30
    
    print(f"\n⏰ Tiempo:")
    print(f"   Días desde inicio: {days_since_start}")
    print(f"   Meses aproximados: {months_since_start:.1f}")
    
    # Recomendación
    print("\n" + "=" * 60)
    print("  RECOMENDACIÓN")
    print("=" * 60)
    
    if spy_deviation > 5 or tlt_deviation > 5:
        print("\n🔴 ACCIÓN REQUERIDA: Rebalancear AHORA")
        print(f"   - Vender ${abs(spy_value - total_value * spy_pct):,.2f} de {'SPY' if current_spy_weight > spy_pct else 'TLT'}")
        print(f"   - Comprar ${abs(tlt_value - total_value * tlt_pct):,.2f} de {'TLT' if current_spy_weight > spy_pct else 'SPY'}")
    elif months_since_start >= 1:
        print("\n🟡 REBALANCEO PERIÓDICO SUGERIDO")
        print("   - Ha pasado más de 1 mes desde el inicio")
        print("   - Considera rebalancear a 60/40 aunque la desviación sea pequeña")
    else:
        print("\n🟢 TODO EN ORDEN")
        print("   - La desviación es menor al 5%")
        print("   - No es necesario rebalancear aún")
    
    print("\n" + "=" * 60)


if __name__ == "__main__":
    # Puedes cambiar la fecha de inicio según cuando invertiste
    check_portfolio_status(
        initial_date="2024-01-01",  # Cambia esto a tu fecha real
        spy_pct=0.6,
        tlt_pct=0.4
    )