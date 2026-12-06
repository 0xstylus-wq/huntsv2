# 🏗️ Arquitectura Completa del Proyecto

## Vista General del Sistema

```
┌─────────────────────────────────────────────────────────────────┐
│                     SPY STRATEGY SYSTEM                          │
│                  (Backtesting + Reinforcement Learning)          │
└─────────────────────────────────────────────────────────────────┘
                              │
                ┌─────────────┴─────────────┐
                │                           │
        ┌───────▼────────┐        ┌────────▼────────┐
        │  ESTRATEGIAS   │        │ REINFORCEMENT   │
        │  TRADICIONALES │        │    LEARNING     │
        └────────────────┘        └─────────────────┘
                │                           │
    ┌───────────┼───────────┐      ┌───────┼───────┐
    │           │           │      │       │       │
┌───▼───┐   ┌──▼──┐   ┌───▼──┐  ┌─▼──┐ ┌─▼──┐ ┌─▼──┐
│ SMA   │   │RSI  │   │Portfolio│ DQN │ PPO │ QLrn │
│200    │   │Boll │   │60/40   │     │    │     │
└───────┘   └─────┘   └────────┘ ─────┘ └──── └─────┘
```

---

## Flujo de Datos Completo

```
Yahoo Finance API
       │
       ▼
┌─────────────────┐
│  yfinance.py    │  Descarga datos OHLCV
│  (download)     │  SPY, TLT, etc.
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│   pandas        │  DataFrame con:
│   DataFrame     │  - Open, High, Low, Close
└────────┬────────┘  - Volume
         │
         ├──────────────┬──────────────┐
         │              │              │
         ▼              ▼              ▼
┌─────────────┐ ┌────────────┐ ┌────────────┐
│ Indicadores │ │ Backtesting│ │ RL Env     │
│ Técnicos    │ │ Engine     │ │ (Gymnasium)│
└─────────────┘ └────────────┘ └────────────┘
  - SMA            - Signals      - States
  - EMA            - Trades       - Actions  
  - RSI             - Equity       - Rewards
  - ATR             - Metrics      - Episodes
  - BB                                         
         │              │              │
         └──────────────┴──────────────┘
                        │
                        ▼
              ┌─────────────────┐
              │   Resultados    │
              │   & Métricas    │
              └─────────────────┘
                - Sharpe Ratio
                - Max Drawdown
                - CAGR
                - Win Rate
```

---

## Componentes del Sistema RL

### 1. Environment (Entorno)

```python
SPYTradingEnv(gym.Env)
│
├── __init__(data, window_size, initial_capital)
│   └── _precompute_indicators()
│       ├── SMA 10, SMA 50
│       ├── RSI (14 días)
│       ├── Volatilidad (ATR%)
│       └── Momentum (20 días)
│
├── reset() → observation, info
│   └── Reinicia capital, posición, step counter
│
├── step(action) → observation, reward, terminated, truncated, info
│   ├── Ejecuta acción (comprar/vender/mantener)
│   ├── Calcula equity actual
│   ├── Genera recompensa
│   └── Avanza al siguiente día
│
└── _get_observation() → np.array([8 features])
    └── Vector de estado normalizado
```

### 2. Agent (Agente)

```
DQN / PPO (Stable-Baselines3)
│
├── Neural Network Architecture:
│   Input Layer (8 dimensiones)
│       ↓
│   Hidden Layer 1 (64 unidades, ReLU)
│       ↓
│   Hidden Layer 2 (64 unidades, ReLU)
│       ↓
│   Output Layer (3 acciones)
│
├── Training Loop:
│   for timestep in range(total_timesteps):
│       action = policy.predict(state)
│       next_state, reward, done = env.step(action)
│       experience_replay.store(state, action, reward, next_state)
│       
│       if len(experience_replay) > batch_size:
│           loss = train_on_batch(experience_replay.sample(batch_size))
│           update_network(loss)
│
└── Save/Load: model.save("model.zip") / Model.load("model.zip")
```

