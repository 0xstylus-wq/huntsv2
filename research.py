#!/usr/bin/env python3
"""
╔═══════════════════════════════════════════════════════════════╗
║  RESEARCH - CLI para campañas de descubrimiento experimental ║
║                                                               ║
║  Uso:                                                         ║
║    python research.py run --campaign spy_daily_v1 --max-evals 20   ║
║    python research.py resume --campaign spy_daily_v1 --max-evals 20 ║
║    python research.py report --campaign spy_daily_v1                ║
╚══════════════════════════════════════════════════════════════╝

Una evaluación = una configuración en una ventana bajo un protocolo concreto.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from comparison_env import (
    CASH, LONG, ComparisonEnv, StopConfig, compute_metrics, csv_sha256,
    load_and_validate, make_walk_forward_folds,
)
from experiment_store import (
    Campaign, Config, Evaluation, ExperimentStore, Window,
    compute_code_version, compute_data_hash, compute_protocol_hash,
)
from strategy_spec import (
    canonical_spec_id, generate_grid, grid_config_id, run_spec_on_data,
    validate_spec,
)


# ─────────────────────────────────────────────
# Protocolo experimental (fijo para esta campaña)
# ─────────────────────────────────────────────

PROTOCOL = {
    "initial_capital": 10_000.0,
    "entry_fraction": 0.95,
    "cost_bps": 10.0,
    "slippage_bps": 0.0,  # deslizamiento explícito (0 por ahora)
    "first_test_year": 2016,
    "end_year": 2025,
    "train_years": 3,
}

# Semilla fija del generador adaptativo del modo continuo. Las evaluaciones que
# produce la generación j llevan seed = GENERATOR_SEED + j; eso permite recortar
# la evidencia por generaciones al reanudar tras una interrupción.
GENERATOR_SEED = 42

# Rutas en tiempo de ejecución (la CLI las sobrescribe con --db/--data).
_runtime_config: dict[str, str] = {
    "db_path": "data/research.db",
    "data_path": "data/spy_ohlcv_adjusted_2016_2025.csv",
}


class ZeroWindowError(ValueError):
    """La campaña no puede crear ninguna ventana evaluable con los datos dados."""

    def __init__(self, message: str, suggestions: list[str]):
        super().__init__(message)
        self.suggestions = suggestions

    def full_message(self) -> str:
        lines = [str(self), ""]
        lines.append("Posibles soluciones:")
        for s in self.suggestions:
            lines.append(f"  - {s}")
        return "\n".join(lines)


def get_data_path() -> str:
    """Ruta al snapshot OHLCV con volumen (configurable vía CLI o configure_paths)."""
    return _runtime_config["data_path"]


def get_db_path() -> str:
    """Ruta a la base de datos SQLite (configurable vía CLI o configure_paths)."""
    return _runtime_config["db_path"]


def configure_paths(db_path: str | None = None, data_path: str | None = None) -> None:
    """Fija las rutas de BD y datos usadas por el resto del módulo.

    Permite que la CLI (--db/--data) y reproduce_campaign.py trabajen sobre
    bases de datos y snapshots alternativos sin cambiar el comportamiento
    por defecto (`data/research.db` + snapshot SPY 2016-2025).
    """
    if db_path:
        _runtime_config["db_path"] = str(db_path)
    if data_path:
        _runtime_config["data_path"] = str(data_path)


def load_data_with_volume(path: str) -> pd.DataFrame:
    """Carga datos OHLCV conservando la columna Volume."""
    df = load_and_validate(path, keep_volume=True)

    # Verificar que Volume está presente
    if "Volume" not in df.columns:
        raise ValueError(f"El archivo {path} no tiene columna Volume")

    return df


# ─────────────────────────────────────────────
# Inicialización de campaña
# ─────────────────────────────────────────────

def init_campaign(store: ExperimentStore, campaign_id: str, name: str) -> Campaign:
    """Inicializa una campaña nueva con grilla completa y ventanas walk-forward.

    Falla ANTES de tocar la base si los datos no cubren el rango del protocolo
    (cero ventanas): levanta `ZeroWindowError` con diagnóstico y soluciones.
    """

    data_path = get_data_path()
    data_hash = compute_data_hash(data_path)
    protocol_hash = compute_protocol_hash(PROTOCOL)
    code_version = compute_code_version()

    # Cargar datos y calcular las ventanas ANTES de crear nada: si no hay ni una
    # ventana posible, la campaña no debe existir a medias en SQLite.
    data = load_data_with_volume(data_path)
    folds = make_walk_forward_folds(
        data, 
        first_test_year=PROTOCOL["first_test_year"],
        end=f"{PROTOCOL['end_year']}-12-31",
        train_years=PROTOCOL["train_years"],
    )

    if not folds:
        raise ZeroWindowError(
            f"La campaña '{campaign_id}' no puede inicializarse: el snapshot de datos "
            f"'{data_path}' ({len(data)} sesiones, "
            f"{data.index[0].date()} → {data.index[-1].date()}) no cubre el rango del "
            f"protocolo (test {PROTOCOL['first_test_year']}-{PROTOCOL['end_year']} con "
            f"{PROTOCOL['train_years']} años de calentamiento previos). "
            f"Resultado: 0 ventanas walk-forward y 0 evaluaciones posibles.",
            suggestions=[
                "Usar un snapshot OHLCV que cubra al menos "
                f"{PROTOCOL['first_test_year'] - PROTOCOL['train_years']}-01-01 → "
                f"{PROTOCOL['end_year']}-12-31 (ej. data/spy_ohlcv_adjusted_2016_2025.csv).",
                "Regenerar los datos con `python reproduce_campaign.py --campaign <id>` "
                "(descarga SPY vía yfinance si falta el CSV).",
                "Ajustar PROTOCOL['first_test_year']/'end_year'/'train_years' al rango real "
                "de los datos y borrar la base anterior (el protocol_hash cambia).",
            ],
        )

    campaign = Campaign(
        campaign_id=campaign_id,
        name=name,
        created_at=time.time(),
        protocol_hash=protocol_hash,
        data_hash=data_hash,
        code_version=code_version,
        status="active",
        max_evals=None,  # sin límite por defecto
        notes=f"Primera grilla: {len(generate_grid())} configuraciones × ventanas walk-forward",
    )

    store.create_campaign(campaign)

    # Generar y guardar las 100 configuraciones de la grilla
    grid = generate_grid()
    for spec in grid:
        config_hash = canonical_spec_id(spec)
        config = Config(
            config_hash=config_hash,
            spec_json=json.dumps(spec, sort_keys=True),
            config_id=grid_config_id(spec),
            created_at=time.time(),
        )
        store.save_config(config)

    for fold in folds:
        year = fold["year"]
        window_id = f"wf_{year}"

        # Ventana de test (el año completo)
        test_start = fold["test"].index[0]
        test_end = fold["test"].index[-1]

        # Ventana de train (3 años previos, con calentamiento)
        train_block = fold["train"]
        train_start = train_block.index[0]
        train_end = train_block.index[-1]

        window = Window(
            window_id=window_id,
            campaign_id=campaign_id,
            start_date=str(test_start.date()),
            end_date=str(test_end.date()),
            train_start_date=str(train_start.date()),
            train_end_date=str(train_end.date()),
            is_development=1,  # todas son de desarrollo por ahora
            created_at=time.time(),
        )
        store.save_window(window)

    # Crear evaluaciones pendientes: cada config × cada ventana
    configs = store.get_all_configs()
    windows = store.get_windows(campaign_id)

    for config in configs:
        for window in windows:
            eval_ = Evaluation(
                campaign_id=campaign_id,
                config_hash=config.config_hash,
                window_id=window.window_id,
                protocol_hash=protocol_hash,
                seed=0,
                status="pending",
            )
            store.create_evaluation(eval_)

    print(f"✅ Campaña '{campaign_id}' inicializada:")
    print(f"   - {len(configs)} configuraciones")
    print(f"   - {len(windows)} ventanas walk-forward")
    print(f"   - {len(configs) * len(windows)} evaluaciones pendientes")

    return campaign


# ─────────────────────────────────────────────
# Ejecución de evaluaciones
# ─────────────────────────────────────────────

def run_evaluations(store: ExperimentStore, campaign_id: str, max_evals: int) -> int:
    """Ejecuta hasta `max_evals` evaluaciones pendientes.

    Returns: número de evaluaciones ejecutadas.
    """
    campaign = store.get_campaign(campaign_id)
    if campaign is None:
        raise ValueError(f"Campaña '{campaign_id}' no existe")

    if campaign.status != "active":
        print(f"⚠️  Campaña '{campaign_id}' está en estado '{campaign.status}', no se ejecutará")
        return 0

    # Obtener evaluaciones pendientes
    pending = store.get_pending_evaluations(campaign_id, limit=max_evals)

    if not pending:
        windows = store.get_windows(campaign_id)
        stats_now = store.get_stats(campaign_id)
        if not windows and stats_now["total_evaluations"] == 0:
            raise ZeroWindowError(
                f"La campaña '{campaign_id}' no tiene ninguna ventana ni evaluación. "
                f"No se puede ejecutar nada.",
                suggestions=[
                    "Reinicializar la campaña con datos que cubran el protocolo: "
                    "`python research.py run --campaign <id> --max-evals N` sobre una BD nueva.",
                    "Verificar la cobertura temporal del snapshot OHLCV "
                    f"({get_data_path()}) frente a PROTOCOL (test {PROTOCOL['first_test_year']}-"
                    f"{PROTOCOL['end_year']}, train {PROTOCOL['train_years']} años).",
                ],
            )
        print(f"✅ Espacio agotado: no hay evaluaciones pendientes en '{campaign_id}'")
        store.update_campaign_status(campaign_id, "exhausted")
        return 0

    print(f"🔄 Ejecutando {len(pending)} evaluaciones (máximo {max_evals})...")

    # Cargar datos una sola vez
    data_path = get_data_path()
    full_data = load_data_with_volume(data_path)

    executed = 0
    for eval_ in pending:
        # Marcar como running
        conn = store._get_conn()
        row = conn.execute(
            "SELECT eval_id FROM evaluations WHERE campaign_id = ? AND config_hash = ? "
            "AND window_id = ? AND protocol_hash = ? AND seed = ?",
            (eval_.campaign_id, eval_.config_hash, eval_.window_id,
             eval_.protocol_hash, eval_.seed)
        ).fetchone()

        if row is None:
            continue

        eval_db_id = row["eval_id"]
        store.mark_evaluation_running(eval_db_id)

        try:
            # Obtener configuración y ventana
            config = store.get_config(eval_.config_hash)
            if config is None:
                raise ValueError(f"Config {eval_.config_hash} no encontrada")

            spec = json.loads(config.spec_json)

            # Validar especificación antes de ejecutar
            errors = validate_spec(spec)
            if errors:
                raise ValueError(f"Especificación inválida: {errors}")

            # Obtener ventana y preparar datos
            windows = store.get_windows(campaign_id)
            window = next((w for w in windows if w.window_id == eval_.window_id), None)
            if window is None:
                raise ValueError(f"Ventana {eval_.window_id} no encontrada")

            # Slice de datos para esta ventana (con calentamiento desde train)
            test_data = full_data.loc[window.start_date:window.end_date]

            if len(test_data) == 0:
                raise ValueError(f"Ventana {eval_.window_id} sin datos")

            # Ejecutar la estrategia
            result = run_spec_on_data(
                spec, test_data,
                cost_bps=PROTOCOL["cost_bps"],
                initial_capital=PROTOCOL["initial_capital"],
            )

            # Guardar resultado e incrementar el contador de inmediato: si el
            # proceso muere a mitad, el presupuesto ya refleja lo completado.
            store.mark_evaluation_completed(eval_db_id, json.dumps(result))
            store.increment_evals_done(campaign_id)
            executed += 1

            if executed % 10 == 0:
                print(f"   ... {executed}/{len(pending)} completadas")

        except Exception as e:
            # Guardar error con razón
            store.mark_evaluation_failed(eval_db_id, str(e))
            print(f"   ❌ Error en eval {eval_db_id}: {e}")

    print(f"✅ Ejecutadas {executed} evaluaciones")

    return executed


# ─────────────────────────────────────────────
# Modo continuo: generaciones encadenadas con generador adaptativo
# ─────────────────────────────────────────────

WINDOW_ALL_ID = "window_all"


def ensure_continuous_campaign(store: ExperimentStore, campaign_id: str,
                               data: pd.DataFrame | None = None) -> Campaign:
    """Garantiza que la campaña y su ventana `window_all` existen; las crea si faltan.

    Corrige el defecto #3 del RUNBOOK: antes de este helper, `continuous` exigía
    una campaña y una ventana creadas a mano en SQLite (si no, FOREIGN KEY
    constraint failed). Ahora la CLI las auto-crea.

    Si la campaña ya existe, verifica que su protocolo y sus datos coincidan con
    los actuales (reproducibilidad): un `data_hash` distinto significa que el
    snapshot cambió desde la creación y los resultados no son comparables.

    Args:
        store: Store persistente
        campaign_id: ID de la campaña
        data: Datos OHLCV ya cargados (opcional; si no, se carga del snapshot)

    Returns:
        La Campaign existente o recién creada.
    """
    data_path = get_data_path()
    protocol_hash = compute_protocol_hash(PROTOCOL)
    data_hash = compute_data_hash(data_path)

    campaign = store.get_campaign(campaign_id)

    if campaign is None:
        if data is None:
            data = load_data_with_volume(data_path)
        start_date = str(data.index[0].date())
        end_date = str(data.index[-1].date())

        campaign = Campaign(
            campaign_id=campaign_id,
            name=f"Búsqueda adaptativa {campaign_id}",
            created_at=time.time(),
            protocol_hash=protocol_hash,
            data_hash=data_hash,
            code_version=compute_code_version(),
            status="active",
            notes=f"Creada automáticamente por el modo continuo; ventana {WINDOW_ALL_ID} "
                  f"{start_date} → {end_date}",
        )
        store.create_campaign(campaign)
        store.save_window(Window(
            window_id=WINDOW_ALL_ID,
            campaign_id=campaign_id,
            start_date=start_date,
            end_date=end_date,
            created_at=time.time(),
        ))
        print(f"🆕 Campaña '{campaign_id}' creada automáticamente con ventana "
              f"'{WINDOW_ALL_ID}' ({start_date} → {end_date})")
        return campaign

    # Campaña existente: puerta de reproducibilidad antes de gastar evaluaciones.
    if campaign.protocol_hash != protocol_hash:
        raise ValueError(
            f"La campaña '{campaign_id}' se creó con otro protocolo "
            f"(hash {campaign.protocol_hash} ≠ {protocol_hash}). Los resultados no "
            f"son comparables. Usa un --campaign nuevo o borra la base de datos."
        )
    if campaign.data_hash != data_hash:
        raise ValueError(
            f"La campaña '{campaign_id}' se creó con otros datos "
            f"(data_hash {campaign.data_hash} ≠ {data_hash} del snapshot actual "
            f"'{data_path}'). El snapshot cambió desde la creación de la campaña y "
            f"las evaluaciones no serían reproducibles. Usa un --campaign nuevo o "
            f"restaura el snapshot original."
        )

    # Asegurar la ventana window_all (p.ej. campañas de grilla reutilizadas).
    windows = store.get_windows(campaign_id)
    if not any(w.window_id == WINDOW_ALL_ID for w in windows):
        if data is None:
            data = load_data_with_volume(data_path)
        start_date = str(data.index[0].date())
        end_date = str(data.index[-1].date())
        store.save_window(Window(
            window_id=WINDOW_ALL_ID,
            campaign_id=campaign_id,
            start_date=start_date,
            end_date=end_date,
            created_at=time.time(),
        ))
        print(f"🆕 Ventana '{WINDOW_ALL_ID}' creada automáticamente "
              f"({start_date} → {end_date}) para la campaña existente")

    return campaign


def _proposal_is_completed(store: ExperimentStore, campaign_id: str,
                           proposal_dict: dict, protocol_hash: str) -> bool:
    """True si una propuesta del checkpoint ya tiene evaluación completada."""
    config_hash = canonical_spec_id(proposal_dict["child_spec"])
    eval_ = store.get_evaluation(
        campaign_id, config_hash, WINDOW_ALL_ID, protocol_hash, proposal_dict["seed"]
    )
    return eval_ is not None and eval_.status == "completed"


def _proposal_from_checkpoint(proposal_dict: dict):
    """Reconstruye el objeto de propuesta guardado en un checkpoint.

    El bucle de evaluación solo usa child_spec, parent_config_hash,
    modification_type, seed y single_change; todos están serializados.
    """
    from types import SimpleNamespace
    return SimpleNamespace(**proposal_dict)


def run_continuous(store: ExperimentStore, campaign_id: str,
                   max_generations: int = 5, max_evals: int = 100,
                   time_limit_hours: float = 2.0) -> dict[str, Any]:
    """Ejecuta generaciones encadenadas con el generador adaptativo.

    Definición explícita de presupuesto (arregla el defecto #2 del RUNBOOK):
    **una evaluación** es una combinación (config × ventana) bajo un protocolo y
    una semilla concretos; el presupuesto `--max-evals` cuenta solo las
    evaluaciones con estado 'completed' de la campaña, se persiste en SQLite y
    sobrevive entre invocaciones. Las evaluaciones fallidas no consumen
    presupuesto (quedan registradas por separado).

    Reproducibilidad tras interrupción: cada generación guarda su checkpoint
    INMEDIATAMENTE después de generar las propuestas y ANTES de evaluar. Al
    reanudar, la última generación con evaluaciones incompletas se retoma con
    sus propuestas guardadas (sin regenerar), y cualquier generación que deba
    regenerarse usa un recorte de evidencia por seed (`evidence_before_seed`)
    para ver exactamente la misma evidencia que una ejecución continua en ese
    punto. Resultado: interrumpir a mitad de generación + reanudar produce las
    mismas evaluaciones (configs, padres, fills y métricas) que una corrida
    continua con el mismo comando.

    Returns:
        Diccionario resumen: generations_completed, evals_done, status, exhausted.
    """
    from adaptive_generator import AdaptiveGenerator

    print("=" * 72)
    print("  MODO CONTINUO - GENERACIONES ENCADENADAS")
    print("=" * 72)
    print(f"Campaña: {campaign_id}")
    print(f"Máximo de generaciones: {max_generations}")
    print(f"Presupuesto de evaluaciones completadas: {max_evals}")
    print(f"Límite de tiempo: {time_limit_hours} horas")
    print()

    # Verificar si la campaña ya está agotada (puerta de entrada: no gastar nada).
    if store.is_exhausted(campaign_id):
        print("⚠️  CAMPAÑA AGOTADA - El espacio de búsqueda se ha exhausto")
        print("   No se generarán más propuestas ni evaluaciones.")
        return {"generations_completed": 0, "evals_done": 0,
                "status": "exhausted", "exhausted": True}

    exhaustion = store.get_exhaustion_info(campaign_id)
    if exhaustion["exhausted"]:
        print("🛑 Espacio de búsqueda AGOTADO (estado persistido en SQLite)")
        print(f"   Detectado: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(exhaustion['exhausted_at']))}")
        if exhaustion["reason"]:
            print(f"   Motivo: {exhaustion['reason']}")
        print("   No se ejecutará ninguna evaluación.")
        return {"generations_completed": 0, "evals_done": 0,
                "status": "exhausted", "exhausted": True}

    # Auto-creación de campaña + ventana (defecto #3 corregido).
    campaign = ensure_continuous_campaign(store, campaign_id)

    protocol_hash = compute_protocol_hash(PROTOCOL)

    # Cargar los datos una sola vez para todas las generaciones.
    data_path = get_data_path()
    data = load_data_with_volume(data_path)

    generator = AdaptiveGenerator(store, seed=GENERATOR_SEED)

    # ── Reanudación desde checkpoint ─────────────────────────────
    last_checkpoint_gen = generator.get_last_generation_with_checkpoint(campaign_id)
    reuse_generation: int | None = None
    reuse_proposals: list[dict] = []

    if last_checkpoint_gen is not None:
        print(f"📂 Checkpoint encontrado en generación {last_checkpoint_gen + 1}")
        generator.restore_rng_state(campaign_id, last_checkpoint_gen)
        checkpoint = store.load_checkpoint(campaign_id, last_checkpoint_gen)
        ckpt_proposals = json.loads(checkpoint.proposals_json) if checkpoint else []

        incomplete = [p for p in ckpt_proposals
                      if not _proposal_is_completed(store, campaign_id, p, protocol_hash)]

        if incomplete and ckpt_proposals:
            # La generación se interrumpió a mitad: reentrar con las propuestas
            # guardadas (el RNG restaurado ya está en el estado posterior a su
            # generación, así que no hace falta regenerar nada).
            reuse_generation = last_checkpoint_gen
            reuse_proposals = ckpt_proposals
            generation = last_checkpoint_gen
            print(f"   ⏯  Generación {last_checkpoint_gen + 1} incompleta "
                  f"({len(incomplete)}/{len(ckpt_proposals)} propuestas pendientes): "
                  f"se retoma con sus propuestas guardadas")
        else:
            generation = last_checkpoint_gen + 1
            print(f"   ✅ Estado del RNG restaurado correctamente; "
                  f"continuando desde la generación {generation + 1}")
    else:
        print("🆕 Iniciando nueva búsqueda desde generación 1")
        generation = 0

    start_time = time.time()
    exhausted = False

    try:
        while generation < max_generations:
            # Verificar límite de tiempo
            elapsed_hours = (time.time() - start_time) / 3600.0
            if elapsed_hours >= time_limit_hours:
                print(f"\n⏱️  Límite de tiempo alcanzado ({time_limit_hours}h)")
                break

            # Verificar presupuesto de evaluaciones completadas (fuente de verdad:
            # COUNT sobre la tabla, no el contador en caché de la campaña).
            completed_total = store.count_completed_evaluations(campaign_id)
            if completed_total >= max_evals:
                print(f"\n💰 Presupuesto de evaluaciones alcanzado ({max_evals})")
                break

            # Verificar agotamiento del espacio antes de cada generación.
            if store.is_exhausted(campaign_id):
                info = store.get_exhaustion_info(campaign_id)
                print(f"\n🛑 Espacio de búsqueda agotado: {info['reason']}")
                exhausted = True
                break

            print(f"\n{'='*72}")
            print(f"GENERACIÓN {generation + 1}/{max_generations}")
            print(f"{'='*72}")
            print(f"Evaluaciones completadas: {completed_total}/{max_evals}")
            print(f"Tiempo transcurrido: {elapsed_hours:.2f}h/{time_limit_hours}h")

            if reuse_generation is not None and generation == reuse_generation:
                # Retomar la generación interrumpida con sus propuestas guardadas.
                proposals = [_proposal_from_checkpoint(p) for p in reuse_proposals]
                reuse_generation = None  # se consume; el resto regenera normalmente
                print(f"\n♻️  Reutilizando {len(proposals)} propuestas del checkpoint "
                      f"(generación {generation + 1})")
            else:
                # Presupuesto de la generación: lo que quedaba antes de esta
                # generación (por seed), igual que en una corrida continua.
                completed_before_gen = store.count_completed_evaluations(
                    campaign_id, seed_before=GENERATOR_SEED + generation
                )
                remaining_budget = max_evals - completed_before_gen
                batch_size = min(20, remaining_budget)

                print(f"\n🔬 Generando lote de hasta {batch_size} propuestas...")
                # Recorte por seed: una generación regenerada tras interrupción ve
                # exactamente la evidencia que vería una corrida continua (las
                # evaluaciones parciales de su propia generación quedan fuera).
                proposals = generator.propose_batch(
                    campaign_id, generation, batch_size,
                    evidence_before_seed=GENERATOR_SEED + generation,
                )

            if not proposals:
                # propose_batch ya marcó la campaña como agotada si el caso es ese.
                info = store.get_exhaustion_info(campaign_id)
                exhausted = info["exhausted"]

                if exhausted:
                    print(f"\n🛑 Espacio de búsqueda AGOTADO")
                    print(f"   Motivo: {info['reason']}")
                    print("   Se deja de gastar evaluaciones y se sale limpiamente.")
                else:
                    print("\n⚠️  No se pudieron generar propuestas válidas en este lote")
                    print("   La campaña sigue activa; no se marca como agotada.")
                break

            # Checkpoint INMEDIATAMENTE después de generar y ANTES de evaluar:
            # cualquier interrupción posterior deja las propuestas recuperables.
            stats_snapshot = store.get_stats(campaign_id)
            generator.save_generation_state(
                campaign_id=campaign_id,
                generation=generation,
                proposals=proposals,
                metrics={
                    "total_evaluations": stats_snapshot["total_evaluations"],
                    "completed": stats_snapshot["completed"],
                    "failed": stats_snapshot["failed"],
                    "pending": stats_snapshot["pending"],
                    "unique_configs": stats_snapshot["unique_configs"],
                    "batch_size": len(proposals),
                    "checkpoint_phase": "pre_evaluation",
                },
            )

            print(f"✅ Se generaron {len(proposals)} propuestas válidas "
                  f"(checkpoint guardado)")

            # Evaluar cada propuesta (saltando las ya completadas: reanudación idempotente)
            evaluated_count = 0
            skipped_count = 0
            for i, proposal in enumerate(proposals, 1):
                if store.count_completed_evaluations(campaign_id) >= max_evals:
                    print(f"\n⚠️  Presupuesto alcanzado tras {evaluated_count} evaluaciones "
                          f"de esta generación")
                    break

                config_hash = canonical_spec_id(proposal.child_spec)

                # Idempotencia: si esta combinación ya está completada (interrupción
                # previa), no se re-ejecuta ni se vuelve a contar.
                existing_eval = store.get_evaluation(
                    campaign_id, config_hash, WINDOW_ALL_ID, protocol_hash, proposal.seed
                )
                if existing_eval is not None and existing_eval.status == "completed":
                    skipped_count += 1
                    continue

                print(f"\n[{i}/{len(proposals)}] Evaluando propuesta ({proposal.modification_type})...")
                print(f"   Cambio: {proposal.single_change}")

                try:
                    # Ejecutar especificación sobre la ventana completa
                    result = run_spec_on_data(
                        proposal.child_spec,
                        data,
                        cost_bps=PROTOCOL["cost_bps"],
                        initial_capital=PROTOCOL["initial_capital"]
                    )

                    # Guardar configuración si no existe
                    if not store.get_config(config_hash):
                        new_config = Config(
                            config_hash=config_hash,
                            spec_json=json.dumps(proposal.child_spec),
                            config_id=grid_config_id(proposal.child_spec),
                            parent_hash=proposal.parent_config_hash,
                            mutation_operator=proposal.modification_type,
                            created_at=time.time()
                        )
                        store.save_config(new_config)

                    # Registrar la evaluación y escribir su resultado.
                    eval_ = Evaluation(
                        campaign_id=campaign_id,
                        config_hash=config_hash,
                        window_id=WINDOW_ALL_ID,
                        protocol_hash=protocol_hash,
                        seed=proposal.seed,
                        status="completed",
                        result_json=json.dumps(result)
                    )
                    store.create_evaluation(eval_)

                    conn = store._get_conn()
                    row = conn.execute(
                        "SELECT eval_id FROM evaluations WHERE campaign_id = ? "
                        "AND config_hash = ? AND window_id = ? AND protocol_hash = ? "
                        "AND seed = ?",
                        (campaign_id, config_hash, WINDOW_ALL_ID,
                         protocol_hash, proposal.seed)
                    ).fetchone()

                    if row is None:
                        raise ValueError("No se pudo registrar la evaluación")

                    # create_evaluation hace INSERT OR IGNORE sin result_json;
                    # si la combinación ya existía hay que escribir el resultado.
                    store.mark_evaluation_completed(row["eval_id"], json.dumps(result))
                    # Persistir el contador de inmediato (presupuesto crash-safe).
                    store.increment_evals_done(campaign_id)

                    evaluated_count += 1

                    print(f"   ✅ Completada: retorno={result['metrics']['total_return_pct']:.2f}%, "
                          f"trades={result['n_trades']}")

                except Exception as e:
                    print(f"   ❌ Error: {e}")
                    continue

            if skipped_count:
                print(f"\n⏭  {skipped_count} propuestas ya completadas (saltadas, sin re-contar)")

            print(f"\n📊 Generación {generation + 1} completada:")
            print(f"   Evaluaciones nuevas en esta generación: {evaluated_count}")
            final_total = store.count_completed_evaluations(campaign_id)
            print(f"   Total evaluaciones: {final_total}/{max_evals}")

            generation += 1

        # Marcar campaña como completada si se agotó el presupuesto o las generaciones.
        # Si el espacio de búsqueda está agotado, ese estado prevalece sobre 'completed'.
        if exhausted or store.is_exhausted(campaign_id):
            print("\n🛑 Campaña cerrada por AGOTAMIENTO del espacio de búsqueda")
        elif generation >= max_generations or \
                store.count_completed_evaluations(campaign_id) >= max_evals:
            store.update_campaign_status(campaign_id, "completed")
            print(f"\n✅ Campaña completada exitosamente")
        else:
            print(f"\n⏸️  Campaña pausada (interrumpida o límite de tiempo)")

    except KeyboardInterrupt:
        print("\n\n⚠️  Interrumpido por el usuario")
        print("   Relanza el mismo comando para reanudar desde el checkpoint "
              "(las evaluaciones completadas se conservan).")

    finally:
        total_time = (time.time() - start_time) / 3600.0
        stats = store.get_stats(campaign_id)

        print(f"\n{'='*72}")
        print("RESUMEN DE LA EJECUCIÓN")
        print(f"{'='*72}")
        print(f"Generaciones completadas: {generation}/{max_generations}")
        print(f"Evaluaciones totales: {stats['evals_done']}/{max_evals}")
        print(f"Tiempo total: {total_time:.2f} horas")
        print(f"Estado de la campaña: {stats.get('status', 'unknown')}")

        if stats.get("status") == "exhausted":
            info = store.get_exhaustion_info(campaign_id)
            print(f"Espacio agotado: sí ({info['reason']})")

    return {
        "generations_completed": generation,
        "evals_done": store.count_completed_evaluations(campaign_id),
        "status": stats.get("status"),
        "exhausted": store.is_exhausted(campaign_id),
    }


# ─────────────────────────────────────────────
# Reporte de campaña
# ─────────────────────────────────────────────

def generate_report(store: ExperimentStore, campaign_id: str) -> dict[str, Any]:
    """Genera reporte completo de una campaña."""

    campaign = store.get_campaign(campaign_id)
    if campaign is None:
        raise ValueError(f"Campaña '{campaign_id}' no existe")

    stats = store.get_stats(campaign_id)
    configs = store.get_all_configs(campaign_id)
    windows = store.get_windows(campaign_id)
    completed_evals = store.get_completed_evaluations(campaign_id)
    failed_evals = store.get_failed_evaluations(campaign_id)

    # Agrupar resultados por configuración
    results_by_config: dict[str, list[dict]] = {}
    for eval_ in completed_evals:
        if eval_.result_json:
            result = json.loads(eval_.result_json)
            config_hash = eval_.config_hash
            if config_hash not in results_by_config:
                results_by_config[config_hash] = []
            results_by_config[config_hash].append({
                "window_id": eval_.window_id,
                **result,
            })

    # Ranking exploratorio: mejor configuración por mediana de retorno neto
    ranking = []
    for config in configs:
        if config.config_hash not in results_by_config:
            continue

        results = results_by_config[config.config_hash]
        returns = [r["metrics"]["total_return_pct"] for r in results]
        drawdowns = [r["metrics"]["max_drawdown_pct"] for r in results]

        ranking.append({
            "config_id": config.config_id,
            "config_hash": config.config_hash,
            "n_windows": len(results),
            "median_return_pct": float(np.median(returns)) if returns else 0.0,
            "mean_return_pct": float(np.mean(returns)) if returns else 0.0,
            "max_drawdown_pct": float(np.max(drawdowns)) if drawdowns else 0.0,
        })

    ranking.sort(key=lambda x: -x["median_return_pct"])

    report = {
        "campaign_id": campaign_id,
        "name": campaign.name,
        "created_at": campaign.created_at,
        "status": campaign.status,
        "stats": stats,
        "protocol": PROTOCOL,
        "data_hash": campaign.data_hash,
        "code_version": campaign.code_version,
        "n_configs": len(configs),
        "n_windows": len(windows),
        "ranking_exploratorio": ranking[:20],  # top 20
        "failed_evaluations": [
            {
                "config_hash": e.config_hash,
                "window_id": e.window_id,
                "error": e.error_message,
            }
            for e in failed_evals[:10]  # primeras 10 fallidas
        ],
    }

    return report


def print_report(report: dict[str, Any]):
    """Imprime el reporte de forma legible."""

    print("=" * 72)
    print(f"  REPORTE DE CAMPAÑA: {report['campaign_id']}")
    print("=" * 72)

    print(f"\n📊 Estado: {report['status']}")
    print(f"   Creada: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(report['created_at']))}")

    stats = report["stats"]
    print(f"\n📈 Estadísticas:")
    print(f"   Total evaluaciones: {stats['total_evaluations']}")
    print(f"   Completadas:        {stats['completed']}")
    print(f"   Fallidas:           {stats['failed']}")
    print(f"   Pendientes:         {stats['pending']}")
    print(f"   Configs únicas:     {stats['unique_configs']}")

    print(f"\n🏆 Ranking exploratorio (top 10 por mediana de retorno):")
    for i, entry in enumerate(report["ranking_exploratorio"][:10], 1):
        print(f"   {i:2d}. {entry['config_id']:30s} "
              f"mediana={entry['median_return_pct']:+7.2f}% "
              f"media={entry['mean_return_pct']:+7.2f}% "
              f"maxDD={entry['max_drawdown_pct']:6.2f}%")

    if report["failed_evaluations"]:
        print(f"\n❌ Evaluaciones fallidas (primeras {len(report['failed_evaluations'])}):")
        for fail in report["failed_evaluations"]:
            print(f"   - {fail['config_hash']} @ {fail['window_id']}: {fail['error']}")

    print("\n" + "=" * 72)


# ─────────────────────────────────────────────
# Walk-forward selection (selección anual)
# ─────────────────────────────────────────────

def run_walk_forward_selection(store: ExperimentStore, campaign_id: str) -> dict[str, Any]:
    """Ejecuta la selección walk-forward año por año.

    Para cada año de test 2019-2025 (los primeros 3 años se usan como train):
      1. Ordena las configuraciones por mediana del exceso de retorno neto
         frente a buy & hold en los 3 años previos (train).
      2. Desempata por menor drawdown máximo y luego por menor turnover.
      3. Congela el ID elegido antes de evaluar el año siguiente.
      4. Reporta el desempeño anual del procedimiento vs la referencia.

    Returns: diccionario con resultados por año.
    """

    campaign = store.get_campaign(campaign_id)
    if campaign is None:
        raise ValueError(f"Campaña '{campaign_id}' no existe")

    data_path = get_data_path()
    full_data = load_data_with_volume(data_path)

    # Obtener todas las evaluaciones completadas
    completed_evals = store.get_completed_evaluations(campaign_id)

    # Organizar por ventana y configuración
    results_by_window: dict[str, dict[str, dict]] = {}
    for eval_ in completed_evals:
        if eval_.result_json:
            result = json.loads(eval_.result_json)
            if eval_.window_id not in results_by_window:
                results_by_window[eval_.window_id] = {}
            results_by_window[eval_.window_id][eval_.config_hash] = result

    # Obtener ventanas ordenadas por fecha
    windows = store.get_windows(campaign_id)
    windows.sort(key=lambda w: w.start_date)

    selection_results = []

    # Solo evaluar años donde tengamos al menos 3 años de train disponibles
    # Las ventanas empiezan en 2016, así que los primeros evaluables son 2019+
    for window in windows:
        year = int(window.window_id.split("_")[1])

        # Ventanas de train (3 años previos)
        train_window_ids = [
            f"wf_{y}" for y in range(year - PROTOCOL["train_years"], year)
        ]

        # Verificar que tengamos todas las ventanas de train
        available_windows = {w.window_id for w in windows}
        if not all(tw_id in available_windows for tw_id in train_window_ids):
            continue  # Saltar este año, no hay suficiente historial

        # Calcular exceso de retorno vs buy & hold en cada año de train
        config_scores = {}

        # Obtener todas las configs que tienen resultado en la ventana actual
        current_window_configs = results_by_window.get(window.window_id, {})

        for config_hash in current_window_configs.keys():
            # Verificar que esta config tiene resultados en todas las ventanas de train
            has_all_train = all(
                tw_id in results_by_window and config_hash in results_by_window[tw_id]
                for tw_id in train_window_ids
            )

            if not has_all_train:
                continue  # No hay suficientes años de train para esta config

            # Retorno en el año de test
            test_result = current_window_configs[config_hash]
            test_return = test_result["metrics"]["total_return_pct"]

            # Mediana de retornos en los años de train
            train_returns = []
            for tw_id in train_window_ids:
                train_result = results_by_window[tw_id][config_hash]
                train_returns.append(train_result["metrics"]["total_return_pct"])

            median_train_return = float(np.median(train_returns))

            config_scores[config_hash] = {
                "test_return": test_return,
                "median_train_return": median_train_return,
                "excess_return": test_return - median_train_return,
                "max_drawdown": test_result["metrics"]["max_drawdown_pct"],
            }

        if not config_scores:
            continue

        # Ordenar por exceso de retorno (desc), luego menor drawdown, luego menor turnover
        sorted_configs = sorted(
            config_scores.items(),
            key=lambda x: (-x[1]["excess_return"], x[1]["max_drawdown"])
        )

        best_config_hash, best_score = sorted_configs[0]

        # Obtener config_id legible
        config = store.get_config(best_config_hash)
        best_config_id = config.config_id if config else best_config_hash

        selection_results.append({
            "year": year,
            "window_id": window.window_id,
            "selected_config_id": best_config_id,
            "selected_config_hash": best_config_hash,
            "test_return_pct": best_score["test_return"],
            "median_train_return_pct": best_score["median_train_return"],
            "excess_return_pct": best_score["excess_return"],
            "max_drawdown_pct": best_score["max_drawdown"],
        })

    return {
        "campaign_id": campaign_id,
        "selection_results": selection_results,
        "n_years_selected": len(selection_results),
    }


# ─────────────────────────────────────────────
# CLI principal
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Sistema de descubrimiento experimental para estrategias de trading"
    )
    subparsers = parser.add_subparsers(dest="command", help="Comando a ejecutar")

    # run
    run_parser = subparsers.add_parser("run", help="Inicializa y ejecuta una campaña")
    run_parser.add_argument("--campaign", required=True, help="ID de la campaña")
    run_parser.add_argument("--max-evals", type=int, default=20,
                           help="Máximo de evaluaciones a ejecutar (default: 20)")

    # resume
    resume_parser = subparsers.add_parser("resume", help="Reanuda una campaña interrumpida")
    resume_parser.add_argument("--campaign", required=True, help="ID de la campaña")
    resume_parser.add_argument("--max-evals", type=int, default=20,
                              help="Máximo de evaluaciones a ejecutar (default: 20)")

    # report
    report_parser = subparsers.add_parser("report", help="Genera reporte de una campaña")
    report_parser.add_argument("--campaign", required=True, help="ID de la campaña")
    report_parser.add_argument("--output", help="Archivo JSON de salida (opcional)")

    # walk-forward selection
    wf_parser = subparsers.add_parser("walkforward",
                                     help="Ejecuta selección walk-forward año por año")
    wf_parser.add_argument("--campaign", required=True, help="ID de la campaña")
    wf_parser.add_argument("--output", help="Archivo JSON de salida (opcional)")

    # continuous mode - generaciones encadenadas con adaptative generator
    continuous_parser = subparsers.add_parser(
        "continuous",
        help="Ejecuta generaciones encadenadas con el generador adaptativo"
    )
    continuous_parser.add_argument("--campaign", required=True, help="ID de la campaña")
    continuous_parser.add_argument("--max-generations", type=int, default=5,
                                  help="Máximo de generaciones a ejecutar (default: 5)")
    continuous_parser.add_argument("--max-evals", type=int, default=100,
                                  help="Presupuesto de evaluaciones completadas (default: 100)")
    continuous_parser.add_argument("--time-limit", type=float, default=2.0,
                                  help="Límite de tiempo en horas (default: 2.0)")

    # reproduce - campaña reproducible desde clon limpio (delega en reproduce_campaign.py)
    reproduce_parser = subparsers.add_parser(
        "reproduce",
        help="Reproduce una campaña desde un clon limpio: datos, hash y ejecución offline"
    )
    reproduce_parser.add_argument("--campaign", required=True, help="ID de la campaña")
    reproduce_parser.add_argument("--mode", choices=["continuous", "grid"], default="continuous",
                                  help="Modo de campaña (default: continuous)")
    reproduce_parser.add_argument("--max-evals", type=int, default=100,
                                  help="Presupuesto de evaluaciones completadas (default: 100)")
    reproduce_parser.add_argument("--max-generations", type=int, default=5,
                                  help="Máximo de generaciones en modo continuous (default: 5)")
    reproduce_parser.add_argument("--time-limit", type=float, default=2.0,
                                  help="Límite de tiempo en horas (default: 2.0)")
    reproduce_parser.add_argument("--offline", action="store_true",
                                  help="No intentar descargar datos si el CSV falta")

    # Opciones globales (van ANTES del subcomando): research.py --db X run ...
    parser.add_argument("--db", default=None,
                        help=f"Ruta a la base de datos SQLite (default: {_runtime_config['db_path']})")
    parser.add_argument("--data", default=None,
                        help=f"Ruta al snapshot OHLCV CSV (default: {_runtime_config['data_path']})")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    # Configurar rutas antes de abrir nada (--db/--data globales).
    configure_paths(db_path=getattr(args, "db", None),
                    data_path=getattr(args, "data", None))

    # Store persistente (ruta configurable; por defecto data/research.db)
    db_path = Path(get_db_path())
    store = ExperimentStore(db_path)

    try:
        if args.command == "run":
            campaign_id = args.campaign

            # Verificar si la campaña ya existe
            existing = store.get_campaign(campaign_id)
            if existing is None:
                init_campaign(store, campaign_id, f"Campaña {campaign_id}")
            else:
                print(f"⚠️  Campaña '{campaign_id}' ya existe, reanudando...")

            run_evaluations(store, campaign_id, args.max_evals)

        elif args.command == "resume":
            campaign_id = args.campaign
            run_evaluations(store, campaign_id, args.max_evals)

        elif args.command == "report":
            report = generate_report(store, args.campaign)
            print_report(report)

            if args.output:
                with open(args.output, "w") as f:
                    json.dump(report, f, indent=2, default=str)
                print(f"\n💾 Reporte guardado en: {args.output}")

        elif args.command == "walkforward":
            results = run_walk_forward_selection(store, args.campaign)

            print("=" * 72)
            print("  SELECCIÓN WALK-FORWARD")
            print("=" * 72)
            print(f"\nAños seleccionados: {results['n_years_selected']}\n")

            for sel in results["selection_results"]:
                print(f"{sel['year']}: {sel['selected_config_id']:30s} "
                      f"test={sel['test_return_pct']:+7.2f}% "
                      f"exceso={sel['excess_return_pct']:+7.2f}%")

            if args.output:
                with open(args.output, "w") as f:
                    json.dump(results, f, indent=2, default=str)
                print(f"\n💾 Resultados guardados en: {args.output}")

        elif args.command == "continuous":
            run_continuous(
                store,
                campaign_id=args.campaign,
                max_generations=args.max_generations,
                max_evals=args.max_evals,
                time_limit_hours=args.time_limit,
            )

        elif args.command == "reproduce":
            # Delega en reproduce_campaign.py (importación perezosa: evita ciclo).
            from reproduce_campaign import run_reproduce
            run_reproduce(
                campaign_id=args.campaign,
                mode=args.mode,
                db_path=get_db_path(),
                data_path=get_data_path(),
                max_evals=args.max_evals,
                max_generations=args.max_generations,
                time_limit_hours=args.time_limit,
                offline=args.offline,
            )

    finally:
        store.close()


if __name__ == "__main__":
    main()