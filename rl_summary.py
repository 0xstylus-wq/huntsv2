"""
Resumen Ejecutivo: Reinforcement Learning para SPY
Genera un reporte completo de todo el sistema RL.
"""

import os
from datetime import datetime

def print_header():
    print("\n" + "=" * 70)
    print("  🤖 RESUMEN EJECUTIVO: REINFORCEMENT LEARNING PARA SPY")
    print("=" * 70)

def check_models():
    """Verifica qué modelos están entrenados."""
    
    models = {
        "dqn_spy_model.zip": "DQN (Deep Q-Network)",
        "ppo_spy_model.zip": "PPO (Proximal Policy Optimization)",
    }
    
    print("\n📦 MODELOS ENTRENADOS:")
    print("-" * 70)
    
    trained = []
    for filename, name in models.items():
        if os.path.exists(filename):
            size_mb = os.path.getsize(filename) / (1024 * 1024)
            print(f"   ✅ {name:40s} ({size_mb:.1f} MB)")
            trained.append(name)
        else:
            print(f"   ❌ {name:40s} (no entrenado)")
    
    return trained

def print_architecture():
    """Muestra la arquitectura del sistema."""
    
    print("\n🏗️  ARQUITECTURA DEL SISTEMA:")
    print("-" * 70)
    print("""
┌─────────────────────────────────────────────────────────────┐
│                    SPY TRADING ENVIRONMENT                   │
├─────────────────────────────────────────────────────────────┤
│  Estado (8 dimensiones):                                     │
│    • Precio normalizado                                      │
│    • SMA 10 y SMA 50                                         │
│    • RSI (14 días)                                           │
│    • Volatilidad (ATR%)                                      │
│    • Momentum (20 días)                                      │
│    • Posición actual (bool)                                  │
│    • Capital relativo                                        │
├─────────────────────────────────────────────────────────────┤
│  Acciones (3 opciones):                                      │
│    0 = VENDER todo                                           │
│    1 = MANTENER                                              │
│    2 = COMPRAR (95% del capital)                            │
├─────────────────────────────────────────────────────────────┤
│  Recompensa:                                                 │
│    reward = period_return - drawdown_penalty                │
│    donde drawdown_penalty se activa si DD > 10%             │
└─────────────────────────────────────────────────────────────┘
""")

def print_algorithms():
    """Compara los algoritmos implementados."""
    
    print("\n🧠 ALGORITMOS IMPLEMENTADOS:")
    print("-" * 70)
    print("""
┌──────────────┬─────────────┬─────────────┬─────────────────┐
│ Algoritmo    │ Complejidad│ Velocidad   │ Caso de Uso     │
├──────────────┼─────────────┼─────────────┼─────────────────┤
│ Q-Learning   │ Baja        │ Rápida      │ Prototipado     │
│ DQN          │ Media       │ Media       │ Producción ligera│
│ PPO          │ Alta        │ Lenta       │ Producción ⭐   │
└──────────────┴─────────────┴─────────────┴─────────────────┘

Recomendación: Empieza con DQN, luego migra a PPO para producción.
""")

def print_files():
    """Lista todos los archivos del proyecto RL."""
    
    rl_files = [
        ("rl_optimizer.py", "Q-Learning tabular (básico)"),
        ("rl_dqn.py", "DQN con Stable-Baselines3"),
        ("rl_ppo.py", "PPO con Stable-Baselines3"),
        ("rl_comparison.py", "Comparativa RL vs tradicional"),
        ("RL_GUIDE.md", "Documentación completa de RL"),
    ]
    
    print("\n📁 ARCHIVOS DEL PROYECTO RL:")
    print("-" * 70)
    
    for filename, description in rl_files:
        if os.path.exists(filename):
            size_kb = os.path.getsize(filename) / 1024
            print(f"   ✅ {filename:30s} ({size_kb:.1f} KB) - {description}")
        else:
            print(f"   ❌ {filename:30s} (no encontrado)")

def print_usage_instructions():
    """Instrucciones de uso."""
    
    print("\n🚀 CÓMO USAR:")
    print("-" * 70)
    print("""
1. ENTRENAR UN MODELO:
   
   # DQN (recomendado para empezar)
   python rl_dqn.py
   
   # PPO (más robusto, más lento)
   python rl_ppo.py

2. EVALUAR EL MODELO:
   
   from stable_baselines3 import DQN
   from rl_dqn import SPYTradingEnv
   
   model = DQN.load("dqn_spy_model.zip")
   env = SPYTradingEnv(test_data)
   # ... evaluar ...

3. COMPARAR CON ESTRATEGIAS TRADICIONALES:
   
   python rl_comparison.py

4. LEER DOCUMENTACIÓN:
   
   cat RL_GUIDE.md
""")

def print_key_insights():
    """Insights clave sobre RL para trading."""
    
    print("\n💡 INSIGHTS CLAVE:")
    print("-" * 70)
    print("""
✅ LO QUE FUNCIONA:
   • DQN/PPO pueden aprender patrones no lineales complejos
   • La recompensa debe balancear retorno Y riesgo
   • Feature engineering es crucial (RSI, SMA, volatilidad)
   • Walk-forward validation previene overfitting

❌ LO QUE NO FUNCIONA:
   • Entrenar una vez y usar para siempre (mercado cambia)
   • Más timesteps ≠ mejor performance (overfitting)
   • Ignorar costos de transacción reales
   • Confiar ciegamente en el modelo sin validación

⚠️  ADVERTENCIAS:
   • RL NO garantiza superar a Buy & Hold
   • El mercado tiene mucha aleatoriedad (noise)
   • Necesitas muchos datos para converger
   • Sobreoptimización es el enemigo #1

🎯 PRÓXIMOS PASOS SUGERIDOS:
   1. Entrenar DQN con más timesteps (100k-500k)
   2. Agregar más features al estado (MACD, Bollinger, volumen)
   3. Implementar hyperparameter tuning con Optuna
   4. Hacer walk-forward optimization anual
   5. Paper trading antes de usar dinero real
""")

def print_conclusion(trained_models):
    """Conclusión final."""
    
    print("\n" + "=" * 70)
    print("  CONCLUSIÓN")
    print("=" * 70)
    
    if len(trained_models) == 0:
        print("""
📊 ESTADO ACTUAL: No hay modelos entrenados aún.

PRÓXIMA ACCIÓN RECOMENDADA:
   python rl_dqn.py

Esto tomará ~5-10 minutos y creará tu primer modelo RL.
""")
    elif len(trained_models) == 1:
        print(f"""
📊 ESTADO ACTUAL: {trained_models[0]} entrenado ✅

PRÓXIMA ACCIÓN RECOMENDADA:
   1. Evaluar en datos de test: python rl_comparison.py
   2. Entrenar PPO para comparación: python rl_ppo.py
   3. Ajustar hiperparámetros según resultados
""")
    else:
        print(f"""
📊 ESTADO ACTUAL: {len(trained_models)} modelos entrenados ✅✅

PRÓXIMA ACCIÓN RECOMENDADA:
   1. Comparar todos: python rl_comparison.py
   2. Seleccionar el mejor modelo
   3. Hacer paper trading con él
   4. Considerar ensemble (combinar múltiples modelos)
""")
    
    print("=" * 70)
    print("  ¡Sistema RL listo para usar! 🚀")
    print("=" * 70 + "\n")

def main():
    """Ejecuta el resumen completo."""
    
    print_header()
    
    trained = check_models()
    print_architecture()
    print_algorithms()
    print_files()
    print_usage_instructions()
    print_key_insights()
    print_conclusion(trained)

if __name__ == "__main__":
    main()