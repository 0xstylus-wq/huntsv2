"""
Fase 1: Descargar datos de SPY desde Syncster (HuggingFace)
- OHLCV 1-minuto → agregar a velas 1 hora
- Options flow diario (call/put volume y premium)
"""

import pandas as pd
import numpy as np
from pathlib import Path
from huggingface_hub import hf_hub_download
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# Configurar rutas
DATA_DIR = Path("data/syncster")
DATA_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 60)
print("FASE 1: DESCARGA DE DATOS SYNCSTER - SPY")
print("=" * 60)

# ============================================================================
# 1. DESCARGAR OHLCV 1-MINUTO DE SPY
# ============================================================================
print("\n[1/3] Descargando OHLCV 1-minuto de SPY...")

try:
    # El archivo está en data/stocks/1m/S/SPY.parquet
    spy_1m_path = hf_hub_download(
        repo_id="syncster-data/historical-market-data",
        filename="data/stocks/1m/S/SPY.parquet",
        repo_type="dataset",
        local_dir=DATA_DIR / "raw"
    )
    
    print(f"  ✓ Archivo descargado: {spy_1m_path}")
    
    # Cargar datos
    spy_1m = pd.read_parquet(spy_1m_path)
    print(f"  ✓ Registros cargados: {len(spy_1m):,}")
    print(f"  ✓ Rango de fechas: {spy_1m['ts'].min()} → {spy_1m['ts'].max()}")
    
except Exception as e:
    print(f"  ✗ Error descargando SPY 1-min: {e}")
    spy_1m = None

# ============================================================================
# 2. AGREGAR A VELAS DE 1 HORA
# ============================================================================
print("\n[2/3] Agregando a velas de 1 hora...")

if spy_1m is not None:
    # Establecer timestamp como índice
    spy_1m['ts'] = pd.to_datetime(spy_1m['ts'])
    spy_1m = spy_1m.set_index('ts')
    
    # Resample a 1 hora (OHLCV) - pandas >= 2.2 usa 'h' en vez de 'H'
    spy_1h = spy_1m.resample('1h').agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    }).dropna()
    
    print(f"  ✓ Velas 1h creadas: {len(spy_1h):,}")
    print(f"  ✓ Rango: {spy_1h.index.min()} → {spy_1h.index.max()}")
    
    # Guardar
    spy_1h_path = DATA_DIR / "spy_1h.parquet"
    spy_1h.to_parquet(spy_1h_path)
    print(f"  ✓ Guardado en: {spy_1h_path}")
    
    # Mostrar primeras filas
    print("\n  Primeras 5 velas 1h:")
    print(spy_1h.head())
else:
    spy_1h = None
    print("  ✗ Saltando por falta de datos 1-min")

# ============================================================================
# 3. DESCARGAR OPTIONS FLOW DIARIO (opcional, puede ser pesado)
# ============================================================================
print("\n[3/3] Intentando descargar Options Flow diario...")

try:
    from datasets import load_dataset
    
    # Cargar solo una muestra para verificar estructura
    print("  Cargando subset 'options_flow_daily' (streaming)...")
    
    flow_ds = load_dataset(
        "syncster-data/historical-market-data",
        "options_flow_daily",
        split="train",
        streaming=True
    )
    
    # Tomar primeras 1000 filas para explorar
    flow_sample = []
    for i, row in enumerate(flow_ds):
        if i >= 1000:
            break
        flow_sample.append(row)
    
    flow_df = pd.DataFrame(flow_sample)
    print(f"  ✓ Muestra cargada: {len(flow_df)} filas")
    print(f"  ✓ Columnas: {list(flow_df.columns)}")
    print("\n  Ejemplo de datos:")
    print(flow_df.head(3))
    
    # Guardar muestra
    flow_sample_path = DATA_DIR / "options_flow_daily_sample.parquet"
    flow_df.to_parquet(flow_sample_path)
    print(f"\n  ✓ Muestra guardada en: {flow_sample_path}")
    
except Exception as e:
    print(f"  ✗ Error o no disponible: {e}")
    print("  (El dataset completo es muy grande, usaremos solo muestra)")

# ============================================================================
# 4. VISUALIZACIÓN EXPLORATORIA
# ============================================================================
print("\n" + "=" * 60)
print("GENERANDO VISUALIZACIONES")
print("=" * 60)

if spy_1h is not None:
    # Gráfico de velas (candlestick simplificado con líneas)
    fig, axes = plt.subplots(3, 1, figsize=(14, 10))
    
    # Tomar últimos 30 días para visualización clara
    recent = spy_1h.tail(30 * 24)  # ~30 días de velas 1h (24 horas/día)
    
    # Plot 1: Precio de cierre
    axes[0].plot(recent.index, recent['close'], label='Close', linewidth=0.8)
    axes[0].set_title('SPY - Últimos 30 días (Velas 1h)', fontsize=12, fontweight='bold')
    axes[0].set_ylabel('Precio ($)')
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()
    
    # Plot 2: Volumen
    axes[1].bar(recent.index, recent['volume'], width=0.04, alpha=0.6, label='Volume')
    axes[1].set_title('Volumen', fontsize=12)
    axes[1].set_ylabel('Shares')
    axes[1].grid(True, alpha=0.3)
    
    # Plot 3: Range (High - Low)
    axes[2].fill_between(recent.index, recent['low'], recent['high'], 
                          alpha=0.4, label='Range High-Low')
    axes[2].plot(recent.index, recent['close'], 'r-', linewidth=0.8, label='Close')
    axes[2].set_title('Rango de Precio', fontsize=12)
    axes[2].set_ylabel('Precio ($)')
    axes[2].grid(True, alpha=0.3)
    axes[2].legend()
    
    plt.tight_layout()
    plot_path = DATA_DIR / "spy_1h_exploracion.png"
    plt.savefig(plot_path, dpi=150, bbox_inches='tight')
    print(f"\n✓ Gráfico guardado en: {plot_path}")
    plt.close()
    
    # Estadísticas descriptivas
    print("\n" + "=" * 60)
    print("ESTADÍSTICAS DESCRIPTIVAS - SPY VELAS 1H")
    print("=" * 60)
    print(spy_1h.describe())
    
    # Calcular retornos
    spy_1h['retorna'] = spy_1h['close'].pct_change()
    print(f"\nRetorno promedio por hora: {spy_1h['retorna'].mean():.6f}")
    print(f"Volatilidad anualizada: {spy_1h['retorna'].std() * np.sqrt(252 * 7):.2%}")

print("\n" + "=" * 60)
print("FASE 1 COMPLETADA")
print("=" * 60)
print(f"\nArchivos generados en: {DATA_DIR}/")
for f in DATA_DIR.rglob("*"):
    if f.is_file():
        size_mb = f.stat().st_size / (1024*1024)
        print(f"  - {f.name}: {size_mb:.2f} MB")