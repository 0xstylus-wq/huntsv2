"""
╔═══════════════════════════════════════════════════════════════╗
║  EXPERIMENT STORE - Persistencia SQLite para campañas        ║
║                                                               ║
║  Guarda hipótesis, configuraciones, resultados y estado.      ║
║  Permite reanudar búsquedas interrumpidas y auditar el        ║
║  proceso completo de descubrimiento.                          ║
╚══════════════════════════════════════════════════════════════╝

Conceptos clave:
- Campaña (campaign): conjunto de evaluaciones bajo un protocolo concreto.
- Evaluación: una configuración en una ventana bajo un protocolo específico.
  La clave única combina: campaign_id + config_hash + window_id + protocol_hash.
- Genealogía: las configuraciones pueden tener padre y operador de cambio.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


# ─────────────────────────────────────────────
# Esquema de la base de datos
# ─────────────────────────────────────────────

SCHEMA_SQL = """
-- Campañas: cada una tiene un protocolo y datos específicos
CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at REAL NOT NULL,
    protocol_hash TEXT NOT NULL,
    data_hash TEXT NOT NULL,
    code_version TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',  -- active | completed | exhausted
    max_evals INTEGER,
    evals_done INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    exhausted_at REAL,            -- momento en que se detectó el agotamiento (NULL si no)
    exhaustion_reason TEXT        -- diagnóstico legible del agotamiento
);

-- Configuraciones: especificaciones canónicas de estrategias
CREATE TABLE IF NOT EXISTS configs (
    config_hash TEXT PRIMARY KEY,
    spec_json TEXT NOT NULL,
    config_id TEXT NOT NULL,
    parent_hash TEXT,  -- genealogía (NULL para configuraciones raíz)
    mutation_operator TEXT,  -- operador de cambio que la generó
    created_at REAL NOT NULL,
    FOREIGN KEY (parent_hash) REFERENCES configs(config_hash)
);

-- Ventanas: particiones temporales evaluables
CREATE TABLE IF NOT EXISTS windows (
    window_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    train_start_date TEXT,
    train_end_date TEXT,
    is_development INTEGER NOT NULL DEFAULT 1,  -- 1=desarrollo, 0=prospectivo
    created_at REAL NOT NULL,
    FOREIGN KEY (campaign_id) REFERENCES campaigns(campaign_id)
);

-- Evaluaciones: el resultado de ejecutar una config en una ventana
CREATE TABLE IF NOT EXISTS evaluations (
    eval_id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    window_id TEXT NOT NULL,
    protocol_hash TEXT NOT NULL,
    seed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | running | completed | failed
    started_at REAL,
    finished_at REAL,
    duration_seconds REAL,
    result_json TEXT,  -- métricas y fills (NULL si falló o está pendiente)
    error_message TEXT,  -- razón del rechazo/fallo
    UNIQUE(campaign_id, config_hash, window_id, protocol_hash, seed),
    FOREIGN KEY (campaign_id) REFERENCES campaigns(campaign_id),
    FOREIGN KEY (config_hash) REFERENCES configs(config_hash),
    FOREIGN KEY (window_id) REFERENCES windows(window_id)
);

CREATE INDEX IF NOT EXISTS idx_evals_status ON evaluations(status);
CREATE INDEX IF NOT EXISTS idx_evals_campaign ON evaluations(campaign_id, status);

-- Registro de aperturas de período prospectivo (para afirmaciones futuras)
CREATE TABLE IF NOT EXISTS prospective_opens (
    open_id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    benchmark_config_hash TEXT,  -- configuración de referencia (ej: buy & hold)
    opened_at REAL NOT NULL,
    metric TEXT NOT NULL,  -- métrica a evaluar prospectivamente
    horizon_days INTEGER,  -- plazo en días naturales
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | evaluated | failed
    result_json TEXT,
    FOREIGN KEY (campaign_id) REFERENCES campaigns(campaign_id),
    FOREIGN KEY (config_hash) REFERENCES configs(config_hash)
);

