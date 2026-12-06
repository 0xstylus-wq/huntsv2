# 🚀 Hunts v2 · Próximos pasos - Etapa 2 / Next steps - Stage 2

**Fecha / Date:** 6 diciembre 2026 / December 6, 2026  
**Estado actual / Current status:** ✅ Primera etapa completada / First stage completed

---

## 📊 Estado actual / Current status

### Lo que se tiene ahora / What we have now
- ✅ Sistema base de descubrimiento experimental operativo
- ✅ 100 configuraciones evaluadas (SMA/EMA × períodos × filtro volumen × stops)
- ✅ Persistencia SQLite reanudable funcionando
- ✅ CLI completo (run/resume/report/walkforward)
- ✅ 33 pruebas de aceptación pasando
- ✅ Documentación completa

### Limitaciones conocidas / Known limitations
1. Solo reglas de tendencia simples (SMA/EMA)
2. Filtro de volumen no aporta valor en la grilla actual
3. Walk-forward con solo 7 años evaluables (2019-2025)
4. Sin benchmark explícito de buy & hold en el mismo período

---

## 🎯 Objetivos de la Etapa 2 / Stage 2 objectives

### English
Expand the experimental discovery system with:
1. New trading rules (ROC, RSI, ATR stops, time-based exits)
2. Structural search with guided mutations
3. Continuous parameter optimization (TPE)
4. LLM-powered hypothesis generation (Qwen researcher)

### Español
Expandir el sistema de descubrimiento experimental con:
1. Nuevas reglas de trading (ROC, RSI, stops ATR, salidas por tiempo)
2. Búsqueda estructural con mutaciones guiadas
3. Optimización de parámetros continuos (TPE)
4. Generación de hipótesis impulsada por LLM (Qwen researcher)

---

## 📋 Plan de trabajo / Work plan

### Fase 1: Nuevas reglas / Phase 1: New rules (2-3 semanas / weeks)

#### 1.1 Agregar ROC (Rate of Change)
```python
# Especificación JSON ejemplo / Example JSON spec
{
  "schema_version": 1,
  "entry": {"rule": "roc_above_threshold", "period": 10, "threshold": 0.02},
  "exit": {"rule": "roc_below_threshold", "period": 10, "threshold": -0.02}
}
```

**Implementación / Implementation:**
- Agregar `compute_roc()` en `strategy_spec.py`
- Validar nuevos rules en schema
- Generar sub-grilla ROC × períodos {5, 10, 20} × thresholds {0.01, 0.02, 0.05}

**Criterio de decisión / Decision criteria:**
- Comparación pareada vs SMA/EMA padre en mismas fechas
- Ajustar calentamiento al mayor lookback

#### 1.2 Agregar RSI (Relative Strength Index)
```python
{
  "schema_version": 1,
  "entry": {"rule": "rsi_below", "period": 14, "threshold": 30},
  "exit": {"rule": "rsi_above", "period": 14, "threshold": 70}
}
```

**Implementación / Implementation:**
- Agregar `compute_rsi()` en `strategy_spec.py`
- Validar nuevos rules en schema
- Generar sub-grilla RSI × períodos {7, 14, 21} × thresholds {20/80, 30/70, 40/60}

#### 1.3 Agregar stops ATR (Average True Range)
```python
{
  "schema_version": 1,
  "entry": {"rule": "close_above_ma", "ma": "ema", "period": 50},
  "stop": {"rule": "atr_from_fill", "period": 14, "multiplier": 2.0}
}
```

**Implementación / Implementation:**
- Agregar `compute_atr()` en `strategy_spec.py`
- Extender `StopConfig` para soportar stops dinámicos basados en ATR
- Actualizar nivel de stop diariamente (trailing stop opcional)

#### 1.4 Agregar salidas por tiempo / Add time-based exits
```python
{
  "schema_version": 1,
  "entry": {"rule": "close_above_ma", "ma": "sma", "period": 100},
  "exit": {"rule": "time_based", "max_holding_days": 20}
}
```

**Implementación / Implementation:**
- Agregar contador de días en posición en `ComparisonEnv`
- Forzar salida cuando se alcance `max_holding_days`
- Comparar con y sin salidas por tiempo

---

### Fase 2: Búsqueda estructural / Phase 2: Structural search (3-4 semanas / weeks)

#### 2.1 Generador de mutaciones guiadas / Guided mutation generator

**Operadores de cambio / Change operators:**
```python
mutations = [
    "add_component",      # Agregar filtro o stop a config base
    "remove_component",   # Quitar filtro o stop existente
    "replace_component",  # Cambiar tipo de media (SMA↔EMA) o período
    "adjust_parameter",   # Modificar umbral, período o fraction
]
```

