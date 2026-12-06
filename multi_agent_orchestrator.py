"""
╔═══════════════════════════════════════════════════════════════╗
║  ORQUESTADOR MULTI-AGENTE - Coordinación de Fases             ║
║                                                               ║
║  Coordina la implementación paralela de todas las fases del    ║
║  sistema de investigación cuantitativa usando múltiples       ║
║  agentes especializados.                                      ║
╚══════════════════════════════════════════════════════════════╝

Fases a implementar:
1. Completar Fase 2 (Modo Continuo) - Checkpoints y agotamiento
2. Fase 3 (Walk-Forward Anidado) - Aislamiento temporal estricto
3. Fase 4 (Comparación con Búsqueda Aleatoria) - Benchmarks
4. Fase 5 (Pruebas de Aceptación del Loop) - Tests específicos
5. Fase 6 (Documentación y Entrega) - Tutorial e informe final
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, asdict
from enum import Enum
from pathlib import Path
from typing import Any


class AgentRole(str, Enum):
    """Roles de los agentes especializados."""
    
    CONTINUOUS_COMPLETER = "continuous_completer"  # Completar Fase 2
    WALK_FORWARD_EXPERT = "walk_forward_expert"     # Fase 3
    BENCHMARK_ANALYST = "benchmark_analyst"         # Fase 4
    TEST_ENGINEER = "test_engineer"                 # Fase 5
    TECH_WRITER = "tech_writer"                     # Fase 6


class TaskStatus(str, Enum):
    """Estado de una tarea."""
    
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass
class AgentTask:
    """Tarea asignada a un agente."""
    
    task_id: str
    agent_role: AgentRole
    phase: int
    description: str
    status: TaskStatus = TaskStatus.PENDING
    
    # Dependencias (tasks que deben completarse antes)
    dependencies: list[str] = None
    
    # Archivos a crear/modificar
    target_files: list[str] = None
    
    # Criterios de aceptación
    acceptance_criteria: list[str] = None
    
    # Metadatos
    created_at: float = None
    started_at: float | None = None
    completed_at: float | None = None
    estimated_hours: float = 1.0
    
    def __post_init__(self):
        if self.dependencies is None:
            self.dependencies = []
        if self.target_files is None:
            self.target_files = []
        if self.acceptance_criteria is None:
            self.acceptance_criteria = []
        if self.created_at is None:
            self.created_at = time.time()


@dataclass
class AgentState:
    """Estado de un agente."""
    
    agent_id: str
    role: AgentRole
    current_task_id: str | None = None
    
    # Historial de tareas completadas
    completed_tasks: list[str] = None
    
    # Métricas de productividad
    tasks_completed: int = 0
    total_hours_worked: float = 0.0
    
    def __post_init__(self):
        if self.completed_tasks is None:
            self.completed_tasks = []


class MultiAgentOrchestrator:
    """Orquestador para coordinar múltiples agentes especializados."""
    
    def __init__(self, project_root: str = "."):
        self.project_root = Path(project_root)
        
        # Tareas a ejecutar
        self.tasks: dict[str, AgentTask] = {}
        
        # Estado de los agentes
        self.agents: dict[str, AgentState] = {}
        
        # Grafo de dependencias
        self.dependency_graph: dict[str, list[str]] = {}
    
    def create_all_tasks(self) -> None:
        """Crea todas las tareas necesarias para completar el proyecto."""
        
        # ─────────────────────────────────────────────
        # FASE 2: Completar Modo Continuo
        # ─────────────────────────────────────────────
        
        task_2_1 = AgentTask(
            task_id="phase2_checkpoints",
            agent_role=AgentRole.CONTINUOUS_COMPLETER,
            phase=2,
            description="Implementar checkpoints automáticos cada N generaciones en modo continuo",
            target_files=["research.py"],
            acceptance_criteria=[
                "Checkpoints se guardan automáticamente cada 3 generaciones",
                "Estado del generador se persiste correctamente",
                "Reanudación desde checkpoint funciona sin pérdida de datos"
            ],
            estimated_hours=0.3
        )
        
        task_2_2 = AgentTask(
            task_id="phase2_exhaustion_detection",
            agent_role=AgentRole.CONTINUOUS_COMPLETER,
            phase=2,
            description="Implementar detección robusta de agotamiento del espacio de búsqueda",
            target_files=["adaptive_generator.py"],
            acceptance_criteria=[
                "Generador detecta cuando no hay más propuestas válidas",
                "Estado 'exhausted' se persiste en la campaña",
                "Sistema deja de gastar evaluaciones cuando está agotado"
            ],
            estimated_hours=0.3
        )
        
        task_2_3 = AgentTask(
            task_id="phase2_resume_tests",
            agent_role=AgentRole.CONTINUOUS_COMPLETER,
            phase=2,
            description="Crear tests de reanudación exacta tras interrupción",
            target_files=["tests/test_continuous_mode.py"],
            acceptance_criteria=[
                "Test compara 3 generaciones continuas vs interrumpidas+reanudadas",
                "IDs, genealogía, selecciones y métricas coinciden",
                "Timestamps operativos son ignorados en la comparación"
            ],
            estimated_hours=0.4
        )
        
        # ─────────────────────────────────────────────
        # FASE 3: Walk-Forward Anidado
        # ─────────────────────────────────────────────
        
        task_3_1 = AgentTask(
            task_id="phase3_walk_forward_module",
            agent_role=AgentRole.WALK_FORWARD_EXPERT,
            phase=3,
            description="Crear módulo walk_forward_nested.py con aislamiento temporal estricto",
            target_files=["walk_forward_nested.py"],
            acceptance_criteria=[
                "Para año Y, generador solo accede a datos < Y",
                "Memoria de generaciones anteriores filtrada por fecha",
                "No se reutiliza memoria construida con fechas posteriores"
            ],
            estimated_hours=1.0
        )
        
        task_3_2 = AgentTask(
            task_id="phase3_prospective_validation",
            agent_role=AgentRole.WALK_FORWARD_EXPERT,
            phase=3,
            description="Implementar validación prospectiva con finalista congelada",
            target_files=["walk_forward_nested.py"],
            acceptance_criteria=[
                "Finalista se congela antes de observar datos nuevos",
                "Benchmark y métrica principal se registran",
                "Estado 'pendiente de evaluación prospectiva' hasta tener datos"
            ],
            estimated_hours=0.5
        )
        
        task_3_3 = AgentTask(
            task_id="phase3_temporal_isolation_tests",
            agent_role=AgentRole.WALK_FORWARD_EXPERT,
            phase=3,
            description="Crear tests de aislamiento temporal estricto",
            target_files=["tests/test_walk_forward_nested.py"],
            acceptance_criteria=[
                "Test verifica que alterar año externo no cambia propuestas previas",
                "Rankings y finalista generados antes de abrir el año se conservan",
                "Aislamiento temporal es verificable"
            ],
            estimated_hours=0.5
        )
        
        # ─────────────────────────────────────────────
        # FASE 4: Comparación con Búsqueda Aleatoria
        # ─────────────────────────────────────────────
        
        task_4_1 = AgentTask(
            task_id="phase4_benchmark_module",
            agent_role=AgentRole.BENCHMARK_ANALYST,
            phase=4,
            description="Crear benchmark_comparison.py con búsqueda aleatoria como baseline",
            target_files=["benchmark_comparison.py"],
            acceptance_criteria=[
                "Búsqueda aleatoria usa mismo vocabulario que generador adaptativo",
                "Mismo presupuesto de evaluaciones para ambos buscadores",
                "Comparación incluye buy & hold, SMA simple y grilla original"
            ],
            estimated_hours=0.8
        )
        
        task_4_2 = AgentTask(
            task_id="phase4_variability_analysis",
            agent_role=AgentRole.BENCHMARK_ANALYST,
            phase=4,
            description="Implementar análisis de variabilidad entre semillas",
            target_files=["benchmark_comparison.py"],
            acceptance_criteria=[
                "Reportar variabilidad entre múltiples semillas",
                "Estadísticas descriptivas (media, std, min, max)",
                "Comparación estadística significativa"
            ],
            estimated_hours=0.5
        )
        
        task_4_3 = AgentTask(
            task_id="phase4_comparison_report",
            agent_role=AgentRole.BENCHMARK_ANALYST,
            phase=4,
            description="Generar informe comparativo adaptativo vs aleatorio vs benchmarks",
            target_files=["reports/comparison_report_template.json"],
            acceptance_criteria=[
                "Informe incluye tabla por ventana comparando todos los buscadores",
                "Distingue costo de evaluar grilla completa vs presupuesto asignado",
                "Informa todas las semillas usadas"
            ],
            estimated_hours=0.4
        )
        
        # ─────────────────────────────────────────────
        # FASE 5: Pruebas de Aceptación del Loop
        # ─────────────────────────────────────────────
        
        task_5_1 = AgentTask(
            task_id="phase5_adaptation_test",
            agent_role=AgentRole.TEST_ENGINEER,
            phase=5,
            description="Test de adaptación real con dos historiales controlados",
            target_files=["tests/test_acceptance_loop.py"],
            acceptance_criteria=[
                "Historial 1: agregar volumen mejora consistentemente",
                "Historial 2: agregar volumen empeora",
                "Propuestas/prioridades cambian en dirección esperada"
            ],
            estimated_hours=0.3
        )
        
        task_5_2 = AgentTask(
            task_id="phase5_structural_discovery_test",
            agent_role=AgentRole.TEST_ENGINEER,
            phase=5,
            description="Test de descubrimiento estructural fuera de la grilla original",
            target_files=["tests/test_acceptance_loop.py"],
            acceptance_criteria=[
                "Al menos una hija válida fuera de la grilla original",
                "Se registra padre del que provino",
                "Se documenta evidencia que motivó el cambio"
            ],
            estimated_hours=0.2
        )
        
        task_5_3 = AgentTask(
            task_id="phase5_exhaustion_test",
            agent_role=AgentRole.TEST_ENGINEER,
            phase=5,
            description="Test de agotamiento en espacio sintético diminuto",
            target_files=["tests/test_acceptance_loop.py"],
            acceptance_criteria=[
                "Espacio sintético con solo 5 configuraciones posibles",
                "Sistema detecta que evaluó todas las alternativas",
                "Persiste estado de agotamiento y deja de gastar evaluaciones"
            ],
            estimated_hours=0.2
        )
        
        task_5_4 = AgentTask(
            task_id="phase5_exact_resume_test",
            agent_role=AgentRole.TEST_ENGINEER,
            phase=5,
            description="Test de reanudación exacta (ya cubierto en Fase 2, integrar aquí)",
            target_files=["tests/test_acceptance_loop.py"],
            acceptance_criteria=[
                "Integrar test de reanudación exacta de Fase 2",
                "Verificar que funciona en contexto de aceptación completa"
            ],
            estimated_hours=0.1
        )
        
        task_5_5 = AgentTask(
            task_id="phase5_temporal_isolation_acceptance",
            agent_role=AgentRole.TEST_ENGINEER,
            phase=5,
            description="Test de aislamiento temporal en contexto de aceptación",
            target_files=["tests/test_acceptance_loop.py"],
            acceptance_criteria=[
                "Integrar test de aislamiento temporal de Fase 3",
                "Verificar que funciona en contexto de aceptación completa"
            ],
            estimated_hours=0.1
        )
        
        # ─────────────────────────────────────────────
        # FASE 6: Documentación y Entrega
        # ─────────────────────────────────────────────
        
        task_6_1 = AgentTask(
            task_id="phase6_runbook_update",
            agent_role=AgentRole.TECH_WRITER,
            phase=6,
            description="Actualizar RUNBOOK.md con todos los nuevos comandos y flujos de trabajo",
            target_files=["RUNBOOK.md"],
            acceptance_criteria=[
                "Incluir comando continuous con todos sus parámetros",
                "Documentar walk-forward anidado",
                "Incluir ejemplos de comparación con búsqueda aleatoria"
            ],
            estimated_hours=0.3
        )
        
        task_6_2 = AgentTask(
            task_id="phase6_tutorial_creation",
            agent_role=AgentRole.TECH_WRITER,
            phase=6,
            description="Crear tutorial paso a paso para usuario final",
            target_files=["TUTORIAL.md"],
            acceptance_criteria=[
                "Tutorial cubre desde preparación de datos hasta informe final",
                "Incluye ejemplo real de 3 generaciones con evidencia",
                "Explica cómo interpretar resultados y tomar decisiones"
            ],
            estimated_hours=0.4
        )
        
        task_6_3 = AgentTask(
            task_id="phase6_executive_report",
            agent_role=AgentRole.TECH_WRITER,
            phase=6,
            description="Generar informe ejecutivo final con conclusiones",
            target_files=["INFORME_EJECUTIVO_FINAL.md"],
            acceptance_criteria=[
                "Distingue lo comprobado, lo prometedor y lo pendiente",
                "Incluye tabla comparativa de todos los buscadores",
                "Conclusión sobre si el investigador aporta valor vs aleatorio"
            ],
            estimated_hours=0.3
        )
        
        # Registrar todas las tareas
        all_tasks = [
            task_2_1, task_2_2, task_2_3,
            task_3_1, task_3_2, task_3_3,
            task_4_1, task_4_2, task_4_3,
            task_5_1, task_5_2, task_5_3, task_5_4, task_5_5,
            task_6_1, task_6_2, task_6_3
        ]
        
        for task in all_tasks:
            self.tasks[task.task_id] = task
        
        # Construir grafo de dependencias
        self._build_dependency_graph()
    
    def _build_dependency_graph(self) -> None:
        """Construye el grafo de dependencias entre tareas."""
        
        # Fase 2 depende de nada (puede empezar inmediatamente)
        # Fase 3 depende de Fase 2 completada
        # Fase 4 depende de Fase 3 completada
        # Fase 5 depende de Fases 2, 3 y 4 completadas
        # Fase 6 depende de todas las anteriores
        
        self.dependency_graph = {
            "phase2_checkpoints": [],
            "phase2_exhaustion_detection": [],
            "phase2_resume_tests": ["phase2_checkpoints", "phase2_exhaustion_detection"],
            
            "phase3_walk_forward_module": ["phase2_resume_tests"],
            "phase3_prospective_validation": ["phase3_walk_forward_module"],
            "phase3_temporal_isolation_tests": ["phase3_prospective_validation"],
            
            "phase4_benchmark_module": ["phase3_temporal_isolation_tests"],
            "phase4_variability_analysis": ["phase4_benchmark_module"],
            "phase4_comparison_report": ["phase4_variability_analysis"],
            
            "phase5_adaptation_test": ["phase4_comparison_report"],
            "phase5_structural_discovery_test": ["phase4_comparison_report"],
            "phase5_exhaustion_test": ["phase4_comparison_report"],
            "phase5_exact_resume_test": ["phase2_resume_tests", "phase4_comparison_report"],
            "phase5_temporal_isolation_acceptance": ["phase3_temporal_isolation_tests", "phase4_comparison_report"],
            
            "phase6_runbook_update": ["phase5_adaptation_test", "phase5_structural_discovery_test", 
                                     "phase5_exhaustion_test", "phase5_exact_resume_test",
                                     "phase5_temporal_isolation_acceptance"],
            "phase6_tutorial_creation": ["phase6_runbook_update"],
            "phase6_executive_report": ["phase6_tutorial_creation"]
        }
    
    def get_ready_tasks(self) -> list[AgentTask]:
        """Retorna las tareas que están listas para ejecutarse (sin dependencias pendientes)."""
        
        ready = []
        for task_id, task in self.tasks.items():
            if task.status != TaskStatus.PENDING:
                continue
            
            # Verificar que todas las dependencias estén completadas
            deps_completed = all(
                self.tasks[dep_id].status == TaskStatus.COMPLETED
                for dep_id in self.dependency_graph.get(task_id, [])
            )
            
            if deps_completed:
                ready.append(task)
        
        return ready
    
    def assign_task_to_agent(self, task: AgentTask, agent_id: str) -> None:
        """Asigna una tarea a un agente."""
        
        # Crear agente si no existe
        if agent_id not in self.agents:
            self.agents[agent_id] = AgentState(
                agent_id=agent_id,
                role=task.agent_role
            )
        
        agent = self.agents[agent_id]
        agent.current_task_id = task.task_id
        
        # Marcar tarea como en progreso
        task.status = TaskStatus.IN_PROGRESS
        task.started_at = time.time()
    
    def complete_task(self, task_id: str, agent_id: str) -> None:
        """Marca una tarea como completada."""
        
        task = self.tasks[task_id]
        task.status = TaskStatus.COMPLETED
        task.completed_at = time.time()
        
        # Actualizar agente
        if agent_id in self.agents:
            agent = self.agents[agent_id]
            agent.completed_tasks.append(task_id)
            agent.tasks_completed += 1
            
            if task.started_at:
                hours_worked = (task.completed_at - task.started_at) / 3600.0
                agent.total_hours_worked += hours_worked
    
    def get_progress_summary(self) -> dict[str, Any]:
        """Retorna un resumen del progreso actual."""
        
        total_tasks = len(self.tasks)
        completed = sum(1 for t in self.tasks.values() if t.status == TaskStatus.COMPLETED)
        in_progress = sum(1 for t in self.tasks.values() if t.status == TaskStatus.IN_PROGRESS)
        pending = sum(1 for t in self.tasks.values() if t.status == TaskStatus.PENDING)
        
        # Tiempo estimado total
        total_estimated_hours = sum(t.estimated_hours for t in self.tasks.values())
        completed_hours = sum(
            (t.completed_at - t.started_at) / 3600.0 
            for t in self.tasks.values() 
            if t.status == TaskStatus.COMPLETED and t.started_at and t.completed_at
        )
        
        return {
            "total_tasks": total_tasks,
            "completed": completed,
            "in_progress": in_progress,
            "pending": pending,
            "completion_percentage": (completed / total_tasks * 100) if total_tasks > 0 else 0,
            "total_estimated_hours": total_estimated_hours,
            "completed_hours": completed_hours,
            "remaining_hours": total_estimated_hours - completed_hours,
            "agents_active": len([a for a in self.agents.values() if a.current_task_id]),
        }


# ─────────────────────────────────────────────
# CLI para el orquestador
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Orquestador multi-agente")
    parser.add_argument("--status", action="store_true", help="Mostrar estado actual")
    parser.add_argument("--ready", action="store_true", help="Mostrar tareas listas para ejecutar")
    
    args = parser.parse_args()
    
    orchestrator = MultiAgentOrchestrator()
    orchestrator.create_all_tasks()
    
    if args.status:
        summary = orchestrator.get_progress_summary()
        
        print("=" * 72)
        print("  RESUMEN DE PROGRESO - ORQUESTADOR MULTI-AGENTE")
        print("=" * 72)
        print(f"\nTareas totales: {summary['total_tasks']}")
        print(f"Completadas: {summary['completed']} ({summary['completion_percentage']:.1f}%)")
        print(f"En progreso: {summary['in_progress']}")
        print(f"Pendientes: {summary['pending']}")
        print(f"\nTiempo estimado total: {summary['total_estimated_hours']:.1f} horas")
        print(f"Tiempo completado: {summary['completed_hours']:.1f} horas")
        print(f"Tiempo restante: {summary['remaining_hours']:.1f} horas")
        
    elif args.ready:
        ready_tasks = orchestrator.get_ready_tasks()
        
        print("=" * 72)
        print("  TAREAS LISTAS PARA EJECUTAR")
        print("=" * 72)
        print(f"\nSe pueden ejecutar {len(ready_tasks)} tareas inmediatamente:\n")
        
        for task in ready_tasks:
            print(f"• [{task.task_id}] Fase {task.phase}")
            print(f"  {task.description}")
            print(f"  Estimado: {task.estimated_hours}h")
            print()
    
    else:
        # Mostrar todas las tareas organizadas por fase
        print("=" * 72)
        print("  PLAN DE TAREAS - ORQUESTADOR MULTI-AGENTE")
        print("=" * 72)
        
        for phase in range(2, 7):
            phase_tasks = [t for t in orchestrator.tasks.values() if t.phase == phase]
            
            print(f"\n{'─'*72}")
            print(f"FASE {phase}: {'-'*(72-len(str(phase))-6)}")
            print(f"{'─'*72}\n")
            
            for task in phase_tasks:
                status_icon = {
                    TaskStatus.PENDING: "⏳",
                    TaskStatus.IN_PROGRESS: "🔄",
                    TaskStatus.COMPLETED: "✅",
                    TaskStatus.FAILED: "❌",
                    TaskStatus.BLOCKED: "🚫"
                }[task.status]
                
                print(f"{status_icon} [{task.task_id}] {task.description}")
                print(f"   Agente: {task.agent_role.value}")
                print(f"   Estimado: {task.estimated_hours}h")
                if task.dependencies:
                    print(f"   Depende de: {', '.join(task.dependencies)}")
                print()