-- Checkpoints del generador adaptativo para reanudación exacta
CREATE TABLE IF NOT EXISTS generation_checkpoints (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL,
    generation INTEGER NOT NULL,  -- número de generación completada
    seed INTEGER NOT NULL,  -- semilla usada en esta generación
    rng_state_json TEXT NOT NULL,  -- estado del generador RNG para reproducibilidad
    proposals_json TEXT NOT NULL,  -- propuestas generadas (serializadas)
    metrics_json TEXT NOT NULL,  -- métricas agregadas al momento del checkpoint
    created_at REAL NOT NULL,
    UNIQUE(campaign_id, generation),
    FOREIGN KEY (campaign_id) REFERENCES campaigns(campaign_id)
);

CREATE INDEX IF NOT EXISTS idx_checkpoints_campaign ON generation_checkpoints(campaign_id, generation DESC);
"""

# Columnas nuevas añadidas tras la primera versión del esquema.
# Se aplican con ALTER TABLE para no romper bases de datos existentes.
EXHAUSTION_COLUMNS = {
    "exhausted_at": "REAL",        # momento en que se detectó el agotamiento
    "exhaustion_reason": "TEXT",   # diagnóstico legible del agotamiento
}


# ─────────────────────────────────────────────
# Dataclasses para tipado
# ─────────────────────────────────────────────

@dataclass
class Campaign:
    campaign_id: str
    name: str
    created_at: float
    protocol_hash: str
    data_hash: str
    code_version: str
    status: str = "active"
    max_evals: int | None = None
    evals_done: int = 0
    notes: str | None = None
    exhausted_at: float | None = None       # momento de la detección de agotamiento
    exhaustion_reason: str | None = None    # diagnóstico legible

    @property
    def is_exhausted(self) -> bool:
        """True si el espacio de búsqueda de esta campaña está agotado."""
        return self.status == "exhausted"


@dataclass
class Config:
    config_hash: str
    spec_json: str
    config_id: str
    parent_hash: str | None = None
    mutation_operator: str | None = None
    created_at: float = 0.0


@dataclass
class Window:
    window_id: str
    campaign_id: str
    start_date: str
    end_date: str
    train_start_date: str | None = None
    train_end_date: str | None = None
    is_development: int = 1
    created_at: float = 0.0


@dataclass
class Evaluation:
    campaign_id: str
    config_hash: str
    window_id: str
    protocol_hash: str
    seed: int = 0
    status: str = "pending"
    started_at: float | None = None
    finished_at: float | None = None
    duration_seconds: float | None = None
    result_json: str | None = None
    error_message: str | None = None
    eval_id: int | None = None  # ID autoincremental de la base de datos

    @classmethod
    def from_row(cls, row):
        """Crea una Evaluation desde una fila de SQLite."""
        return cls(
            campaign_id=row["campaign_id"],
            config_hash=row["config_hash"],
            window_id=row["window_id"],
            protocol_hash=row["protocol_hash"],
            seed=row["seed"],
            status=row["status"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            duration_seconds=row["duration_seconds"],
            result_json=row["result_json"],
            error_message=row["error_message"],
            eval_id=row["eval_id"],
        )


@dataclass
class GenerationCheckpoint:
    """Checkpoint del estado del generador adaptativo."""
    
    campaign_id: str
    generation: int
    seed: int
    rng_state_json: str  # Estado serializado del RNG (JSON)
    proposals_json: str  # Propuestas generadas en esta generación (JSON)
    metrics_json: str  # Métricas agregadas al momento del checkpoint (JSON)
    created_at: float = 0.0
    checkpoint_id: int | None = None
    
    @classmethod
    def from_row(cls, row):
        """Crea un GenerationCheckpoint desde una fila de SQLite."""
        return cls(
            campaign_id=row["campaign_id"],
            generation=row["generation"],
            seed=row["seed"],
            rng_state_json=row["rng_state_json"],
            proposals_json=row["proposals_json"],
            metrics_json=row["metrics_json"],
            created_at=row["created_at"],
            checkpoint_id=row["checkpoint_id"],
        )


# ─────────────────────────────────────────────
# Store principal
# ─────────────────────────────────────────────

class ExperimentStore:
    """Persistencia SQLite para campañas de descubrimiento experimental."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._init_schema()
        return self._conn

    def _init_schema(self):
        conn = self._get_conn()
        conn.executescript(SCHEMA_SQL)
        self._migrate_campaigns(conn)
        conn.commit()

    def _migrate_campaigns(self, conn: sqlite3.Connection) -> None:
        """Añade columnas nuevas a `campaigns` en bases de datos antiguas.

        SQLite no soporta IF NOT EXISTS en ALTER TABLE, así que se inspecciona
        el esquema actual y solo se añaden las columnas que faltan. Esto permite
        abrir campañas creadas antes de la detección de agotamiento sin perder
        información ni reescribir la base completa.
        """
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(campaigns)")}

        for column, col_type in EXHAUSTION_COLUMNS.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE campaigns ADD COLUMN {column} {col_type}")

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    # ── Campañas ────────────────────────────────────────────

    def create_campaign(self, campaign: Campaign) -> None:
        conn = self._get_conn()
        conn.execute(
            """INSERT INTO campaigns 
               (campaign_id, name, created_at, protocol_hash, data_hash, code_version, 
                status, max_evals, evals_done, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (campaign.campaign_id, campaign.name, campaign.created_at,
             campaign.protocol_hash, campaign.data_hash, campaign.code_version,
             campaign.status, campaign.max_evals, campaign.evals_done, campaign.notes)
        )
        conn.commit()

    def get_campaign(self, campaign_id: str) -> Campaign | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM campaigns WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        if row is None:
            return None
        return Campaign(**dict(row))

    def update_campaign_status(self, campaign_id: str, status: str) -> None:
        conn = self._get_conn()
        conn.execute(
            "UPDATE campaigns SET status = ? WHERE campaign_id = ?",
            (status, campaign_id)
        )
        conn.commit()

    def increment_evals_done(self, campaign_id: str) -> int:
        conn = self._get_conn()
        conn.execute(
            "UPDATE campaigns SET evals_done = evals_done + 1 WHERE campaign_id = ?",
            (campaign_id,)
        )
        conn.commit()
        row = conn.execute(
            "SELECT evals_done FROM campaigns WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        return row["evals_done"] if row else 0

    # ── Agotamiento del espacio de búsqueda ───────────────────

    def mark_exhausted(self, campaign_id: str, reason: str) -> None:
        """Marca la campaña como agotada y persiste el diagnóstico.

        Idempotente: si ya estaba agotada se conserva el motivo original para
        no sobrescribir la primera explicación verificable del cierre.

        Args:
            campaign_id: ID de la campaña
            reason: Diagnóstico legible (qué se intentó y por qué falló)
        """
        conn = self._get_conn()
        row = conn.execute(
            "SELECT exhausted_at FROM campaigns WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()

        if row is not None and row["exhausted_at"] is not None:
            return  # ya estaba agotada: no sobrescribir el motivo original

        conn.execute(
            """UPDATE campaigns
               SET status = 'exhausted', exhausted_at = ?, exhaustion_reason = ?
               WHERE campaign_id = ?""",
            (time.time(), reason, campaign_id)
        )
        conn.commit()

    def clear_exhaustion(self, campaign_id: str) -> None:
        """Reactiva una campaña agotada (borra el diagnóstico de agotamiento)."""
        conn = self._get_conn()
        conn.execute(
            """UPDATE campaigns
               SET status = 'active', exhausted_at = NULL, exhaustion_reason = NULL
               WHERE campaign_id = ?""",
            (campaign_id,)
        )
        conn.commit()

    def is_exhausted(self, campaign_id: str) -> bool:
        """True si la campaña está marcada como agotada en SQLite."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT status FROM campaigns WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        return row is not None and row["status"] == "exhausted"

    def get_exhaustion_info(self, campaign_id: str) -> dict[str, Any]:
        """Devuelve el diagnóstico de agotamiento persistido de una campaña."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT status, exhausted_at, exhaustion_reason FROM campaigns "
            "WHERE campaign_id = ?",
            (campaign_id,)
        ).fetchone()

        if row is None:
            return {"exhausted": False, "status": None,
                    "exhausted_at": None, "reason": None}

        return {
            "exhausted": row["status"] == "exhausted",
            "status": row["status"],
            "exhausted_at": row["exhausted_at"],
            "reason": row["exhaustion_reason"],
        }

    # ── Configuraciones ─────────────────────────────────────

    def save_config(self, config: Config) -> None:
        conn = self._get_conn()
        conn.execute(
            """INSERT OR IGNORE INTO configs 
               (config_hash, spec_json, config_id, parent_hash, mutation_operator, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (config.config_hash, config.spec_json, config.config_id,
             config.parent_hash, config.mutation_operator, config.created_at)
        )
        conn.commit()

    def get_config(self, config_hash: str) -> Config | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM configs WHERE config_hash = ?", (config_hash,)
        ).fetchone()
        if row is None:
            return None
        return Config(**dict(row))

    def get_all_configs(self, campaign_id: str | None = None) -> list[Config]:
        conn = self._get_conn()
        # Si se pasa campaign_id, filtrar por evaluaciones de esa campaña
        if campaign_id:
            rows = conn.execute(
                """SELECT DISTINCT c.* FROM configs c
                   JOIN evaluations e ON c.config_hash = e.config_hash
                   WHERE e.campaign_id = ?""", (campaign_id,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM configs").fetchall()
        return [Config(**dict(row)) for row in rows]

    # ── Ventanas ────────────────────────────────────────────

    def save_window(self, window: Window) -> None:
        conn = self._get_conn()
        conn.execute(
            """INSERT OR IGNORE INTO windows 
               (window_id, campaign_id, start_date, end_date, train_start_date, 
                train_end_date, is_development, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (window.window_id, window.campaign_id, window.start_date, window.end_date,
             window.train_start_date, window.train_end_date, window.is_development,
             window.created_at)
        )
        conn.commit()

    def get_windows(self, campaign_id: str) -> list[Window]:
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM windows WHERE campaign_id = ? ORDER BY start_date",
            (campaign_id,)
        ).fetchall()
        return [Window(**dict(row)) for row in rows]

    # ── Evaluaciones ────────────────────────────────────────

    def create_evaluation(self, eval_: Evaluation) -> None:
        conn = self._get_conn()
        conn.execute(
            """INSERT OR IGNORE INTO evaluations 
               (campaign_id, config_hash, window_id, protocol_hash, seed, status)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (eval_.campaign_id, eval_.config_hash, eval_.window_id,
             eval_.protocol_hash, eval_.seed, eval_.status)
        )
        conn.commit()

    def get_pending_evaluations(self, campaign_id: str, limit: int = 100) -> list[Evaluation]:
        conn = self._get_conn()
        rows = conn.execute(
            """SELECT * FROM evaluations 
               WHERE campaign_id = ? AND status = 'pending'
               ORDER BY eval_id
               LIMIT ?""",
            (campaign_id, limit)
        ).fetchall()
        return [Evaluation.from_row(row) for row in rows]

    def mark_evaluation_running(self, eval_id: int) -> None:
        conn = self._get_conn()
        conn.execute(
            """UPDATE evaluations 
               SET status = 'running', started_at = ?
               WHERE eval_id = ?""",
            (time.time(), eval_id)
        )
        conn.commit()

    def mark_evaluation_completed(self, eval_id: int, result_json: str) -> None:
        conn = self._get_conn()
        now = time.time()
        row = conn.execute(
            "SELECT started_at FROM evaluations WHERE eval_id = ?", (eval_id,)
        ).fetchone()
        duration = now - row["started_at"] if row and row["started_at"] else None

        conn.execute(
            """UPDATE evaluations 
               SET status = 'completed', finished_at = ?, duration_seconds = ?, result_json = ?
               WHERE eval_id = ?""",
            (now, duration, result_json, eval_id)
        )
        conn.commit()

    def mark_evaluation_failed(self, eval_id: int, error_message: str) -> None:
        conn = self._get_conn()
        now = time.time()
        row = conn.execute(
            "SELECT started_at FROM evaluations WHERE eval_id = ?", (eval_id,)
        ).fetchone()
        duration = now - row["started_at"] if row and row["started_at"] else None

        conn.execute(
            """UPDATE evaluations 
               SET status = 'failed', finished_at = ?, duration_seconds = ?, error_message = ?
               WHERE eval_id = ?""",
            (now, duration, error_message, eval_id)
        )
        conn.commit()

    def get_evaluation(self, campaign_id: str, config_hash: str, window_id: str,
                       protocol_hash: str, seed: int = 0) -> Evaluation | None:
        conn = self._get_conn()
        row = conn.execute(
            """SELECT * FROM evaluations 
               WHERE campaign_id = ? AND config_hash = ? AND window_id = ? 
                 AND protocol_hash = ? AND seed = ?""",
            (campaign_id, config_hash, window_id, protocol_hash, seed)
        ).fetchone()
        if row is None:
            return None
        return Evaluation.from_row(row)

    def get_completed_evaluations(self, campaign_id: str) -> list[Evaluation]:
        conn = self._get_conn()
        rows = conn.execute(
            """SELECT * FROM evaluations 
               WHERE campaign_id = ? AND status = 'completed'""",
            (campaign_id,)
        ).fetchall()
        return [Evaluation.from_row(row) for row in rows]

    def get_failed_evaluations(self, campaign_id: str) -> list[Evaluation]:
        conn = self._get_conn()
        rows = conn.execute(
            """SELECT * FROM evaluations 
               WHERE campaign_id = ? AND status = 'failed'""",
            (campaign_id,)
        ).fetchall()
        return [Evaluation.from_row(row) for row in rows]

    def count_completed_evaluations(self, campaign_id: str,
                                    seed_before: int | None = None) -> int:
        """Número de evaluaciones completadas de una campaña (fuente de verdad).

        El contador `campaigns.evals_done` es una caché conveniente para el
        reporting, pero las decisiones de presupuesto se basan en este COUNT:
        sobrevive a interrupciones aunque el proceso muera antes de incrementarlo.

        Args:
            campaign_id: ID de la campaña
            seed_before: Si se indica, cuenta solo evaluaciones con seed estrictamente
                menor (útil para saber cuántas llevaban antes de una generación).
        """
        conn = self._get_conn()
        if seed_before is None:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM evaluations "
                "WHERE campaign_id = ? AND status = 'completed'",
                (campaign_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM evaluations "
                "WHERE campaign_id = ? AND status = 'completed' AND seed < ?",
                (campaign_id, seed_before)
            ).fetchone()
        return row["n"]

    # ── Aperturas prospectivas ──────────────────────────────

    def open_prospective_period(self, campaign_id: str, config_hash: str,
                                metric: str, horizon_days: int | None = None,
                                benchmark_config_hash: str | None = None) -> int:
        conn = self._get_conn()
        cursor = conn.execute(
            """INSERT INTO prospective_opens 
               (campaign_id, config_hash, benchmark_config_hash, opened_at, metric, 
                horizon_days, status)
               VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
            (campaign_id, config_hash, benchmark_config_hash, time.time(),
             metric, horizon_days)
        )
        conn.commit()
        return cursor.lastrowid

    def get_prospective_opens(self, campaign_id: str) -> list[dict]:
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM prospective_opens WHERE campaign_id = ?", (campaign_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    # ── Checkpoints del generador adaptativo ────────────────

    def save_checkpoint(self, checkpoint: GenerationCheckpoint) -> int:
        """Guarda un checkpoint del estado del generador.
        
        Args:
            checkpoint: Checkpoint a guardar
            
        Returns:
            ID del checkpoint insertado
        """
        conn = self._get_conn()
        cursor = conn.execute(
            """INSERT OR REPLACE INTO generation_checkpoints 
               (campaign_id, generation, seed, rng_state_json, proposals_json, 
                metrics_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (checkpoint.campaign_id, checkpoint.generation, checkpoint.seed,
             checkpoint.rng_state_json, checkpoint.proposals_json,
             checkpoint.metrics_json, checkpoint.created_at or time.time())
        )
        conn.commit()
        return cursor.lastrowid

    def load_checkpoint(self, campaign_id: str, generation: int) -> GenerationCheckpoint | None:
        """Carga un checkpoint específico de una generación.
        
        Args:
            campaign_id: ID de la campaña
            generation: Número de generación
            
        Returns:
            Checkpoint o None si no existe
        """
        conn = self._get_conn()
        row = conn.execute(
            """SELECT * FROM generation_checkpoints 
               WHERE campaign_id = ? AND generation = ?""",
            (campaign_id, generation)
        ).fetchone()
        
        if row is None:
            return None
        
        return GenerationCheckpoint.from_row(row)

    def get_latest_checkpoint(self, campaign_id: str) -> GenerationCheckpoint | None:
        """Obtiene el último checkpoint disponible de una campaña.
        
        Args:
            campaign_id: ID de la campaña
            
        Returns:
            Checkpoint más reciente o None si no hay checkpoints
        """
        conn = self._get_conn()
        row = conn.execute(
            """SELECT * FROM generation_checkpoints 
               WHERE campaign_id = ? 
               ORDER BY generation DESC 
               LIMIT 1""",
            (campaign_id,)
        ).fetchone()
        
        if row is None:
            return None
        
        return GenerationCheckpoint.from_row(row)

    def get_all_checkpoints(self, campaign_id: str) -> list[GenerationCheckpoint]:
        """Obtiene todos los checkpoints de una campaña ordenados por generación.
        
        Args:
            campaign_id: ID de la campaña
            
        Returns:
            Lista de checkpoints ordenados ascendente por generation
        """
        conn = self._get_conn()
        rows = conn.execute(
            """SELECT * FROM generation_checkpoints 
               WHERE campaign_id = ? 
               ORDER BY generation ASC""",
            (campaign_id,)
        ).fetchall()
        
        return [GenerationCheckpoint.from_row(row) for row in rows]

    # ── Utilidades ──────────────────────────────────────────

    def get_stats(self, campaign_id: str) -> dict[str, Any]:
        """Estadísticas generales de una campaña."""
        conn = self._get_conn()

        total = conn.execute(
            "SELECT COUNT(*) as n FROM evaluations WHERE campaign_id = ?",
            (campaign_id,)
        ).fetchone()["n"]

        completed = conn.execute(
            "SELECT COUNT(*) as n FROM evaluations WHERE campaign_id = ? AND status = 'completed'",
            (campaign_id,)
        ).fetchone()["n"]

        failed = conn.execute(
            "SELECT COUNT(*) as n FROM evaluations WHERE campaign_id = ? AND status = 'failed'",
            (campaign_id,)
        ).fetchone()["n"]

        pending = conn.execute(
            "SELECT COUNT(*) as n FROM evaluations WHERE campaign_id = ? AND status = 'pending'",
            (campaign_id,)
        ).fetchone()["n"]

        unique_configs = conn.execute(
            """SELECT COUNT(DISTINCT config_hash) as n FROM evaluations 
               WHERE campaign_id = ?""",
            (campaign_id,)
        ).fetchone()["n"]

        campaign_row = conn.execute(
            "SELECT evals_done, status FROM campaigns WHERE campaign_id = ?",
            (campaign_id,)
        ).fetchone()

        return {
            "total_evaluations": total,
            "completed": completed,
            "failed": failed,
            "pending": pending,
            "unique_configs": unique_configs,
            # Contador de la campaña y su estado: el modo continuo los usa para
            # decidir si aún puede gastar evaluaciones.
            "evals_done": campaign_row["evals_done"] if campaign_row else 0,
            "status": campaign_row["status"] if campaign_row else None,
        }


# ─────────────────────────────────────────────
# Helpers para hashes deterministas
# ─────────────────────────────────────────────

def compute_protocol_hash(protocol: dict[str, Any]) -> str:
    """Hash SHA-256 del protocolo (costos, sizing, fechas, etc.)."""
    canon = json.dumps(protocol, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


def compute_data_hash(data_path: str) -> str:
    """Hash SHA-256 del archivo de datos."""
    h = hashlib.sha256()
    with open(data_path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def compute_code_version() -> str:
    """Versión efectiva del código (hash de los archivos principales)."""
    import os

    files_to_hash = [
        "comparison_env.py",
        "strategy_spec.py",
        "experiment_store.py",
        "research.py",
    ]

    h = hashlib.sha256()
    base_dir = Path(__file__).parent

    for fname in files_to_hash:
        fpath = base_dir / fname
        if fpath.exists():
            with open(fpath, "rb") as f:
                h.update(f.read())

    return h.hexdigest()[:16]