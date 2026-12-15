from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
METADATA_PATH = ROOT / "ml" / "models" / "lightgbm_metadata.json"
OUTPUT_PATH = ROOT / "data" / "predictions" / "model_performance.json"
COMPLETED_PATH = ROOT / "data" / "predictions" / "completed_matches.json"

RESULT_INDEX = {"Home Win": 0, "Draw": 1, "Away Win": 2}


def operational_metrics(completed: list[dict]) -> dict:
    """運用開始後に記録された予測と実結果から成績を計算する。

    予測記録のない試合は分母に入れない。確率は百分率表記を0-1へ直す。
    """
    recorded = [
        item
        for item in completed
        if item.get("prediction_status") == "recorded"
        and item.get("actual_result") in RESULT_INDEX
        and item.get("predicted_result") in RESULT_INDEX
    ]
    if not recorded:
        return {"available": False, "total": 0}

    def summarize(items):
        total = len(items)
        correct = sum(
            1 for item in items if item["predicted_result"] == item["actual_result"]
        )
        log_loss_terms = []
        brier_terms = []
        for item in items:
            probabilities = [
                float(item.get(key) or 0.0) / 100.0
                for key in (
                    "home_win_probability",
                    "draw_probability",
                    "away_win_probability",
                )
            ]
            total_probability = sum(probabilities)
            if total_probability <= 0:
                continue
            probabilities = [value / total_probability for value in probabilities]
            actual = RESULT_INDEX[item["actual_result"]]
            import math

            log_loss_terms.append(-math.log(max(probabilities[actual], 1e-15)))
            brier_terms.append(
                sum(
                    (probabilities[index] - (1.0 if index == actual else 0.0)) ** 2
                    for index in range(3)
                )
            )
        return {
            "total": total,
            "correct": correct,
            "accuracy": correct / total if total else 0.0,
            "log_loss": sum(log_loss_terms) / len(log_loss_terms) if log_loss_terms else None,
            "brier_score": sum(brier_terms) / len(brier_terms) if brier_terms else None,
        }

    by_league = []
    league_ids = sorted({item.get("league_id") for item in recorded if item.get("league_id")})
    for league_id in league_ids:
        items = [item for item in recorded if item.get("league_id") == league_id]
        summary = summarize(items)
        by_league.append(
            {
                "league_id": league_id,
                "league_name": items[0].get("league_name") or league_id,
                **summary,
            }
        )

    # 最大確率の帯ごとの表示確率と実際の的中率（校正の見え方）
    bins = []
    for lower, upper in [(0.0, 0.4), (0.4, 0.5), (0.5, 0.6), (0.6, 1.01)]:
        items = []
        for item in recorded:
            probabilities = [
                float(item.get(key) or 0.0) / 100.0
                for key in (
                    "home_win_probability",
                    "draw_probability",
                    "away_win_probability",
                )
            ]
            confidence = max(probabilities)
            if lower <= confidence < upper:
                items.append((confidence, item["predicted_result"] == item["actual_result"]))
        if items:
            bins.append(
                {
                    "range": f"{int(lower * 100)}-{min(int(upper * 100), 100)}%",
                    "count": len(items),
                    "mean_confidence": sum(c for c, _ in items) / len(items),
                    "hit_rate": sum(1 for _, hit in items if hit) / len(items),
                }
            )

    return {
        "available": True,
        **summarize(recorded),
        "by_league": by_league,
        "calibration_bins": bins,
        "model_versions": sorted(
            {item.get("model_version") for item in recorded if item.get("model_version")}
        ),
    }


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"必要なファイルがありません: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    try:
        with temporary.open("w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        json.loads(temporary.read_text(encoding="utf-8"))
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def build_payload(metadata: dict[str, Any], completed: list[dict] | None = None) -> dict[str, Any]:
    metrics = metadata.get("metrics") or {}
    report = metrics.get("classification_report") or {}
    class_metrics = {
        "home_win": report.get("HOME_WIN") or {},
        "draw": report.get("DRAW") or {},
        "away_win": report.get("AWAY_WIN") or {},
    }
    supports = [
        int(item.get("support", 0))
        for item in class_metrics.values()
    ]
    total_predictions = sum(supports)
    accuracy = float(metrics.get("accuracy", 0.0))
    operational = operational_metrics(completed or [])

    return {
        "model_name": metadata.get("model", "LightGBM"),
        "model_version": metadata.get("version"),
        "trained_at": metadata.get("trained_at"),
        "production_variant": metadata.get("production_variant"),
        "production_calibration": metadata.get("production_calibration"),
        "selection_reason": metadata.get("selection_reason"),
        "class_weight": metadata.get("class_weight"),
        "features": metadata.get("features") or [],
        "feature_count": len(metadata.get("features") or []),
        "excluded_features": metadata.get("excluded_features") or [],
        "train_end": metadata.get("train_end"),
        "validation_start": metadata.get("validation_start"),
        "test_start": metadata.get("test_start"),
        "evaluation_type": "chronological_holdout",
        "overall_accuracy": accuracy,
        "macro_f1": metrics.get("macro_f1"),
        "log_loss": metrics.get("log_loss"),
        "brier_score": metrics.get("brier_score"),
        "expected_calibration_error": metrics.get("expected_calibration_error"),
        "draw_precision": metrics.get("draw_precision"),
        "draw_recall": metrics.get("draw_recall"),
        "draw_f1": metrics.get("draw_f1"),
        "confusion_matrix": metrics.get("confusion_matrix") or [],
        "class_metrics": class_metrics,
        "total_predictions": total_predictions,
        "correct_predictions": int(round(accuracy * total_predictions)),
        "by_league": operational.get("by_league", []),
        "operational": operational,
        "operational_results_available": operational.get("available", False),
        "operational_note": (
            "ホールドアウト評価は再学習前モデルの時系列テスト結果です。"
            "運用成績は記録された予測と実結果から別途計算しています。"
        ),
        "probability_note": (
            "確率は温度スケーリングで校正しています。"
            "それでも現実の発生確率として断定はできません。"
        ),
    }


def main() -> None:
    metadata = read_json(METADATA_PATH)
    completed = []
    if COMPLETED_PATH.exists():
        completed = json.loads(COMPLETED_PATH.read_text(encoding="utf-8"))
    payload = build_payload(metadata, completed)
    atomic_write(OUTPUT_PATH, payload)
    print(f"モデル精度データ更新完了: {OUTPUT_PATH}")
    print(f"モデル: {payload['model_version']}")
    print(f"評価試合数: {payload['total_predictions']}")
    print(f"Accuracy: {payload['overall_accuracy']:.4f}")
    print(f"Macro F1: {payload['macro_f1']:.4f}")


if __name__ == "__main__":
    main()
