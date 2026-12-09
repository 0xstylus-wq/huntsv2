#!/bin/bash
# Script completo para fine-tuning con GPU liberada

set -e  # Exit on error

echo "========================================"
echo "FINE-TUNING CHRONOS CON GPU LIBERADA"
echo "========================================"
echo ""

# Paso 1: Verificar que Strata no está corriendo
echo "[1/5] Verificando estado de GPU..."
STRATA_PID=$(pgrep -f "strata.*cuda" | head -1)

if [ ! -z "$STRATA_PID" ]; then
    echo "⚠ Strata aún está corriendo (PID: $STRATA_PID)"
    read -p "¿Deseas matarlo ahora? (s/n): " response
    
    if [[ "$response" =~ ^[Ss]$ ]]; then
        kill $STRATA_PID
        sleep 2
        echo "✓ Strata terminado"
    else
        echo "❌ Error: Debes liberar la GPU primero"
        exit 1
    fi
fi

# Verificar memoria libre
FREE_MEM=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits)
echo "✓ Memoria GPU libre: ${FREE_MEM} MB"

if [ $FREE_MEM -lt 8000 ]; then
    echo "❌ Error: Se necesitan al menos 8GB libres para Chronos-base"
    exit 1
fi

# Paso 2: Activar entorno virtual
echo ""
echo "[2/5] Activando entorno virtual..."
cd /home/qwen/Documents/huntsv2
source .venv/bin/activate
echo "✓ Entorno activado"

# Paso 3: Ejecutar fine-tuning
echo ""
echo "[3/5] Iniciando fine-tuning de Chronos-3-base..."
echo "      Esto puede tomar varios minutos..."
echo ""

python fine_tune_chronos_spy.py

if [ $? -eq 0 ]; then
    echo ""
    echo "✓ Fine-tuning completado exitosamente"
else
    echo ""
    echo "❌ Error durante fine-tuning"
    exit 1
fi

# Paso 4: Verificar modelo guardado
echo ""
echo "[4/5] Verificando modelo guardado..."
MODEL_PATH="models/chronos_finetuned/chronos-3-base-spy-finetuned"

if [ -d "$MODEL_PATH" ]; then
    echo "✓ Modelo encontrado en: $MODEL_PATH"
    ls -lh "$MODEL_PATH" | head -10
else
    echo "⚠ No se encontró el modelo guardado"
fi

# Paso 5: Instrucciones para recargar Strata
echo ""
echo "[5/5] Instructions para recargar Strata:"
echo ""
echo "Para volver a cargar Strata con el modelo fine-tunado:"
echo "1. Abre Strata GUI"
echo "2. Selecciona 'Load Model'"
echo "3. Navega a: $MODEL_PATH"
echo "4. O usa el comando CLI si está disponible"
echo ""
echo "O ejecuta este script para automatizar:"
echo "  ./scripts/reload_strata_with_finetuned.sh"
echo ""

echo "========================================"
echo "PROCESO COMPLETADO"
echo "========================================"