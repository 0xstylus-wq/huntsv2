"""
Tests para la detección de agotamiento del espacio de búsqueda.

Cubren los criterios de aceptación de `phase2_exhaustion_detection`:

1. El generador detecta cuando no puede producir más propuestas válidas tras
   múltiples intentos fallidos (>= 50 por defecto).
2. El estado 'exhausted' se persiste en la campaña en SQLite, con motivo y
   marca de tiempo auditables.
3. El sistema deja de gastar evaluaciones cuando está agotado: el modo continuo
   sale limpiamente sin ejecutar nada más.

Ejecutar: python -m unittest tests.test_exhaustion -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from adaptive_generator import AdaptiveGenerator  # noqa: E402
from experiment_store import (  # noqa: E402
    Campaign, Config, Evaluation, ExperimentStore, Window,
)
from strategy_spec import canonical_spec_id, generate_grid  # noqa: E402


# ─────────────────────────────────────────────
# Utilidades de construcción de fixtures
# ─────────────────────────────────────────────

def make_campaign(store: ExperimentStore, campaign_id: str = "exhaustion_test") -> None:
    """Crea una campaña activa mínima con su ventana de evaluación."""
    store.create_campaign(Campaign(
        campaign_id=campaign_id,
        name="Exhaustion Test",
        created_at=1234567890.0,
        protocol_hash="abc123",
        data_hash="def456",
        code_version="v1",
        status="active",
    ))
    make_window(store, campaign_id)


def make_window(store: ExperimentStore, campaign_id: str,
                window_id: str = "window_all") -> None:
    """Crea la ventana referenciada por las evaluaciones (FK obligatoria)."""
    store.save_window(Window(
        window_id=window_id,
        campaign_id=campaign_id,
        start_date="2016-01-01",
        end_date="2025-12-31",
        created_at=1234567890.0,
    ))


def register_evaluated_config(store: ExperimentStore, campaign_id: str, spec: dict,
                              window_id: str = "window_all") -> str:
    """Registra una configuración como ya evaluada en la campaña.

    Returns: config_hash registrado.
    """
    config_hash = canonical_spec_id(spec)
    store.save_config(Config(
        config_hash=config_hash,
        spec_json=json.dumps(spec),
        config_id=f"cfg_{config_hash}",
        created_at=1234567890.0,
    ))

    eval_ = Evaluation(
        campaign_id=campaign_id,
        config_hash=config_hash,
        window_id=window_id,
        protocol_hash="abc123",
        seed=0,
        status="completed",
        result_json=json.dumps({
            "spec_id": canonical_spec_id(spec),
            "metrics": {
                "total_return_pct": 12.0,
                "max_drawdown_pct": 9.0,
                "sharpe": 1.0,
            },
            "n_trades": 7,
        }),
    )
    store.create_evaluation(eval_)

    # create_evaluation hace INSERT OR IGNORE sin result_json; escribir el
    # resultado explícitamente para que el generador lo vea como evaluado.
    conn = store._get_conn()
    row = conn.execute(
        "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ?",
        (campaign_id, config_hash)
    ).fetchone()
    if row is not None:
        store.mark_evaluation_completed(row["eval_id"], eval_.result_json)

    return config_hash


def make_tiny_space(store: ExperimentStore, campaign_id: str, n_configs: int = 5) -> list[dict]:
    """Crea un espacio de búsqueda diminuto con `n_configs` configuraciones.

    Devuelve las especificaciones del vocabulario reducido.
    """
    grid = generate_grid()[:n_configs]
    for spec in grid:
        register_evaluated_config(store, campaign_id, spec)
    return grid


# ─────────────────────────────────────────────
# 1. Persistencia del agotamiento en SQLite
# ─────────────────────────────────────────────

class TestExhaustionPersistence(unittest.TestCase):
    """El estado 'exhausted' vive en la campaña de SQLite."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_exhaustion.db"
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_mark_exhausted_persists_status_and_reason(self):
        """mark_exhausted escribe status, marca temporal y motivo en SQLite."""
        self.assertFalse(self.store.is_exhausted("exhaustion_test"))

        self.store.mark_exhausted("exhaustion_test", "sin propuestas válidas")

        campaign = self.store.get_campaign("exhaustion_test")
        self.assertEqual(campaign.status, "exhausted")
        self.assertTrue(campaign.is_exhausted)
        self.assertIsNotNone(campaign.exhausted_at)
        self.assertEqual(campaign.exhaustion_reason, "sin propuestas válidas")

    def test_mark_exhausted_survives_reconnect(self):
        """El agotamiento se lee desde disco tras cerrar y reabrir la base."""
        self.store.mark_exhausted("exhaustion_test", "motivo original")
        self.store.close()

        reopened = ExperimentStore(str(self.db_path))
        try:
            info = reopened.get_exhaustion_info("exhaustion_test")
            self.assertTrue(info["exhausted"])
            self.assertEqual(info["reason"], "motivo original")
            self.assertIsNotNone(info["exhausted_at"])
        finally:
            reopened.close()

    def test_mark_exhausted_is_idempotent(self):
        """Un segundo marcado no sobrescribe el motivo ni la marca temporal."""
        self.store.mark_exhausted("exhaustion_test", "primer motivo")
        first = self.store.get_campaign("exhaustion_test").exhausted_at

        self.store.mark_exhausted("exhaustion_test", "segundo motivo")
        campaign = self.store.get_campaign("exhaustion_test")

        self.assertEqual(campaign.exhaustion_reason, "primer motivo")
        self.assertEqual(campaign.exhausted_at, first)

    def test_clear_exhaustion_reactivates(self):
        """clear_exhaustion devuelve la campaña a 'active' y borra el diagnóstico."""
        self.store.mark_exhausted("exhaustion_test", "motivo")
        self.store.clear_exhaustion("exhaustion_test")

        campaign = self.store.get_campaign("exhaustion_test")
        self.assertEqual(campaign.status, "active")
        self.assertIsNone(campaign.exhausted_at)
        self.assertIsNone(campaign.exhaustion_reason)
        self.assertFalse(self.store.is_exhausted("exhaustion_test"))

    def test_stats_report_status_and_evals_done(self):
        """get_stats expone el estado y el contador de la campaña."""
        stats = self.store.get_stats("exhaustion_test")
        self.assertEqual(stats["status"], "active")
        self.assertEqual(stats["evals_done"], 0)

        self.store.increment_evals_done("exhaustion_test")
        self.store.mark_exhausted("exhaustion_test", "motivo")

        stats = self.store.get_stats("exhaustion_test")
        self.assertEqual(stats["status"], "exhausted")
        self.assertEqual(stats["evals_done"], 1)


