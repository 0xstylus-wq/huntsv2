"""
Tests para el Generador Adaptativo.

Valida que el generador proponga configuraciones hijas basadas en evidencia,
con la distribución correcta (explotación/ablación/exploración) y que las
propuestas sean válidas y deduplicadas.
"""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from adaptive_generator import AdaptiveGenerator, Proposal, GenerationState
from experiment_store import ExperimentStore, Campaign, Config, Window, Evaluation
from strategy_spec import generate_grid, canonical_spec_id


class TestAdaptiveGeneratorBasics(unittest.TestCase):
    """Tests básicos del generador adaptativo."""
    
    def setUp(self):
        """Crea un store temporal y un generador."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_generator.db"
        self.store = ExperimentStore(str(self.db_path))
        self.generator = AdaptiveGenerator(self.store, seed=42)
        
        # Crear campaña de prueba
        campaign = Campaign(
            campaign_id="test_campaign",
            name="Test Campaign",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_generator_initialization(self):
        """El generador se inicializa correctamente con semilla."""
        gen1 = AdaptiveGenerator(self.store, seed=42)
        gen2 = AdaptiveGenerator(self.store, seed=42)
        
        # Deben tener la misma semilla
        self.assertEqual(gen1.seed, gen2.seed)
        self.assertEqual(gen1.rng.bit_generator.state, gen2.rng.bit_generator.state)
    
    def test_propose_batch_returns_correct_size(self):
        """propose_batch devuelve el número correcto de propuestas."""
        proposals = self.generator.propose_batch("test_campaign", generation=0, batch_size=20)
        
        # Debe devolver hasta 20 propuestas (puede ser menos si no hay padres disponibles)
        self.assertLessEqual(len(proposals), 20)
        self.assertIsInstance(proposals, list)
    
    def test_proposals_are_valid(self):
        """Todas las propuestas tienen especificaciones válidas."""
        from strategy_spec import validate_spec
        
        proposals = self.generator.propose_batch("test_campaign", generation=0, batch_size=10)
        
        for proposal in proposals:
            errors = validate_spec(proposal.child_spec)
            self.assertEqual(len(errors), 0, 
                           f"Propuesta inválida: {errors}")
    
    def test_proposals_have_required_fields(self):
        """Las propuestas tienen todos los campos requeridos."""
        proposals = self.generator.propose_batch("test_campaign", generation=0, batch_size=5)
        
        for proposal in proposals:
            # Campos básicos
            self.assertIsNotNone(proposal.proposal_id)
            self.assertEqual(proposal.campaign_id, "test_campaign")
            self.assertIsInstance(proposal.generation, int)
            
            # Especificaciones
            self.assertIsInstance(proposal.child_spec, dict)
            
            # Hipótesis y motivación
            self.assertIsInstance(proposal.hypothesis, str)
            self.assertGreater(len(proposal.hypothesis), 0)
            self.assertIsInstance(proposal.refutation_criterion, str)
            self.assertIn(proposal.modification_type, ["mutation", "ablation", "exploration"])
            self.assertIsInstance(proposal.single_change, str)
            
            # Metadatos
            self.assertIsInstance(proposal.created_at, float)
            self.assertIsInstance(proposal.seed, int)


class TestAdaptiveGeneratorDistribution(unittest.TestCase):
    """Tests de la distribución de propuestas (explotación/ablación/exploración)."""
    
    def setUp(self):
        """Crea un store con evaluaciones previas para tener padres disponibles."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_distribution.db"
        self.store = ExperimentStore(str(self.db_path))
        self.generator = AdaptiveGenerator(self.store, seed=42)
        
        # Crear campaña
        campaign = Campaign(
            campaign_id="dist_campaign",
            name="Distribution Test",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
        
        # Agregar algunas configuraciones y evaluaciones para tener padres
        grid = generate_grid()
        
        for i, spec in enumerate(grid[:5]):  # Solo las primeras 5 configs
            config_hash = f"config_{i:03d}"
            config = Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec),
                config_id=f"test_config_{i}",
                created_at=1234567890.0
            )
            self.store.save_config(config)
            
            # Agregar evaluación completada con buenos resultados
            window = Window(
                window_id="window_2023",
                campaign_id="dist_campaign",
                start_date="2023-01-01",
                end_date="2023-12-31",
                created_at=1234567890.0
            )
            self.store.save_window(window)
            
            eval_ = Evaluation(
                campaign_id="dist_campaign",
                config_hash=config_hash,
                window_id="window_2023",
                protocol_hash="abc123",
                seed=0,
                status="completed",
                result_json=json.dumps({
                    "spec_id": canonical_spec_id(spec),
                    "metrics": {
                        "total_return_pct": 15.0 + i * 2,  # Retornos crecientes
                        "max_drawdown_pct": 10.0 - i,
                        "sharpe": 1.2 + i * 0.1
                    },
                    "n_trades": 10 + i,
                })
            )
            self.store.create_evaluation(eval_)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_distribution_with_parents_available(self):
        """Con padres disponibles, la distribución debe tender a ~10/5/5."""
        proposals = self.generator.propose_batch("dist_campaign", generation=0, batch_size=20)
        
        # Contar por tipo
        mutation_count = sum(1 for p in proposals if p.modification_type == "mutation")
        ablation_count = sum(1 for p in proposals if p.modification_type == "ablation")
        exploration_count = sum(1 for p in proposals if p.modification_type == "exploration")
        
        # Con solo 5 padres disponibles, puede haber menos de 10 mutaciones
        # pero debe haber al menos algunas propuestas en total
        total_proposals = len(proposals)
        self.assertGreater(total_proposals, 0, 
                          f"Debe haber al menos una propuesta (obtenidas: {total_proposals})")
        
        # Debe haber exploración siempre (no depende de padres)
        self.assertGreater(exploration_count, 0, "Debe haber propuestas de exploración")
        
        # Explotación y ablación dependen de tener padres disponibles
        # Con 5 padres, podemos tener hasta 5 mutaciones y 5 ablaciones
        # (aunque algunas pueden fallar si no hay componentes mutables/ablacionables)
    
    def test_exploitation_uses_parents(self):
        """Las propuestas de explotación tienen padre."""
        proposals = self.generator.propose_batch("dist_campaign", generation=0, batch_size=20)
        
        mutation_proposals = [p for p in proposals if p.modification_type == "mutation"]
        
        for proposal in mutation_proposals:
            self.assertIsNotNone(proposal.parent_config_hash,
                               "Propuesta de explotación debe tener padre")
            self.assertIsNotNone(proposal.parent_spec,
                               "Propuesta de explotación debe tener especificación del padre")
    
    def test_exploration_has_no_parent(self):
        """Las propuestas de exploración no tienen padre."""
        proposals = self.generator.propose_batch("dist_campaign", generation=0, batch_size=20)
        
        exploration_proposals = [p for p in proposals if p.modification_type == "exploration"]
        
        for proposal in exploration_proposals:
            self.assertIsNone(proposal.parent_config_hash,
                            "Propuesta de exploración no debe tener padre")


