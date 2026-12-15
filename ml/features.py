import numpy as np
import pandas as pd
from .config import TARGET_MAP
BASE_OPTIONAL=['HS','AS','HST','AST','B365H','B365D','B365A']

MODEL_FEATURE_COLUMNS = [
    "home_recent_points", "away_recent_points", "recent_points_diff",
    "home_recent_gf", "away_recent_gf", "recent_gf_diff",
    "home_recent_ga", "away_recent_ga", "recent_ga_diff",
    "home_recent_shots", "away_recent_shots",
    "home_recent_sot", "away_recent_sot",
    "home_days_rest", "away_days_rest", "rest_days_diff",
    "home_history_count", "away_history_count",
    "elo_diff",
    "league_SP1", "league_I1", "league_D1", "league_F1",
]

# Elo設定。リーグ（Div）ごとに独立したレーティングプールを持つ。
ELO_INITIAL = 1500.0
ELO_K = 20.0
ELO_HOME_ADVANTAGE = 60.0
LEAGUE_DUMMY_DIVS = ["SP1", "I1", "D1", "F1"]
DIV_BY_LEAGUE_ID = {
    "pl": "E0", "laliga": "SP1", "seriea": "I1",
    "bundesliga": "D1", "ligue1": "F1",
}


def _elo_delta(home_rating, away_rating, result, goal_diff):
    expected = 1.0 / (1.0 + 10 ** (-(home_rating + ELO_HOME_ADVANTAGE - away_rating) / 400.0))
    score = {"H": 1.0, "D": 0.5, "A": 0.0}[result]
    if goal_diff <= 1:
        multiplier = 1.0
    elif goal_diff == 2:
        multiplier = 1.5
    else:
        multiplier = (11 + goal_diff) / 8.0
    return ELO_K * multiplier * (score - expected)


def compute_elo_ratings(matches):
    """全試合を時系列に処理し、最終Eloレーティング {(Div, team): rating} を返す。

    同日の試合は全て試合前レーティングで計算してから一括反映する。
    """
    ratings = {}
    df = matches.sort_values(["Date", "HomeTeam", "AwayTeam"], kind="stable")
    for _, daily in df.groupby("Date", sort=True):
        pending = []
        for _, m in daily.iterrows():
            div = m.get("Div", "")
            home_key, away_key = (div, m.HomeTeam), (div, m.AwayTeam)
            delta = _elo_delta(
                ratings.get(home_key, ELO_INITIAL),
                ratings.get(away_key, ELO_INITIAL),
                m.FTR,
                abs(int(m.FTHG) - int(m.FTAG)),
            )
            pending.append((home_key, delta))
            pending.append((away_key, -delta))
        for key, delta in pending:
            ratings[key] = ratings.get(key, ELO_INITIAL) + delta
    return ratings


def elo_diff_for(ratings, div, home_team, away_team):
    """ホームアドバンテージ込みのElo差。未知チームは初期値扱い。"""
    home = ratings.get((div, home_team), ELO_INITIAL)
    away = ratings.get((div, away_team), ELO_INITIAL)
    return home + ELO_HOME_ADVANTAGE - away


def build_prediction_features(
    home: dict,
    away: dict,
    *,
    elo_diff: float = ELO_HOME_ADVANTAGE,
    league_id: str | None = None,
    div: str | None = None,
) -> dict:
    """学習時と本番推論時で共通の特徴量名・計算式を使用する。"""
    resolved_div = div or DIV_BY_LEAGUE_ID.get(league_id or "", "")
    features = {
        "home_recent_points": home["points"],
        "away_recent_points": away["points"],
        "recent_points_diff": home["points"] - away["points"],
        "home_recent_gf": home["gf"],
        "away_recent_gf": away["gf"],
        "recent_gf_diff": home["gf"] - away["gf"],
        "home_recent_ga": home["ga"],
        "away_recent_ga": away["ga"],
        "recent_ga_diff": home["ga"] - away["ga"],
        "home_recent_shots": home["shots"],
        "away_recent_shots": away["shots"],
        "home_recent_sot": home["sot"],
        "away_recent_sot": away["sot"],
        "home_days_rest": home["days"],
        "away_days_rest": away["days"],
        "rest_days_diff": home["days"] - away["days"],
        "home_history_count": home["played"],
        "away_history_count": away["played"],
        "elo_diff": elo_diff,
    }
    for dummy_div in LEAGUE_DUMMY_DIVS:
        features[f"league_{dummy_div}"] = 1 if resolved_div == dummy_div else 0
    return features

def _points(result, side):
    if result=='D': return 1
    return 3 if (result=='H' and side=='home') or (result=='A' and side=='away') else 0

