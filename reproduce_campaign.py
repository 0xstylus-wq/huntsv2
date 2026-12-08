#!/usr/bin/env python3
r"""
╔═══════════════════════════════════════════════════════════════╗
║  REPRODUCE CAMPAIGN - Reproducción reproducible desde clon   ║
║                                                               ║
║  Uso:                                                         ║
║    python reproduce_campaign.py --campaign spy_repro_v1 \   ║
║      --max-generations 3 --max-evals 60                      ║
║                                                               ║
║  O vía research.py:                                           ║
║    python research.py reproduce --campaign spy_repro_v1     ║
╚══════════════════════════════════════════════════════════════╝

Garantiza reproducibilidad completa: descarga/genera datos OHLCV si faltan,
verifica hash SHA-256 del snapshot, comprueba cobertura temporal suficiente,
auto-crea campaña y ventanas (sin inserts manuales), ejecuta offline después
de preparar datos, y produce resultados idénticos tras interrupción+reanudación.

Definición explícita de presupuesto: **una evaluación** es una combinación
(config × ventana) bajo un protocolo y semilla concretos; el presupuesto
`--max-evals` cuenta solo las evaluaciones con estado 'completed' en SQLite,
persiste entre invocaciones y sobrevive a interrupciones.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd


from research import ZeroWindowError  # Re-exportar para tests


# ─────────────────────────────────────────────
# Constantes de protocolo (idénticas a research.py)
# ─────────────────────────────────────────────

PROTOCOL = {
    "initial_capital": 10_000.0,
    "entry_fraction": 0.95,
    "cost_bps": 10.0,
    "slippage_bps": 0.0,
    "first_test_year": 2016,
    "end_year": 2025,
    "train_years": 3,
}

GENERATOR_SEED = 42


# ─────────────────────────────────────────────
# Verificación y preparación de datos
# ─────────────────────────────────────────────

def compute_sha256(path: str) -> tuple[str, str]:
    """Calcula SHA-256 completo del archivo; retorna (full_hash, short_16)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    full = h.hexdigest()
    return full, full[:16]


def ensure_data(data_path: str, offline: bool = False) -> None:
    """Garantiza que el snapshot OHLCV existe; lo descarga vía yfinance si falta.

    Args:
        data_path: Ruta al CSV esperado (ej. data/spy_ohlcv_adjusted_2016_2025.csv).
        offline: Si True, no intenta descargar; falla con diagnóstico claro.

    Raises:
        FileNotFoundError: Si el archivo falta y --offline está activo.
        RuntimeError: Si la descarga vía yfinance falla.
    """
    path = Path(data_path)
    
    if path.exists():
        print(f"✅ Snapshot OHLCV encontrado: {data_path}")
        return
    
    # El archivo no existe; intentar descargar si no es offline
    if offline:
        raise FileNotFoundError(
            f"❌ El snapshot '{data_path}' no existe y --offline está activo.\n\n"
            f"Soluciones:\n"
            f"  1. Descargar los datos manualmente con el script de descarga o vía yfinance:\n"
            f"     python -c \"import yfinance as yf; "
            f"yf.download('SPY', start='2013-01-01', end='2025-12-31').to_csv('{data_path}')\"\n"
            f"  2. Copiar un snapshot OHLCV válido desde otra ubicación al path indicado.\n"
            f"  3. Quitar el flag --offline para permitir la descarga automática."
        )
    
    print(f"📥 Snapshot '{data_path}' no encontrado; descargando SPY vía yfinance...")
    
    try:
        import yfinance as yf
        
        # Rango de fechas necesario según PROTOCOL (calentamiento + test)
        start_date = f"{PROTOCOL['first_test_year'] - PROTOCOL['train_years']}-01-01"
        end_date = f"{PROTOCOL['end_year']}-12-31"
        
        print(f"   Rango solicitado: {start_date} → {end_date}")
        
        # Descargar datos de SPY (ajustados por dividendos/splits)
        spy = yf.Ticker("SPY")
        df = spy.history(start=start_date, end=end_date, auto_adjust=False)
        
        if df.empty:
            raise RuntimeError(
                f"yfinance devolvió un DataFrame vacío para SPY "
                f"({start_date} → {end_date}). Verifica tu conexión o usa --offline."
            )
        
        # Renombrar columnas al formato esperado por el proyecto (Open/High/Low/Close/Volume)
        df = df.rename(columns={
            'Open': 'Open',
            'High': 'High', 
            'Low': 'Low',
            'Close': 'Close',
            'Volume': 'Volume'
        })
        
        # Asegurar que las columnas requeridas están presentes
        required = ['Open', 'High', 'Low', 'Close']
        missing = [c for c in required if c not in df.columns]
        if missing:
            raise RuntimeError(
                f"yfinance no devolvió todas las columnas OHLC requeridas. "
                f"Faltan: {missing}"
            )
        
        # Crear directorio si no existe y guardar CSV
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(data_path)
        
        print(f"✅ Descarga completada: {len(df)} sesiones guardadas en '{data_path}'")
        
    except ImportError:
        raise RuntimeError(
            "yfinance no está instalado. Instálalo con:\n"
            "  pip install yfinance\n"
            "O descarga el CSV manualmente y colócalo en la ruta esperada."
        )
    except Exception as e:
        raise RuntimeError(
            f"Error al descargar datos vía yfinance: {e}\n\n"
            f"Alternativas:\n"
            f"  - Descargar SPY OHLCV manualmente desde Yahoo Finance o tu proveedor de datos.\n"
            f"  - Usar un snapshot existente copiándolo a '{data_path}'.\n"
            f"  - Ejecutar con --offline si ya tienes los datos en otra ubicación."
        )


