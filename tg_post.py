"""Publica en el canal de Telegram las señales nuevas del Mapache y, después, su resultado.

Lee data/odds/signals_log.json (partidos) y data/odds/props_log.json (props).
- Señal nueva: se publica solo si el partido todavía no empezó.
- Resultado: cuando la señal se liquida, se responde al mensaje original con ✅ / ❌ / ↩️.
Lo ya publicado queda en data/odds/tg_state.json para no repetir nada.

Env: TELEGRAM_BOT_TOKEN (secreto; sin él no hace nada)  TELEGRAM_CHAT_ID (por defecto @mapachefino)
     DRY_RUN=1 para imprimir los mensajes sin enviarlos.
"""
import html
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID") or "@mapachefino"
DRY = os.environ.get("DRY_RUN") == "1"
DIR = os.environ.get("OUT_DIR", "data/odds")
STATE = os.path.join(DIR, "tg_state.json")
CARACAS = timezone(timedelta(hours=-4))
NOW = datetime.now(timezone.utc)
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
LIGA_EMOJI = {"NBA": "🏀", "LVBP": "⚾", "LIDOM": "⚾"}


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def when(iso_s):
    d = datetime.fromisoformat(iso_s.replace("Z", "+00:00"))
    return d, d.astimezone(CARACAS)


def american(dec):
    return f"+{round((dec - 1) * 100)}" if dec >= 2 else f"-{round(100 / (dec - 1))}"


def hora(local):
    h = local.strftime("%I:%M").lstrip("0")
    return f"{DIAS[local.weekday()]} {h} {'am' if local.hour < 12 else 'pm'}"


def signal_text(r):
    e = html.escape
    _, local = when(r["commence"])
    prop = bool(r.get("market"))
    liga = r.get("league") or ""
    head = "🦝 <b>Prop del Mapache</b>" if prop else "🦝 <b>Pick del Mapache</b>"
    if prop:
        pick = r["selection"]
        why = (f"el consenso de {r.get('books', '')} casas le da más chance que lo que paga la cuota "
               f"(+{r['edge'] * 100:.1f} %).")
    else:
        sel = r["selection"]
        pick = "Empate" if sel.lower() == "draw" else f"Gana {sel}"
        why = (f"las casas de referencia le dan un {r['fair_p'] * 100:.0f} %, pero la cuota paga como si fuera "
               f"{100 / r['odds']:.0f} % (+{r['edge'] * 100:.1f} %).")
    extra = "".join(f"\n• {e(x)}" for x in r.get("reasons") or [])
    return (f"{head} · {e(liga)} {LIGA_EMOJI.get(liga, '⚽')}\n"
            f"{e(r['away'])} @ {e(r['home'])} · {hora(local)} (Caracas)\n\n"
            f"<b>{e(pick)}</b>\n"
            f"Cuota: {r['odds']:.2f} ({american(r['odds'])}) en {e(r['book'])}\n"
            f"Por qué: {e(why)}{extra}\n\n"
            f"1 unidad · +18 · Juega con responsabilidad")


def hot_text(h):
    e = html.escape
    def line(x, icon):
        return (f"{icon} <b>{e(x['player'])}</b> ({e(x['away'].split()[-1])} @ {e(x['home'].split()[-1])}): "
                f"{x['l5']:g} pts en sus últimos 5 vs {x['season']:g} en la temporada · línea hoy {x['line']:g}")
    parts = ["🦝 <b>Jugadores calientes de hoy</b> · NBA", ""]
    parts += [line(x, "🔥") for x in h.get("hot", [])] or ["🔥 Nadie anda especialmente encendido hoy."]
    if h.get("cold"):
        parts += ["", "<b>Y los que vienen fríos</b>"] + [line(x, "🧊") for x in h["cold"]]
    parts += ["", "Solo datos, no son picks. Los picks salen aparte con su cuota."]
    return "\n".join(parts)


def result_text(r):
    res = r["result"]
    if res == "W":
        msg = f"✅ <b>Ganado</b> · +{r['odds'] - 1:.2f} u"
    elif res == "L":
        msg = "❌ <b>Perdido</b> · -1 u"
    else:
        msg = "↩️ <b>Nulo</b> · se devuelve la unidad"
    if r.get("market") and r.get("actual") is not None:
        msg += f"\nResultado real: {r['actual']:g}"
    return msg + f"\n{html.escape(r['selection'])}"


