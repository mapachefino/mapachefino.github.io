"""Props del Mapache: señales diarias con props de jugadores de la NBA.

Busca líneas de jugador (puntos por defecto) en las casas de EE. UU. de The Odds API,
calcula la probabilidad justa como el consenso sin margen de todas las casas que dan la
misma línea, y registra como señal la mejor cuota que pague al menos PROP_MIN_EDGE (1 % por defecto) por encima.
Solo 1-2 señales al día. Al día siguiente liquida cada señal con el boxscore de ESPN.

Uso:  python props.py          -> liquida pendientes y busca señales nuevas
      python props.py settle   -> solo liquida (no gasta créditos)
"""
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.the-odds-api.com/v4"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
SPORT = "basketball_nba"
KEY = os.environ.get("ODDS_API_KEY", "")
MARKETS = os.environ.get("PROP_MARKETS", "player_points")
REGIONS = os.environ.get("PROP_REGIONS", "us")
MAX_EVENTS = int(os.environ.get("PROP_MAX_EVENTS", "6"))      # partidos revisados por día (1 crédito c/u por mercado)
MAX_PICKS = int(os.environ.get("PROP_MAX_PICKS", "2"))        # señales por día como máximo
MIN_BOOKS = int(os.environ.get("PROP_MIN_BOOKS", "4"))        # casas mínimas con la misma línea
# Umbral propio de los props (independiente del de partidos). Variable de repo PROP_MIN_EDGE para cambiarlo.
MIN_EDGE = float(os.environ.get("PROP_MIN_EDGE") or "0.01")
MAX_EDGE = float(os.environ.get("PROP_MAX_EDGE", "0.12"))     # más que esto suele ser una línea vieja o un error
OUT = os.path.join(os.environ.get("OUT_DIR", "data/odds"), "props_log.json")

LABEL = {"player_points": "puntos", "player_rebounds": "rebotes", "player_assists": "asistencias",
         "player_threes": "triples"}
STAT = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST", "player_threes": "3PT"}
NOW = datetime.now(timezone.utc)
LEFT = {"remaining": None}


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def get(url, params=None, odds=False):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "mapache-fino/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        if odds:
            LEFT["remaining"] = r.headers.get("x-requests-remaining", LEFT["remaining"])
        return json.loads(r.read().decode("utf-8"))


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv)\b", "", s)
    return re.sub(r"[^a-z]", "", s)


def nickname(team):
    return norm((team or "").split()[-1])


def load():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"generated": None, "rows": []}


def save(log):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    log["generated"] = iso(NOW)
    log["remaining"] = LEFT["remaining"]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- señales
NEAR = []  # mejores bordes vistos aunque no lleguen al umbral (diagnóstico)


def find_value(event):
    """Devuelve candidatos (edge, row) de un partido con sus props."""
    lines = {}  # (market, player, point) -> {book: {"Over": p, "Under": p}}
    for bk in event.get("bookmakers", []):
        for mk in bk.get("markets", []):
            for o in mk.get("outcomes", []):
                if o.get("name") not in ("Over", "Under") or o.get("point") is None:
                    continue
                k = (mk["key"], o.get("description", ""), float(o["point"]))
                lines.setdefault(k, {}).setdefault(bk["title"], {})[o["name"]] = float(o["price"])
    out = []
    for (market, player, point), books in lines.items():
        pairs = {b: v for b, v in books.items() if v.get("Over", 0) > 1 and v.get("Under", 0) > 1}
        if len(pairs) < MIN_BOOKS or not player:
            continue
        fair_over = sum((1 / v["Over"]) / (1 / v["Over"] + 1 / v["Under"]) for v in pairs.values()) / len(pairs)
        for side, fair in (("Over", fair_over), ("Under", 1 - fair_over)):
            book, best = max(((b, v[side]) for b, v in pairs.items()), key=lambda x: x[1])
            edge = fair - 1 / best
            NEAR.append((edge, f"{player} {side} {point:g} @ {best} ({book}, {len(pairs)} casas)"))
            if MIN_EDGE <= edge <= MAX_EDGE:
                word = "Más" if side == "Over" else "Menos"
                out.append((edge, {
                    "eid": f"{event['id']}|{market}|{norm(player)}|{point}|{side}",
                    "key": SPORT, "league": "NBA", "home": event["home_team"], "away": event["away_team"],
                    "market": market, "player": player, "line": point, "side": side,
                    "selection": f"{player}: {word} de {point:g} {LABEL.get(market, market)}",
                    "book": book, "odds": round(best, 3), "fair_p": round(fair, 5), "edge": round(edge, 5),
                    "books": len(pairs), "commence": event["commence_time"], "issued": iso(NOW),
                    "result": None, "actual": None}))
    return out


