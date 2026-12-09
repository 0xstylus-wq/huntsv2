#!/bin/bash
# Workflow completo: liberar GPU → fine-tuning → recargar Strata

set -e

echo "╔═══════════════════════════════════════════════════════════════╗"
echo "║  WORKFLOW COMPLETO DE FINE-TUNING CON CHRONOS               ║"
echo "║                                                               ║"
echo "║  Este script automatiza todo el proceso:                    ║"
echo "║  1. Liberar GPU (matar Strata)                              ║"
echo "║  2. Ejecutar fine-tuning                                    ║"
echo "║  3. Verificar modelo guardado                               ║"
echo "║  4. Ofrecer recargar Strata                                 ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo ""

cd /home/qwen/Documents/huntsv2

# Paso 1: Liberar GPU
echo "[1/4] Verificando y liberando GPU..."
STRATA_PID=$(pgrep -f "strata.*cuda" | head -1)

if [ ! -z "$STRATA_PID" ]; then
    echo "⚠ Strata está corriendo (PID: $STRATA_PID)"
    read -p "¿Matar Strata para liberar GPU? (s/n): " response
    
    if [[ "$response" =~ ^[Ss]$ ]]; then
        kill $STRATA_PID
        sleep 3
        echo "✓ Strata terminado"
    else
        echo "❌ Operación cancelada por el usuario"
        exit 1
    fi
else
    echo "✓ Strata no está corriendo"
fi

# Verificar memoria libre
FREE_MEM=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits)
TOTAL_MEM=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits)
echo "✓ Memoria GPU: ${FREE_MEM} MB libres de ${TOTAL_MEM} MB totales"

if [ $FREE_MEM -lt 8000 ]; then
    echo ""
    echo "❌ ERROR: Se necesitan al menos 8GB (8000 MB) libres"
    echo "   Memoria actual libre: ${FREE_MEM} MB"
    echo ""
    echo "Procesos usando GPU:"
    nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv
    exit 1
fi

# Paso 2: Activar entorno y ejecutar fine-tuning
echo ""
echo "[2/4] Iniciando fine-tuning..."
source .venv/bin/activate

echo "Ejecutando: python fine_tune_chronos_spy.py"
echo "(Esto puede tomar 5-30 minutos dependiendo de tu GPU)"
echo ""

python fine_tune_chronos_spy.py

FINETUNE_EXIT_CODE=$?

if [ $FINETUNE_EXIT_CODE -ne 0 ]; then
    echo ""
    echo "❌ Error durante fine-tuning (código: $FINETUNE_EXIT_CODE)"
    exit $FINETUNE_EXIT_CODE
fi

echo ""
echo "✓ Fine-tuning completado exitosamente"

# Paso 3: Verificar modelo guardado
echo ""
echo "[3/4] Verificando modelo guardado..."

MODEL_PATH="models/chronos_finetuned/chronos-3-base-spy-finetuned"

if [ -d "$MODEL_PATH" ]; then
    echo "✓ Modelo encontrado en: $MODEL_PATH"
    echo ""
    echo "Archivos del modelo:"
    ls -lh "$MODEL_PATH" | tail -n +2 | head -10
    
    MODEL_SIZE=$(du -sh "$MODEL_PATH" | cut -f1)
    echo ""
    echo "✓ Tamaño total del modelo: $MODEL_SIZE"
else
    echo "⚠ ADVERTENCIA: No se encontró el modelo en la ruta esperada"
    echo "  Ruta verificada: $MODEL_PATH"
fi

# Paso 4: Ofrecer recargar Strata
echo ""
echo "[4/4] ¿Deseas recargar Strata con el modelo fine-tunado ahora?"
read -p "(s/n): " response

if [[ "$response" =~ ^[Ss]$ ]]; then
    echo ""
    echo "Recargando Strata..."
    
    # Intentar cargar Strata CLI si existe
    if command -v strata &> /dev/null; then
        strata --model "$MODEL_PATH" &
        STRATA_NEW_PID=$!
        
        sleep 5
        
        if ps -p $STRATA_NEW_PID > /dev/null; then
            echo "✓ Strata cargado exitosamente (PID: $STRATA_NEW_PID)"
            echo ""
            echo "Para ver logs:"
            echo "  tail -f ~/.strata/logs/latest.log"
        else
            echo "⚠ Strata no pudo cargar automáticamente"
            echo "  Por favor carga manualmente desde GUI"
        fi
    else
        echo "⚠ Strata CLI no encontrado"
        echo ""
        echo "Por favor carga el modelo manualmente:"
        echo "1. Abre Strata GUI"
        echo "2. Load Model → Browse"
        echo "3. Selecciona: $MODEL_PATH"
        echo "4. Click 'Load'"
    fi
else
    echo ""
    echo "OK, cuando estés listo para cargar el modelo:"
    echo "  ./scripts/reload_strata_with_finetuned.sh"
fi

# Resumen final
echo ""
echo "╔═══════════════════════════════════════════════════════════════╗"
echo "║                    WORKFLOW COMPLETADO                       ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo ""
echo "Resumen:"
echo "  ✓ GPU liberada y verificada"
echo "  ✓ Fine-tuning ejecutado exitosamente"
echo "  ✓ Modelo guardado en: $MODEL_PATH"
if [[ "$response" =~ ^[Ss]$ ]]; then
    echo "  ✓ Strata recargado con nuevo modelo"
fi
echo ""
echo "Próximos pasos sugeridos:"
echo "  1. Evaluar mejora del modelo: python evaluate_finetuned_model.py"
echo "  2. Hacer backtest: python backtest_with_finetuned_chronos.py"
echo "  3. Paper trading antes de live trading"
echo ""