"""
╔═══════════════════════════════════════════════════════════════╗
║  DQN OPTIMIZER - Deep Q-Network para Estrategias SPY         ║
║                                                               ║
║  Usa PyTorch + Stable-Baselines3 para aprendizaje profundo.  ║
║  Mucho más poderoso que Q-Learning tabular.                  ║
╚═══════════════════════════════════════════════════════════════╝

DQN (Deep Q-Network):
- Red neuronal aproxima la función Q(s,a)
- Experience Replay: rompe correlaciones temporales
- Target Network: estabiliza el entrenamiento
- Funciona mejor con estados continuos de alta dimensión
"""

import yfinance as yf
import pandas as pd
import numpy as np
import gymnasium as gym
from gymnasium import spaces
import torch
import torch.nn as nn
from stable_baselines3 import DQN
from stable_baselines3.common.vec_env import DummyVecEnv
from stable_baselines3.common.callbacks import EvalCallback
import warnings
warnings.filterwarnings("ignore")


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 1: ENTORNO GYMNASIUM PARA TRADING
# ═══════════════════════════════════════════════════════════════

class SPYTradingEnv(gym.Env):
    """
    Entorno de Gymnasium para trading con SPY.
    
    Compatible con Stable-Baselines3 y otros frameworks de RL.
    """
    
    metadata = {"render_modes": ["human"]}
    
    def __init__(self, data: pd.DataFrame, window_size: int = 20, 
                 initial_capital: float = 10_000.0, reward_scale: float = 100.0):
        """
        Args:
            data: DataFrame con OHLCV
            window_size: Ventana de observación
            initial_capital: Capital inicial
            reward_scale: Escala de recompensas para mejor aprendizaje
        """
        super(SPYTradingEnv, self).__init__()
        
        self.data = data
        self.window_size = window_size
        self.initial_capital = initial_capital
        self.reward_scale = reward_scale
        
        # Espacio de acciones: 0=Vender, 1=Mantener, 2=Comprar
        self.action_space = spaces.Discrete(3)
        
        # Espacio de observación: vector de features normalizadas
        # [precio_norm, sma_10, sma_50, rsi, volatility, momentum, position, capital]
        obs_dim = 8
        self.observation_space = spaces.Box(
            low=-np.inf, high=np.inf, shape=(obs_dim,), dtype=np.float32
        )
        
        # Pre-calcular indicadores
        self._precompute_indicators()
        
        # Reset
        self.reset()
    
    def _precompute_indicators(self):
        """Calcula todos los indicadores técnicos."""
        close = self.data["Close"].values
        
        # Retornos
        self.returns = np.zeros_like(close)
        self.returns[1:] = (close[1:] - close[:-1]) / close[:-1]
        
        # Medias móviles
        self.sma_10 = pd.Series(close).rolling(10).mean().values
        self.sma_50 = pd.Series(close).rolling(50).mean().values
        
        # RSI
        delta = np.diff(close, prepend=close[0])
        gain = np.where(delta > 0, delta, 0)
        loss = np.where(delta < 0, -delta, 0)
        
        avg_gain = pd.Series(gain).rolling(14).mean().values
        avg_loss = pd.Series(loss).rolling(14).mean().values
        
        rs = np.divide(avg_gain, avg_loss, where=avg_loss!=0, out=np.zeros_like(avg_gain))
        self.rsi = 100 - (100 / (1 + rs))
        
        # Volatilidad
        high_low = self.data["High"].values - self.data["Low"].values
        self.volatility = pd.Series(high_low).rolling(14).mean().values / close
        
        # Momentum
        self.momentum = np.zeros_like(close)
        self.momentum[20:] = (close[20:] - close[:-20]) / close[:-20]
    
    def reset(self, seed=None, options=None):
        """Reinicia el entorno."""
        super().reset(seed=seed)
        
        self.current_step = self.window_size
        self.capital = self.initial_capital
        self.position = 0.0
        self.entry_price = 0.0
        self.max_equity = self.initial_capital
        
        observation = self._get_observation()
        info = {}
        
        return observation, info
    
    def _get_observation(self):
        """Construye el vector de observación."""
        idx = self.current_step
        
        # Normalizar respecto al precio inicial
        base_price = self.data["Close"].iloc[0]
        
        price_norm = self.data["Close"].iloc[idx] / base_price
        sma10_norm = self.sma_10[idx] / base_price if not np.isnan(self.sma_10[idx]) else 1.0
        sma50_norm = self.sma_50[idx] / base_price if not np.isnan(self.sma_50[idx]) else 1.0
        
        # RSI ya está entre 0-100, normalizar a 0-1
        rsi_norm = self.rsi[idx] / 100.0 if not np.isnan(self.rsi[idx]) else 0.5
        
        # Volatilidad y momentum: clip para evitar valores extremos
        vol = np.clip(self.volatility[idx] * 10, -5, 5) if not np.isnan(self.volatility[idx]) else 0.0
        mom = np.clip(self.momentum[idx] * 10, -5, 5) if not np.isnan(self.momentum[idx]) else 0.0
        
        observation = np.array([
            price_norm,
            sma10_norm,
            sma50_norm,
            rsi_norm,
            vol,
            mom,
            float(self.position > 0),
            self.capital / self.initial_capital,
        ], dtype=np.float32)
        
        # Asegurar que no hay NaN o infinitos
        observation = np.nan_to_num(observation, nan=0.0, posinf=1.0, neginf=-1.0)
        
        return observation
    
    def step(self, action):
        """Ejecuta una acción."""
        prev_equity = self._get_equity()
        
        close_price = self.data["Close"].iloc[self.current_step]
        
        if action == 2 and self.position == 0:  # COMPRAR
            investment = self.capital * 0.95
            shares_bought = investment / close_price
            
            self.position = shares_bought
            self.entry_price = close_price
            self.capital -= investment
            
        elif action == 0 and self.position > 0:  # VENDER
            sale_value = self.position * close_price
            self.capital += sale_value
            self.position = 0.0
            self.entry_price = 0.0
        
        # Avanzar
        self.current_step += 1
        
        current_equity = self._get_equity()
        self.max_equity = max(self.max_equity, current_equity)
        
        # Recompensa
        period_return = (current_equity - prev_equity) / prev_equity
        
        drawdown = (self.max_equity - current_equity) / self.max_equity
        drawdown_penalty = -drawdown * 0.5 if drawdown > 0.1 else 0
        
        reward = (period_return * 100 + drawdown_penalty) * self.reward_scale / 100
        
        terminated = self.current_step >= len(self.data) - 1
        truncated = False
        
        observation = self._get_observation() if not terminated else np.zeros(8, dtype=np.float32)
        info = {"equity": current_equity}
        
        return observation, reward, terminated, truncated, info
    
    def _get_equity(self):
        """Calcula equity total."""
        if self.position > 0:
            current_price = self.data["Close"].iloc[self.current_step]
            return self.capital + (self.position * current_price)
        return self.capital


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 2: ENTRENAMIENTO CON DQN
# ═══════════════════════════════════════════════════════════════