def scan(log):
    today = [r for r in log["rows"] if r.get("issued") and datetime.fromisoformat(r["issued"].replace("Z", "+00:00")) > NOW - timedelta(hours=20)]
    room = MAX_PICKS - len(today)
    if room <= 0:
        print("Ya hay señales de hoy; no se busca más.")
        return
    events = get(f"{API}/sports/{SPORT}/events", {"apiKey": KEY, "commenceTimeFrom": iso(NOW + timedelta(minutes=30)),
                                                   "commenceTimeTo": iso(NOW + timedelta(hours=30))})
    events = sorted(events, key=lambda e: e["commence_time"])[:MAX_EVENTS]
    print(f"Partidos a revisar: {len(events)}")
    seen = {r["eid"] for r in log["rows"]}
    used_players = {(r["home"], norm(r["player"])) for r in log["rows"]}
    cands = []
    for ev in events:
        try:
            data = get(f"{API}/sports/{SPORT}/events/{ev['id']}/odds",
                       {"apiKey": KEY, "regions": REGIONS, "markets": MARKETS, "oddsFormat": "decimal"}, odds=True)
        except Exception as e:  # un partido sin props no debe tumbar la corrida
            print(f"  {ev['away_team']} @ {ev['home_team']}: sin datos ({e})")
            continue
        found = find_value(data)
        nb = len(data.get("bookmakers", []))
        print(f"  {ev['away_team']} @ {ev['home_team']}: {nb} casas, {len(found)} líneas con valor")
        cands += found
    cands.sort(key=lambda x: -x[0])
    for e, txt in sorted(NEAR, key=lambda x: -x[0])[:5]:
        print(f"    más cerca: {txt} -> {e*100:+.2f} %")
    added = 0
    for edge, row in cands:
        if added >= room:
            break
        if row["eid"] in seen or (row["home"], norm(row["player"])) in used_players:
            continue
        log["rows"].append(row)
        used_players.add((row["home"], norm(row["player"])))
        added += 1
        print(f"SEÑAL: {row['selection']} @ {row['odds']} ({row['book']}), valor +{edge*100:.1f}")
    print(f"Señales nuevas: {added}. Créditos restantes: {LEFT['remaining']}")


# ---------------------------------------------------------------- liquidación (ESPN)
def stat_value(labels, stats, market):
    lab = STAT.get(market)
    if lab not in labels:
        return None
    raw = stats[labels.index(lab)]
    if lab == "3PT":
        raw = raw.split("-")[0]
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def settle(log):
    pend = [r for r in log["rows"] if r.get("result") is None
            and datetime.fromisoformat(r["commence"].replace("Z", "+00:00")) < NOW - timedelta(hours=4)]
    boards = {}
    for r in pend:
        start = datetime.fromisoformat(r["commence"].replace("Z", "+00:00")) - timedelta(hours=5)  # fecha de EE. UU.
        day = start.strftime("%Y%m%d")
        try:
            sb = boards.get(day) or get(f"{ESPN}/scoreboard", {"dates": day})
        except Exception as e:
            print(f"ESPN no respondió para {day}: {e}")
            continue
        boards[day] = sb
        game = None
        for ev in sb.get("events", []):
            comp = ev["competitions"][0]
            names = {nickname(c["team"]["displayName"]): c["homeAway"] for c in comp["competitors"]}
            if names.get(nickname(r["home"])) == "home" and names.get(nickname(r["away"])) == "away":
                game = ev
                break
        if not game or not game["status"]["type"].get("completed"):
            continue
        summ = get(f"{ESPN}/summary", {"event": game["id"]})
        actual, played = None, False
        for team in summ.get("boxscore", {}).get("players", []):
            for block in team.get("statistics", []):
                labels = block.get("labels") or block.get("names") or []
                for a in block.get("athletes", []):
                    if norm(a["athlete"].get("displayName")) == norm(r["player"]):
                        played = bool(a.get("stats"))
                        if played:
                            actual = stat_value(labels, a["stats"], r["market"])
        if not played:
            r["result"] = "V"   # las casas anulan el prop si el jugador no juega
        elif actual is not None:
            r["actual"] = actual
            r["result"] = "V" if actual == r["line"] else ("W" if (actual > r["line"]) == (r["side"] == "Over") else "L")
        if r["result"]:
            print(f"Liquidado: {r['selection']} -> {r['result']} (real: {actual})")
    log["settled_at"] = iso(NOW)


def main():
    log = load()
    settle(log)
    if (sys.argv[1:] or ["all"])[0] != "settle":
        if not KEY:
            sys.exit("Falta ODDS_API_KEY")
        scan(log)
    save(log)


if __name__ == "__main__":
    main()
