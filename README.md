# NBA Stats Map

An interactive map of the NBA on a USA map. All 50 US states (plus DC) are
coloured by the NBA team that plays there; every team also gets a pin at its
arena city. **Click a state or a team pin to load that team's stats**, then
drill down into the roster and pick a player to see their season averages.

Season: **2025-26** (a single committed snapshot — there is no season picker).

Built with Streamlit + folium + `streamlit-folium`, same shape as the
`Arvee1/electorate-map` app, but for the NBA and on a US map.

## Run it

Runs fully offline: the app reads only the committed snapshot in `data/`.
No API keys, no runtime network calls, no `nba_api` at runtime.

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
| Map | 50 states + DC as polygons, coloured by the state's NBA team; one pin per team at its arena city; a legend with all 30 team colours |
| Sidebar | Manual team selector (fallback if a click doesn't register), conference filter, division filter, team search box |
| Team page | W-L record, conference seed, PPG, opponent PPG, net rating, last 10, a scouting-style summary block, and a team stat line |
| Player drill-down | Player selector over the team roster, the player's season averages (GP, MIN, PTS, REB, AST, STL, BLK, FG%, 3P%, FT%), plus the full roster table |
| Results table | All filtered teams, sortable, with a CSV download button |

### Interaction

* **Click a state polygon** → selects that state's primary team and reloads the
  page with its stats.
* **Click a team pin** → selects that team. Pins are how you disambiguate
  shared states: California (LAL / LAC / GSW / SAC), New York (NYK / BKN),
  Texas (DAL / HOU / SAS).
* Clicking works via `streamlit_folium.st_folium`, which returns the last
  clicked object; `folium_static` cannot do this. A pin click comes back in
  `last_object_clicked_tooltip`; a state click comes back in
  `last_active_drawing` (see *Known trade-offs*).
* The manual **Team** selectbox in the sidebar always works too.

## Tests

```bash
pip install -r requirements.txt
pytest -q
```

* `tests/test_click_handling.py` drives the app end-to-end through Streamlit's
  `AppTest`, feeding it the click payloads `streamlit-folium` really produces:
  a **pin** click arrives with a tooltip and no state in `last_active_drawing`,
  while a **state polygon** click arrives with the state in
  `last_active_drawing` and a tooltip that is `None` or still the previous
  pin's label.
* `tests/test_click_resolver.py` exercises `app.resolve_click_target` (the
  handler the script's click block wraps) directly.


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
| `data/nba_teams.csv` | 30 rows — ids, names, arena, city, state, primary colour, conference/division, plus 2025-26 per-game team stats and standings |
| `data/nba_players.csv` | 582 rows — 2025-26 per-game season averages, one row per player-team, joining to exactly the 30 team ids |
| `data/us_states.geojson` | 51 simplified features (50 states + DC), ~0.51 MB |

### Sources and licences

* **NBA stats** — `stats.nba.com` via the [`nba_api`](https://github.com/swar/nba_api)
  package (MIT). Endpoints used: `LeagueDashTeamStats` (PerGame),
  `LeagueStandingsV3` (record, playoff rank/seed, points and diff per game),
  `LeagueDashPlayerStats` (PerGame), and `nba_api.stats.static.teams` for the
  official team ids/abbreviations. Data courtesy of the NBA / stats.nba.com.
* **US state boundaries** — US Census Bureau **Cartographic Boundary Files**
  (`cb_2023_us_state_5m`, 1:5,000,000), which are **public domain**.
  Downloaded from
  `https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_state_5m.zip`,
  read with `pyshp`, simplified with `shapely`
  (`preserve_topology=True`, default tolerance 0.004°, override with
  `--tolerance`) and written as GeoJSON with coordinates rounded to 4 decimals.
  The committed file keeps 100.0% of the source area at ~0.51 MB.
* **Basemap tiles** — OpenStreetMap tiles, © OpenStreetMap contributors (ODbL).

### Regenerating the data

Regeneration needs network access to `stats.nba.com` and the Census, plus the
**build-only** dependencies `nba_api`, `pyshp` and `shapely` (marked as
build-only in `requirements.txt` — the app itself does not import them):

```bash
pip install -r requirements.txt
python scripts/build_data.py                 # writes data/ and prints the sanity report
python scripts/build_data.py --out data      # (default) explicit output dir
python scripts/build_data.py --season 2025-26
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
* **No Leaflet popups.** A popup auto-pans and is large enough to cover a
  neighbouring state or the sibling pin, which blocks the next click. The hover
  tooltip carries the label instead, and the click selects the team whose full
  page renders below the map.
* **`st_folium` iframe sizing.** `st_folium`'s component iframe otherwise
  auto-sizes to a few thousand px and leaves a large blank gap below the map
  (the same problem the electorate-map app hit). `app.py` sets an explicit
  `height`/`width` on the component and clamps the iframe with injected CSS
  (`iframe[title="streamlit_folium.st_folium"] { height: …px !important }`),
  measured at 620 px.
* **State clicks arrive as a drawing, not a tooltip.** `streamlit-folium`
  0.29.0's `onLayerClick` only sets `last_object_clicked_tooltip` when the
  clicked layer exposes `_tooltip._content`; a folium `GeoJson` feature does
  not, so a **state polygon** click never updates the tooltip (it stays on the
  previous pin's label). The clicked state is instead in `last_active_drawing`
  (`properties.name`). `app.py` therefore requests *both* fields and
  `resolve_click_target` keys state selection off the drawing — a pin's own
  GeoJSON carries no `properties.name`, so pins still win by tooltip.
* **Single season.** Only 2025-26 is committed; bump `SEASON` in
  `scripts/build_data.py` and re-run to change it (this changes a dataset, so
  expect the numbers to move).
* **Player team attribution** uses the `TEAM_ID` on each
  `LeagueDashPlayerStats` row; rows that don't join to one of the 30 real team
  ids (league `TOT`/multi-team aggregates) are dropped and reported.

## Attribution

Unofficial app — not affiliated with or endorsed by the NBA.
Season 2025-26 data courtesy of the NBA / stats.nba.com, retrieved via
`nba_api` and committed as a static snapshot.
US state boundaries: US Census Bureau Cartographic Boundary Files, public
domain. Basemap tiles © OpenStreetMap contributors (ODbL).
