"""
Descargar options flow específico de SPY desde Syncster
"""

import pandas as pd
from datasets import load_dataset
from pathlib import Path

DATA_DIR = Path("data/syncster")
OUTPUT_FILE = DATA_DIR / "spy_options_flow_complete.parquet"

print("=" * 70)
print("DESCARGANDO OPTIONS FLOW COMPLETO DE SPY")
print("=" * 70)

print("\nCargando subset 'options_flow_daily' (streaming)...")

# Cargar en streaming para no saturar memoria
flow_ds = load_dataset(
    "syncster-data/historical-market-data",
    "options_flow_daily", 
    split="train",
    streaming=True
)

print("Filtrando por SPY...")

spy_rows = []
count = 0

for row in flow_ds:
    count += 1
    
    # Filtrar solo SPY
    if row.get('symbol') and 'SPY' in str(row['symbol']).upper():
        spy_rows.append(row)
        
        if len(spy_rows) % 100 == 0:
            print(f"  Procesadas {count:,} filas, encontradas {len(spy_rows)} de SPY")
    
    # Límite de seguridad (no descargar todo si es muy grande)
    if count > 1000000:  # Máximo 1M filas revisadas
        print(f"  ⚠ Límite alcanzado, deteniendo búsqueda")
        break

print(f"\n✓ Búsqueda completada:")
print(f"  Total filas revisadas: {count:,}")
print(f"  Filas de SPY encontradas: {len(spy_rows):,}")

if len(spy_rows) == 0:
    print("\n✗ No se encontraron datos de SPY en options_flow_daily")
    print("  Intentando con otros subsets...")
    
    # Probar con 'short_volume' que podría tener SPY
    try:
        print("\nCargando subset 'short_volume'...")
        short_ds = load_dataset(
            "syncster-data/historical-market-data",
            "short_volume",
            split="train", 
            streaming=True
        )
        
        spy_short = []
        for row in short_ds:
            if row.get('symbol') and 'SPY' in str(row['symbol']).upper():
                spy_short.append(row)
                if len(spy_short) >= 1000:
                    break
        
        print(f"  ✓ Encontradas {len(spy_short)} filas de SPY en short_volume")
        
        if spy_short:
            df = pd.DataFrame(spy_short)
            df.to_parquet(OUTPUT_FILE)
            print(f"\n✓ Guardado en: {OUTPUT_FILE}")
            
    except Exception as e:
        print(f"  ✗ Error: {e}")
        
else:
    # Convertir a DataFrame y guardar
    df = pd.DataFrame(spy_rows)
    
    # Convertir columnas numéricas
    numeric_cols = ['call_volume', 'put_volume', 'call_premium', 'put_premium']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    
    # Calcular PCR
    df['pcr'] = df['put_volume'] / df['call_volume'].replace(0, None)
    
    print(f"\nEstadísticas de SPY options flow:")
    print(f"  Registros: {len(df):,}")
    print(f"  PCR promedio: {df['pcr'].mean():.2f}")
    print(f"  Rango fechas: {df['ts'].min()} → {df['ts'].max()}")
    
    # Guardar
    df.to_parquet(OUTPUT_FILE)
    print(f"\n✓ Guardado en: {OUTPUT_FILE}")

print("\n" + "=" * 70)
print("DESCARGA COMPLETADA")
print("=" * 70)