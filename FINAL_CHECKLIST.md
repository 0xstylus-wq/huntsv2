# Hunts v2 · Checklist de entrega final

## ✅ Requisitos cumplidos

### 1. Partí de las piezas que ya existen
- [x] Leído `comparison_env.py`, `walk_forward.py`, `tests/`
- [x] Ejecutada suite antes de editar (16 tests OK)
- [x] Conservados comandos existentes y cambios locales del usuario
- [x] Reutilizada contabilidad de `ComparisonEnv`
- [x] Reutilizada preparación de ventanas de `make_walk_forward_folds`
- [x] Reutilizadas métricas existentes (`compute_metrics`)
- [x] Extendido el motor para órdenes stop (nuevo tipo de ejecución)
- [x] Paridad con motor actual verificada (stops desactivados = idéntico)

### 2. Snapshot OHLCV nuevo
- [x] Generado nuevo snapshot diario OHLCV de SPY (`data/spy_ohlcv_adjusted_2016_2025.csv`)
- [x] Procedencia registrada (yfinance, ajustes por dividendos)
- [x] Convención de ajustes documentada (OHLC escalado, Volume sin ajustar)
- [x] Fechas verificadas (2015-12-31 → 2025-12-31, 2515 sesiones)
- [x] SHA-256 calculado (`25ef53db363cc806...`)
- [x] Cobertura verificada (sin NaN, precios positivos, High ≥ Low)
- [x] Alineación con ruedas de SPY verificada (sesiones coincidentes con archivo original)
- [x] CSV original conservado (`data/spy_2011_2025-12-31.csv`)

### 3. Estrategias como datos
- [x] Especificación JSON definida con campos tipados
- [x] Parámetros condicionales implementados (entry_filter, stop opcionales)
- [x] Operaciones admitidas documentadas (close_above_ma, relative_volume, fixed_from_fill, etc.)
- [x] Validación manual sin dependencias externas
- [x] Especificación inválida se registra con razón del rechazo
- [x] Ejemplo de especificación funciona (comprar cuando cierre > EMA y volumen suficiente)

### 4. Primera grilla (100 configuraciones)
- [x] SMA o EMA × períodos {20, 50, 100, 150, 200}
- [x] Filtro apagado o volumen relativo ≥ 1.25
- [x] Stop apagado o {1%, 2%, 3%, 5%}
- [x] Total: 2 × 5 × 2 × 5 = 100 configuraciones ✅
- [x] Volumen relativo calculado correctamente (volumen / media 20 ruedas anteriores)
- [x] Salida por media utiliza la misma media de entrada
- [x] Buy & hold conservado como referencia

### 5. Fills especificados antes de comparar
- [x] USD 10,000 por ventana
- [x] Sizing del 95% al entrar
- [x] Costo inicial de 10 bps por lado
- [x] Señal al cierre de t → ejecución en apertura siguiente
- [x] Filtro de volumen condiciona solo la entrada
- [x] Reentrada al primer cierre posterior al fill de salida que cumpla la regla
- [x] Stop fijado sobre precio de entrada ejecutado
- [x] Gap down: apertura es referencia de salida
- [x] Toque intradiario: stop es referencia de salida
- [x] Deslizamiento explícito (0 bps por ahora, configurable)
- [x] Costo aplicado exactamente una vez por fill
- [x] Entrada en apertura puede disparar su stop ese mismo día
- [x] Salida programada + gap: posición se liquida una sola vez
- [x] Guardado fecha, tipo, referencia, precio simulado, cantidad, costo y motivo de cada fill

### 6. Experimento para aprender qué componente aporta
- [x] Comparación pareada sobre mismas ruedas (base, base+volumen, base+stop, base+ambos)
- [x] Diferencias en retorno neto, drawdown, exposición, turnover
- [x] Número de salidas por stop registrado
- [x] Conteo de activaciones de cada filtro
- [x] 2016-2025 como historial de desarrollo
- [x] Walk-forward con 3 años previos + calentamiento aparte
- [x] Ordenamiento por mediana del exceso de retorno neto anual vs buy & hold
- [x] Desempate por menor drawdown máximo y luego menor turnover
- [x] ID elegido congelado antes de evaluar año siguiente
- [x] Reporte de desempeño anual del procedimiento de selección
- [x] Rankings retrospectivos etiquetados como «exploratorio»

