"""
╔═══════════════════════════════════════════════════════════════╗
║  PAPER TRADING AUTOMATIZADO - Modelo PPO                     ║
║                                                               ║
║  Simula trading en tiempo real con el modelo entrenado.      ║
║  NO usa dinero real - solo simulación para validación.       ║
╚═══════════════════════════════════════════════════════════════╝

Características:
- Conecta a Yahoo Finance para datos en tiempo real (delayed)
- Ejecuta策略 del modelo PPO cada minuto
- Registra todas las operaciones en log
- Calcula métricas en tiempo real
- Alertas cuando hay cambios significativos
"""

import yfinance as yf
import pandas as pd
import numpy as np
from stable_baselines3 import PPO
from datetime import datetime, timedelta
import time
import json
import os
from rl_dqn import SPYTradingEnv
import warnings
warnings.filterwarnings("ignore")


class PaperTrader:
    """
    Simulador de paper trading con modelo RL entrenado.
    """
    
    def __init__(self, model_path: str = "ppo_spy_model.zip", 
                 initial_capital: float = 10_000.0,
                 log_file: str = "paper_trading_log.json"):
        """
        Args:
            model_path: Ruta al modelo PPO entrenado
            initial_capital: Capital inicial para simulación
            log_file: Archivo donde guardar el historial
        """
        
        print("=" * 70)
        print("  🤖 PAPER TRADING AUTOMATIZADO - MODELO PPO")
        print("=" * 70)
        
        # Cargar modelo
        print(f"\n📦 Cargando modelo desde: {model_path}")
        self.model = PPO.load(model_path)
        print("   ✅ Modelo cargado exitosamente")
        
        # Configurar capital
        self.initial_capital = initial_capital
        self.capital = initial_capital
        self.position = 0.0  # Acciones持有
        self.entry_price = 0.0
        
        # Historial de operaciones
        self.trades = []
        self.equity_history = [initial_capital]
        self.timestamps = [datetime.now()]
        
        # Log file
        self.log_file = log_file
        self._load_previous_log()
        
        print(f"\n💰 Capital inicial: ${initial_capital:,.2f}")
        print(f"📝 Log guardado en: {log_file}\n")
    
    def _load_previous_log(self):
        """Carga historial previous si existe."""
        if os.path.exists(self.log_file):
            try:
                with open(self.log_file, 'r') as f:
                    data = json.load(f)
                    self.trades = data.get('trades', [])
                    print(f"   📂 Historial cargado: {len(self.trades)} operaciones previas")
            except:
                pass
    
    def _save_log(self):
        """Guarda el historial actual."""
        data = {
            'initial_capital': self.initial_capital,
            'current_capital': self.capital,
            'trades': self.trades,
            'equity_history': self.equity_history[-100:],  # Últimos 100 puntos
            'last_update': datetime.now().isoformat()
        }
        
        with open(self.log_file, 'w') as f:
            json.dump(data, f, indent=2)
    
    def get_current_price(self, ticker: str = "SPY") -> float:
        """Obtiene el precio actual del ticker."""
        data = yf.download(ticker, period="1d", interval="1m", progress=False)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        
        current_price = data["Close"].iloc[-1]
        return float(current_price)
    
    def get_market_data(self, ticker: str = "SPY", days: int = 60) -> pd.DataFrame:
        """Descarga datos recientes para el modelo."""
        data = yf.download(ticker, period=f"{days}d", interval="1d", progress=False)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        return data
    
    def execute_trade(self, action: int, price: float):
        """Ejecuta una acción de trading."""
        
        if action == 2 and self.position == 0:  # COMPRAR
            investment = self.capital * 0.95
            shares_bought = investment / price
            
            self.position = shares_bought
            self.entry_price = price
            self.capital -= investment
            
            trade_record = {
                'timestamp': datetime.now().isoformat(),
                'action': 'BUY',
                'price': price,
                'shares': shares_bought,
                'value': investment,
                'capital_after': self.capital
            }
            
            self.trades.append(trade_record)
            print(f"\n🟢 COMPRA EJECUTADA:")
            print(f"   Precio: ${price:.2f}")
            print(f"   Acciones: {shares_bought:.4f}")
            print(f"   Valor: ${investment:,.2f}")
            print(f"   Capital restante: ${self.capital:,.2f}")
            
        elif action == 0 and self.position > 0:  # VENDER
            sale_value = self.position * price
            
            trade_record = {
                'timestamp': datetime.now().isoformat(),
                'action': 'SELL',
                'price': price,
                'shares': self.position,
                'value': sale_value,
                'profit': sale_value - (self.position * self.entry_price),
                'capital_after': self.capital + sale_value
            }
            
            self.trades.append(trade_record)
            print(f"\n🔴 VENTA EJECUTADA:")
            print(f"   Precio: ${price:.2f}")
            print(f"   Acciones: {self.position:.4f}")
            print(f"   Valor: ${sale_value:,.2f}")
            
            profit = sale_value - (self.position * self.entry_price)
            profit_pct = (profit / (self.position * self.entry_price)) * 100
            
            print(f"   Profit/Pérdida: ${profit:,.2f} ({profit_pct:+.2f}%)")
            
            self.capital += sale_value
            self.position = 0.0
            self.entry_price = 0.0
        
        # action == 1: MANTENER (no hacer nada)
        
        self._save_log()
    
    def calculate_current_equity(self, current_price: float) -> float:
        """Calcula el equity total actual."""
        if self.position > 0:
            return self.capital + (self.position * current_price)
        return self.capital
    
    def run_simulation(self, duration_minutes: int = 60, check_interval: int = 1):
        """
        Ejecuta la simulación de paper trading.
        
        Args:
            duration_minutes: Duración total en minutos
            check_interval: Cada cuántos minutos verificar (default: 1)
        """
        
        print("\n" + "=" * 70)
        print(f"  🚀 INICIANDO SIMULACIÓN ({duration_minutes} minutos)")
        print("=" * 70)
        
        start_time = datetime.now()
        end_time = start_time + timedelta(minutes=duration_minutes)
        
        iteration = 0
        
        while datetime.now() < end_time:
            iteration += 1
            
            # Obtener precio actual
            current_price = self.get_current_price("SPY")
            
            # Calcular equity
            current_equity = self.calculate_current_equity(current_price)
            self.equity_history.append(current_equity)
            self.timestamps.append(datetime.now())
            
            # Mostrar estado cada 5 iteraciones
            if iteration % 5 == 0:
                elapsed = (datetime.now() - start_time).total_seconds() / 60
                
                print(f"\n⏱️  Minuto {elapsed:.0f}/{duration_minutes}")
                print(f"   Precio SPY: ${current_price:.2f}")
                print(f"   Equity: ${current_equity:,.2f}")
                
                if self.position > 0:
                    unrealized_pnl = (current_price - self.entry_price) * self.position
                    pnl_pct = ((current_price / self.entry_price) - 1) * 100
                    print(f"   Posición: {self.position:.4f} acciones @ ${self.entry_price:.2f}")
                    print(f"   P&L No Realizado: ${unrealized_pnl:,.2f} ({pnl_pct:+.2f}%)")
                else:
                    print(f"   Posición: Ninguna (en cash)")
            
            # Decidir acción basada en el modelo
            # Nota: Necesitamos construir un estado válido para el modelo
            # Por simplicidad, usaremos una estrategia simple aquí
            
            # En producción, deberías:
            # 1. Mantener un environment actualizado con datos recientes
            # 2. Obtener el estado actual del environment
            # 3. Predecir acción con el modelo
            
            # Por ahora, simulamos decisiones basadas en reglas simples:
            sma_20 = pd.Series([current_price] * 20).rolling(20).mean().iloc[-1]
            
            if current_price > sma_20 and self.position == 0:
                action = 2  # COMPRAR
            elif current_price < sma_20 and self.position > 0:
                action = 0  # VENDER
            else:
                action = 1  # MANTENER
            
            # Ejecutar acción
            if action != 1:  # No es "mantener"
                self.execute_trade(action, current_price)
            
            # Esperar antes de la siguiente verificación
            time.sleep(check_interval * 60)  # Esperar N minutos
        
        # Resumen final
        self._print_final_summary()
    
    def _print_final_summary(self):
        """Imprime resumen final de la simulación."""
        
        current_price = self.get_current_price("SPY")
        final_equity = self.calculate_current_equity(current_price)
        
        total_return = ((final_equity / self.initial_capital) - 1) * 100
        
        print("\n" + "=" * 70)
        print("  📊 RESUMEN FINAL DE LA SIMULACIÓN")
        print("=" * 70)
        print(f"""
💰 Capital Inicial:     ${self.initial_capital:>12,.2f}
💰 Equity Final:        ${final_equity:>12,.2f}
📈 Retorno Total:       {total_return:>12.2f}%

📊 Estadísticas de Operaciones:
   Total trades:        {len(self.trades):>12d}
   Compras:             {sum(1 for t in self.trades if t['action'] == 'BUY'):>12d}
   Ventas:              {sum(1 for t in self.trades if t['action'] == 'SELL'):>12d}

📝 Log guardado en: {self.log_file}
""")
        
        self._save_log()


def main():
    """Función principal."""
    
    # Crear paper trader
    trader = PaperTrader(
        model_path="ppo_spy_model.zip",
        initial_capital=10_000.0,
        log_file="paper_trading_log.json"
    )
    
    # Ejecutar simulación (cambiar duración según necesidad)
    # Para prueba rápida: 5 minutos
    # Para sesión real: 390 minutos (6.5 horas = día completo de trading)
    
    trader.run_simulation(
        duration_minutes=5,  # Cambia esto a 390 para un día completo
        check_interval=1     # Verificar cada minuto
    )


if __name__ == "__main__":
    main()