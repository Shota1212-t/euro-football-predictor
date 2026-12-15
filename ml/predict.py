"""ローカル推論用。本番APIにはオンデマンド予測を置かない。"""
from __future__ import annotations

import pandas as pd

from .calibration import apply_temperature
from .config import TARGET_NAMES
from .model_io import load_production_model


class Predictor:
    def __init__(self):
        self.model, self.meta = load_production_model()

    def predict_features(self, features: dict):
        columns = self.meta["features"]
        X = pd.DataFrame([{column: features.get(column) for column in columns}])
        probabilities = apply_temperature(
            self.model.predict_proba(X)[0],
            float(self.meta.get("temperature", 1.0)),
        )
        predicted_index = int(probabilities.argmax())
        return {
            "home_win_probability": float(probabilities[0]),
            "draw_probability": float(probabilities[1]),
            "away_win_probability": float(probabilities[2]),
            "predicted_result": TARGET_NAMES[predicted_index],
            "model_version": self.meta["version"],
        }
