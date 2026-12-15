from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import data_store as ds


def _match(match_id, league_id, kickoff, **extra):
    row = {
        "id": match_id,
        "league_id": league_id,
        "kickoff": kickoff,
        "home_team": {"id": "home", "name": "Home"},
        "away_team": {"id": "away", "name": "Away"},
    }
    row.update(extra)
    return row


def test_get_predictions_excludes_kicked_off_matches(monkeypatch):
    rows = [
        _match("past", "pl", "2020-01-01T20:00:00Z"),
        _match("future", "pl", "2999-01-01T20:00:00Z"),
    ]
    monkeypatch.setattr(ds, "_read_json", lambda path, default: rows)
    monkeypatch.setattr(ds, "get_team", lambda team_id: None)

    assert [row["id"] for row in ds.get_predictions()] == ["future"]
    # 詳細表示では過去の予測も取得できる。
    assert ds.get_prediction("past")["id"] == "past"


def test_completed_matches_filter_by_league_and_sort_recent_first(monkeypatch):
    rows = [
        _match("pl-old", "pl", "2026-09-01T20:00:00Z"),
        _match("laliga", "laliga", "2026-12-01T20:00:00Z"),
        _match("pl-new", "pl", "2026-12-10T20:00:00Z"),
    ]
    monkeypatch.setattr(ds, "_read_json", lambda path, default: rows)
    monkeypatch.setattr(ds, "get_team", lambda team_id: None)

    filtered = ds.get_completed_matches(league="pl")
    assert [row["id"] for row in filtered] == ["pl-new", "pl-old"]
    assert [row["id"] for row in ds.get_completed_matches(limit=1)] == ["pl-new"]


def test_completed_performance_filters_by_league(monkeypatch):
    rows = [
        _match(
            "pl-hit",
            "pl",
            "2026-12-10T20:00:00Z",
            prediction_status="recorded",
            is_correct=True,
        ),
        _match(
            "pl-miss",
            "pl",
            "2026-12-09T20:00:00Z",
            prediction_status="recorded",
            is_correct=False,
        ),
        _match(
            "laliga-hit",
            "laliga",
            "2026-12-10T20:00:00Z",
            prediction_status="recorded",
            is_correct=True,
        ),
        _match(
            "pl-missing",
            "pl",
            "2026-12-08T20:00:00Z",
            prediction_status="missing",
            is_correct=None,
        ),
    ]
    monkeypatch.setattr(ds, "_read_json", lambda path, default: rows)
    monkeypatch.setattr(ds, "get_team", lambda team_id: None)

    performance = ds.get_completed_performance(league="pl")
    assert performance["total_predictions"] == 2
    assert performance["correct_predictions"] == 1
    assert performance["accuracy"] == 50.0


def test_model_router_exposes_only_performance():
    # オンデマンド予測は本番APIに置かない（推論依存関係と公開POSTを避ける）。
    from backend.app.routers import model

    paths = {route.path for route in model.router.routes}
    assert paths == {"/api/v1/model/performance"}
