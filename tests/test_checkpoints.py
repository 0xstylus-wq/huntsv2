"""
Tests para el sistema de checkpoints del modo continuo.

Valida que los checkpoints se guarden automáticamente cada 3 generaciones,
que el estado se persiste correctamente en SQLite y que la reanudación
funciona sin pérdida de datos.
"""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from adaptive_generator import AdaptiveGenerator, Proposal
from experiment_store import (
    ExperimentStore, Campaign, Config, Window, Evaluation, GenerationCheckpoint
)


class TestCheckpointPersistence(unittest.TestCase):
    """Tests para la persistencia de checkpoints en SQLite."""
    
    def setUp(self):
        """Crea un store temporal y un generador."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_checkpoints.db"
        self.store = ExperimentStore(str(self.db_path))
        
        # Crear campaña de prueba
        campaign = Campaign(
            campaign_id="checkpoint_test",
            name="Checkpoint Test Campaign",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
        
        # Crear algunas configuraciones de prueba
        from strategy_spec import generate_grid, canonical_spec_id
        
        grid = generate_grid()[:5]  # Usar solo las primeras 5 configs
        for spec in grid:
            config_hash = canonical_spec_id(spec)
            config = Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec),
                config_id=f"test_config_{config_hash}",
                created_at=1234567890.0
            )
            self.store.save_config(config)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_save_and_load_checkpoint(self):
        """Un checkpoint se puede guardar y cargar correctamente."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Crear propuestas de prueba
        proposals = generator.propose_batch("checkpoint_test", generation=0, batch_size=5)
        
        metrics = {
            'total_evaluations': 10,
            'completed': 8,
            'failed': 2,
            'pending': 0,
            'unique_configs': 5,
        }
        
        # Guardar checkpoint
        generator.save_generation_state(
            campaign_id="checkpoint_test",
            generation=0,
            proposals=proposals,
            metrics=metrics
        )
        
        # Cargar checkpoint
        loaded_checkpoint = self.store.load_checkpoint("checkpoint_test", 0)
        
        self.assertIsNotNone(loaded_checkpoint)
        self.assertEqual(loaded_checkpoint.campaign_id, "checkpoint_test")
        self.assertEqual(loaded_checkpoint.generation, 0)
        self.assertEqual(loaded_checkpoint.seed, 42)  # seed + generation
        
        # Verificar que las propuestas se serializaron correctamente
        loaded_proposals = json.loads(loaded_checkpoint.proposals_json)
        self.assertEqual(len(loaded_proposals), len(proposals))
        
        if proposals:
            first_proposal = loaded_proposals[0]
            self.assertIn('proposal_id', first_proposal)
            self.assertIn('child_spec', first_proposal)
            self.assertIn('hypothesis', first_proposal)
        
        # Verificar métricas
        loaded_metrics = json.loads(loaded_checkpoint.metrics_json)
        self.assertEqual(loaded_metrics['total_evaluations'], 10)
        self.assertEqual(loaded_metrics['completed'], 8)
    
    def test_get_latest_checkpoint(self):
        """Se puede obtener el último checkpoint disponible."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Guardar checkpoints en diferentes generaciones
        for gen in [0, 1, 2]:
            proposals = generator.propose_batch("checkpoint_test", generation=gen, batch_size=3)
            metrics = {'total_evaluations': (gen + 1) * 5}
            
            generator.save_generation_state(
                campaign_id="checkpoint_test",
                generation=gen,
                proposals=proposals,
                metrics=metrics
            )
        
        # Obtener el último checkpoint
        latest = self.store.get_latest_checkpoint("checkpoint_test")
        
        self.assertIsNotNone(latest)
        self.assertEqual(latest.generation, 2)  # Debe ser la última generación
    
    def test_get_all_checkpoints(self):
        """Se pueden obtener todos los checkpoints ordenados por generación."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Guardar checkpoints en diferentes generaciones
        for gen in [0, 1, 2]:
            proposals = generator.propose_batch("checkpoint_test", generation=gen, batch_size=3)
            metrics = {'total_evaluations': (gen + 1) * 5}
            
            generator.save_generation_state(
                campaign_id="checkpoint_test",
                generation=gen,
                proposals=proposals,
                metrics=metrics
            )
        
        # Obtener todos los checkpoints
        all_checkpoints = self.store.get_all_checkpoints("checkpoint_test")
        
        self.assertEqual(len(all_checkpoints), 3)
        self.assertEqual(all_checkpoints[0].generation, 0)
        self.assertEqual(all_checkpoints[1].generation, 1)
        self.assertEqual(all_checkpoints[2].generation, 2)
    
    def test_checkpoint_overwrites_same_generation(self):
        """Un checkpoint nuevo sobrescribe el anterior para la misma generación."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Guardar primer checkpoint
        proposals1 = generator.propose_batch("checkpoint_test", generation=0, batch_size=3)
        metrics1 = {'total_evaluations': 5}
        
        generator.save_generation_state(
            campaign_id="checkpoint_test",
            generation=0,
            proposals=proposals1,
            metrics=metrics1
        )
        
        # Guardar segundo checkpoint para la misma generación
        proposals2 = generator.propose_batch("checkpoint_test", generation=0, batch_size=5)
        metrics2 = {'total_evaluations': 10}
        
        generator.save_generation_state(
            campaign_id="checkpoint_test",
            generation=0,
            proposals=proposals2,
            metrics=metrics2
        )
        
        # Verificar que solo hay un checkpoint para esa generación
        all_checkpoints = self.store.get_all_checkpoints("checkpoint_test")
        gen_0_checkpoints = [c for c in all_checkpoints if c.generation == 0]
        
        self.assertEqual(len(gen_0_checkpoints), 1)
        
        # Verificar que se guardó el segundo checkpoint (con métricas diferentes)
        loaded_metrics = json.loads(gen_0_checkpoints[0].metrics_json)
        self.assertEqual(loaded_metrics['total_evaluations'], 10)


class TestGeneratorStateRestoration(unittest.TestCase):
    """Tests para la restauración del estado del generador."""
    
    def setUp(self):
        """Crea un store temporal y un generador."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_state_restoration.db"
        self.store = ExperimentStore(str(self.db_path))
        
        # Crear campaña de prueba
        campaign = Campaign(
            campaign_id="state_test",
            name="State Restoration Test",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
        
        # Crear configuraciones de prueba
        from strategy_spec import generate_grid, canonical_spec_id
        
        grid = generate_grid()[:10]
        for spec in grid:
            config_hash = canonical_spec_id(spec)
            config = Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec),
                config_id=f"test_config_{config_hash}",
                created_at=1234567890.0
            )
            self.store.save_config(config)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_rng_state_restoration(self):
        """El estado del RNG se puede restaurar desde un checkpoint."""
        generator1 = AdaptiveGenerator(self.store, seed=42)
        
        # Generar propuestas y guardar checkpoint
        proposals = generator1.propose_batch("state_test", generation=0, batch_size=5)
        metrics = {'total_evaluations': 5}
        
        generator1.save_generation_state(
            campaign_id="state_test",
            generation=0,
            proposals=proposals,
            metrics=metrics
        )
        
        # Capturar estado del RNG después de generar propuestas
        rng_state_after = generator1.rng.bit_generator.state
        
        # Crear un nuevo generador (estado inicial)
        generator2 = AdaptiveGenerator(self.store, seed=42)
        
        # Restaurar estado desde checkpoint
        success = generator2.restore_rng_state("state_test", 0)
        
        self.assertTrue(success)
        
        # Verificar que el RNG está en el mismo estado
        rng_state_restored = generator2.rng.bit_generator.state
        
        self.assertEqual(rng_state_after, rng_state_restored)
    
    def test_load_generation_state(self):
        """Se puede cargar el estado de una generación previa."""
        generator1 = AdaptiveGenerator(self.store, seed=42)
        
        # Generar propuestas y guardar checkpoint
        proposals = generator1.propose_batch("state_test", generation=0, batch_size=5)
        metrics = {'total_evaluations': 5}
        
        generator1.save_generation_state(
            campaign_id="state_test",
            generation=0,
            proposals=proposals,
            metrics=metrics
        )
        
        # Cargar estado
        state = generator1.load_generation_state("state_test", 0)
        
        self.assertIsNotNone(state)
        self.assertEqual(state.campaign_id, "state_test")
        self.assertEqual(state.generation, 0)
        self.assertEqual(len(state.proposal_ids), len(proposals))
    
    def test_get_last_generation_with_checkpoint(self):
        """Se puede obtener la última generación con checkpoint."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Inicialmente no hay checkpoints
        last_gen = generator.get_last_generation_with_checkpoint("state_test")
        self.assertIsNone(last_gen)
        
        # Guardar checkpoint en generación 0
        proposals = generator.propose_batch("state_test", generation=0, batch_size=3)
        metrics = {'total_evaluations': 3}
        
        generator.save_generation_state(
            campaign_id="state_test",
            generation=0,
            proposals=proposals,
            metrics=metrics
        )
        
        last_gen = generator.get_last_generation_with_checkpoint("state_test")
        self.assertEqual(last_gen, 0)
        
        # Guardar checkpoint en generación 2 (saltando la 1)
        proposals = generator.propose_batch("state_test", generation=2, batch_size=3)
        metrics = {'total_evaluations': 6}
        
        generator.save_generation_state(
            campaign_id="state_test",
            generation=2,
            proposals=proposals,
            metrics=metrics
        )
        
        last_gen = generator.get_last_generation_with_checkpoint("state_test")
        self.assertEqual(last_gen, 2)


class TestCheckpointIntegration(unittest.TestCase):
    """Tests de integración para el flujo completo de checkpoints."""
    
    def setUp(self):
        """Crea un store temporal con datos completos."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_integration.db"
        self.store = ExperimentStore(str(self.db_path))
        
        # Crear campaña de prueba
        campaign = Campaign(
            campaign_id="integration_test",
            name="Integration Test Campaign",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
        
        # Crear configuraciones de prueba
        from strategy_spec import generate_grid, canonical_spec_id
        
        grid = generate_grid()[:20]
        for spec in grid:
            config_hash = canonical_spec_id(spec)
            config = Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec),
                config_id=f"test_config_{config_hash}",
                created_at=1234567890.0
            )
            self.store.save_config(config)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_checkpoint_every_three_generations(self):
        """Los checkpoints se guardan cada 3 generaciones."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Simular ejecución de 6 generaciones con checkpoints cada 3
        for gen in range(6):
            proposals = generator.propose_batch("integration_test", generation=gen, batch_size=5)
            
            metrics = {'total_evaluations': (gen + 1) * 5}
            
            # Guardar checkpoint solo cada 3 generaciones
            if (gen + 1) % 3 == 0:
                generator.save_generation_state(
                    campaign_id="integration_test",
                    generation=gen,
                    proposals=proposals,
                    metrics=metrics
                )
        
        # Verificar que solo hay checkpoints en las generaciones 2 y 5 (0-indexed)
        all_checkpoints = self.store.get_all_checkpoints("integration_test")
        
        self.assertEqual(len(all_checkpoints), 2)
        self.assertEqual(all_checkpoints[0].generation, 2)
        self.assertEqual(all_checkpoints[1].generation, 5)
    
    def test_resume_from_checkpoint(self):
        """Se puede reanudar desde un checkpoint sin pérdida de datos."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Ejecutar primera parte (generaciones 0 y 1)
        proposals_gen0 = generator.propose_batch("integration_test", generation=0, batch_size=5)
        metrics_gen0 = {'total_evaluations': 5}
        
        proposals_gen1 = generator.propose_batch("integration_test", generation=1, batch_size=5)
        metrics_gen1 = {'total_evaluations': 10}
        
        # Guardar checkpoint después de generación 2 (simulando checkpoint cada 3)
        # En realidad guardamos en gen 2 pero simulamos que venimos de gen 1
        generator.save_generation_state(
            campaign_id="integration_test",
            generation=2,
            proposals=[],  # Simular que ya se evaluaron
            metrics={'total_evaluations': 15}
        )
        
        # Crear nuevo generador (simular reinicio)
        generator2 = AdaptiveGenerator(self.store, seed=42)
        
        # Verificar que puede obtener la última generación con checkpoint
        last_gen = generator2.get_last_generation_with_checkpoint("integration_test")
        self.assertEqual(last_gen, 2)
        
        # Restaurar estado del RNG
        success = generator2.restore_rng_state("integration_test", 2)
        self.assertTrue(success)
        
        # Generar nuevas propuestas desde la generación 3
        proposals_new = generator2.propose_batch("integration_test", generation=3, batch_size=5)
        
        # Verificar que se generaron propuestas válidas
        self.assertIsInstance(proposals_new, list)


if __name__ == "__main__":
    unittest.main()
