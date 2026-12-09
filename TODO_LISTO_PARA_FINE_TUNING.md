# ✅ TODO LISTO PARA FINE-TUNING CON GPU

## 📋 Resumen Ejecutivo

He preparado **todo el infrastructure necesario** para que puedas hacer fine-tuning de Chronos-3-base cuando liberes la GPU. 

---

## 🎯 Scripts Creados (5 archivos)

### 1. `scripts/complete_finetuning_workflow.sh` ⭐ RECOMENDADO
**Script principal automatizado que hace TODO:**
```bash
./scripts/complete_finetuning_workflow.sh
```

Qué hace:
- ✅ Verifica si Strata está corriendo y ofrece matarlo
- ✅ Verifica memoria GPU libre (>8GB requeridos)
- ✅ Ejecuta fine-tuning automáticamente
- ✅ Guarda el modelo en `models/chronos_finetuned/`
- ✅ Ofrece recargar Strata con el nuevo modelo
- ✅ Da instrucciones para próximos pasos

**Tiempo estimado:** 5-30 minutos (dependiendo de GPU)

---

### 2. `scripts/unload_strata.sh`
Script interactivo para liberar la GPU:
```bash
./scripts/unload_strata.sh
```
- Detecta proceso de Strata
- Pregunta si quieres matarlo
- Verifica memoria liberada

---

### 3. `scripts/fine_tune_with_gpu.sh`
Ejecuta solo el fine-tuning (asume GPU ya libre):
```bash
./scripts/fine_tune_with_gpu.sh
```

---

### 4. `scripts/reload_strata_with_finetuned.sh`
Recarga Strata con el modelo fine-tunado:
```bash
./scripts/reload_strata_with_finetuned.sh
```

---

### 5. `scripts/README_FINE_TUNING.md`
Documentación completa con:
- Guía paso a paso
- Troubleshooting
- Parámetros de fine-tuning
- Comandos útiles
- Próximos pasos después del fine-tuning

---

## 🚀 Cómo Usar (Opción Recomendada)

### Opción Simple: Un Solo Comando

```bash
cd /home/qwen/Documents/huntsv2
./scripts/complete_finetuning_workflow.sh
```

Este script hará TODO automáticamente:
1. Te preguntará si quieres matar Strata
2. Verificará que haya suficiente VRAM
3. Ejecutará el fine-tuning
4. Guardará el modelo
5. Te ofrecerá recargar Strata

---

## 📊 Qué Esperarse del Fine-Tuning

### Tiempo de Ejecución
| GPU | Tiempo Estimado |
|-----|-----------------|
| RTX 3060 (12GB) | 10-20 minutos |
| RTX 3080/3090 | 5-15 minutos |
| A100/H100 | 3-10 minutos |

### Memoria Requerida
- **Mínimo:** 8GB VRAM libres
- **Recomendado:** 10-12GB VRAM libres
- **Modelo:** Chronos-3-base (473M parámetros)

### Resultado Esperado
El script generará:
```
models/chronos_finetuned/chronos-3-base-spy-finetuned/
├── config.json
├── model.safetensors (~900MB-1GB)
├── tokenizer_config.json
├── training_args.bin
└── otros archivos de configuración
```

---

## 🔍 Verificación Post-Fine-Tuning

Después de ejecutar el workflow, verifica:

### 1. Modelo Guardado
```bash
ls -lh models/chronos_finetuned/chronos-3-base-spy-finetuned/
du -sh models/chronos_finetuned/chronos-3-base-spy-finetuned/
```

### 2. Resultados del Fine-Tuning
```bash
cat results/fine_tuning_chronos/fine_tuning_results.json
```

Deberías ver algo como:
```json
{
  "zero_shot_mae": 731.14,
  "fine_tuned_mae": XXX.XX,
  "improvement_pct": XX.XX,
  "training_time_seconds": XXX
}
```

### 3. Logs del Entrenamiento
```bash
# Si hay logs detallados
ls results/fine_tuning_chronos/
```

---

## 🔄 Workflow Completo Recomendado

### Fase 1: Fine-Tuning (AHORA)
```bash
./scripts/complete_finetuning_workflow.sh
```

### Fase 2: Evaluación (DESPUÉS)
Crear script `evaluate_finetuned_model.py` para comparar:
- Zero-shot vs Fine-tuned
- MAE, RMSE, MAPE
- Gráficos de predicciones vs reales

### Fase 3: Backtest (DESPUÉS)
Usar el modelo fine-tunado en backtests:
```python
from chronos import Chronos3Pipeline

# Cargar modelo fine-tunado
pipeline = Chronos3Pipeline.from_pretrained(
    "models/chronos_finetuned/chronos-3-base-spy-finetuned",
    device_map="cuda"
)

# Hacer predicciones
predictions = pipeline.predict_df(context_data, prediction_length=5)
```

