#!/usr/bin/env python3
"""
Download multi-asset data for backtesting
Descarga datos de múltiples tickers populares para probar estrategias
"""

import yfinance as yf
import pandas as pd
from pathlib import Path
import warnings
warnings.filterwarnings('ignore')

print("="*80)
print("DESCARGANDO DATOS MULTI-ASSET")
print("="*80)

# Tickers populares para probar
tickers = [
    'SPY',   # S&P 500 ETF (ya lo tenemos)
    'QQQ',   # Nasdaq 100 ETF
    'IWM',   # Russell 2000 ETF (small caps)
    'AAPL',  # Apple
    'MSFT',  # Microsoft
    'GOOGL', # Alphabet
    'AMZN',  # Amazon
    'TSLA',  # Tesla
    'NVDA',  # NVIDIA
    'META',  # Meta (Facebook)
]

output_dir = Path("data/daily")
output_dir.mkdir(parents=True, exist_ok=True)

print(f"\nDescargando {len(tickers)} tickers...\n")

for ticker in tickers:
    print(f"📥 Descargando {ticker}...")
    
    try:
        # Descargar datos diarios (últimos 10 años)
        data = yf.download(ticker, start='2015-01-01', end='2026-12-09', progress=False)
        
        if len(data) == 0:
            print(f"   ⚠️ No data available for {ticker}")
            continue
        
        # Aplanar MultiIndex si existe (yfinance a veces lo devuelve así)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        
        # Guardar como parquet
        output_file = output_dir / f"{ticker.lower()}_daily.parquet"
        data.to_parquet(output_file)
        
        print(f"   ✓ Guardado: {output_file} ({len(data)} días)")
        print(f"     Período: {data.index[0].strftime('%Y-%m-%d')} to {data.index[-1].strftime('%Y-%m-%d')}")
        current_price = float(data['Close'].iloc[-1])
        print(f"     Precio actual: ${current_price:.2f}")
        
    except Exception as e:
        print(f"   ❌ Error downloading {ticker}: {e}")

print("\n" + "="*80)
print("DESCARGA COMPLETADA")
print("="*80)
print(f"\nArchivos guardados en: {output_dir}/")
print("\nAhora puedes ejecutar: python3 multi_asset_backtest.py")