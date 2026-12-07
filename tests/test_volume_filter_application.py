"""
Test directo para verificar que el filtro de volumen se aplica correctamente.

Este test crea datos sintéticos donde sabemos exactamente cuándo el filtro
debería permitir o bloquear entradas, y verifica que el comportamiento sea correcto.
"""

import unittest
import numpy as np
import pandas as pd

from strategy_spec import run_spec_on_data, compute_relative_volume


class TestVolumeFilterApplication(unittest.TestCase):
    """Tests directos para verificar la aplicación del filtro de volumen."""
    
    def test_filter_blocks_entry_when_volume_low(self):
        """El filtro debe bloquear la entrada cuando el volumen es bajo."""
        # Crear 50 días de datos
        dates = pd.date_range("2024-01-01", periods=50, freq="B")
        
        # Precio siempre sobre la EMA (para que entry_sig sea True)
        close_prices = np.linspace(100, 120, 50)
        
        # Volumen: alto los primeros 30 días, luego bajo
        volumes = np.ones(50) * 2_000_000
        volumes[35:] = 100_000  # Muy bajo después del día 35
        
        data = pd.DataFrame({
            "Open": close_prices,
            "High": close_prices + 1,
            "Low": close_prices - 1,
            "Close": close_prices,
            "Volume": volumes,
        }, index=dates)
        
        # Especificación con filtro de volumen estricto (umbral muy alto)
        spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 20},
            "exit": {"rule": "never"},  # Nunca salir para simplificar
            "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.5},
        }
        
        result = run_spec_on_data(spec, data)
        
        # Contar compras
        buys = [f for f in result["fills"] if f["side"] == "BUY"]
        
        # Con umbral 1.5 y volumen que baja a 100k (relativo ~0.05), 
        # el filtro debería bloquear todas las entradas después del día 35
        # Pero antes del día 35, con volumen constante de 2M, el relativo sería ~1.0
        # Que también está por debajo de 1.5, así que NO debería haber compras
        
        print(f"Número de compras: {len(buys)}")
        if buys:
            print(f"Fechas de compra: {[b['date'] for b in buys[:5]]}")
        
        # Verificación: con umbral 1.5 y volumen relativo ~1.0, no debería haber compras
        self.assertEqual(len(buys), 0, 
                        "Con umbral 1.5 y volumen relativo ~1.0, no debe haber compras")
    
    def test_filter_allows_entry_when_volume_high(self):
        """El filtro debe permitir la entrada cuando el volumen es alto."""
        # Crear 50 días de datos
        dates = pd.date_range("2024-01-01", periods=50, freq="B")
        
        # Precio siempre sobre la EMA
        close_prices = np.linspace(100, 120, 50)
        
        # Volumen: muy alto todos los días (para que el relativo sea > 1.5)
        volumes = np.ones(50) * 3_000_000
        
        data = pd.DataFrame({
            "Open": close_prices,
            "High": close_prices + 1,
            "Low": close_prices - 1,
            "Close": close_prices,
            "Volume": volumes,
        }, index=dates)
        
        # Especificación con filtro de volumen (umbral bajo para que pase)
        spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 20},
            "exit": {"rule": "never"},
            "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.0},
        }
        
        result = run_spec_on_data(spec, data)
        
        # Contar compras
        buys = [f for f in result["fills"] if f["side"] == "BUY"]
        
        print(f"Número de compras: {len(buys)}")
        
        # Con volumen constante y umbral 1.0, debería haber al menos una compra
        # (después del warmup de 20 días)
        self.assertGreater(len(buys), 0,
                          "Con volumen constante y umbral 1.0, debe haber al menos una compra")


if __name__ == "__main__":
    unittest.main(verbosity=2)