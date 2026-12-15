"""Props del Mapache: señales diarias con props de jugadores de la NBA.

Busca líneas de jugador (puntos y rebotes por defecto) en las casas de EE. UU. de The Odds API.
Convierte la línea y la cuota sin margen de cada casa en una media estimada del jugador, toma la
mediana de las demás casas como media justa y registra la línea/cuota que pague al menos
PROP_MIN_EDGE (1 % por defecto) más de lo justo, solo con cuotas entre 1.65 y 2.40.
Solo 1-2 señales al día. Al día siguiente liquida cada señal con el boxscore de ESPN.

Uso:  python props.py          -> liquida pendientes y busca señales nuevas
      python props.py early    -> solo partidos que empiezan antes de las 7 pm de Caracas (si no hay, no gasta)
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
ESPN = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba"   # site.api da "Access Denied" en algunas redes
ESPN_LOG = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{}/gamelog"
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
HOT_OUT = os.path.join(os.environ.get("OUT_DIR", "data/odds"), "hot.json")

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


# ---------------------------------------------------------------- forma del jugador (ESPN, gratis)
# Columnas del gamelog de ESPN -> estadística de cada mercado.
LOG_COL = {"player_points": "points", "player_rebounds": "totalRebounds", "player_assists": "assists",
           "player_threes": "threePointFieldGoalsMade-threePointFieldGoalsAttempted"}
_TEAMS, _ROSTER, _LOGS = {}, {}, {}


def espn_team_ids(commence):
    """{nickname: id de ESPN} de los equipos que juegan ese día (fecha de EE. UU.)."""
    day = (datetime.fromisoformat(commence.replace("Z", "+00:00")) - timedelta(hours=5)).strftime("%Y%m%d")
    if day not in _TEAMS:
        out = {}
        try:
            for ev in get(f"{ESPN}/scoreboard", {"dates": day}).get("events", []):
                for c in ev["competitions"][0]["competitors"]:
                    out[nickname(c["team"]["displayName"])] = c["team"]["id"]
        except Exception as e:
            print(f"ESPN scoreboard {day}: {e}")
        _TEAMS[day] = out
    return _TEAMS[day]


def espn_roster(team_id):
    """{nombre normalizado: (id de atleta, estado de lesión o None)}."""
    if team_id not in _ROSTER:
        out = {}
        try:
            for a in get(f"{ESPN}/teams/{team_id}/roster").get("athletes", []):
                inj = (a.get("injuries") or [{}])[0].get("status")
                out[norm(a.get("displayName"))] = (a["id"], inj)
        except Exception as e:
            print(f"ESPN roster {team_id}: {e}")
        _ROSTER[team_id] = out
    return _ROSTER[team_id]


def espn_gamelog(athlete_id):
    """Partidos de temporada regular, el más reciente primero: [{min, points, totalRebounds, ...}]."""
    if athlete_id not in _LOGS:
        games = []
        try:
            d = get(ESPN_LOG.format(athlete_id))
            names, dates = d.get("names", []), d.get("events", {})
            for st in d.get("seasonTypes", []):
                if "Regular Season" not in st.get("displayName", ""):
                    continue
                for cat in st.get("categories", []):
                    for g in cat.get("events", []):
                        row = {"date": dates.get(g["eventId"], {}).get("gameDate", "")}
                        for n, v in zip(names, g.get("stats", [])):
                            try:
                                row[n] = float(str(v).split("-")[0])
                            except ValueError:
                                pass
                        games.append(row)
                break  # solo la temporada regular más reciente
        except Exception as e:
            print(f"ESPN gamelog {athlete_id}: {e}")
        games.sort(key=lambda g: g["date"], reverse=True)
        _LOGS[athlete_id] = [g for g in games if g.get("minutes", 0) > 0]
    return _LOGS[athlete_id]


def player_logs(player, home, away, commence):
    ids = espn_team_ids(commence)
    for team in (home, away):
        tid = ids.get(nickname(team))
        if tid:
            hit = espn_roster(tid).get(norm(player))
            if hit:
                return espn_gamelog(hit[0]), hit[1]
    return [], None


def form(logs, market, line=None):
    """Forma reciente vs su temporada. z >= 1.5 caliente, z <= -1.5 frío."""
    col = LOG_COL.get(market)
    vals = [g[col] for g in logs if col in g]
    if col is None or len(vals) < 8:
        return None
    season = sum(vals) / len(vals)
    sd = max((sum((v - season) ** 2 for v in vals) / len(vals)) ** 0.5, 1.0)
    l5 = sum(vals[:5]) / 5
    mins = [g.get("minutes", 0) for g in logs]
    f = {"season": round(season, 1), "l5": round(l5, 1), "z": round((l5 - season) / (sd / 5 ** 0.5), 2),
         "min_l3": round(sum(mins[:3]) / 3, 1), "min_season": round(sum(mins) / len(mins), 1), "games": len(vals)}
    if line is not None:
        last10 = vals[:10]
        f["over10"] = sum(v > line for v in last10)
        f["under10"] = sum(v < line for v in last10)
        f["n10"] = len(last10)
    return f


def form_check(row, f):
    """(sirve, razones). La forma no decide el valor; solo descarta lo que la contradice y explica el pick."""
    over = row["side"] == "Over"
    word = LABEL.get(row["market"], "")
    hits = f["over10"] if over else f["under10"]
    if (over and f["z"] <= -1.5) or (not over and f["z"] >= 1.5):
        return False, []
    if hits <= 3:  # 3 o menos de 10 a favor: la forma va en contra
        return False, []
    reasons = [f"Cumplió {hits} de sus últimos {f['n10']}"]
    if (f["l5"] - row["line"]) * (1 if over else -1) > 0:
        reasons.append(f"Promedia {f['l5']:g} {word} en los últimos 5 (temporada {f['season']:g})")
    dmin = f["min_l3"] - f["min_season"]
    if abs(dmin) >= 3 and (dmin > 0) == over:
        reasons.append(f"Viene jugando {'más' if dmin > 0 else 'menos'} minutos ({f['min_l3']:g} vs {f['min_season']:g})")
    if over and f["z"] >= 1.5:
        reasons.append("Jugador caliente 🔥")
    if not over and f["z"] <= -1.5:
        reasons.append("Jugador frío 🧊")
    return True, reasons


def hot_list(events_data):
    """Jugadores calientes y fríos (puntos) de los partidos revisados, con su línea de hoy."""
    seen, rows = set(), []
    for ev in events_data:
        lines = {}
        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                if mk["key"] != "player_points":
                    continue
                for o in mk.get("outcomes", []):
                    if o.get("description") and o.get("point") is not None:
                        lines.setdefault(o["description"], []).append(float(o["point"]))
        for player, pts in lines.items():
            if norm(player) in seen:
                continue
            seen.add(norm(player))
            logs, inj = player_logs(player, ev["home_team"], ev["away_team"], ev["commence_time"])
            f = form(logs, "player_points")
            if not f or inj == "Out" or f["season"] < 8:
                continue
            line = sorted(pts)[len(pts) // 2]
            rows.append({"player": player, "home": ev["home_team"], "away": ev["away_team"],
                         "commence": ev["commence_time"], "line": line, **f})
    hot = sorted([r for r in rows if r["z"] >= 1.5], key=lambda r: -r["z"])[:5]
    cold = sorted([r for r in rows if r["z"] <= -1.5], key=lambda r: r["z"])[:3]
    return {"date": (NOW - timedelta(hours=5)).strftime("%Y-%m-%d"), "generated": iso(NOW), "hot": hot, "cold": cold}


def scan(log, early=False):
    cday = lambda t: (t - timedelta(hours=4)).strftime("%Y-%m-%d")   # día de Caracas
    today = [r for r in log["rows"] if r.get("issued")
             and cday(datetime.fromisoformat(r["issued"].replace("Z", "+00:00"))) == cday(NOW)]
    room = MAX_PICKS - len(today)
    if room <= 0:
        print("Ya hay señales de hoy; no se busca más.")
        return
    if early:  # revisión del mediodía: solo partidos que empiezan antes de las 7 pm de Caracas (23:00 UTC)
        until = NOW.replace(hour=23, minute=0, second=0, microsecond=0)
        if until <= NOW + timedelta(minutes=30):
            print("Ya no hay partidos tempranos por revisar.")
            return False
    else:
        until = NOW + timedelta(hours=30)
    events = get(f"{API}/sports/{SPORT}/events", {"apiKey": KEY, "commenceTimeFrom": iso(NOW + timedelta(minutes=30)),
                                                   "commenceTimeTo": iso(until)})  # /events no gasta créditos
    if early and not events:
        print("Hoy no hay partidos antes de las 7 pm (Caracas): no se gasta nada.")
        return False
    events = sorted(events, key=lambda e: e["commence_time"])[:MAX_EVENTS]
    print(f"Partidos a revisar: {len(events)}")
    seen = {r["eid"] for r in log["rows"]}
    used_players = {(r["eid"].split("|")[0], norm(r["player"])) for r in log["rows"]}  # 1 por jugador y partido
    cands, events_data = [], []
    for ev in events:
        try:
            data = get(f"{API}/sports/{SPORT}/events/{ev['id']}/odds",
                       {"apiKey": KEY, "regions": REGIONS, "markets": MARKETS, "oddsFormat": "decimal"}, odds=True)
        except Exception as e:  # un partido sin props no debe tumbar la corrida
            print(f"  {ev['away_team']} @ {ev['home_team']}: sin datos ({e})")
            continue
        data.setdefault("home_team", ev["home_team"]); data.setdefault("away_team", ev["away_team"])
        data.setdefault("commence_time", ev["commence_time"])
        events_data.append(data)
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
        logs, inj = player_logs(row["player"], row["home"], row["away"], row["commence"])
        if inj == "Out":
            continue
        f = form(logs, row["market"], row["line"])
        if not f and logs:
            print(f"  pocos partidos en ESPN: {row['selection']} (se descarta)")
            continue
        if not f:  # ESPN no respondió o no encontró al jugador: sale igual, sin razones de forma
            print(f"  sin datos de ESPN para {row['player']}: se publica sin filtro de forma")
            ok, reasons = True, []
        else:
            ok, reasons = form_check(row, f)
        if not ok:
            print(f"  la forma lo contradice: {row['selection']} (L10 {f['over10']}/{f['n10']} over, z {f['z']})")
            continue
        row["reasons"] = reasons
        if f:
            row["form"] = f
        log["rows"].append(row)
        used_players.add((row["eid"].split("|")[0], norm(row["player"])))
        added += 1
        print(f"SEÑAL: {row['selection']} @ {row['odds']} ({row['book']}), valor +{edge*100:.1f}")
    print(f"Señales nuevas: {added}. Créditos restantes: {LEFT['remaining']}")
    try:
        hot = hot_list(events_data)
        with open(HOT_OUT, "w", encoding="utf-8") as fh:
            json.dump(hot, fh, ensure_ascii=False, indent=1)
        print(f"Calientes: {[h['player'] for h in hot['hot']]} | Fríos: {[c['player'] for c in hot['cold']]}")
    except Exception as e:
        print(f"No se pudo armar la lista de calientes: {e}")
    return True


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
    pass


def plan(log):
    """Qué toca hacer en esta corrida (el flujo corre cada hora porque GitHub retrasa o salta
    las tareas programadas; aquí se decide para no gastar créditos dos veces)."""
    day = (NOW - timedelta(hours=4)).strftime("%Y-%m-%d")   # día de Caracas
    done = log.setdefault("scans", {}).setdefault(day, {})
    for k in list(log["scans"]):                            # solo guarda la última semana
        if k < (NOW - timedelta(days=7)).strftime("%Y-%m-%d"):
            del log["scans"][k]
    h = NOW.hour + NOW.minute / 60
    skip = {int(x) for x in (os.environ.get("PROP_SKIP_DAYS") or "").split(",") if x.strip().isdigit()}
    if (NOW - timedelta(hours=4)).weekday() in skip:        # 0 = lunes (variable PROP_SKIP_DAYS)
        return None, done
    if "evening" not in done and (h >= 21.5 or h < 3):      # desde las 5:30 pm de Caracas
        return "evening", done
    if "early" not in done and 15.5 <= h < 21.5:            # 11:30 am a 5:30 pm de Caracas
        return "early", done
    return None, done


def main():
    log = load()
    before = json.dumps([log.get("rows"), log.get("scans")], sort_keys=True)
    settle(log)
    mode = (sys.argv[1:] or ["auto"])[0]
    if mode != "settle":
        if not KEY:
            sys.exit("Falta ODDS_API_KEY")
        if mode == "auto":
            mode, done = plan(log)
            if mode:
                spent = scan(log, early=(mode == "early"))
                if mode == "evening" or spent:  # la temprana solo cuenta si había partidos (si no, no gastó)
                    done[mode] = iso(NOW)
            else:
                print("Nada que buscar en esta hora (ya se buscó hoy o no es la ventana).")
        else:
            scan(log, early=(mode == "early"))
    if json.dumps([log.get("rows"), log.get("scans")], sort_keys=True) != before:
        save(log)
    else:
        print("Sin cambios: no se guarda nada.")


if __name__ == "__main__":
    main()
