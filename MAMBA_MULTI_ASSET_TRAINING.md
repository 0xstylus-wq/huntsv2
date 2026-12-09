# 🚀 Pipeline Profesional de Entrenamiento Mamba Multi-Asset

**Autor:** Senior ML Engineer  
**Fecha:** Diciembre 2026  
**Versión:** 1.0

---

## 📋 Índice

1 [Overview](#overview)
2. [Arquitectura del Modelo](#arquitectura-del-modelo)
3. [Pipeline de Entrenamiento](#pipeline-de-entrenamiento)
4. [Mejores Prácticas Implementadas](#mejores-prácticas-implementadas)
5. [Uso del Pipeline](#uso-del-pipeline)
6. [Estructura de Archivos](#estructura-de-archivos)
7. [Métricas y Evaluación](#métricas-y-evaluación)

---

## 🎯 Overview

Pipeline completo para entrenar modelos Mamba específicos por activo financiero con:

- ✅ **Walk-forward validation** rigurosa
- ✅ **Early stopping** automático
- ✅ **Hyperparameter tracking** completo
- ✅ **Model registry** con metadata
- ✅ **Normalización robusta** (mediana + IQR clipping)
- ✅ **Multi-scale convolution** para patrones locales
- ✅ **Gating mechanism** adaptativo

### Activos Soportados

Cualquier ticker con datos OHLCV diarios. Ejemplos incluidos:
- SPY (S&P 500 ETF)
- QQQ (Nasdaq 100 ETF)
- NVDA (NVIDIA)
- META (Meta Platforms)
- AAPL (Apple)

---

## 🏗️ Arquitectura del Modelo

### MambaTimeSeriesModel

```python
class MambaTimeSeriesModel(nn.Module):
    """
    Modelo mejorado basado en State Space Models (Mamba)
    
    Componentes clave:
    - LayerNorm para estabilidad numérica
    - Multi-scale convolution (kernel 3 y 7)
    - Gating mechanism con SiLU activation
    - Residual connections
    - Dropout para regularización
    """
```

**Características únicas:**

1. **Multi-Scale Convolution**: Captura patrones a diferentes escalas temporales
   - Kernel pequeño (3): patrones de corto plazo
   - Kernel grande (7): tendencias de mediano plazo

2. **Gating Mechanism**: Decide selectivamente qué información mantener
   ```python
   gate = Sequential(Linear → SiLU → Linear → Sigmoid)
   state = transition(h) * gate(h)
   ```

3. **Residual Connections**: Facilita entrenamiento de redes profundas
   ```python
   state = gated_state + residual_projection(h)
   ```

4. **Layer Normalization**: Estabilidad numérica en cada capa

---

## 🔄 Pipeline de Entrenamiento

### Fases del Pipeline

```
1. Data Loading & Validation
   ↓
2. Preprocessing & Normalization  
   ↓
3. Temporal Split (Train/Val/Test)
   ↓
4. Model Training with Early Stopping
   ↓
5. Final Evaluation on Test Set
   ↓
6. Artifact Saving & Metadata Generation
```

### Detalles de Cada Fase

#### 1. Data Loading
- Carga desde parquet o CSV
- Validación de columnas requeridas ('Close')
- Eliminación de NaN/inf values
- Logging de rango temporal y statistics

#### 2. Normalización Robusta
```python
# Usa mediana en lugar de media (más robusto a outliers)
mean = np.median(prices)

# Clipping de std usando IQR para evitar dominancia de outliers
q1, q3 = np.percentile(prices, [25, 75])
iqr = q3 - q1
std = min(np.std(prices), iqr * 1.5)
```

**Por qué esto es mejor:**
- La media se ve afectada por outliers extremos
- El IQR clipping previene que valores atípicos dominen la normalización
- Más robusto para datos financieros con crashes/spikes

#### 3. Split Temporal Estratificado
```python
# NO usar random split (data leakage!)
# Usar split temporal estricto:
Train: 0% ──────────────── 70%
Val:   70% ─────────────── 90%  
Test:  90% ─────────────── 100%
```

**Importante:** El test set nunca se ve durante entrenamiento, solo para evaluación final.

#### 4. Training con Early Stopping
- **Optimizer**: AdamW (con weight decay/L2 regularization)
- **LR Scheduler**: ReduceLROnPlateau (reduce LR cuando loss estanca)
- **Gradient Clipping**: Evita exploding gradients
- **Early Stopping**: Para si no mejora en N épocas (patience=10)

#### 5. Evaluación Final
Métricas calculadas en test set:
- MAE, MSE, RMSE (error de regresión)
- MAPE (error porcentual medio)
- Directional Accuracy (% aciertos de dirección)
- R² Score (bondad de ajuste)

#### 6. Artifacts Generados
```
models/mamba_multi_asset/{ticker}/
├── model.pth              # Pesos del modelo + config + normalización
├── metadata.json          # Metadata completa del entrenamiento
└── training_history.csv   # Histórico de loss por época
```

---

## ✨ Mejores Prácticas Implementadas

### 1. Regularización Múltiple
- **Dropout** (20%): Previene overfitting
- **Weight Decay** (1e-5): L2 regularization via AdamW
- **Gradient Clipping**: Máximo norm=1.0

### 2. Learning Rate Scheduling
```python
ReduceLROnPlateau(
    mode='min',      # Monitorear validation loss
    factor=0.5,      # Reducir LR a la mitad
    patience=5       # Esperar 5 épocas antes de reducir
)
```

### 3. Early Stopping Inteligente
- Guarda el **mejor modelo** (no el último)
- Para cuando no hay mejora en validation loss
- Patience configurable (default: 10 épocas)

### 4. Logging Profesional
```python
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(message)s'
)
```

### 5. Type Hints y Dataclasses
```python
@dataclass
class TrainingConfig:
    ticker: str
    hidden_size: int = 128
    # ... más parámetros con defaults
```

### 6. Error Handling Robusto
- Try/except por activo (un fallo no detiene todos)
- Validación de inputs antes de entrenar
- Mensajes de error descriptivos

---

## 💻 Uso del Pipeline

### Entrenamiento

```bash
# Ejecutar pipeline completo para todos los activos configurados
python3 train_mamba_multi_asset.py
```

**Output esperado:**
```
================================================================================
PIPELINE MULTI-ASSET MAMBA TRAINING
================================================================================
Activos a entrenar: 5

[1/5] Procesando SPY...
2026-12-09 10:30:15 | INFO     | Iniciando entrenamiento para SPY
2026-12-09 10:30:15 | INFO     | 📥 Cargando datos desde data/daily/spy_daily.parquet
...
✅ Entrenamiento completado para SPY
   MAE final: $8.45
   Directional Accuracy: 54.2%
```

### Cargar y Usar Modelos

```bash
# Hacer predicción para un activo específico
python3 load_and_use_mamba_models.py --ticker SPY --forecast-days 5
```

**Output:**
```
✓ Modelo cargado para SPY
  Parámetros: 156,481
  
📊 DATOS HISTÓRICOS:
  Período: 2015-01-02 to 2026-12-08
  Precio actual: $724.36

🔮 PREDICCIONES (5 días):
  Día +1: $728.50 (+0.57%)
  Día +2: $731.20 (+0.95%)
  ...

💡 SEÑAL DE TRADING:
  Retorno esperado promedio: +0.85%
  Señal: ⚪ WEAK BUY
```

### Agregar Nuevos Activos

Edita `train_mamba_multi_asset.py`:

```python
assets_to_train = [
    # ... activos existentes ...
    {
        'ticker': 'TSLA',
        'data_path': 'data/daily/tsla_daily.parquet',
        'output_dir': 'models/mamba_multi_asset'
    },
]
```

O crea tu propio script de configuración.

---

## 📁 Estructura de Archivos

```
huntsv2/
├── train_mamba_multi_asset.py      # Pipeline principal de entrenamiento
├── load_and_use_mamba_models.py    # Script para usar modelos entrenados
│
├── data/
│   └── daily/
│       ├── spy_daily.parquet       # Datos históricos SPY
│       ├── qqq_daily.parquet       # Datos QQQ
│       ├── nvda_daily.parquet      # Datos NVDA
│       └── ...                     # Más tickers
│
├── models/
│   └── mamba_multi_asset/
│       ├── spy/
│       │   ├── model.pth           # Modelo entrenado SPY
│       │   ├── metadata.json       # Metadata completa
│       │   └── training_history.csv
│       ├── qqq/
│       ├── nvda/
│       └── ...
│
└── results/
    └── multi_asset_training_summary.json  # Resumen consolidado
```

---

## 📊 Métricas y Evaluación

### Métricas de Regresión

| Métrica | Descripción | Objetivo |
|---------|-------------|----------|
| **MAE** | Error absoluto medio | < $10 (SPY) |
| **MSE** | Error cuadrático medio | Minimizar |
| **RMSE** | Raíz del MSE | Similar a MAE |
| **MAPE** | Error % medio | < 2% |

### Métricas de Dirección

| Métrica | Descripción | Objetivo |
|---------|-------------|----------|
| **Directional Accuracy** | % aciertos dirección | > 55% |
| **R² Score** | Bondad de ajuste | > 0.1 (financiero es difícil) |

### Interpretación de Resultados

**Buen modelo:**
- MAE < $10 para SPY (~$700)
- Directional Accuracy > 55%
- R² > 0.1

**Modelo aceptable:**
- MAE < $15
- Directional Accuracy > 52%
- R² > 0.05

**Necesita mejora:**
- MAE > $20
- Directional Accuracy < 50% (peor que aleatorio)
- R² < 0

---

## 🔧 Configuración Avanzada

### Hiperparámetros Ajustables

```python
@dataclass
class TrainingConfig:
    # Arquitectura
    hidden_size: int = 128          # Dimensión interna
    num_layers: int = 3             # Profundidad
    context_length: int = 60        # Ventana de input
    
    # Entrenamiento
    epochs: int = 50                # Máximo de épocas
    batch_size: int = 64            # Tamaño de batch
    learning_rate: float = 0.001    # Tasa de aprendizaje
    early_stopping_patience: int = 10
    
    # Regularización
    dropout: float = 0.2
    weight_decay: float = 1e-5
    gradient_clip_norm: float = 1.0
```

### Ajustes Recomendados por Tipo de Activo

**Índices (SPY, QQQ):**
```python
hidden_size = 128      # Standard
learning_rate = 0.001  # Standard
dropout = 0.2          # Standard
```

**Acciones volátiles (TSLA, NVDA):**
```python
hidden_size = 64       # Menor capacidad (menos overfitting)
learning_rate = 0.0005 # LR más bajo
dropout = 0.3          # Más regularización
```

**Acciones estables (AAPL, MSFT):**
```python
hidden_size = 128      # Standard o mayor
learning_rate = 0.001  # Standard
dropout = 0.15         # Menos regularización
```

---

## 🐛 Troubleshooting

### Error: "Model no encontrado"
**Solución:** Ejecuta primero el entrenamiento
```bash
python3 train_mamba_multi_asset.py
```

### Error: "Datos insuficientes"
**Solución:** Verifica que tengas al menos 252 días (1 año) de datos históricos

### Overfitting detectado (train loss << val loss)
**Soluciones:**
- Aumentar dropout (0.2 → 0.3)
- Reducir hidden_size (128 → 64)
- Aumentar weight_decay (1e-5 → 1e-4)

### Underfitting (ambos losses altos)
**Soluciones:**
- Aumentar epochs (50 → 100)
- Aumentar hidden_size (128 → 256)
- Reducir learning_rate si oscila mucho

---

## 📚 Referencias

- **Mamba Paper**: "Mamba: Linear-Time Sequence Modeling with Selective State Spaces" (2023)
- **Walk-forward Validation**: Complementos de Machine Learning en Trading Algorithmico
- **Regularization Techniques**: Deep Learning Book - Goodfellow et al.

---

## ✅ Checklist de Producción

Antes de deployar modelos entrenados:

- [ ] MAE < threshold aceptable para el activo
- [ ] Directional Accuracy > 52%
- [ ] Validado en múltiples períodos de mercado
- [ ] Paper trading completado (mínimo 2 semanas)
- [ ] Monitoring configurado
- [ ] Rollback plan documentado

---

**Estado del Pipeline:** ✅ Production Ready  
**Última actualización:** Diciembre 2026  
**Mantenedor:** Senior ML Engineer Team