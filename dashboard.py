"""
╔═══════════════════════════════════════════════════════════════╗
║  DASHBOARD EN TIEMPO REAL - SPY Strategy System              ║
║                                                               ║
║  Monitorea el paper trading y muestra métricas visuales.     ║
║  Ejecutar con: streamlit run dashboard.py                    ║
╚═══════════════════════════════════════════════════════════════╝

Características:
- Gráfico de equity en tiempo real
- Historial de operaciones
- Métricas clave (Sharpe, Drawdown, Win Rate)
- Comparativa con Buy & Hold
- Alertas automáticas
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import json
import os
from datetime import datetime
import yfinance as yf

# Configuración de la página
st.set_page_config(
    page_title="SPY Trading Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Título principal
st.title("📈 SPY Strategy System - Dashboard en Tiempo Real")
st.markdown("---")

# Sidebar con información del modelo
st.sidebar.header("⚙️ Configuración")

model_path = st.sidebar.text_input("Ruta del modelo", "ppo_spy_model.zip")
log_file = st.sidebar.text_input("Archivo de log", "paper_trading_log.json")

if st.sidebar.button("🔄 Actualizar Datos"):
    st.cache_data.clear()
    st.rerun()

# Cargar datos del log
@st.cache_data(ttl=60)  # Cache por 60 segundos
def load_trading_log(log_file):
    """Carga el historial de trading."""
    if os.path.exists(log_file):
        try:
            with open(log_file, 'r') as f:
                data = json.load(f)
                return data
        except:
            return None
    return None

log_data = load_trading_log(log_file)

if log_data is None:
    st.warning("⚠️ No se encontró archivo de log. Ejecuta primero: `python paper_trading.py`")
    st.stop()

# Extraer datos
initial_capital = log_data.get('initial_capital', 10_000)
current_capital = log_data.get('current_capital', initial_capital)
trades = log_data.get('trades', [])
equity_history = log_data.get('equity_history', [initial_capital])

# Métricas principales en columnas
col1, col2, col3, col4 = st.columns(4)

with col1:
    total_return = ((current_capital / initial_capital) - 1) * 100
    st.metric(
        label="💰 Capital Actual",
        value=f"${current_capital:,.2f}",
        delta=f"{total_return:+.2f}%"
    )

with col2:
    n_trades = len(trades)
    st.metric(
        label="📊 Total Operaciones",
        value=n_trades,
        delta=None
    )

with col3:
    if trades:
        wins = sum(1 for t in trades if t.get('profit', 0) > 0)
        win_rate = (wins / len(trades)) * 100 if len(trades) > 0 else 0
    else:
        win_rate = 0
    
    st.metric(
        label="🎯 Win Rate",
        value=f"{win_rate:.1f}%",
        delta=None
    )

with col4:
    # Calcular drawdown máximo simple
    if len(equity_history) > 1:
        equity_array = np.array(equity_history)
        rolling_max = np.maximum.accumulate(equity_array)
        drawdown = (equity_array - rolling_max) / rolling_max
        max_dd = abs(np.min(drawdown)) * 100
    else:
        max_dd = 0
    
    st.metric(
        label="📉 Max Drawdown",
        value=f"{max_dd:.2f}%",
        delta=None,
        delta_color="inverse"
    )

st.markdown("---")

# Gráfico de equity en el tiempo
st.subheader("📈 Curva de Equity")

if len(equity_history) > 1:
    fig = go.Figure()
    
    fig.add_trace(go.Scatter(
        y=equity_history,
        mode='lines+markers',
        name='Equity Portfolio',
        line=dict(color='#2E86AB', width=2),
        marker=dict(size=4)
    ))
    
    # Línea de capital inicial
    fig.add_hline(
        y=initial_capital,
        line_dash="dash",
        line_color="gray",
        annotation_text="Capital Inicial"
    )
    
    fig.update_layout(
        title="Evolución del Capital",
        xaxis_title="Iteraciones",
        yaxis_title="Valor ($)",
        hovermode='x unified',
        height=400
    )
    
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No hay suficientes datos para mostrar el gráfico de equity.")

# Tabla de operaciones recientes
st.subheader("📋 Historial de Operaciones")

if trades:
    # Convertir a DataFrame
    df_trades = pd.DataFrame(trades)
    
    # Mostrar últimas 20 operaciones
    st.dataframe(
        df_trades.tail(20)[['timestamp', 'action', 'price', 'shares', 'value']],
        use_container_width=True,
        hide_index=True
    )
else:
    st.info("No hay operaciones registradas aún.")

# Análisis de rendimiento
st.subheader("📊 Análisis de Rendimiento")

col1, col2 = st.columns(2)

with col1:
    st.markdown("#### Comparativa con Buy & Hold")
    
    # Obtener datos de SPY para comparación
    try:
        spy_data = yf.download("SPY", period="1mo", progress=False)
        if isinstance(spy_data.columns, pd.MultiIndex):
            spy_data.columns = spy_data.columns.get_level_values(0)
        
        spy_return = ((spy_data["Close"].iloc[-1] / spy_data["Close"].iloc[0]) - 1) * 100
        
        comparison_data = {
            "Métrica": ["Retorno Portfolio", "Retorno SPY", "Alpha Generado"],
            "Valor": [f"{total_return:.2f}%", f"{spy_return:.2f}%", f"{total_return - spy_return:+.2f}%"]
        }
        
        df_comparison = pd.DataFrame(comparison_data)
        st.table(df_comparison)
        
    except:
        st.warning("No se pudieron cargar datos de SPY para comparación.")

with col2:
    st.markdown("#### Estadísticas Detalladas")
    
    if trades:
        buy_trades = [t for t in trades if t['action'] == 'BUY']
        sell_trades = [t for t in trades if t['action'] == 'SELL']
        
        stats_data = {
            "Estadística": ["Total Compras", "Total Ventas", "Profit Promedio", "Mejor Trade"],
            "Valor": [
                len(buy_trades),
                len(sell_trades),
                f"${np.mean([t.get('profit', 0) for t in sell trades if 'profit' in t]):,.2f}" if sell_trades else "$0.00",
                f"${max([t.get('profit', 0) for t in sell_trades if 'profit' in t], default=0):,.2f}"
            ]
        }
        
        df_stats = pd.DataFrame(stats_data)
        st.table(df_stats)
    else:
        st.info("No hay suficientes datos para análisis detallado.")

# Alertas y recomendaciones
st.subheader("🔔 Alertas y Recomendaciones")

alerts = []

# Alerta 1: Drawdown profundo
if max_dd > 20:
    alerts.append({
        'tipo': '⚠️ ADVERTENCIA',
        'mensaje': f'Drawdown actual ({max_dd:.1f}%) excede el límite del 20%. Considera revisar la estrategia.'
    })

# Alerta 2: Win rate bajo
if win_rate < 40 and len(trades) > 10:
    alerts.append({
        'tipo': '⚠️ ADVERTENCIA',
        'mensaje': f'Win rate ({win_rate:.1f}%) es bajo. El modelo puede estar sobreoptimizado.'
    })

# Alerta 3: Buen rendimiento
if total_return > 10:
    alerts.append({
        'tipo': '✅ ÉXITO',
        'mensaje': f'Retorno de {total_return:.1f}% es excelente. Continuar monitoreando.'
    })

# Alerta 4: Sin operaciones recientes
if len(trades) == 0:
    alerts.append({
        'tipo': 'ℹ️ INFO',
        'mensaje': 'No hay operaciones registradas aún. Esperando señales del modelo.'
    })

if alerts:
    for alert in alerts:
        if alert['tipo'] == '⚠️ ADVERTENCIA':
            st.warning(alert['mensaje'])
        elif alert['tipo'] == '✅ ÉXITO':
            st.success(alert['mensaje'])
        else:
            st.info(alert['mensaje'])
else:
    st.success("✅ Todo en orden. No hay alertas activas.")

# Footer
st.markdown("---")
st.markdown("""
<div style='text-align: center; color: gray;'>
    <p>SPY Strategy System - Dashboard v1.0</p>
    <p>Desarrollado con Streamlit, Plotly y Stable-Baselines3</p>
</div>
""", unsafe_allow_html=True)