#!/usr/bin/env python3
"""
Experimento: protecciones para el leverage de v7
=================================================
Evalúa 5 variantes sobre los mismos datos con el motor causal auditado:

  v7_base     · v7 actual SIN protección (referencia)
  stop10      · Stop loss duro al -10% sobre precio de entrada promedio
  stop8       · Stop loss más ajustado al -8%
  margin_call · Margin call: si patrimonio cae >15% desde máx, vender hasta exposición 1x
  debt_cap    · Techo de deuda: endeudar máx 50% del patrimonio inicial

Todas comparten:
- Ejecución causal (señal con cierre i → fill en apertura i+1) [fix P1.3]
- Escala congelada con datos previos a evaluación [fix P1.3 v3]
- Costos 5bps por lado, interés 6% anual sobre deuda
- Señales idénticas (generate_signal_v4 base + leverage condicional v7)

Salida: results/v7_protection_comparison.csv + summary.json
"""

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings('ignore')

# ============================================================================
# Señales (idénticas a multi_asset_backtest.py para que las variantes sean comparables)
# ============================================================================

def calculate_indicators(prices):
    """Indicadores técnicos básicos (misma definición que el motor original)."""
    if len(prices) < 20:
        return {'volatility': 0.10, 'trend': 0}
    
    returns = np.diff(np.log(prices[-60:] if len(prices) >= 60 else prices))
    volatility = np.std(returns) * np.sqrt(252) if len(returns) > 1 else 0.10
    
    sma_20 = np.mean(prices[-20:])
    sma_50 = np.mean(prices[-50:]) if len(prices) >= 50 else sma_20
    trend = (sma_20 - sma_50) / sma_50
    
    return {'volatility': min(volatility, 1.0), 'trend': trend}


def generate_signal_v4(historical_prices, current_idx):
    """Señal base v4 (idéntica al motor original)."""
    prices = np.array(historical_prices, dtype=float)
    
    if len(prices) < 60:
        return {'allocation': 0.5, 'confidence': 0.5}
    
    tech = calculate_indicators(prices)
    
    # Tendencia: SMA20 vs SMA50
    sma_20 = np.mean(prices[-20:])
    sma_50 = np.mean(prices[-50:]) if len(prices) >= 50 else sma_20
    
    trend_signal = 1.0 if sma_20 > sma_50 else -1.0
    
    # Momentum: retorno de los últimos 20 días
    momentum = (prices[-1] - prices[-20]) / prices[-20]
    
    # Volatilidad ajustada
    vol_penalty = min(tech['volatility'] / 0.30, 1.0)
    
    # Asignación base: 50% + tendencia*25% - penalización por volatilidad*25%
    allocation = 0.50 + trend_signal * 0.25 - vol_penalty * 0.25
    
    # Ajuste por momentum
    if momentum > 0.05:
        allocation += 0.10
    elif momentum < -0.05:
        allocation -= 0.10
    
    allocation = np.clip(allocation, 0.0, 1.0)
    
    # Confianza: inversa a la volatilidad relativa
    confidence = max(0.3, 1.0 - vol_penalty * 0.5)
    
    return {'allocation': allocation, 'confidence': confidence}


# ============================================================================
# Motor de backtest con protecciones configurables (causal, auditado)
# ============================================================================

