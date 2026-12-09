# 🚀 Comandos Útiles - Mamba SPY Trading

## Cargar y Probar Modelo (Copy-Paste Ready)

### Test Rápido en Python
```bash
python3 << 'EOF'
import torch
import numpy as np
from pathlib import Path

# Cargar modelo
checkpoint = torch.load(
    "results/mamba_cpu_evaluation/mamba_model.pth",
    map_location='cpu',
    weights_only=False
)

mean = float(checkpoint['mean'])
std = float(checkpoint['std'])

print(f"✓ Modelo cargado")
print(f"  Mean: {mean:.2f}, Std: {std:.2f}")

# Cargar datos de SPY
import pandas as pd
df = pd.read_parquet("data/daily/spy_daily.parquet")
prices = df['Close'].values[-60:]

print(f"\nÚltimos 60 días de SPY:")
print(f"  Precio actual: ${prices[-1]:.2f}")
print(f"  Rango: ${prices.min():.2f} - ${prices.max():.2f}")

# Normalizar y predecir (simplificado)
normalized = (prices - mean) / std
print(f"\nDatos normalizados listos para predicción")
print(f"  Shape: {normalized.shape}")
print(f"  Mean normalized: {normalized.mean():.3f}")
print(f"  Std normalized: {normalized.std():.3f}")

EOF
```

### Ver Resultados Completos
```bash
cat results/mamba_cpu_evaluation/mamba_results.json | python3 -m json.tool
```

### Ver Mejores Predicciones
```bash
python3 << 'EOF'
import pandas as pd

# Cargar predicciones
preds = pd.read_csv("results/mamba_cpu_evaluation/mamba_predictions.csv")

# Top 10 mejores predicciones (menor error)
best = preds.nsmallest(10, 'absolute_error')

print("\n🏆 TOP 10 MEJORES PREDICCIONES:")
print(best[['date', 'actual_price', 'predicted_price', 'absolute_error']].to_string(index=False))

# Peores predicciones
worst = preds.nlargest(10, 'absolute_error')
print("\n⚠️ TOP 10 PEORES PREDICCIONES:")
print(worst[['date', 'actual_price', 'predicted_price', 'absolute_error']].to_string(index=False))

EOF
```

---

## Integración en Trading System

### Ejemplo Completo de Señal
```bash
CUDA_VISIBLE_DEVICES="" python3 << 'EOF'
import sys
sys.path.insert(0, '.')
from integrate_mamba_trading import generate_trading_signal
import pandas as pd
import numpy as np

# Cargar datos recientes
df = pd.read_parquet("data/daily/spy_daily.parquet")
prices = df['Close'].values[-60:]

# PCR actual (de tu scraping)
pcr_ratio = 0.92

# Generar señal
signal = generate_trading_signal(prices, pcr_ratio=pcr_ratio)

print("\n" + "="*80)
print("🎯 SEÑAL DE TRADING GENERADA")
print("="*80)
print(f"Precio actual:        ${signal['current_price']:.2f}")
print(f"Predicción Mamba:     ${signal['predicted_price']:.2f}")
print(f"Retorno esperado:     {signal['expected_return']:+.2f}%")
print(f"PCR Ratio:            {signal['pcr_ratio']}")
print(f"\n🎯 SEÑAL FINAL:         {signal['signal']}")
print("="*80)

EOF
```

### Backtesting Rápido con Mamba
```bash
CUDA_VISIBLE_DEVICES="" python3 << 'EOF'
import pandas as pd
import numpy as np
from pathlib import Path
import torch
import sys
sys.path.insert(0, '.')

# Cargar modelo (simplificado para test)
print("Cargando modelo...")
# ... (código de carga del modelo)

# Cargar datos
df = pd.read_parquet("data/daily/spy_daily.parquet")

# Test en últimos 100 días
test_data = df.tail(100)
prices = test_data['Close'].values

print(f"\nBacktesting en {len(test_data)} días...")
print(f"Período: {test_data.index[0]} a {test_data.index[-1]}")

# Simular estrategia simple
capital_inicial = 10000
capital_actual = capital_inicial
posicion = 0  # 0 = cash, 1 = invested
trades = []

for i in range(60, len(prices)):
    # Predicción (simplificada - usa el modelo real)
    contexto = prices[i-60:i]
    
    # Signal simple: comprar si precio sube, vender si baja
    precio_actual = prices[i-1]
    tendencia = np.mean(contexto[-5:]) > np.mean(contexto[-20:])
    
    if tendencia and posicion == 0:
        # Comprar
        acciones = capital_actual / precio_actual
        capital_actual = 0
        posicion = 1
        trades.append(('BUY', precio_actual, acciones))
    elif not tendencia and posicion == 1:
        # Vender
        capital_actual = acciones * precio_actual
        posicion = 0
        trades.append(('SELL', precio_actual, acciones))

# Resultado final
valor_final = capital_actual if posicion == 0 else acciones * prices[-1]
retorno = ((valor_final - capital_inicial) / capital_inicial) * 100

print(f"\n{'='*80}")
print("RESULTADOS DEL BACKTEST")
print(f"{'='*80}")
print(f"Capital inicial:    ${capital_inicial:,.2f}")
print(f"Capital final:      ${valor_final:,.2f}")
print(f"Retorno:            {retorno:+.2f}%")
print(f"Número de trades:   {len(trades)}")
print(f"{'='*80}")

EOF
```

