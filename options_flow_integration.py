"""
╔═══════════════════════════════════════════════════════════════╗
║  INTEGRACIÓN OPTIONS FLOW REAL                                ║
║                                                               ║
║  Fuentes:                                                     ║
║  1. OptionCharts.io (scraping, 15 min delay)                 ║
║  2. Finnhub API (gratis, 60 calls/min)                       ║
║  3. Barchart.com (scraping alternativo)                      ║
║                                                               ║
║  Datos obtenidos:                                             ║
║  - Put/Call Ratio (PCR) actual e histórico                  ║
║  - Call/Put Volume y Premium                                ║
║  - Baseline rolling de 20 sesiones                          ║
╚══════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
import requests
from bs4 import BeautifulSoup
import time
from datetime import datetime, timedelta
from pathlib import Path
import json
import warnings
warnings.filterwarnings('ignore')

# Configurar rutas
DATA_DIR = Path("data/options_flow")
DATA_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 70)
print("INTEGRACIÓN OPTIONS FLOW REAL - SPY")
print("=" * 70)

# ============================================================================
# 1. SCRAPING DE OPTIONCHARTS.IO
# ============================================================================
def scrape_optioncharts_pcr(ticker: str = "SPY") -> dict:
    """
    Scraping del Put/Call Ratio desde OptionCharts.io
    
    Returns:
        dict con: pcr_volume, pcr_oi, call_volume, put_volume, timestamp
    """
    url = f"https://optioncharts.io/options/{ticker}"
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        
        # Buscar el PCR en la página
        # El texto contiene: "The put-call ratio is X.XX"
        text = soup.get_text()
        
        import re
        
        # Patrón para PCR de volumen
        pcr_match = re.search(r'put-call ratio is (\d+\.\d+)', text, re.IGNORECASE)
        if not pcr_match:
            raise ValueError("No se encontró el PCR en la página")
        
        pcr_volume = float(pcr_match.group(1))
        
        # Buscar volúmenes de calls y puts
        call_vol_match = re.search(r'Call Volume\s+([\d,]+)', text)
        put_vol_match = re.search(r'Put Volume\s+([\d,]+)', text)
        
        call_volume = int(call_vol_match.group(1).replace(',', '')) if call_vol_match else None
        put_volume = int(put_vol_match.group(1).replace(',', '')) if put_vol_match else None
        
        result = {
            'source': 'optioncharts',
            'ticker': ticker,
            'pcr_volume': pcr_volume,
            'call_volume': call_volume,
            'put_volume': put_volume,
            'timestamp': datetime.now().isoformat(),
            'delay_minutes': 15  # OptionCharts tiene 15 min delay en plan free
        }
        
        print(f"  ✓ OptionCharts: PCR={pcr_volume:.2f}, CallVol={call_volume:,}, PutVol={put_volume:,}")
        return result
        
    except Exception as e:
        print(f"  ✗ Error scrapeando OptionCharts: {e}")
        return None

# ============================================================================
# 2. API DE FINNHUB (PUT/CALL RATIO)
# ============================================================================
def get_finnhub_pcr(ticker: str = "SPY", api_key: str = None) -> dict:
    """
    Obtiene Put/Call Ratio desde Finnhub API
    
    Nota: Requiere API key gratuita de https://finnhub.io
    Límite: 60 calls/minuto en plan free
    
    Args:
        ticker: Símbolo del ticker (default: SPY)
        api_key: API key de Finnhub (o usar variable env FINNHUB_API_KEY)
    
    Returns:
        dict con PCR y metadata
    """
    import os
    
    if api_key is None:
        api_key = os.getenv('FINNHUB_API_KEY')
    
    if not api_key:
        print("  ⚠ Finnhub API key no configurada (variable env FINNHUB_API_KEY)")
        return None
    
    url = "https://finnhub.io/api/v1/stock/metric"
    params = {
        'symbol': ticker,
        'metric': 'all',
        'token': api_key
    }
    
    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        
        data = response.json()
        
        # Finnhub puede incluir opciones en某些 planes
        # Buscar campos relacionados con options/PCR
        if 'metric' in data:
            metrics = data['metric']
            
            # Algunos campos posibles:
            # - putCallRatio
            # - optionsPutVolume, optionsCallVolume
            
            pcr = metrics.get('putCallRatio')
            call_vol = metrics.get('optionsCallVolume')
            put_vol = metrics.get('optionsPutVolume')
            
            if pcr is not None:
                result = {
                    'source': 'finnhub',
                    'ticker': ticker,
                    'pcr_volume': float(pcr),
                    'call_volume': int(call_vol) if call_vol else None,
                    'put_volume': int(put_vol) if put_vol else None,
                    'timestamp': datetime.now().isoformat(),
                    'delay_minutes': 0  # Finnhub puede ser tiempo real según plan
                }
                
                print(f"  ✓ Finnhub: PCR={pcr:.2f}")
                return result
        
        print(f"  ⚠ Finnhub no devolvió datos de opciones para {ticker}")
        return None
        
    except Exception as e:
        print(f"  ✗ Error consultando Finnhub: {e}")
        return None

# ============================================================================
# 3. SCRAPING DE BARCHART (ALTERNATIVA)
# ============================================================================
def scrape_barchart_pcr(ticker: str = "SPY") -> dict:
    """
    Scraping del Put/Call Ratio desde Barchart.com
    
    URL: https://www.barchart.com/etfs-funds/quotes/{ticker}/put-call-ratios
    """
    url = f"https://www.barchart.com/etfs-funds/quotes/{ticker}/put-call-ratios"
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        
        # Barchart muestra una tabla con PCR por expiration
        # Buscar la fila total o el primer valor
        
        import re
        text = soup.get_text()
        
        # Patrón: "Put/Call Ratio X.XX"
        pcr_match = re.search(r'Put/Call\s+Ratio\s+(\d+\.\d+)', text, re.IGNORECASE)
        
        if pcr_match:
            pcr = float(pcr_match.group(1))
            
            result = {
                'source': 'barchart',
                'ticker': ticker,
                'pcr_volume': pcr,
                'timestamp': datetime.now().isoformat(),
                'delay_minutes': 15  # Barchart free tiene delay
            }
            
            print(f"  ✓ Barchart: PCR={pcr:.2f}")
            return result
        
        print(f"  ⚠ No se encontró PCR en Barchart")
        return None
        
    except Exception as e:
        print(f"  ✗ Error scrapeando Barchart: {e}")
        return None

# ============================================================================
# 4. OBTENER TODAS LAS FUENTES Y COMBINAR
# ============================================================================
def get_combined_pcr(ticker: str = "SPY", use_cache_minutes: int = 15) -> dict:
    """
    Obtiene PCR desde múltiples fuentes y combina con voting/average
    
    Args:
        ticker: Símbolo del ticker
        use_cache_minutes: Usar cache si ya se consultó hace < N minutos
    
    Returns:
        dict consolidado con PCR de todas las fuentes
    """
    cache_file = DATA_DIR / f"{ticker}_pcr_cache.json"
    
    # Verificar cache
    if cache_file.exists():
        with open(cache_file, 'r') as f:
            cached = json.load(f)
        
        cache_time = datetime.fromisoformat(cached['timestamp'])
        age_minutes = (datetime.now() - cache_time).total_seconds() / 60
        
        if age_minutes < use_cache_minutes:
            print(f"  ✓ Usando cache ({age_minutes:.1f} min old)")
            return cached
    
    print(f"\nConsultando fuentes para {ticker}...")
    
    results = []
    
    # Fuente 1: OptionCharts (scraping)
    oc_result = scrape_optioncharts_pcr(ticker)
    if oc_result:
        results.append(oc_result)
    
    time.sleep(1)  # Respetar rate limits
    
    # Fuente 2: Finnhub (API, si está configurada)
    fh_result = get_finnhub_pcr(ticker)
    if fh_result:
        results.append(fh_result)
    
    time.sleep(1)
    
    # Fuente 3: Barchart (scraping alternativo)
    bc_result = scrape_barchart_pcr(ticker)
    if bc_result:
        results.append(bc_result)
    
    if not results:
        print("  ✗ Ninguna fuente devolvió datos")
        return None
    
    # Combinar resultados (promedio ponderado o voting)
    pcrs = [r['pcr_volume'] for r in results if r.get('pcr_volume')]
    
    if not pcrs:
        print("  ✗ No hay valores de PCR válidos")
        return None
    
    # Usar mediana para robustez ante outliers
    pcr_median = np.median(pcrs)
    pcr_mean = np.mean(pcrs)
    
    combined = {
        'ticker': ticker,
        'pcr_volume': float(pcr_median),  # Mediana como valor principal
        'pcr_mean': float(pcr_mean),
        'sources': results,
        'n_sources': len(results),
        'timestamp': datetime.now().isoformat(),
        'confidence': 'high' if len(results) >= 2 else 'medium'
    }
    
    # Guardar cache
    with open(cache_file, 'w') as f:
        json.dump(combined, f, indent=2)
    
    print(f"\n✓ PCR combinado: {pcr_median:.2f} (mediana de {len(results)} fuentes)")
    
    return combined

# ============================================================================
# 5. HISTÓRICO DE PCR DESDE SYNCSTER (OPCIONES FLOW DIARIO)
# ============================================================================
def load_historical_pcr_from_syncster() -> pd.DataFrame:
    """
    Carga histórico de Put/Call Ratio desde el dataset de Syncster
    que ya descargamos en Fase 1
    
    Returns:
        DataFrame con columnas: date, pcr_volume, call_volume, put_volume
    """
    sample_file = Path("data/syncster/options_flow_daily_sample.parquet")
    
    if not sample_file.exists():
        print("  ⚠ Archivo de options flow no encontrado")
        return None
    
    try:
        df = pd.read_parquet(sample_file)
        
        # Calcular PCR por fila
        df['pcr_volume'] = df['put_volume'] / df['call_volume'].replace(0, np.nan)
        
        # Extraer fecha del timestamp si existe
        if 'ts' in df.columns:
            df['date'] = pd.to_datetime(df['ts']).dt.date
        else:
            df['date'] = range(len(df))  # Fallback
        
        # Seleccionar columnas relevantes
        result = df[['date', 'pcr_volume', 'call_volume', 'put_volume']].copy()
        result = result.dropna()
        
        print(f"  ✓ Histórico cargado: {len(result)} registros")
        print(f"    PCR promedio: {result['pcr_volume'].mean():.2f}")
        print(f"    Rango: {result['date'].min()} → {result['date'].max()}")
        
        return result
        
    except Exception as e:
        print(f"  ✗ Error cargando histórico: {e}")
        return None

# ============================================================================
# 6. CALCULAR BASELINE ROLLING DE 20 SESIONES
# ============================================================================
def calculate_pcr_baseline(historical_df: pd.DataFrame, window: int = 20) -> dict:
    """
    Calcula el baseline rolling del PCR (promedio móvil de N sesiones)
    
    Args:
        historical_df: DataFrame con histórico de PCR
        window: Ventana del promedio móvil (default: 20 sesiones)
    
    Returns:
        dict con baseline actual y estadísticas
    """
    if historical_df is None or len(historical_df) < window:
        print("  ⚠ Histórico insuficiente para calcular baseline")
        return None
    
    # Ordenar por fecha
    df = historical_df.sort_values('date')
    
    # Calcular promedio móvil
    df['pcr_ma'] = df['pcr_volume'].rolling(window=window, min_periods=1).mean()
    
    # Último valor del MA es el baseline actual
    current_baseline = df['pcr_ma'].iloc[-1]
    
    # Estadísticas descriptivas
    stats = {
        'current_baseline': float(current_baseline),
        'window': window,
        'n_sessions': len(df),
        'pcr_min': float(df['pcr_volume'].min()),
        'pcr_max': float(df['pcr_volume'].max()),
        'pcr_std': float(df['pcr_volume'].std()),
        'last_update': str(df['date'].iloc[-1])
    }
    
    print(f"  ✓ Baseline calculado: {current_baseline:.2f} (MA{window})")
    print(f"    Rango histórico: {stats['pcr_min']:.2f} - {stats['pcr_max']:.2f}")
    
    return stats

# ============================================================================
# 7. FUNCIÓN PRINCIPAL DE INTEGRACIÓN
# ============================================================================
def get_spy_options_signal() -> dict:
    """
    Función principal que obtiene señal de options flow para SPY
    
    Returns:
        dict con: signal ('bullish'/'bearish'/'neutral'), pcr_actual, baseline, deviation_pct
    """
    print("\n" + "=" * 70)
    print("OBTENIENDO SEÑAL DE OPTIONS FLOW - SPY")
    print("=" * 70)
    
    # Paso 1: Obtener PCR actual desde múltiples fuentes
    current_data = get_combined_pcr("SPY")
    
    if not current_data:
        return {'signal': 'neutral', 'reason': 'No se pudo obtener PCR actual'}
    
    pcr_actual = current_data['pcr_volume']
    
    # Paso 2: Cargar histórico desde Syncster
    print("\nCargando histórico de options flow...")
    historical_df = load_historical_pcr_from_syncster()
    
    # Paso 3: Calcular baseline
    print("\nCalculando baseline rolling...")
    baseline_data = calculate_pcr_baseline(historical_df, window=20)
    
    if not baseline_data:
        return {
            'signal': 'neutral',
            'pcr_actual': pcr_actual,
            'reason': 'No se pudo calcular baseline'
        }
    
    baseline = baseline_data['current_baseline']
    
    # Paso 4: Calcular desviación y generar señal
    deviation_pct = ((pcr_actual - baseline) / baseline) * 100
    
    print(f"\n{'='*70}")
    print("ANÁLISIS DE SEÑAL")
    print(f"{'='*70}")
    print(f"PCR Actual:     {pcr_actual:.2f}")
    print(f"Baseline (MA20): {baseline:.2f}")
    print(f"Desviación:     {deviation_pct:+.1f}%")
    
    # Interpretar según framework de RadarPulse
    if deviation_pct > 50:
        signal = 'bearish'
        interpretation = "PCR muy por encima del baseline → posible señal bajista macro"
    elif deviation_pct < -30:
        signal = 'bullish'  
        interpretation = "PCR muy por debajo del baseline → posible señal alcista macro"
    else:
        signal = 'neutral'
        interpretation = "PCR dentro del rango normal → sin señal clara"
    
    print(f"\n🎯 SEÑAL: {signal.upper()}")
    print(f"   {interpretation}")
    
    result = {
        'signal': signal,
        'pcr_actual': pcr_actual,
        'baseline': baseline,
        'deviation_pct': deviation_pct,
        'interpretation': interpretation,
        'sources': current_data.get('sources', []),
        'timestamp': datetime.now().isoformat()
    }
    
    # Guardar resultado
    signal_file = DATA_DIR / "spy_options_signal.json"
    with open(signal_file, 'w') as f:
        json.dump(result, f, indent=2)
    
    print(f"\n✓ Señal guardada en: {signal_file}")
    
    return result

# ============================================================================
# EJECUCIÓN PRINCIPAL
# ============================================================================
if __name__ == "__main__":
    # Obtener señal completa
    signal = get_spy_options_signal()
    
    print("\n" + "=" * 70)
    print("INTEGRACIÓN COMPLETADA")
    print("=" * 70)
    print(f"\nArchivos generados en: {DATA_DIR}/")
    for f in DATA_DIR.glob("*"):
        if f.is_file():
            size_kb = f.stat().st_size / 1024
            print(f"  - {f.name}: {size_kb:.1f} KB")