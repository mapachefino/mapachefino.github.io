# Mapache Fino · web de picks

Web pública de **Mapache Fino** (t.me/mapachefino). Es un clon de Odds Lens adaptado al cliente: Odds Lens sigue intacto como herramienta privada.

## Qué hace

- **Picks de hoy:** las cuotas con valor de las próximas 36 horas. Las 3 mejores van como "Pick del Mapache", con una explicación en lenguaje simple.
- **Historial público:** picks cerrados (G/P/N), % de acierto, unidades, ROI y la curva acumulada, con filtro por liga.
- **Calculadora:** convierte cuotas americanas y decimales, y calcula ganancia y probabilidad implícita.
- **Cómo trabaja el Mapache**, glosario, preguntas frecuentes y aviso de juego responsable (+18).
- **Para el visitante:** elige su zona horaria (Venezuela por defecto) y el formato de cuota (americana por defecto). La web recuerda ambas elecciones.
- Botón fijo a Telegram en el móvil.

## Cómo se actualiza

`.github/workflows/picks.yml` ejecuta `odds_board.py board` dos veces al día (9:40 y 17:40, hora de Caracas). El script hace esto:

1. Descarga las cuotas de ganador del partido (h2h) de The Odds API.
2. Calcula la probabilidad justa: la línea de Pinnacle sin margen o, si no está, el consenso de las casas.
3. Registra como pick toda cuota cuyo valor sea mayor o igual que `MIN_EDGE` (por defecto, 3 puntos).
4. Liquida los resultados con el endpoint de marcadores y guarda todo en `data/odds/signals_log.json`.

Nada se borra.

## Puesta en marcha (una sola vez)

1. Crea un repositorio nuevo, por ejemplo `mapache-fino`, y sube todos estos archivos.
2. Ve a **Settings → Secrets and variables → Actions → New repository secret**: `ODDS_API_KEY` = tu clave de The Odds API.
3. Opcional, en **Variables**:
   - `SPORT_KEYS` (por defecto `basketball_nba,soccer_mexico_ligamx,soccer_uefa_champs_league`)
   - `MIN_EDGE` (por defecto `0.03`)
4. Ve a **Settings → Pages → Deploy from a branch → main / root**.
5. En **Actions → Picks del Mapache → Run workflow** haz la primera ejecución.

## Créditos de la API (plan gratis: 500 al mes)

- Cada ejecución gasta 1 crédito por liga (solo mercado h2h). Con 3 ligas y 2 ejecuciones al día son unos 180 al mes, más 2 por liga en cada liquidación.
- Odds Lens usa la misma clave, así que **la suma de los dos repositorios no debe pasar de 500**. Si te quedas corto, baja ligas en `SPORT_KEYS`.

## Props de jugadores (NBA)

`.github/workflows/props.yml` corre cada hora, porque GitHub retrasa o salta las tareas programadas, y `props.py` decide qué toca en cada corrida. Siempre liquida lo pendiente (gratis). Desde las 11:30 am de Caracas hace la revisión temprana, que solo gasta si hay partidos antes de las 7 pm (fines de semana, feriados, Navidad). Desde las 5:30 pm hace la búsqueda de la tarde, una sola vez al día, con las noticias de lesiones y alineaciones ya publicadas. Lo ya hecho queda anotado en `scans` dentro de `props_log.json`. La variable `PROP_SKIP_DAYS` (0 = lunes) salta días completos.

`picks.yml` corre cada hora dentro de dos ventanas (9 am a 2 pm y 5 pm a 8 pm de Caracas), pero solo la primera corrida de cada ventana busca cuotas. Las ventanas se cambian con la variable `PICKS_WINDOWS` (horas UTC, por defecto `13-18,21-24`). Busca puntos y rebotes en las casas de EE. UU.

La receta: las casas no siempre ponen la misma línea (23.5 en una, 25.5 en otra), y ahí está casi todo el valor de los props. Cada casa se convierte en una estimación de la media del jugador a partir de su línea y su probabilidad sin margen. La media justa es la mediana de las otras casas, y con ella se calcula cuánto vale cada línea y cuota.

- Señal: valor de al menos 1 % (`PROP_MIN_EDGE`), cuota entre 1.65 y 2.40 (nada de batacazos) y como máximo 2 al día.
- Forma del jugador (ESPN, gratis): cada candidato se revisa con el registro de partidos del jugador. Se descarta si la forma lo contradice (frío para un "más de", caliente para un "menos de", o 3 o menos de 10 a favor) y el post lleva las razones ("cumplió 8 de sus últimos 10", promedio de los últimos 5, minutos).
- Jugadores calientes: `data/odds/hot.json` (últimos 5 vs temporada en puntos, z ≥ 1.5 🔥 / ≤ -1.5 🧊) para la web y un post diario en Telegram. Son datos, no picks.
- Liquidación: a las 8:20 am con el boxscore de ESPN, sin gastar créditos. Si el jugador no juega, la señal queda nula.
- Costo: 1 crédito por partido y mercado. Con 4 partidos × 2 mercados son unos 8 al día.
- Variables opcionales: `PROP_MARKETS`, `PROP_MAX_EVENTS`, `PROP_MAX_PICKS`, `PROP_MIN_EDGE`.
- En partidos (`odds_board.py`) las señales tienen cuota máxima 3.0 (`MAX_ODDS`).

## Telegram

`.github/workflows/telegram.yml` se ejecuta cuando terminan los flujos de picks o de props. Con `tg_post.py` publica cada señal nueva en el canal, solo si el partido todavía no empezó, y al liquidarse responde al mensaje con ✅ / ❌ / ↩️. Lo ya publicado queda en `data/odds/tg_state.json`.

- Secreto `TELEGRAM_BOT_TOKEN`: el token que da @BotFather. El bot tiene que ser administrador del canal, con permiso para publicar.
- Resumen semanal: cada domingo a las 10 pm (Caracas) publica ganados, perdidos, unidades y ROI de la semana, más el acumulado (`python tg_post.py weekly`).
- Variable opcional `TELEGRAM_CHAT_ID`: por defecto `@mapachefino`.

## Béisbol caribeño (LVBP, LIDOM) y picks manuales

The Odds API no cubre las ligas de invierno del Caribe. Esos picks se añaden a mano en `data/picks_manual.json`, **antes del juego**:

```json
{"rows":[
  {"eid":"lvbp-2026-12-12-mag-car","key":"baseball_lvbp","league":"LVBP",
   "home":"Leones del Caracas","away":"Navegantes del Magallanes",
   "selection":"Navegantes del Magallanes","odds":2.10,"book":"Referencia",
   "commence":"2026-12-12T23:00:00Z","issued":"2026-12-12T15:00:00Z",
   "note":"Abridor zurdo y el Caracas batea .220 contra zurdos en la última semana.",
   "result":null}
]}
```

Cuando termine el juego, cambia `result` a `"W"` (ganado), `"L"` (perdido) o `"V"` (nulo).

## Datos de otro repositorio

Para no gastar créditos dos veces, la web puede leer los datos de otro repositorio. Cambia `DATA_BASE` al principio del `<script>` de `index.html`.

---
Información y análisis. No garantiza resultados ni es asesoría financiera. Solo +18.
