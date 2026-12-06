"""
╔═══════════════════════════════════════════════════════════════╗
║  RL COMPARISON - Comparativa: RL vs Estrategias Tradicionales║
║                                                               ║
║  Compara Q-Learning, DQN, PPO contra:                        ║
║  - Buy & Hold                                                 ║
║  - SMA 200 Filter                                             ║
║  - Portfolio 60/40                                            ║
╚═══════════════════════════════════════════════════════════════╝

Métricas de comparación:
- Retorno total y CAGR
- Sharpe Ratio (riesgo ajustado)
- Max Drawdown
- Alpha generado vs benchmark
"""

import pandas as pd
import numpy as np
from stable_baselines3 import DQN, PPO
import warnings
warnings.filterwarnings("ignore")

# Importar componentes
from rl_dqn import SPYTradingEnv, load_data


def calculate_metrics(equity_curve: list, initial_capital: float, data: pd.DataFrame):
    """Calcula métricas completas de una curva de equity."""
    
    equity = np.array(equity_curve)
    
    # Retorno total
    total_return = ((equity[-1] / initial_capital) - 1) * 100
    
    # CAGR
    years = (data.index[-1] - data.index[20]).days / 365.25
    cagr = (((equity[-1] / initial_capital) ** (1 / max(years, 0.1))) - 1) * 100
    
    # Sharpe Ratio (anualizado)
    daily_returns = np.diff(equity) / equity[:-1]
    if len(daily_returns) > 0 and np.std(daily_returns) > 0:
        sharpe = (np.mean(daily_returns) / np.std(daily_returns)) * np.sqrt(252)
    else:
        sharpe = 0
    
    # Max Drawdown
    rolling_max = np.maximum.accumulate(equity)
    drawdown = (equity - rolling_max) / rolling_max
    max_dd = abs(np.min(drawdown)) * 100
    
    return {
        "total_return_pct": total_return,
        "cagr": cagr,
        "sharpe_ratio": sharpe,
        "max_drawdown_pct": max_dd,
        "final_value": equity[-1],
    }