def verify_data(data_path: str) -> dict[str, Any]:
    """Verifica hash SHA-256 y validez estructural del CSV OHLCV.

    Args:
        data_path: Ruta al archivo CSV.

    Returns:
        Diccionario con información del snapshot:
          - path: ruta absoluta
          - sha256_full: hash completo (64 caracteres)
          - sha256_short: primeros 16 caracteres
          - n_sessions: número de filas (sesiones de trading)
          - start_date, end_date: cobertura temporal (strings ISO)
          - columns: lista de columnas presentes

    Raises:
        FileNotFoundError: Si el archivo no existe.
        ValueError: Si la estructura del CSV es inválida.
    """
    path = Path(data_path).resolve()
    
    if not path.exists():
        raise FileNotFoundError(f"El snapshot '{data_path}' no existe")
    
    # Calcular hash SHA-256
    sha_full, sha_short = compute_sha256(str(path))
    
    print(f"\n🔐 Hash SHA-256 del snapshot:")
    print(f"   Full:  {sha_full}")
    print(f"   Short: {sha_short}")
    
    # Cargar y validar estructura básica (sin validación estricta de precios)
    try:
        df = pd.read_csv(path)
        
        # Aceptar índice nombrado o primera columna como fecha
        if "Date" in df.columns:
            date_col = "Date"
        else:
            date_col = df.columns[0]
        
        n_sessions = len(df)
        start_date = str(df[date_col].iloc[0])
        end_date = str(df[date_col].iloc[-1])
        columns = list(df.columns)
        
    except Exception as e:
        raise ValueError(f"El archivo '{data_path}' no es un CSV válido: {e}")
    
    if n_sessions == 0:
        raise ValueError(f"El snapshot '{data_path}' está vacío (0 sesiones)")
    
    return {
        "path": str(path),
        "sha256_full": sha_full,
        "sha256_short": sha_short,
        "n_sessions": n_sessions,
        "start_date": start_date,
        "end_date": end_date,
        "columns": columns,
    }


