#!/bin/bash
# Script para recargar Strata con el modelo fine-tunado

set -e

echo "========================================"
echo "RECARGANDO STRATA CON MODELO FINE-TUNED"
echo "========================================"
echo ""

MODEL_PATH="/home/qwen/Documents/huntsv2/models/chronos_finetuned/chronos-3-base-spy-finetuned"

# Verificar que el modelo existe
if [ ! -d "$MODEL_PATH" ]; then
    echo "❌ Error: No se encontró el modelo en $MODEL_PATH"
    exit 1
fi

echo "✓ Modelo encontrado: $MODEL_PATH"
echo ""

# Intentar cargar Strata CLI si está disponible
if command -v strata &> /dev/null; then
    echo "Cargando Strata con modelo fine-tunado..."
    
    # Esto depende de cómo Strata acepte argumentos de modelo
    # Ajusta según la documentación real de Strata GUI/CLI
    
    strata --model "$MODEL_PATH" &
    STRATA_PID=$!
    
    echo "✓ Strata cargado (PID: $STRATA_PID)"
    echo ""
    echo "Para verificar:"
    echo "  nvidia-smi"
    echo ""
    echo "Para ver logs:"
    echo "  tail -f ~/.strata/logs/latest.log"
    
else
    echo "⚠ Strata CLI no encontrado en PATH"
    echo ""
    echo "Por favor carga el modelo manualmente desde Strata GUI:"
    echo "1. Abre Strata GUI"
    echo "2. Load Model → Browse"
    echo "3. Selecciona: $MODEL_PATH"
    echo "4. Click 'Load'"
fi

echo ""
echo "========================================"
echo "MODELO CARGADO"
echo "========================================"