def compare_all_strategies():
    """Compara todas las estrategias: RL + tradicionales."""
    
    print("\n" + "=" * 80)
    print("  COMPARATIVA FINAL: REINFORCEMENT LEARNING VS TRADICIONAL")
    print("=" * 80)
    
    # Cargar datos
    data = load_data("SPY", start="2010-01-01")
    
    split_idx = int(len(data) * 0.8)
    train_data = data.iloc[:split_idx]
    test_data = data.iloc[split_idx:]
    
    print(f"\n📊 Período de evaluación: {test_data.index[0].date()} → {test_data.index[-1].date()}")
    print(f"   ({len(test_data)} días de trading)\n")
    
    results = {}
    
    # ───────────────────────────────────────────────────────────
    # 1. BUY & HOLD (Benchmark)
    # ───────────────────────────────────────────────────────────
    print("1️⃣  Buy & Hold...")
    bh_equity = [10_000.0]
    for i in range(20, len(test_data)):
        price = test_data["Close"].iloc[i]
        prev_price = test_data["Close"].iloc[i-1]
        
        # Simular持有 desde el inicio
        if i == 20:
            shares = 9500 / price  # 95% del capital inicial
            bh_equity.append(shares * price)
        else:
            bh_equity.append(shares * price)
    
    results["Buy & Hold"] = calculate_metrics(bh_equity, 10_000, test_data)
    print(f"   ✅ Retorno: {results['Buy & Hold']['total_return_pct']:.2f}%")
    
    # ───────────────────────────────────────────────────────────
    # 2. SMA 200 FILTER (Estrategia tradicional mejor)
    # ───────────────────────────────────────────────────────────
    print("\n2️⃣  SMA 200 Filter...")
    
    sma_200 = test_data["Close"].rolling(200).mean()
    
    capital = 10_000.0
    position = 0.0
    entry_price = 0.0
    equity_curve = [capital]
    
    for i in range(len(test_data)):
        close = test_data["Close"].iloc[i]
        
        if pd.notna(sma_200.iloc[i]):
            signal = 1 if close > sma_200.iloc[i] else 0
            
            if signal == 1 and position == 0:
                # Comprar
                investment = capital * 0.95
                position = investment / close
                entry_price = close
                capital -= investment
                
            elif signal == 0 and position > 0:
                # Vender
                sale_value = position * close
                capital += sale_value
                position = 0.0
        
        current_equity = capital + (position * close if position > 0 else 0)
        equity_curve.append(current_equity)
    
    results["SMA 200 Filter"] = calculate_metrics(equity_curve, 10_000, test_data)
    print(f"   ✅ Retorno: {results['SMA 200 Filter']['total_return_pct']:.2f}%")
    
    # ───────────────────────────────────────────────────────────
    # 3. PORTFOLIO 60/40 (Ganador anterior)
    # ───────────────────────────────────────────────────────────
    print("\n3️⃣  Portfolio 60/40...")
    
    # Necesitamos datos de TLT también
    tlt_data = load_data("TLT", start="2010-01-01")
    common_dates = test_data.index.intersection(tlt_data.index)
    spy_aligned = test_data.loc[common_dates]
    tlt_aligned = tlt_data.loc[common_dates]
    
    capital = 10_000.0
    spy_shares = (capital * 0.6) / spy_aligned["Close"].iloc[0]
    tlt_shares = (capital * 0.4) / tlt_aligned["Close"].iloc[0]
    
    equity_curve = []
    
    for i in range(len(common_dates)):
        # Rebalanceo mensual
        if i % 21 == 0:
            current_value = spy_shares * spy_aligned["Close"].iloc[i] + tlt_shares * tlt_aligned["Close"].iloc[i]
            
            target_spy = current_value * 0.6
            target_tlt = current_value * 0.4
            
            spy_shares = target_spy / spy_aligned["Close"].iloc[i]
            tlt_shares = target_tlt / tlt_aligned["Close"].iloc[i]
        
        current_equity = spy_shares * spy_aligned["Close"].iloc[i] + tlt_shares * tlt_aligned["Close"].iloc[i]
        equity_curve.append(current_equity)
    
    results["Portfolio 60/40"] = calculate_metrics(equity_curve, 10_000, common_dates.to_frame())
    print(f"   ✅ Retorno: {results['Portfolio 60/40']['total_return_pct']:.2f}%")
    
    # ───────────────────────────────────────────────────────────
    # 4. DQN (Deep Q-Network)
    # ───────────────────────────────────────────────────────────
    print("\n4️⃣  DQN (Deep Q-Network)...")
    
    try:
        dqn_model = DQN.load("dqn_spy_model.zip")
        
        env = SPYTradingEnv(test_data, window_size=20)
        obs, _ = env.reset()
        
        equity_curve = [env.initial_capital]
        
        done = False
        while not done:
            action, _ = dqn_model.predict(obs, deterministic=True)
            obs, reward, terminated, truncated, info = env.step(action)
            
            equity_curve.append(info["equity"])
            done = terminated or truncated
        
        results["DQN"] = calculate_metrics(equity_curve, 10_000, test_data)
        print(f"   ✅ Retorno: {results['DQN']['total_return_pct']:.2f}%")
        
    except FileNotFoundError:
        print("   ⚠️  Modelo no encontrado. Entrena DQN primero con: python rl_dqn.py")
        results["DQN"] = None
    
    # ───────────────────────────────────────────────────────────
    # 5. PPO (Proximal Policy Optimization)
    # ───────────────────────────────────────────────────────────
    print("\n5️⃣  PPO (Proximal Policy Optimization)...")
    
    try:
        ppo_model = PPO.load("ppo_spy_model.zip")
        
        env = SPYTradingEnv(test_data, window_size=20)
        obs, _ = env.reset()
        
        equity_curve = [env.initial_capital]
        
        done = False
        while not done:
            action, _ = ppo_model.predict(obs, deterministic=True)
            obs, reward, terminated, truncated, info = env.step(action)
            
            equity_curve.append(info["equity"])
            done = terminated or truncated
        
        results["PPO"] = calculate_metrics(equity_curve, 10_000, test_data)
        print(f"   ✅ Retorno: {results['PPO']['total_return_pct']:.2f}%")
        
    except FileNotFoundError:
        print("   ⚠️  Modelo no encontrado. Entrena PPO primero con: python rl_ppo.py")
        results["PPO"] = None
    
    # ───────────────────────────────────────────────────────────
    # TABLA COMPARATIVA FINAL
    # ───────────────────────────────────────────────────────────
    print("\n" + "=" * 80)
    print("  TABLA COMPARATIVA FINAL")
    print("=" * 80)
    
    comparison_data = []
    for name, metrics in results.items():
        if metrics is not None:
            comparison_data.append({
                "Estrategia": name,
                "Retorno %": round(metrics["total_return_pct"], 2),
                "CAGR %": round(metrics["cagr"], 2),
                "Sharpe": round(metrics["sharpe_ratio"], 2),
                "Max DD %": round(metrics["max_drawdown_pct"], 2),
            })
    
    comparison_df = pd.DataFrame(comparison_data)
    comparison_df = comparison_df.sort_values("Sharpe", ascending=False).reset_index(drop=True)
    
    print(comparison_df.to_string(index=False))
    
    # ───────────────────────────────────────────────────────────
    # ANÁLISIS DE ALPHA
    # ───────────────────────────────────────────────────────────
    print("\n" + "=" * 80)
    print("  ANÁLISIS DE ALPHA (vs Buy & Hold)")
    print("=" * 80)
    
    bh_return = results["Buy & Hold"]["total_return_pct"]
    
    for name, metrics in results.items():
        if metrics is not None and name != "Buy & Hold":
            alpha = metrics["total_return_pct"] - bh_return
            
            symbol = "✅" if alpha > 0 else "❌"
            print(f"{symbol} {name:25s}: {alpha:+7.2f}% alpha")
    
    # ───────────────────────────────────────────────────────────
    # CONCLUSIÓN
    # ───────────────────────────────────────────────────────────
    print("\n" + "=" * 80)
    print("  CONCLUSIÓN")
    print("=" * 80)
    
    best_strategy = comparison_df.iloc[0]["Estrategia"]
    best_sharpe = comparison_df.iloc[0]["Sharpe"]
    
    print(f"""
🏆 MEJOR ESTRATEGIA: {best_strategy}
   Sharpe Ratio: {best_sharpe}

💡 INSIGHTS:
""")
    
    # Ver si RL superó a tradicional
    rl_strategies = ["DQN", "PPO"]
    traditional_best = max(
        [results[k]["sharpe_ratio"] for k in results.keys() 
         if k not in rl_strategies and results[k] is not None],
        default=0
    )
    
    rl_best = max(
        [results[k]["sharpe_ratio"] for k in rl_strategies 
         if results[k] is not None],
        default=0
    )
    
    if rl_best > traditional_best:
        print("   ✅ Reinforcement Learning SUPERÓ a las estrategias tradicionales!")
        improvement = ((rl_best - traditional_best) / traditional_best) * 100
        print(f"   📈 Mejora en Sharpe: +{improvement:.1f}%")
    else:
        deficit = ((traditional_best - rl_best) / traditional_best) * 100
        print("   ⚠️  Las estrategias tradicionales aún superan a RL")
        print(f"   📉 Diferencia en Sharpe: -{deficit:.1f}%")
        print("\n   💡 Esto es esperado:")
        print("      - RL necesita más datos y entrenamiento")
        print("      - Estrategias simples son más robustas con pocos datos")
        print("      - El mercado tiene mucha aleatoriedad (noise)")


if __name__ == "__main__":
    compare_all_strategies()