"""
╔═══════════════════════════════════════════════════════════════╗
║  RUN COMPLETE SYSTEM - Orquestador Principal                 ║
║                                                               ║
║  Ejecuta todo el pipeline de trading:                        ║
║  1. Walk-forward optimization                                ║
║  2. Entrenamiento del modelo final                           ║
║  3. Paper trading automatizado                               ║
║  4. Dashboard en tiempo real                                 ║
╚═══════════════════════════════════════════════════════════════╝

Uso: python run_complete_system.py [--mode MODE]

Modos:
  full     - Ejecuta todo el pipeline (recomendado la primera vez)
  train    - Solo entrena el modelo
  paper    - Solo ejecuta paper trading
  dashboard- Solo abre el dashboard
  optimize - Solo walk-forward optimization
"""

import argparse
import subprocess
import sys
import os
from datetime import datetime

def print_banner():
    """Banner del sistema."""
    print("\n" + "=" * 70)
    print("  🚀 SPY STRATEGY SYSTEM - Complete Pipeline")
    print("=" * 70)
    print(f"\n📅 Fecha: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"📁 Directorio: {os.getcwd()}\n")

def check_dependencies():
    """Verifica que todas las dependencias estén instaladas."""
    
    required_packages = [
        'yfinance',
        'pandas', 
        'numpy',
        'torch',
        'stable_baselines3',
        'gymnasium',
        'streamlit',
        'plotly'
    ]
    
    print("🔍 Verificando dependencias...")
    
    missing = []
    for package in required_packages:
        try:
            __import__(package)
            print(f"   ✅ {package}")
        except ImportError:
            print(f"   ❌ {package} (FALTA)")
            missing.append(package)
    
    if missing:
        print(f"\n⚠️  Faltan {len(missing)} paquetes:")
        print(f"   pip install {' '.join(missing)}")
        return False
    
    print("\n✅ Todas las dependencias instaladas\n")
    return True

def run_walk_forward():
    """Ejecuta walk-forward optimization."""
    
    print("\n" + "=" * 70)
    print("  PASO 1: WALK-FORWARD OPTIMIZATION")
    print("=" * 70)
    
    result = subprocess.run([sys.executable, "walk_forward.py"], 
                          capture_output=False)
    
    if result.returncode == 0:
        print("\n✅ Walk-forward completion exitoso")
        return True
    else:
        print("\n❌ Error en walk-forward optimization")
        return False

def run_training():
    """Entrena el modelo final."""
    
    print("\n" + "=" * 70)
    print("  PASO 2: ENTRENAMIENTO DEL MODELO FINAL")
    print("=" * 70)
    
    result = subprocess.run([sys.executable, "rl_ppo.py"], 
                          capture_output=False)
    
    if result.returncode == 0:
        print("\n✅ Entrenamiento completado")
        
        # Verificar que el modelo se guardó
        if os.path.exists("ppo_spy_model.zip"):
            size_mb = os.path.getsize("ppo_spy_model.zip") / (1024 * 1024)
            print(f"   📦 Modelo guardado: ppo_spy_model.zip ({size_mb:.1f} MB)")
            return True
        else:
            print("   ⚠️  Advertencia: No se encontró el archivo del modelo")
            return False
    else:
        print("\n❌ Error en entrenamiento")
        return False

def run_paper_trading(duration_minutes=5):
    """Ejecuta paper trading."""
    
    print("\n" + "=" * 70)
    print(f"  PASO 3: PAPER TRADING ({duration_minutes} minutos)")
    print("=" * 70)
    
    # Modificar el script para pasar la duración como argumento
    # Por ahora, ejecutamos con duración corta para prueba
    
    result = subprocess.run([sys.executable, "paper_trading.py"], 
                          capture_output=False)
    
    if result.returncode == 0:
        print("\n✅ Paper trading completado")
        
        # Verificar que se creó el log
        if os.path.exists("paper_trading_log.json"):
            size_kb = os.path.getsize("paper_trading_log.json") / 1024
            print(f"   📝 Log guardado: paper_trading_log.json ({size_kb:.1f} KB)")
            return True
        else:
            print("   ⚠️  Advertencia: No se encontró el archivo de log")
            return False
    else:
        print("\n❌ Error en paper trading")
        return False

def run_dashboard():
    """Abre el dashboard en el navegador."""
    
    print("\n" + "=" * 70)
    print("  PASO 4: DASHBOARD EN TIEMPO REAL")
    print("=" * 70)
    
    print("\n🌐 Iniciando Streamlit Dashboard...")
    print("   El dashboard se abrirá en tu navegador automáticamente")
    print("   Presiona Ctrl+C para detenerlo\n")
    
    try:
        subprocess.run([sys.executable, "-m", "streamlit", "run", "dashboard.py"], 
                      check=True)
    except KeyboardInterrupt:
        print("\n\n✅ Dashboard detenido por el usuario")
        return True
    except Exception as e:
        print(f"\n❌ Error al iniciar dashboard: {e}")
        return False

def run_full_pipeline():
    """Ejecuta el pipeline completo."""
    
    print_banner()
    
    # Paso 0: Verificar dependencias
    if not check_dependencies():
        print("\n⚠️  Instala las dependencias faltantes antes de continuar.")
        return False
    
    # Paso 1: Walk-forward optimization (opcional, puede tomar tiempo)
    response = input("\n¿Ejecutar walk-forward optimization? (s/n, recomendado para validación): ")
    if response.lower() == 's':
        if not run_walk_forward():
            print("\n⚠️  Walk-forward falló. ¿Continuar de todos modos? (s/n): ")
            if input().lower() != 's':
                return False
    
    # Paso 2: Entrenar modelo
    if not run_training():
        print("\n❌ Pipeline abortado en entrenamiento.")
        return False
    
    # Paso 3: Paper trading
    response = input("\n¿Ejecutar paper trading? (s/n): ")
    if response.lower() == 's':
        duration = input("Duración en minutos (default 5): ").strip() or "5"
        if not run_paper_trading(int(duration)):
            print("\n⚠️  Paper trading falló. ¿Continuar al dashboard? (s/n): ")
            if input().lower() != 's':
                return False
    
    # Paso 4: Dashboard
    response = input("\n¿Abrir dashboard en tiempo real? (s/n): ")
    if response.lower() == 's':
        run_dashboard()
    
    print("\n" + "=" * 70)
    print("  ✅ PIPELINE COMPLETADO EXITOSAMENTE")
    print("=" * 70)
    print("""
📊 Resumen de Archivos Generados:
   - ppo_spy_model.zip          (Modelo entrenado)
   - paper_trading_log.json     (Historial de operaciones)
   - walk_forward_results_*.json (Resultados de optimización)

🚀 Próximos Pasos:
   1. Revisar los resultados en el dashboard
   2. Analizar el log de paper trading
   3. Ajustar hiperparámetros si es necesario
   4. Considerar integration con broker real (con cuidado!)
""")
    
    return True

def main():
    """Función principal."""
    
    parser = argparse.ArgumentParser(description="SPY Strategy System - Complete Pipeline")
    parser.add_argument("--mode", choices=["full", "train", "paper", "dashboard", "optimize"], 
                       default="full",
                       help="Modo de ejecución (default: full)")
    
    args = parser.parse_args()
    
    if args.mode == "full":
        run_full_pipeline()
    
    elif args.mode == "train":
        print_banner()
        check_dependencies()
        run_training()
    
    elif args.mode == "paper":
        print_banner()
        check_dependencies()
        
        # Verificar que el modelo existe
        if not os.path.exists("ppo_spy_model.zip"):
            print("\n❌ Error: No se encontró ppo_spy_model.zip")
            print("   Ejecuta primero: python run_complete_system.py --mode train")
            sys.exit(1)
        
        duration = input("Duración del paper trading en minutos (default 5): ").strip() or "5"
        run_paper_trading(int(duration))
    
    elif args.mode == "dashboard":
        print_banner()
        check_dependencies()
        
        # Verificar que existe el log
        if not os.path.exists("paper_trading_log.json"):
            print("\n⚠️  Advertencia: No se encontró paper_trading_log.json")
            print("   El dashboard mostrará datos limitados.")
            response = input("¿Continuar de todos modos? (s/n): ")
            if response.lower() != 's':
                sys.exit(0)
        
        run_dashboard()
    
    elif args.mode == "optimize":
        print_banner()
        check_dependencies()
        run_walk_forward()

if __name__ == "__main__":
    main()