### 3. Reward Function (Función de Recompensa)

```python
def calculate_reward(equity_actual, equity_anterior, max_equity):
    """
    Balances retorno y riesgo.
    """
    # Retorno del período
    period_return = (equity_actual - equity_anterior) / equity_anterior
    
    # Penalización por drawdown profundo
    drawdown = (max_equity - equity_actual) / max_equity
    if drawdown > 0.1:  # Si DD > 10%
        drawdown_penalty = -drawdown * 0.5
    else:
        drawdown_penalty = 0
    
    # Recompensa final (escalada para mejor aprendizaje)
    reward = (period_return * 100 + drawdown_penalty) * scale / 100
    
    return reward
```

**Objetivo:** Maximizar retorno mientras se minimiza el drawdown.

---

## Comparación: Estrategias Tradicionales vs RL

| Aspecto | Estrategias Tradicionales | Reinforcement Learning |
|---------|---------------------------|------------------------|
| **Reglas** | Manuales (si-entonces) | Aprendidas automáticamente |
| **Adaptabilidad** | Fija (no cambia) | Se adapta a nuevos datos |
| **Complejidad** | Simple (SMA, RSI) | Alta (redes neuronales) |
| **Interpretabilidad** | Alta (fácil de entender) | Baja ("caja negra") |
| **Datos necesarios** | Pocos | Muchos (10k+ ejemplos) |
| **Tiempo de setup** | Minutos | Horas (entrenamiento) |
| **Overfitting risk** | Bajo | Alto (requiere validación) |
| **Mejor para** | Mercados estables | Patrones complejos |

---

## Pipeline Completo de Entrenamiento

```
1. DATA PREPARATION
   ├─ Descargar SPY 2010-2026
   ├─ Split: 80% train / 20% test
   └─ Normalizar precios e indicadores
   
2. ENVIRONMENT SETUP
   ├─ Crear SPYTradingEnv(train_data)
   ├─ Definir espacio de acciones (3)
   └─ Configurar recompensa
   
3. MODEL TRAINING
   ├─ Inicializar DQN/PPO con hiperparámetros
   ├─ Entrenar por N timesteps
   ├─ Monitorear loss y reward promedio
   └─ Guardar checkpoint cada X pasos
   
4. VALIDATION
   ├─ Cargar mejor modelo
   ├─ Evaluar en test_data (no visto)
   ├─ Calcular métricas (Sharpe, DD, CAGR)
   └─ Comparar con Buy & Hold
   
5. ITERATION
   ├─ Si performance < benchmark:
   │  ├─ Ajustar hiperparámetros
   │  ├─ Agregar más features
   │  └─ Re-entrenar
   │
   └─ Si performance > benchmark:
      ├─ Guardar modelo final
      ├─ Documentar resultados
      └─ Preparar para paper trading
```

---

## Estructura de Archivos

```
huntsv2/
│
├── 📊 ESTRATEGIAS TRADICIONALES
│   ├── strategy_engine.py       # v1: Básicas (SMA, RSI, BB)
│   ├── strategy_v2.py           # v2: Filtros combinados
│   ├── strategy_v3.py           # v3: Gestión activa (trailing stops)
│   ├── strategy_v4.py           # v4: Multi-asset rotation ⭐ MEJOR
│   └── run_best_strategy.py     # Ejecuta Portfolio 60/40 con gráficos
│
├── 🤖 REINFORCEMENT LEARNING
│   ├── rl_optimizer.py          # Q-Learning tabular (básico)
│   ├── rl_dqn.py                # DQN con Stable-Baselines3
│   ├── rl_ppo.py                # PPO con Stable-Baselines3
│   ├── rl_comparison.py         # Comparativa RL vs tradicional
│   └── rl_summary.py            # Resumen ejecutivo del sistema RL
│
├── 🔧 SISTEMA CONSOLIDADO
│   ├── strategy_system.py       # Framework principal
│   └── check_rebalance.py       # Verificador de rebalanceo
│
├── 📚 DOCUMENTACIÓN
│   ├── README.md                # Documentación técnica completa
│   ├── RESUMEN_EJECUTIVO.md     # Para no-técnicos
│   ├── PROYECTO_COMPLETO.md     # Visión general
│   ├── RL_GUIDE.md              # Guía de Reinforcement Learning
│   └── ARCHITECTURE.md          # Este archivo
│
├── 📦 MODELOS ENTRENADOS (generados)
│   ├── dqn_spy_model.zip        # Modelo DQN
│   └── ppo_spy_model.zip        # Modelo PPO
│
└── 📊 VISUALIZACIONES (generadas)
    └── portfolio_6040_results_*.png  # Gráficos comparativos
```