class TestSchemaMigration(unittest.TestCase):
    """Las bases creadas antes del agotamiento se migran sin perder datos."""

    def test_old_database_gets_exhaustion_columns(self):
        """Una base con el esquema antiguo gana las columnas nuevas al abrirla."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "legacy.db"

            # Esquema a la antigua, sin columnas de agotamiento.
            import sqlite3
            conn = sqlite3.connect(str(db_path))
            conn.execute("""
                CREATE TABLE campaigns (
                    campaign_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    protocol_hash TEXT NOT NULL,
                    data_hash TEXT NOT NULL,
                    code_version TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    max_evals INTEGER,
                    evals_done INTEGER NOT NULL DEFAULT 0,
                    notes TEXT
                )
            """)
            conn.execute(
                "INSERT INTO campaigns (campaign_id, name, created_at, protocol_hash,"
                " data_hash, code_version) VALUES ('legacy', 'Legacy', 1.0, 'p', 'd', 'c')"
            )
            conn.commit()
            conn.close()

            store = ExperimentStore(str(db_path))
            try:
                campaign = store.get_campaign("legacy")
                self.assertIsNotNone(campaign)
                self.assertEqual(campaign.status, "active")
                self.assertIsNone(campaign.exhausted_at)

                # Y ya se puede usar la API de agotamiento sobre ella.
                store.mark_exhausted("legacy", "migrada y agotada")
                self.assertTrue(store.is_exhausted("legacy"))
            finally:
                store.close()


# ─────────────────────────────────────────────
# 2. Detección de agotamiento en el generador
# ─────────────────────────────────────────────

class TestGeneratorExhaustionDetection(unittest.TestCase):
    """El generador declara agotado un espacio sin propuestas nuevas."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_gen_exhaustion.db"
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store, "tiny_space")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_tiny_space_becomes_exhausted(self):
        """Un espacio de 5 configs agota el vocabulario y marca la campaña."""
        # Vocabulario reducido a las mismas 5 configs que se van evaluando.
        tiny_grid = generate_grid()[:5]
        for spec in tiny_grid:
            register_evaluated_config(self.store, "tiny_space", spec)

        generator = AdaptiveGenerator(self.store, seed=42)
        # Forzar vocabulario diminuto idéntico al de la campaña.
        generator.base_grid = list(tiny_grid)

        proposals = generator.propose_batch("tiny_space", generation=10, batch_size=5)

        self.assertEqual(proposals, [], "No debe quedar nada por proponer")
        self.assertTrue(self.store.is_exhausted("tiny_space"))

        info = self.store.get_exhaustion_info("tiny_space")
        self.assertIn("intentos", info["reason"])

    def test_exhaustion_needs_many_failed_attempts(self):
        """No se declara agotado antes de alcanzar el umbral de intentos."""
        # Campaña con una sola config evaluada: aún hay vocabulario libre,
        # así que la exploración debe encontrar propuestas.
        register_evaluated_config(self.store, "tiny_space", generate_grid()[0])

        generator = AdaptiveGenerator(self.store, seed=42)
        proposals = generator.propose_batch("tiny_space", generation=0, batch_size=3)

        self.assertGreater(len(proposals), 0)
        self.assertFalse(self.store.is_exhausted("tiny_space"))

    def test_threshold_is_configurable_and_respected(self):
        """Con un umbral bajo el agotamiento aparece tras ese número de intentos."""
        tiny_grid = generate_grid()[:5]
        for spec in tiny_grid:
            register_evaluated_config(self.store, "tiny_space", spec)

        generator = AdaptiveGenerator(
            self.store, seed=42, max_failed_attempts=10
        )
        generator.base_grid = list(tiny_grid)

        proposals = generator.propose_batch("tiny_space", generation=3, batch_size=5)

        self.assertEqual(proposals, [])
        self.assertTrue(self.store.is_exhausted("tiny_space"))

    def test_default_threshold_is_50_or_more(self):
        """El umbral por defecto es de al menos 50 intentos fallidos."""
        generator = AdaptiveGenerator(self.store, seed=42)
        self.assertGreaterEqual(generator.max_failed_attempts, 50)

    def test_exhausted_campaign_short_circuits_generation(self):
        """Una campaña agotada no intenta generar nada más."""
        self.store.mark_exhausted("tiny_space", "ya estaba agotada")

        generator = AdaptiveGenerator(self.store, seed=42)
        proposals = generator.propose_batch("tiny_space", generation=99, batch_size=5)

        self.assertEqual(proposals, [])
        info = self.store.get_exhaustion_info("tiny_space")
        self.assertEqual(info["reason"], "ya estaba agotada",
                         "No debe reescribir el motivo original")

    def test_is_exhausted_reflects_store(self):
        """is_exhausted del generador lee el estado persistido."""
        generator = AdaptiveGenerator(self.store, seed=42)
        self.assertFalse(generator.is_exhausted("tiny_space"))

        generator.mark_exhausted("tiny_space", "manual")
        self.assertTrue(generator.is_exhausted("tiny_space"))


