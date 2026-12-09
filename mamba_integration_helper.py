
# Mamba Integration Helper Functions
# Add this to your trading system

import torch
import numpy as np
from pathlib import Path

class MambaPredictor:
    """Wrapper for Mamba model predictions"""
    
    def __init__(self, model_path="results/mamba_cpu_evaluation/mamba_model.pth"):
        # Load model (same code as above)
        self.model = ...  # Load from checkpoint
        self.mean = ...
        self.std = ...
        
    def predict(self, recent_prices, context_length=60):
        """Predict next price"""
        # Implementation from above
        return predicted_price
    
    def generate_signal(self, recent_prices, pcr_ratio=None):
        """Generate trading signal"""
        # Implementation from above
        return signal_dict

# Usage in your strategy:
predictor = MambaPredictor()
prediction = predictor.predict(historical_prices)
signal = predictor.generate_signal(historical_prices, pcr_ratio=0.92)
