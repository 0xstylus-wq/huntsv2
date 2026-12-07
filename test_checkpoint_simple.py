#!/usr/bin/env python3
"""
Prueba simple del sistema de checkpoints sin ejecutar el CLI completo.

Verifica que los checkpoints se guarden y carguen correctamente,
y que la reanudación funcione como se espera.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from adaptive_generator import AdaptiveGenerator
from experiment_store import ExperimentStore, Campaign


def test_checkpoint_system():
    """Prueba el sistema de checkpoints."""
    
    print("=" * 72)
    print("  PRUEBA SIMPLE DEL SISTEMA DE CHECKPOINTS")
    print("=" * 72)
    print()
    
    # Usar base de datos temporal
    db_path = Path("data/test_checkpoint_simple.db")
    if db_path.exists():
        db_path.unlink()
    
    store = ExperimentStore(str(db_path))
    campaign_id = "simple_test"
    
    try:
        # Crear campaña
        print("1️⃣  Creando campaña de prueba...")
        campaign = Campaign(
            campaign_id=campaign_id,
            name="Simple Checkpoint Test",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        store.create_campaign(campaign)
        print(f"   ✅ Campaña '{campaign_id}' creada")
        print()
        
        # Crear generador
        print("2️⃣  Inicializando generador adaptativo...")
        generator = AdaptiveGenerator(store, seed=42)
        print(f"   ✅ Generador inicializado con semilla {generator.seed}")
        print()
        
        # Simular ejecución de generaciones con checkpoints cada 3
        print("3️⃣  Simulando ejecución de 6 generaciones...")
        
        for gen in range(6):
            print(f"\n   Generación {gen + 1}:")
            
            # Generar propuestas
            proposals = generator.propose_batch(campaign_id, generation=gen, batch_size=5)
            print(f"      - Propuestas generadas: {len(proposals)}")
            
            # Simular métricas
            metrics = {
                'total_evaluations': (gen + 1) * 5,
                'completed': (gen + 1) * 4,
                'failed': gen,
                'pending': 0,
                'unique_configs': min((gen + 1) * 3, 20),
            }
            
            # Guardar checkpoint cada 3 generaciones
            if (gen + 1) % 3 == 0:
                print(f"      💾 Guardando checkpoint...")
                generator.save_generation_state(
                    campaign_id=campaign_id,
                    generation=gen,
                    proposals=proposals,
                    metrics=metrics
                )
                print(f"      ✅ Checkpoint guardado (generación {gen + 1})")
            else:
                print(f"      ⏭️  Sin checkpoint (cada 3 generaciones)")
        
        print()
        
        # Verificar checkpoints guardados
        print("4️⃣  Verificando checkpoints guardados...")
        all_checkpoints = store.get_all_checkpoints(campaign_id)
        
        print(f"   Total de checkpoints: {len(all_checkpoints)}")
        
        expected_gens = [2, 5]  # Generaciones 3 y 6 (0-indexed: 2 y 5)
        actual_gens = [cp.generation for cp in all_checkpoints]
        
        print(f"   Generaciones con checkpoint: {actual_gens}")
        print(f"   Esperado: {expected_gens}")
        
        if actual_gens == expected_gens:
            print("   ✅ Checkpoints guardados en las generaciones correctas")
        else:
            print("   ❌ Los checkpoints no están en las generaciones esperadas")
            return False
        
        print()
        
        # Verificar contenido de un checkpoint
        print("5️⃣  Verificando contenido del checkpoint...")
        
        if all_checkpoints:
            cp = all_checkpoints[0]
            
            proposals_data = json.loads(cp.proposals_json)
            metrics_data = json.loads(cp.metrics_json)
            rng_state = json.loads(cp.rng_state_json)
            
            print(f"   Checkpoint de generación {cp.generation + 1}:")
            print(f"      - Semilla: {cp.seed}")
            print(f"      - Propuestas: {len(proposals_data)}")
            print(f"      - Métricas guardadas: {list(metrics_data.keys())}")
            print(f"      - Estado RNG serializado: {'Sí' if rng_state else 'No'}")
            
            if proposals_data and len(proposals_data) > 0:
                first_prop = proposals_data[0]
                required_fields = ['proposal_id', 'child_spec', 'hypothesis']
                has_all_fields = all(field in first_prop for field in required_fields)
                
                if has_all_fields:
                    print(f"      ✅ Propuestas tienen todos los campos requeridos")
                else:
                    missing = [f for f in required_fields if f not in first_prop]
                    print(f"      ❌ Faltan campos en propuestas: {missing}")
                    return False
        
        print()
        
        # Probar restauración de estado
        print("6️⃣  Probando restauración de estado del RNG...")
        
        if all_checkpoints:
            # Crear nuevo generador (simular reinicio)
            generator2 = AdaptiveGenerator(store, seed=42)
            
            # Capturar estado inicial del RNG
            initial_rng_state = generator2.rng.bit_generator.state
            
            # Restaurar desde checkpoint
            last_gen = all_checkpoints[-1].generation
            success = generator2.restore_rng_state(campaign_id, last_gen)
            
            if success:
                print(f"   ✅ Estado del RNG restaurado desde generación {last_gen + 1}")
                
                # Verificar que el estado cambió
                restored_rng_state = generator2.rng.bit_generator.state
                
                if initial_rng_state != restored_rng_state:
                    print(f"   ✅ El estado del RNG fue modificado correctamente")
                else:
                    print(f"   ⚠️  El estado del RNG no cambió (puede ser normal)")
            else:
                print(f"   ❌ No se pudo restaurar el estado del RNG")
                return False
        
        print()
        
        # Probar carga de estado de generación
        print("7️⃣  Probando carga de estado de generación...")
        
        if all_checkpoints:
            test_gen = all_checkpoints[0].generation
            state = generator.load_generation_state(campaign_id, test_gen)
            
            if state is not None:
                print(f"   ✅ Estado cargado para generación {test_gen + 1}")
                print(f"      - Campaign ID: {state.campaign_id}")
                print(f"      - Generación: {state.generation}")
                print(f"      - Propuestas: {len(state.proposal_ids)}")
                print(f"      - Padres seleccionados: {len(state.selected_parents)}")
            else:
                print(f"   ❌ No se pudo cargar el estado de la generación")
                return False
        
        print()
        
        # Verificar última generación con checkpoint
        print("8️⃣  Obteniendo última generación con checkpoint...")
        
        last_gen = generator.get_last_generation_with_checkpoint(campaign_id)
        
        if last_gen is not None:
            print(f"   ✅ Última generación con checkpoint: {last_gen + 1}")
            
            if last_gen == expected_gens[-1]:
                print(f"   ✅ Coincide con la última generación esperada")
            else:
                print(f"   ❌ No coincide (esperado: {expected_gens[-1] + 1})")
                return False
        else:
            print(f"   ❌ No se encontró ninguna generación con checkpoint")
            return False
        
        print()
        print("=" * 72)
        print("  ✅ TODAS LAS PRUEBAS PASARON")
        print("=" * 72)
        
        return True
        
    except Exception as e:
        print(f"\n❌ Error durante la prueba: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    finally:
        store.close()
        
        # Limpiar base de datos
        if db_path.exists():
            db_path.unlink()
            print(f"\n🧹 Base de datos temporal eliminada")


if __name__ == "__main__":
    try:
        success = test_checkpoint_system()
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\n⚠️  Prueba interrumpida por el usuario")
        sys.exit(1)
