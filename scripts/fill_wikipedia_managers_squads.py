"""Wikidata/Wikipediaで監督とスカッドの欠落を補完する。

football-data.org無料枠は一部リーグでcoach/squadが空のため、
監督はWikidataのhead coach (P286)、スカッドは英語版Wikipediaの
Current squad節（クラブ公式発表に基づく編集）を暫定ソースとして使う。
既存の確認済みデータは上書きしない。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
USER_AGENT = "euro-football-predictor/1.0 (personal project; github.com/Shota1212-t/euro-football-predictor)"

LEAGUE_QIDS = ["Q9448", "Q324867", "Q15804", "Q82595", "Q13394"]  # PL, LaLiga, SerieA, Bundesliga, Ligue1

# football-data名 -> Wikidataラベルの表記ゆれ
CLUB_ALIASES = {
    "rayo vallecano madrid": "rayo vallecano",
    "real racing santander": "racing santander",
    "ca osasuna": "atletico osasuna",
    "deportivo la coruna": "deportivo a coruna",
    "real sociedad futbol": "real sociedad",
    "hull city": "hull city a",
    "sunderland": "sunderland a",
    "racing lens": "r lens",
    "internazionale milano": "inter milan",
    "real madrid": "real madrid futbol",
    "bayern munchen": "bayern munich",
    "sv 07 elversberg": "sv elversberg",
    "paris": "paris fc",
}

POSITION_LABELS = {"GK": "Goalkeeper", "DF": "Defender", "MF": "Midfielder", "FW": "Forward"}

DROP_TOKENS = {
    "fc", "afc", "cf", "ac", "as", "ss", "ssc", "us", "rc", "rcd", "club",
    "calcio", "de", "the", "f", "c",
}


def normalize(name: str) -> str:
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text.lower())
    return " ".join(text.split())


def strip_club_tokens(name: str) -> str:
    tokens = [
        token for token in normalize(name).split()
        if token not in DROP_TOKENS and not re.fullmatch(r"(18|19|20)\d{2}", token)
    ]
    return " ".join(tokens)


def fetch_json(url: str, params: dict) -> dict:
    full = url + "?" + urllib.parse.urlencode(params)
    for attempt in range(5):
        request = urllib.request.Request(full, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503) or attempt == 4:
                raise
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("unreachable")


def fetch_coaches() -> list[dict]:
    leagues = " ".join(f"wd:{qid}" for qid in LEAGUE_QIDS)
    query = f"""
    SELECT ?clubLabel ?coachLabel ?article WHERE {{
      VALUES ?league {{ {leagues} }}
      ?club wdt:P118 ?league ; wdt:P286 ?coach .
      OPTIONAL {{ ?article schema:about ?club ; schema:isPartOf <https://en.wikipedia.org/> }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }}
    }}"""
    data = fetch_json(
        "https://query.wikidata.org/sparql", {"query": query, "format": "json"}
    )
    rows = []
    for binding in data["results"]["bindings"]:
        club = binding["clubLabel"]["value"]
        if "season" in club or "current squad" in club:
            continue
        article = binding.get("article", {}).get("value", "")
        title = urllib.parse.unquote(article.rsplit("/wiki/", 1)[-1]).replace("_", " ") if "/wiki/" in article else None
        rows.append({
            "club": club,
            "coach": binding["coachLabel"]["value"],
            "article_title": title,
        })
    return rows


def match_clubs(teams: dict, coaches: list[dict]) -> dict[str, dict]:
    """team_id -> coach row。完全一致、次にトークン除去一致（曖昧なら不採用）。"""
    by_exact: dict[str, list[dict]] = {}
    by_stripped: dict[str, list[dict]] = {}
    for row in coaches:
        by_exact.setdefault(normalize(row["club"]), []).append(row)
        by_stripped.setdefault(strip_club_tokens(row["club"]), []).append(row)

    matched: dict[str, dict] = {}
    for team in teams.values():
        candidates = by_exact.get(normalize(team["name"]), [])
        if len(candidates) != 1:
            key = strip_club_tokens(team["name"])
            key = CLUB_ALIASES.get(key, key)
            candidates = by_stripped.get(key, [])
        if len(candidates) == 1:
            matched[team["id"]] = candidates[0]
    return matched


def fetch_wikitext(titles: list[str]) -> dict[str, str]:
    pages: dict[str, str] = {}
    for start in range(0, len(titles), 20):
        batch = titles[start:start + 20]
        data = fetch_json("https://en.wikipedia.org/w/api.php", {
            "action": "query", "prop": "revisions", "rvprop": "content",
            "rvslots": "main", "titles": "|".join(batch),
            "format": "json", "formatversion": 2, "redirects": 1,
        })
        for page in data.get("query", {}).get("pages", []):
            revisions = page.get("revisions") or []
            if revisions:
                pages[page["title"]] = revisions[0]["slots"]["main"]["content"]
        time.sleep(0.5)
    return pages


FS_PLAYER = re.compile(r"\{\{\s*Fs player\s*\|([^}]*)\}\}", re.IGNORECASE)


def parse_squad(wikitext: str) -> list[dict]:
    """Current squad節のFs playerテンプレートを抽出する。"""
    lower = wikitext.lower()
    start = lower.find("current squad")
    section = wikitext[start:] if start >= 0 else wikitext
    # 次の見出し（同レベル以上）で切る。out on loan等は含めない
    heading = re.search(r"\n={2,3}[^=\n]*(?:out on loan|reserve|youth|former)[^=\n]*={2,3}", section, re.IGNORECASE)
    if heading:
        section = section[:heading.start()]
    players = []
    for match in FS_PLAYER.finditer(section):
        fields = {}
        for part in match.group(1).split("|"):
            if "=" in part:
                key, value = part.split("=", 1)
                fields[key.strip().lower()] = value.strip()
        name_match = re.search(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", fields.get("name", ""))
        if not name_match:
            continue
        name = (name_match.group(2) or name_match.group(1)).strip()
        number = fields.get("no", "")
        players.append({
            "name": name,
            "shirt_number": int(number) if number.isdigit() else None,
            "position": POSITION_LABELS.get(fields.get("pos", "").upper()),
            "nationality_code": fields.get("nat") or None,
        })
    return players


def parse_infobox_manager(wikitext: str) -> str | None:
    for line in wikitext.splitlines():
        match = re.match(r"\s*\|\s*manager\s*=\s*(.+)", line)
        if match:
            link = re.search(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", match.group(1))
            if link:
                return (link.group(2) or link.group(1)).strip()
    return None


def slugify(name: str) -> str:
    return normalize(name).replace(" ", "-")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    teams = json.loads((PROCESSED / "teams.json").read_text(encoding="utf-8"))
    managers = json.loads((PROCESSED / "managers.json").read_text(encoding="utf-8"))
    players = json.loads((PROCESSED / "players.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).isoformat()

    coaches = fetch_coaches()
    matched = match_clubs(teams, coaches)
    print(f"Wikidata監督マッチ: {len(matched)}/96クラブ")

    # Wikidataで空席のクラブはWikipedia infoboxのmanagerで補う
    vacant_titles = {
        team_id: row["article_title"]
        for team_id, row in matched.items()
        if row["coach"] == "position not filled" and row["article_title"]
    }
    if vacant_titles:
        texts = fetch_wikitext(sorted(set(vacant_titles.values())))
        for team_id, title in vacant_titles.items():
            manager = parse_infobox_manager(texts.get(title, ""))
            if manager:
                matched[team_id] = {**matched[team_id], "coach": manager}

    covered = {m["team_id"] for m in managers.values()}
    added_managers = 0
    for team_id, row in matched.items():
        if team_id in covered or row["coach"] == "position not filled":
            continue
        team = teams[team_id]
        manager_id = f"wiki-{slugify(row['coach'])}"
        if manager_id in managers:
            manager_id = f"{manager_id}-{team_id}"
        managers[manager_id] = {
            "id": manager_id,
            "football_data_coach_id": None,
            "thesportsdb_id": None,
            "name": row["coach"],
            "team_id": team_id,
            "league_id": team["league_id"],
            "nationality": None,
            "date_of_birth": None,
            "age": None,
            "appointed": None,
            "contract_until": None,
            "photo_url": None,
            "description_ja": None,
            "description_en": None,
            "matches": None,
            "wins": None,
            "draws": None,
            "losses": None,
            "avg_goals_for": None,
            "avg_goals_against": None,
            "recent_form": None,
            "role": "Manager",
            "data_source": "Wikidata",
            "statistics_available": False,
            "employment_verified": False,
            "employment_status": "provisional",
            "verification_source": "Wikidata",
            "verified_at": None,
            "last_checked_at": now,
            "verification_note": "football-data.org/TheSportsDBに監督情報がないため、Wikidataのhead coachを暫定利用",
        }
        team["manager_id"] = manager_id
        added_managers += 1
    print(f"監督追加: {added_managers}件（合計{len(managers)}件）")

    # スカッド: football-dataで確認済み選手がいるクラブは触らない
    verified_teams = {
        p["team_id"] for p in players.values() if p.get("roster_verified") is True
    }
    titles = {
        team_id: row["article_title"]
        for team_id, row in matched.items()
        if row["article_title"] and team_id not in verified_teams
    }
    wikitexts = fetch_wikitext(sorted(set(titles.values())))
    # 転載テンプレート（{{:X current squad}}等）の追加取得
    extra_titles = set()
    squads: dict[str, list[dict]] = {}
    for team_id, title in titles.items():
        text = wikitexts.get(title, "")
        squad = parse_squad(text)
        if not squad:
            for name in re.findall(r"\{\{:?([^}|]+)", text):
                if name.strip().lower().endswith(" squad"):
                    extra_titles.add("Template:" + name.strip())
        squads[team_id] = squad
    if extra_titles:
        extra = fetch_wikitext(sorted(extra_titles))
        for team_id, title in titles.items():
            if squads[team_id]:
                continue
            for name in re.findall(r"\{\{:?([^}|]+)", wikitexts.get(title, "")):
                template = "Template:" + name.strip()
                if template in extra:
                    squads[team_id] = parse_squad(extra[template]) or squads[team_id]

    by_team_name: dict[tuple[str, str], dict] = {}
    for player in players.values():
        by_team_name[(player["team_id"], normalize(player["name"]))] = player

    added_players = upgraded = 0
    squad_teams = 0
    for team_id, squad in squads.items():
        if len(squad) < 11:
            continue
        squad_teams += 1
        team = teams[team_id]
        for entry in squad:
            existing = by_team_name.get((team_id, normalize(entry["name"])))
            if existing is not None:
                if existing.get("roster_verified") is not True:
                    existing["roster_verified"] = True
                    existing["roster_verification_reason"] = "Wikipedia current squad"
                    if "Wikipedia" not in (existing.get("data_source") or ""):
                        existing["data_source"] = f"{existing.get('data_source')} + Wikipedia"
                    if entry["shirt_number"] is not None:
                        existing["shirt_number"] = entry["shirt_number"]
                    upgraded += 1
                continue
            player_id = f"wiki-{slugify(entry['name'])}"
            if player_id in players:
                continue
            players[player_id] = {
                "id": player_id,
                "thesportsdb_id": None,
                "name": entry["name"],
                "team_id": team_id,
                "league_id": team["league_id"],
                "position": entry["position"],
                "nationality": entry["nationality_code"],
                "date_of_birth": None,
                "age": None,
                "shirt_number": entry["shirt_number"],
                "photo_url": None,
                "cutout_url": None,
                "height": None,
                "weight": None,
                "status": "Active",
                "description_ja": None,
                "description_en": None,
                "data_source": "Wikipedia",
                "statistics_available": False,
                "appearances": 0,
                "goals": 0,
                "assists": 0,
                "yellow_cards": 0,
                "red_cards": 0,
                "league_rank": None,
                "team_rank": None,
                "roster_verified": True,
                "roster_verification_reason": "Wikipedia current squad",
            }
            added_players += 1
    print(f"スカッド取得: {squad_teams}クラブ / 選手追加{added_players}件 / 確認済み化{upgraded}件")

    status = {
        "updated_at": now,
        "manager_matched_teams": len(matched),
        "managers_total": len(managers),
        "squad_filled_teams": squad_teams,
        "players_added": added_players,
        "players_upgraded": upgraded,
        "players_total": len(players),
        "source": "Wikidata head coach (P286) + en.wikipedia.org Current squad",
    }
    if args.dry_run:
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0

    (PROCESSED / "teams.json").write_text(json.dumps(teams, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (PROCESSED / "managers.json").write_text(json.dumps(managers, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (PROCESSED / "players.json").write_text(json.dumps(players, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (PROCESSED / "wikipedia_fill_status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("保存完了")
    return 0


if __name__ == "__main__":
    sys.exit(main())
