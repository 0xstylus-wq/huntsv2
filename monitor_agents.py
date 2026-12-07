#!/usr/bin/env python3
"""
Script de Monitoreo Continuo - Supervisa el progreso de los agentes activos.

Monitorea:
- Estado de los 3 agentes restantes (Fases 4, 5, 6)
- Tests pasando/fallando
- Cambios en el repositorio
- Notificaciones automáticas cuando un agente complete
"""

import subprocess
import time
from pathlib import Path
from datetime import datetime


def check_tests():
    """Ejecuta todos los tests y retorna el estado."""
    result = subprocess.run(
        [".venv/bin/python", "-m", "unittest", "discover", "-s", "tests"],
        capture_output=True,
        text=True,
        cwd="/home/qwen/Documents/huntsv2"
    )
    
    output = result.stdout + result.stderr
    
    # Extraer resumen
    if "OK" in output:
        return {"status": "PASS", "output": output[-500:]}
    elif "FAILED" in output:
        return {"status": "FAIL", "output": output[-500:]}
    else:
        return {"status": "UNKNOWN", "output": output[-500:]}


def check_git_status():
    """Verifica el estado del repositorio git."""
    result = subprocess.run(
        ["git", "status", "--short"],
        capture_output=True,
        text=True,
        cwd="/home/qwen/Documents/huntsv2"
    )
    
    changes = result.stdout.strip()
    return {"has_changes": bool(changes), "changes": changes}


def check_agents_status():
    """Verifica el estado de los agentes activos."""
    # Los agentes envían notificaciones automáticas cuando completan
    # Por ahora, solo verificamos si hay nuevos archivos creados
    
    new_files = []
    
    # Fase 4: benchmark_comparison.py
    if Path("/home/qwen/Documents/huntsv2/benchmark_comparison.py").exists():
        new_files.append("benchmark_comparison.py (Fase 4)")
    
    # Fase 5: tests/test_acceptance_loop.py
    if Path("/home/qwen/Documents/huntsv2/tests/test_acceptance_loop.py").exists():
        new_files.append("tests/test_acceptance_loop.py (Fase 5)")
    
    # Fase 6: TUTORIAL.md, INFORME_EJECUTIVO_FINAL.md
    if Path("/home/qwen/Documents/huntsv2/TUTORIAL.md").exists():
        new_files.append("TUTORIAL.md (Fase 6)")
    if Path("/home/qwen/Documents/huntsv2/INFORME_EJECUTIVO_FINAL.md").exists():
        new_files.append("INFORME_EJECUTIVO_FINAL.md (Fase 6)")
    
    return {"new_files": new_files}


def main():
    """Loop principal de monitoreo."""
    
    print("=" * 72)
    print("  MONITOREO CONTINUO - AGENTES FASES 4-6")
    print("=" * 72)
    print(f"Iniciado: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    
    iteration = 0
    
    while True:
        iteration += 1
        
        print(f"\n{'─'*72}")
        print(f"ITERACIÓN {iteration} - {datetime.now().strftime('%H:%M:%S')}")
        print(f"{'─'*72}\n")
        
        # Verificar tests
        print("🧪 VERIFICANDO TESTS...")
        test_result = check_tests()
        print(f"   Estado: {test_result['status']}")
        
        # Verificar cambios en git
        print("\n📁 VERIFICANDO CAMBIOS EN REPOSITORIO...")
        git_status = check_git_status()
        if git_status['has_changes']:
            print(f"   ⚠️  Hay cambios sin commitear:")
            for line in git_status['changes'].split('\n')[:5]:
                print(f"      {line}")
        else:
            print("   ✅ Repositorio limpio")
        
        # Verificar archivos nuevos de agentes
        print("\n🤖 VERIFICANDO ARCHIVOS DE AGENTES...")
        agents_status = check_agents_status()
        if agents_status['new_files']:
            print(f"   📄 Nuevos archivos detectados:")
            for file in agents_status['new_files']:
                print(f"      • {file}")
        else:
            print("   ⏳ Esperando archivos de agentes...")
        
        # Resumen
        print("\n📊 RESUMEN:")
        print(f"   Tests: {test_result['status']}")
        print(f"   Cambios git: {'Sí' if git_status['has_changes'] else 'No'}")
        print(f"   Archivos nuevos: {len(agents_status['new_files'])}")
        
        # Esperar antes de la próxima iteración
        print("\n⏳ Esperando 30 segundos antes de la próxima verificación...")
        time.sleep(30)


if __name__ == "__main__":
    main()