def train_dqn_agent(train_data: pd.DataFrame, total_timesteps: int = 50_000):
    """
    Entrena un agente DQN usando Stable-Baselines3.
    
    Args:
        train_data: Datos de entrenamiento
        total_timesteps: Número total de pasos de entrenamiento
    
    Returns:
        model: Modelo DQN entrenado
    """
    
    print("\n🎓 ENTRENANDO DQN...")
    print("-" * 70)
    
    # Crear entorno
    env = SPYTradingEnv(train_data, window_size=20)
    vec_env = DummyVecEnv([lambda: env])
    
    # Configurar DQN (hiperparámetros más estables)
    model = DQN(
        "MlpPolicy",  # Red neuronal simple (Multi-Layer Perceptron)
        vec_env,
        learning_rate=5e-4,      # Más bajo para estabilidad
        buffer_size=50_000,       # Menor memoria
        learning_starts=500,     # Empezar a aprender antes
        batch_size=32,           # Batch más pequeño
        tau=0.005,               # Suavización más lenta del target
        gamma=0.95,              # Menor descuento para estabilidad
        train_freq=4,
        gradient_steps=1,
        exploration_fraction=0.2,  # Más exploración inicial
        exploration_final_eps=0.05,
        verbose=1
    )
    
    # Entrenar (sin progress bar para evitar dependencia de tqdm/rich)
    model.learn(total_timesteps=total_timesteps, progress_bar=False)
    
    print("\n✅ Entrenamiento completado!")
    
    return model


