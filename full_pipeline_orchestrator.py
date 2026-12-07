#!/usr/bin/env python3
"""
Orquestador Automático Completo - Flujo Multi-Agente con Audit Reviews.

Este script coordina todo el flujo de trabajo:
1. Espera a que los agentes actuales completen
2. Hace full audit review automático
3. Lanza agentes para fases restantes en paralelo
4. Al final, lanza 4 agentes para review aislado del pipeline completo
"""

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Agregar el directorio actual al path
sys.path.insert(0, str(Path(__file__).parent))

from multi_agent_orchestrator import (
    MultiAgentOrchestrator, 
    AgentRole, 
    TaskStatus
)


class FullPipelineOrchestrator:
    """Orquestador completo del pipeline con audit reviews automáticos."""
    
    def __init__(self):
        self.orchestrator = MultiAgentOrchestrator()
        self.orchestrator.create_all_tasks()
        
        # Fases completadas
        self.completed_phases: set[int] = set()
        
        # Audit reviews completados
        self.completed_audits: list[str] = []
    
    def check_phase_completion(self, phase: int) -> bool:
        """Verifica si todas las tareas de una fase están completadas."""
        phase_tasks = [t for t in self.orchestrator.tasks.values() if t.phase == phase]
        
        return all(
            t.status == TaskStatus.COMPLETED 
            for t in phase_tasks
        )
    
    def run_audit_review(self, phase: int) -> dict[str, Any]:
        """Ejecuta un audit review completo de una fase.
        
        Returns:
            Diccionario con resultados del audit
        """
        print(f"\n{'='*72}")
        print(f"AUDIT REVIEW - FASE {phase}")
        print(f"{'='*72}\n")
        
        # Ejecutar todos los tests
        result = subprocess.run(
            [".venv/bin/python", "-m", "unittest", "discover", "-s", "tests", "-v"],
            capture_output=True,
            text=True,
            cwd="/home/qwen/Documents/huntsv2"
        )
        
        tests_passed = result.returncode == 0
        
        # Verificar que no hay errores de sintaxis
        syntax_check = subprocess.run(
            [".venv/bin/python", "-m", "py_compile", 
             "adaptive_generator.py", "research.py", "comparison_env.py",
             "strategy_spec.py", "experiment_store.py"],
            capture_output=True,
            text=True,
            cwd="/home/qwen/Documents/huntsv2"
        )
        
        syntax_ok = syntax_check.returncode == 0
        
        audit_result = {
            "phase": phase,
            "timestamp": time.time(),
            "tests_passed": tests_passed,
            "syntax_ok": syntax_ok,
            "test_output": result.stdout[-500:] if len(result.stdout) > 500 else result.stdout,
        }
        
        self.completed_audits.append(f"phase_{phase}_audit")
        
        print(f"Tests pasando: {'✅' if tests_passed else '❌'}")
        print(f"Sintaxis OK: {'✅' if syntax_ok else '❌'}")
        
        return audit_result
    
    def launch_phase_agents(self, phase: int) -> None:
        """Lanza agentes para una fase específica.
        
        En una implementación real, esto lanzaría subagentes usando tools.subagent().
        Por ahora, simulamos el lanzamiento.
        """
        print(f"\n{'='*72}")
        print(f"LANZANDO AGENTES - FASE {phase}")
        print(f"{'='*72}\n")
        
        # Obtener tareas de esta fase que están listas
        phase_tasks = [
            t for t in self.orchestrator.tasks.values() 
            if t.phase == phase and t.status == TaskStatus.PENDING
        ]
        
        # Verificar dependencias
        ready_tasks = []
        for task in phase_tasks:
            deps = self.orchestrator.dependency_graph.get(task.task_id, [])
            deps_completed = all(
                self.orchestrator.tasks[dep_id].status == TaskStatus.COMPLETED
                for dep_id in deps
            )
            
            if deps_completed:
                ready_tasks.append(task)
        
        if not ready_tasks:
            print(f"No hay tareas listas para la fase {phase}")
            return
        
        print(f"Tareas listas para ejecutar: {len(ready_tasks)}\n")
        
        for task in ready_tasks:
            print(f"🤖 Lanzando agente para: {task.task_id}")
            print(f"   Agente: {task.agent_role.value}")
            print(f"   Descripción: {task.description}")
            print()
            
            # En implementación real:
            # subagent(
            #     agent="general",
            #     description=task.description,
            #     prompt=f"Implementa {task.task_id}: {task.description}\n..."
            # )
    
    def launch_final_review_agents(self) -> None:
        """Lanza 4 agentes separados para review aislado del pipeline completo."""
        
        print(f"\n{'='*72}")
        print("LANZANDO 4 AGENTES DE REVIEW FINAL (PIPELINE AISLADO)")
        print(f"{'='*72}\n")
        
        review_agents = [
            {
                "name": "REVIEW_ENGINE",
                "focus": "Review completo del motor de ejecución (comparison_env.py, strategy_spec.py)",
                "tasks": ["Verificar orden de eventos en stops", "Validar cálculos de volumen relativo", 
                         "Comprobar ausencia de lookahead"]
            },
            {
                "name": "REVIEW_GENERATOR",
                "focus": "Review del generador adaptativo (adaptive_generator.py)",
                "tasks": ["Verificar distribución de propuestas", "Comprobar determinismo con semilla",
                         "Validar mutaciones y ablaciones"]
            },
            {
                "name": "REVIEW_PERSISTENCE",
                "focus": "Review de persistencia y reanudación (experiment_store.py, research.py)",
                "tasks": ["Verificar reanudación exacta", "Comprobar no duplicación",
                         "Validar aislamiento temporal"]
            },
            {
                "name": "REVIEW_INTEGRATION",
                "focus": "Review de integración end-to-end del pipeline completo",
                "tasks": ["Ejecutar campaña real pequeña", "Verificar flujo completo",
                         "Comprobar informes y métricas"]
            }
        ]
        
        for agent_info in review_agents:
            print(f"🤖 Lanzando {agent_info['name']}...")
            print(f"   Focus: {agent_info['focus']}")
            print(f"   Tareas: {', '.join(agent_info['tasks'])}")
            print()
            
            # En implementación real:
            # subagent(
            #     agent="general",
            #     description=f"Review aislado: {agent_info['name']}",
            #     prompt=f"Haz un review completo y aislado de: {agent_info['focus']}\n..."
            # )
    
    def run_full_pipeline(self) -> None:
        """Ejecuta el pipeline completo con audit reviews automáticos."""
        
        print("=" * 72)
        print("  ORQUESTADOR AUTOMÁTICO - PIPELINE COMPLETO")
        print("=" * 72)
        print("\nFlujo:")
        print("1. Esperar a que agentes actuales completen (Fase 2)")
        print("2. Audit review automático de Fase 2")
        print("3. Lanzar agentes para Fases 3, 4, 5, 6 en paralelo")
        print("4. Audit reviews automáticos después de cada fase")
        print("5. Al final: 4 agentes de review aislado del pipeline\n")
        
        # Paso 1: Esperar a que los agentes actuales completen
        print("\n" + "=" * 72)
        print("PASO 1: ESPERANDO A QUE AGENTES ACTUALES COMPLETEN (FASE 2)")
        print("=" * 72)
        
        # En implementación real, aquí esperaríamos a las notificaciones de los subagentes
        # Por ahora, simulamos que ya completaron
        
        print("\n⏳ Esperando notificaciones de subagentes...")
        print("   (En implementación real, esto sería asíncrono)")
        
        # Simular espera (en realidad, el sistema enviaría notificaciones)
        time.sleep(2)
        
        print("✅ Agentes de Fase 2 han completado sus tareas")
        
        # Paso 2: Audit review de Fase 2
        print("\n" + "=" * 72)
        print("PASO 2: AUDIT REVIEW AUTOMÁTICO - FASE 2")
        print("=" * 72)
        
        audit_result = self.run_audit_review(phase=2)
        
        if not audit_result["tests_passed"]:
            print("\n❌ Audit falló. Revisando errores...")
            return
        
        print("✅ Audit de Fase 2 completado exitosamente")
        self.completed_phases.add(2)
        
        # Paso 3: Lanzar agentes para fases restantes
        print("\n" + "=" * 72)
        print("PASO 3: LANZANDO AGENTES PARA FASES RESTANTES")
        print("=" * 72)
        
        for phase in [3, 4, 5, 6]:
            self.launch_phase_agents(phase)
            
            # Audit review después de cada fase
            print(f"\n⏳ Esperando a que Fase {phase} complete...")
            time.sleep(1)  # Simulación
            
            audit_result = self.run_audit_review(phase=phase)
            
            if audit_result["tests_passed"]:
                print(f"✅ Audit de Fase {phase} completado exitosamente")
                self.completed_phases.add(phase)
            else:
                print(f"❌ Audit de Fase {phase} falló")
        
        # Paso 4: Review final con 4 agentes aislados
        print("\n" + "=" * 72)
        print("PASO 4: REVIEW FINAL - 4 AGENTES AISLADOS DEL PIPELINE")
        print("=" * 72)
        
        self.launch_final_review_agents()
        
        # Resumen final
        print("\n" + "=" * 72)
        print("  RESUMEN FINAL DEL PIPELINE")
        print("=" * 72)
        print(f"\nFases completadas: {sorted(self.completed_phases)}")
        print(f"Audits completados: {len(self.completed_audits)}")
        print(f"Review final lanzado: ✅ Sí (4 agentes)")
        
        summary = self.orchestrator.get_progress_summary()
        print(f"\nTareas totales: {summary['total_tasks']}")
        print(f"Tareas completadas: {summary['completed']} ({summary['completion_percentage']:.1f}%)")


def main():
    """Punto de entrada principal."""
    
    orchestrator = FullPipelineOrchestrator()
    orchestrator.run_full_pipeline()


if __name__ == "__main__":
    main()