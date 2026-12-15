"""データアクセス層。"""
from __future__ import annotations
import json
from functools import lru_cache
from pathlib import Path
from typing import Any
from .config import PROCESSED_DIR, PREDICTIONS_DIR, DATA_DIR


@lru_cache(maxsize=64)
def _read_json_cached(path_text: str):
    path = Path(path_text)
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def _read_json(path: Path, default: Any):
    if not path.exists():
        return default
    try:
        return _read_json_cached(str(path.resolve()))
    except (json.JSONDecodeError, OSError):
        return default


def is_stale(iso_timestamp: str | None, hours: int = 24) -> bool:
    if not iso_timestamp:
        return True
    from datetime import datetime, timezone
    try:
        timestamp = datetime.fromisoformat(iso_timestamp)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - timestamp).total_seconds() > hours * 3600
    except ValueError:
        return True


def get_leagues() -> list[dict]:
    return _read_json(PROCESSED_DIR / "leagues.json", [])


def get_league(league_id: str) -> dict | None:
    return next((item for item in get_leagues() if item["id"] == league_id), None)


def get_teams() -> dict[str, dict]:
    return _read_json(PROCESSED_DIR / "teams.json", {})


def get_team(team_id: str) -> dict | None:
    return get_teams().get(team_id)




def _team_visual(team_id: str | None) -> dict:
    team = get_team(team_id) if team_id else None
    return {"logo_url": (team or {}).get("logo_url"), "color": (team or {}).get("color")}


def _enrich_team_payload(payload: dict | None) -> dict | None:
    if not isinstance(payload, dict):
        return payload
    enriched = dict(payload)
    visual = _team_visual(enriched.get("id"))
    enriched["logo_url"] = enriched.get("logo_url") or visual["logo_url"]
    enriched["color"] = enriched.get("color") or visual["color"] or "#334155"
    return enriched


def _enrich_prediction(match: dict) -> dict:
    enriched = dict(match)
    enriched["home_team"] = _enrich_team_payload(match.get("home_team"))
    enriched["away_team"] = _enrich_team_payload(match.get("away_team"))
    return enriched

def get_players() -> dict[str, dict]:
    return _read_json(PROCESSED_DIR / "players.json", {})


def get_player(player_id: str) -> dict | None:
    return get_players().get(player_id)


def get_managers() -> dict[str, dict]:
    return _read_json(PROCESSED_DIR / "managers.json", {})


def get_manager(manager_id: str) -> dict | None:
    return get_managers().get(manager_id)


def get_standings(league_id: str, tab: str = "total") -> list[dict]:
    data = _read_json(PROCESSED_DIR / "standings" / f"{league_id}.json", {})
    rows = data if isinstance(data, list) else data.get(tab) or data.get("total", [])
    return [{**row, "team_logo_url": _team_visual(row.get("team_id"))["logo_url"]} for row in rows]

def get_rankings_payload(league_id: str) -> dict:
    return _read_json(
        PROCESSED_DIR / "rankings" / f"{league_id}.json",
        {
            "metadata": {
                "league_id": league_id,
                "state": "not_generated",
                "message": "ランキングデータをまだ生成していません。",
                "available_types": [],
                "unavailable_types": [],
            },
            "goals": [],
            "assists": [],
            "appearances": [],
            "yellow_cards": [],
            "red_cards": [],
        },
    )


def get_rankings(league_id: str, kind: str = "goals") -> list[dict]:
    return get_rankings_payload(league_id).get(kind, [])


def _kickoff(item: dict):
    from datetime import datetime, timezone

    try:
        kickoff = datetime.fromisoformat(
            str(item.get("kickoff", "")).replace("Z", "+00:00")
        )
    except ValueError:
        return None
    if kickoff.tzinfo is None:
        kickoff = kickoff.replace(tzinfo=timezone.utc)
    return kickoff


def get_predictions(include_past: bool = False) -> list[dict]:
    """予測一覧を返す。既定ではキックオフ済みを「今後の試合」に含めない。

    日次更新が遅れても終了済み試合が今後の試合として表示されないよう、
    配信側でも除外する。詳細表示は include_past=True で取得する。
    """
    from datetime import datetime, timezone

    rows = _read_json(PREDICTIONS_DIR / "matches.json", [])
    if not include_past:
        now = datetime.now(timezone.utc)
        rows = [
            item
            for item in rows
            if (_kickoff(item) is not None and _kickoff(item) > now)
        ]
    return [_enrich_prediction(item) for item in rows]


def get_prediction(match_id: str) -> dict | None:
    return next(
        (
            item
            for item in get_predictions(include_past=True)
            if item["id"] == match_id
        ),
        None,
    )


def get_completed_matches(
    league: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict]:
    rows = _read_json(PREDICTIONS_DIR / "completed_matches.json", [])
    if league:
        rows = [item for item in rows if item.get("league_id") == league]
    # 直近の試合から見せる。
    rows = sorted(rows, key=lambda item: item.get("kickoff", ""), reverse=True)
    if offset:
        rows = rows[offset:]
    if limit is not None:
        rows = rows[:limit]
    return [_enrich_prediction(item) for item in rows]


def get_completed_performance(league: str | None = None) -> dict:
    rows = get_completed_matches(league=league)
    recorded = [x for x in rows if x.get("prediction_status") == "recorded"]
    correct = sum(1 for x in recorded if x.get("is_correct"))
    total_predictions = len(recorded)
    incorrect_predictions = max(0, total_predictions - correct)
    return {
        "total_predictions": total_predictions,
        "correct_predictions": correct,
        "incorrect_predictions": incorrect_predictions,
        "accuracy": (correct / total_predictions * 100 if total_predictions else 0.0),
    }

def get_model_performance() -> dict | None:
    return _read_json(PREDICTIONS_DIR / "model_performance.json", None)


def get_data_status() -> list[dict]:
    return _read_json(DATA_DIR / "data_status.json", [])


def get_data_sources() -> list[dict]:
    return _read_json(DATA_DIR / "data_sources.json", [])
