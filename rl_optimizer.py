"""
╔═══════════════════════════════════════════════════════════════╗
║  RL OPTIMIZER - Reinforcement Learning para Estrategias SPY   ║
║                                                               ║
║  Nivel 1: Q-Learning (tabular) - rápido, interpretable       ║
║  Nivel 2: DQN (Deep Q-Network) - más poderoso, escala mejor  ║
╚═══════════════════════════════════════════════════════════════╝

Concepto: El agente aprende a comprar/vender SPY maximizando
retorno ajustado por riesgo, explorando diferentes estrategias.
"""

import yfinance as yf
import pandas as pd
import numpy as np
from collections import defaultdict
import random
import warnings
warnings.filterwarnings("ignore")


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 1: ENTORNO DE RL PARA TRADING
# ═══════════════════════════════════════════════════════════════

class TradingEnvironment:
    """
    Entorno de Reinforcement Learning para trading.
    
    Estado (State): Ventana de precios + indicadores técnicos
    Acciones (Action): 0=Vender, 1=Mantener, 2=Comprar
    Recompensa (Reward): Retorno de la posición - penalización por drawdown
    """
    
    def __init__(self, data: pd.DataFrame, window_size: int = 20, 
                 initial_capital: float = 10_000.0):
        """
        Args:
            data: DataFrame con OHLCV de SPY
            window_size: Ventana de observación (días hacia atrás)
            initial_capital: Capital inicial para el agente
        """
        self.data = data
        self.window_size = window_size
        self.initial_capital = initial_capital
        
        # Pre-calcular indicadores para el estado
        self._precompute_indicators()
        
        # Reset del entorno
        self.reset()
    
    def _precompute_indicators(self):
        """Calcula indicadores técnicos que usará el agente como estado."""
        close = self.data["Close"].values
        
        # Retornos diarios
        self.returns = np.zeros_like(close)
        self.returns[1:] = (close[1:] - close[:-1]) / close[:-1]
        
        # SMA cortas y largas
        self.sma_10 = pd.Series(close).rolling(10).mean().values
        self.sma_50 = pd.Series(close).rolling(50).mean().values
        
        # RSI simplificado
        delta = np.diff(close, prepend=close[0])
        gain = np.where(delta > 0, delta, 0)
        loss = np.where(delta < 0, -delta, 0)
        
        avg_gain = pd.Series(gain).rolling(14).mean().values
        avg_loss = pd.Series(loss).rolling(14).mean().values
        
        rs = np.divide(avg_gain, avg_loss, where=avg_loss!=0, out=np.zeros_like(avg_gain))
        self.rsi = 100 - (100 / (1 + rs))
        
        # Volatilidad (ATR simplificado)
        high_low = self.data["High"].values - self.data["Low"].values
        self.volatility = pd.Series(high_low).rolling(14).mean().values / close
        
        # Momentum (retorno a 20 días)
        self.momentum = np.zeros_like(close)
        self.momentum[20:] = (close[20:] - close[:-20]) / close[:-20]
    
    def reset(self):
        """Reinicia el entorno al inicio."""
        self.current_step = self.window_size  # Empezar después de la ventana inicial
        self.capital = self.initial_capital
        self.position = 0.0  # Acciones持有
        self.entry_price = 0.0
        self.max_equity = self.initial_capital
        
        return self._get_state()
    
    def _get_state(self):
        """
        Construye el estado actual para el agente.
        
        Estado = [precio_actual, sma_10, sma_50, rsi, volatilidad, momentum, 
                  posición_actual, capital_relativo]
        """
        idx = self.current_step
        
        # Normalizar precios respecto al inicio
        price_norm = self.data["Close"].iloc[idx] / self.data["Close"].iloc[0]
        
        state = np.array([
            price_norm,                                    # Precio normalizado
            self.sma_10[idx] / self.data["Close"].iloc[0], # SMA 10 normalizada
            self.sma_50[idx] / self.data["Close"].iloc[0], # SMA 50 normalizada
            self.rsi[idx] / 100.0,                        # RSI (0-1)
            self.volatility[idx] * 10,                    # Volatilidad escalada
            self.momentum[idx] * 10,                      # Momentum escalado
            self.position > 0,                            # Tiene posición? (bool→float)
            self.capital / self.initial_capital,          # Capital relativo
        ], dtype=np.float32)
        
        return state
    
    def step(self, action: int):
        """
        Ejecuta una acción y devuelve (nuevo_estado, recompensa, done).
        
        Args:
            action: 0=Vender todo, 1=Mantener, 2=Comprar
            
        Returns:
            state: Nuevo estado observável
            reward: Recompensa por la acción
            done: True si el episodio terminó
        """
        prev_equity = self._get_equity()
        
        close_price = self.data["Close"].iloc[self.current_step]
        
        if action == 2 and self.position == 0:  # COMPRAR
            # Usar 95% del capital disponible
            investment = self.capital * 0.95
            shares_bought = investment / close_price
            
            self.position = shares_bought
            self.entry_price = close_price
            self.capital -= investment
            
        elif action == 0 and self.position > 0:  # VENDER TODO
            sale_value = self.position * close_price
            self.capital += sale_value
            self.position = 0.0
            self.entry_price = 0.0
        
        # action == 1: MANTENER (no hacer nada)
        
        # Avanzar al siguiente paso
        self.current_step += 1
        
        # Calcular equity actual
        current_equity = self._get_equity()
        self.max_equity = max(self.max_equity, current_equity)
        
        # ── RECOMPENSA ──
        # Retorno del período + penalización por drawdown
        period_return = (current_equity - prev_equity) / prev_equity
        
        # Penalización si el drawdown es profundo
        drawdown = (self.max_equity - current_equity) / self.max_equity
        drawdown_penalty = -drawdown * 0.5 if drawdown > 0.1 else 0
        
        reward = period_return * 100 + drawdown_penalty  # Escalar para mejor aprendizaje
        
        # ¿Terminó el episodio?
        done = self.current_step >= len(self.data) - 1
        
        next_state = self._get_state() if not done else None
        
        return next_state, reward, done
    
    def _get_equity(self):
        """Calcula el equity total (capital + valor de posiciones)."""
        if self.position > 0:
            current_price = self.data["Close"].iloc[self.current_step]
            return self.capital + (self.position * current_price)
        return self.capital


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 2: Q-LEARNING (TABULAR) - NIVEL BÁSICO
# ═══════════════════════════════════════════════════════════════

