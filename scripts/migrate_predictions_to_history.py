from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATCHES_PATH = ROOT / "data" / "predictions" / "matches.json"
HISTORY_PATH = ROOT / "data" / "predictions" / "prediction_history.json"
TEMP_HISTORY_PATH = HISTORY_PATH.with_suffix(".json.tmp")
BACKUP_PATH = ROOT / "data" / "predictions" / "matches_before_real_predictions.json"


def load_json_safe(path: Path) -> list[dict] | dict:
    """Safely load JSON file."""
    if not path.exists():
        return [] if path.name.endswith("s.json") else {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return [] if path.name.endswith("s.json") else {}


def write_json(path: Path, payload: list | dict) -> None:
    """Write JSON file safely."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())


RECORD_WINDOW_DAYS = 10


def parse_kickoff(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def merge_predictions(existing_history: list[dict], predictions: list[dict], now: datetime) -> tuple[int, int]:
    """新規はキックオフ10日前から記録し、未来の既存記録はモデル版が変われば差し替える。

    運用成績が「表示中のモデル」の予測を評価できるようにするため。
    終了済み試合の記録は評価の公平性のため変更しない。
    """
    by_id = {str(item.get("id")): item for item in existing_history}
    added = refreshed = 0
    for prediction in predictions:
        match_id = str(prediction.get("id", ""))
        kickoff = parse_kickoff(prediction.get("kickoff"))
        if not match_id or kickoff is None:
            continue
        existing = by_id.get(match_id)
        if existing is not None:
            if kickoff > now and existing.get("model_version") != prediction.get("model_version"):
                record = convert_prediction_to_history(prediction)
                if record:
                    record["history_source"] = "model_version_refresh"
                    existing.update(record)
                    refreshed += 1
            continue
        if now <= kickoff <= now + timedelta(days=RECORD_WINDOW_DAYS):
            record = convert_prediction_to_history(prediction)
            if record:
                existing_history.append(record)
                by_id[match_id] = record
                added += 1
    return added, refreshed


def convert_prediction_to_history(prediction: dict) -> dict | None:
    """Convert prediction dict to history record format."""
    if not isinstance(prediction, dict):
        return None
    
    required = {
        "id",
        "league_id",
        "league_name",
        "kickoff",
        "home_team",
        "away_team",
        "home_win_probability",
        "draw_probability",
        "away_win_probability",
        "predicted_result",
        "confidence",
        "data_quality",
        "model_version",
    }
    
    if not required.issubset(set(prediction.keys())):
        return None
    
    return {
        "id": str(prediction["id"]),
        "league_id": prediction["league_id"],
        "league_name": prediction["league_name"],
        "kickoff": prediction["kickoff"],
        "home_team": prediction["home_team"],
        "away_team": prediction["away_team"],
        "home_win_probability": prediction["home_win_probability"],
        "draw_probability": prediction["draw_probability"],
        "away_win_probability": prediction["away_win_probability"],
        "predicted_result": prediction["predicted_result"],
        "confidence": prediction["confidence"],
        "data_quality": prediction["data_quality"],
        "history_source": "initial_prediction",
        "model_version": prediction["model_version"],
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    # Load existing history
    existing_history = load_json_safe(HISTORY_PATH)
    if not isinstance(existing_history, list):
        existing_history = []
    
    print(f"既存の予測履歴: {len(existing_history)}件")

    current_predictions = load_json_safe(MATCHES_PATH)
    if not isinstance(current_predictions, list):
        current_predictions = []
    print(f"現在の予測: {len(current_predictions)}件")

    added_count, refreshed_count = merge_predictions(
        existing_history, current_predictions, datetime.now(timezone.utc)
    )
    print(f"新しく追加: {added_count}件 / モデル版更新で差し替え: {refreshed_count}件")

    # Sort by kickoff (descending)
    existing_history.sort(key=lambda x: x.get("kickoff", ""), reverse=True)
    
    # Atomic write
    TEMP_HISTORY_PATH.unlink(missing_ok=True)
    try:
        with TEMP_HISTORY_PATH.open("w", encoding="utf-8") as f:
            json.dump(existing_history, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        
        # Verify
        written = json.loads(TEMP_HISTORY_PATH.read_text(encoding="utf-8"))
        if not isinstance(written, list):
            raise ValueError("History must be a list")
        
        # Replace
        os.replace(TEMP_HISTORY_PATH, HISTORY_PATH)
        print(f"予測履歴を保存: {HISTORY_PATH}")
        print(f"合計件数: {len(existing_history)}件")
    except Exception as e:
        TEMP_HISTORY_PATH.unlink(missing_ok=True)
        if HISTORY_PATH.exists():
            print(f"保存失敗。既存ファイルを保持: {e}", file=sys.stderr)
        else:
            raise


if __name__ == "__main__":
    import sys
    main()
