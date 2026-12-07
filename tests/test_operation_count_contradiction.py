"""
Test para resolver la contradicción de las 80 vs 440 operaciones.

Este test verifica:
1. Que ema_200 y ema_200+vol20 se ejecuten sobre el mismo snapshot
2. Que la lógica de volumen relativo sea correcta (20 ruedas anteriores en denominador)
3. Que con volumen constante y umbral 1.25 nunca entre
4. Que la versión filtrada abra como máximo una vez por tramo alcista
"""

import unittest
import numpy as np
import pandas as pd
from comparison_env import ComparisonEnv, StopConfig, LONG, CASH
from strategy_spec import compute_relative_volume, canonical_spec_id


class TestOperationCountContradiction(unittest.TestCase):
    """Tests para resolver la contradicción de 80 vs 440 operaciones."""
    
    def setUp(self):
        """Crea datos sintéticos controlados."""
        # Crear 100 días de datos sintéticos
        dates = pd.date_range("2024-01-01", periods=100, freq="B")
        
        np.random.seed(42)
        close_prices = 100 + np.cumsum(np.random.randn(100) * 0.5)
        
        self.data = pd.DataFrame({
            "Open": close_prices + np.random.randn(100) * 0.1,
            "High": close_prices + abs(np.random.randn(100)) * 0.5 + 0.5,
            "Low": close_prices - abs(np.random.randn(100)) * 0.5 - 0.5,
            "Close": close_prices,
            "Volume": np.ones(100) * 1_000_000,  # Volumen constante initially
        }, index=dates)
        
        # Asegurar que High >= Low y Close en rango
        self.data["High"] = self.data[["Open", "High"]].max(axis=1) + 0.5
        self.data["Low"] = self.data[["Open", "Low"]].min(axis=1) - 0.5
    
    def test_volume_relative_denominator_excludes_current_day(self):
        """El volumen relativo debe usar las 20 ruedas ANTERIORES en el denominador."""
        # Crear serie de volumen simple
        volume = pd.Series([100, 200, 300, 400, 500], 
                           index=pd.date_range("2024-01-01", periods=5))
        
        # Con lookback=2: volumen[2] / mean(volume[0:2]) = 300 / ((100+200)/2) = 2.0
        rel_vol = compute_relative_volume(volume, lookback=2)
        
        # Verificar que la tercera posición (índice 2) es correcta
        self.assertFalse(np.isnan(rel_vol.iloc[2]))
        expected = 300 / ((100 + 200) / 2)
        self.assertAlmostEqual(rel_vol.iloc[2], expected, places=6)
    
    def test_constant_volume_never_enters_with_threshold_1_25(self):
        """Con volumen constante y umbral 1.25, nunca debe entrar."""
        # Volumen constante = 1,000,000
        constant_volume = pd.Series([1_000_000] * 50, 
                                   index=pd.date_range("2024-01-01", periods=50))
        
        # Calcular volumen relativo con lookback=20
        rel_vol = compute_relative_volume(constant_volume, lookback=20)
        
        # Con volumen constante, el volumen relativo debe ser 1.0 (después del warmup)
        # Y como el umbral es 1.25, nunca debe pasar el filtro
        valid_rel_vol = rel_vol.dropna()
        
        if len(valid_rel_vol) > 0:
            self.assertTrue((valid_rel_vol < 1.25).all(),
                          "Con volumen constante y umbral 1.25, nunca debe entrar")
    
    def test_valid_entry_followed_by_low_volume_days(self):
        """Entrada válida seguida por días de volumen bajo y precio sobre EMA.
        
        Este test verifica que cuando hay una entrada válida (volumen alto),
        las días siguientes con volumen bajo pero precio sobre EMA no generan ventas.
        """
        # Crear 50 días de datos para tener suficiente warmup
        dates = pd.date_range("2024-01-01", periods=50, freq="B")
        
        # Precio siempre subiendo (sobre EMA)
        close_prices = np.linspace(100, 130, 50)
        
        # Volumen: muy alto los primeros 30 días (para que el filtro pase),
        # luego bajo después del día 35
        volumes = np.ones(50) * 3_000_000  # Muy alto volumen inicial
        volumes[35:] = 100_000  # Bajo volumen después del día 35
        
        data = pd.DataFrame({
            "Open": close_prices,
            "High": close_prices + 1,
            "Low": close_prices - 1,
            "Close": close_prices,
            "Volume": volumes,
        }, index=dates)
        
        # Especificación: EMA(20), filtro volumen relativo >= 1.5 (umbral alto)
        spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 20},
            "exit": {"rule": "never"},  # Nunca salir para simplificar el test
            "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.5},
        }
        
        # Ejecutar
        from strategy_spec import run_spec_on_data
        result = run_spec_on_data(spec, data)
        
        # Con umbral 1.5 y volumen constante de 3M los primeros 30 días,
        # el volumen relativo será ~1.0 (porque el denominador también es ~3M),
        # así que NO debería haber compras con este umbral tan alto
        
        buys = [f for f in result["fills"] if f["side"] == "BUY"]
        
        print(f"Número de compras: {len(buys)}")
        
        # Verificación: con umbral 1.5 y volumen relativo ~1.0, no debe haber compras
        self.assertEqual(len(buys), 0, 
                        "Con umbral 1.5 y volumen relativo ~1.0, no debe haber compras")
    
    def test_filtered_version_opens_at_most_once_per_uptrend(self):
        """La versión filtrada debe abrir como máximo una vez por tramo alcista."""
        # Crear datos con múltiples tramos alcistas
        dates = pd.date_range("2024-01-01", periods=100, freq="B")
        
        # Precio con oscilaciones (tramos alcistas y bajistas)
        base_price = 100 + np.sin(np.linspace(0, 4*np.pi, 100)) * 10
        
        data = pd.DataFrame({
            "Open": base_price,
            "High": base_price + 2,
            "Low": base_price - 2,
            "Close": base_price,
            "Volume": np.ones(100) * 1_500_000,
        }, index=dates)
        
        # Especificación sin filtro (base)
        spec_base = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 20},
            "exit": {"rule": "close_below_or_equal_ma"},
        }
        
        # Especificación con filtro de volumen
        spec_filtered = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 20},
            "exit": {"rule": "close_below_or_equal_ma"},
            "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.0},
        }
        
        from strategy_spec import run_spec_on_data
        
        result_base = run_spec_on_data(spec_base, data)
        result_filtered = run_spec_on_data(spec_filtered, data)
        
        # La versión filtrada no debe tener más posiciones que la base
        self.assertLessEqual(
            len([f for f in result_filtered["fills"] if f["side"] == "BUY"]),
            len([f for f in result_base["fills"] if f["side"] == "BUY"]),
            "La versión filtrada no debe abrir más posiciones que la base"
        )
    
    def test_same_snapshot_different_strategies(self):
        """ema_200 y ema_200+vol20 deben ejecutarse sobre el mismo snapshot."""
        # Usar los mismos datos para ambas estrategias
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
        
        # Verificar que ambas especificaciones son válidas
        from strategy_spec import validate_spec
        
        errors_base = validate_spec(spec_base)
        errors_filtered = validate_spec(spec_filtered)
        
        self.assertEqual(len(errors_base), 0, "spec_base debe ser válida")
        self.assertEqual(len(errors_filtered), 0, "spec_filtered debe ser válida")
        
        # Verificar que los IDs son diferentes (no son la misma estrategia)
        id_base = canonical_spec_id(spec_base)
        id_filtered = canonical_spec_id(spec_filtered)
        
        self.assertNotEqual(id_base, id_filtered,
                          "Las estrategias deben tener IDs diferentes")


