"""
╔═══════════════════════════════════════════════════════════════╗
║  ADAPTIVE GENERATOR - Generador determinista de hipótesis     ║
║                                                               ║
║  Propone configuraciones hijas basadas en evidencia acumulada ║
║  usando un ciclo de investigación adaptativo.                 ║
╚══════════════════════════════════════════════════════════════╝

Estrategia de propuestas (lote de 20):
- 10 explotación: mutar componentes/parámetros de padres exitosos
- 5 ablación: quitar o simplificar componentes para medir aporte
- 5 exploración: familias distintas o combinaciones poco evaluadas

Cada propuesta guarda:
- Hipótesis y resultado observable que la refutaría
- Especificación del padre y de la hija
- Única modificación que se intenta atribuir
- Evidencia previa que motivó la propuesta
"""

from __future__ import annotations

import copy
import json
import time
from dataclasses import dataclass, asdict
from typing import Any

import numpy as np
import pandas as pd

from experiment_store import ExperimentStore, Config, Evaluation
from strategy_spec import (
    validate_spec, canonical_spec_id, generate_grid, SCHEMA_VERSION
)


# ─────────────────────────────────────────────
# Dataclasses para propuestas
# ─────────────────────────────────────────────

@dataclass
class Proposal:
    """Propuesta de configuración hija con su hipótesis."""
    
    proposal_id: str
    campaign_id: str
    generation: int
    
    # Genealogía
    parent_config_hash: str | None  # None para propuestas raíz/exploración
    
    # Especificaciones
    parent_spec: dict[str, Any] | None
    child_spec: dict[str, Any]
    
    # Hipótesis y motivación
    hypothesis: str
    refutation_criterion: str  # Qué resultado refutaría la hipótesis
    modification_type: str     # "mutation" | "ablation" | "exploration"
    single_change: str         # Descripción de la única modificación
    
    # Evidencia previa
    prior_evidence: dict[str, Any]  # Métricas del padre que motivan la propuesta
    
    # Metadatos
    created_at: float
    seed: int
    
    def to_dict(self) -> dict:
        """Convierte a diccionario para serialización."""
        return asdict(self)


@dataclass
class GenerationState:
    """Estado del generador en una generación."""
    
    generation: int
    campaign_id: str
    seed: int
    
    # Estadísticas de la generación anterior
    previous_stats: dict[str, Any]
    
    # Familias identificadas como prometedoras
    promising_families: list[str]
    
    # Padres seleccionados
    selected_parents: list[str]  # config_hashes
    
    # Propuestas generadas
    proposal_ids: list[str]
    
    created_at: float


# ─────────────────────────────────────────────
# Generador Adaptativo Principal
# ─────────────────────────────────────────────

class AdaptiveGenerator:
    """Generador determinista de propuestas basadas en evidencia."""

    # Umbral de intentos fallidos consecutivos antes de declarar el espacio agotado.
    DEFAULT_MAX_FAILED_ATTEMPTS = 50

    # Intentos internos para encontrar una configuración del vocabulario sin evaluar.
    EXPLORATION_MAX_ATTEMPTS = 200

    def __init__(self, store: ExperimentStore, seed: int = 42,
                 max_failed_attempts: int | None = None):
        self.store = store
        self.seed = seed
        self.rng = np.random.default_rng(seed)

        # Vocabulario base (la grilla original de 100 configs)
        self.base_grid = generate_grid()

        # Umbral de intentos fallidos para declarar agotamiento del espacio.
        # Se puede inyectar un valor menor en tests con espacios diminutos.
        self.max_failed_attempts = (
            max_failed_attempts if max_failed_attempts is not None
            else self.DEFAULT_MAX_FAILED_ATTEMPTS
        )

        # Caché de especificaciones ya evaluadas, invalidada por campaña y lote.
        self._evaluated_cache: set[str] | None = None
        self._evaluated_cache_campaign: str | None = None
        self._evaluated_cache_cutoff: int | None = None

        # Recorte de evidencia activo durante el lote en curso (None = sin recorte).
        self._evidence_cutoff: int | None = None

    def _completed_evals_upto(self, campaign_id: str,
                              evidence_before_seed: int | None) -> list[Evaluation]:
        """Evaluaciones completadas de la campaña, opcionalmente recortadas por seed.

        Con `evidence_before_seed` solo se conservan las evaluaciones con seed
        estrictamente menor; así una generación regenerada tras una interrupción
        ve exactamente la misma evidencia que una ejecución continua en el mismo
        punto (las evaluaciones parciales de su propia generación quedan fuera).
        """
        evals = self.store.get_completed_evaluations(campaign_id)
        if evidence_before_seed is None:
            return evals
        return [e for e in evals if e.seed < evidence_before_seed]

    def propose_batch(self, campaign_id: str, generation: int, 
                      batch_size: int = 20,
                      evidence_before_seed: int | None = None) -> list[Proposal]:
        """Propone un lote de configuraciones hijas.
        
        Args:
            campaign_id: ID de la campaña activa
            generation: Número de generación (0-indexed)
            batch_size: Tamaño del lote (default: 20)
            evidence_before_seed: Si se indica, solo se usa como evidencia las
                evaluaciones con `seed` estrictamente menor que ese valor. Sirve
                para reproducir exactamente la misma generación tras una
                interrupción: las evaluaciones parciales de la propia generación
                (cuyo seed es `self.seed + generation`) no contaminan la
                selección de padres ni el muestreo de exploración, igual que en
                una ejecución continua donde aún no existen.
            
        Returns:
            Lista de propuestas válidas y deduplicadas. Devuelve `[]` cuando el
            espacio de búsqueda está agotado; en ese caso la campaña queda
            marcada como 'exhausted' en SQLite para que el llamador deje de
            gastar evaluaciones.
        """
        # 0. Si la campaña ya está agotada, no se intenta generar nada más.
        if self.store.is_exhausted(campaign_id):
            return []

        # Invalidar la caché de especificaciones evaluadas para este lote: el
        # llamador puede haber persistido nuevas evaluaciones entre lotes.
        self._evaluated_cache = None
        self._evidence_cutoff = evidence_before_seed

        # 1. Recuperar estado persistido
        stats = self.store.get_stats(campaign_id)
        
        # 2. Leer resultados de desarrollo disponibles hasta ese momento
        completed_evals = self._completed_evals_upto(campaign_id, evidence_before_seed)
        
        # 3. Identificar familias prometedoras
        promising_families = self._identify_promising_families(completed_evals)
        
        # Verificar si el vocabulario base está completamente evaluado ANTES de generar propuestas
        evaluated_spec_ids = self._evaluated_spec_ids(campaign_id)
        vocabulary_exhausted = len(evaluated_spec_ids) >= len(self.base_grid)
        
        # Si el vocabulario está agotado, marcar como agotado y salir inmediatamente
        if vocabulary_exhausted:
            self.mark_exhausted(
                campaign_id,
                reason=(f"Vocabulario base completamente evaluado tras {len(evaluated_spec_ids)} intentos "
                        f"({len(evaluated_spec_ids)}/{len(self.base_grid)} configs)")
            )
            return []
        
        # 4. Elegir padres para explotación y ablación (solo si el vocabulario no está agotado)
        selected_parents = self._select_parents(promising_families, 
                                                n_needed=15)  # 10 + 5
        
        # 5. Generar propuestas según distribución (con reintento hasta llenar el lote)
        proposals: list[Proposal] = []
        seen_spec_ids: set[str] = set()

        # Una especificación que ya tiene evaluación completada no aporta nada
        # nuevo, así que se descarta igual que un duplicado del propio lote.
        evaluated_spec_ids = self._evaluated_spec_ids(campaign_id)
        failed_attempts = 0

        while len(proposals) < batch_size and failed_attempts < self.max_failed_attempts:
            proposal, reason = self._attempt_proposal(
                campaign_id, generation, selected_parents, stats
            )

            if proposal is None:
                failed_attempts += 1
                continue

            # Reiniciar el contador de fallos cuando sí hay progreso real.
            spec_id = canonical_spec_id(proposal.child_spec)
            if spec_id in seen_spec_ids or spec_id in evaluated_spec_ids:
                failed_attempts += 1
                continue

            proposals.append(proposal)
            seen_spec_ids.add(spec_id)
            failed_attempts = 0

        # 6. Validar y deduplicar (defensa final sobre lo acumulado)
        proposals = self._validate_and_deduplicate(
            proposals, campaign_id, evidence_before_seed
        )

        # 7. Detección de agotamiento: sin propuestas nuevas tras muchos intentos.
        #    También si el vocabulario base está completamente evaluado y no hay 
        #    padres prometedoras para explotación/ablación.
        if not proposals and failed_attempts >= self.max_failed_attempts:
            self.mark_exhausted(
                campaign_id,
                reason=(f"Sin propuestas válidas tras {failed_attempts} intentos "
                        f"(generación {generation}, lote objetivo {batch_size})")
            )
        
        # Detección adicional: si el vocabulario base está completamente evaluado
        # y no hay padres prometedoras, marcar como agotado inmediatamente.
        elif not proposals and len(evaluated_spec_ids) >= len(self.base_grid):
            self.mark_exhausted(
                campaign_id,
                reason=(f"Vocabulario base completamente evaluado "
                        f"({len(evaluated_spec_ids)}/{len(self.base_grid)} configs)")
            )

        return proposals

    def _attempt_proposal(self, campaign_id: str, generation: int,
                          selected_parents: list[str], stats: dict) -> tuple[Proposal | None, str]:
        """Intenta producir UNA propuesta nueva.

        Alterna entre explotación (mutar padres), ablación y exploración para no
        quedarse atrapado en un único mecanismo cuando otros siguen productivos.

        Returns:
            Tupla (proposal, reason). `proposal` es None cuando el intento falló;
            `reason` describe por qué falló (para auditoría del agotamiento).
        """
        # Explotación: mutar un padre exitoso
        if selected_parents:
            parent_hash = self._pick_parent(selected_parents)
            proposal = self._generate_exploitation_proposal(
                campaign_id, generation, parent_hash, stats
            )
            if proposal is not None:
                return proposal, ""

        # Ablación: simplificar un componente de un padre
        if selected_parents:
            parent_hash = self._pick_parent(selected_parents)
            proposal = self._generate_ablation_proposal(
                campaign_id, generation, parent_hash, stats
            )
            if proposal is not None:
                return proposal, ""

        # Exploración: configuración nueva del vocabulario base
        proposal = self._generate_exploration_proposal(campaign_id, generation, stats)
        if proposal is not None:
            return proposal, ""

        return None, "ningún mecanismo produjo una especificación válida y no evaluada"

    def _pick_parent(self, selected_parents: list[str]) -> str:
        """Elige un padre al azar entre los seleccionados."""
        if len(selected_parents) == 1:
            return selected_parents[0]
        idx = int(self.rng.integers(len(selected_parents)))
        return selected_parents[idx]

    def mark_exhausted(self, campaign_id: str, reason: str) -> None:
        """Persiste el agotamiento del espacio de búsqueda en SQLite."""
        self.store.mark_exhausted(campaign_id, reason)

    def is_exhausted(self, campaign_id: str) -> bool:
        """True si la campaña está marcada como agotada (lee SQLite)."""
        return self.store.is_exhausted(campaign_id)
    
    def _identify_promising_families(self, 
                                     completed_evals: list[Evaluation]) -> list[str]:
        """Identifica familias con mejor performance basada en métricas agregadas.
        
        Returns:
            Lista de config_hashes ordenados por score descendente
        """
        if not completed_evals:
            return []
        
        # Agrupar por config_hash y calcular métricas promedio
        config_metrics: dict[str, list[dict]] = {}
        
        for eval_ in completed_evals:
            if eval_.result_json:
                result = json.loads(eval_.result_json)
                if eval_.config_hash not in config_metrics:
                    config_metrics[eval_.config_hash] = []
                config_metrics[eval_.config_hash].append(result)
        
        # Calcular score para cada configuración
        scores = {}
        for config_hash, results in config_metrics.items():
            # Score combinado: retorno - penalización por drawdown
            avg_return = np.mean([r.get('metrics', {}).get('total_return_pct', 0) 
                                 for r in results])
            avg_drawdown = np.mean([r.get('metrics', {}).get('max_drawdown_pct', 0) 
                                   for r in results])
            
            # Score: retorno neto de drawdown (mayor es mejor)
            score = avg_return - 0.5 * avg_drawdown
            scores[config_hash] = score
        
        # Ordenar por score descendente
        sorted_configs = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        
        return [config_hash for config_hash, _ in sorted_configs]
    
    def _select_parents(self, promising_families: list[str], 
                        n_needed: int) -> list[str]:
        """Selecciona padres para explotación y ablación.
        
        Args:
            promising_families: Config hashes ordenados por score
            n_needed: Número de padres necesarios
            
        Returns:
            Lista de config_hashes seleccionados
        """
        if not promising_families:
            return []
        
        # Seleccionar aleatoriamente pero con sesgo hacia los mejores
        # Usamos muestreo ponderado donde los primeros tienen más peso
        n_available = len(promising_families)
        n_to_select = min(n_needed, n_available)
        
        # Pesos: decaimiento exponencial (mejores tienen más probabilidad)
        weights = np.exp(-np.arange(n_available) / 10.0)
        weights = weights / weights.sum()
        
        selected_indices = self.rng.choice(
            n_available, 
            size=n_to_select, 
            replace=False,
            p=weights
        )
        
        return [promising_families[i] for i in selected_indices]
    
    def _generate_exploitation_proposal(self, campaign_id: str, generation: int,
                                       parent_hash: str, stats: dict) -> Proposal | None:
        """Genera propuesta de explotación (mutar componente/parámetro).
        
        Args:
            campaign_id: ID de la campaña
            generation: Número de generación
            parent_hash: Hash de la configuración padre
            stats: Estadísticas actuales de la campaña
            
        Returns:
            Proposal válida o None si no se puede generar
        """
        # Obtener especificación del padre
        parent_config = self.store.get_config(parent_hash)
        if not parent_config:
            return None
        
        parent_spec = json.loads(parent_config.spec_json)
        
        # Elegir una mutación aleatoria
        mutation_type = self.rng.choice(['period', 'volume_threshold', 'stop_fraction'])

        child_spec = copy.deepcopy(parent_spec)
        
        if mutation_type == 'period' and 'entry' in child_spec:
            entry = child_spec['entry']
            if entry.get('rule') == 'close_above_ma':
                # Mutar período de la media móvil
                current_period = entry.get('period', 100)
                new_period = self._mutate_parameter(current_period, 
                                                   min_val=10, max_val=300)
                child_spec['entry']['period'] = new_period
                
                single_change = f"Período media móvil: {current_period} → {new_period}"
                hypothesis = f"Cambiar el período de la media móvil a {new_period} mejorará " \
                           f"la captación de tendencias sin aumentar demasiado el ruido"
                refutation = f"Si el retorno neto disminuye o el drawdown aumenta significativamente"
        
        elif mutation_type == 'volume_threshold' and 'entry_filter' in child_spec:
            filt = child_spec['entry_filter']
            if filt.get('rule') == 'relative_volume':
                # Mutar umbral de volumen
                current_min = filt.get('minimum', 1.25)
                new_min = self._mutate_parameter(current_min, 
                                                min_val=1.0, max_val=3.0, 
                                                is_float=True)
                child_spec['entry_filter']['minimum'] = new_min
                
                single_change = f"Umbral volumen: {current_min} → {new_min}"
                hypothesis = f"Ajustar el umbral de volumen relativo a {new_min} filtrará " \
                           f"mejor las rupturas de baja calidad"
                refutation = f"Si el número de operaciones disminuye demasiado o el retorno empeora"
        
        elif mutation_type == 'stop_fraction' and 'stop' in child_spec:
            stop = child_spec['stop']
            if stop.get('rule') == 'fixed_from_fill':
                # Mutar fracción del stop
                current_frac = stop.get('fraction', 0.02)
                new_frac = self._mutate_parameter(current_frac, 
                                                 min_val=0.005, max_val=0.10, 
                                                 is_float=True)
                child_spec['stop']['fraction'] = new_frac
                
                single_change = f"Stop loss: {current_frac*100}% → {new_frac*100}%"
                hypothesis = f"Ajustar el stop loss a {new_frac*100}% balanceará mejor " \
                           f"la protección contra drawdowns sin cortar tendencias ganadoras"
                refutation = f"Si el drawdown no mejora o se pierde demasiado retorno"
        
        else:
            # No se pudo mutar, devolver None
            return None
        
        # Validar que la especificación hija es válida
        errors = validate_spec(child_spec)
        if errors:
            return None
        
        # Crear propuesta
        proposal_id = f"{campaign_id}_gen{generation}_{canonical_spec_id(child_spec)}"
        
        # Obtener evidencia previa del padre
        prior_evidence = self._get_prior_evidence(parent_hash, campaign_id)
        
        return Proposal(
            proposal_id=proposal_id,
            campaign_id=campaign_id,
            generation=generation,
            parent_config_hash=parent_hash,
            parent_spec=parent_spec,
            child_spec=child_spec,
            hypothesis=hypothesis,
            refutation_criterion=refutation,
            modification_type="mutation",
            single_change=single_change,
            prior_evidence=prior_evidence,
            created_at=time.time(),
            seed=self.seed + generation
        )
    
    def _generate_ablation_proposal(self, campaign_id: str, generation: int,
                                   parent_hash: str, stats: dict) -> Proposal | None:
        """Genera propuesta de ablación (quitar/simplificar componente).
        
        Args:
            campaign_id: ID de la campaña
            generation: Número de generación
            parent_hash: Hash de la configuración padre
            stats: Estadísticas actuales de la campaña
            
        Returns:
            Proposal válida o None si no se puede generar
        """
        # Obtener especificación del padre
        parent_config = self.store.get_config(parent_hash)
        if not parent_config:
            return None
        
        parent_spec = json.loads(parent_config.spec_json)
        
        # Identificar componentes que se pueden ablacionar
        ablation_options = []
        
        if 'entry_filter' in parent_spec and parent_spec['entry_filter'].get('rule') != 'none':
            ablation_options.append(('remove_volume_filter', 
                                    "Quitar filtro de volumen",
                                    "El filtro de volumen no aporta valor neto o incluso perjudica"))
        
        if 'stop' in parent_spec and parent_spec['stop'].get('rule') != 'none':
            ablation_options.append(('remove_stop', 
                                    "Quitar stop loss",
                                    "El stop loss corta demasiado tendencia ganadora o no reduce drawdown suficiente"))
        
        if not ablation_options:
            return None
        
        # Elegir una ablación aleatoria
        ablation_type, description, hypothesis = self.rng.choice(ablation_options)

        child_spec = copy.deepcopy(parent_spec)
        
        if ablation_type == 'remove_volume_filter':
            if 'entry_filter' in child_spec:
                del child_spec['entry_filter']
        
        elif ablation_type == 'remove_stop':
            if 'stop' in child_spec:
                del child_spec['stop']
        
        # Validar que la especificación hija es válida
        errors = validate_spec(child_spec)
        if errors:
            return None
        
        # Crear propuesta
        proposal_id = f"{campaign_id}_gen{generation}_{canonical_spec_id(child_spec)}"
        
        # Obtener evidencia previa del padre
        prior_evidence = self._get_prior_evidence(parent_hash, campaign_id)
        
        return Proposal(
            proposal_id=proposal_id,
            campaign_id=campaign_id,
            generation=generation,
            parent_config_hash=parent_hash,
            parent_spec=parent_spec,
            child_spec=child_spec,
            hypothesis=hypothesis,
            refutation_criterion="Si la versión sin ablación tiene mejor performance ajustada por riesgo",
            modification_type="ablation",
            single_change=description,
            prior_evidence=prior_evidence,
            created_at=time.time(),
            seed=self.seed + generation
        )
    
    def _generate_exploration_proposal(self, campaign_id: str, generation: int,
                                      stats: dict) -> Proposal | None:
        """Genera propuesta de exploración (familia nueva o combinación poco evaluada).

        Args:
            campaign_id: ID de la campaña
            generation: Número de generación
            stats: Estadísticas actuales de la campaña

        Returns:
            Proposal válida o None si no se puede generar
        """
        # Elegir una configuración aleatoria del vocabulario base que todavía no
        # haya sido evaluada en esta campaña.
        evaluated_spec_ids = self._evaluated_spec_ids(campaign_id)

        for _ in range(self.EXPLORATION_MAX_ATTEMPTS):
            candidate_spec = self.rng.choice(self.base_grid)
            candidate_id = canonical_spec_id(candidate_spec)

            if candidate_id not in evaluated_spec_ids:
                # Crear propuesta de exploración
                proposal_id = f"{campaign_id}_gen{generation}_{candidate_id}"

                return Proposal(
                    proposal_id=proposal_id,
                    campaign_id=campaign_id,
                    generation=generation,
                    parent_config_hash=None,  # Exploración no tiene padre
                    parent_spec=None,
                    child_spec=candidate_spec,
                    hypothesis="Explorar combinaciones de parámetros poco evaluadas "
                              "para descubrir regiones del espacio de búsqueda no explotadas",
                    refutation_criterion="Si la performance es consistentemente peor que las familias ya exploradas",
                    modification_type="exploration",
                    single_change="Configuración nueva del vocabulario base",
                    prior_evidence={},  # Sin evidencia previa para exploración pura
                    created_at=time.time(),
                    seed=self.seed + generation
                )

        # No se encontró configuración no evaluada: el vocabulario está cubierto.
        return None

    def _evaluated_spec_ids(self, campaign_id: str) -> set[str]:
        """Spec IDs ya evaluados en la campaña (cacheado por lote de propuestas).

        Respeta el recorte de evidencia activo (`_evidence_cutoff`): las
        evaluaciones con seed >= corte se ignoran para que regenerar una
        generación tras una interrupción no contamine la exploración.
        """
        if self._evaluated_cache_campaign != campaign_id or \
           self._evaluated_cache is None or \
           getattr(self, "_evaluated_cache_cutoff", None) != self._evidence_cutoff:
            evals = self._completed_evals_upto(campaign_id, self._evidence_cutoff)
            spec_ids = set()

            for e in evals:
                if not e.result_json:
                    continue
                try:
                    result = json.loads(e.result_json)
                except (TypeError, ValueError):
                    continue

                spec_id = result.get('spec_id')
                if not spec_id:
                    # Fallback: recalcular desde la especificación guardada.
                    config = self.store.get_config(e.config_hash)
                    if config is None:
                        continue
                    try:
                        spec_id = canonical_spec_id(json.loads(config.spec_json))
                    except (TypeError, ValueError):
                        continue

                spec_ids.add(spec_id)

            self._evaluated_cache_campaign = campaign_id
            self._evaluated_cache_cutoff = self._evidence_cutoff
            self._evaluated_cache = spec_ids

        return self._evaluated_cache
    
    def mark_exhausted(self, campaign_id: str, reason: str) -> None:
        """Marca la campaña como agotada en el store."""
        self.store.mark_exhausted(campaign_id, reason)
    
    def _mutate_parameter(self, value: float | int, min_val: float, max_val: float,
                          is_float: bool = False) -> float | int:
        """Muta un parámetro dentro de rangos válidos.
        
        Args:
            value: Valor actual
            min_val: Valor mínimo permitido
            max_val: Valor máximo permitido
            is_float: Si True, genera valores flotantes; si False, enteros
            
        Returns:
            Nuevo valor mutado
        """
        # Mutación gaussiana con clipping a los rangos
        std_dev = (max_val - min_val) / 6.0  # 3 sigma cubre el rango completo
        new_value = self.rng.normal(value, std_dev)
        new_value = np.clip(new_value, min_val, max_val)
        
        if is_float:
            return round(float(new_value), 4)
        else:
            return int(round(new_value))
    
    def _get_prior_evidence(self, config_hash: str, campaign_id: str) -> dict[str, Any]:
        """Obtiene evidencia previa (métricas agregadas) de una configuración.

        Args:
            config_hash: Hash de la configuración
            campaign_id: ID de la campaña

        Returns:
            Diccionario con métricas promedio y conteo de evaluaciones
        """
        evals = self._completed_evals_upto(campaign_id, self._evidence_cutoff)
        
        # Filtrar por esta configuración
        config_evals = [e for e in evals if e.config_hash == config_hash and e.result_json]
        
        if not config_evals:
            return {}
        
        results = [json.loads(e.result_json) for e in config_evals]
        
        # Calcular métricas agregadas
        returns = [r.get('metrics', {}).get('total_return_pct', 0) for r in results]
        drawdowns = [r.get('metrics', {}).get('max_drawdown_pct', 0) for r in results]
        trades = [r.get('n_trades', 0) for r in results]
        
        return {
            'n_evaluations': len(results),
            'avg_return_pct': float(np.mean(returns)),
            'std_return_pct': float(np.std(returns)),
            'avg_drawdown_pct': float(np.mean(drawdowns)),
            'avg_trades': float(np.mean(trades)),
        }
    
    def _validate_and_deduplicate(self, proposals: list[Proposal], 
                                 campaign_id: str,
                                 evidence_before_seed: int | None = None) -> list[Proposal]:
        """Valida y deduplica propuestas.
        
        Args:
            proposals: Lista de propuestas a validar
            campaign_id: ID de la campaña
            
        Returns:
            Lista de propuestas válidas y únicas
        """
        valid_proposals = []
        seen_spec_ids = set()
        
        # Obtener especificaciones ya evaluadas en esta campaña (con recorte opcional)
        existing_evals = self._completed_evals_upto(campaign_id, evidence_before_seed)
        evaluated_spec_ids = {
            json.loads(e.result_json).get('spec_id') 
            for e in existing_evals if e.result_json
        }
        
        for proposal in proposals:
            # Validar especificación
            errors = validate_spec(proposal.child_spec)
            if errors:
                continue
            
            spec_id = canonical_spec_id(proposal.child_spec)
            
            # Deduplicar dentro del lote actual
            if spec_id in seen_spec_ids:
                continue
            
            # Opcional: filtrar configuraciones ya evaluadas
            # (comentado para permitir re-evaluación con diferentes semillas)
            # if spec_id in evaluated_spec_ids:
            #     continue
            
            seen_spec_ids.add(spec_id)
            valid_proposals.append(proposal)
        
        return valid_proposals
    
    def save_generation_state(self, campaign_id: str, generation: int, 
                              proposals: list[Proposal], metrics: dict) -> None:
        """Guarda el estado de una generación para reanudación.
        
        Args:
            state: Estado de la generación a guardar
        """
        # Serializar propuestas (excluir campos no JSON-serializables si los hay)
        proposals_data = []
        for proposal in proposals:
            prop_dict = {
                'proposal_id': proposal.proposal_id,
                'campaign_id': proposal.campaign_id,
                'generation': proposal.generation,
                'parent_config_hash': proposal.parent_config_hash,
                'child_spec': proposal.child_spec,
                'hypothesis': proposal.hypothesis,
                'refutation_criterion': proposal.refutation_criterion,
                'modification_type': proposal.modification_type,
                'single_change': proposal.single_change,
                'prior_evidence': proposal.prior_evidence,
                'created_at': proposal.created_at,
                'seed': proposal.seed,
            }
            proposals_data.append(prop_dict)
        
        # Capturar estado del RNG para reproducibilidad exacta
        rng_state = self.rng.bit_generator.state
        
        from experiment_store import GenerationCheckpoint
        
        checkpoint = GenerationCheckpoint(
            campaign_id=campaign_id,
            generation=generation,
            seed=self.seed + generation,  # Semilla usada en esta generación
            rng_state_json=json.dumps(rng_state),
            proposals_json=json.dumps(proposals_data),
            metrics_json=json.dumps(metrics),
            created_at=time.time()
        )
        
        self.store.save_checkpoint(checkpoint)

    def load_generation_state(self, campaign_id: str, generation: int) -> GenerationState | None:
        """Carga el estado de una generación previa.
        
        Args:
            campaign_id: ID de la campaña
            generation: Número de generación
            
        Returns:
            Estado de la generación o None si no existe
        """
        from experiment_store import GenerationCheckpoint
        
        checkpoint = self.store.load_checkpoint(campaign_id, generation)
        if checkpoint is None:
            return None
        
        # Deserializar propuestas
        proposals_data = json.loads(checkpoint.proposals_json)
        
        # Reconstruir métricas
        metrics = json.loads(checkpoint.metrics_json)
        
        # Extraer información relevante para el estado
        promising_families = []  # Se puede extraer de las métricas si es necesario
        selected_parents = [p['parent_config_hash'] for p in proposals_data if p.get('parent_config_hash')]
        proposal_ids = [p['proposal_id'] for p in proposals_data]
        
        state = GenerationState(
            generation=generation,
            campaign_id=campaign_id,
            seed=checkpoint.seed,
            previous_stats={},  # Se puede reconstruir desde metrics si es necesario
            promising_families=promising_families,
            selected_parents=list(set(selected_parents)),
            proposal_ids=proposal_ids,
            created_at=checkpoint.created_at
        )
        
        return state
    
    def restore_rng_state(self, campaign_id: str, generation: int) -> bool:
        """Restaura el estado del RNG desde un checkpoint para reproducibilidad.
        
        Args:
            campaign_id: ID de la campaña
            generation: Número de generación
            
        Returns:
            True si se restauró correctamente, False si no había checkpoint
        """
        from experiment_store import GenerationCheckpoint
        
        checkpoint = self.store.load_checkpoint(campaign_id, generation)
        if checkpoint is None:
            return False
        
        # Restaurar estado del RNG
        rng_state = json.loads(checkpoint.rng_state_json)
        self.rng.bit_generator.state = rng_state
        
        return True
    
    def get_last_generation_with_checkpoint(self, campaign_id: str) -> int | None:
        """Obtiene el número de la última generación con checkpoint disponible.
        
        Args:
            campaign_id: ID de la campaña
            
        Returns:
            Número de generación o None si no hay checkpoints
        """
        from experiment_store import GenerationCheckpoint
        
        latest = self.store.get_latest_checkpoint(campaign_id)
        if latest is None:
            return None
        
        return latest.generation


# ─────────────────────────────────────────────
# CLI para pruebas del generador
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Probar el generador adaptativo")
    parser.add_argument("--campaign", required=True, help="ID de la campaña")
    parser.add_argument("--generation", type=int, default=0, help="Número de generación")
    parser.add_argument("--batch-size", type=int, default=20, help="Tamaño del lote")
    parser.add_argument("--db", default="data/research.db", help="Ruta a la base de datos")
    
    args = parser.parse_args()
    
    # Inicializar store y generador
    store = ExperimentStore(args.db)
    generator = AdaptiveGenerator(store, seed=42)
    
    # Generar propuestas
    print(f"Generando lote de {args.batch_size} propuestas para generación {args.generation}...")
    proposals = generator.propose_batch(args.campaign, args.generation, args.batch_size)
    
    print(f"\n✅ Se generaron {len(proposals)} propuestas válidas:\n")
    
    for i, proposal in enumerate(proposals[:5], 1):  # Mostrar solo las primeras 5
        print(f"{i}. [{proposal.modification_type.upper()}] {proposal.single_change}")
        print(f"   Hipótesis: {proposal.hypothesis}")
        if proposal.parent_config_hash:
            parent_config = store.get_config(proposal.parent_config_hash)
            if parent_config:
                print(f"   Padre: {parent_config.config_id}")
        print()
    
    if len(proposals) > 5:
        print(f"... y {len(proposals) - 5} más")