class TabularQLearning:
    """
    Q-Learning con discretización del estado.
    
    Convierte el estado continuo en estados discretos usando
    bins para que la tabla Q sea manejable.
    """
    
    def __init__(self, env: TradingEnvironment, alpha: float = 0.1, 
                 gamma: float = 0.95, epsilon: float = 0.1):
        """
        Args:
            env: Entorno de trading
            alpha: Tasa de aprendizaje (0-1)
            gamma: Factor de descuento (0-1)
            epsilon: Exploración vs explotación (0-1)
        """
        self.env = env
        self.alpha = alpha
        self.gamma = gamma
        self.epsilon = epsilon
        
        # Tabla Q: diccionario {estado_discreto: [Q(s,0), Q(s,1), Q(s,2)]}
        self.q_table = defaultdict(lambda: np.zeros(3))
        
        # Historial de entrenamiento
        self.episode_rewards = []
        self.episode_lengths = []
    
    def _discretize_state(self, state: np.ndarray) -> tuple:
        """
        Convierte estado continuo a discreto.
        
        Cada dimensión se divide en bins:
        - Precio: 10 bins (rango 0-2)
        - SMA10: 5 bins
        - SMA50: 5 bins  
        - RSI: 5 bins (0-100 → 0,20,40,60,80,100)
        - Volatilidad: 3 bins (baja, media, alta)
        - Momentum: 5 bins
        - Posición: 2 bins (0 o 1)
        - Capital: 5 bins
        
        Total: 10*5*5*5*3*5*2*5 = 187,500 estados posibles
        (Pero en la práctica muchos nunca se visitan)
        """
        # Bins predefinidos basados en rangos esperados
        bins = [
            np.linspace(0, 3, 11),      # Precio: 10 bins
            np.linspace(0, 3, 6),       # SMA10: 5 bins
            np.linspace(0, 3, 6),       # SMA50: 5 bins
            np.linspace(0, 1, 6),       # RSI: 5 bins (ya normalizado)
            np.linspace(0, 5, 4),       # Volatilidad: 3 bins
            np.linspace(-2, 2, 6),      # Momentum: 5 bins
            [0, 1],                     # Posición: 2 valores
            np.linspace(0.5, 3, 6),     # Capital: 5 bins
        ]
        
        discretized = tuple(
            int(np.digitize(state[i], bins[i]) - 1) 
            for i in range(len(state))
        )
        
        return discretized
    
    def choose_action(self, state_discrete: tuple) -> int:
        """ε-greedy: explora con probabilidad epsilon, explota otherwise."""
        if random.random() < self.epsilon:
            return random.randint(0, 2)  # Explorar: acción aleatoria
        
        return np.argmax(self.q_table[state_discrete])  # Explotar: mejor acción
    
    def train(self, n_episodes: int = 100, verbose: bool = True):
        """
        Entrena el agente por múltiples episodios.
        
        Args:
            n_episodes: Número de episodes de entrenamiento
            verbose: Imprimir progreso
        """
        for episode in range(n_episodes):
            state = self.env.reset()
            state_discrete = self._discretize_state(state)
            
            total_reward = 0
            steps = 0
            
            while True:
                action = self.choose_action(state_discrete)
                next_state, reward, done = self.env.step(action)
                
                if done:
                    break
                
                next_state_discrete = self._discretize_state(next_state)
                
                # Actualización Q-Learning
                current_q = self.q_table[state_discrete][action]
                max_next_q = np.max(self.q_table[next_state_discrete])
                
                new_q = current_q + self.alpha * (reward + self.gamma * max_next_q - current_q)
                self.q_table[state_discrete][action] = new_q
                
                state_discrete = next_state_discrete
                total_reward += reward
                steps += 1
            
            # Decaimiento de epsilon (exploración → explotación)
            self.epsilon = max(0.01, self.epsilon * 0.99)
            
            self.episode_rewards.append(total_reward)
            self.episode_lengths.append(steps)
            
            if verbose and (episode + 1) % 10 == 0:
                avg_reward = np.mean(self.episode_rewards[-10:])
                print(f"   Episode {episode+1}/{n_episodes} | "
                      f"Avg Reward (last 10): {avg_reward:.2f} | "
                      f"Epsilon: {self.epsilon:.3f}")
    
    def evaluate(self, data: pd.DataFrame) -> dict:
        """Evalúa la estrategia aprendida en datos no vistos."""
        env = TradingEnvironment(data)
        state = env.reset()
        
        equity_curve = [env.initial_capital]
        
        while True:
            state_discrete = self._discretize_state(state)
            action = np.argmax(self.q_table[state_discrete])  # Pure exploitation
            
            next_state, _, done = env.step(action)
            
            if done:
                break
            
            state = next_state
            equity_curve.append(env._get_equity())
        
        final_value = equity_curve[-1]
        total_return = ((final_value / env.initial_capital) - 1) * 100
        
        years = (data.index[-1] - data.index[window_size]).days / 365.25 if 'window_size' in dir() else 16
        cagr = (((final_value / env.initial_capital) ** (1 / max(years, 0.1))) - 1) * 100
        
        return {
            "total_return_pct": total_return,
            "cagr": cagr,
            "final_value": final_value,
            "equity_curve": equity_curve,
        }


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 3: EJECUCIÓN Y COMPARACIÓN
# ═══════════════════════════════════════════════════════════════

