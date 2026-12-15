"""本番モデルの保存・読み込み。

モデルはLightGBMのテキスト形式（lightgbm_model.txt）で保存し、
欠損値補完の中央値はメタデータJSONに持つ。バイナリをリポジトリに
置かずに済み、差分確認と再現がしやすい。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import MODEL_DIR

MODEL_TXT_PATH = MODEL_DIR / "lightgbm_model.txt"
METADATA_PATH = MODEL_DIR / "lightgbm_metadata.json"


class ProductionModel:
    """中央値補完 + LightGBM Booster の最小ラッパー。"""

    def __init__(self, booster, medians: dict[str, float], features: list[str]):
        self.booster = booster
        self.medians = medians
        self.features = features

    def _prepare(self, X: pd.DataFrame) -> pd.DataFrame:
        frame = X.reindex(columns=self.features).copy()
        for column in self.features:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(
                self.medians.get(column, 0.0)
            )
        return frame

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        probabilities = self.booster.predict(self._prepare(X))
        probabilities = np.asarray(probabilities, dtype=float)
        if probabilities.ndim == 1:
            probabilities = probabilities.reshape(1, -1)
        return probabilities / probabilities.sum(axis=1, keepdims=True)


def load_production_model(
    model_path: Path = MODEL_TXT_PATH,
    metadata_path: Path = METADATA_PATH,
) -> tuple[ProductionModel, dict]:
    import lightgbm as lgb

    metadata = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
    booster = lgb.Booster(model_file=str(model_path))
    model = ProductionModel(
        booster=booster,
        medians=metadata.get("imputer_medians") or {},
        features=metadata["features"],
    )
    return model, metadata


def save_production_model(pipeline, features: list[str], model_path: Path = MODEL_TXT_PATH) -> dict:
    """sklearn Pipeline（imputer + LGBMClassifier）をテキスト形式で保存する。"""
    imputer = pipeline.named_steps["imputer"]
    classifier = pipeline.named_steps["model"]
    classifier.booster_.save_model(str(model_path))
    return {
        column: float(value)
        for column, value in zip(features, imputer.statistics_)
    }
