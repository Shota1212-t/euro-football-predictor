"""学習データ生成。

リポジトリ内の固定履歴CSV（1部、2023-24〜2025-26）と
今シーズン終了済み結果（current_season_results.json）から作る。
今シーズンのチーム名は履歴CSV名へ対応付けて履歴を連続させる。
対応付けできないチーム（昇格組など）はAPI名のまま保持する。
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from .config import PROCESSED_DIR, ROOT
from .features import DIV_BY_LEAGUE_ID, build_features
from .team_names import csv_team_name

FIRST_DIVISION_PATH = ROOT / "data" / "history" / "first_division_matches.csv"
CURRENT_RESULTS_PATH = PROCESSED_DIR / "current_season_results.json"
RESULT_TO_FTR = {"Home Win": "H", "Draw": "D", "Away Win": "A"}


def load_training_matches() -> pd.DataFrame:
    history = pd.read_csv(FIRST_DIVISION_PATH, parse_dates=["Date"])
    known_teams = set(history["HomeTeam"]) | set(history["AwayTeam"])

    rows = []
    if CURRENT_RESULTS_PATH.exists():
        payload = json.loads(CURRENT_RESULTS_PATH.read_text(encoding="utf-8"))
        for item in payload:
            if item.get("actual_result") not in RESULT_TO_FTR:
                continue
            home_score, away_score = item.get("home_score"), item.get("away_score")
            if home_score is None or away_score is None:
                continue
            home_name = item.get("home_team", {}).get("name", "")
            away_name = item.get("away_team", {}).get("name", "")
            rows.append(
                {
                    "Season": "current",
                    "Div": DIV_BY_LEAGUE_ID.get(item.get("league_id"), ""),
                    "Date": pd.to_datetime(item.get("kickoff"), utc=True)
                    .tz_localize(None)
                    .normalize(),
                    "HomeTeam": csv_team_name(home_name, known_teams) or home_name,
                    "AwayTeam": csv_team_name(away_name, known_teams) or away_name,
                    "FTHG": home_score,
                    "FTAG": away_score,
                    "FTR": RESULT_TO_FTR[item["actual_result"]],
                    "HS": np.nan,
                    "AS": np.nan,
                    "HST": np.nan,
                    "AST": np.nan,
                }
            )

    matches = pd.concat([history, pd.DataFrame(rows)], ignore_index=True)
    return (
        matches.drop_duplicates(
            ["Div", "Date", "HomeTeam", "AwayTeam"], keep="last"
        )
        .sort_values(["Date", "Div", "HomeTeam"], kind="stable")
        .reset_index(drop=True)
    )


def run():
    matches = load_training_matches()
    features = build_features(matches)
    out = PROCESSED_DIR / "training_data.csv"
    features.to_csv(out, index=False)
    print(f"試合データ: {len(matches)}件（{matches.Date.min().date()}〜{matches.Date.max().date()}）")
    print(f"学習データ: {len(features)}件 -> {out}")
    return features


if __name__ == "__main__":
    run()