def send(text, reply_to=None):
    if DRY:
        print("----\n" + text)
        return 0
    data = {"chat_id": CHAT, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if reply_to:
        data["reply_to_message_id"] = str(reply_to)
        data["allow_sending_without_reply"] = "true"
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                                 data=urllib.parse.urlencode(data).encode())
    with urllib.request.urlopen(req, timeout=30) as resp:
        out = json.loads(resp.read().decode())
    if not out.get("ok"):
        raise RuntimeError(out.get("description", "error de Telegram"))
    return out["result"]["message_id"]


def weekly_text(rows):
    """Resumen de la semana (últimos 7 días) y acumulado desde el inicio."""
    def stats(rs):
        w = [r for r in rs if r.get("result") == "W"]
        l = [r for r in rs if r.get("result") == "L"]
        v = [r for r in rs if r.get("result") == "V"]
        units = sum(r["odds"] - 1 for r in w) - len(l)
        staked = len(w) + len(l)
        return len(w), len(l), len(v), units, (units / staked if staked else 0.0)
    start = NOW - timedelta(days=7)
    week = [r for r in rows if r.get("result") and when(r["commence"])[0] >= start]
    pend = [r for r in rows if not r.get("result") and start <= when(r["commence"])[0] <= NOW]
    w, l, v, u, roi = stats(week)
    tw, tl, tv, tu, troi = stats([r for r in rows if r.get("result")])
    if not week and not pend:
        return None
    sign = lambda x: f"+{x:.2f}" if x >= 0 else f"{x:.2f}"
    best = max((r for r in week if r.get("result") == "W"), key=lambda r: r["odds"], default=None)
    lines = ["🦝 <b>Resumen de la semana</b>", "",
             f"✅ Ganados: {w}   ❌ Perdidos: {l}" + (f"   ↩️ Nulos: {v}" if v else ""),
             f"Unidades: <b>{sign(u)} u</b>   ·   ROI: <b>{roi * 100:+.1f} %</b>"]
    if best:
        lines.append(f"Mejor acierto: {html.escape(best['selection'])} a {best['odds']:.2f}")
    if pend:
        lines.append(f"Pendientes de liquidar: {len(pend)}")
    lines += ["", f"<b>Desde el inicio:</b> {tw}-{tl}" + (f"-{tv}" if tv else "") +
              f" · {sign(tu)} u · ROI {troi * 100:+.1f} %", "",
              "Nada se borra: el historial completo está en mapachefino.github.io",
              "+18 · Juega con responsabilidad"]
    return "\n".join(lines)


def weekly(state, rows):
    key = (NOW - timedelta(hours=4)).strftime("%G-W%V")
    if state.get("weekly") == key:
        print("El resumen de esta semana ya salió.")
        return
    text = weekly_text(rows)
    if not text:
        print("Semana sin señales: no hay resumen.")
        return
    send(text)
    state["weekly"] = key
    print("Resumen semanal publicado.")


def main():
    if not TOKEN and not DRY:
        print("Sin TELEGRAM_BOT_TOKEN: no se publica nada.")
        return
    state = load(STATE, {"posted": {}, "results": []})
    rows = load(os.path.join(DIR, "signals_log.json"), {}).get("rows", []) + \
        load(os.path.join(DIR, "props_log.json"), {}).get("rows", [])
    rows.sort(key=lambda r: (r.get("issued") or "", r["eid"]))
    if (sys.argv[1:] or [""])[0] == "weekly":
        weekly(state, rows)
        if not DRY:
            with open(STATE, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=1)
        return
    new = done = 0
    for r in rows:
        key = r["eid"] if r.get("market") else f"{r['eid']}|{r['selection']}"
        start, _ = when(r["commence"])
        if key not in state["posted"]:
            if start <= NOW:  # ya empezó: no se publica tarde (quedaría como trampa)
                state["posted"][key] = None
                continue
            try:
                state["posted"][key] = send(signal_text(r))
                new += 1
            except Exception as ex:
                print(f"No se pudo publicar {key}: {ex}")
        elif r.get("result") and key not in state["results"] and state["posted"][key]:
            try:
                send(result_text(r), reply_to=state["posted"][key])
                state["results"].append(key)
                done += 1
            except Exception as ex:
                print(f"No se pudo publicar el resultado de {key}: {ex}")
    hot = load(os.path.join(DIR, "hot.json"), {})
    if hot.get("date") and hot.get("date") != state.get("hot_date") and (hot.get("hot") or hot.get("cold")):
        try:
            send(hot_text(hot))
            state["hot_date"] = hot["date"]
        except Exception as ex:
            print(f"No se pudo publicar la lista de calientes: {ex}")
    if not DRY:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
    print(f"Telegram: {new} señales nuevas, {done} resultados publicados.")


if __name__ == "__main__":
    main()
