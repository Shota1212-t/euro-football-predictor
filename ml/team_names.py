"""football-data.orgのチーム名を履歴CSVのチーム名へ対応付ける。"""
from __future__ import annotations

import re
import unicodedata


# football-data.org name -> fixed historical CSV team name
TEAM_ALIASES = {
    "afc bournemouth": "Bournemouth",
    "arsenal fc": "Arsenal",
    "aston villa fc": "Aston Villa",
    "brighton hove albion fc": "Brighton",
    "brentford fc": "Brentford",
    "burnley fc": "Burnley",
    "chelsea fc": "Chelsea",
    "crystal palace fc": "Crystal Palace",
    "everton fc": "Everton",
    "fulham fc": "Fulham",
    "ipswich town fc": "Ipswich",
    "leeds united fc": "Leeds",
    "liverpool fc": "Liverpool",
    "manchester city fc": "Man City",
    "manchester united fc": "Man United",
    "newcastle united fc": "Newcastle",
    "nottingham forest fc": "Nott'm Forest",
    "sunderland afc": "Sunderland",
    "tottenham hotspur fc": "Tottenham",
    "west ham united fc": "West Ham",
    "wolverhampton wanderers fc": "Wolves",
    "deportivo alaves": "Alaves",
    "athletic club": "Ath Bilbao",
    "club atletico de madrid": "Ath Madrid",
    "real betis balompie": "Betis",
    "rc celta de vigo": "Celta",
    "rcd espanyol de barcelona": "Espanol",
    "getafe cf": "Getafe",
    "girona fc": "Girona",
    "levante ud": "Levante",
    "ca osasuna": "Osasuna",
    "rayo vallecano de madrid": "Vallecano",
    "real madrid cf": "Real Madrid",
    "real sociedad de futbol": "Sociedad",
    "sevilla fc": "Sevilla",
    "valencia cf": "Valencia",
    "villarreal cf": "Villarreal",
    "ac milan": "Milan",
    "fc internazionale milano": "Inter",
    "internazionale": "Inter",
    "as roma": "Roma",
    "ss lazio": "Lazio",
    "ssc napoli": "Napoli",
    "atalanta bc": "Atalanta",
    "acf fiorentina": "Fiorentina",
    "bologna fc 1909": "Bologna",
    "juventus fc": "Juventus",
    "torino fc": "Torino",
    "udinese calcio": "Udinese",
    "hellas verona fc": "Verona",
    "us lecce": "Lecce",
    "us sassuolo calcio": "Sassuolo",
    "fc bayern munchen": "Bayern Munich",
    "borussia dortmund": "Dortmund",
    "bayer 04 leverkusen": "Leverkusen",
    "eintracht frankfurt": "Ein Frankfurt",
    "borussia monchengladbach": "M'gladbach",
    "1 fsv mainz 05": "Mainz",
    "rb leipzig": "RB Leipzig",
    "sc freiburg": "Freiburg",
    "tsg 1899 hoffenheim": "Hoffenheim",
    "vfb stuttgart": "Stuttgart",
    "vfl wolfsburg": "Wolfsburg",
    "sv werder bremen": "Werder Bremen",
    "1 fc union berlin": "Union Berlin",
    "paris saint germain fc": "Paris SG",
    "olympique de marseille": "Marseille",
    "olympique lyonnais": "Lyon",
    "as monaco fc": "Monaco",
    "losc lille": "Lille",
    "ogc nice": "Nice",
    "stade rennais fc 1901": "Rennes",
    "rc strasbourg alsace": "Strasbourg",
    "toulouse fc": "Toulouse",
    "fc nantes": "Nantes",
    "rc lens": "Lens",
    "fc lorient": "Lorient",
    "stade brestois 29": "Brest",
    "angers sco": "Angers",
}

# Additional aliases verified against the current API fixture names.
TEAM_ALIASES.update({
    "brighton and hove albion fc": "Brighton",
    "genoa cfc": "Genoa",
    "como 1907": "Como",
    "ac monza": "Monza",
    "parma calcio 1913": "Parma",
    "cagliari calcio": "Cagliari",
    "fc internazionale milano": "Inter",
    "ssc napoli": "Napoli",
    "1 fc koln": "FC Koln",
    "racing club de lens": "Lens",
    "aj auxerre": "Auxerre",
    "lille osc": "Lille",
    "le havre ac": "Le Havre",
    "fc barcelona": "Barcelona",
    "paris fc": "Paris FC",
    "mainz 05": "Mainz",
})


SECOND_DIVISION_ALIASES = {
    "real racing club de santander": "Santander",
    "rc deportivo la coruna": "La Coruna",
    "malaga cf": "Malaga",
    "coventry city fc": "Coventry",
    "hull city afc": "Hull",
    "le mans fc": "Le Mans",
    "es troyes ac": "Troyes",
    "sc paderborn 07": "Paderborn",
    "sv 07 elversberg": "Elversberg",
    "hamburger sv": "Hamburg",
    "fc schalke 04": "Schalke 04",
}


def normalize_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def slugify(value: str) -> str:
    return normalize_name(value).replace(" ", "-") or "unknown"


def csv_team_name(api_name: str, known_teams: set[str]) -> str | None:
    key = normalize_name(api_name)
    alias = TEAM_ALIASES.get(key)
    if alias in known_teams:
        return alias

    normalized_known = {normalize_name(name): name for name in known_teams}
    if key in normalized_known:
        return normalized_known[key]

    # Remove generic club prefixes/suffixes and founding years, then retry.
    removable = {
        "fc", "afc", "cf", "ac", "as", "ss", "ssc", "us", "rc", "rcd",
        "club", "calcio", "football", "futbol", "de", "the",
    }
    tokens = [
        token for token in key.split()
        if token not in removable and not re.fullmatch(r"(?:18|19|20)\d{2}", token)
    ]
    stripped = " ".join(tokens)
    if stripped in normalized_known:
        return normalized_known[stripped]

    # Conservative containment match: use only a unique match.
    candidates = [
        original for normalized, original in normalized_known.items()
        if len(stripped) >= 5 and (stripped in normalized or normalized in stripped)
    ]
    return candidates[0] if len(candidates) == 1 else None



def second_division_team_name(api_name: str, known_teams: set[str]) -> str | None:
    key = normalize_name(api_name)
    alias = SECOND_DIVISION_ALIASES.get(key)
    if alias in known_teams:
        return alias

    normalized_known = {normalize_name(name): name for name in known_teams}
    if key in normalized_known:
        return normalized_known[key]

    removable = {
        "fc", "afc", "cf", "ac", "as", "ss", "ssc", "us", "rc", "rcd",
        "club", "calcio", "football", "futbol", "de", "the",
    }
    tokens = [
        token for token in key.split()
        if token not in removable and not re.fullmatch(r"(?:18|19|20)\d{2}", token)
    ]
    stripped = " ".join(tokens)
    if stripped in normalized_known:
        return normalized_known[stripped]
    return None


