#!/usr/bin/env python3
"""
Script para investigar el bug del filtro de volumen.

El informe dice que entry_filter es un no-op, pero los resultados muestran
que ambas estrategias tienen exactamente las mismas operaciones.
Esto sugiere que el filtro NO se está aplicando correctamente.
"""

import pandas as pd
from pathlib import Path

from strategy_spec import compute_relative_volume, run_spec_on_data


def investigate_volume_filter():
    """Investiga por qué el filtro de volumen no tiene efecto."""
    
    print("=" * 72)
    print("  INVESTIGACIÓN DEL BUG DEL FILTRO DE VOLUMEN")
    print("=" * 72)
    print()
    
    # Cargar datos
    data_path = Path("data/spy_ohlcv_adjusted_2016_2025.csv")
    df = pd.read_csv(data_path, index_col=0, parse_dates=True)
    
    print(f"Datos cargados: {len(df)} filas")
    print()
    
    # Calcular volumen relativo
    print("Calculando volumen relativo (lookback=20)...")
    rel_vol = compute_relative_volume(df["Volume"], lookback=20)
    
    # Verificar distribución del volumen relativo
    valid_rel_vol = rel_vol.dropna()
    
    print(f"Volumen relativo - Estadísticas:")
    print(f"  Mínimo: {valid_rel_vol.min():.4f}")
    print(f"  Máximo: {valid_rel_vol.max():.4f}")
    print(f"  Media: {valid_rel_vol.mean():.4f}")
    print(f"  Mediana: {valid_rel_vol.median():.4f}")
    print()
    
    # Verificar cuántos días pasan el umbral de 1.25
    days_above_threshold = (valid_rel_vol >= 1.25).sum()
    total_days = len(valid_rel_vol)
    
    print(f"Días con volumen relativo >= 1.25: {days_above_threshold}/{total_days}")
    print(f"Porcentaje: {days_above_threshold / total_days * 100:.2f}%")
    print()
    
    # Crear especificaciones
    spec_base = {
        "schema_version": 1,
        "entry": {"rule": "close_above_ma", "ma": "ema", "period": 200},
        "exit": {"rule": "close_below_or_equal_ma"},
    }
    
    spec_filtered = {
        "schema_version": 1,
        "entry": {"rule": "close_above_ma", "ma": "ema", "period": 200},
        "exit": {"rule": "close_below_or_equal_ma"},
        "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
    }
    
    # Ejecutar ambas estrategias
    print("Ejecutando estrategia base...")
    result_base = run_spec_on_data(spec_base, df)
    
    print("Ejecutando estrategia filtrada...")
    result_filtered = run_spec_on_data(spec_filtered, df)
    
    # Comparar fills
    buys_base = [f for f in result_base["fills"] if f["side"] == "BUY"]
    buys_filtered = [f for f in result_filtered["fills"] if f["side"] == "BUY"]
    
    print()
    print("COMPARACIÓN DE FILLS:")
    print("-" * 72)
    print(f"Base - Compras: {len(buys_base)}")
    print(f"Filtrada - Compras: {len(buys_filtered)}")
    print()
    
    # Verificar si las fechas de compra son idénticas
    if len(buys_base) == len(buys_filtered):
        identical_dates = all(
            b1["date"] == b2["date"] 
            for b1, b2 in zip(buys_base, buys_filtered)
        )
        
        if identical_dates:
            print("❌ PROBLEMA DETECTADO:")
            print("   Las fechas de compra son IDÉNTICAS en ambas estrategias!")
            print("   Esto confirma que el filtro de volumen NO se está aplicando.")
        else:
            print("✅ El filtro SÍ tiene efecto - las fechas difieren")
    else:
        print(f"⚠️  Número de compras diferente: {len(buys_base)} vs {len(buys_filtered)}")
    
    print()
    print("=" * 72)


if __name__ == "__main__":
    investigate_volume_filter()