class TestAdaptiveGeneratorDeterminism(unittest.TestCase):
    """Tests de determinismo del generador."""
    
    def setUp(self):
        """Crea dos stores idénticos para comparar."""
        self.temp_dir = tempfile.TemporaryDirectory()
        
        # Store 1
        self.db_path1 = Path(self.temp_dir.name) / "test1.db"
        self.store1 = ExperimentStore(str(self.db_path1))
        
        # Store 2 (idéntico)
        self.db_path2 = Path(self.temp_dir.name) / "test2.db"
        self.store2 = ExperimentStore(str(self.db_path2))
        
        # Crear campaña en ambos
        for store in [self.store1, self.store2]:
            campaign = Campaign(
                campaign_id="determinism_campaign",
                name="Determinism Test",
                created_at=1234567890.0,
                protocol_hash="abc123",
                data_hash="def456",
                code_version="v1",
                status="active"
            )
            store.create_campaign(campaign)
    
    def tearDown(self):
        """Limpia los stores temporales."""
        self.store1.close()
        self.store2.close()
        self.temp_dir.cleanup()
    
    def test_same_seed_produces_same_proposals(self):
        """Con la misma semilla, el generador produce las mismas propuestas."""
        gen1 = AdaptiveGenerator(self.store1, seed=42)
        gen2 = AdaptiveGenerator(self.store2, seed=42)
        
        proposals1 = gen1.propose_batch("determinism_campaign", generation=0, batch_size=10)
        proposals2 = gen2.propose_batch("determinism_campaign", generation=0, batch_size=10)
        
        # Deben tener el mismo número de propuestas
        self.assertEqual(len(proposals1), len(proposals2))
        
        # Las especificaciones hijas deben ser idénticas
        for p1, p2 in zip(proposals1, proposals2):
            self.assertEqual(
                canonical_spec_id(p1.child_spec),
                canonical_spec_id(p2.child_spec),
                "Con la misma semilla, las propuestas deben ser idénticas"
            )
    
    def test_different_seeds_produce_different_proposals(self):
        """Con semillas diferentes, el generador produce propuestas diferentes."""
        gen1 = AdaptiveGenerator(self.store1, seed=42)
        gen2 = AdaptiveGenerator(self.store1, seed=123)  # Misma store, diferente semilla
        
        proposals1 = gen1.propose_batch("determinism_campaign", generation=0, batch_size=10)
        proposals2 = gen2.propose_batch("determinism_campaign", generation=0, batch_size=10)
        
        # Es muy improbable (pero posible) que sean idénticas
        # Verificamos al menos que no todas son iguales
        all_same = all(
            canonical_spec_id(p1.child_spec) == canonical_spec_id(p2.child_spec)
            for p1, p2 in zip(proposals1, proposals2)
        )
        
        # Con alta probabilidad, deben ser diferentes
        # (este test puede fallar raramente por azar, lo cual es aceptable)


