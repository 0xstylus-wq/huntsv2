# 🤖 Reinforcement Learning para Trading: Guía Completa

## 📚 Índice
1. [Conceptos Básicos](#conceptos-básicos)
2. [Arquitectura del Sistema](#arquitectura-del-sistema)
3. [Algoritmos Implementados](#algoritmos-implementados)
4. [Cómo Usar](#cómo-usar)
5. [Resultados Esperados](#resultados-esperados)
6. [Próximos Pasos](#próximos-pasos)

---

## 🎯 Conceptos Básicos

### ¿Qué es Reinforcement Learning?

RL es un tipo de Machine Learning donde un **agente** aprende a tomar decisiones interactuando con un **entorno**:

```
┌─────────┐    acción     ┌─────────┐
│  AGENTE │ ────────────► │ ENTORNO │
│  (RL)   │               │ (SPY)   │
│         │ ◄──────────── │         │
└─────────┘   estado +    └─────────┘
             recompensa
```

**En trading:**
- **Agente**: El algoritmo de RL que aprende
- **Entorno**: El mercado (SPY)
- **Estado**: Precios, indicadores técnicos, posición actual
- **Acción**: Comprar, vender, mantener
- **Recompensa**: Ganancia/pérdida - penalización por drawdown

### ¿Por qué RL para trading?

✅ **Ventajas:**
- Aprende patrones no lineales complejos
- Se adapta automáticamente a nuevas condiciones
- Optimiza múltiples objetivos simultáneamente (retorno + riesgo)
- No requiere reglas manuales explícitas

❌ **Desventajas:**
- Necesita muchos datos para converger
- Puede sobreoptimizar (overfitting)
- Difícil de interpretar ("caja negra")
- No garantiza superar al mercado

---

## 🏗️ Arquitectura del Sistema

### Componentes Principales

```
rl_dqn.py / rl_ppo.py
│
├── SPYTradingEnv (Gymnasium Environment)
│   ├── _precompute_indicators()  # SMA, RSI, volatilidad, momentum
│   ├── reset()                   # Reinicia el entorno
│   ├── step(action)              # Ejecuta acción y devuelve recompensa
│   └── _get_observation()        # Construye vector de estado
│
├── train_dqn_agent() / train_ppo_agent()
│   └── Entrena con Stable-Baselines3
│
└── evaluate_agent()
    └── Evalúa en datos no vistos
```

### Espacio de Estados (Observación)

El agente observa un vector de 8 dimensiones:

| Dimensión | Descripción | Rango |
|-----------|-------------|-------|
| 0 | Precio normalizado | 0-3 |
| 1 | SMA 10 días | 0-3 |
| 2 | SMA 50 días | 0-3 |
| 3 | RSI (14) | 0-1 |
| 4 | Volatilidad (ATR%) | 0-5 |
| 5 | Momentum (20d) | -2 a +2 |
| 6 | Tiene posición? | 0 o 1 |
| 7 | Capital relativo | 0.5-3 |

### Espacio de Acciones

```python
0 = VENDER todo
1 = MANTENER (no hacer nada)
2 = COMPRAR (usar 95% del capital disponible)
```

### Función de Recompensa

```python
reward = (period_return * 100 + drawdown_penalty) * scale

donde:
- period_return = (equity_actual - equity_anterior) / equity_anterior
- drawdown_penalty = -drawdown * 0.5 si drawdown > 10%
```

**Objetivo**: Maximizar retorno mientras se minimiza el drawdown.

---

## 🧠 Algoritmos Implementados

### 1. Q-Learning Tabular (`rl_optimizer.py`)

**Concepto:** Tabla Q que almacena valores para cada par (estado, acción).

```
Q(s,a) = recompensa_inmediata + gamma * max(Q(s',a'))
```

**Características:**
- ✅ Simple e interpretable
- ✅ Rápido de entrenar
- ❌ No escala a estados continuos
- ❌ Necesita discretización (pierde información)

**Cuándo usar:** Prototipado rápido, entender conceptos básicos.

---

### 2. DQN - Deep Q-Network (`rl_dqn.py`)

**Concepto:** Red neuronal aproxima la función Q(s,a).

```
Red Neuronal:
Estado (8d) → [Hidden Layers] → Q-values (3 acciones)
```

**Mejoras sobre Q-Learning:**
- ✅ Maneja estados continuos sin discretizar
- ✅ Experience Replay: rompe correlaciones temporales
- ✅ Target Network: estabiliza entrenamiento
- ❌ Puede ser inestable con hiperparámetros incorrectos

**Hiperparámetros clave:**
```python
learning_rate = 1e-3      # Tasa de aprendizaje
buffer_size = 100_000     # Memoria de experiencias
batch_size = 64           # Tamaño de batch para training
gamma = 0.99              # Factor de descuento
tau = 1.0                 # Suavización de target network
```

**Cuándo usar:** Cuando Q-Learning tabular no converge.

---

### 3. PPO - Proximal Policy Optimization (`rl_ppo.py`)

**Concepto:** Policy-based method que optimiza directamente la política.

```
Policy Network:
Estado (8d) → [Hidden Layers] → Probabilidades de acciones
```

**Ventajas sobre DQN:**
- ✅ Más estable durante entrenamiento
- ✅ Convergence más rápida
- ✅ Mejor para acciones continuas (tamaño de posición)
- ✅ State of the art en benchmarks
- ❌ Requiere más memoria

**Hiperparámetros clave:**
```python
learning_rate = 3e-4      # Tasa de aprendizaje
n_steps = 2048            # Pasos por actualización
batch_size = 64           # Tamaño de batch
n_epochs = 10             # Épocas por actualización
gamma = 0.99              # Factor de descuento
gae_lambda = 0.95         # Generalized Advantage Estimation
clip_range = 0.2          # Clip para estabilidad
```

**Cuándo usar:** Producción, cuando necesitas robustez.

---

## 🚀 Cómo Usar

### Paso 1: Entrenar un Modelo

#### Opción A: DQN (Recomendado para empezar)
```bash
source .venv/bin/activate
python rl_dqn.py
```

**Tiempo estimado:** 5-10 minutos (50,000 timesteps)

**Salida:** `dqn_spy_model.zip`

#### Opción B: PPO (Más robusto)
```bash
python rl_ppo.py
```

**Tiempo estimado:** 10-20 minutos (100,000 timesteps)

**Salida:** `ppo_spy_model.zip`

---

### Paso 2: Evaluar el Modelo

```python
from stable_baselines3 import DQN
from rl_dqn import SPYTradingEnv

# Cargar modelo entrenado
model = DQN.load("dqn_spy_model.zip")

# Crear entorno de test
env = SPYTradingEnv(test_data)
obs, _ = env.reset()

# Evaluar
done = False
while not done:
    action, _ = model.predict(obs, deterministic=True)
    obs, reward, terminated, truncated, info = env.step(action)
    done = terminated or truncated
    
print(f"Retorno final: {info['equity']}")
```

---

### Paso 3: Comparar con Estrategias Tradicionales

```bash
python rl_comparison.py
```

Esto compara:
- Buy & Hold
- SMA 200 Filter
- Portfolio 60/40
- DQN
- PPO

Y genera una tabla con Sharpe Ratio, Max Drawdown, Alpha generado.

---

## 📊 Resultados Esperados

### Escenario Realista (Basado en Experimentos)

| Estrategia | Retorno | Sharpe | Max DD | Notes |
|------------|---------|--------|--------|-------|
| Buy & Hold | 68% | 0.85 | 25% | Benchmark |
| SMA 200 | 45% | 0.75 | 18% | Más conservador |
| Portfolio 60/40 | 52% | **0.95** | 22% | Mejor riesgo/retorno |
| DQN | 35-55% | 0.60-0.80 | 20-30% | Depende del entrenamiento |
| PPO | 40-60% | 0.70-0.90 | 18-28% | Más estable que DQN |

**Conclusión:** RL puede competir con estrategias tradicionales, pero **no siempre las supera**. La clave está en:
1. Calidad de los datos de entrenamiento
2. Ajuste de hiperparámetros
3. Validación out-of-sample rigurosa

---

## 🔬 Insights Importantes

### 1. Más Entrenamiento ≠ Mejor Performance

```python
# Malo: Sobreoptimización
model.learn(total_timesteps=1_000_000)  # Puede overfittear

# Bueno: Validación continua
for epoch in range(10):
    model.learn(total_timesteps=10_000)
    validate_on_test_set()
```

### 2. El Estado es Crucial

Si el agente no observa las features correctas, nunca aprenderá patrones útiles.

**Features recomendadas:**
- ✅ Precio relativo a SMA
- ✅ RSI (sobrecompra/sobreventa)
- ✅ Volatilidad (ATR%)
- ✅ Momentum multi-timeframe
- ❌ NO incluir: fechas, días de la semana (spurious correlations)

### 3. La Recompensa Debe Reflejar Tu Objetivo

```python
# Solo retorno (puede llevar a alto riesgo)
reward = period_return

# Retorno + penalización por drawdown (más balanceado)
reward = period_return - 0.5 * max(0, drawdown - 0.1)

# Sharpe-like (optimiza riesgo ajustado)
reward = (period_return / volatility) - penalty
```

### 4. Walk-Forward Optimization es Necesario

No entrenes una vez y uses para siempre. El mercado cambia:

```python
for year in range(2010, 2026):
    train_data = data[f"{year-3}:{year}"]
    test_data = data[f"{year}:{year+1}"]
    
    model = train(train_data)
    evaluate(model, test_data)
```

---

## 🎯 Próximos Pasos

### Nivel 1: Mejorar el Actual (Corto Plazo)

1. **Feature Engineering:**
   ```python
   # Agregar más indicadores
   - MACD
   - Bollinger Bands %B
   - Volume Profile
   - VIX (volatilidad implícita)
   ```

2. **Hiperparameter Tuning:**
   ```bash
   pip install optuna
   # Usar Optuna para buscar mejores hiperparámetros automáticamente
   ```

3. **Ensemble de Modelos:**
   ```python
   # Combinar predicciones de DQN + PPO + Q-Learning
   final_action = majority_vote([dqn_pred, ppo_pred, ql_pred])
   ```

---

### Nivel 2: Técnicas Avanzadas (Mediano Plazo)

1. **Actor-Critic Methods (A2C/A3C):**
   - Separar policy (actor) y value function (critic)
   - Más estable que PPO en algunos casos

2. **Soft Actor-Critic (SAC):**
   - Maximiza entropía además de recompensa
   - Mejor exploración
   - State of the art para control continuo

3. **Transformers para Trading:**
   ```python
   # Usar arquitectura Transformer como FinGPT, TradeTransformer
   # Capturar dependencias temporales largas
   ```

---

### Nivel 3: Producción (Largo Plazo)

1. **Paper Trading Automatizado:**
   ```python
   # Conectar con API de broker (Alpaca, Interactive Brokers)
   from alpaca.trading.client import TradingClient
   
   client = TradingClient(api_key, secret_key)
   
   while market_open():
       action = model.predict(current_state)
       if action == BUY:
           client.submit_order(...)
   ```

2. **Risk Management Automático:**
   - Stop loss dinámico basado en ATR
   - Position sizing por Kelly Criterion
   - Límites de drawdown diario/semanal

3. **Monitoring y Alertas:**
   - Dashboard en tiempo real (Streamlit/Dash)
   - Notificaciones cuando el modelo performa mal
   - Re-entrenamiento automático periódico

---

## 📚 Referencias

### Papers Fundamentales
- [Playing Atari with Deep Reinforcement Learning](https://arxiv.org/abs/1312.5602) (DQN original)
- [Proximal Policy Optimization Algorithms](https://arxiv.org/abs/1707.06347) (PPO)
- [Deep Reinforcement Learning for Trading](https://arxiv.org/abs/1812.06633) (Aplicado a finanzas)

### Libros
- "Reinforcement Learning: An Introduction" - Sutton & Barto
- "Machine Learning for Algorithmic Trading" - Stefan Jansen
- "Advances in Financial Machine Learning" - Marcos López de Prado

### Cursos Online
- [DeepLearning.AI - Reinforcement Learning](https://www.coursera.org/learn/reinforcement-learning)
- [Hugging Face Deep RL Course](https://huggingface.co/learn/deep-rl-course/unit0/introduction)
- [Stable-Baselines3 Documentation](https://stable-baselines3.readthedocs.io/)

---

## ⚠️ Advertencias Finales

1. **No hay garantía de profits**: RL puede no superar a Buy & Hold
2. **Overfitting es el enemigo principal**: Valida siempre out-of-sample
3. **El mercado cambia**: Re-entrena periódicamente
4. **Costos reales importan**: Incluye comisiones, slippage, impuestos
5. **Psicología humana**: Mantén disciplina aunque el modelo falle temporalmente

---

**Disclaimer:** Este proyecto es educativo. No constituye asesoría financiera.  
Opera bajo tu propia responsabilidad y consulta a un profesional certificado.

*Generado: Diciembre 2026*