### Fase 4: Paper Trading (ANTES DE LIVE)
Simular trades con datos en tiempo real antes de arriesgar dinero real.

---

## ⚠️ Requisitos Previos Importantes

### Hardware
- ✅ GPU NVIDIA con **al menos 8GB VRAM libres**
- ✅ RTX 3060 (12GB) o superior recomendado
- ❌ NO funciona bien en CPU (demasiado lento)

### Software  
- ✅ Python 3.8+ con entorno virtual activado
- ✅ Chronos-forecasting instalado (`pip install chronos-forecasting`)
- ✅ Datos de SPY descargados (`data/daily/spy_daily.parquet`)
- ✅ ~2GB espacio libre en disco para el modelo

### GPU Libre
Antes de ejecutar, asegúrate de que:
```bash
nvidia-smi
```
Muestre al menos 8000 MB libres.

Si Strata está usando la GPU, el script te preguntará si quieres matarlo.

---

## 🐛 Troubleshooting Rápido

### Error: "CUDA out of memory"
**Solución:** Cierra otros procesos o reduce batch_size en el script.

### Error: "Model not found after training"
**Solución:** Verifica que la ruta sea correcta y que haya espacio en disco.

### Fine-tuning muy lento (>1 hora)
**Causa:** Probablemente estás en CPU en vez de GPU.

**Verificación:**
```python
# En fine_tune_chronos_spy.py, verifica:
device = "cuda"  # NO "cpu"
```

### Strata no carga el modelo después
**Solución:** Puede requerir conversión de formato o versión compatible.

Consulta `scripts/README_FINE_TUNING.md` para más detalles.

---

## 📁 Estructura de Archivos Creada

```
/home/qwen/Documents/huntsv2/
├── scripts/                          # Scripts de automatización (NUEVO)
│   ├── complete_finetuning_workflow.sh    ⭐ Script principal
│   ├── unload_strata.sh                     # Liberar GPU
│   ├── fine_tune_with_gpu.sh               # Solo fine-tuning
│   ├── reload_strata_with_finetuned.sh     # Recargar Strata
│   └── README_FINE_TUNING.md               # Documentación completa
│
├── models/                           # Modelos guardados (se creará)
│   └── chronos_finetuned/
│       └── chronos-3-base-spy-finetuned/   # Modelo fine-tunado
│
├── results/                          # Resultados experimentos
│   ├── fine_tuning_chronos/               # Results del fine-tuning actual
│   └── ...                               # Otros backtests previos
│
├── data/                             # Datos (ya existen)
│   ├── daily/spy_daily.parquet            # Datos diarios SPY
│   └── syncster/                         # Velas horarias + options flow
│
└── fine_tune_chronos_spy.py         # Script Python principal de fine-tuning
```

---

## 🎯 Próximos Pasos Inmediatos

### Cuando estés listo para hacer fine-tuning:

1. **Asegúrate de tener la GPU libre** (o deja que el script lo haga)
2. **Ejecuta:**
   ```bash
   cd /home/qwen/Documents/huntsv2
   ./scripts/complete_finetuning_workflow.sh
   ```
3. **Espera** 10-30 minutos
4. **Verifica** que el modelo se guardó correctamente
5. **Recarga Strata** cuando quieras usar el nuevo modelo

---

## 💡 Consejos Importantes

### DO ✅
- Haz fine-tuning con la GPU dedicada y libre
- Usa los scripts automatizados (menos errores)
- Verifica memoria antes de empezar
- Guarda copias del modelo original por si acaso
- Evalúa mejora antes de usar en trading real

### DON'T ❌  
- No hagas fine-tuning en CPU (inviable temporalmente)
- No compartas GPU con otros procesos pesados
- No esperes que el modelo sea "perfecto" desde la primera iteración
- No uses en live trading sin paper trading previo
- No ignores los errores de memoria VRAM

---

## 📞 Soporte

Si tienes problemas:

1. **Lee la documentación:** `scripts/README_FINE_TUNING.md`
2. **Revisa los logs:** `results/fine_tuning_chronos/`
3. **Verifica GPU:** `nvidia-smi`
4. **Consulta troubleshooting arriba**

---

## ✨ Resumen Final

**Todo está listo para fine-tuning!** 🚀

Solo necesitas:
1. Liberar la GPU (el script puede hacerlo por ti)
2. Ejecutar `./scripts/complete_finetuning_workflow.sh`
3. Esperar 10-30 minutos
4. ¡Disfrutar de tu modelo fine-tunado!

El workflow completo está automatizado y documentado. Los scripts manejan errores, verifican requisitos, y te guían paso a paso.

**¡Buena suerte con el fine-tuning!** 🎯📊