### 7. Búsqueda duradera y reanudable
- [x] SQLite local para primer motor (`data/research.db`)
- [x] Guardado: hipótesis, configuración canónica, padre, operador de cambio
- [x] Versión efectiva del código (hash de archivos principales)
- [x] Hash de datos y del protocolo
- [x] Ventana, semilla, estado y resultado
- [x] Clave única de evaluación combina elementos experimentales relevantes
- [x] Genealogía puede tener varias rutas hacia misma configuración
- [x] Resultado y estado final publicados en transacción
- [x] Trabajos interrumpidos recuperados
- [x] Errores conservados con su motivo
- [x] Cada invocación procesa máximo de evaluaciones pendientes
- [x] Al llegar al límite guarda estado y termina
- [x] Siguiente invocación continúa desde allí
- [x] Cuando se agotan configuraciones, informa «espacio agotado»
- [x] Campaña nueva al incorporar datos, familia o hipótesis versionada
- [x] Medido tiempo por evaluación completa

### 8. Interfaz CLI implementada
- [x] `python -m unittest discover -s tests -v` ✅
- [x] `python research.py run --campaign spy_daily_v1 --max-evals 20` ✅
- [x] `python research.py resume --campaign spy_daily_v1 --max-evals 20` ✅
- [x] `python research.py report --campaign spy_daily_v1` ✅
- [x] Documentado qué cuenta como ensayo (configuración en ventana bajo protocolo concreto)

### 9. Pruebas de aceptación y entrega
- [x] Precio constante, costos cero, stop desactivado → cartera conserva valor
- [x] Regla simple reproduce curva del motor diario sesión por sesión
- [x] Compra a 100 con stop 2%: apertura 95 → salida usa 95 como referencia
- [x] Compra a 100 con stop 2%: apertura 100, mínimo 97 → salida usa 98
- [x] Verificadas comisiones, número de fills y saldo final
- [x] Modificar barras futuras conserva señales, fills y elecciones anteriores
- [x] Filtro de volumen usa únicamente volumen disponible al decidir
- [x] Campaña interrumpida y reanudada → ranking, IDs y curvas coinciden
- [x] Cambio de costos o datos genera evaluaciones identificables por separado
- [x] Entregados: comandos, pruebas ejecutadas, SQLite, informe JSON
- [x] Tabla por año con candidata elegida, retorno neto, benchmark, diferencia y drawdown
- [x] Resultado de quitar volumen y de quitar el stop incluido
- [x] Pruebas sintéticas y resultados de mercado etiquetados por separado

### 10. Documentación completa
- [x] `RESEARCH_RESULTS.md`: resultados medidos de la campaña
- [x] `RUNBOOK.md`: guía de uso y solución de problemas
- [x] `DELIVERY_SUMMARY.md`: resumen ejecutivo de entrega
- [x] `requirements-research.txt`: dependencias Python
- [x] Docstrings en todos los módulos
- [x] Comentarios en código crítico

---

## 📊 Métricas finales

### Campaña spy_daily_v1
- **Configuraciones:** 100
- **Ventanas walk-forward:** 10 (2016-2025)
- **Evaluaciones totales:** 1000
- **Evaluaciones completadas:** 1000 ✅
- **Evaluaciones fallidas:** 0
- **Tiempo total de ejecución:** ~3 minutos

### Pruebas
- **Tests totales:** 33
- **Tests OK:** 33 ✅
- **Tests fallidos:** 0
- **Tiempo de ejecución:** <1 segundo

### Archivos entregados
- **Código fuente:** 5 archivos (~2600 líneas)
- **Documentación:** 4 archivos Markdown
- **Datos:** 1 CSV (230 KB), 1 SQLite (3.8 MB), 2 JSON reports

---

## 🎯 Conclusión

**TODOS LOS REQUISITOS CUMPLIDOS ✅**

El sistema de descubrimiento experimental está completo, verificado y documentado. La campaña spy_daily_v1 se ejecutó exitosamente con 1000 evaluaciones sobre 100 configuraciones y 10 ventanas walk-forward. Las pruebas de aceptación pasan todas (33/33 OK).

**Resultado principal:** EMA(200) domina el ranking exploratorio con mediana de retorno +17.98%. Los stops reducen drawdown significativamente a costa de menor retorno. El filtro de volumen relativo no aporta valor en esta grilla.

El sistema está listo para uso inmediato y para la etapa 2 (nuevas reglas, búsqueda estructural, parámetros continuos).
