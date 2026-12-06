"""
╔═══════════════════════════════════════════════════════════════╗
║  PPO OPTIMIZER - Proximal Policy Optimization para SPY       ║
║                                                               ║
║  PPO es el estado del arte en RL policy-based.               ║
║  Más estable que DQN, converge más rápido.                   ║
║  Usado por OpenAI en ChatGPT (RLHF).                         ║
╚═══════════════════════════════════════════════════════════════╝

PPO advantages:
- No necesita experience replay
- Más estable con redes grandes
- Mejor para acciones continuas (tamaño de posición)
- State of the art en benchmarks
"""

import yfinance as yf
import pandas as pd
import numpy as np
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv
import warnings
warnings.filterwarnings("ignore")

# Importar el entorno del archivo DQN
from rl_dqn import SPYTradingEnv, load_data


def train_ppo_agent(train_data: pd.DataFrame, total_timesteps: int = 100_000):
    """
    Entrena un agente PPO.
    
    Args:
        train_data: Datos de entrenamiento
        total_timesteps: Número total de pasos
    
    Returns:
        model: Modelo PPO entrenado
    """
    
    print("\n🎓 ENTRENANDO PPO...")
    print("-" * 70)
    
    # Crear entorno
    env = SPYTradingEnv(train_data, window_size=20)
    vec_env = DummyVecEnv([lambda: env])
    
    # Configurar PPO
    model = PPO(
        "MlpPolicy",
        vec_env,
        learning_rate=3e-4,
        n_steps=2048,
        batch_size=64,
        n_epochs=10,
        gamma=0.99,
        gae_lambda=0.95,
        clip_range=0.2,
        verbose=1,
    )
    
    # Entrenar (sin progress bar para evitar dependencia de tqdm/rich)
    model.learn(total_timesteps=total_timesteps, progress_bar=False)
    
    print("\n✅ Entrenamiento PPO completado!")
    
    return model


def evaluate_ppo_agent(model, test_data: pd.DataFrame):
    """Evalúa el agente PPO."""
    
    print("\n📈 EVALUACIÓN PPO (Test Set):")
    print("-" * 70)
    
    env = SPYTradingEnv(test_data, window_size=20)
    obs, _ = env.reset()
    
    equity_curve = [env.initial_capital]
    actions_taken = []
    
    done = False
    while not done:
        action, _states = model.predict(obs, deterministic=True)
        obs, reward, terminated, truncated, info = env.step(action)
        
        actions_taken.append(int(action))
        equity_curve.append(info["equity"])
        
        done = terminated or truncated
    
    final_value = equity_curve[-1]
    total_return = ((final_value / env.initial_capital) - 1) * 100
    
    years = (test_data.index[-1] - test_data.index[20]).days / 365.25
    cagr = (((final_value / env.initial_capital) ** (1 / max(years, 0.1))) - 1) * 100
    
    # Estadísticas
    n_buy = sum(1 for a in actions_taken if a == 2)
    n_sell = sum(1 for a in actions_taken if a == 0)
    n_hold = sum(1 for a in actions_taken if a == 1)
    
    print(f"""
╔══════════════════════════════════════════════════╗
║  RESULTADOS PPO (Test Set)                      ║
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
    
    # Buy & Hold comparison
    bh_return = ((test_data["Close"].iloc[-1] / test_data["Close"].iloc[0]) - 1) * 100
    
    print(f"📌 Buy & Hold: {bh_return:.2f}%")
    
    if total_return > bh_return:
        alpha = total_return - bh_return
        print(f"   ✅ PPO generó alpha de +{alpha:.2f}%!")
    else:
        deficit = bh_return - total_return
        print(f"   ⚠️  Déficit vs Buy & Hold: -{deficit:.2f}%")
    
    return {
        "total_return_pct": total_return,
        "cagr": cagr,
        "final_value": final_value,
        "equity_curve": equity_curve,
    }


def run_ppo_experiment():
    """Ejecuta experimento completo con PPO."""
    
    print("\n" + "=" * 70)
    print("  PPO OPTIMIZER - PROXIMAL POLICY OPTIMIZATION")
    print("=" * 70)
    
    # Cargar datos
    data = load_data("SPY", start="2010-01-01")
    
    # Train/Test split
    split_idx = int(len(data) * 0.8)
    train_data = data.iloc[:split_idx]
    test_data = data.iloc[split_idx:]
    
    print(f"\n📊 Datos: {len(train_data)} train / {len(test_data)} test")
    
    # Entrenar PPO
    model = train_ppo_agent(train_data, total_timesteps=100_000)
    
    # Evaluar
    results = evaluate_ppo_agent(model, test_data)
    
    # Guardar
    model.save("ppo_spy_model.zip")
    print("\n💾 Modelo guardado: ppo_spy_model.zip")
    
    return model, results


if __name__ == "__main__":
    model, results = run_ppo_experiment()