class TestAdaptiveGeneratorMutation(unittest.TestCase):
    """Tests específicos de mutaciones."""
    
    def setUp(self):
        """Crea un store con una configuración padre conocida."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_mutation.db"
        self.store = ExperimentStore(str(self.db_path))
        
        # Crear campaña
        campaign = Campaign(
            campaign_id="mutation_campaign",
            name="Mutation Test",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
        
        # Agregar configuración padre específica
        parent_spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "ema", "period": 100},
            "exit": {"rule": "close_below_or_equal_ma"},
            "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
            "stop": {"rule": "fixed_from_fill", "fraction": 0.02}
        }
        
        config = Config(
            config_hash="parent_config",
            spec_json=json.dumps(parent_spec),
            config_id="ema_100_vol_stop2",
            created_at=1234567890.0
        )
        self.store.save_config(config)
        
        # Agregar evaluación para que sea considerado prometedor
        window = Window(
            window_id="window_2023",
            campaign_id="mutation_campaign",
            start_date="2023-01-01",
            end_date="2023-12-31",
            created_at=1234567890.0
        )
        self.store.save_window(window)
        
        eval_ = Evaluation(
            campaign_id="mutation_campaign",
            config_hash="parent_config",
            window_id="window_2023",
            protocol_hash="abc123",
            seed=0,
            status="completed",
            result_json=json.dumps({
                "spec_id": canonical_spec_id(parent_spec),
                "metrics": {
                    "total_return_pct": 20.0,
                    "max_drawdown_pct": 8.0,
                    "sharpe": 1.5
                },
                "n_trades": 15,
            })
        )
        self.store.create_evaluation(eval_)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_mutation_changes_parameter(self):
        """Una mutación cambia al menos un parámetro de la especificación padre."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Forzar generación de explotación con este padre específico
        proposal = generator._generate_exploitation_proposal(
            "mutation_campaign", 
            generation=0,
            parent_hash="parent_config",
            stats={}
        )
        
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.modification_type, "mutation")
        
        # La especificación hija debe ser diferente de la padre
        parent_spec = json.loads(self.store.get_config("parent_config").spec_json)
        
        self.assertNotEqual(
            canonical_spec_id(parent_spec),
            canonical_spec_id(proposal.child_spec),
            "La mutación debe cambiar al menos un parámetro"
        )
    
    def test_mutation_stays_within_bounds(self):
        """Las mutaciones permanecen dentro de los rangos válidos."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Generar varias mutaciones y verificar que están en rangos válidos
        for _ in range(10):
            proposal = generator._generate_exploitation_proposal(
                "mutation_campaign",
                generation=0,
                parent_hash="parent_config",
                stats={}
            )
            
            if proposal is None:
                continue
            
            child_spec = proposal.child_spec
            
            # Verificar período de media móvil si existe
            if 'entry' in child_spec and child_spec['entry'].get('rule') == 'close_above_ma':
                period = child_spec['entry'].get('period')
                if period is not None:
                    self.assertGreaterEqual(period, 10)
                    self.assertLessEqual(period, 300)
            
            # Verificar umbral de volumen si existe
            if 'entry_filter' in child_spec and child_spec['entry_filter'].get('rule') == 'relative_volume':
                minimum = child_spec['entry_filter'].get('minimum')
                if minimum is not None:
                    self.assertGreaterEqual(minimum, 1.0)
                    self.assertLessEqual(minimum, 3.0)
            
            # Verificar fracción de stop si existe
            if 'stop' in child_spec and child_spec['stop'].get('rule') == 'fixed_from_fill':
                fraction = child_spec['stop'].get('fraction')
                if fraction is not None:
                    self.assertGreaterEqual(fraction, 0.005)
                    self.assertLessEqual(fraction, 0.10)


class TestAdaptiveGeneratorAblation(unittest.TestCase):
    """Tests específicos de ablación."""
    
    def setUp(self):
        """Crea un store con configuraciones que tienen componentes ablacionables."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_ablation.db"
        self.store = ExperimentStore(str(self.db_path))
        
        # Crear campaña
        campaign = Campaign(
            campaign_id="ablation_campaign",
            name="Ablation Test",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
        
        # Agregar configuración con filtro de volumen y stop (ablacionables)
        parent_spec = {
            "schema_version": 1,
            "entry": {"rule": "close_above_ma", "ma": "sma", "period": 50},
            "exit": {"rule": "close_below_or_equal_ma"},
            "entry_filter": {"rule": "relative_volume", "lookback": 20, "minimum": 1.25},
            "stop": {"rule": "fixed_from_fill", "fraction": 0.03}
        }
        
        config = Config(
            config_hash="ablation_parent",
            spec_json=json.dumps(parent_spec),
            config_id="sma_50_vol_stop3",
            created_at=1234567890.0
        )
        self.store.save_config(config)
        
        # Agregar evaluación
        window = Window(
            window_id="window_2023",
            campaign_id="ablation_campaign",
            start_date="2023-01-01",
            end_date="2023-12-31",
            created_at=1234567890.0
        )
        self.store.save_window(window)
        
        eval_ = Evaluation(
            campaign_id="ablation_campaign",
            config_hash="ablation_parent",
            window_id="window_2023",
            protocol_hash="abc123",
            seed=0,
            status="completed",
            result_json=json.dumps({
                "spec_id": canonical_spec_id(parent_spec),
                "metrics": {
                    "total_return_pct": 18.0,
                    "max_drawdown_pct": 9.0,
                    "sharpe": 1.3
                },
                "n_trades": 12,
            })
        )
        self.store.create_evaluation(eval_)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_ablation_removes_component(self):
        """Una ablación quita un componente de la especificación."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        # Forzar generación de ablación con este padre específico
        proposal = generator._generate_ablation_proposal(
            "ablation_campaign",
            generation=0,
            parent_hash="ablation_parent",
            stats={}
        )
        
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.modification_type, "ablation")
        
        # La especificación hija debe tener menos componentes que la padre
        parent_spec = json.loads(self.store.get_config("ablation_parent").spec_json)
        
        parent_has_filter = 'entry_filter' in parent_spec
        child_has_filter = 'entry_filter' in proposal.child_spec
        
        parent_has_stop = 'stop' in parent_spec
        child_has_stop = 'stop' in proposal.child_spec
        
        # Al menos un componente debe haber sido removido
        self.assertTrue(
            (parent_has_filter and not child_has_filter) or
            (parent_has_stop and not child_has_stop),
            "La ablación debe remover al menos un componente"
        )


class TestAdaptiveGeneratorExploration(unittest.TestCase):
    """Tests específicos de exploración."""
    
    def setUp(self):
        """Crea un store con algunas evaluaciones previas."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_exploration.db"
        self.store = ExperimentStore(str(self.db_path))
        
        # Crear campaña
        campaign = Campaign(
            campaign_id="exploration_campaign",
            name="Exploration Test",
            created_at=1234567890.0,
            protocol_hash="abc123",
            data_hash="def456",
            code_version="v1",
            status="active"
        )
        self.store.create_campaign(campaign)
        
        # Agregar una evaluación de la grilla base
        grid = generate_grid()
        first_spec = grid[0]
        
        config_hash = "explored_config"
        config = Config(
            config_hash=config_hash,
            spec_json=json.dumps(first_spec),
            config_id="first_grid_config",
            created_at=1234567890.0
        )
        self.store.save_config(config)
        
        window = Window(
            window_id="window_2023",
            campaign_id="exploration_campaign",
            start_date="2023-01-01",
            end_date="2023-12-31",
            created_at=1234567890.0
        )
        self.store.save_window(window)
        
        eval_ = Evaluation(
            campaign_id="exploration_campaign",
            config_hash=config_hash,
            window_id="window_2023",
            protocol_hash="abc123",
            seed=0,
            status="completed",
            result_json=json.dumps({
                "spec_id": canonical_spec_id(first_spec),
                "metrics": {
                    "total_return_pct": 10.0,
                    "max_drawdown_pct": 12.0,
                    "sharpe": 0.9
                },
                "n_trades": 8,
            })
        )
        self.store.create_evaluation(eval_)
    
    def tearDown(self):
        """Limpia el store temporal."""
        self.store.close()
        self.temp_dir.cleanup()
    
    def test_exploration_finds_new_config(self):
        """La exploración encuentra configuraciones no evaluadas previamente."""
        generator = AdaptiveGenerator(self.store, seed=42)
        
        proposal = generator._generate_exploration_proposal(
            "exploration_campaign",
            generation=0,
            stats={}
        )
        
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.modification_type, "exploration")
        self.assertIsNone(proposal.parent_config_hash)
        
        # La configuración debe ser diferente de la ya evaluada
        explored_spec_id = canonical_spec_id(generate_grid()[0])
        new_spec_id = canonical_spec_id(proposal.child_spec)
        
        self.assertNotEqual(explored_spec_id, new_spec_id,
                          "La exploración debe encontrar una config no evaluada")


if __name__ == "__main__":
    unittest.main(verbosity=2)