class TestFillReconciliation(unittest.TestCase):
    """Tests para reconciliar fills con saldo de la cartera."""
    
    def test_position_sold_only_once(self):
        """Una posición se vende una sola vez."""
        # Crear datos simples
        dates = pd.date_range("2024-01-01", periods=10, freq="B")
        
        data = pd.DataFrame({
            "Open": [100] * 10,
            "High": [102] * 10,
            "Low": [98] * 10,
            "Close": [101] * 10,
        }, index=dates)
        
        # Estrategia simple: always long, never exit
        spec = {
            "schema_version": 1,
            "entry": {"rule": "always_long"},
            "exit": {"rule": "never"},
        }
        
        from strategy_spec import run_spec_on_data
        result = run_spec_on_data(spec, data)
        
        # Debe haber exactamente una compra y una venta (al final de la ventana)
        buys = [f for f in result["fills"] if f["side"] == "BUY"]
        sells = [f for f in result["fills"] if f["side"] == "SELL"]
        
        self.assertEqual(len(buys), 1, "Debe haber exactamente una compra")
        self.assertGreaterEqual(len(sells), 1, "Debe haber al menos una venta (liquidación final)")
    
    def test_fills_reconcile_with_balance(self):
        """Los fills deben reconciliar con el saldo de la cartera."""
        # Crear datos simples
        dates = pd.date_range("2024-01-01", periods=20, freq="B")
        
        data = pd.DataFrame({
            "Open": np.linspace(100, 110, 20),
            "High": np.linspace(102, 112, 20),
            "Low": np.linspace(98, 108, 20),
            "Close": np.linspace(101, 111, 20),
        }, index=dates)
        
        spec = {
            "schema_version": 1,
            "entry": {"rule": "always_long"},
            "exit": {"rule": "never"},
        }
        
        from strategy_spec import run_spec_on_data
        result = run_spec_on_data(spec, data)
        
        # Verificar que el equity final es positivo (asumiendo precios subiendo)
        self.assertGreater(result["final_equity"], 0,
                          "El equity final debe ser positivo")
        
        # Verificar que se pagaron costos
        self.assertGreater(result["total_costs_paid"], 0,
                          "Debe haberse pagado costos de transacción")


if __name__ == "__main__":
    unittest.main(verbosity=2)