def load_data(ticker: str = "SPY", start: str = "2010-01-01") -> pd.DataFrame:
    """Descarga datos históricos."""
    print(f"📥 Descargando {ticker}...")
    data = yf.download(ticker, start=start, progress=False)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    print(f"   ✅ {len(data)} velas cargadas")
    return data


def run_q_learning_experiment():
    """Ejecuta experimento completo de Q-Learning."""
    
    print("\n" + "=" * 70)
    print("  RL OPTIMIZER - Q-LEARNING PARA SPY")
    print("=" * 70)
    
    # Cargar datos
    data = load_data("SPY", start="2010-01-01")
    
    # Dividir en train/test
    split_idx = int(len(data) * 0.8)
    train_data = data.iloc[:split_idx]
    test_data = data.iloc[split_idx:]
    
    print(f"\n📊 Datos: {len(train_data)} train / {len(test_data)} test")
    
    # Crear entorno y agente
    env = TradingEnvironment(train_data, window_size=20)
    agent = TabularQLearning(env, alpha=0.1, gamma=0.95, epsilon=0.2)
    
    # Entrenar
    print("\n🎓 ENTRENANDO AGENTE (Q-Learning)...")
    print("-" * 70)
    agent.train(n_episodes=50, verbose=True)
    
    # Evaluar en test set
    print("\n📈 EVALUACIÓN EN DATOS NO VISTOS:")
    print("-" * 70)
    
    results = agent.evaluate(test_data)
    
    print(f"""
╔══════════════════════════════════════════════════╗
║  RESULTADOS Q-LEARNING (Test Set)               ║
╠══════════════════════════════════════════════════╣
║  Retorno Total:       {results['total_return_pct']:>8.2f}%          ║
║  CAGR:                {results['cagr']:>8.2f}%          ║
║  Valor Final:         ${results['final_value']:>10,.2f}      ║
╚══════════════════════════════════════════════════╝
""")
    
    # Comparar con Buy & Hold
    bh_return = ((test_data["Close"].iloc[-1] / test_data["Close"].iloc[0]) - 1) * 100
    print(f"📌 Buy & Hold (mismo período): {bh_return:.2f}%")
    
    if results['total_return_pct'] > bh_return:
        print("   ✅ RL superó a Buy & Hold!")
    else:
        print("   ⚠️  RL no superó a Buy & Hold en este experimento")
    
    return agent, results


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 4: MAIN
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    agent, results = run_q_learning_experiment()
    
    print("\n💡 Próximos pasos:")
    print("   1. Ajustar hiperparámetros (alpha, gamma, epsilon)")
    print("   2. Probar DQN (Deep Q-Network) para mejor performance")
    print("   3. Agregar más features al estado (volatilidad, volumen)")
    print("   4. Implementar PPO (Proximal Policy Optimization)")