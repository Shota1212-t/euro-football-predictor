"""温度スケーリングによる確率校正。

LightGBMの生確率は過信方向に偏るため、校正用データで温度Tを
Log Loss最小化で推定し、p^(1/T) を再正規化して使う。
予測クラス（argmax）は温度で変わらない。
"""
from __future__ import annotations

import numpy as np


def apply_temperature(probabilities, temperature: float) -> np.ndarray:
    """確率配列（n,3）または（3,）に温度スケーリングを適用する。"""
    values = np.asarray(probabilities, dtype=float)
    single = values.ndim == 1
    if single:
        values = values.reshape(1, -1)
    if temperature is None or temperature <= 0:
        raise ValueError("temperature must be positive")
    scaled = np.clip(values, 1e-12, 1.0) ** (1.0 / float(temperature))
    result = scaled / scaled.sum(axis=1, keepdims=True)
    return result[0] if single else result


def _log_loss(y: np.ndarray, probabilities: np.ndarray) -> float:
    picked = probabilities[np.arange(len(y)), y]
    return float(-np.mean(np.log(np.clip(picked, 1e-15, 1.0))))


def fit_temperature(y, probabilities, *, low: float = 0.3, high: float = 5.0) -> float:
    """黄金分割探索でLog Lossを最小化する温度を推定する。"""
    y_array = np.asarray(y, dtype=int)
    proba = np.asarray(probabilities, dtype=float)
    if len(y_array) == 0 or proba.shape != (len(y_array), 3):
        raise ValueError("y and probabilities must align as (n,) and (n, 3)")

    def objective(temperature: float) -> float:
        return _log_loss(y_array, apply_temperature(proba, temperature))

    ratio = (np.sqrt(5) - 1) / 2
    a, b = low, high
    c = b - ratio * (b - a)
    d = a + ratio * (b - a)
    for _ in range(80):
        if objective(c) < objective(d):
            b, d = d, c
            c = b - ratio * (b - a)
        else:
            a, c = c, d
            d = a + ratio * (b - a)
    return float((a + b) / 2)