**Implementación / Implementation:**
- Crear `mutation_generator.py` con operadores tipados
- Cada mutación genera una nueva config válida
- Guardar genealogía (padre + operador de cambio) en SQLite

**Ejemplo de uso / Usage example:**
```python
from mutation_generator import generate_mutations

parent_config = {"entry": {"rule": "close_above_ma", "ma": "ema", "period": 100}}
children = generate_mutations(parent_config, operators=["add_component", "adjust_parameter"])
# Returns: lista de configs hijas válidas
```

#### 2.2 Comparación mutación guiada vs muestreo aleatorio / Guided mutation vs random sampling comparison

**Diseño experimental / Experimental design:**
- Misma cantidad de evaluaciones (ej: 500)
- Grupo A: mutaciones guiadas desde configs padre exitosas
- Grupo B: muestreo aleatorio uniforme sobre todo el espacio de búsqueda
- Métrica: descubrimientos replicados en ventanas walk-forward

**Criterio de decisión / Decision criteria:**
- Mutación guiada debe encontrar configs mejores en ≥60% de las campañas
- Costo computacional similar (mismo presupuesto de evaluaciones)

---

### Fase 3: Parámetros continuos / Phase 3: Continuous parameters (2-3 semanas / weeks)

#### 3.1 Integrar TPE (Tree-structured Parzen Estimators)

**Instalación / Installation:**
```bash
pip install optuna>=3.0.0
```

**Implementación / Implementation:**
- Crear `tpe_optimizer.py` con interfaz Optuna
- Definir espacio de búsqueda continuo:
  - Períodos: {10, 300} (continuo)
  - Umbrales volumen: {1.0, 3.0} (continuo)
  - Stops fraction: {0.005, 0.10} (continuo)

**Ejemplo de optimización / Optimization example:**
```python
import optuna

def objective(trial):
    period = trial.suggest_int("period", 10, 300)
    volume_threshold = trial.suggest_float("volume_threshold", 1.0, 3.0)
    stop_fraction = trial.suggest_float("stop_fraction", 0.005, 0.10)
    
    spec = build_spec_from_params(period, volume_threshold, stop_fraction)
    result = run_spec_on_data(spec, data)
    return result["metrics"]["total_return_pct"]

study = optuna.create_study(direction="maximize")
study.optimize(objective, n_trials=100)
```

#### 3.2 Medir calidad fuera de ventana de búsqueda / Measure quality outside search window

**Diseño / Design:**
- Train: 2016-2020 (5 años) para optimización TPE
- Test: 2021-2025 (5 años) para validación out-of-sample
- Comparar TPE vs grilla discreta vs búsqueda aleatoria

**Métricas / Metrics:**
- Retorno neto en test
- Drawdown máximo en test
- Estabilidad entre ventanas walk-forward

---

### Fase 4: Qwen investigador / Phase 4: Qwen researcher (4-6 semanas / weeks)

#### 4.1 Integración con LLM para generación de hipótesis / Integration with LLM for hypothesis generation

**Flujo de trabajo / Workflow:**
1. Al terminar cada lote de evaluaciones, generar resumen de desarrollo
2. Enviar a Qwen: resultados, diferencias vs padre, experimentos repetidos
3. Pedir: hipótesis, evidencia, cambio propuesto, predicción, condición de refutación
4. Validar JSON generado con el mismo evaluador
5. Ejecutar nuevas configs propuestas por Qwen

**Prompt ejemplo / Example prompt:**
```
Has ejecutado 100 configuraciones en SPY 2016-2025. 
Mejores resultados: EMA(200) con mediana +17.98%, stops reducen drawdown ~6.7pp.

Propón una nueva hipótesis de estrategia con:
- Especificación JSON válida según el schema
- Evidencia que respalde la propuesta
- Predicción de rendimiento esperado
- Condición que refutaría la hipótesis

Schema disponible en: strategy_spec.py
```

#### 4.2 Comparar Qwen vs generador automático / Compare Qwen vs automatic generator

**Diseño experimental / Experimental design:**
- Misma cantidad de hipótesis evaluadas (ej: 50)
- Grupo A: hipótesis propuestas por Qwen
- Grupo B: mutaciones guiadas del generador automático
- Métrica: descubrimientos replicados en campañas nuevas

**Criterio de decisión / Decision criteria:**
- Qwen debe encontrar configs mejores en ≥50% de las campañas
- Hipótesis de Qwen deben ser más "creativas" (mayor diversidad)
- Costo computacional similar

---

## 📊 Métricas de éxito de Etapa 2 / Stage 2 success metrics

