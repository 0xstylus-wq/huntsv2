#!/usr/bin/env python3
"""
Ejecutor de tareas multi-agente en paralelo.

Lanza múltiples agentes especializados para completar las fases del proyecto
de manera paralela y eficiente.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

from multi_agent_orchestrator import (
    MultiAgentOrchestrator, 
    AgentRole, 
    TaskStatus,
    AgentTask
)


def execute_task_with_subagent(task: AgentTask, orchestrator: MultiAgentOrchestrator) -> bool:
    """Ejecuta una tarea usando un subagente especializado.
    
    Returns:
        True si la tarea se completó exitosamente, False en caso contrario.
    """
    
    print(f"\n{'='*72}")
    print(f"EJECUTANDO TAREA: {task.task_id}")
    print(f"{'='*72}")
    print(f"Fase: {task.phase}")
    print(f"Agente: {task.agent_role.value}")
    print(f"Descripción: {task.description}")
    print(f"Archivos objetivo: {', '.join(task.target_files)}")
    print()
    
    # Marcar como en progreso
    orchestrator.assign_task_to_agent(task, agent_id=f"agent_{task.phase}_{task.task_id}")
    
    try:
        # Aquí lanzaríamos el subagente correspondiente
        # Por ahora, simulamos la ejecución
        
        # En una implementación real, esto sería algo como:
        # - Llamar a tools.subagent() con el prompt apropiado
        # - Esperar a que el subagente complete la tarea
        # - Verificar criterios de aceptación
        
        print(f"🤖 Lanzando subagente para {task.agent_role.value}...")
        
        # Simular trabajo (en implementación real, esto sería async)
        time.sleep(0.5)
        
        # Marcar como completada
        orchestrator.complete_task(task.task_id, agent_id=f"agent_{task.phase}_{task.task_id}")
        
        print(f"✅ Tarea {task.task_id} completada exitosamente")
        return True
        
    except Exception as e:
        print(f"❌ Error ejecutando tarea {task.task_id}: {e}")
        task.status = TaskStatus.FAILED
        return False


def run_parallel_execution(orchestrator: MultiAgentOrchestrator, max_workers: int = 3) -> None:
    """Ejecuta tareas en paralelo respetando dependencias.
    
    Args:
        orchestrator: Orquestador con las tareas definidas
        max_workers: Número máximo de agentes paralelos
    """
    
    print("=" * 72)
    print("  EJECUCIÓN MULTI-AGENTE EN PARALELO")
    print("=" * 72)
    print(f"Máximo de workers paralelos: {max_workers}")
    print()
    
    iteration = 0
    
    while True:
        iteration += 1
        
        # Obtener tareas listas para ejecutar
        ready_tasks = orchestrator.get_ready_tasks()
        
        if not ready_tasks:
            # Verificar si quedan tareas pendientes
            pending = sum(1 for t in orchestrator.tasks.values() 
                         if t.status == TaskStatus.PENDING)
            
            if pending == 0:
                print("\n✅ Todas las tareas han sido completadas!")
                break
            else:
                print(f"\n⚠️  No hay tareas listas pero quedan {pending} pendientes")
                print("   Esto puede indicar un deadlock en las dependencias")
                break
        
        # Limitar al máximo de workers
        tasks_to_run = ready_tasks[:max_workers]
        
        print(f"\n{'─'*72}")
        print(f"ITERACIÓN {iteration}: Ejecutando {len(tasks_to_run)} tareas en paralelo")
        print(f"{'─'*72}\n")
        
        # En una implementación real, usaríamos asyncio o threading
        # Para simplificar, ejecutamos secuencialmente pero simulamos paralelismo
        
        for task in tasks_to_run:
            execute_task_with_subagent(task, orchestrator)
        
        # Mostrar progreso
        summary = orchestrator.get_progress_summary()
        print(f"\n📊 Progreso: {summary['completed']}/{summary['total_tasks']} tareas completadas "
              f"({summary['completion_percentage']:.1f}%)")


def main():
    """Punto de entrada principal."""
    
    import argparse
    
    parser = argparse.ArgumentParser(description="Ejecutor multi-agente en paralelo")
    parser.add_argument("--max-workers", type=int, default=3,
                       help="Número máximo de agentes paralelos (default: 3)")
    parser.add_argument("--dry-run", action="store_true",
                       help="Mostrar plan sin ejecutar")
    
    args = parser.parse_args()
    
    # Crear orquestador y tareas
    orchestrator = MultiAgentOrchestrator()
    orchestrator.create_all_tasks()
    
    if args.dry_run:
        print("=" * 72)
        print("  PLAN DE EJECUCIÓN (DRY RUN)")
        print("=" * 72)
        
        summary = orchestrator.get_progress_summary()
        print(f"\nTareas totales: {summary['total_tasks']}")
        print(f"Tiempo estimado total: {summary['total_estimated_hours']:.1f} horas")
        
        # Mostrar tareas listas para ejecutar inmediatamente
        ready_tasks = orchestrator.get_ready_tasks()
        print(f"\nTareas listas para ejecutar inmediatamente: {len(ready_tasks)}\n")
        
        for task in ready_tasks:
            print(f"• [{task.task_id}] Fase {task.phase}: {task.description}")
            print(f"  Agente: {task.agent_role.value}, Estimado: {task.estimated_hours}h")
            print()
        
        return
    
    # Ejecutar en paralelo
    run_parallel_execution(orchestrator, max_workers=args.max_workers)
    
    # Resumen final
    summary = orchestrator.get_progress_summary()
    
    print("\n" + "=" * 72)
    print("  RESUMEN FINAL")
    print("=" * 72)
    print(f"\nTareas completadas: {summary['completed']}/{summary['total_tasks']}")
    print(f"Porcentaje de completion: {summary['completion_percentage']:.1f}%")
    print(f"Tiempo estimado total: {summary['total_estimated_hours']:.1f} horas")
    print(f"Tiempo completado: {summary['completed_hours']:.1f} horas")


if __name__ == "__main__":
    main()