"""Props del Mapache: señales diarias con props de jugadores de la NBA.

Busca líneas de jugador (puntos y rebotes por defecto) en las casas de EE. UU. de The Odds API.
Convierte la línea y la cuota sin margen de cada casa en una media estimada del jugador, toma la
mediana de las demás casas como media justa y registra la línea/cuota que pague al menos
PROP_MIN_EDGE (1 % por defecto) más de lo justo, solo con cuotas entre 1.65 y 2.40.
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
from statistics import NormalDist

API = "https://api.the-odds-api.com/v4"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
SPORT = "basketball_nba"
KEY = os.environ.get("ODDS_API_KEY", "")
MARKETS = os.environ.get("PROP_MARKETS") or "player_points,player_rebounds"
REGIONS = os.environ.get("PROP_REGIONS", "us")
MAX_EVENTS = int(os.environ.get("PROP_MAX_EVENTS") or "4")      # partidos revisados por día (1 crédito c/u por mercado)
MAX_PICKS = int(os.environ.get("PROP_MAX_PICKS", "2"))        # señales por día como máximo
MIN_BOOKS = int(os.environ.get("PROP_MIN_BOOKS", "4"))        # casas mínimas que cotizan al jugador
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
ODDS_MIN = float(os.environ.get("PROP_ODDS_MIN", "1.65"))   # nada de batacazos: solo cuotas cercanas a pareja
ODDS_MAX = float(os.environ.get("PROP_ODDS_MAX", "2.40"))
# Dispersión típica de cada estadística en un partido: sd ≈ K * raíz(línea).
SD_K = {"player_points": 1.3, "player_rebounds": 1.1, "player_assists": 1.1, "player_threes": 0.9}
N01 = NormalDist()


def find_value(event):
    """Candidatos (edge, row) de un partido.

    Receta: las casas no siempre ponen la misma línea (23.5 en una, 25.5 en otra) y ahí está
    casi todo el valor de los props. Para comparar líneas distintas, cada casa se convierte en
    una estimación de la media del jugador (línea + sd * z de su probabilidad sin margen). La
    media justa es la mediana de las OTRAS casas, y con ella se calcula la probabilidad de cada
    línea/cuota que ofrece esta casa.
    """
    quotes = {}  # (market, player) -> {book: (point, over, under)}
    for bk in event.get("bookmakers", []):
        for mk in bk.get("markets", []):
            sides = {}
            for o in mk.get("outcomes", []):
                if o.get("name") in ("Over", "Under") and o.get("point") is not None and o.get("description"):
                    sides.setdefault((o["description"], float(o["point"])), {})[o["name"]] = float(o["price"])
            for (player, point), v in sides.items():
                if v.get("Over", 0) <= 1 or v.get("Under", 0) <= 1:
                    continue
                fair = (1 / v["Over"]) / (1 / v["Over"] + 1 / v["Under"])
                cur = quotes.setdefault((mk["key"], player), {}).get(bk["title"])
                # si la casa tiene líneas alternativas, se queda con la principal (la más pareja)
                if cur is None or abs(fair - 0.5) < abs(cur[3] - 0.5):
                    quotes[(mk["key"], player)][bk["title"]] = (point, v["Over"], v["Under"], fair)
    out = []
    for (market, player), books in quotes.items():
        if len(books) < MIN_BOOKS:
            continue
        pts = sorted(q[0] for q in books.values())
        ref = pts[len(pts) // 2]
        sd = SD_K.get(market, 1.2) * max(ref, 1.0) ** 0.5
        mus = {b: q[0] + sd * N01.inv_cdf(min(max(q[3], 0.02), 0.98)) for b, q in books.items()}
        for book, (point, over, under, _) in books.items():
            if abs(point - ref) > 3:  # línea muy distinta: casi siempre una línea vieja
                continue
            others = sorted(m for b, m in mus.items() if b != book)
            mu = others[len(others) // 2] if len(others) % 2 else (others[len(others) // 2 - 1] + others[len(others) // 2]) / 2
            p_over = 1 - N01.cdf((point - mu) / sd)
            for side, price, fair in (("Over", over, p_over), ("Under", under, 1 - p_over)):
                edge = fair - 1 / price
                NEAR.append((edge, f"{player} {side} {point:g} @ {price} ({book}; media justa {mu:.1f}, {len(books)} casas)"))
                if not (ODDS_MIN <= price <= ODDS_MAX and MIN_EDGE <= edge <= MAX_EDGE):
                    continue
                word = "Más" if side == "Over" else "Menos"
                out.append((edge, {
                    "eid": f"{event['id']}|{market}|{norm(player)}|{point}|{side}",
                    "key": SPORT, "league": "NBA", "home": event["home_team"], "away": event["away_team"],
                    "market": market, "player": player, "line": point, "side": side,
                    "selection": f"{player}: {word} de {point:g} {LABEL.get(market, market)}",
                    "book": book, "odds": round(price, 3), "fair_p": round(fair, 5), "edge": round(edge, 5),
                    "books": len(books), "fair_mean": round(mu, 1), "commence": event["commence_time"],
                    "issued": iso(NOW), "result": None, "actual": None}))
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
    used_players = {(r["eid"].split("|")[0], norm(r["player"])) for r in log["rows"]}  # 1 por jugador y partido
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
        if row["eid"] in seen or (row["eid"].split("|")[0], norm(row["player"])) in used_players:
            continue
        log["rows"].append(row)
        used_players.add((row["eid"].split("|")[0], norm(row["player"])))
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
