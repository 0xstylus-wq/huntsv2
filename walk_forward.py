"""
╔═══════════════════════════════════════════════════════════════╗
║  WALK-FORWARD OPTIMIZATION - Re-entrenamiento Automático     ║
║                                                               ║
║  Entrena el modelo en períodos sucesivos y valida            ║
║  en datos futuros no vistos. Simula condiciones reales.      ║
╚═══════════════════════════════════════════════════════════════╝

Estrategia:
- Train: 3 años de datos
- Test: 1 año siguiente (no visto)
- Repite cada año hasta cubrir todo el histórico
- Evalúa robustez del modelo en diferentes regímenes de mercado
"""

import yfinance as yf
import pandas as pd
import numpy as np
from stable_baselines3 import PPO
from datetime import datetime
import json
import os
from rl_dqn import SPYTradingEnv
import warnings
warnings.filterwarnings("ignore")


class WalkForwardOptimizer:
    """
    Optimizador walk-forward para modelos RL.
    """
    
    def __init__(self, ticker: str = "SPY", start_year: int = 2013, end_year: int = 2026):
        """
        Args:
            ticker: Símbolo del activo
            start_year: Año inicial de los datos
            end_year: Año final de los datos
        """
        
        self.ticker = ticker
        self.start_year = start_year
        self.end_year = end_year
        
        print("=" * 70)
        print(f"  🔄 WALK-FORWARD OPTIMIZATION - {ticker}")
        print("=" * 70)
        print(f"\n📅 Período: {start_year} - {end_year}")
        print(f"   Train: 3 años | Test: 1 año\n")
    
    def load_data(self) -> pd.DataFrame:
        """Descarga todos los datos históricos."""
        
        start_date = f"{self.start_year}-01-01"
        end_date = f"{self.end_year + 1}-01-01"
        
        print(f"📥 Descargando {self.ticker} desde {start_date}...")
        
        data = yf.download(self.ticker, start=start_date, end=end_date, progress=False)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        
        print(f"   ✅ {len(data)} velas cargadas\n")
        
        return data
    
    def create_folds(self, data: pd.DataFrame):
        """
        Crea los folds para walk-forward validation.
        
        Returns:
            List of (train_data, test_data) tuples
        """
        
        folds = []
        
        for year in range(self.start_year + 3, self.end_year + 1):
            # Train: 3 años antes del año actual
            train_start = f"{year - 3}-01-01"
            train_end = f"{year}-01-01"
            
            # Test: 1 año siguiente
            test_start = f"{year}-01-01"
            test_end = f"{year + 1}-01-01"
            
            train_data = data.loc[train_start:train_end]
            test_data = data.loc[test_start:test_end]
            
            if len(train_data) > 0 and len(test_data) > 0:
                folds.append((train_data, test_data, year))
        
        return folds
    
    def train_and_evaluate(self, train_data: pd.DataFrame, test_data: pd.DataFrame, 
                          year: int, total_timesteps: int = 50_000):
        """
        Entrena y evalúa el modelo para un fold específico.
        
        Returns:
            dict con métricas de entrenamiento y evaluación
        """
        
        print(f"\n{'='*70}")
        print(f"  FOLD: {year} (Train: {len(train_data)} días, Test: {len(test_data)} días)")
        print(f"{'='*70}")
        
        # Entrenar modelo
        print("\n🎓 Entrenando modelo...")
        
        env = SPYTradingEnv(train_data, window_size=20)
        
        model = PPO(
            "MlpPolicy",
            env,
            learning_rate=3e-4,
            n_steps=2048,
            batch_size=64,
            n_epochs=10,
            gamma=0.99,
            gae_lambda=0.95,
            clip_range=0.2,
            verbose=0
        )
        
        model.learn(total_timesteps=total_timesteps, progress_bar=False)
        
        print(f"   ✅ Entrenamiento completado ({total_timesteps:,} timesteps)")
        
        # Evaluar en test set
        print("\n📈 Evaluando en test set...")
        
        env_test = SPYTradingEnv(test_data, window_size=20)
        obs, _ = env_test.reset()
        
        equity_curve = [env_test.initial_capital]
        actions_taken = []
        
        done = False
        while not done:
            action, _ = model.predict(obs, deterministic=True)
            obs, reward, terminated, truncated, info = env_test.step(action)
            
            actions_taken.append(int(action))
            equity_curve.append(info["equity"])
            
            done = terminated or truncated
        
        # Calcular métricas
        final_value = equity_curve[-1]
        total_return = ((final_value / env_test.initial_capital) - 1) * 100
        
        years = (test_data.index[-1] - test_data.index[20]).days / 365.25
        cagr = (((final_value / env_test.initial_capital) ** (1 / max(years, 0.1))) - 1) * 100
        
        # Buy & Hold comparison
        bh_return = ((test_data["Close"].iloc[-1] / test_data["Close"].iloc[0]) - 1) * 100
        
        # Sharpe Ratio
        daily_returns = np.diff(equity_curve) / np.array(equity_curve[:-1])
        if len(daily_returns) > 0 and np.std(daily_returns) > 0:
            sharpe = (np.mean(daily_returns) / np.std(daily_returns)) * np.sqrt(252)
        else:
            sharpe = 0
        
        # Max Drawdown
        equity_array = np.array(equity_curve)
        rolling_max = np.maximum.accumulate(equity_array)
        drawdown = (equity_array - rolling_max) / rolling_max
        max_dd = abs(np.min(drawdown)) * 100
        
        # Estadísticas de acciones
        n_buy = sum(1 for a in actions_taken if a == 2)
        n_sell = sum(1 for a in actions_taken if a == 0)
        n_hold = sum(1 for a in actions_taken if a == 1)
        
        results = {
            'year': year,
            'train_days': len(train_data),
            'test_days': len(test_data),
            'total_return_pct': total_return,
            'cagr': cagr,
            'sharpe_ratio': sharpe,
            'max_drawdown_pct': max_dd,
            'buy_hold_return_pct': bh_return,
            'alpha': total_return - bh_return,
            'n_buy': n_buy,
            'n_sell': n_sell,
            'n_hold': n_hold,
            'final_value': final_value,
        }
        
        # Imprimir resultados
        print(f"""
╔══════════════════════════════════════════════════╗
║  RESULTADOS FOLD {year}                        ║
╠══════════════════════════════════════════════════╣
║  Retorno Total:       {total_return:>8.2f}%          ║
║  CAGR:                {cagr:>8.2f}%          ║
║  Buy & Hold:          {bh_return:>8.2f}%          ║
║  Alpha Generado:      {results['alpha']:>+8.2f}%         ║
║  Sharpe Ratio:        {sharpe:>8.2f}           ║
║  Max Drawdown:        {max_dd:>8.2f}%          ║
║                                                  ║
║  Acciones:                                  ║
║    - Comprar:  {n_buy:>4d}                            ║
║    - Vender:   {n_sell:>4d}                            ║
║    - Mantener: {n_hold:>4d}                            ║
╚══════════════════════════════════════════════════╝
""")
        
        return results
    
    def run_optimization(self, total_timesteps_per_fold: int = 50_000):
        """
        Ejecuta la optimización walk-forward completa.
        
        Args:
            total_timesteps_per_fold: Timesteps para entrenar en cada fold
        """
        
        # Cargar datos
        data = self.load_data()
        
        # Crear folds
        folds = self.create_folds(data)
        
        print(f"📊 Total de folds a evaluar: {len(folds)}\n")
        
        all_results = []
        
        # Ejecutar cada fold
        for train_data, test_data, year in folds:
            results = self.train_and_evaluate(
                train_data, test_data, year, 
                total_timesteps=total_timesteps_per_fold
            )
            all_results.append(results)
        
        # Resumen final
        self._print_final_summary(all_results)
        
        # Guardar resultados
        self._save_results(all_results)
        
        return all_results
    
    def _print_final_summary(self, results: list):
        """Imprime resumen de todos los folds."""
        
        print("\n" + "=" * 70)
        print("  📊 RESUMEN FINAL - WALK-FORWARD OPTIMIZATION")
        print("=" * 70)
        
        # Tabla comparativa
        df = pd.DataFrame(results)
        
        print(f"\n{'Año':<6} {'Retorno%':>10} {'CAGR%':>10} {'Sharpe':>10} {'MaxDD%':>10} {'Alpha%':>10}")
        print("-" * 70)
        
        for _, row in df.iterrows():
            marker = "✅" if row['alpha'] > 0 else "❌"
            print(f"{marker}{int(row['year']):<5} {row['total_return_pct']:>10.2f} "
                  f"{row['cagr']:>10.2f} {row['sharpe_ratio']:>10.2f} "
                  f"{row['max_drawdown_pct']:>10.2f} {row['alpha']:>+10.2f}")
        
        # Estadísticas agregadas
        print("\n" + "=" * 70)
        print("  📈 ESTADÍSTICAS AGREGADAS")
        print("=" * 70)
        
        avg_return = df['total_return_pct'].mean()
        avg_cagr = df['cagr'].mean()
        avg_sharpe = df['sharpe_ratio'].mean()
        avg_dd = df['max_drawdown_pct'].mean()
        positive_alpha_count = (df['alpha'] > 0).sum()
        
        print(f"""
Retorno Promedio:      {avg_return:>8.2f}%
CAGR Promedio:         {avg_cagr:>8.2f}%
Sharpe Promedio:       {avg_sharpe:>8.2f}
Max Drawdown Promedio: {avg_dd:>8.2f}%

Folds con Alpha Positivo: {positive_alpha_count}/{len(df)} ({(positive_alpha_count/len(df))*100:.1f}%)
""")
        
        # Conclusión
        if positive_alpha_count / len(df) > 0.5:
            print("✅ CONCLUSIÓN: El modelo es ROBUSTO y genera alpha consistentemente.")
        else:
            print("⚠️  CONCLUSIÓN: El modelo NO es confiable. Requiere más ajustes.")
    
    def _save_results(self, results: list):
        """Guarda los resultados en archivo JSON."""
        
        filename = f"walk_forward_results_{self.ticker}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        
        with open(filename, 'w') as f:
            json.dump(results, f, indent=2)
        
        print(f"\n💾 Resultados guardados en: {filename}")


def main():
    """Función principal."""
    
    optimizer = WalkForwardOptimizer(
        ticker="SPY",
        start_year=2013,  # Empezar con 3 años de train + test
        end_year=2026
    )
    
    results = optimizer.run_optimization(
        total_timesteps_per_fold=50_000  # Reducir para prueba rápida
    )


if __name__ == "__main__":
    main()