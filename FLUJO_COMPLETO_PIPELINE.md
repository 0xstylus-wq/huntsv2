# Flujo Completo del Pipeline Multi-Agente con Audit Reviews

**Fecha:** 6 de diciembre de 2026  
**Objetivo:** Coordinar todo el flujo de trabajo con audit reviews automáticos y review final aislado

---

## 🎯 Visión General del Flujo

```
┌─────────────────────────────────────────────────────────────────┐
│ 1. AGENTES ACTUALES (Fase 2) - EN PROGRESO                     │
│    • Agent 1: Checkpoints automáticos                           │
│    • Agent 2: Detección de agotamiento                          │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ 2. AUDIT REVIEW AUTOMÁTICO - FASE 2                             │
│    • Ejecutar todos los tests                                   │
│    • Verificar sintaxis                                         │
│    • Validar criterios de aceptación                            │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ 3. LANZAR AGENTES - FASES 3, 4, 5, 6 EN PARALELO               │
│    • Fase 3: Walk-Forward Anidado (2 tareas paralelas)         │
│    • Fase 4: Comparación con Búsqueda Aleatoria                │
│    • Fase 5: Pruebas de Aceptación (5 tareas paralelas)        │
│    • Fase 6: Documentación y Entrega                           │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ 4. AUDIT REVIEWS AUTOMÁTICOS - DESPUÉS DE CADA FASE            │
│    • Tests completos                                            │
│    • Verificación de integración                                │
│    • Validación de criterios                                    │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ 5. REVIEW FINAL - 4 AGENTES AISLADOS DEL PIPELINE              │
│    • Agent A: Review del Motor (comparison_env, strategy_spec) │
│    • Agent B: Review del Generador (adaptive_generator)        │
│    • Agent C: Review de Persistencia (experiment_store)        │
│    • Agent D: Review de Integración End-to-End                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## 📋 Fases del Flujo

### Fase 1: Agentes Actuales (EN PROGRESO)

**Estado:** 🔄 En ejecución  
**Agentes lanzados:** 2  
**Tiempo estimado:** ~1 hora

#### Agent 1: Checkpoints Automáticos
- **Session ID:** `ses_db50fa626ffesxurQa35MaML3H`
- **Tarea:** Implementar checkpoints cada 3 generaciones
- **Archivos:** research.py, adaptive_generator.py

#### Agent 2: Detección de Agotamiento
- **Session ID:** `ses_db50f73bbffe2plV8sop5Weooe`
- **Tarea:** Detectar cuando espacio de búsqueda se agota
- **Archivos:** adaptive_generator.py, research.py, experiment_store.py

---

### Fase 2: Audit Review Automático - Fase 2

**Cuándo:** Después de que los 2 agentes actuales completen  
**Qué hace:**
1. Ejecuta todos los tests (`unittest discover`)
2. Verifica sintaxis de archivos principales
3. Valida criterios de aceptación de Fase 2
4. Genera reporte de audit

**Criterios de éxito:**
- ✅ Todos los tests pasan
- ✅ Sin errores de sintaxis
- ✅ Checkpoints funcionan correctamente
- ✅ Detección de agotamiento funciona

---

### Fase 3: Lanzar Agentes - Fases 3, 4, 5, 6

**Cuándo:** Después de audit review exitoso de Fase 2  
**Estrategia:** Paralela máxima con hasta 5 workers

#### Fase 3: Walk-Forward Anidado (2.0 horas)
**Agentes:** WALK_FORWARD_EXPERT  
**Tareas:**
1. `phase3_walk_forward_module` - Crear módulo con aislamiento temporal
2. `phase3_prospective_validation` - Validación prospectiva
3. `phase3_temporal_isolation_tests` - Tests de aislamiento

**Paralelismo:** 2 tareas pueden ejecutarse en paralelo después de la primera

#### Fase 4: Comparación con Búsqueda Aleatoria (1.7 horas)
**Agentes:** BENCHMARK_ANALYST  
**Tareas:**
1. `phase4_benchmark_module` - Crear benchmark_comparison.py
2. `phase4_variability_analysis` - Análisis de variabilidad
3. `phase4_comparison_report` - Informe comparativo

**Paralelismo:** Secuencial (cada tarea depende de la anterior)

#### Fase 5: Pruebas de Aceptación del Loop (0.9 horas)
**Agentes:** TEST_ENGINEER  
**Tareas:**
1. `phase5_adaptation_test` - Test de adaptación real
2. `phase5_structural_discovery_test` - Descubrimiento estructural
3. `phase5_exhaustion_test` - Agotamiento en espacio diminuto
4. `phase5_exact_resume_test` - Reanudación exacta
5. `phase5_temporal_isolation_acceptance` - Aislamiento temporal

**Paralelismo:** ⭐ Máximo paralelismo (5 tareas simultáneas)

#### Fase 6: Documentación y Entrega (1.0 hora)
**Agentes:** TECH_WRITER  
**Tareas:**
1. `phase6_runbook_update` - Actualizar RUNBOOK.md
2. `phase6_tutorial_creation` - Crear tutorial paso a paso
3. `phase6_executive_report` - Informe ejecutivo final

**Paralelismo:** Secuencial (cada tarea depende de la anterior)

---

### Fase 4: Audit Reviews Automáticos - Después de Cada Fase

**Cuándo:** Después de que cada fase complete  
**Qué hace:**
1. Ejecuta todos los tests
2. Verifica integración con fases anteriores
3. Valida criterios de aceptación específicos de la fase
4. Genera reporte de audit

**Criterios de éxito por fase:**

#### Fase 3 Audit:
- ✅ Walk-forward anidado funciona correctamente
- ✅ Aislamiento temporal estricto verificado
- ✅ Validación prospectiva implementada

#### Fase 4 Audit:
- ✅ Búsqueda aleatoria como baseline funcional
- ✅ Comparación con benchmarks fijos completa
- ✅ Análisis de variabilidad entre semillas

#### Fase 5 Audit:
- ✅ Los 5 tests de aceptación pasan
- ✅ Adaptación real verificada
- ✅ Descubrimiento estructural demostrado

#### Fase 6 Audit:
- ✅ Documentación completa y actualizada
- ✅ Tutorial funcional
- ✅ Informe ejecutivo generado

---

### Fase 5: Review Final - 4 Agentes Aislados del Pipeline

**Cuándo:** Después de que todas las fases completen y pasen audits  
**Objetivo:** Review aislado e independiente de todo el pipeline

#### Agent A: REVIEW_ENGINE
**Focus:** Motor de ejecución  
**Archivos:** comparison_env.py, strategy_spec.py  
**Tareas:**
- Verificar orden de eventos en stops (gap → señal → intradiario)
- Validar cálculos de volumen relativo (denominador excluyente)
- Comprobar ausencia de lookahead en señales
- Verificar calentamiento de indicadores

#### Agent B: REVIEW_GENERATOR
**Focus:** Generador adaptativo  
**Archivos:** adaptive_generator.py  
**Tareas:**
- Verificar distribución de propuestas (10/5/5)
- Comprobar determinismo con semilla configurable
- Validar mutaciones dentro de rangos válidos
- Verificar ablaciones removiendo componentes correctamente

#### Agent C: REVIEW_PERSISTENCE
**Focus:** Persistencia y reanudación  
**Archivos:** experiment_store.py, research.py  
**Tareas:**
- Verificar reanudación exacta tras interrupción
- Comprobar no duplicación de evaluaciones
- Validar aislamiento temporal en walk-forward
- Verificar checkpoints automáticos

#### Agent D: REVIEW_INTEGRATION
**Focus:** Integración end-to-end del pipeline completo  
**Archivos:** Todos  
**Tareas:**
- Ejecutar campaña real pequeña (3 generaciones, 60 evaluaciones)
- Verificar flujo completo desde preparación de datos hasta informe
- Comprobar informes y métricas generadas correctamente
- Validar que el sistema aprende de la evidencia

---

## 🚀 Comando para Ejecutar el Flujo Completo

```bash
.venv/bin/python full_pipeline_orchestrator.py
```

Este comando:
1. Espera a que los agentes actuales completen
2. Hace audit review automático de Fase 2
3. Lanza agentes para Fases 3, 4, 5, 6 en paralelo
4. Hace audit reviews después de cada fase
5. Al final lanza 4 agentes de review aislado

---

## 📊 Monitoreo del Progreso

### Ver estado actual:
```bash
.venv/bin/python multi_agent_orchestrator.py --status
```

### Ver tareas listas para ejecutar:
```bash
.venv/bin/python multi_agent_orchestrator.py --ready
```

### Ver plan completo:
```bash
.venv/bin/python multi_agent_orchestrator.py
```

---

## ⏱️ Estimación de Tiempos

| Fase | Tareas | Tiempo Secuencial | Tiempo Paralelo | Audit |
|------|--------|-------------------|-----------------|-------|
| 2 (actual) | 2 | 0.6h | 0.3h | ✅ Automático |
| 3 | 3 | 2.0h | 1.5h | ✅ Automático |
| 4 | 3 | 1.7h | 1.7h | ✅ Automático |
| 5 | 5 | 0.9h | 0.3h | ✅ Automático |
| 6 | 3 | 1.0h | 1.0h | ✅ Automático |
| **Review Final** | 4 agentes | - | 2.0h | ✅ Aislado |
| **TOTAL** | **20+ tareas** | **~7.2h** | **~5.8h** | **6 audits** |

**Tiempo total estimado:** ~2-3 días con paralelismo máximo

---

## ✅ Criterios de Éxito del Pipeline Completo

El pipeline se considera completado cuando:

1. ✅ Todas las 17 tareas están marcadas como `COMPLETED`
2. ✅ Los 6 audit reviews pasan exitosamente
3. ✅ Los 4 agentes de review final completan sus reports
4. ✅ Todos los tests pasan (46+ tests)
5. ✅ Se ha ejecutado una campaña real de demostración
6. ✅ La documentación está completa y actualizada
7. ✅ El informe ejecutivo final está generado

---

## 🔄 Flujo de Notificaciones

Cuando un subagente complete su tarea:

1. **Recibiré notificación automática** (`<background-result>`)
2. **El orquestador detecta la completación**
3. **Lanza el audit review automático** de esa fase
4. **Si el audit pasa**, lanza las siguientes fases
5. **Si el audit falla**, detiene y reporta el error

---

## 🎯 Próximos Pasos Inmediatos

1. **Esperar** a que los 2 agentes actuales completen (notificaciones automáticas)
2. **El orquestador automáticamente:**
   - Hará audit review de Fase 2
   - Lanzará agentes para Fases 3, 4, 5, 6
   - Hará audits después de cada fase
3. **Al final**, lanzaré los 4 agentes de review aislado

---

## 💡 Ventajas de Este Enfoque

1. ⚡ **Velocidad:** Paralelismo máximo reduce tiempo de 5-7 días a ~2-3 días
2. 🔍 **Calidad:** Audit reviews automáticos después de cada fase
3. 🎯 **Especialización:** Cada agente se enfoca en su área
4. 🔄 **Resiliencia:** Si una tarea falla, el orquestador puede reintentar o reportar
5. 📊 **Visibilidad:** Progreso claro y monitoreable en todo momento
6. ✅ **Validación Final:** 4 agentes de review aislado garantizan calidad

---

## 🚀 Estado Actual

```
✅ Fase 1: Loop Adaptativo - COMPLETADO
🔄 Fase 2: Modo Continuo - EN PROGRESO (2 agentes trabajando)
   • Agent 1: ses_db50fa626ffesxurQa35MaML3H (checkpoints)
   • Agent 2: ses_db50f73bbffe2plV8sop5Weooe (agotamiento)
⏳ Fase 3: Walk-Forward Anidado - PENDIENTE (se lanzará automáticamente)
⏳ Fase 4: Comparación con Búsqueda Aleatoria - PENDIENTE
⏳ Fase 5: Pruebas de Aceptación del Loop - PENDIENTE
⏳ Fase 6: Documentación y Entrega - PENDIENTE
⏳ Review Final: 4 Agentes Aislados - PENDIENTE
```

**El orquestador automático tomará el control cuando los agentes actuales completen.** 🚀