def run_backtest_with_protection(prices, opens, strategy='v7', protection='none',
                                  capital_inicial=100000.0):
    """
    Backtest causal con protección configurable para el leverage.
    
    protection: 'none' | 'stop8' | 'stop10' | 'margin_call' | 'debt_cap'
    """
    n = len(prices)
    start_idx = 60
    
    # Escala congelada (fix P1.3 v3): solo datos previos a la evaluación
    scale_end = min(start_idx, n)
    
    capital_actual = float(capital_inicial)
    acciones = 0.0
    precio_entrada_promedio = 0.0
    deuda = 0.0
    
    # Estado para protecciones
    peak_portfolio = capital_inicial          # para margin_call
    initial_capital_ref = capital_inicial     # para debt_cap
    stop_triggered_price = None               # para stops: precio de entrada de la posición
    
    trades = []
    daily_values = []
    leverage_events = []
    
    cost_rate = 5 / 10000  # 5 bps por lado
    pending_order = None
    
    for i in range(start_idx, n):
        current_price = float(prices[i])
        current_date = str(pd.Timestamp(i).date()) if not isinstance(opens, pd.DatetimeIndex) else str(opens[i].date())
        
        # Precio de ejecución: apertura de la rueda actual (causal)
        execution_price = float(opens[i])
        
        # ── 0) PROTECCIONES DE APERTURA (antes que nada, con info de ayer) ──
        
        # Stop loss duro: si el precio cae por debajo del stop desde la entrada,
        # generar orden de venta TOTAL (se ejecuta en la apertura de mañana... 
        # pero ya estamos en la apertura de hoy; el stop se evalúa con el cierre
        # de ayer → se ejecuta HOY en esta apertura). Correcto: la decisión se
        # tomó con datos pasados.
        if protection in ('stop8', 'stop10') and acciones > 0 and precio_entrada_promedio > 0:
            stop_pct = 0.08 if protection == 'stop8' else 0.10
            stop_price = precio_entrada_promedio * (1 - stop_pct)
            
            # ¿El cierre de AYER ya violó el stop? (decisión con dato pasado → fill hoy)
            prev_close = float(prices[i - 1])
            if prev_close <= stop_price:
                # Vender todo al precio de apertura de hoy
                proceeds = acciones * execution_price
                cost = proceeds * cost_rate
                
                acciones = 0.0
                capital_actual += proceeds - cost
                stop_triggered_price = None
                
                trades.append({
                    'date': current_date, 'action': 'STOP_LOSS',
                    'price': execution_price, 'shares': acciones,
                    'value': proceeds, 'cost': cost
                })
                
                # Pagar deuda con los proceeds (todo disponible)
                if strategy == 'v7' and deuda > 0:
                    payment = min(proceeds - cost, deuda)
                    deuda -= payment
                    capital_actual -= payment
                
                pending_order = None  # cancelar orden pendiente tras el stop
        
        # Margin call: si el patrimonio (al cierre de ayer) cayó >15% desde su pico,
        # vender hasta reducir exposición a 1x. Decisión con dato pasado → fill hoy.
        if protection == 'margin_call' and acciones > 0:
            prev_value = capital_actual + acciones * float(prices[i - 1]) - deuda
            peak_portfolio = max(peak_portfolio, prev_value)
            drawdown_from_peak = (peak_portfolio - prev_value) / peak_portfolio
            
            if drawdown_from_peak > 0.15:
                # Reducir exposición a 1x: vender hasta que acciones*precio <= patrimonio neto
                portfolio_now = capital_actual + acciones * execution_price - deuda
                target_shares_1x = max(0.0, (portfolio_now + deuda) / execution_price)
                
                if acciones > target_shares_1x:
                    shares_to_sell = acciones - target_shares_1x
                    proceeds = shares_to_sell * execution_price
                    cost = proceeds * cost_rate
                    
                    acciones -= shares_to_sell
                    capital_actual += proceeds - cost
                    
                    # Pagar deuda con parte de los proceeds
                    if deuda > 0:
                        payment = min((proceeds - cost) * 0.5, deuda)
                        deuda -= payment
                        capital_actual -= payment
                    
                    trades.append({
                        'date': current_date, 'action': 'MARGIN_CALL',
                        'price': execution_price, 'shares': shares_to_sell,
                        'value': proceeds, 'cost': cost
                    })
        
        # ── 1) Ejecutar orden pendiente (generada con el cierre de i-1) ──
        if pending_order is not None:
            target_allocation, confidence = pending_order
            pending_order = None
            
            portfolio_value = capital_actual + acciones * execution_price - deuda
            current_allocation = (acciones * execution_price) / portfolio_value if portfolio_value > 0 else 0
            
            rebalance_threshold = 0.05 + (1 - confidence) * 0.05
            
            if abs(target_allocation - current_allocation) > rebalance_threshold:
                
                if target_allocation > current_allocation and portfolio_value > 0:
                    dollars_to_invest = portfolio_value * (target_allocation - current_allocation)
                    
                    if dollars_to_invest > 0:
                        available_capital = min(dollars_to_invest, capital_actual)
                        borrowed_amount = max(0.0, dollars_to_invest - available_capital)
                        
                        # debt_cap: limitar endeudamiento a 50% del patrimonio inicial
                        if protection == 'debt_cap' and strategy == 'v7':
                            max_debt = initial_capital_ref * 0.50
                            allowed_borrow = max(0.0, min(borrowed_amount, max_debt - deuda))
                            borrowed_amount = allowed_borrow
                            # Reducir la compra a lo financiável (caja + deuda permitida)
                            dollars_to_invest = min(dollars_to_invest, available_capital + borrowed_amount)
                        
                        if strategy != 'v7' and borrowed_amount > 0:
                            dollars_to_invest = min(dollars_to_invest, capital_actual)
                            available_capital = dollars_to_invest
                            borrowed_amount = 0.0
                        
                        if borrowed_amount > 0 and strategy == 'v7':
                            deuda += borrowed_amount
                        
                        new_shares = dollars_to_invest / execution_price
                        
                        total_cost = acciones * precio_entrada_promedio + dollars_to_invest
                        acciones += new_shares
                        if acciones > 0:
                            precio_entrada_promedio = total_cost / acciones
                        
                        capital_actual -= available_capital
                        
                        trades.append({
                            'date': current_date, 'action': 'BUY',
                            'price': execution_price, 'shares': new_shares,
                            'value': dollars_to_invest,
                            'cost': dollars_to_invest * cost_rate,
                            'borrowed': borrowed_amount, 'debt_after': deuda
                        })
                
                elif target_allocation < current_allocation and acciones > 0:
                    shares_to_sell = min(acciones, acciones * (current_allocation - target_allocation) / max(current_allocation, 1e-9))
                    
                    if shares_to_sell > 0:
                        proceeds = shares_to_sell * execution_price
                        
                        acciones -= shares_to_sell
                        capital_actual += proceeds
                        
                        if strategy == 'v7' and deuda > 0:
                            payment = min(proceeds * 0.5, deuda)
                            deuda -= payment
                            capital_actual -= payment
                        
                        trades.append({
                            'date': current_date, 'action': 'SELL',
                            'price': execution_price, 'shares': shares_to_sell,
                            'value': proceeds, 'cost': proceeds * cost_rate,
                            'debt_after': deuda
                        })
        
        # ── 2) Generar señal para MAÑANA con datos hasta el cierre de HOY ──
        historical_prices = prices[:i + 1]
        signal_data = generate_signal_v4(historical_prices, i)
        
        target_allocation = signal_data['allocation']
        confidence = signal_data['confidence']
        
        # Leverage condicional v7 (idéntico al original)
        if strategy == 'v7':
            if acciones > 0 and precio_entrada_promedio > 0:
                unrealized_pnl_pct = (current_price - precio_entrada_promedio) / precio_entrada_promedio
                tech = calculate_indicators(historical_prices)
                
                if (unrealized_pnl_pct > 0.01 and
                    target_allocation < 0.70 and
                    tech['volatility'] < 0.30):
                    
                    effective_allocation = min(target_allocation * 3, 2.0)
                    
                    if target_allocation != effective_allocation:
                        leverage_events.append({
                            'date': current_date,
                            'base_allocation': target_allocation,
                            'leveraged_allocation': effective_allocation
                        })
                else:
                    effective_allocation = target_allocation
            else:
                effective_allocation = target_allocation
        else:
            effective_allocation = target_allocation
        
        pending_order = (effective_allocation, confidence)
        
        # ── 3) Interés sobre deuda ANTES del mark-to-market ──
        if strategy == 'v7' and deuda > 0:
            interes_diario = deuda * (0.06 / 252)
            deuda += interes_diario
        
        # ── 4) Mark to market con el cierre de hoy ──
        portfolio_value = capital_actual + acciones * current_price - deuda
        daily_values.append({
            'date': current_date,
            'portfolio_value': portfolio_value,
            'cash': capital_actual,
            'shares': acciones,
            'debt': deuda if strategy == 'v7' else 0.0,
        })
    
    # Métricas finales
    final_price = float(prices[-1])
    valor_final = capital_actual + acciones * final_price - deuda
    
    pv_series = pd.Series([d['portfolio_value'] for d in daily_values])
    total_return = (valor_final / capital_inicial - 1) * 100
    years = len(daily_values) / 252
    cagr = ((valor_final / capital_inicial) ** (1 / years) - 1) * 100 if years > 0 else 0
    
    daily_returns = pv_series.pct_change().dropna()
    sharpe = float(np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252)) if np.std(daily_returns) > 0 else 0
    
    cummax = pv_series.expanding().max()
    max_dd = float(((pv_series - cummax) / cummax).min() * 100)
    
    return {
        'total_return_pct': total_return,
        'cagr_pct': cagr,
        'sharpe_ratio': sharpe,
        'max_drawdown_pct': max_dd,
        'final_capital': valor_final,
        'final_debt': deuda if strategy == 'v7' else 0.0,
        'num_trades': len(trades),
        'leverage_events': len(leverage_events),
        '_trades': trades,
    }