def build_features(matches, window=5):
    """各試合日の開始前までの情報だけを使用して特徴量を生成する。"""
    df = matches.sort_values(
        ["Date", "HomeTeam", "AwayTeam"], kind="stable"
    ).reset_index(drop=True).copy()
    history = {}
    ratings = {}
    rows = []

    # 過去CSVにはキックオフ時刻がないため、同日の全試合について
    # 特徴量を先に作成し、その後で結果を履歴へ一括反映する。
    for _, daily_matches in df.groupby("Date", sort=True):
        pending_history = []
        pending_elo = []

        for _, m in daily_matches.iterrows():
            h, a = m.HomeTeam, m.AwayTeam
            hh, ah = history.get(h, []), history.get(a, [])

            def agg(hist):
                recent = hist[-window:]
                if not recent:
                    return dict(
                        points=0, gf=0, ga=0, shots=0, sot=0,
                        days=14, played=0,
                    )
                def mean_available(key):
                    values = pd.to_numeric(
                        pd.Series([x[key] for x in recent]), errors="coerce"
                    )
                    return float(values.mean()) if values.notna().any() else np.nan

                return dict(
                    points=mean_available("points"),
                    gf=mean_available("gf"),
                    ga=mean_available("ga"),
                    shots=mean_available("shots"),
                    sot=mean_available("sot"),
                    days=max(1, (m.Date - recent[-1]["date"]).days),
                    played=len(recent),
                )

            H, A = agg(hh), agg(ah)
            row = {
                "Date": m.Date,
                "HomeTeam": h,
                "AwayTeam": a,
                "target": TARGET_MAP[m.FTR],
                "home_recent_points": H["points"],
                "away_recent_points": A["points"],
                "recent_points_diff": H["points"] - A["points"],
                "home_recent_gf": H["gf"],
                "away_recent_gf": A["gf"],
                "recent_gf_diff": H["gf"] - A["gf"],
                "home_recent_ga": H["ga"],
                "away_recent_ga": A["ga"],
                "recent_ga_diff": H["ga"] - A["ga"],
                "home_recent_shots": H["shots"],
                "away_recent_shots": A["shots"],
                "home_recent_sot": H["sot"],
                "away_recent_sot": A["sot"],
                "home_days_rest": H["days"],
                "away_days_rest": A["days"],
                "rest_days_diff": H["days"] - A["days"],
                "home_history_count": H["played"],
                "away_history_count": A["played"],
                "elo_diff": elo_diff_for(ratings, m.get("Div", ""), h, a),
            }
            for dummy_div in LEAGUE_DUMMY_DIVS:
                row[f"league_{dummy_div}"] = 1 if m.get("Div", "") == dummy_div else 0
            for c in ["B365H", "B365D", "B365A"]:
                row[c] = pd.to_numeric(m.get(c, np.nan), errors="coerce")
            rows.append(row)

            hs = pd.to_numeric(m.get("HS", np.nan), errors="coerce")
            ass = pd.to_numeric(m.get("AS", np.nan), errors="coerce")
            hst = pd.to_numeric(m.get("HST", np.nan), errors="coerce")
            ast = pd.to_numeric(m.get("AST", np.nan), errors="coerce")

            pending_history.extend([
                (
                    h,
                    {
                        "date": m.Date,
                        "points": _points(m.FTR, "home"),
                        "gf": m.FTHG,
                        "ga": m.FTAG,
                        "shots": hs,
                        "sot": hst,
                    },
                ),
                (
                    a,
                    {
                        "date": m.Date,
                        "points": _points(m.FTR, "away"),
                        "gf": m.FTAG,
                        "ga": m.FTHG,
                        "shots": ass,
                        "sot": ast,
                    },
                ),
            ])
            div = m.get("Div", "")
            delta = _elo_delta(
                ratings.get((div, h), ELO_INITIAL),
                ratings.get((div, a), ELO_INITIAL),
                m.FTR,
                abs(int(m.FTHG) - int(m.FTAG)),
            )
            pending_elo.append(((div, h), delta))
            pending_elo.append(((div, a), -delta))

        for team, result in pending_history:
            history.setdefault(team, []).append(result)
        for key, delta in pending_elo:
            ratings[key] = ratings.get(key, ELO_INITIAL) + delta

    out = pd.DataFrame(rows)
    out = out[
        (out.home_history_count >= window)
        & (out.away_history_count >= window)
    ].reset_index(drop=True)
    return out

def feature_columns(df):
    excluded={'Date','HomeTeam','AwayTeam','target'}
    return [c for c in df.columns if c not in excluded]
