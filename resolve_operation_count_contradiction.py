#!/usr/bin/env python3
"""
Script para resolver la contradicción de las 80 vs 440 operaciones.

Reproduce ema_200 y ema_200+vol20 sobre el mismo snapshot,
las mismas ventanas, costos y sizing, con el stop desactivado.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from comparison_env import ComparisonEnv, StopConfig, LONG, CASH, compute_metrics
from strategy_spec import run_spec_on_data, canonical_spec_id


def load_spy_data():
    """Carga los datos de SPY."""
    data_path = Path("data/spy_ohlcv_adjusted_2016_2025.csv")
    
    if not data_path.exists():
        raise FileNotFoundError(f"No se encontró el archivo de datos: {data_path}")
    
    # Calcular hash del CSV
    sha256_hash = hashlib.sha256()
    with open(data_path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            sha256_hash.update(chunk)
    
    data_hash = sha256_hash.hexdigest()
    
    # Cargar datos
    df = pd.read_csv(data_path, index_col=0, parse_dates=True)
    
    return df, data_hash


def create_strategies():
    """Crea las dos estrategias a comparar."""
    
    # Estrategia base: EMA(200), sin filtro
    spec_base = {
        "schema_version": 1,
        "entry": {"rule": "close_above_ma", "ma": "ema", "period": 200},
        "exit": {"rule": "close_below_or_equal_ma"},
    }
    
    # Estrategia filtrada: EMA(200), con filtro de volumen relativo >= 1.25
    spec_filtered = {
        "schema_version": 1,
        "entry": {"rule": "close_above_ma", "ma": "ema", "period": 200},
        "exit": {"rule": "close_below_or_equal_ma"},
        "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
    }
    
    return spec_base, spec_filtered


def run_comparison(data: pd.DataFrame):
    """Ejecuta la comparación entre ambas estrategias."""
    
    print("=" * 72)
    print("  COMPARACIÓN: EMA(200) vs EMA(200)+VOL(20)")
    print("=" * 72)
    print()
    
    # Crear especificaciones
    spec_base, spec_filtered = create_strategies()
    
    # Ejecutar ambas estrategias
    print("Ejecutando estrategia base (EMA200, sin filtro)...")
    result_base = run_spec_on_data(
        spec_base, 
        data,
        cost_bps=10.0,
        initial_capital=10_000.0
    )
    
    print("Ejecutando estrategia filtrada (EMA200 + VOL20 >= 1.25)...")
    result_filtered = run_spec_on_data(
        spec_filtered, 
        data,
        cost_bps=10.0,
        initial_capital=10_000.0
    )
    
    # Contar operaciones (fills)
    buys_base = [f for f in result_base["fills"] if f["side"] == "BUY"]
    sells_base = [f for f in result_base["fills"] if f["side"] == "SELL"]
    
    buys_filtered = [f for f in result_filtered["fills"] if f["side"] == "BUY"]
    sells_filtered = [f for f in result_filtered["fills"] if f["side"] == "SELL"]
    
    print()
    print("RESULTADOS:")
    print("-" * 72)
    print(f"Estrategia Base (EMA200):")
    print(f"  Compras (BUY fills): {len(buys_base)}")
    print(f"  Ventas (SELL fills): {len(sells_base)}")
    print(f"  Total de operaciones: {len(buys_base) + len(sells_base)}")
    print(f"  Retorno total: {result_base['metrics']['total_return_pct']:.2f}%")
    print(f"  Max Drawdown: {result_base['metrics']['max_drawdown_pct']:.2f}%")
    print()
    
    print(f"Estrategia Filtrada (EMA200 + VOL20):")
    print(f"  Compras (BUY fills): {len(buys_filtered)}")
    print(f"  Ventas (SELL fills): {len(sells_filtered)}")
    print(f"  Total de operaciones: {len(buys_filtered) + len(sells_filtered)}")
    print(f"  Retorno total: {result_filtered['metrics']['total_return_pct']:.2f}%")
    print(f"  Max Drawdown: {result_filtered['metrics']['max_drawdown_pct']:.2f}%")
    print()
    
    # Encontrar primera fecha de divergencia
    if buys_base and buys_filtered:
        first_divergence = None
        
        for i in range(min(len(buys_base), len(buys_filtered))):
            if buys_base[i]["date"] != buys_filtered[i]["date"]:
                first_divergence = {
                    "index": i,
                    "base_date": buys_base[i]["date"],
                    "filtered_date": buys_filtered[i]["date"],
                }
                break
        
        if first_divergence:
            print("PRIMERA DIVERGENCIA:")
            print("-" * 72)
            print(f"  Índice de compra: {first_divergence['index']}")
            print(f"  Fecha base: {first_divergence['base_date']}")
            print(f"  Fecha filtrada: {first_divergence['filtered_date']}")
            print()
    
    # Verificar que la versión filtrada no abra más posiciones que la base
    print("VERIFICACIÓN:")
    print("-" * 72)
    if len(buys_filtered) <= len(buys_base):
        print(f"✅ La versión filtrada NO abre más posiciones que la base")
        print(f"   Base: {len(buys_base)} compras, Filtrada: {len(buys_filtered)} compras")
    else:
        print(f"❌ ERROR: La versión filtrada ABRE MÁS posiciones que la base!")
        print(f"   Base: {len(buys_base)} compras, Filtrada: {len(buys_filtered)} compras")
    print()
    
    # Guardar resultados en JSON
    results = {
        "data_hash": None,  # Se llenará después
        "strategies": {
            "base": {
                "spec_id": canonical_spec_id(spec_base),
                "n_buys": len(buys_base),
                "n_sells": len(sells_base),
                "total_operations": len(buys_base) + len(sells_base),
                "metrics": result_base["metrics"],
            },
            "filtered": {
                "spec_id": canonical_spec_id(spec_filtered),
                "n_buys": len(buys_filtered),
                "n_sells": len(sells_filtered),
                "total_operations": len(buys_filtered) + len(sells_filtered),
                "metrics": result_filtered["metrics"],
            }
        },
        "first_divergence": first_divergence if buys_base and buys_filtered else None,
    }
    
    return results


def main():
    """Punto de entrada principal."""
    
    # Cargar datos
    print("Cargando datos de SPY...")
    data, data_hash = load_spy_data()
    print(f"✅ Datos cargados: {len(data)} filas")
    print(f"   Hash SHA-256: {data_hash[:16]}...")
    print()
    
    # Ejecutar comparación
    results = run_comparison(data)
    
    # Agregar hash de datos
    results["data_hash"] = data_hash
    
    # Guardar en JSON
    output_path = Path("reports/operation_count_comparison.json")
    output_path.parent.mkdir(exist_ok=True)
    
    with open(output_path, "w") as f:
        json.dump(results, f, indent=2, default=str)
    
    print()
    print("=" * 72)
    print(f"✅ Resultados guardados en: {output_path}")
    print("=" * 72)


if __name__ == "__main__":
    main()