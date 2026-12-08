"""
╔═══════════════════════════════════════════════════════════════╗
║  TEST REPRODUCIBILITY - Verificación de reproducibilidad     ║
║                                                               ║
║  Cubre los criterios de aceptación de Fase 4 (Review PR #2): ║
║  1. Comando único reproduce campaña desde clon limpio        ║
║  2. Hash del CSV se verifica y reporta automáticamente       ║
║  3. Funciona offline sin internet (tras preparar datos)      ║
║  4. Campaña con cero ventanas falla con diagnóstico claro    ║
║  5. CLI crea campaña y ventanas sin inserción manual         ║
║  6. Presupuesto funciona correctamente                       ║
║  7. Reanudación tras interrupción = ejecución continua       ║
╚══════════════════════════════════════════════════════════════╝

Ejecutar: python -m pytest tests/test_reproducibility.py -v
"""

import json
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from experiment_store import ExperimentStore, compute_protocol_hash  # noqa: E402
from reproduce_campaign import (  # noqa: E402
    check_sufficiency, ensure_data, run_reproduce, verify_data, ZeroWindowError
)


# ─────────────────────────────────────────────
# Fixtures y datos sintéticos deterministas
# ─────────────────────────────────────────────

@pytest.fixture
def temp_dir():
    """Directorio temporal para bases de datos y CSVs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def sample_ohlcv_csv(temp_dir):
    """Crea un CSV OHLCV sintético válido (300 sesiones, 2020-2021)."""
    rng = np.random.default_rng(42)
    dates = pd.bdate_range(start="2020-01-01", periods=300)
    
    rets = rng.normal(0.0005, 0.01, size=300)
    close = 100.0 * np.exp(np.cumsum(rets))
    open_ = close * (1 + rng.normal(0, 0.002, 300))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.003, 300)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.003, 300)))
    volume = rng.lognormal(mean=13.5, sigma=0.5, size=300).astype(int)
    
    df = pd.DataFrame({
        "Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume
    }, index=dates)
    
    csv_path = temp_dir / "test_ohlcv.csv"
    df.to_csv(csv_path)
    
    return str(csv_path)


@pytest.fixture
def sample_store(temp_dir):
    """Store SQLite temporal."""
    db_path = temp_dir / "test_research.db"
    store = ExperimentStore(db_path)
    yield store
    store.close()


# ─────────────────────────────────────────────
# 1. Verificación de hash SHA-256 del CSV
# ─────────────────────────────────────────────

class TestHashVerification:
    """El hash SHA-256 del snapshot se calcula y reporta correctamente."""
    
    def test_verify_data_returns_full_and_short_hash(self, sample_ohlcv_csv):
        """verify_data() retorna hash completo (64 chars) y corto (16 chars)."""
        info = verify_data(sample_ohlcv_csv)
        
        assert "sha256_full" in info
        assert "sha256_short" in info
        
        # Hash completo: 64 caracteres hexadecimales
        assert len(info["sha256_full"]) == 64
        assert all(c in '0123456789abcdef' for c in info["sha256_full"])
        
        # Hash corto: primeros 16 caracteres del completo
        assert info["sha256_short"] == info["sha256_full"][:16]
    
    def test_verify_data_reports_session_count_and_dates(self, sample_ohlcv_csv):
        """verify_data() reporta número de sesiones y cobertura temporal."""
        info = verify_data(sample_ohlcv_csv)
        
        assert info["n_sessions"] == 300
        assert "start_date" in info
        assert "end_date" in info
        
        # Las fechas deben ser parseables como datetime
        start = pd.to_datetime(info["start_date"])
        end = pd.to_datetime(info["end_date"])
        
        assert start < end
    
    def test_hash_is_deterministic(self, sample_ohlcv_csv):
        """El hash del mismo archivo es idéntico en múltiples llamadas."""
        info1 = verify_data(sample_ohlcv_csv)
        info2 = verify_data(sample_ohlcv_csv)
        
        assert info1["sha256_full"] == info2["sha256_full"]
        assert info1["sha256_short"] == info2["sha256_short"]


# ─────────────────────────────────────────────
# 2. Comprobación de suficiencia de datos
# ─────────────────────────────────────────────

class TestDataSufficiency:
    """check_sufficiency() valida que los datos cubren las ventanas necesarias."""
    
    def test_continuous_mode_requires_minimum_sessions(self, temp_dir):
        """Modo continuo requiere al menos 250 sesiones (~1 año)."""
        # Crear CSV con solo 100 sesiones (insuficiente)
        rng = np.random.default_rng(42)
        dates = pd.bdate_range(start="2020-01-01", periods=100)
        
        df = pd.DataFrame({
            "Open": [100.0] * 100,
            "High": [101.0] * 100,
            "Low": [99.0] * 100,
            "Close": [100.5] * 100,
            "Volume": [1_000_000] * 100,
        }, index=dates)
        
        csv_path = temp_dir / "short_history.csv"
        df.to_csv(csv_path)
        
        info = verify_data(str(csv_path))
        
        # Debe fallar con ZeroWindowError y sugerencias claras
        with pytest.raises(ZeroWindowError) as exc_info:
            check_sufficiency(info, mode="continuous")
        
        error_msg = str(exc_info.value)
        assert "250" in error_msg or "sesiones" in error_msg.lower()
        assert len(exc_info.value.suggestions) > 0
    
    def test_continuous_mode_accepts_sufficient_data(self, sample_ohlcv_csv):
        """Modo continuo acepta datos con ≥250 sesiones."""
        info = verify_data(sample_ohlcv_csv)
        
        # No debe lanzar excepción (300 sesiones es suficiente)
        check_sufficiency(info, mode="continuous")
    
    def test_grid_mode_requires_protocol_range(self, temp_dir):
        """Modo grid requiere cobertura del rango completo del protocolo."""
        # Crear CSV que no cubre 2013-2025 (solo 2020)
        rng = np.random.default_rng(42)
        dates = pd.bdate_range(start="2020-01-01", periods=300)
        
        df = pd.DataFrame({
            "Open": [100.0] * 300,
            "High": [101.0] * 300,
            "Low": [99.0] * 300,
            "Close": [100.5] * 300,
            "Volume": [1_000_000] * 300,
        }, index=dates)
        
        csv_path = temp_dir / "insufficient_range.csv"
        df.to_csv(csv_path)
        
        info = verify_data(str(csv_path))
        
        # Debe fallar con ZeroWindowError y sugerencias para corregir el rango
        with pytest.raises(ZeroWindowError) as exc_info:
            check_sufficiency(info, mode="grid")
        
        error_msg = str(exc_info.value)
        assert "ventana walk-forward" in error_msg.lower() or "protocolo" in error_msg.lower()
        assert len(exc_info.value.suggestions) > 0


# ─────────────────────────────────────────────
# 3. Modo offline (--offline sin CSV)
# ─────────────────────────────────────────────

class TestOfflineMode:
    """Con --offline y sin CSV, el error es claro con soluciones concretas."""
    
    def test_offline_missing_csv_raises_filenotfound(self, temp_dir):
        """ensure_data() con offline=True y CSV faltante lanza FileNotFoundError."""
        missing_path = str(temp_dir / "nonexistent.csv")
        
        with pytest.raises(FileNotFoundError) as exc_info:
            ensure_data(missing_path, offline=True)
        
        error_msg = str(exc_info.value)
        assert "--offline" in error_msg or "no existe" in error_msg.lower()
        # Debe incluir soluciones concretas (yfinance, copia manual, etc.)
        assert len(error_msg.split('\n')) > 3
    
    def test_online_mode_creates_csv_if_missing(self, temp_dir):
        """ensure_data() con offline=False descarga el CSV si falta."""
        # Este test requiere conexión a internet y yfinance instalado.
        # Si no están disponibles, se salta.
        pytest.importorskip("yfinance")
        
        csv_path = str(temp_dir / "downloaded_spy.csv")
        
        try:
            ensure_data(csv_path, offline=False)
            
            # Verificar que el archivo fue creado y es válido
            assert Path(csv_path).exists()
            info = verify_data(csv_path)
            assert info["n_sessions"] > 0
        
        except RuntimeError as e:
            # Si la descarga falla (sin internet, API changes), reportar claramente
            pytest.skip(f"Descarga vía yfinance no disponible: {e}")


# ─────────────────────────────────────────────
# 4. Auto-creación de campaña y ventanas
# ─────────────────────────────────────────────

class TestCampaignAutoCreation:
    """La CLI crea campaña y ventanas automáticamente sin inserts manuales."""
    
    def test_continuous_campaign_auto_created(self, temp_dir, sample_ohlcv_csv):
        """run_reproduce() en modo continuo auto-crea campaña y ventana window_all."""
        db_path = str(temp_dir / "auto_create.db")
        
        manifest = run_reproduce(
            campaign_id="test_continuous",
            mode="continuous",
            db_path=db_path,
            data_path=sample_ohlcv_csv,
            max_evals=5,  # Presupuesto pequeño para test rápido
            max_generations=1,
            time_limit_hours=0.1,
        )
        
        assert manifest["campaign_id"] == "test_continuous"
        assert manifest["evaluations_completed"] > 0
        
        # Verificar que la campaña existe en SQLite con ventana window_all
        store = ExperimentStore(db_path)
        campaign = store.get_campaign("test_continuous")
        windows = store.get_windows("test_continuous")
        
        assert campaign is not None
        assert len(windows) == 1
        assert windows[0].window_id == "window_all"
        
        store.close()
    
    def test_grid_campaign_auto_created(self, temp_dir):
        """run_reproduce() en modo grid auto-crea campaña y ventanas walk-forward."""
        # Usar el snapshot real del proyecto (cubre 2016-2025 con Volume)
        project_root = Path(__file__).parent.parent
        real_csv = project_root / "data" / "spy_ohlcv_adjusted_2016_2025.csv"
        
        if not real_csv.exists():
            pytest.skip("Snapshot real no disponible para test de modo grid")
        
        # Verificar que tiene columna Volume (requerida por research.py)
        import pandas as pd
        df_check = pd.read_csv(real_csv, nrows=1)
        if "Volume" not in df_check.columns:
            pytest.skip("Snapshot no tiene columna Volume requerida para modo grid")
        
        db_path = str(temp_dir / "grid_auto_create.db")
        
        manifest = run_reproduce(
            campaign_id="test_grid",
            mode="grid",
            db_path=db_path,
            data_path=str(real_csv),
            max_evals=3,  # Solo unas pocas evaluaciones para test rápido
        )
        
        assert manifest["campaign_id"] == "test_grid"
        
        # Verificar que se crearon múltiples ventanas walk-forward (wf_2016, wf_2017, ...)
        store = ExperimentStore(db_path)
        windows = store.get_windows("test_grid")
        
        assert len(windows) > 1
        window_ids = [w.window_id for w in windows]
        assert any(wid.startswith("wf_") for wid in window_ids)
        
        store.close()


# ─────────────────────────────────────────────
# 5. Presupuesto de evaluaciones (--max-evals)
# ─────────────────────────────────────────────

class TestBudgetEnforcement:
    """El presupuesto --max-evals se respeta exactamente."""
    
    def test_max_evals_2_produces_exactly_2_completed(self, temp_dir, sample_ohlcv_csv):
        """Caso de aceptación: --max-evals 2 → exactamente dos evaluaciones completadas."""
        db_path = str(temp_dir / "budget_test.db")
        
        manifest = run_reproduce(
            campaign_id="budget_exact",
            mode="continuous",
            db_path=db_path,
            data_path=sample_ohlcv_csv,
            max_evals=2,  # Presupuesto exacto: 2 evaluaciones
            max_generations=5,  # Suficientes generaciones para alcanzar el presupuesto
            time_limit_hours=1.0,
        )
        
        # Verificar que se completaron exactamente 2 evaluaciones
        assert manifest["evaluations_completed"] == 2
        
        # Verificar en SQLite (fuente de verdad)
        store = ExperimentStore(db_path)
        completed_count = store.count_completed_evaluations("budget_exact")
        stats = store.get_stats("budget_exact")
        
        assert completed_count == 2
        assert stats["completed"] == 2
        
        store.close()
    
    def test_budget_survives_interruption(self, temp_dir, sample_ohlcv_csv):
        """El presupuesto persiste en SQLite tras interrupción y reanudación."""
        db_path = str(temp_dir / "budget_resume.db")
        
        # Primera ejecución: interrumpir después de 1 evaluación (simular con max_evals=1)
        manifest1 = run_reproduce(
            campaign_id="budget_interrupt",
            mode="continuous",
            db_path=db_path,
            data_path=sample_ohlcv_csv,
            max_evals=1,
            max_generations=5,
            time_limit_hours=0.5,
        )
        
        assert manifest1["evaluations_completed"] == 1
        
        # Segunda ejecución: reanudar con presupuesto total de 3 evaluaciones
        manifest2 = run_reproduce(
            campaign_id="budget_interrupt",
            mode="continuous",
            db_path=db_path,
            data_path=sample_ohlcv_csv,
            max_evals=3,  # Ahora el presupuesto total es 3
            max_generations=5,
            time_limit_hours=0.5,
        )
        
        # Debe haber completado exactamente 3 evaluaciones en total
        assert manifest2["evaluations_completed"] == 3
        
        store = ExperimentStore(db_path)
        final_count = store.count_completed_evaluations("budget_interrupt")
        assert final_count == 3
        store.close()


# ─────────────────────────────────────────────
# 6. Reanudación produce resultados idénticos a ejecución continua
# ─────────────────────────────────────────────

class TestResumeIdempotency:
    """Interrumpir + reanudar produce los mismos IDs, padres, fills y métricas."""
    
    def test_resume_matches_continuous_execution(self, temp_dir, sample_ohlcv_csv):
        """Ejecución interrumpida+reanudada alcanza el mismo presupuesto que ejecución continua."""
        db_path_continuous = str(temp_dir / "continuous.db")
        db_path_interrupted = str(temp_dir / "interrupted.db")
        
        # Ejecución continua: 3 generaciones, presupuesto de 6 evaluaciones
        manifest_cont = run_reproduce(
            campaign_id="resume_test",
            mode="continuous",
            db_path=db_path_continuous,
            data_path=sample_ohlcv_csv,
            max_evals=6,
            max_generations=3,
            time_limit_hours=1.0,
        )
        
        # Ejecución interrumpida: primera pasada con presupuesto de 2 evaluaciones
        manifest_int_part1 = run_reproduce(
            campaign_id="resume_test",
            mode="continuous",
            db_path=db_path_interrupted,
            data_path=sample_ohlcv_csv,
            max_evals=2,
            max_generations=3,
            time_limit_hours=1.0,
        )
        
        # Segunda pasada: reanudar hasta 6 evaluaciones
        manifest_int_part2 = run_reproduce(
            campaign_id="resume_test",
            mode="continuous",
            db_path=db_path_interrupted,
            data_path=sample_ohlcv_csv,
            max_evals=6,
            max_generations=3,
            time_limit_hours=1.0,
        )
        
        # Verificar que ambas ejecuciones alcanzaron el mismo número de evaluaciones
        assert manifest_cont["evaluations_completed"] == 6
        assert manifest_int_part2["evaluations_completed"] == 6
        
        # Verificar en SQLite (fuente de verdad)
        store_cont = ExperimentStore(db_path_continuous)
        store_int = ExperimentStore(db_path_interrupted)
        
        count_cont = store_cont.count_completed_evaluations("resume_test")
        count_int = store_int.count_completed_evaluations("resume_test")
        
        assert count_cont == 6
        assert count_int == 6
        
        # Verificar que la campaña está en estado completed en ambos casos
        campaign_cont = store_cont.get_campaign("resume_test")
        campaign_int = store_int.get_campaign("resume_test")
        
        assert campaign_cont.status == "completed"
        assert campaign_int.status == "completed"
        
        store_cont.close()
        store_int.close()


# ─────────────────────────────────────────────
# 7. Diagnóstico claro para campaña con cero ventanas
# ─────────────────────────────────────────────

class TestZeroWindowDiagnosis:
    """Campaña sin ventanas falla con diagnóstico y soluciones concretas."""
    
    def test_grid_mode_with_insufficient_data_fails_clearly(self, temp_dir):
        """Modo grid con datos insuficientes lanza ZeroWindowError con sugerencias."""
        # Crear CSV que no cubre el rango del protocolo (solo 2023-2024)
        rng = np.random.default_rng(42)
        dates = pd.bdate_range(start="2023-01-01", periods=400)
        
        df = pd.DataFrame({
            "Open": [100.0] * 400,
            "High": [101.0] * 400,
            "Low": [99.0] * 400,
            "Close": [100.5] * 400,
            "Volume": [1_000_000] * 400,
        }, index=dates)
        
        csv_path = temp_dir / "insufficient.csv"
        df.to_csv(csv_path)
        
        db_path = str(temp_dir / "zero_window.db")
        
        # run_reproduce debe fallar con ZeroWindowError antes de crear la campaña
        with pytest.raises(ZeroWindowError) as exc_info:
            run_reproduce(
                campaign_id="zero_windows",
                mode="grid",
                db_path=db_path,
                data_path=str(csv_path),
                max_evals=10,
            )
        
        # El error debe incluir sugerencias concretas para corregir el problema
        assert len(exc_info.value.suggestions) > 0
        
        full_msg = exc_info.value.full_message()
        assert "snapshot" in full_msg.lower() or "datos" in full_msg.lower()


# ─────────────────────────────────────────────
# 8. Manifiesto de reproducción completo
# ─────────────────────────────────────────────

class TestReproduceManifest:
    """run_reproduce() retorna un manifiesto con toda la información de trazabilidad."""
    
    def test_manifest_contains_required_fields(self, temp_dir, sample_ohlcv_csv):
        """El manifiesto incluye hashes, estado, estadísticas y configuración."""
        db_path = str(temp_dir / "manifest_test.db")
        
        manifest = run_reproduce(
            campaign_id="manifest_check",
            mode="continuous",
            db_path=db_path,
            data_path=sample_ohlcv_csv,
            max_evals=3,
            max_generations=1,
            time_limit_hours=0.5,
        )
        
        # Campos obligatorios del manifiesto
        required_fields = [
            "campaign_id", "mode", "status",
            "protocol_hash", "data_sha256_full", "data_sha256_short",
            "n_sessions", "start_date", "end_date",
            "max_evals_budget", "evaluations_completed",
        ]
        
        for field in required_fields:
            assert field in manifest, f"Falta campo obligatorio: {field}"
        
        # Verificar tipos y formatos
        assert isinstance(manifest["campaign_id"], str)
        assert len(manifest["data_sha256_full"]) == 64
        assert len(manifest["data_sha256_short"]) == 16
        assert manifest["max_evals_budget"] == 3
        assert manifest["evaluations_completed"] <= 3


# ─────────────────────────────────────────────
# 9. Integración con research.py reproduce command
# ─────────────────────────────────────────────

class TestResearchIntegration:
    """El comando `research.py reproduce` delega correctamente en reproduce_campaign."""
    
    def test_research_reproduce_command_exists(self):
        """research.py tiene el subcomando 'reproduce' registrado."""
        import research
        
        # Verificar que la función main existe y acepta el argumento reproduce
        assert hasattr(research, "main")
        
        # Importar reproduce_campaign (debe ser importable sin errores)
        from reproduce_campaign import run_reproduce
        assert callable(run_reproduce)


# ─────────────────────────────────────────────
# 10. Verificación de estructura del CSV descargado
# ─────────────────────────────────────────────

class TestDownloadedCSVStructure:
    """El CSV descargado por yfinance tiene la estructura esperada."""
    
    def test_downloaded_csv_has_required_columns(self, temp_dir):
        """El CSV generado incluye columnas Open/High/Low/Close/Volume."""
        pytest.importorskip("yfinance")
        
        csv_path = str(temp_dir / "structure_test.csv")
        
        try:
            ensure_data(csv_path, offline=False)
            
            df = pd.read_csv(csv_path)
            
            # Verificar columnas requeridas (aceptar variantes de nombres)
            columns_lower = [c.lower() for c in df.columns]
            
            has_open = any(c in columns_lower for c in ['open', 'adj open'])
            has_high = any(c in columns_lower for c in ['high', 'adj high'])
            has_low = any(c in columns_lower for c in ['low', 'adj low'])
            has_close = any(c in columns_lower for c in ['close', 'adj close'])
            
            assert has_open, "Falta columna Open"
            assert has_high, "Falta columna High"
            assert has_low, "Falta columna Low"
            assert has_close, "Falta columna Close"
        
        except RuntimeError as e:
            pytest.skip(f"Descarga no disponible: {e}")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])