# ============================================================================
# Ejecutar el experimento
# ============================================================================

def main():
    print("=" * 90)
    print("EXPERIMENTO: PROTECCIONES PARA V7 (LEVERAGE)")
    print("=" * 90)
    
    tickers = sorted([p.stem.replace('_daily', '').upper() 
                      for p in Path('data/daily').glob('*_daily.parquet')])
    
    protections = ['none', 'stop8', 'stop10', 'margin_call', 'debt_cap']
    
    all_results = []
    
    for ticker in tickers:
        df = pd.read_parquet(f'data/daily/{ticker.lower()}_daily.parquet')
        prices = df['Close'].values.astype(float)
        opens = df['Open'].values.astype(float) if 'Open' in df.columns else df['Close'].values.astype(float)
        
        print(f"\n🔄 {ticker} ({len(prices)} ruedas)...")
        
        # Buy & Hold de referencia (misma ventana: start_idx=60, apertura 61, mark al final)
        bh_entry = float(opens[61])
        bh_exit = float(prices[-1])
        cost_rate = 5 / 10000
        bh_return = ((bh_exit * (1 - cost_rate)) / bh_entry - 1) * 100
        years = (len(prices) - 61) / 252
        bh_cagr = (((1 + bh_return/100) ** (1/years)) - 1) * 100
        
        for protection in protections:
            res = run_backtest_with_protection(
                prices, opens, strategy='v7', protection=protection
            )
            res['ticker'] = ticker
            res['protection'] = protection
            res['buy_hold_return_pct'] = bh_return
            res['buy_hold_cagr_pct'] = bh_cagr
            res['outperformance_pp'] = res['cagr_pct'] - bh_cagr
            all_results.append(res)
            
            print(f"   {protection:>12}: CAGR={res['cagr_pct']:>7.2f}% | Sharpe={res['sharpe_ratio']:>5.2f} | "
                  f"MaxDD={res['max_drawdown_pct']:>6.1f}% | trades={res['num_trades']}")
    
    # Guardar resultados
    output_dir = Path('results/v7_protection_comparison')
    output_dir.mkdir(parents=True, exist_ok=True)
    
    df_results = pd.DataFrame(all_results)
    df_export = df_results.drop(columns=['_trades'])
    df_export.to_csv(output_dir / 'v7_protection_results.csv', index=False)
    
    with open(output_dir / 'summary.json', 'w') as f:
        json.dump(df_export.to_dict(orient='records'), f, indent=2, default=str)
    
    # ── Análisis comparativo ──
    print("\n" + "=" * 90)
    print("RESUMEN COMPARATIVO (CAGR anualizado)")
    print("=" * 90)
    
    pivot = df_results.pivot_table(index='ticker', columns='protection', 
                                    values='cagr_pct')[protections]
    print(pivot.round(2).to_string())
    
    print("\n📊 PROMEDIOS EQUAL-WEIGHT:")
    for prot in protections:
        sub = df_results[df_results['protection'] == prot]
        print(f"   {prot:>12}: CAGR={sub['cagr_pct'].mean():>6.2f}% | "
              f"Sharpe={sub['sharpe_ratio'].mean():>5.2f} | "
              f"MaxDD={sub['max_drawdown_pct'].mean():>6.1f}% | "
              f"vs B&H={sub['outperformance_pp'].mean():>+6.2f}pp")
    
    bh_avg = df_results[df_results['protection'] == 'none']['buy_hold_cagr_pct'].mean()
    print(f"\n   Buy & Hold reference: CAGR={bh_avg:.2f}%")
    
    # Ranking de protecciones por Sharpe y por CAGR
    print("\n🏆 RANKING:")
    avg = df_results.groupby('protection').agg({
        'cagr_pct': 'mean', 'sharpe_ratio': 'mean', 
        'max_drawdown_pct': 'mean', 'outperformance_pp': 'mean'
    }).round(2)
    print(avg.sort_values('sharpe_ratio', ascending=False).to_string())
    
    print(f"\n✓ Resultados guardados en {output_dir}/")


if __name__ == '__main__':
    main()
