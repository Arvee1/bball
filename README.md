# NBA Stats Map

An interactive map of the NBA on a USA map. All 50 US states (plus DC) are
coloured by the NBA team that plays there; every team also gets a pin at its
arena city. **Click a state or a team pin to load that team's stats**, then
drill down into the roster and pick a player to see their season averages.

Season: **2026-27**, as of the snapshot date shown in the sidebar (a single
committed snapshot — it does not update itself, and there is no season picker).

Built with Streamlit + folium + `streamlit-folium`, same shape as the
`Arvee1/electorate-map` app, but for the NBA and on a US map.

## Run it

All stats come from the committed snapshot in `data/`: no API keys, and no
`nba_api` at runtime. The browser does need internet access for the map itself
(Leaflet from a CDN).

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Then open http://localhost:8501.

**Python:** the pinned stack requires **Python 3.11+** (tested end to end on
3.14.9). `nba_api` and `pyshp` allow 3.10, but `streamlit`, `streamlit-folium`,
`folium`, `pandas` and `shapely` all declare `Requires-Python: >=3.11`.

## What's on the page

| Area | Contents |
|---|---|
| Games of the day | First thing on the page: today's games (US Eastern) with tip-off times, or scores and box scores once they are in; arrows and a date picker go to any other day of the season |
| Map | 50 states + DC as polygons, coloured by the state's NBA team; one labelled pin per team at its arena city; a collapsible legend with all 30 team colours |
| Sidebar | Manual team selector (fallback if a click doesn't register), conference filter, division filter, team search box |
| Team page | W-L record, conference seed, PPG, opponent PPG, point differential per game, last 10, a scouting-style summary block, and a team stat line |
| Games | Every game the team has played: date, opponent, site, result, score and overtime, with home/away, result and opponent filters; select a game (tick its row or use the picker) for each player's stats on both teams and a side-by-side team box score |
| Player drill-down | Player selector over the team roster, the player's season averages (GP, MIN, PTS, REB, AST, STL, BLK, FG%, 3P%, FT%), plus the full roster table |
| Play ball! | Sidebar button that swaps the page for a retro 5-on-5 basketball game against the computer (see *The game*) |
| Results table | All filtered teams, sortable, with a CSV download button |

### Interaction

* **Click a state polygon** → selects that state's primary team and reloads the
  page with its stats.
* **Click a team pin** → selects that team. Pins are how you disambiguate
  shared states: California (LAL / LAC / GSW / SAC), New York (NYK / BKN),
  Texas (DAL / HOU / SAS).
* Clicking works via `streamlit_folium.st_folium`, which returns the last
  clicked object; `folium_static` cannot do this (see *Known trade-offs*).
* The selected team's pin and state get a yellow outline. Selecting and filtering
  redraw only the pins and that outline, so the map keeps its zoom and position.
* The manual **Team** selectbox in the sidebar always works too.

### The game

**Play ball!** in the sidebar opens an original arcade game in the spirit of the
late-80s basketball games. It starts on the 1987 Lakers against the 1987 Celtics;
any of this season's 30 teams can be picked too. Keyboard or touch controls,
three difficulty levels, no fouls. It runs entirely in the browser (`game/`):

* `engine.js` — rules, physics and computer players; no drawing, so it runs in Node.
* `screen.js`, `index.html` — drawing, sound, menus and controls.
* `__init__.py` — builds the page. Current teams field their five busiest regulars,
  rated from `data/nba_players.csv`. The 1987 ratings are approximate averages
  entered by hand, not part of the snapshot.

## Tests

```bash
pip install -r requirements.txt
pytest -q
```

* `tests/test_click_handling.py` drives the app end-to-end through Streamlit's
  `AppTest`, with a stand-in map that keeps stale fields between clicks the way
  the `streamlit-folium` frontend does. It covers sequences of pin, state and
  sidebar selections, plus the filters.
* `tests/test_click_resolver.py` exercises `app.resolve_click_target` directly,
  including all 30 pins.

* `tests/test_games.py` checks the games data against the team records, the player
  lines against the team totals, and the Games section and its filters.
* `tests/test_games_of_the_day.py` checks the schedule against the results, and the
  day picker, arrows and box score pop-up.
* `tests/test_play_ball.py` checks the game button and team data, and plays whole
  computer-vs-computer games (skipped if Node.js is not installed).
* `tests/test_data_loading.py` checks that refreshed data files are picked up
  without a restart.

## Team → state mapping

Hardcoded in `scripts/build_data.py` (`TEAM_META`), with a sanity check that all
30 teams are present and that every team id/abbreviation matches
`nba_api.stats.static.teams` exactly — the build fails loudly otherwise.

NBA teams do **not** map 1:1 to US states:

* **California** has 4 teams (Lakers, Clippers, Warriors, Kings)
* **New York** has 2 (Knicks, Nets)
* **Texas** has 3 (Mavericks, Spurs, Rockets)
* Several states have **no** team — they are drawn grey/dashed and are not
  clickable
* **Toronto** plays in Canada, so the Raptors colour no US state but still get
  a pin and a full stats page

For shared states the polygon is painted with a designated **primary** team
(California → Lakers, New York → Knicks, Texas → Mavericks) and the tooltip
lists the others; the pins are the disambiguator. `PRIMARY_STATE_TEAM` in
`app.py` must stay in sync with the same constant in `scripts/build_data.py`.

## Data

Committed in `data/` (regenerate with `scripts/build_data.py`):

| File | Contents |
|---|---|
| `data/nba_teams.csv` | 30 rows — ids, names, arena, city, state, primary colour, conference/division, plus 2026-27 per-game team stats and standings |
| `data/nba_players.csv` | one row per player so far — 2026-27 per-game season averages, joining to exactly the 30 team ids |
| `data/nba_games.csv` | one row per team per completed game — opponent, site, result, overtimes and box score totals; the two teams in a game share a `game_id` |
| `data/nba_player_games.csv` | one row per player per completed game — minutes, box score stats and plus/minus; joins to `nba_games.csv` on `game_id` + `team_id` |
| `data/nba_schedule.csv` | one row per regular-season game, played or not — US Eastern date, tip-off (UTC), teams and arena |
| `data/snapshot.json` | season and snapshot date, shown in the app |
| `data/us_states.geojson` | 51 simplified features (50 states + DC), ~0.51 MB |

### Sources and licences

* **NBA stats** — `stats.nba.com` via the [`nba_api`](https://github.com/swar/nba_api)
  package (MIT). Endpoints used: `LeagueDashTeamStats` (PerGame),
  `LeagueStandingsV3` (record, playoff rank/seed, points and diff per game),
  `LeagueDashPlayerStats` (PerGame), `LeagueGameLog` (team and player rows), `ScheduleLeagueV2`, and `nba_api.stats.static.teams` for the
  official team ids/abbreviations. Data courtesy of the NBA / stats.nba.com.
* **US state boundaries** — US Census Bureau **Cartographic Boundary Files**
  (`cb_2023_us_state_5m`, 1:5,000,000), which are **public domain**.
  Downloaded from
  `https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_state_5m.zip`,
  read with `pyshp`, simplified with `shapely`
  (`preserve_topology=True`, default tolerance 0.004°, override with
  `--tolerance`) and written as GeoJSON with coordinates rounded to 4 decimals.
  The committed file keeps 100.0% of the source area at ~0.51 MB.

### Regenerating the data

Regeneration needs network access to `stats.nba.com` and the Census, plus the
**build-only** dependencies `nba_api`, `pyshp` and `shapely` (marked as
build-only in `requirements.txt` — the app itself does not import them):

```bash
pip install -r requirements.txt
python scripts/build_data.py                 # writes data/ and prints the sanity report
python scripts/build_data.py --out data      # (default) explicit output dir
python scripts/build_data.py --season 2026-27
```

The script retries each NBA request up to 4 times, caches the Census zip under
`.build_cache/` (gitignored), and ends with hard assertions:

```
SANITY OK: 30 teams, player rows join to 30 team ids, geojson 0.51 MB < 10 MB
```

### Known trade-offs

* **Co-located pins are fanned out.** LAL/LAC (LA metro) and NYK/BKN (NYC) sit
  ~20 km apart, which renders as one dot at a whole-US zoom, so the sibling pin
  would not be clickable. Teams whose arenas fall within 0.6° of each other are
  placed on a small ring around their centroid; every other team keeps its exact
  arena coordinates, and the hover label always names the real arena.
* **No basemap.** The states sit on a plain background, so roads and place names
  don't compete with the team colours. Zooming in therefore shows no extra
  detail, and Toronto's pin floats north of the border.
* **The map fits itself to the page width** (`FitToWidth` in `app.py`) until the
  user first touches it. On maps narrower than 600 px only the selected team
  keeps its label, because 30 labels would cover the states.
* **No Leaflet popups.** A popup auto-pans and is large enough to cover a
  neighbouring state or the sibling pin, which blocks the next click. The hover
  tooltip carries the label instead, and the click selects the team whose full
  page renders below the map.
* **`st_folium` iframe sizing.** `st_folium`'s component iframe otherwise
  auto-sizes to a few thousand px and leaves a large blank gap below the map
  (the same problem the electorate-map app hit). `app.py` sets an explicit
  `height` on the component and clamps the iframe with injected CSS
  (`iframe[title="streamlit_folium.st_folium"] { height: …px !important }`),
  measured at 620 px. The width follows the page.
* **Telling clicks apart.** `streamlit-folium` never clears old fields: a pin
  click leaves the previous state in `last_active_drawing`, and the last payload
  is re-sent on every rerun. `app.py` therefore treats a click as new only when
  `last_object_clicked_count` changes, and uses `last_object_clicked` to decide
  what was hit: a pin reports its exact coordinates, anything else is a state.
  Leaflet only reports a pin's centre for a radius of 10 px or less, so keep
  `PIN_RADIUS*` within that.
* **"Diff" is not net rating.** The `net_rating` column in `nba_teams.csv` holds
  the standings' point differential per game, not a per-100-possessions rating,
  so the app labels it as a differential.
* **Single season.** Only 2026-27 is committed; bump `SEASON` in
  `scripts/build_data.py`, then re-run to change it (this changes a dataset, so
  expect the numbers to move).
* **Player team attribution** uses the `TEAM_ID` on each
  `LeagueDashPlayerStats` row; rows that don't join to one of the 30 real team
  ids (league `TOT`/multi-team aggregates) are dropped and reported.

## Attribution

Unofficial app — not affiliated with or endorsed by the NBA.
Season 2026-27 data courtesy of the NBA / stats.nba.com, retrieved via
`nba_api` and committed as a static snapshot.
US state boundaries: US Census Bureau Cartographic Boundary Files, public
domain.