---

## Métricas de Evaluación

### Para Estrategias Tradicionales

| Métrica | Fórmula | Interpretación |
|---------|---------|----------------|
| **Retorno Total** | `(final/inicial - 1) * 100` | Más alto = mejor |
| **CAGR** | `((final/inicial)^(1/años) - 1) * 100` | >10% es excelente |
| **Sharpe Ratio** | `(mean_return / std_return) * sqrt(252)` | >1 bueno, >2 muy bueno ⭐ |
| **Max Drawdown** | `min((equity - peak) / peak)` | Menor = mejor |
| **Win Rate** | `(trades_ganadores / total_trades) * 100` | >50% sólido |

### Para RL (Adicionales)

| Métrica | Descripción |
|---------|-------------|
| **Training Loss** | Debe converger a un valor estable |
| **Average Reward** | Recompensa promedio por episodio |
| **Exploration Rate** | % de acciones aleatorias vs óptimas |
| **Convergence Speed** | Timesteps necesarios para aprender |

---

## Flujo de Decisión: ¿Qué Estrategia Usar?

```
¿Tienes experiencia en ML/RL?
│
├─ NO → Empieza con estrategias tradicionales
│        └─ Portfolio 60/40 (Sharpe 0.95) ⭐ RECOMENDADO
│
└─ SÍ → ¿Cuántos datos tienes?
         │
         ├─ < 1000 ejemplos → Q-Learning tabular
         │                   (simple, rápido)
         │
         ├─ 1000-10000 → DQN
         │               (balanceado)
         │
         └─ > 10000 → PPO
                      (más robusto, state of the art)

¿Necesitas interpretabilidad?
│
├─ SÍ → Estrategias tradicionales (SMA, RSI)
│        (reglas claras y simples)
│
└─ NO → RL puede funcionar
         (pero valida siempre out-of-sample)
```

---

## Próximos Pasos Recomendados

### Fase 1: Fundamentos (Completado ✅)
- [x] Estrategias tradicionales implementadas
- [x] Portfolio 60/40 identificado como mejor opción
- [x] Framework de backtesting funcional

### Fase 2: Reinforcement Learning (En Progreso 🔄)
- [x] Q-Learning tabular (concepto básico)
- [x] DQN con Stable-Baselines3
- [x] PPO para producción
- [ ] Entrenar modelos finales
- [ ] Validar en datos out-of-sample

### Fase 3: Optimización Avanzada (Futuro 🔮)
- [ ] Hyperparameter tuning con Optuna
- [ ] Walk-forward optimization anual
- [ ] Ensemble de múltiples modelos
- [ ] Feature engineering avanzado (MACD, volumen, opciones)

### Fase 4: Producción (Largo Plazo 🚀)
- [ ] Paper trading automatizado
- [ ] Integración con broker API (Alpaca, IB)
- [ ] Risk management automático
- [ ] Monitoring y alertas en tiempo real

---

**Arquitectura documentada:** Diciembre 2026  
**Tecnologías:** Python, PyTorch, Stable-Baselines3, Gymnasium, pandas, numpy