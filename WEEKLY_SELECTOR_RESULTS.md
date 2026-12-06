# Resultados del Selector Semanal de Estrategias (SPY, 2016–2025)

## Pregunta

¿Cambiar de estrategia según el contexto agrega valor neto frente a mantener una regla fija?

## Diseño

- **Datos**: `data/spy_2011_2025-12-31.csv` (SHA-256 `b12bb112defee40c578696f9f0fe2b33a7c245da662ec56c677fce11ccc061e5`, 3772 sesiones, 2011-01-03 → 2025-12-31).
- **Walk-forward**: para cada año de prueba 2016–2025, train = 3 años previos completos.
- **Selección de variantes** (últimos 12 meses del train, mismo motor/capital/fechas/costos): SMA(100/150/200) y Momentum(21/63/126); criterio: mayor retorno neto → menor drawdown → menor turnover.
- **Menú de 4** fijado antes del primer día de test: `buy_hold` + mejor SMA + mejor momentum + `cash`.
- **Ejecución**: señal con la última vela cerrada, orden en la apertura siguiente, valoración al cierre, sizing 95% del efectivo, **10 bps por lado**, liquidación al cierre de fin de ventana. Cartera única conservada al cambiar de estrategia (cambiar entre reglas que devuelven LONG no genera compraventa).
- **PPO**: Stable-Baselines3, MLP [32, 32], n_steps=128, batch_size=32, lr=3e-4, gamma=0.97, 4096 pasos semanales solicitados, semillas 11/29/47 en CPU, `predict(deterministic=True)`.
- **Selector simple**: mayor retorno neto compuesto de las últimas 8 semanas cerradas (carteras de referencia separadas como insumo; la cartera del selector opera con sus propios costos); empate → mantener activa; sin historial → mejor regla fija de train.

## Resultados fuera de muestra (retorno neto %, mediana de 3 semillas)

| Año | PPO mediana | Selector simple | Mejor fija (train) | PPO − Simple | PPO − Fija |
|-----|------------:|----------------:|-------------------:|-------------:|-----------:|
| 2016 | 10.34 | 6.16 | 10.24 | +4.18 | +0.11 |
| 2017 | 17.27 | 12.58 | 17.16 | +4.69 | +0.11 |
| 2018 | −6.82 | −2.12 | −6.91 | −4.70 | +0.09 |
| 2019 | 28.08 | 5.83 | 2.54 | +22.26 | +25.54 |
| 2020 | 15.50 | 8.29 | 15.39 | +7.21 | +0.11 |
| 2021 | 27.48 | 21.03 | 27.36 | +6.45 | +0.12 |
| 2022 | −19.28 | −22.08 | −19.36 | +2.80 | +0.08 |
| 2023 | 1.64 | 9.99 | 0.00 | −8.35 | +1.64 |
| 2024 | 23.26 | 13.62 | 23.14 | +9.64 | +0.12 |
| 2025 | 15.17 | 9.58 | 15.06 | +5.59 | +0.11 |

**Conteo PPO vs selector simple: 8 ganados / 0 empatados / 2 perdidos.**
Mediana del exceso: **+5.14 pp vs selector simple**, **+0.11 pp vs mejor regla fija elegida en train**.

### Dependencia de la semilla (retorno neto individual, %)

| Año | s11 | s29 | s47 |
|-----|----:|----:|----:|
| 2016 | 10.34 | 1.59 | 10.34 |
| 2017 | 17.27 | 3.97 | 17.27 |
| 2018 | −8.81 | 0.00 | −6.82 |
| 2019 | 28.08 | 28.08 | −2.55 |
| 2020 | 15.50 | 13.11 | 15.50 |
| 2021 | 27.48 | 6.88 | 27.48 |
| 2022 | −20.43 | −8.26 | −19.28 |
| 2023 | 22.75 | −1.53 | 1.64 |
| 2024 | 23.26 | 0.00 | 23.26 |
| 2025 | 15.17 | 8.93 | 15.17 |

La semilla 29 es sistemáticamente la peor: el resultado depende fuertemente de la inicialización. Con 4096 pasos (~5 semanas de entrenamiento efectivo por año) la política tiende a degenerar en "comprar y mantener" (cambios de estrategia ≈ 0 en casi todos los años), lo que explica por qué se acerca a la mejor regla fija pero no la supera de forma consistente.

### Tiempo en efectivo y cambios de estrategia (PPO, rango entre semillas)

| Año | Exposición | Cambios de estrategia |
|-----|-----------:|----------------------:|
| 2016 | 0.64–1.00 | 0 |
| 2017 | 0.20–1.00 | 0 |
| 2018 | 0.00–1.00 | 0–1 |
| 2019 | 0.52–1.00 | 0 |
| 2020 | 0.67–1.00 | 0 |
| 2021 | 0.40–1.00 | 0 |
| 2022 | 0.11–1.00 | 0 |
| 2023 | 0.34–1.00 | 0–12 |
| 2024 | 0.00–1.00 | 0–1 |
| 2025 | 0.49–1.00 | 0–2 |

El selector simple cambia de estrategia 4–10 veces por año y mantiene exposición 0.49–0.94; PPO con estos hiperparámetros casi no rota (la recompensa logarítmica semanal premia quedarse en LONG).

## Conclusión (salida de la corrida fuera de muestra)

1. **PPO supera al selector simple en 8 de 10 años** (+5.14 pp de mediana), pero **apenas empata con la mejor regla fija elegida en train** (+0.11 pp de mediana; en 2019 +25.54 pp es la única excepción grande).
2. El valor agregado de "cambiar de estrategia según el contexto" **no se materializa neto** frente a una regla fija bien elegida con este presupuesto de entrenamiento: la mejora de PPO viene sobre todo de evitar los falsos positivos del selector simple (2018, 2023), no de batir sistemáticamente a la fija.
3. La dependencia de la semilla es alta (rango de ~25 pp en 2019 y 2023 entre semillas): con 4096 pasos semanales el agente no converge a una política de rotación robusta.

## Reproducibilidad

```bash
# Prueba corta (smoke)
python weekly_selector.py --data data/spy_2011_2025-12-31.csv \
    --first-test-year 2025 --end 2025-12-31 --seeds 11 --timesteps 512 \
    --cost-bps 10 --output data/weekly_selector_smoke.json

# Experimento completo
python weekly_selector.py --data data/spy_2011_2025-12-31.csv \
    --first-test-year 2016 --end 2025-12-31 --seeds 11 29 47 --timesteps 4096 \
    --cost-bps 10 --output data/weekly_selector_2016_2025.json

# Suite de pruebas
python -m unittest discover -s tests -v
```

JSON completo con SHA-256 del CSV, fechas efectivas, parámetros, semillas, variantes probadas/elegidas, retornos netos, Sharpe, drawdown, operaciones, costos y estrategia activa por semana: `data/weekly_selector_2016_2025.json`.