def evaluate_dqn_agent(model, test_data: pd.DataFrame):
    """Evalúa el agente entrenado en datos no vistos."""
    
    print("\n📈 EVALUACIÓN EN DATOS NO VISTOS:")
    print("-" * 70)
    
    env = SPYTradingEnv(test_data, window_size=20)
    obs, _ = env.reset()
    
    equity_curve = [env.initial_capital]
    actions_taken = []
    
    done = False
    while not done:
        action, _states = model.predict(obs, deterministic=True)
        obs, reward, terminated, truncated, info = env.step(action)
        
        actions_taken.append(action)
        equity_curve.append(info["equity"])
        
        done = terminated or truncated
    
    final_value = equity_curve[-1]
    total_return = ((final_value / env.initial_capital) - 1) * 100
    
    years = (test_data.index[-1] - test_data.index[20]).days / 365.25
    cagr = (((final_value / env.initial_capital) ** (1 / max(years, 0.1))) - 1) * 100
    
    # Estadísticas de acciones
    n_buy = sum(1 for a in actions_taken if a == 2)
    n_sell = sum(1 for a in actions_taken if a == 0)
    n_hold = sum(1 for a in actions_taken if a == 1)
    
    print(f"""
╔══════════════════════════════════════════════════╗
║  RESULTADOS DQN (Test Set)                      ║
╠══════════════════════════════════════════════════╣
║  Retorno Total:       {total_return:>8.2f}%          ║
║  CAGR:                {cagr:>8.2f}%          ║
║  Valor Final:         ${final_value:>10,.2f}      ║
║                                                  ║
║  Acciones Tomadas:                          ║
║    - Comprar:  {n_buy:>4d}                            ║
║    - Vender:   {n_sell:>4d}                            ║
║    - Mantener: {n_hold:>4d}                            ║
╚══════════════════════════════════════════════════╝
""")
    
    # Comparar con Buy & Hold
    bh_return = ((test_data["Close"].iloc[-1] / test_data["Close"].iloc[0]) - 1) * 100
    
    print(f"📌 Buy & Hold (mismo período): {bh_return:.2f}%")
    
    if total_return > bh_return:
        print("   ✅ DQN superó a Buy & Hold!")
        alpha = total_return - bh_return
        print(f"   🎯 Alpha generado: +{alpha:.2f}%")
    else:
        print("   ⚠️  DQN no superó a Buy & Hold en este experimento")
        deficit = bh_return - total_return
        print(f"   📉 Déficit: -{deficit:.2f}%")
    
    return {
        "total_return_pct": total_return,
        "cagr": cagr,
        "final_value": final_value,
        "equity_curve": equity_curve,
        "actions": actions_taken,
    }


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 3: EJECUCIÓN COMPLETA
# ═══════════════════════════════════════════════════════════════

def load_data(ticker: str = "SPY", start: str = "2010-01-01") -> pd.DataFrame:
    """Descarga datos históricos."""
    print(f"📥 Descargando {ticker}...")
    data = yf.download(ticker, start=start, progress=False)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    print(f"   ✅ {len(data)} velas cargadas")
    return data


def run_dqn_experiment():
    """Ejecuta experimento completo con DQN."""
    
    print("\n" + "=" * 70)
    print("  DQN OPTIMIZER - DEEP REINFORCEMENT LEARNING PARA SPY")
    print("=" * 70)
    
    # Cargar datos
    data = load_data("SPY", start="2010-01-01")
    
    # Dividir en train/test (80/20)
    split_idx = int(len(data) * 0.8)
    train_data = data.iloc[:split_idx]
    test_data = data.iloc[split_idx:]
    
    print(f"\n📊 Datos: {len(train_data)} train / {len(test_data)} test")
    print(f"   Train: {train_data.index[0].date()} → {train_data.index[-1].date()}")
    print(f"   Test:  {test_data.index[0].date()} → {test_data.index[-1].date()}")
    
    # Entrenar DQN
    model = train_dqn_agent(train_data, total_timesteps=50_000)
    
    # Evaluar
    results = evaluate_dqn_agent(model, test_data)
    
    # Guardar modelo
    model.save("dqn_spy_model.zip")
    print("\n💾 Modelo guardado: dqn_spy_model.zip")
    
    return model, results


# ═══════════════════════════════════════════════════════════════
# SECCIÓN 4: MAIN
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    model, results = run_dqn_experiment()
    
    print("\n💡 Próximos pasos:")
    print("   1. Ajustar hiperparámetros (learning_rate, gamma, batch_size)")
    print("   2. Probar PPO (Proximal Policy Optimization) - más estable")
    print("   3. Agregar más features al estado (volumen, opciones, etc.)")
    print("   4. Implementar ensemble de múltiples agentes")
    print("   5. Walk-forward optimization con re-entrenamiento periódico")