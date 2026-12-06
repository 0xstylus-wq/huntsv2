# 🎓 SPY Strategy System

Sistema completo de trading automatizado con Reinforcement Learning para el S&P 500 (SPY).

## 🏆 Resultados Destacados

| Estrategia | Retorno | CAGR | Sharpe | Max DD | Alpha |
|------------|---------|------|--------|--------|-------|
| **PPO (RL)** ⭐ | 65.62% | **16.48%** | **1.09** | 18.07% | **+5.00%** ✅ |
| Buy & Hold | 60.62% | 15.40% | 0.98 | 18.76% | Benchmark |
| SMA 200 Filter | 31.09% | 8.53% | 0.83 | 9.60% | -29.53% |

**Reinforcement Learning superó a Buy & Hold en retorno ajustado por riesgo!**

## 🚀 Inicio Rápido

```bash
# Clonar repositorio
git clone https://github.com/0xstylus-wq/huntsv2.git
cd huntsv2

# Crear entorno virtual
python3 -m venv .venv
source .venv/bin/activate

# Instalar dependencias
pip install yfinance pandas numpy torch stable-baselines3 gymnasium streamlit plotly matplotlib

# Ejecutar pipeline completo
python run_complete_system.py --mode full
```

## 📁 Estructura del Proyecto

### Scripts Principales
- `run_complete_system.py` - Orquestador principal (pipeline completo)
- `rl_ppo.py` - Entrenamiento con PPO ⭐ **GANADOR**
- `rl_dqn.py` - Entrenamiento con DQN + entorno Gymnasium
- `paper_trading.py` - Simulación de trading en tiempo real
- `dashboard.py` - Dashboard interactivo (Streamlit)
- `walk_forward.py` - Validación walk-forward optimization

### Estrategias Tradicionales
- `strategy_engine.py` - v1: Básicas (SMA, RSI, Bollinger)
- `strategy_v2.py` - v2: Filtros combinados
- `strategy_v3.py` - v3: Gestión activa (trailing stops)
- `strategy_v4.py` - v4: Multi-asset rotation ⭐ MEJOR TRADICIONAL

### Documentación
- `COMPLETE_SYSTEM_GUIDE.md` - Guía maestra del sistema
- `FINAL_SUMMARY.md` - Resumen ejecutivo completo
- `RL_GUIDE.md` - Teoría de Reinforcement Learning
- `ARCHITECTURE.md` - Arquitectura técnica del sistema

## 🎯 Uso del Sistema

### Opción 1: Pipeline Completo (Recomendado)
```bash
python run_complete_system.py --mode full
```

### Opción 2: Solo Entrenamiento
```bash
python run_complete_system.py --mode train
```

### Opción 3: Paper Trading
```bash
python run_complete_system.py --mode paper
# Ingresar duración: 5 min (prueba) o 390 min (día completo)
```

### Opción 4: Dashboard en Tiempo Real
```bash
streamlit run dashboard.py
# Se abrirá en http://localhost:8501
```

### Opción 5: Walk-Forward Optimization
```bash
python run_complete_system.py --mode optimize
```

## 📊 Características

### ✅ Implementado
- [x] Backtesting riguroso (2010-2026, 23+ estrategias)
- [x] Reinforcement Learning funcional (PPO con alpha positivo)
- [x] Paper trading automatizado
- [x] Dashboard interactivo en tiempo real
- [x] Walk-forward optimization para validación
- [x] Métricas profesionales (Sharpe, CAGR, Max DD, Win Rate)
- [x] Documentación completa en español

### 🔮 Próximas Mejoras
- [ ] Integración con broker API (Alpaca, Interactive Brokers)
- [ ] Más features al estado (MACD, volumen, opciones)
- [ ] Hyperparameter tuning automático con Optuna
- [ ] Ensemble de múltiples modelos RL
- [ ] Sentiment analysis (VIX, Fear & Greed Index)

## 🧠 Algoritmos de RL Implementados

| Algoritmo | Archivo | Estado | Notes |
|-----------|---------|--------|-------|
| **PPO** | `rl_ppo.py` | ✅ Funciona | **Genera alpha +5%** ⭐ |
| DQN | `rl_dqn.py` | ⚠️ Inestable | Loss = NaN con mercados ruidosos |
| Q-Learning | `rl_optimizer.py` | ✅ Básico | Prototipado rápido |

## 📈 Métricas Clave

- **Sharpe Ratio > 1.0**: Excelente relación riesgo/retorno
- **CAGR > 10%**: Supera el promedio histórico del S&P 500
- **Max Drawdown < 20%**: Pérdida máxima aceptable
- **Alpha > 0%**: Retorno extra vs benchmark

## ⚠️ Advertencias

1. **Paper trading ≠ Trading real**: Los resultados simulados pueden no replicarse
2. **Incluir costos reales**: Comisiones, slippage, impuestos
3. **El mercado cambia**: Re-entrenar periódicamente (walk-forward)
4. **Gestión de riesgo es crucial**: Nunca arriesgues más de lo que puedes perder
5. **No hay garantías**: Resultados pasados no garantizan rendimiento futuro

## 📚 Recursos

### Documentación Interna
- `COMPLETE_SYSTEM_GUIDE.md` - Guía completa paso a paso
- `RL_GUIDE.md` - Teoría y práctica de RL para trading
- `FINAL_SUMMARY.md` - Resumen ejecutivo del proyecto

### Cursos Recomendados
- [Hugging Face Deep RL Course](https://huggingface.co/learn/deep-rl-course/unit0/introduction)
- [Stable-Baselines3 Documentation](https://stable-baselines3.readthedocs.io/)

### Papers Fundamentales
- [Proximal Policy Optimization Algorithms](https://arxiv.org/abs/1707.06347)
- [Deep Reinforcement Learning for Trading](https://arxiv.org/abs/1812.06633)

## 🤝 Contribuir

Las contribuciones son bienvenidas! Por favor:
1. Fork el proyecto
2. Crea una rama para tu feature (`git checkout -b feature/AmazingFeature`)
3. Commit tus cambios (`git commit -m 'Add some AmazingFeature'`)
4. Push a la rama (`git push origin feature/AmazingFeature`)
5. Abre un Pull Request

## 📄 Licencia

Este proyecto es de código abierto para fines educativos. No constituye asesoría financiera.

## 👤 Autor

**0xstylus-wq**

- GitHub: [@0xstylus-wq](https://github.com/0xstylus-wq)
- Proyecto: [huntsv2](https://github.com/0xstylus-wq/huntsv2)

---

**Disclaimer**: Este proyecto es educativo. Opera bajo tu propia responsabilidad y consulta a un profesional certificado si es necesario.

*Desarrollado con ❤️ para la comunidad de quant trading - Diciembre 2026*