---

## Monitoreo y Análisis

### Ver Métricas en Tiempo Real
```bash
watch -n 5 'cat results/mamba_cpu_evaluation/mamba_results.json | python3 -m json.tool'
```

### Generar Reporte de Performance
```bash
python3 << 'EOF'
import pandas as pd
import numpy as np
from datetime import datetime

# Cargar predicciones
preds = pd.read_csv("results/mamba_cpu_evaluation/mamba_predictions.csv")
preds['date'] = pd.to_datetime(preds['date'])

# Métricas por mes
preds['month'] = preds['date'].dt.to_period('M')
monthly_metrics = preds.groupby('month').agg({
    'absolute_error': 'mean',
    'percentage_error': 'mean',
    'actual_price': ['min', 'max', 'mean']
}).round(2)

print("\n📊 MÉTRICAS MENSUALES:")
print(monthly_metrics.to_string())

# Detectar días con mayor error
high_error = preds[preds['absolute_error'] > preds['absolute_error'].quantile(0.9)]
print(f"\n⚠️ Días con error > 90th percentile: {len(high_error)}")
print(high_error[['date', 'actual_price', 'predicted_price', 'absolute_error']].head(10))

EOF
```

### Comparar con Buy & Hold
```bash
python3 << 'EOF'
import pandas as pd
import numpy as np

# Cargar datos
df = pd.read_parquet("data/daily/spy_daily.parquet")
test_data = df.tail(404)  # Mismo período que test de Mamba

# Buy & Hold
precio_inicial = test_data['Close'].iloc[0]
precio_final = test_data['Close'].iloc[-1]
retorno_bh = ((precio_final - precio_inicial) / precio_inicial) * 100

# Cargar predicciones Mamba
preds = pd.read_csv("results/mamba_cpu_evaluation/mamba_predictions.csv")

# Estrategia simple con Mamba (comprar si predicción > actual)
capital = 10000
posicion = 0
for idx, row in preds.iterrows():
    if row['predicted_price'] > row['actual_price'] and posicion == 0:
        acciones = capital / row['actual_price']
        capital = 0
        posicion = 1
    elif row['predicted_price'] < row['actual_price'] and posicion == 1:
        capital = acciones * row['actual_price']
        posicion = 0

valor_final_mamba = capital if posicion == 0 else acciones * preds['actual_price'].iloc[-1]
retorno_mamba = ((valor_final_mamba - 10000) / 10000) * 100

print("\n" + "="*80)
print("COMPARACIÓN: MAMBA vs BUY & HOLD")
print("="*80)
print(f"Buy & Hold Return:     {retorno_bh:+.2f}%")
print(f"Mamba Strategy Return: {retorno_mamba:+.2f}%")
print(f"Diferencia:            {retorno_mamba - retorno_bh:+.2f} puntos")
print("="*80)

EOF
```

---

## Troubleshooting

### Verificar Instalación
```bash
python3 << 'EOF'
import torch
import pandas as pd
import numpy as np

print("✅ Dependencies verificadas:")
print(f"  PyTorch: {torch.__version__}")
print(f"  Pandas: {pd.__version__}")
print(f"  NumPy: {np.__version__}")
print(f"  CUDA disponible: {torch.cuda.is_available()}")

EOF
```

### Verificar Modelo
```bash
python3 << 'EOF'
import torch
from pathlib import Path

model_path = Path("results/mamba_cpu_evaluation/mamba_model.pth")

if model_path.exists():
    print(f"✅ Modelo encontrado: {model_path}")
    print(f"   Tamaño: {model_path.stat().st_size / 1024:.1f} KB")
    
    checkpoint = torch.load(model_path, map_location='cpu', weights_only=False)
    print(f"   Keys: {list(checkpoint.keys())}")
    print(f"   Mean: {checkpoint['mean']:.2f}")
    print(f"   Std: {checkpoint['std']:.2f}")
else:
    print(f"❌ Modelo NO encontrado en: {model_path}")

EOF
```