# ─────────────────────────────────────────────
# 3. El sistema deja de gastar evaluaciones
# ─────────────────────────────────────────────

class TestNoMoreEvaluationSpent(unittest.TestCase):
    """Agotado => cero evaluaciones nuevas, sin importar el presupuesto."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_no_spend.db"
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store, "spent")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_exhausted_blocks_further_proposals_forever(self):
        """Tras el agotamiento, lotes sucesivos devuelven [] sin trabajo extra."""
        tiny_grid = generate_grid()[:5]
        for spec in tiny_grid:
            register_evaluated_config(self.store, "spent", spec)

        generator = AdaptiveGenerator(self.store, seed=42)
        generator.base_grid = list(tiny_grid)

        first = generator.propose_batch("spent", generation=0, batch_size=5)
        self.assertEqual(first, [])
        self.assertTrue(self.store.is_exhausted("spent"))

        # Varias generaciones más: ninguna debe producir propuestas.
        for gen in range(1, 6):
            again = generator.propose_batch("spent", generation=gen, batch_size=5)
            self.assertEqual(again, [])

        stats = self.store.get_stats("spent")
        self.assertEqual(stats["status"], "exhausted")
        # Solo las evaluaciones del fixture inicial; ninguna adicional.
        self.assertEqual(stats["total_evaluations"], len(tiny_grid))

    def test_continuous_mode_exits_without_spending(self):
        """El modo continuo sale limpiamente si la campaña ya está agotada."""
        import io
        from contextlib import redirect_stdout

        import research

        self.store.mark_exhausted("spent", "espacio diminuto agotado")

        # FIX (auditoría 001 v2, P2.4): pasar --db explícitamente hacia la SQLite
        # temporal Y restaurar la configuración global al salir. Sin el restore,
        # research.main() dejaba _runtime_config['db_path'] apuntando a la base
        # temporal; una llamada posterior sin --db intentaba abrir la ruta ya
        # eliminada por tearDown (ValueError: Campaña no existe).
        original_db = research.get_db_path()

        argv = [
            "research.py", "--db", str(self.db_path),
            "continuous", "--campaign", "spent",
            "--max-generations", "5", "--max-evals", "100", "--time-limit", "2.0",
        ]
        buffer = io.StringIO()
        original_argv = sys.argv
        try:
            sys.argv = argv
            with redirect_stdout(buffer):
                research.main()
        finally:
            sys.argv = original_argv
            # FIX P2.4: restaurar la ruta de base de datos previa
            research.configure_paths(db_path=original_db)

        output = buffer.getvalue()
        self.assertIn("AGOTAD", output)  # matchea AGOTADA/AGOTADO
        # No debe haber generado ni evaluado nada.
        stats = self.store.get_stats("spent")
        self.assertEqual(stats["total_evaluations"], 0)

    def test_db_config_not_leaked_after_exhaustion_test(self):
        """FIX (auditoría 001 v2, P2.4): tras la prueba de agotamiento, una
        invocación posterior sin --db conserva la ruta previa y no intenta abrir
        la base temporal eliminada."""
        import io
        from contextlib import redirect_stdout

        import research

        original_db = research.get_db_path()
        self.store.mark_exhausted("spent", "test de fuga")

        argv = [
            "research.py", "--db", str(self.db_path),
            "continuous", "--campaign", "spent",
        ]
        try:
            sys.argv = argv
            with redirect_stdout(io.StringIO()):
                research.main()
        finally:
            sys.argv = ["research.py"]
            research.configure_paths(db_path=original_db)

        # La configuración global debe haber vuelto a la ruta original
        self.assertEqual(research.get_db_path(), original_db)


if __name__ == "__main__":
    unittest.main(verbosity=2)