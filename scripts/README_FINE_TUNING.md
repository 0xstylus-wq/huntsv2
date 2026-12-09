# Guía de Fine-Tuning con GPU Liberada

## Resumen Rápido

Para hacer fine-tuning de Chronos-3-base necesitas:
1. **Liberar la GPU** (matar Strata o cualquier proceso usándola)
2. **Ejecutar el script de fine-tuning**
3. **Recargar Strata con el modelo fine-tunado**

---

## Opción 1: Script Automático Completo (Recomendado)

```bash
cd /home/qwen/Documents/huntsv2
./scripts/fine_tune_with_gpu.sh
```

Este script:
- ✅ Verifica que Strata no esté corriendo
- ✅ Ofrece matar Strata si aún está activo
- ✅ Verifica memoria GPU libre (>8GB requeridos)
- ✅ Ejecuta fine-tuning automáticamente
- ✅ Guarda el modelo en `models/chronos_finetuned/`
- ✅ Da instrucciones para recargar Strata

---

## Opción 2: Pasos Manuales

### Paso 1: Liberar GPU

```bash
# Ver qué procesos están usando la GPU
nvidia-smi

# Matar Strata (si está corriendo)
pkill -f "strata.*cuda"

# O usar el script interactivo
./scripts/unload_strata.sh
```

### Paso 2: Ejecutar Fine-Tuning

```bash
cd /home/qwen/Documents/huntsv2
source .venv/bin/activate
python fine_tune_chronos_spy.py
```

Esto tomará varios minutos (5-30 min dependiendo de la GPU).

### Paso 3: Verificar Modelo Guardado

```bash
ls -lh models/chronos_finetuned/chronos-3-base-spy-finetuned/
```

Deberías ver archivos como:
- `config.json`
- `model.safetensors` o `pytorch_model.bin`
- `tokenizer_config.json`
- etc.

### Paso 4: Recargar Strata

**Opción A - Desde GUI:**
1. Abre Strata GUI
2. Click "Load Model"
3. Navega a: `/home/qwen/Documents/huntsv2/models/chronos_finetuned/chronos-3-base-spy-finetuned`
4. Click "Load"

**Opción B - Script automático:**
```bash
./scripts/reload_strata_with_finetuned.sh
```

---

## Requisitos Previos

### Hardware
- ✅ GPU NVIDIA con al menos 8GB VRAM libres
- ✅ RTX 3060 (12GB) o superior recomendado
- ❌ NO funciona bien en CPU (demasiado lento)

### Software
- ✅ Python 3.8+ con entorno virtual activado
- ✅ Chronos-forecasting instalado (`pip install chronos-forecasting`)
- ✅ Datos de SPY descargados (`data/daily/spy_daily.parquet`)

---

## Parámetros de Fine-Tuning

El script usa estos parámetros por defecto:

```python
pipeline.fit(
    train_data,
    num_train_epochs=3,      # Pasadas por los datos
    batch_size=8,            # Ajustar según VRAM disponible
    learning_rate=1e-4,      # Tasa de aprendizaje
    early_stopping_patience=3,  # Para evitar overfitting
)
```

### Si tienes menos VRAM:
Reduce `batch_size` a 4 o 2

### Si quieres más precisión:
Aumenta `num_train_epochs` a 5-10 (pero tardará más)

---

## Troubleshooting

### Error: "CUDA out of memory"
**Solución:** Reduce `batch_size` en el script o cierra otros procesos usando GPU.

```python
batch_size=4  # En vez de 8
```

### Error: "Model not found"
**Solución:** Verifica que la ruta sea correcta:
```bash
ls models/chronos_finetuned/chronos-3-base-spy-finetuned/
```

### Fine-tuning muy lento
**Causa:** Estás en CPU en vez de GPU.

**Solución:** Asegúrate de que `device="cuda"` y no `"cpu"`:
```python
pipeline = Chronos3Pipeline.from_pretrained(
    "amazon/chronos-3-base",
    device_map="cuda"  # NO "cpu"
)
```

### Strata no carga el modelo fine-tunado
**Solución:** Verifica compatibilidad de versiones entre Strata y Chronos.

A veces necesitas convertir el formato:
```python
# Guardar en formato específico de Strata si es necesario
pipeline.save_pretrained("path/para/strata", safe_serialization=False)
```

---

## Evaluación del Modelo Fine-Tunado

Después del fine-tuning, evalúa si mejoró:

```bash
cd /home/qwen/Documents/huntsv2
source .venv/bin/activate

# Comparar zero-shot vs fine-tuned
python evaluate_finetuned_model.py
```

Este script debería mostrarte:
- MAE antes y después del fine-tuning
- Mejora porcentual
- Gráficos de predicciones vs reales

---

## Próximos Pasos Después del Fine-Tuning

1. **Backtest con modelo fine-tunado:**
   ```bash
   python backtest_with_finetuned_chronos.py
   ```

2. **Comparar contra Buy & Hold:**
   - ¿Superó el retorno?
   - ¿Redujo drawdowns?
   - ¿Sharpe ratio mejorado?

3. **Paper trading antes de live:**
   - Simula trades con datos en tiempo real
   - Valida que las señales funcionen como esperas

4. **Iterar y mejorar:**
   - Ajusta hiperparámetros
   - Prueba diferentes períodos de entrenamiento
   - Ensemble con otros modelos

---

## Comandos Útiles

```bash
# Ver uso de GPU en tiempo real
watch -n 1 nvidia-smi

# Matar todos los procesos Python (CUIDADO!)
pkill -9 python

# Ver logs de Strata
tail -f ~/.strata/logs/latest.log

# Limpiar caché de GPU (si hay problemas)
nvidia-smi --gpu-reset  # Requiere permisos root
```

---

## Contacto y Soporte

Si tienes problemas:
1. Revisa los logs en `results/fine_tuning_chronos/`
2. Verifica que la GPU esté libre con `nvidia-smi`
3. Asegúrate de que el entorno virtual esté activado
4. Consulta la documentación de Chronos en HuggingFace

---

**¡Listo para fine-tuning!** 🚀