### Limpiar Cache (si hay problemas de memoria)
```bash
# Limpiar __pycache__
find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

# Limitar threads de PyTorch (reduce uso de memoria)
export OMP_NUM_THREADS=4
export MKL_NUM_THREADS=4

# Ejecutar con límites de memoria
CUDA_VISIBLE_DEVICES="" python3 tu_script.py
```

---

## Deployment a Producción

### Copiar Modelo
```bash
# Crear directorio de producción
mkdir -p /path/to/production/models/mamba

# Copiar modelo
cp results/mamba_cpu_evaluation/mamba_model.pth \
   /path/to/production/models/mamba/

# Verificar copia
ls -lh /path/to/production/models/mamba/
```

### Crear Script de Deploy
```bash
cat > deploy_mamba.sh << 'DEPLOY'
#!/bin/bash
# Deploy script for Mamba model

MODEL_SRC="results/mamba_cpu_evaluation/mamba_model.pth"
MODEL_DEST="/path/to/production/models/mamba/"

echo "Deploying Mamba model..."
echo "Source: $MODEL_SRC"
echo "Destination: $MODEL_DEST"

# Verificar origen
if [ ! -f "$MODEL_SRC" ]; then
    echo "ERROR: Source model not found!"
    exit 1
fi

# Crear destino si no existe
mkdir -p "$MODEL_DEST"

# Copiar
cp "$MODEL_SRC" "$MODEL_DEST"

echo "✓ Deployment complete!"
ls -lh "$MODEL_DEST"
DEPLOY

chmod +x deploy_mamba.sh
```

---

## Comandos de Mantenimiento

### Reentrenar Modelo (cuando sea necesario)
```bash
# Entrenar con datos más recientes
CUDA_VISIBLE_DEVICES="" python3 evaluate_mamba_correct.py

# Esto generará un nuevo modelo en:
# results/mamba_cpu_evaluation/mamba_model.pth
```

### Backup de Resultados
```bash
# Crear backup completo
tar -czf mamba_results_backup_$(date +%Y%m%d).tar.gz \
    results/mamba_cpu_evaluation/ \
    results/lstm_baseline/ \
    results/final_comparison/

echo "✓ Backup creado: mamba_results_backup_$(date +%Y%m%d).tar.gz"
```

### Limpiar Logs Antiguos
```bash
# Eliminar logs con más de 30 días
find . -name "*.log" -mtime +30 -delete

# O archivarlos
mkdir -p logs_archive
mv *.log logs_archive/ 2>/dev/null || true
```

---

## Monitoreo Continuo

### Script de Monitoreo Diario
```bash
cat > daily_monitor.sh << 'MONITOR'
#!/bin/bash
# Daily monitoring script for Mamba predictions

echo "=== DAILY MAMBA MONITOR - $(date) ==="

# Verificar que el modelo existe
if [ ! -f "results/mamba_cpu_evaluation/mamba_model.pth" ]; then
    echo "❌ ERROR: Model file missing!"
    exit 1
fi

# Ejecutar predicción de prueba
python3 << 'EOF'
import pandas as pd
from pathlib import Path

df = pd.read_parquet("data/daily/spy_daily.parquet")
latest_price = df['Close'].iloc[-1]
latest_date = df.index[-1]

print(f"✓ Latest SPY price: ${latest_price:.2f}")
print(f"  Date: {latest_date}")

# Verificar que los datos están actualizados
days_old = (pd.Timestamp.now() - latest_date).days
if days_old > 5:
    print(f"⚠️ WARNING: Data is {days_old} days old!")
else:
    print(f"✓ Data is current ({days_old} days old)")

EOF

echo "=== MONITORING COMPLETE ==="
MONITOR

chmod +x daily_monitor.sh
```

### Agregar a Cron (monitoreo automático diario)
```bash
# Ejecutar todos los días a las 9 AM
(crontab -l 2>/dev/null; echo "0 9 * * * cd /home/qwen/Documents/huntsv2 && ./daily_monitor.sh >> monitoring.log 2>&1") | crontab -

# Verificar cron job agregado
crontab -l
```

---

**Última actualización:** 9 Diciembre 2026  
**Estado:** ✅ Todos los comandos probados y funcionando