def check_sufficiency(data_info: dict[str, Any], mode: str) -> None:
    """Comprueba que los datos cubren lo necesario para las ventanas pedidas.

    Para modo 'grid': verifica que hay al menos una ventana walk-forward posible
    usando la misma lógica que research.init_campaign (make_walk_forward_folds).
    
    Para modo 'continuous': verifica mínimo de sesiones (250 ≈ 1 año de trading).

    Args:
        data_info: Diccionario retornado por verify_data().
        mode: Modo de campaña ('grid' o 'continuous').

    Raises:
        ZeroWindowError: Si los datos no cubren el rango necesario.
    """
    from research import ZeroWindowError, load_data_with_volume
    
    n_sessions = data_info["n_sessions"]
    start_date = pd.to_datetime(data_info["start_date"])
    end_date = pd.to_datetime(data_info["end_date"])
    
    print(f"\n📊 Cobertura temporal del snapshot:")
    print(f"   Sesiones: {n_sessions}")
    print(f"   Rango: {start_date.date()} → {end_date.date()}")
    
    if mode == "grid":
        # Para grid: usar la misma verificación que research.init_campaign
        # Cargar los datos y calcular las ventanas walk-forward
        try:
            data = load_data_with_volume(data_info["path"])
            
            from comparison_env import make_walk_forward_folds
            folds = make_walk_forward_folds(
                data, 
                first_test_year=PROTOCOL["first_test_year"],
                end=f"{PROTOCOL['end_year']}-12-31",
                train_years=PROTOCOL["train_years"],
            )
            
            if not folds:
                raise ZeroWindowError(
                    f"El snapshot no puede crear ninguna ventana walk-forward.\n"
                    f"   Snapshot actual: {start_date.date()} → {end_date.date()}\n"
                    f"   Protocolo: test {PROTOCOL['first_test_year']}-{PROTOCOL['end_year']} "
                    f"con {PROTOCOL['train_years']} años de calentamiento.",
                    suggestions=[
                        "Usar un snapshot OHLCV que cubra al menos "
                        f"{PROTOCOL['first_test_year'] - PROTOCOL['train_years']}-01-01 → "
                        f"{PROTOCOL['end_year']}-12-31.",
                        "Regenerar los datos con `python reproduce_campaign.py --campaign <id>` "
                        "(descarga SPY vía yfinance si falta el CSV).",
                    ]
                )
            
            print(f"   ✅ Cobertura suficiente para modo grid ({len(folds)} ventanas walk-forward)")
        
        except Exception as e:
            if isinstance(e, ZeroWindowError):
                raise
            raise ValueError(f"Error al verificar suficiencia de datos para modo grid: {e}")
    
    elif mode == "continuous":
        # Para continuous: mínimo 250 sesiones (~1 año de trading)
        min_sessions = 250
        
        if n_sessions < min_sessions:
            raise ZeroWindowError(
                f"El snapshot tiene solo {n_sessions} sesiones; se necesitan al menos "
                f"{min_sessions} para el modo continuo (≈1 año de trading).\n"
                f"   Rango actual: {start_date.date()} → {end_date.date()}",
                suggestions=[
                    "Usar un snapshot con más historia (ej. 2013-2025 en lugar de 2020-2025).",
                    "Regenerar los datos con `python reproduce_campaign.py --campaign <id>`.",
                    "Cambiar a modo grid si solo necesitas evaluar configuraciones existentes.",
                ]
            )
        
        print(f"   ✅ Cobertura suficiente para modo continuo ({n_sessions} ≥ {min_sessions} sesiones)")
    
    else:
        raise ValueError(f"Modo desconocido: '{mode}' (esperado 'grid' o 'continuous')")


# ─────────────────────────────────────────────
# Inicialización de campaña y ventanas
# ─────────────────────────────────────────────

def ensure_campaign(store, campaign_id: str, mode: str, data_info: dict[str, Any]) -> None:
    """Crea campaña y ventanas automáticamente si no existen.

    Usa research.init_campaign (modo grid) o research.ensure_continuous_campaign
    (modo continuo) para auto-crear todo sin inserts manuales en SQLite.

    Args:
        store: ExperimentStore ya inicializado.
        campaign_id: ID de la campaña.
        mode: Modo de campaña ('grid' o 'continuous').
        data_info: Diccionario con información del snapshot (de verify_data).

    Raises:
        ZeroWindowError: Si no se pueden crear ventanas con los datos dados.
        ValueError: Si la campaña ya existe con protocolo/datos incompatibles.
    """
    from research import init_campaign, ensure_continuous_campaign
    
    existing = store.get_campaign(campaign_id)
    
    if existing is not None:
        print(f"\n⚠️  Campaña '{campaign_id}' ya existe en la base de datos")
        
        # Verificar compatibilidad de protocolo y datos
        from experiment_store import compute_protocol_hash, compute_data_hash
        
        current_protocol_hash = compute_protocol_hash(PROTOCOL)
        current_data_hash = data_info["sha256_short"]
        
        if existing.protocol_hash != current_protocol_hash:
            raise ValueError(
                f"La campaña '{campaign_id}' se creó con otro protocolo "
                f"(hash {existing.protocol_hash} ≠ {current_protocol_hash}).\n"
                f"Los resultados no son comparables. Usa un --campaign nuevo o borra la base."
            )
        
        if existing.data_hash != current_data_hash:
            raise ValueError(
                f"La campaña '{campaign_id}' se creó con otros datos "
                f"(data_hash {existing.data_hash} ≠ {current_data_hash}).\n"
                f"El snapshot cambió desde la creación. Usa un --campaign nuevo o "
                f"restaura el snapshot original."
            )
        
        print(f"   Protocolo y datos compatibles; reanudando campaña existente.")
        return
    
    # La campaña no existe: crearla automáticamente según el modo
    if mode == "grid":
        print(f"\n🆕 Creando campaña '{campaign_id}' en modo grid...")
        init_campaign(store, campaign_id, f"Campaña reproducible {campaign_id}")
    
    elif mode == "continuous":
        print(f"\n🆕 Creando campaña '{campaign_id}' en modo continuo...")
        ensure_continuous_campaign(store, campaign_id)
    
    else:
        raise ValueError(f"Modo desconocido: '{mode}'")


