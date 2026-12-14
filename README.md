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

`.github/workflows/props.yml` ejecuta `props.py` una vez al día, a la 1:10 pm hora de Caracas. Busca líneas de jugador (puntos, por defecto) en las casas de EE. UU. y calcula la probabilidad justa como el consenso sin margen de todas las casas que dan la misma línea (mínimo 4). Registra como máximo 2 señales al día con valor entre 1 y 12 puntos (umbral propio: variable `PROP_MIN_EDGE`, por defecto 0.01; los partidos usan `MIN_EDGE`).

A las 8:20 am liquida las del día anterior con el boxscore de ESPN, sin gastar créditos. Si el jugador no juega, la señal queda nula.

- Costo: 1 crédito por partido y mercado. Con 6 partidos y solo puntos son unos 6 al día.
- Variables opcionales: `PROP_MARKETS` (p. ej. `player_points,player_rebounds`, que cuesta el doble), `PROP_MAX_EVENTS` y `PROP_MAX_PICKS`.
- Datos: `data/odds/props_log.json`. La web los muestra junto a los picks.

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
