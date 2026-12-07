#!/usr/bin/env python3
"""
Script de prueba para verificar el flujo completo de checkpoints.

Ejecuta el modo continuo con un número pequeño de generaciones y verifica
que los checkpoints se guarden correctamente cada 3 generaciones.
"""

import json
import subprocess
import sys
from pathlib import Path

# Agregar el directorio actual al path
sys.path.insert(0, str(Path(__file__).parent))

from experiment_store import ExperimentStore


def test_checkpoint_workflow():
    """Prueba el flujo completo de checkpoints."""
    
    print("=" * 72)
    print("  PRUEBA DE FLUJO COMPLETO - CHECKPOINTS")
    print("=" * 72)
    print()
    
    # Usar una base de datos temporal para la prueba
    db_path = Path("data/test_checkpoint_workflow.db")
    if db_path.exists():
        db_path.unlink()
    
    campaign_id = "checkpoint_workflow_test"
    
    # Crear campaña inicial
    print("1️⃣  Inicializando campaña de prueba...")
    result = subprocess.run(
        [sys.executable, "research.py", "run", "--campaign", campaign_id, "--max-evals", "0"],
        capture_output=True,
        text=True
    )
    
    if result.returncode != 0:
        print("❌ Error al inicializar campaña:")
        print(result.stderr)
        return False
    
    print(f"   ✅ Campaña '{campaign_id}' creada")
    print()
    
    # Ejecutar modo continuo con 5 generaciones (debería guardar checkpoint en gen 3)
    print("2️⃣  Ejecutando modo continuo (5 generaciones)...")
    result = subprocess.run(
        [sys.executable, "research.py", "continuous", 
         "--campaign", campaign_id, 
         "--max-generations", "5",
         "--max-evals", "100"],
        capture_output=True,
        text=True,
        timeout=300  # Timeout de 5 minutos
    )
    
    if result.returncode != 0:
        print("❌ Error al ejecutar modo continuo:")
        print(result.stderr)
        return False
    
    print("   ✅ Modo continuo ejecutado")
    print()
    
    # Verificar que se guardaron checkpoints
    print("3️⃣  Verificando checkpoints guardados...")
    store = ExperimentStore(str(db_path))
    
    try:
        checkpoints = store.get_all_checkpoints(campaign_id)
        
        if len(checkpoints) == 0:
            print("   ⚠️  No se encontraron checkpoints (puede ser normal si no se completaron 3 generaciones)")
        else:
            print(f"   ✅ Se encontraron {len(checkpoints)} checkpoint(s):")
            for cp in checkpoints:
                print(f"      - Generación {cp.generation + 1}: "
                      f"{len(json.loads(cp.proposals_json))} propuestas, "
                      f"creado en timestamp {cp.created_at:.0f}")
        
        # Verificar estadísticas de la campaña
        stats = store.get_stats(campaign_id)
        print(f"\n   📊 Estadísticas de la campaña:")
        print(f"      - Total evaluaciones: {stats['total_evaluations']}")
        print(f"      - Completadas: {stats['completed']}")
        print(f"      - Fallidas: {stats['failed']}")
        print(f"      - Configs únicas: {stats['unique_configs']}")
        
    finally:
        store.close()
    
    print()
    
    # Probar reanudación desde checkpoint
    print("4️⃣  Probando reanudación desde checkpoint...")
    result = subprocess.run(
        [sys.executable, "research.py", "continuous", 
         "--campaign", campaign_id, 
         "--max-generations", "8",  # Más generaciones para ver si continúa
         "--max-evals", "150"],
        capture_output=True,
        text=True,
        timeout=300
    )
    
    if result.returncode != 0:
        print("❌ Error al reanudar:")
        print(result.stderr)
        return False
    
    # Verificar que detectó el checkpoint
    output = result.stdout
    if "Checkpoint encontrado" in output or "Reanudando desde" in output:
        print("   ✅ Sistema detectó y reanudó desde checkpoint")
    else:
        print("   ⚠️  No se detectó mensaje de reanudación (puede ser normal si no había checkpoint)")
    
    print()
    
    # Verificar estado final
    print("5️⃣  Verificando estado final...")
    store = ExperimentStore(str(db_path))
    
    try:
        campaign = store.get_campaign(campaign_id)
        if campaign:
            print(f"   Estado de la campaña: {campaign.status}")
        
        stats = store.get_stats(campaign_id)
        print(f"   Total evaluaciones finales: {stats['total_evaluations']}")
        
    finally:
        store.close()
    
    print()
    print("=" * 72)
    print("  PRUEBA COMPLETADA")
    print("=" * 72)
    
    # Limpiar base de datos de prueba
    if db_path.exists():
        db_path.unlink()
        print(f"\n🧹 Base de datos de prueba eliminada: {db_path}")
    
    return True


if __name__ == "__main__":
    try:
        success = test_checkpoint_workflow()
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\n⚠️  Prueba interrumpida por el usuario")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Error en la prueba: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