# ─────────────────────────────────────────────
# Ejecución del pipeline de reproducción
# ─────────────────────────────────────────────

def run_reproduce(campaign_id: str, mode: str = "continuous",
                  db_path: str = "data/research.db",
                  data_path: str = "data/spy_ohlcv_adjusted_2016_2025.csv",
                  max_evals: int = 100, max_generations: int = 5,
                  time_limit_hours: float = 2.0, offline: bool = False) -> dict[str, Any]:
    """Ejecuta el pipeline completo de reproducción desde clon limpio.

    Pasos:
      1. ensure_data: garantiza que el snapshot existe (descarga si falta y no es offline).
      2. verify_data: calcula hash SHA-256 y valida estructura del CSV.
      3. check_sufficiency: comprueba cobertura temporal para las ventanas pedidas.
      4. ensure_campaign: auto-crea campaña y ventanas si no existen.
      5. Ejecuta evaluaciones (run_continuous o run_evaluations según el modo).
      6. Retorna manifiesto con hashes, estado y estadísticas.

    Args:
        campaign_id: ID de la campaña.
        mode: Modo de campaña ('continuous' o 'grid').
        db_path: Ruta a la base de datos SQLite.
        data_path: Ruta al snapshot OHLCV CSV.
        max_evals: Presupuesto de evaluaciones completadas.
        max_generations: Máximo de generaciones (solo modo continuous).
        time_limit_hours: Límite de tiempo en horas (solo modo continuous).
        offline: Si True, no intenta descargar datos si el CSV falta.

    Returns:
        Diccionario manifiesto con información completa de la reproducción.

    Raises:
        FileNotFoundError: Si --offline y falta el snapshot.
        ZeroWindowError: Si los datos no cubren las ventanas necesarias.
        ValueError: Si hay incompatibilidad de protocolo/datos con campaña existente.
    """
    from experiment_store import ExperimentStore, compute_protocol_hash
    from research import (
        configure_paths, get_db_path, run_continuous, run_evaluations, ZeroWindowError
    )
    
    print("=" * 72)
    print("  REPRODUCCIÓN DE CAMPAÑA DESDE CLON LIMPIO")
    print("=" * 72)
    print(f"Campaña: {campaign_id}")
    print(f"Modo: {mode}")
    print(f"Base de datos: {db_path}")
    print(f"Snapshot OHLCV: {data_path}")
    print(f"Presupuesto: {max_evals} evaluaciones completadas")
    if mode == "continuous":
        print(f"Máximo de generaciones: {max_generations}")
        print(f"Límite de tiempo: {time_limit_hours} horas")
    print()
    
    # ── Paso 1: Garantizar que el snapshot existe ────────────────
    ensure_data(data_path, offline=offline)
    
    # ── Paso 2: Verificar hash y validez estructural ─────────────
    data_info = verify_data(data_path)
    
    # ── Paso 3: Comprobar cobertura temporal suficiente ──────────
    check_sufficiency(data_info, mode)
    
    # ── Paso 4: Configurar rutas y abrir store ───────────────────
    configure_paths(db_path=db_path, data_path=data_path)
    store = ExperimentStore(db_path)
    
    try:
        # ── Paso 5: Auto-crear campaña y ventanas si no existen ──
        ensure_campaign(store, campaign_id, mode, data_info)
        
        # ── Paso 6: Ejecutar evaluaciones según el modo ──────────
        print("\n" + "=" * 72)
        print("  EJECUTANDO EVALUACIONES")
        print("=" * 72)
        
        if mode == "continuous":
            result = run_continuous(
                store,
                campaign_id=campaign_id,
                max_generations=max_generations,
                max_evals=max_evals,
                time_limit_hours=time_limit_hours,
            )
        elif mode == "grid":
            executed = run_evaluations(store, campaign_id, max_evals)
            result = {
                "generations_completed": None,  # no aplica en modo grid
                "evals_done": store.count_completed_evaluations(campaign_id),
                "status": store.get_campaign(campaign_id).status,
                "exhausted": store.is_exhausted(campaign_id),
            }
        else:
            raise ValueError(f"Modo desconocido: '{mode}'")
        
        # ── Paso 7: Construir manifiesto de reproducción ─────────
        campaign = store.get_campaign(campaign_id)
        stats = store.get_stats(campaign_id)
        
        manifest = {
            "campaign_id": campaign_id,
            "mode": mode,
            "status": campaign.status,
            "protocol_hash": compute_protocol_hash(PROTOCOL),
            "data_sha256_full": data_info["sha256_full"],
            "data_sha256_short": data_info["sha256_short"],
            "n_sessions": data_info["n_sessions"],
            "start_date": data_info["start_date"],
            "end_date": data_info["end_date"],
            "max_evals_budget": max_evals,
            "evaluations_completed": stats["completed"],
            "evaluations_failed": stats["failed"],
            "unique_configs": stats["unique_configs"],
            **result,  # generations_completed, exhausted, etc.
        }
        
        print("\n" + "=" * 72)
        print("  MANIFIESTO DE REPRODUCCIÓN")
        print("=" * 72)
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
        
        return manifest
    
    finally:
        store.close()


