# PLAN DE TRABAJO - REVIEW PR #2
**Fecha:** 7 de diciembre de 2026  
**HEAD actual:** 4227468  
**Objetivo:** Entregar comparación reproducible y causal entre buscador adaptativo y aleatorio

---

## 📋 PUNTOS A RESOLVER:

### 1. RESOLVER CONTRADICCIÓN DE LAS 80 VS. 440 OPERACIONES
- [ ] Reproducir ema_200 y ema_200+vol20 sobre mismo snapshot
- [ ] Definir qué significa "operación" (fill vs posición completa)
- [ ] Usar UNA sola implementación para grilla y walk-forward anidado
- [ ] Implementar lógica correcta de volumen relativo (20 ruedas anteriores en denominador)
- [ ] Probar con datos sintéticos: entrada válida + 3 días volumen bajo
- [ ] Probar que con volumen constante y umbral 1.25 nunca entra
- [ ] Comparar fills de ambas estrategias
- [ ] Mostrar primera fecha de divergencia, posición previa, señal, filtro, motivo
- [ ] Verificar que versión filtrada abra como máximo una vez por tramo alcista
- [ ] Identificar si el -25% previo correspondía a otra regla

### 2. CERRAR LAS DOS VÍAS DE FUGA TEMPORAL
- [ ] En research.py walkforward: elegir finalista exclusivamente con datos de desarrollo
- [ ] Guardar ID de finalista antes de evaluar año Y
- [ ] En generador anidado: selección de padres, puntajes, deduplicación y agotamiento usan solo evidencia disponible antes de Y
- [ ] Prueba obligatoria extremo a extremo por CLI real:
  - Dos campañas con igual semilla e historia hasta el corte
  - Segunda campaña: inyectar evaluación futura extraordinariamente rentable
  - Modificar precios del año externo
  - Verificar que propuestas, padres, ranking y finalista previos al corte coincidan
  - El retorno externo puede cambiar

### 3. ALINEAR EJECUCIÓN, CALENTAMIENTO Y BENCHMARK
- [ ] Resolver eventos: apertura primero, luego stops intradiarios
- [ ] Probar gap, stop tocado el día de compra, venta programada seguida por mínimo inferior al stop
- [ ] Verificar que una posición se vende una sola vez
- [ ] Verificar acciones vendidas y reconciliar fills con saldo
- [ ] Calentar indicadores con datos anteriores a cada ventana
- [ ] Usar mismo motor, fechas, costos, sizing y tratamiento de posición final para candidatas y buy & hold

### 4. HACER REPRODUCIBLE LA CAMPAÑA DESDE UN CLON LIMPIO
- [ ] Comando para generar/cargar OHLCV, verificar hash y correr offline
- [ ] Comprobar que existan datos suficientes para ventanas solicitadas
- [ ] Campaña con cero ventanas debe fallar con diagnóstico claro
- [ ] CLI debe crear campaña y ventanas sin insertar filas a mano
- [ ] Arreglar presupuesto con definición explícita de evaluación
- [ ] Caso de aceptación: --max-generations 3 --max-evals 2 → exactamente dos evaluaciones completadas
- [ ] Probar interrumpiendo en mitad de generación y reanudando
- [ ] Comparar IDs, padres, fills y métricas con ejecución continua

### 5. GENERAR COMPARACIÓN QUE SUSTENTA LA CONCLUSIÓN
- [ ] Un único comando para ejecutar ambos buscadores
- [ ] Mismas ventanas, datos, costos, semillas, conjunto inicial, espacio alcanzable y presupuesto
- [ ] Si adaptativo puede proponer EMA136 o stop 1.7%, aleatorio también debe poder hacerlo
- [ ] Por año y semilla: guardar presupuesto consumido, propuestas, finalista congelada, retorno neto externo, drawdown, diferencia contra buy & hold
- [ ] Comparación pareada adaptativo menos aleatorio por año
- [ ] Si no aparece ventaja consistente, decirlo explícitamente
- [ ] Reemplazar valores +7.93% y +8.65% si no se reproducen

### 6. CRITERIO DE CIERRE
- [ ] Commit probado
- [ ] Comandos desde cero
- [ ] Resultado completo de la suite
- [ ] Hash de datos
- [ ] JSON por año y semilla
- [ ] Único informe derivado de ese JSON
- [ ] Ejemplo real de tres generaciones mostrando hipótesis, resultado hija, comparación con padre, siguiente decisión
- [ ] Indicar qué quedó demostrado en histórico y qué requiere datos prospectivos
- [ ] Otra persona puede reproducir la comparación desde un clon limpio

---

## 🎯 ESTRATEGIA DE IMPLEMENTACIÓN:

### Fase A: Correcciones Críticas (Puntos 1-3)
Prioridad ALTA - Resolver contradicciones y fugas temporales

### Fase B: Reproducibilidad (Punto 4)
Prioridad ALTA - Comando único desde clon limpio

### Fase C: Comparación Final (Punto 5)
Prioridad MEDIA - Generar comparación causal reproducible

### Fase D: Documentación y Cierre (Punto 6)
Prioridad MEDIA - Informe final completo

---

## 📊 CRITERIOS DE ÉXITO:

1. ✅ Contradicción 80 vs 440 operaciones resuelta con explicación clara
2. ✅ Cero fugas temporales verificadas por prueba extremo a extremo
3. ✅ Ejecución, calentamiento y benchmark alineados
4. ✅ Campaña reproducible desde clon limpio con un solo comando
5. ✅ Comparación causal generada con datos reales
6. ✅ Informe final completo con ejemplo de 3 generaciones

---

## 🚀 PRÓXIMOS PASOS INMEDIATOS:

1. Crear tests de regresión para cada punto del review
2. Implementar correcciones una por una
3. Ejecutar suite completa después de cada corrección
4. Generar comparación final reproducible
5. Documentar todo en informe único

**Comenzaré con el Punto 1: Resolver la contradicción de las 80 vs 440 operaciones.**