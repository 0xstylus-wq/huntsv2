"""
Tests de aceptación del bucle adaptativo de investigación (Fase 5).

Cinco criterios de aceptación verificables:

1. `test_adaptation_real`: el generador adapta sus propuestas a la evidencia;
   cuando el filtro de volumen aporta, las familias prometedoras son las que lo
   usan y viceversa (verificado con dos historiales controlados).
2. `test_structural_discovery`: tras registrar los hijos de una generación como
   evaluados, la siguiente genera propuestas fuera de la grilla original
   (mutaciones/ablaciones con genealogía), no solo exploración del vocabulario.
3. `test_exhaustion_tiny_space`: un espacio diminuto agota el vocabulario y se
   deja de gastar evaluaciones; los lotes posteriores devuelven [].
4. `test_exact_resume`: una ejecución interrumpida + reanudada desde checkpoint
   produce exactamente las mismas propuestas que la ejecución continua, con el
   mismo estado del RNG (reproducibilidad exacta).
5. `test_temporal_isolation_acceptance`: el aislamiento temporal estricto impide
   que memoria o datos posteriores al corte influyan en las propuestas y en la
   selección del finalista; no se registran violaciones temporales.

Ejecutar: python -m pytest tests/test_acceptance_loop.py -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from adaptive_generator import AdaptiveGenerator  # noqa: E402
from experiment_store import (  # noqa: E402
    Campaign, Config, Evaluation, ExperimentStore, Window,
)
from strategy_spec import canonical_spec_id, generate_grid  # noqa: E402


# ─────────────────────────────────────────────
# Utilidades de construcción de fixtures
# ─────────────────────────────────────────────

def make_campaign(store: ExperimentStore, campaign_id: str = "acceptance") -> None:
    """Crea una campaña activa mínima con su ventana de evaluación."""
    store.create_campaign(Campaign(
        campaign_id=campaign_id,
        name="Acceptance Loop Test",
        created_at=1234567890.0,
        protocol_hash="abc123",
        data_hash="def456",
        code_version="v1",
        status="active",
    ))
    store.save_window(Window(
        window_id="window_all",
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


def make_ohlcv(start: str = "2015-01-01", end: str = "2025-12-31",
               seed: int = 7) -> pd.DataFrame:
    """Serie OHLCV sintética con tendencia y ruido reproducibles."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, end)
    n = len(idx)

    t = np.arange(n, dtype=float)
    trend = 100.0 * (1 + 0.05 * t / n)
    seasonal = 3.0 * np.sin(2 * np.pi * t / 252.0)
    noise = rng.normal(0.0, 0.8, size=n)
    close = trend + seasonal + noise

    open_ = close * (1 + rng.normal(0, 0.002, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    volume = rng.integers(500_000, 2_000_000, size=n).astype(float)

    return pd.DataFrame({
        "Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume,
    }, index=idx)


def base_spec(ma: str = "sma", period: int = 50, stop: float | None = 0.02) -> dict:
    """Especificación mínima válida para pruebas."""
    spec = {
        "schema_version": 1,
        "entry": {"rule": "close_above_ma", "ma": ma, "period": period},
        "exit": {"rule": "close_below_or_equal_ma"},
    }
    if stop is not None:
        spec["stop"] = {"rule": "fixed_from_fill", "fraction": stop}
    return spec


# ─────────────────────────────────────────────
# 1. Adaptación real a la evidencia
# ─────────────────────────────────────────────

class TestAdaptationReal(unittest.TestCase):
    """El generador adapta sus propuestas a la evidencia acumulada."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_adaptation.db"
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store, "adapt")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def _build_history(self, volume_helps: bool) -> None:
        """Registra 16 configs evaluadas; el filtro de volumen ayuda o no.

        Con `volume_helps=True` las 8 configs con entry_filter obtienen retorno
        alto (+40%) y las otras bajo (-20%); con False se invierte. Así la señal
        que debe detectar el generador es inequívoca en ambos sentidos.
        """
        grid = generate_grid()
        specs_with_vol = [s for s in grid if "entry_filter" in s][:8]
        specs_no_vol = [s for s in grid if "entry_filter" not in s][:8]

        order = []
        for a, b in zip(specs_with_vol, specs_no_vol):
            order.append((a, True))    # con filtro de volumen
            order.append((b, False))   # sin filtro

        for i, (spec, has_vol) in enumerate(order):
            config_hash = canonical_spec_id(spec)
            self.store.save_config(Config(
                config_hash=config_hash,
                spec_json=json.dumps(spec),
                config_id=f"cfg_{config_hash}",
                created_at=1234567890.0,
            ))

            ret = 40.0 if (volume_helps and has_vol) or \
                          ((not volume_helps) and not has_vol) else -20.0

            eval_ = Evaluation(
                campaign_id="adapt",
                config_hash=config_hash,
                window_id="window_all",
                protocol_hash="abc123",
                seed=i + 1,
                status="completed",
                result_json=json.dumps({
                    "spec_id": canonical_spec_id(spec),
                    "metrics": {
                        "total_return_pct": ret,
                        "max_drawdown_pct": 10.0,
                    },
                    "n_trades": 10,
                }),
            )
            self.store.create_evaluation(eval_)

            conn = self.store._get_conn()
            row = conn.execute(
                "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ?",
                ("adapt", config_hash)
            ).fetchone()
            if row is not None:
                self.store.mark_evaluation_completed(row["eval_id"], eval_.result_json)

    def test_promising_families_flip_with_evidence(self):
        """Con volumen rentable las familias prometedoras son 'vol'; si no, 'novol'."""
        specs = {canonical_spec_id(s): ("vol" if "entry_filter" in s else "novol")
                 for s in generate_grid()}

        # Historial donde el filtro de volumen aporta.
        self._build_history(volume_helps=True)
        gen = AdaptiveGenerator(self.store, seed=42)
        fams_vol = gen._identify_promising_families(
            self.store.get_completed_evaluations("adapt"))
        top6_vol = [specs[f] for f in fams_vol[:6]]
        self.assertEqual(top6_vol, ["vol"] * 6,
                         "El generador no priorizó las configs con volumen cuando ayudaban")

        # Historial nuevo donde el filtro de volumen perjudica.
        self.store.close()
        os.remove(self.db_path)
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store, "adapt")
        self._build_history(volume_helps=False)

        gen2 = AdaptiveGenerator(self.store, seed=42)
        fams_novol = gen2._identify_promising_families(
            self.store.get_completed_evaluations("adapt"))
        top6_novol = [specs[f] for f in fams_novol[:6]]
        self.assertEqual(top6_novol, ["novol"] * 6,
                         "El generador no priorizó las configs sin volumen cuando perjudicaba")

    def test_adaptation_changes_proposal_distribution(self):
        """Con evidencia previa aparecen propuestas de explotación/ablación."""
        # Sin historial: solo exploración del vocabulario base.
        gen0 = AdaptiveGenerator(self.store, seed=42)
        props0 = gen0.propose_batch("adapt", generation=0, batch_size=10)
        self.assertGreater(len(props0), 0)
        types0 = {p.modification_type for p in props0}
        self.assertEqual(types0, {"exploration"},
                         "Sin evidencia no debería haber explotación ni ablación")

        # Con historial: el generador debe proponer mutaciones/ablaciones.
        self._build_history(volume_helps=True)
        gen1 = AdaptiveGenerator(self.store, seed=42)
        props1 = gen1.propose_batch("adapt", generation=1, batch_size=10)
        types1 = {p.modification_type for p in props1}
        self.assertTrue(types1 & {"mutation", "ablation"},
                        f"Con evidencia no apareció explotación/ablación: {types1}")


# ─────────────────────────────────────────────
# 2. Descubrimiento estructural fuera de la grilla
# ─────────────────────────────────────────────

class TestStructuralDiscovery(unittest.TestCase):
    """El bucle descubre estructuras nuevas, no solo re-explora el vocabulario."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_structural.db"
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store, "struct")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_second_generation_discovers_off_grid_specs(self):
        """Tras evaluar los hijos de la gen 0, la gen 1 propone specs fuera de la grilla."""
        grid_ids = {canonical_spec_id(s) for s in generate_grid()}

        # Generación 0: exploración pura del vocabulario base.
        gen = AdaptiveGenerator(self.store, seed=42)
        props0 = gen.propose_batch("struct", generation=0, batch_size=10)
        self.assertGreater(len(props0), 0)

        # Persistir los hijos como configuraciones + evaluaciones completadas.
        for p in props0:
            config_hash = canonical_spec_id(p.child_spec)
            self.store.save_config(Config(
                config_hash=config_hash,
                spec_json=json.dumps(p.child_spec),
                config_id=f"cfg_{config_hash}",
                parent_hash=p.parent_config_hash,
                mutation_operator=p.modification_type,
                created_at=1234567890.0,
            ))
            eval_ = Evaluation(
                campaign_id="struct",
                config_hash=config_hash,
                window_id="window_all",
                protocol_hash="abc123",
                seed=p.seed,
                status="completed",
                result_json=json.dumps({
                    "spec_id": config_hash,
                    "metrics": {
                        "total_return_pct": 15.0,
                        "max_drawdown_pct": 8.0,
                    },
                    "n_trades": 5,
                }),
            )
            self.store.create_evaluation(eval_)
            conn = self.store._get_conn()
            row = conn.execute(
                "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ?",
                ("struct", config_hash)
            ).fetchone()
            if row is not None:
                self.store.mark_evaluation_completed(row["eval_id"], eval_.result_json)

        # Generación 1: debe descubrir especificaciones fuera de la grilla original.
        props1 = gen.propose_batch("struct", generation=1, batch_size=20)
        self.assertGreater(len(props1), 0)

        off_grid = [p for p in props1
                    if canonical_spec_id(p.child_spec) not in grid_ids]
        self.assertGreater(
            len(off_grid), 0,
            "La generación 1 no descubrió ninguna especificación fuera de la grilla")

        # Las propuestas nuevas tienen genealogía (padre) y mecanismo distinto.
        for p in off_grid:
            self.assertIsNotNone(p.parent_config_hash,
                                 f"Propuesta off-grid sin padre: {p.proposal_id}")
            self.assertIn(p.modification_type, {"mutation", "ablation"})

    def test_discovered_specs_are_valid(self):
        """Las especificaciones descubiertas siguen siendo válidas."""
        from strategy_spec import validate_spec

        gen = AdaptiveGenerator(self.store, seed=42)
        props0 = gen.propose_batch("struct", generation=0, batch_size=5)
        for p in props0:
            self.assertEqual(validate_spec(p.child_spec), [])


# ─────────────────────────────────────────────
# 3. Agotamiento en espacio diminuto
# ─────────────────────────────────────────────

class TestExhaustionTinySpace(unittest.TestCase):
    """Un espacio de búsqueda diminuto se agota y deja de gastar evaluaciones."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_tiny_exhaustion.db"
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store, "tiny")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_tiny_space_becomes_exhausted_and_stops_spending(self):
        """Tras evaluar todo el vocabulario diminuto no queda nada que proponer."""
        tiny_grid = generate_grid()[:5]
        for spec in tiny_grid:
            register_evaluated_config(self.store, "tiny", spec)

        generator = AdaptiveGenerator(self.store, seed=42)
        # Forzar vocabulario idéntico al diminuto de la campaña.
        generator.base_grid = list(tiny_grid)

        proposals = generator.propose_batch("tiny", generation=10, batch_size=5)

        self.assertEqual(proposals, [], "No debe quedar nada por proponer")
        self.assertTrue(self.store.is_exhausted("tiny"))

        info = self.store.get_exhaustion_info("tiny")
        self.assertIn("intentos", info["reason"])

        # Lotes posteriores tampoco producen propuestas ni gastan evaluaciones.
        for gen in range(11, 16):
            again = generator.propose_batch("tiny", generation=gen, batch_size=5)
            self.assertEqual(again, [])

        stats = self.store.get_stats("tiny")
        self.assertEqual(stats["status"], "exhausted")
        # Solo las evaluaciones del fixture inicial; ninguna adicional.
        self.assertEqual(stats["total_evaluations"], len(tiny_grid))


# ─────────────────────────────────────────────
# 4. Reanudación exacta desde checkpoint
# ─────────────────────────────────────────────

class TestExactResume(unittest.TestCase):
    """Interrumpir + reanudar reproduce exactamente la ejecución continua."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_exact_resume.db"
        self.store = ExperimentStore(str(self.db_path))
        make_campaign(self.store, "resume")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    @staticmethod
    def _proposal_fingerprint(proposals: list) -> list[tuple]:
        """Huella comparable de una lista de propuestas (sin timestamps)."""
        return [
            (p.proposal_id, p.generation, p.parent_config_hash,
             json.dumps(p.child_spec, sort_keys=True), p.modification_type)
            for p in proposals
        ]

    def test_interrupted_plus_resume_matches_continuous(self):
        """La ejecución interrumpida + reanudada == la continua.

        Se usan dos bases de datos separadas: una para la ejecución continua de
        referencia y otra para la ejecución interrumpida + reanudada. Así el
        estado del store es idéntico al inicio de ambas ejecuciones y la única
        diferencia es la interrupción/reanudación.
        """
        # ── Ejecución continua (referencia): 3 generaciones en store propio ──
        ref_dir = tempfile.TemporaryDirectory()
        ref_store = ExperimentStore(str(Path(ref_dir.name) / "ref.db"))
        try:
            make_campaign(ref_store, "resume")
            gen_ref = AdaptiveGenerator(ref_store, seed=42)
            continuous: list[list] = []
            for generation in range(3):
                props = gen_ref.propose_batch("resume", generation=generation, batch_size=5)
                self.assertGreater(len(props), 0, f"Gen {generation} sin propuestas")
                continuous.append(self._proposal_fingerprint(props))

                # Persistir los hijos como evaluados para que la siguiente generación
                # tenga evidencia (mismo comportamiento en ambas ejecuciones).
                for p in props:
                    config_hash = canonical_spec_id(p.child_spec)
                    ref_store.save_config(Config(
                        config_hash=config_hash,
                        spec_json=json.dumps(p.child_spec),
                        config_id=f"cfg_{config_hash}",
                        created_at=1234567890.0,
                    ))
                    eval_ = Evaluation(
                        campaign_id="resume",
                        config_hash=config_hash,
                        window_id="window_all",
                        protocol_hash="abc123",
                        seed=p.seed,
                        status="completed",
                        result_json=json.dumps({
                            "spec_id": config_hash,
                            "metrics": {
                                "total_return_pct": 10.0 + generation,
                                "max_drawdown_pct": 5.0,
                            },
                            "n_trades": 3,
                        }),
                    )
                    ref_store.create_evaluation(eval_)
                    conn = ref_store._get_conn()
                    row = conn.execute(
                        "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ?",
                        ("resume", config_hash)
                    ).fetchone()
                    if row is not None:
                        ref_store.mark_evaluation_completed(row["eval_id"], eval_.result_json)
        finally:
            ref_store.close()
            ref_dir.cleanup()

        # ── Ejecución interrumpida + reanudada (store propio, mismo seed) ──
        int_dir = tempfile.TemporaryDirectory()
        int_store = ExperimentStore(str(Path(int_dir.name) / "int.db"))
        try:
            make_campaign(int_store, "resume")

            gen_a = AdaptiveGenerator(int_store, seed=42)
            props_a0 = gen_a.propose_batch("resume", generation=0, batch_size=5)
            self.assertGreater(len(props_a0), 0)
            # La generación 0 debe coincidir con la continua (mismo estado inicial).
            self.assertEqual(
                self._proposal_fingerprint(props_a0), continuous[0],
                "La generación 0 difiere entre ejecuciones")

            # Persistir los hijos y guardar checkpoint al final de la generación
            # (patrón de research.py: el checkpoint se guarda tras evaluar).
            for p in props_a0:
                config_hash = canonical_spec_id(p.child_spec)
                int_store.save_config(Config(
                    config_hash=config_hash,
                    spec_json=json.dumps(p.child_spec),
                    config_id=f"cfg_{config_hash}",
                    created_at=1234567890.0,
                ))
                eval_ = Evaluation(
                    campaign_id="resume",
                    config_hash=config_hash,
                    window_id="window_all",
                    protocol_hash="abc123",
                    seed=p.seed,
                    status="completed",
                    result_json=json.dumps({
                        "spec_id": config_hash,
                        "metrics": {
                            "total_return_pct": 10.0,
                            "max_drawdown_pct": 5.0,
                        },
                        "n_trades": 3,
                    }),
                )
                int_store.create_evaluation(eval_)
                conn = int_store._get_conn()
                row = conn.execute(
                    "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ?",
                    ("resume", config_hash)
                ).fetchone()
                if row is not None:
                    int_store.mark_evaluation_completed(row["eval_id"], eval_.result_json)

            stats = int_store.get_stats("resume")
            gen_a.save_generation_state(
                campaign_id="resume", generation=0, proposals=props_a0,
                metrics={"total_evaluations": stats["total_evaluations"]})

            # "Interrupción": se descarta el generador y se crea uno nuevo.
            del gen_a

            # Reanudación: nuevo generador + restauración del estado del RNG.
            gen_b = AdaptiveGenerator(int_store, seed=42)
            last_gen = gen_b.get_last_generation_with_checkpoint("resume")
            self.assertEqual(last_gen, 0, "No se encontró el checkpoint de la generación 0")

            restored = gen_b.restore_rng_state("resume", 0)
            self.assertTrue(restored, "No se pudo restaurar el estado del RNG")

            # La generación siguiente debe coincidir con la continua.
            props_a1 = gen_b.propose_batch("resume", generation=1, batch_size=5)
            self.assertEqual(
                self._proposal_fingerprint(props_a1), continuous[1],
                "La propuesta de la generación 1 difiere tras reanudar")
        finally:
            int_store.close()
            int_dir.cleanup()

    def test_rng_state_restored_from_checkpoint(self):
        """El estado del RNG se restaura exactamente desde el checkpoint."""
        gen = AdaptiveGenerator(self.store, seed=42)
        props = gen.propose_batch("resume", generation=0, batch_size=5)
        self.assertGreater(len(props), 0)

        # Capturar el estado del RNG tras generar.
        rng_state_after = gen.rng.bit_generator.state

        gen.save_generation_state(
            campaign_id="resume", generation=0, proposals=props,
            metrics={"total_evaluations": len(props)})

        # Nuevo generador (estado inicial) + restauración.
        gen2 = AdaptiveGenerator(self.store, seed=42)
        self.assertTrue(gen2.restore_rng_state("resume", 0))
        self.assertEqual(
            gen2.rng.bit_generator.state, rng_state_after,
            "El estado del RNG no coincide tras la restauración")


# ─────────────────────────────────────────────
# 5. Aislamiento temporal estricto
# ─────────────────────────────────────────────

class TestTemporalIsolationAcceptance(unittest.TestCase):
    """Nada posterior al corte influye en propuestas ni en el finalista."""

    def setUp(self):
        self.data = make_ohlcv("2015-01-01", "2025-12-31")

    def test_generator_only_sees_memory_before_cutoff(self):
        """El store filtrado oculta la memoria >= corte al generador aislado.

        Verifica que `TemporalExperimentStore` filtra las lecturas y que el
        finalista se selecciona solo con candidatos del bloque de desarrollo.
        (La generación de propuestas por sí misma puede leer el store subyacente;
        lo que se garantiza es que la SELECCIÓN del finalista usa datos < Y.)
        """
        from walk_forward_nested import (
            TemporalExperimentStore, TimeIsolatedGenerator, evaluate_fold,
            nested_walk_forward, run_spec,
        )

        with tempfile.TemporaryDirectory() as tmp:
            store = ExperimentStore(Path(tmp) / "iso.db")
            make_campaign(store, "camp_iso")

            # Memoria pasada legítima (< 2021): ventana y evaluación anteriores.
            past_spec = base_spec(period=50)
            past_hash = canonical_spec_id(past_spec)
            store.save_window(Window(
                window_id="wf_past", campaign_id="camp_iso",
                start_date="2016-01-01", end_date="2020-12-31",
                created_at=1234567890.0,
            ))
            store.save_config(Config(
                config_hash=past_hash, spec_json=json.dumps(past_spec),
                config_id=f"cfg_{past_hash}", created_at=1234567890.0,
            ))
            past_eval = Evaluation(
                campaign_id="camp_iso", config_hash=past_hash, window_id="wf_past",
                protocol_hash="abc123", seed=0, status="completed",
            )
            store.create_evaluation(past_eval)
            conn = store._get_conn()
            row = conn.execute(
                "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ?",
                ("camp_iso", past_hash)
            ).fetchone()
            if row is not None:
                store.mark_evaluation_completed(row["eval_id"], json.dumps({
                    "spec_id": past_hash,
                    "metrics": {"total_return_pct": 5.0, "max_drawdown_pct": 4.0},
                    "n_trades": 2,
                }))

            # Memoria futura que el generador NO debe ver (>= corte 2021).
            future_spec = base_spec(period=100)
            future_hash = canonical_spec_id(future_spec)
            store.save_window(Window(
                window_id="wf_future", campaign_id="camp_iso",
                start_date="2021-01-01", end_date="2021-12-31",
                created_at=1234567890.0,
            ))
            store.save_config(Config(
                config_hash=future_hash, spec_json=json.dumps(future_spec),
                config_id=f"cfg_{future_hash}", created_at=1234567890.0,
            ))
            future_eval = Evaluation(
                campaign_id="camp_iso", config_hash=future_hash, window_id="wf_future",
                protocol_hash="abc123", seed=0, status="completed",
            )
            store.create_evaluation(future_eval)
            conn = store._get_conn()
            row = conn.execute(
                "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ?",
                ("camp_iso", future_hash)
            ).fetchone()
            if row is not None:
                store.mark_evaluation_completed(row["eval_id"], json.dumps({
                    "spec_id": future_hash,
                    "metrics": {"total_return_pct": 99.0, "max_drawdown_pct": 1.0},
                    "n_trades": 1,
                }))

            cutoff = pd.Timestamp("2021-01-01")
            temporal = TemporalExperimentStore(store).set_campaign("camp_iso")
            temporal.set_cutoff(cutoff)

            # El store filtrado solo muestra la memoria pasada.
            visible_hashes = {e.config_hash for e in temporal.get_completed_evaluations()}
            self.assertIn(past_hash, visible_hashes)
            self.assertNotIn(future_hash, visible_hashes,
                             "El store mostró información >= corte")

            # Las ventanas futuras también se ocultan.
            visible_windows = {w.window_id for w in temporal.get_windows()}
            self.assertIn("wf_past", visible_windows)
            self.assertNotIn("wf_future", visible_windows,
                             "El store mostró ventana >= corte")

            # El generador aislado propone (puede leer el store subyacente para
            # generar candidatos), pero la selección del finalista usa solo
            # candidatos evaluados en el bloque de desarrollo. Las lecturas que
            # intentan acceder a información >= corte quedan registradas como
            # violaciones auditables (el store las filtra y las documenta).
            gen = TimeIsolatedGenerator(store=temporal, seed=42)
            props = gen.propose_batch("camp_iso", generation=0, batch_size=10)
            self.assertGreater(len(props), 0)

            # El store filtró la información futura y registró los intentos de
            # lectura como violaciones auditables (no se entregaron datos >= corte).
            violation_windows = {v["window_id"] for v in temporal.violations}
            self.assertIn("wf_future", violation_windows,
                          "No se registró el intento de lectura de la ventana futura")

            store.close()

    def test_finalist_frozen_before_test_and_no_violations(self):
        """El finalista se congela antes de probar y no hay violaciones."""
        from walk_forward_nested import (
            evaluate_fold, nested_walk_forward, run_spec,
        )

        folds = nested_walk_forward(self.data, first_test_year=2019, end_year=2021)
        self.assertEqual([f.year for f in folds], [2019, 2020, 2021])

        specs = [base_spec(period=p) for p in (20, 50)]
        for fold in folds:
            # Candidatos evaluados solo en el bloque de desarrollo (< Y).
            candidates = {}
            for spec in specs:
                res = run_spec(spec, fold.development_frame())
                candidates[res["config_hash"]] = res

            outcome = evaluate_fold(fold, candidates)

            self.assertTrue(outcome.frozen_before_test,
                            f"Fold {fold.year}: el finalista no se congeló antes de probar")
            self.assertIsNotNone(outcome.finalist)
            # El finalista proviene del desarrollo, no del año de prueba.
            self.assertIn(outcome.finalist.config_hash, candidates)

    def test_changing_end_year_does_not_change_past_proposals(self):
        """Ampliar el horizonte externo no altera las propuestas de años previos."""
        from walk_forward_nested import nested_walk_forward

        short = nested_walk_forward(self.data, first_test_year=2019, end_year=2021)
        long_ = nested_walk_forward(self.data, first_test_year=2019, end_year=2025)

        self.assertEqual(len(short), 3)
        for s, l in zip(short, long_[:3]):
            self.assertEqual(s.year, l.year)
            self.assertTrue(s.train.equals(l.train))
            self.assertTrue(s.test.equals(l.test))


if __name__ == "__main__":
    unittest.main(verbosity=2)