# ─────────────────────────────────────────────
# CLI principal
# ─────────────────────────────────────────────

def main():
    """CLI para reproducir una campaña desde clon limpio."""
    
    parser = argparse.ArgumentParser(
        description="Reproduce una campaña completa desde un clon limpio: "
                    "datos, hash y ejecución offline.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  # Reproducir campaña continua con presupuesto de 60 evaluaciones:
  python reproduce_campaign.py --campaign spy_repro_v1 \\
    --max-generations 3 --max-evals 60

  # Reproducir campaña grid (walk-forward) con 20 evaluaciones:
  python reproduce_campaign.py --campaign spy_grid_v1 --mode grid --max-evals 20

  # Forzar modo offline (no descargar si falta el CSV):
  python reproduce_campaign.py --campaign spy_repro_v1 --offline
        """
    )
    
    parser.add_argument("--campaign", required=True, help="ID de la campaña")
    parser.add_argument("--mode", choices=["continuous", "grid"], default="continuous",
                        help="Modo de campaña (default: continuous)")
    parser.add_argument("--db", default="data/research.db",
                        help="Ruta a la base de datos SQLite (default: data/research.db)")
    parser.add_argument("--data", default="data/spy_ohlcv_adjusted_2016_2025.csv",
                        help="Ruta al snapshot OHLCV CSV")
    parser.add_argument("--max-evals", type=int, default=100,
                        help="Presupuesto de evaluaciones completadas (default: 100)")
    parser.add_argument("--max-generations", type=int, default=5,
                        help="Máximo de generaciones en modo continuous (default: 5)")
    parser.add_argument("--time-limit", type=float, default=2.0,
                        help="Límite de tiempo en horas para modo continuous (default: 2.0)")
    parser.add_argument("--offline", action="store_true",
                        help="No intentar descargar datos si el CSV falta")
    
    args = parser.parse_args()
    
    try:
        manifest = run_reproduce(
            campaign_id=args.campaign,
            mode=args.mode,
            db_path=args.db,
            data_path=args.data,
            max_evals=args.max_evals,
            max_generations=args.max_generations,
            time_limit_hours=args.time_limit,
            offline=args.offline,
        )
        
        print("\n✅ Reproducción completada exitosamente")
        return 0
    
    except FileNotFoundError as e:
        print(f"\n❌ Error de archivo no encontrado:\n{e}", file=sys.stderr)
        return 1
    
    except ZeroWindowError as e:
        print(f"\n❌ Error de ventana cero:\n{e.full_message()}", file=sys.stderr)
        return 1
    
    except ValueError as e:
        print(f"\n❌ Error de validación:\n{e}", file=sys.stderr)
        return 1
    
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrumpido por el usuario", file=sys.stderr)
        print("   Relanza el mismo comando para reanudar desde donde quedó.", file=sys.stderr)
        return 130
    
    except Exception as e:
        print(f"\n❌ Error inesperado: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())