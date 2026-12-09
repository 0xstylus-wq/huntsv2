"""
Obtener Put/Call Ratio REAL desde múltiples fuentes
- Barchart.com (scraping)
- TheTrading.Tools (scraping)  
- CBOE (si está disponible gratis)
"""

import requests
from bs4 import BeautifulSoup
import pandas as pd
from pathlib import Path
import json
from datetime import datetime
import warnings
warnings.filterwarnings('ignore')

# Configurar rutas
CACHE_DIR = Path("data/options_flow")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("OBTENIENDO PUT/CALL RATIO REAL DESDE MÚLTIPLES FUENTES")
print("=" * 70)

# ============================================================================
# 1. BARChart.com - Más detallado, por expiration
# ============================================================================
def get_pcr_from_barchart(ticker="SPY"):
    """
    Scraping de Barchart.com para obtener PCR detallado
    
    Returns:
        dict con put/call volume, OI, ratio por expiration
    """
    
    url = f"https://www.barchart.com/etfs-funds/quotes/{ticker}/put-call-ratios"
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        print(f"\n[1/3] Scraping Barchart.com para {ticker}...")
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        
        # Buscar la tabla principal con datos de PCR
        # Barchart muestra: Put Vol, Call Vol, Total Vol, Put/Call Vol, etc.
        
        import re
        text = soup.get_text()
        
        # Extraer totales generales
        result = {
            'source': 'barchart',
            'ticker': ticker,
            'timestamp': datetime.now().isoformat(),
        }
        
        # Buscar Put/Call Volume Ratio general
        pcr_vol_match = re.search(r'Put/Call\s+Volume\s+Ratio\s+(\d+\.\d+)', text, re.IGNORECASE)
        if pcr_vol_match:
            result['pcr_volume_ratio'] = float(pcr_vol_match.group(1))
        
        # Buscar Put Volume Total
        put_vol_match = re.search(r'Put\s+Volume\s+Total\s+([\d,]+)', text, re.IGNORECASE)
        if put_vol_match:
            result['put_volume_total'] = int(put_vol_match.group(1).replace(',', ''))
        
        # Buscar Call Volume Total  
        call_vol_match = re.search(r'Call\s+Volume\s+Total\s+([\d,]+)', text, re.IGNORECASE)
        if call_vol_match:
            result['call_volume_total'] = int(call_vol_match.group(1).replace(',', ''))
        
        # Buscar Put/Call OI Ratio
        pcr_oi_match = re.search(r'Put/Call\s+Open\s+Interest\s+Ratio\s+(\d+\.\d+)', text, re.IGNORECASE)
        if pcr_oi_match:
            result['pcr_oi_ratio'] = float(pcr_oi_match.group(1))
        
        print(f"  ✓ Barchart: PCR Vol={result.get('pcr_volume_ratio', 'N/A')}, " +
              f"PutVol={result.get('put_volume_total', 'N/A'):,}, " +
              f"CallVol={result.get('call_volume_total', 'N/A'):,}")
        
        return result
        
    except Exception as e:
        print(f"  ✗ Error scrapeando Barchart: {e}")
        return None

# ============================================================================
# 2. TheTrading.Tools - Más simple, solo ratio total/equity/index
# ============================================================================
def get_pcr_from_trading_tools():
    """
    Scraping de thetrading.tools para PCR de CBOE
    
    Returns:
        dict con total, equity, index put/call ratios
    """
    
    url = "https://www.thetrading.tools/put-call-ratio"
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        print(f"\n[2/3] Scraping TheTrading.Tools...")
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        text = soup.get_text()
        
        import re
        
        result = {
            'source': 'thetrading.tools',
            'timestamp': datetime.now().isoformat(),
        }
        
        # El texto tiene: "Total put/callCBOE · 2026-12-070.92"
        # Buscar el patrón específico después de la fecha
        total_match = re.search(r'CBOE\s*·\s*\d{4}-\d{2}-\d{2}(\d+\.\d+)', text)
        if total_match:
            result['pcr_total'] = float(total_match.group(1))
        
        # Buscar "Equity0.60" o similar
        equity_match = re.search(r'Equity(\d+\.\d+)', text)
        if equity_match:
            result['pcr_equity'] = float(equity_match.group(1))
        
        # Buscar "Index1.03" o similar  
        index_match = re.search(r'Index(\d+\.\d+)', text)
        if index_match:
            result['pcr_index'] = float(index_match.group(1))
        
        print(f"  ✓ TheTrading.Tools: Total={result.get('pcr_total', 'N/A')}, " +
              f"Equity={result.get('pcr_equity', 'N/A')}, " +
              f"Index={result.get('pcr_index', 'N/A')}")
        
        return result
        
    except Exception as e:
        print(f"  ✗ Error scrapeando TheTrading.Tools: {e}")
        return None

# ============================================================================
# 3. Combinar y guardar resultados
# ============================================================================
def get_all_pcr_sources(ticker="SPY"):
    """Obtener PCR desde todas las fuentes disponibles"""
    
    results = {}
    
    # Fuente 1: Barchart
    barchart_data = get_pcr_from_barchart(ticker)
    if barchart_data:
        results['barchart'] = barchart_data
    
    # Fuente 2: TheTrading.Tools
    trading_tools_data = get_pcr_from_trading_tools()
    if trading_tools_data:
        results['trading_tools'] = trading_tools_data
    
    # Guardar todo en cache
    cache_file = CACHE_DIR / f"{ticker}_pcr_all_sources.json"
    with open(cache_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    print(f"\n✓ Resultados guardados en: {cache_file}")
    
    return results

# ============================================================================
# EJECUCIÓN PRINCIPAL
# ============================================================================
if __name__ == "__main__":
    
    # Obtener PCR desde todas las fuentes
    all_pcr = get_all_pcr_sources("SPY")
    
    print("\n" + "=" * 70)
    print("RESUMEN DE PUT/CALL RATIOS OBTENIDOS")
    print("=" * 70)
    
    if 'barchart' in all_pcr:
        bc = all_pcr['barchart']
        print(f"\n📊 BARCHART.COM:")
        print(f"   Put/Call Volume Ratio: {bc.get('pcr_volume_ratio', 'N/A')}")
        print(f"   Put Volume Total: {bc.get('put_volume_total', 'N/A'):,}")
        print(f"   Call Volume Total: {bc.get('call_volume_total', 'N/A'):,}")
        print(f"   Put/Call OI Ratio: {bc.get('pcr_oi_ratio', 'N/A')}")
    
    if 'trading_tools' in all_pcr:
        tt = all_pcr['trading_tools']
        print(f"\n📊 THETRADING.TOOLS:")
        print(f"   Total PCR: {tt.get('pcr_total', 'N/A')}")
        print(f"   Equity PCR: {tt.get('pcr_equity', 'N/A')}")
        print(f"   Index PCR: {tt.get('pcr_index', 'N/A')}")
        
        # Interpretar señal
        pcr_total = tt.get('pcr_total')
        if pcr_total:
            if pcr_total > 1.0:
                signal = "BULLISH (miedo excesivo → oportunidad de compra)"
            elif pcr_total < 0.7:
                signal = "BEARISH (codicia excesiva → cautela)"
            else:
                signal = "NEUTRAL"
            
            print(f"\n🎯 SEÑAL ACTUAL: {signal}")
    
    print("\n" + "=" * 70)
    print("OBTENCIÓN DE PCR COMPLETADA")
    print("=" * 70)