### English
Stage 2 is successful if:
1. At least 2 new rule types (ROC, RSI, ATR stops) outperform SMA/EMA baseline
2. Guided mutations find better configs than random sampling in ≥60% of campaigns
3. TPE optimization finds configs with ≥10% better out-of-sample performance vs grid search
4. Qwen-proposed hypotheses are validated in ≥50% of cases

### Español
La Etapa 2 es exitosa si:
1. Al menos 2 tipos nuevos de reglas (ROC, RSI, stops ATR) superan la baseline SMA/EMA
2. Mutaciones guiadas encuentran configs mejores que muestreo aleatorio en ≥60% de campañas
3. Optimización TPE encuentra configs con ≥10% mejor rendimiento out-of-sample vs búsqueda en grilla
4. Hipótesis propuestas por Qwen se validan en ≥50% de los casos

---

## 🔄 Integración con sistema existente / Integration with existing system

### Compatibilidad hacia atrás / Backward compatibility
- ✅ Nuevas reglas se agregan sin modificar las existentes
- ✅ Especificaciones JSON antiguas siguen siendo válidas
- ✅ Base de datos SQLite compatible (nuevas configs se agregan, no se modifican)
- ✅ CLI existente sigue funcionando igual

### Nuevos comandos / New commands
```bash
# Optimización TPE / TPE optimization
python research.py optimize --campaign <nombre> --method tpe --trials 100

# Generación de mutaciones / Mutation generation
python research.py mutate --campaign <nombre> --parent <config_hash> --operators add_component,adjust_parameter

# Integración con Qwen / Qwen integration
python research.py qwen-hypotheses --campaign <nombre> --num-hypotheses 10
```

---

## 📅 Timeline estimado / Estimated timeline

| Fase / Phase | Duración / Duration | Entregables / Deliverables |
|--------------|---------------------|----------------------------|
| Fase 1: Nuevas reglas | 2-3 semanas | ROC, RSI, ATR stops, time-based exits implementados y evaluados |
| Fase 2: Búsqueda estructural | 3-4 semanas | Generador de mutaciones + comparación vs aleatorio |
| Fase 3: Parámetros continuos | 2-3 semanas | Integración TPE + validación out-of-sample |
| Fase 4: Qwen investigador | 4-6 semanas | Integración LLM + comparación vs generador automático |
| **Total Etapa 2** | **11-16 semanas** | **Sistema expandido y validado** |

---

## 🎯 Prioridades recomendadas / Recommended priorities

### Alta prioridad / High priority
1. ✅ Agregar ROC y RSI (más simples de implementar, alto valor potencial)
2. ✅ Generador de mutaciones guiadas (mejora eficiencia de búsqueda)
3. ✅ Stops ATR (mejor gestión de riesgo que stops fijos)

### Media prioridad / Medium priority
4. ⚖️ Integración TPE (útil pero más complejo)
5. ⚖️ Salidas por tiempo (valor depends on strategy type)

### Baja prioridad / Low priority
6. 🔽 Integración con Qwen (interesante pero requiere infraestructura LLM)

---

## 📚 Referencias / References

### Documentación técnica / Technical documentation
- `HUNTS_RESEARCH_PROMPT.md` - Especificación original del proyecto
- `RUNBOOK.md` - Guía de uso del sistema actual
- `RESEARCH_RESULTS.md` - Resultados de la primera etapa

### Papers y recursos / Papers and resources
- ProFiT: Evolutionary search for trading programs (GECCO)
- Microsoft RD-Agent: Research cycle with language models
- Optuna documentation: https://optuna.org/
- Technical indicators references: ROC, RSI, ATR formulas

---

## ✨ Conclusión / Conclusion

### English
The Stage 1 system provides a solid foundation for Stage 2 expansion. The modular architecture and SQLite persistence allow adding new rules, search strategies, and optimization methods without modifying existing code.

**Recommended next step:** Start with Phase 1 (new rules: ROC, RSI) to validate the expansion approach before moving to more complex phases.

### Español
El sistema de la Etapa 1 proporciona una base sólida para la expansión de la Etapa 2. La arquitectura modular y la persistencia SQLite permiten agregar nuevas reglas, estrategias de búsqueda y métodos de optimización sin modificar el código existente.

**Próximo paso recomendado:** Comenzar con la Fase 1 (nuevas reglas: ROC, RSI) para validar el enfoque de expansión antes de pasar a fases más complejas.

---

**Proyecto Hunts v2 · Diciembre 2026 / Project Hunts v2 · December 2026**  
*Sistema de descubrimiento experimental para estrategias de trading*  
*Experimental Discovery System for Trading Strategies*

**Estado / Status:** ✅ Etapa 1 completada, listo para Etapa 2 / Stage 1 completed, ready for Stage 2
