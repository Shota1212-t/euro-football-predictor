"""本番LightGBMモデルの学習。

手順:
1. 時系列分割（学習70% / 検証15% / テスト15%）。検証は校正用と選択用に半分ずつ。
2. 候補は「従来特徴量」と「従来+Elo差+リーグダミー」。どちらも温度スケーリングで校正し、
   選択用データのLog Lossで選ぶ。テストは選定に使わない。
3. 本番モデルは全データで再学習し、温度は校正用データで推定した値を引き継ぐ。
   メタデータの指標は再学習前モデルのテスト評価であり、その旨を明記する。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from .calibration import apply_temperature, fit_temperature
from .config import MODEL_DIR, RANDOM_STATE, REPORT_DIR
from .evaluate import baseline_evaluations, evaluate
from .features import MODEL_FEATURE_COLUMNS
from .model_io import save_production_model
from .prepare_data import load_training_matches
from .features import build_features
from .split import calibration_selection_split, chronological_split

LEGACY_COLUMNS = [
    column
    for column in MODEL_FEATURE_COLUMNS
    if column != "elo_diff" and not column.startswith("league_")
]


def make_model() -> Pipeline:
    return Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            (
                "model",
                LGBMClassifier(
                    objective="multiclass",
                    num_class=3,
                    n_estimators=400,
                    learning_rate=0.03,
                    num_leaves=20,
                    subsample=0.8,
                    colsample_bytree=0.8,
                    class_weight="balanced",
                    random_state=RANDOM_STATE,
                    verbosity=-1,
                ),
            ),
        ]
    )


def train_variant(name, train, calibration, selection, test, columns):
    model = make_model()
    model.fit(train[columns], train.target)
    temperature = fit_temperature(
        calibration.target, model.predict_proba(calibration[columns])
    )

    def metrics(part):
        return evaluate(
            part.target,
            apply_temperature(model.predict_proba(part[columns]), temperature),
        )

    return {
        "name": name,
        "columns": columns,
        "model": model,
        "temperature": temperature,
        "selection": metrics(selection),
        "test": metrics(test),
        "test_uncalibrated": evaluate(test.target, model.predict_proba(test[columns])),
    }


def train():
    matches = load_training_matches()
    df = build_features(matches)
    train_df, validation_df, test_df = chronological_split(df)
    calibration_df, selection_df = calibration_selection_split(validation_df)

    variants = [
        train_variant(
            "legacy", train_df, calibration_df, selection_df, test_df, LEGACY_COLUMNS
        ),
        train_variant(
            "elo_league",
            train_df,
            calibration_df,
            selection_df,
            test_df,
            MODEL_FEATURE_COLUMNS,
        ),
    ]
    selected = min(variants, key=lambda v: v["selection"]["log_loss"])
    baselines = baseline_evaluations(train_df.target, test_df.target)

    # 本番モデルは全データで再学習する（直近データを取り込むため）。
    production = make_model()
    refit_df = df
    production.fit(refit_df[selected["columns"]], refit_df.target)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    imputer_medians = save_production_model(production, selected["columns"])

    metadata = {
        "model": "LightGBM",
        "version": f"lightgbm_no_odds_temperature_v3_{datetime.now(timezone.utc):%Y%m%d}",
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "production_variant": "no_odds",
        "production_calibration": "temperature_scaling",
        "temperature": selected["temperature"],
        "imputer_medians": imputer_medians,
        "selected_variant": selected["name"],
        "selection_reason": (
            "Legacy features vs legacy+Elo difference+league dummies, both "
            "temperature-calibrated on the calibration half of validation and "
            "selected by log loss on the selection half. The test set is not "
            "used for selection. Production model is refit on all data "
            "with the fitted temperature; reported metrics are the pre-refit "
            "model's chronological holdout test results."
        ),
        "features": selected["columns"],
        "excluded_features": ["B365H", "B365D", "B365A"],
        "class_weight": "balanced",
        "train_end": str(train_df.Date.max().date()),
        "validation_start": str(validation_df.Date.min().date()),
        "test_start": str(test_df.Date.min().date()),
        "split": {
            "method": "chronological_holdout",
            "train_end": str(train_df.Date.max().date()),
            "validation_start": str(validation_df.Date.min().date()),
            "test_start": str(test_df.Date.min().date()),
            "test_samples": int(len(test_df)),
            "production_refit_end": str(refit_df.Date.max().date()),
        },
        "metrics": selected["test"],
        "baselines": baselines,
        "comparison": {
            variant["name"]: {
                "temperature": variant["temperature"],
                "selection": variant["selection"],
                "test": variant["test"],
                "test_uncalibrated": variant["test_uncalibrated"],
            }
            for variant in variants
        },
    }
    (MODEL_DIR / "lightgbm_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (REPORT_DIR / "lightgbm_metrics.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    for variant in variants:
        print(
            variant["name"],
            "T=", round(variant["temperature"], 3),
            "selection log_loss=", round(variant["selection"]["log_loss"], 4),
            "test accuracy=", round(variant["test"]["accuracy"], 4),
            "test log_loss=", round(variant["test"]["log_loss"], 4),
        )
    print("Production model:", metadata["version"], "variant:", selected["name"])
    return metadata["metrics"]


if __name__ == "__main__":
    train()
