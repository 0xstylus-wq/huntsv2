#!/bin/bash
# Script para descargar Strata de la GPU y liberar VRAM

echo "========================================"
echo "DESCARGANDO STRATA DE LA GPU"
echo "========================================"
echo ""

# Verificar proceso actual
STRATA_PID=$(pgrep -f "strata.*cuda" | head -1)

if [ -z "$STRATA_PID" ]; then
    echo "⚠ No se encontró proceso de Strata corriendo"
else
    echo "Proceso encontrado: PID $STRATA_PID"
    read -p "¿Matar el proceso? (s/n): " response
    
    if [[ "$response" =~ ^[Ss]$ ]]; then
        kill $STRATA_PID
        echo "✓ Proceso terminado"
        
        # Esperar a que se libere memoria
        sleep 2
        
        # Verificar memoria liberada
        FREE_MEM=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits)
        echo "✓ Memoria GPU libre: ${FREE_MEM} MB"
    else
        echo "Operación cancelada"
        exit 1
    fi
fi

echo ""
echo "========================================"
echo "GPU LIBERADA PARA FINE-TUNING"
echo "========================================"
echo ""
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv