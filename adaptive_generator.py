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
    
    def __init__(self, store: ExperimentStore, seed: int = 42):
        self.store = store
        self.seed = seed
        self.rng = np.random.default_rng(seed)
        
        # Vocabulario base (la grilla original de 100 configs)
        self.base_grid = generate_grid()
    
    def propose_batch(self, campaign_id: str, generation: int, 
                      batch_size: int = 20) -> list[Proposal]:
        """Propone un lote de configuraciones hijas.
        
        Args:
            campaign_id: ID de la campaña activa
            generation: Número de generación (0-indexed)
            batch_size: Tamaño del lote (default: 20)
            
        Returns:
            Lista de propuestas válidas y deduplicadas
        """
        # 1. Recuperar estado persistido
        stats = self.store.get_stats(campaign_id)
        
        # 2. Leer resultados de desarrollo disponibles hasta ese momento
        completed_evals = self.store.get_completed_evaluations(campaign_id)
        
        # 3. Identificar familias prometedoras
        promising_families = self._identify_promising_families(completed_evals)
        
        # 4. Elegir padres para explotación y ablación
        selected_parents = self._select_parents(promising_families, 
                                                n_needed=15)  # 10 + 5
        
        # 5. Generar propuestas según distribución
        proposals = []
        
        # 10 de explotación (mutar padres exitosos)
        for i in range(10):
            if i < len(selected_parents):
                parent_hash = selected_parents[i]
                proposal = self._generate_exploitation_proposal(
                    campaign_id, generation, parent_hash, stats
                )
                if proposal:
                    proposals.append(proposal)
        
        # 5 de ablación (simplificar componentes)
        for i in range(5):
            if i < len(selected_parents):
                parent_hash = selected_parents[len(selected_parents) - 1 - i]
                proposal = self._generate_ablation_proposal(
                    campaign_id, generation, parent_hash, stats
                )
                if proposal:
                    proposals.append(proposal)
        
        # 5 de exploración (familias nuevas)
        for i in range(5):
            proposal = self._generate_exploration_proposal(
                campaign_id, generation, stats
            )
            if proposal:
                proposals.append(proposal)
        
        # 6. Validar y deduplicar
        proposals = self._validate_and_deduplicate(proposals, campaign_id)
        
        return proposals
    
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
        
        child_spec = parent_spec.copy()
        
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
        
        child_spec = parent_spec.copy()
        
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
        # Elegir una configuración aleatoria de la grilla base que no haya sido evaluada
        max_attempts = 50
        
        for _ in range(max_attempts):
            candidate_spec = self.rng.choice(self.base_grid)
            candidate_id = canonical_spec_id(candidate_spec)
            
            # Verificar si ya fue evaluada en esta campaña
            existing_evals = self.store.get_completed_evaluations(campaign_id)
            already_evaluated = any(
                json.loads(e.result_json).get('spec_id') == candidate_id 
                for e in existing_evals if e.result_json
            )
            
            if not already_evaluated:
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
        
        # No se encontró configuración no evaluada
        return None
    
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
        evals = self.store.get_completed_evaluations(campaign_id)
        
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
                                 campaign_id: str) -> list[Proposal]:
        """Valida y deduplica propuestas.
        
        Args:
            proposals: Lista de propuestas a validar
            campaign_id: ID de la campaña
            
        Returns:
            Lista de propuestas válidas y únicas
        """
        valid_proposals = []
        seen_spec_ids = set()
        
        # Obtener especificaciones ya evaluadas en esta campaña
        existing_evals = self.store.get_completed_evaluations(campaign_id)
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
    
    def save_generation_state(self, state: GenerationState) -> None:
        """Guarda el estado de una generación para reanudación.
        
        Args:
            state: Estado de la generación a guardar
        """
        # TODO: Implementar persistencia del estado en SQLite
        # Por ahora, el estado se puede reconstruir desde las evaluaciones completadas
        pass
    
    def load_generation_state(self, campaign_id: str, generation: int) -> GenerationState | None:
        """Carga el estado de una generación previa.
        
        Args:
            campaign_id: ID de la campaña
            generation: Número de generación
            
        Returns:
            Estado de la generación o None si no existe
        """
        # TODO: Implementar carga del estado desde SQLite
        return None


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