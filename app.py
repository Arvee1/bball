"""NBA Stats Map — a Streamlit + folium app.

Click a state polygon or a team pin on the map to select an NBA team and load
its season stats, then drill down into the roster and pick a player.

Every number comes from the committed snapshot in ``data/``
(see ``scripts/build_data.py``). No API keys and no server-side network calls;
the browser still fetches Leaflet from a CDN.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import folium
import pandas as pd
import streamlit as st
from branca.element import MacroElement
from folium.template import Template
from streamlit_folium import st_folium

from game import game_html

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
TEAMS_CSV = DATA_DIR / "nba_teams.csv"
PLAYERS_CSV = DATA_DIR / "nba_players.csv"
GAMES_CSV = DATA_DIR / "nba_games.csv"
PLAYER_GAMES_CSV = DATA_DIR / "nba_player_games.csv"
SCHEDULE_CSV = DATA_DIR / "nba_schedule.csv"
STATES_GEOJSON = DATA_DIR / "us_states.geojson"

# Season and date of the committed data, written by scripts/build_data.py.
_snapshot = json.loads((DATA_DIR / "snapshot.json").read_text())
SEASON_LABEL = _snapshot["season"]
_as_of = dt.date.fromisoformat(_snapshot["as_of"])
AS_OF_LABEL = f"{_as_of.day} {_as_of:%b %Y}"
GAME_HEIGHT = 700         # px
MAP_HEIGHT = 620          # px — explicit, so the component iframe can be clamped
MAP_BACKGROUND = "#e8eef4"
NO_TEAM_COLOR = "#cdd5de"
SELECTED_COLOR = "#ffc400"
MAP_CENTER = [38.0, -96.0]
MAP_ZOOM = 4
# Lower 48 plus Toronto; the map picks the zoom that fits this to its width.
MAP_BOUNDS = [[24.4, -125.0], [49.6, -66.8]]

st.set_page_config(
    page_title="NBA Stats Map",
    page_icon="🏀",
    layout="wide",
    initial_sidebar_state="auto",  # open on desktop, closed on phones
)

# st_folium's component iframe otherwise auto-sizes to a few thousand px and
# leaves a huge blank gap below the map (see README "Known trade-offs"). Clamp
# it to the map height.
st.markdown(
    f"""
    <style>
      div[data-testid="stCustomComponentV1"] iframe,
      iframe[title="streamlit_folium.st_folium"] {{
          height: {MAP_HEIGHT}px !important;
          max-height: {MAP_HEIGHT}px !important;
          min-height: {MAP_HEIGHT}px !important;
          border: none;
          border-radius: 14px;
          box-shadow: 0 4px 18px rgba(0, 0, 0, 0.18);
      }}
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Data loading (committed snapshot only, cached)
# ---------------------------------------------------------------------------

# Streamlit Cloud can update the files under a running app without restarting it,
# which leaves the cache in place. The file version is part of the cache key so
# refreshed data is picked up instead of last deploy's numbers.

def _file_version(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_mtime_ns, info.st_size


@st.cache_data(show_spinner=False, max_entries=4)
def _read_csv(path: Path, version: tuple[int, int]) -> pd.DataFrame:
    return pd.read_csv(path)


@st.cache_data(show_spinner=False, max_entries=2)
def _read_json(path: Path, version: tuple[int, int]) -> dict:
    return json.loads(path.read_text())


def load_csv(path: Path) -> pd.DataFrame:
    return _read_csv(path, _file_version(path))


def load_json(path: Path) -> dict:
    return _read_json(path, _file_version(path))


teams = load_csv(TEAMS_CSV)
players = load_csv(PLAYERS_CSV)
games = load_csv(GAMES_CSV)  # one row per team per game
player_games = load_csv(PLAYER_GAMES_CSV)  # one row per player per game
schedule = load_csv(SCHEDULE_CSV)  # one row per game, played or not; dates are US Eastern
states_geojson = load_json(STATES_GEOJSON)

# state name -> list of team rows (a US state can host several teams)
state_to_team_ids: dict[str, list[int]] = {}
for _, row in teams.iterrows():
    state_to_team_ids.setdefault(str(row["state"]), []).append(int(row["team_id"]))
for sid in state_to_team_ids:
    state_to_team_ids[sid].sort()

# Which team colours a state when it hosts several (must match build_data.py).
PRIMARY_STATE_TEAM = {"California": "LAL", "New York": "NYK", "Texas": "DAL"}
abbr_to_id = dict(zip(teams["abbreviation"], teams["team_id"]))
id_to_row = {int(r["team_id"]): r for _, r in teams.iterrows()}


def _spread_co_located_pins(df: pd.DataFrame, min_sep: float = 0.6, ring: float = 0.6):
    """Fan out pins whose arenas sit on top of each other.

    LAL/LAC (LA metro) and NYK/BKN (NYC) are ~20 km apart, which at a whole-US
    zoom renders as a single dot — so the pins would not be separately
    clickable, which the spec requires. Teams whose arenas fall within
    ``min_sep`` degrees of each other are placed on a small ring around their
    centroid; their tooltips still name the real arena and city. Every
    other team keeps its exact arena coordinates.
    """
    df = df.copy()
    df["map_latitude"] = df["latitude"]
    df["map_longitude"] = df["longitude"]
    idxs = list(df.index)
    used: set = set()
    for i in idxs:
        if i in used:
            continue
        group = [i]
        used.add(i)
        for j in idxs:
            if j in used:
                continue
            if (abs(df.at[i, "latitude"] - df.at[j, "latitude"]) < min_sep
                    and abs(df.at[i, "longitude"] - df.at[j, "longitude"]) < min_sep):
                group.append(j)
                used.add(j)
        if len(group) < 2:
            continue
        clat = float(df.loc[group, "latitude"].mean())
        clon = float(df.loc[group, "longitude"].mean())
        n = len(group)
        lon_scale = max(0.5, math.cos(math.radians(clat)))
        for k, i in enumerate(sorted(group, key=lambda i: df.at[i, "abbreviation"])):
            ang = 2 * math.pi * k / n - math.pi / 2
            df.at[i, "map_latitude"] = clat + ring * math.sin(ang)
            df.at[i, "map_longitude"] = clon + ring * math.cos(ang) / lon_scale
    return df


teams = _spread_co_located_pins(teams)

# Hover label; carries the real arena even for fanned-out pins.
MARKER_TOOLTIP = {
    int(r["team_id"]): f"{r['abbreviation']} · {r['full_name']} — {r['arena']}, {r['city']}, {r['state']}"
    for _, r in teams.iterrows()
}


def _pin_key(lat, lng) -> tuple[float, float]:
    return round(float(lat), 5), round(float(lng), 5)


# Leaflet reports a click on a small circle marker at the marker's own centre,
# so a pin's coordinates identify it. This only holds for radius <= 10.
PIN_RADIUS = 7
PIN_RADIUS_SELECTED = 10
# Side of the pin its label sits on, where the default (right) would collide with
# a neighbouring pin or label.
LABEL_SIDE = {
    "GSW": "left", "LAL": "left", "LAC": "left", "CHI": "left", "DET": "left",
    "NYK": "left", "PHI": "left", "WAS": "left", "SAS": "left", "MEM": "left",
    "CLE": "below", "IND": "below", "TOR": "above",
}
pin_to_team_id = {
    _pin_key(r["map_latitude"], r["map_longitude"]): int(r["team_id"]) for _, r in teams.iterrows()
}


def primary_team_for_state(state_name: str):
    """Team id whose colour paints this state (None if the state has no team)."""
    if state_name in PRIMARY_STATE_TEAM:
        return int(abbr_to_id[PRIMARY_STATE_TEAM[state_name]])
    ids = state_to_team_ids.get(state_name)
    return ids[0] if ids else None


def color_for_state(state_name: str) -> str:
    tid = primary_team_for_state(state_name)
    if tid is None:
        return NO_TEAM_COLOR
    return str(id_to_row[tid]["primary_color"])


def state_tooltip(state_name: str) -> str:
    """Hover label for a state: its primary team, then any others."""
    primary = primary_team_for_state(state_name)
    if primary is None:
        return f"{state_name} — no NBA team"
    others = [t for t in state_to_team_ids[state_name] if t != primary]
    label = f"{state_name} — {id_to_row[primary]['full_name']}"
    if others:
        label += f" (also {', '.join(id_to_row[t]['nickname'] for t in others)}: use the pins)"
    return label


def resolve_click_target(payload: dict | None) -> int | None:
    """Team id for the most recent map click, or ``None`` if it names no team.

    streamlit-folium never clears old fields: a pin click leaves the previous
    state in ``last_active_drawing``, and a state click leaves the previous
    pin's tooltip in place. Only ``last_object_clicked`` (the position) is
    refreshed by every click, so it decides which kind of click this was: a
    pin reports its exact coordinates, anything else is a state polygon, which
    always refreshes the drawing.

    Whether the click is *new* is the caller's job (``last_object_clicked_count``).
    """
    position = (payload or {}).get("last_object_clicked")
    if not position:
        return None
    pin_team = pin_to_team_id.get(_pin_key(position["lat"], position["lng"]))
    if pin_team is not None:
        return pin_team
    drawing = payload.get("last_active_drawing") or {}
    return primary_team_for_state((drawing.get("properties") or {}).get("name"))


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

if "selected_team_id" not in st.session_state:
    st.session_state.selected_team_id = int(teams.iloc[0]["team_id"])
if "team_epoch" not in st.session_state:
    st.session_state.team_epoch = 0
# Click counter value already handled; the component re-sends its last payload on
# every rerun, so only a changed counter means the user clicked again.
if "_last_click_count" not in st.session_state:
    st.session_state._last_click_count = 0


def select_team(team_id: int) -> None:
    """Switch the selected team and force the sidebar widget to follow."""
    st.session_state.selected_team_id = int(team_id)
    st.session_state.team_epoch += 1  # new widget key -> selectbox honours index


def set_playing(playing: bool) -> None:
    """Swap the stats page for the Play Ball game, or back."""
    st.session_state.playing = playing


if "playing" not in st.session_state:
    st.session_state.playing = False

# ---------------------------------------------------------------------------
# Sidebar: the game button, filters + manual team selector (fallback when a click doesn't land)
# ---------------------------------------------------------------------------

with st.sidebar:
    st.title("🏀 NBA Stats Map")
    st.caption(f"Season {SEASON_LABEL} · stats as of {AS_OF_LABEL}")
    if st.session_state.playing:
        st.button("← Back to the stats", on_click=set_playing, args=(False,), width="stretch")
    else:
        st.button("🏀 Play ball!", on_click=set_playing, args=(True,), type="primary", width="stretch",
                  help="A retro 5-on-5 game: Lakers vs Celtics, or any two teams.")

if st.session_state.playing:
    st.title("Play ball!")
    st.iframe(game_html(teams, players), height=GAME_HEIGHT)
    st.caption(
        "Click the court first if the keys don't respond. This season's teams use their five busiest "
        "regulars, rated from the stats in this app; the 1987 teams use approximate 1986-87 averages."
    )
    st.stop()

with st.sidebar:
    st.subheader("Select a team")
    ordered = teams.sort_values("full_name").reset_index(drop=True)
    team_ids = [int(t) for t in ordered["team_id"]]
    id_to_label = {
        int(r["team_id"]): f"{r['full_name']}  ({r['abbreviation']})" for _, r in ordered.iterrows()
    }
    cur = int(st.session_state.selected_team_id)
    idx = team_ids.index(cur) if cur in team_ids else 0
    chosen = st.selectbox(
        "Team (works without map clicks)",
        team_ids,
        index=idx,
        format_func=lambda t: id_to_label[t],
        key=f"team_select_{st.session_state.team_epoch}",
    )
    if chosen != cur:
        select_team(chosen)

    st.divider()
    st.subheader("Filters")
    conferences = ["All"] + sorted(teams["conference"].unique().tolist())
    conf = st.selectbox("Conference", conferences)
    in_conf = teams if conf == "All" else teams[teams["conference"] == conf]
    divisions = ["All"] + sorted(in_conf["division"].unique().tolist())
    div = st.selectbox("Division", divisions)
    search = st.text_input("Team search", placeholder="e.g. Lakers, BOS, Heat")

    st.divider()
    st.caption(
        "Filters dim the map pins and narrow the table below. Clicking a state "
        "selects the state's primary team; on shared states use the pins."
    )


def passes_filters(row) -> bool:
    if conf != "All" and row["conference"] != conf:
        return False
    if div != "All" and row["division"] != div:
        return False
    if search:
        q = search.strip().lower()
        hay = " ".join(
            str(row[c]).lower()
            for c in ("full_name", "abbreviation", "city", "state", "nickname", "conference", "division")
        )
        if q not in hay:
            return False
    return True


filtered_teams = teams[teams.apply(passes_filters, axis=1)].copy()
visible_team_ids = set(int(t) for t in filtered_teams["team_id"])

# ---------------------------------------------------------------------------
# Box scores, shared by the games of the day and the team page
# ---------------------------------------------------------------------------

SITE_PREFIX = {"Home": "vs", "Away": "at", "Neutral": "vs (neutral site)"}


def games_for_team(team_id: int) -> pd.DataFrame:
    """The team's games, newest first, with the opponent's totals as ``*_opp``."""
    own = games[games["team_id"] == team_id]
    both = own.merge(
        games.drop(columns=["game_date", "opponent_id", "site", "result", "overtimes"]),
        left_on=["game_id", "opponent_id"], right_on=["game_id", "team_id"],
        suffixes=("", "_opp"), validate="one_to_one",
    )
    both["date"] = pd.to_datetime(both["game_date"]).dt.date
    both["opponent"] = both["opponent_id"].map(lambda t: id_to_row[int(t)]["full_name"])
    return both.sort_values(["game_date", "game_id"], ascending=False).reset_index(drop=True)


def overtime_label(overtimes: int) -> str:
    return "" if overtimes == 0 else "OT" if overtimes == 1 else f"{overtimes}OT"


def game_label(game) -> str:
    ot = overtime_label(game["overtimes"])
    return (
        f"{game['date'].day} {game['date']:%b %Y} · {SITE_PREFIX[game['site']]} {game['opponent']} · "
        f"{game['result']} {game['pts']}-{game['pts_opp']}" + (f" ({ot})" if ot else "")
    )


def box_score(game, team_name: str) -> pd.DataFrame:
    def shooting(made: str, attempted: str, side: str) -> str:
        m, a = int(game[made + side]), int(game[attempted + side])
        return f"{m}/{a} ({100 * m / a:.1f}%)" if a else "0/0"

    def column(side: str) -> list[str]:
        return [
            str(game["pts" + side]),
            shooting("fgm", "fga", side), shooting("fg3m", "fg3a", side), shooting("ftm", "fta", side),
            *(str(game[c + side]) for c in ("reb", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf")),
        ]

    return pd.DataFrame({
        "Stat": ["Points", "Field goals", "3-pointers", "Free throws", "Rebounds", "Offensive rebounds",
                 "Defensive rebounds", "Assists", "Steals", "Blocks", "Turnovers", "Fouls"],
        team_name: column(""),
        str(game["opponent"]): column("_opp"),
    })


def player_box_score(game_id: int, team_id: int) -> pd.DataFrame:
    """Every player who appeared for the team in this game, top scorer first."""
    lines = player_games[(player_games["game_id"] == game_id) & (player_games["team_id"] == team_id)]
    lines = lines.sort_values(["pts", "min"], ascending=False)

    def made_attempted(made: str, attempted: str) -> pd.Series:
        return lines[made].astype(str) + "/" + lines[attempted].astype(str)

    return pd.DataFrame({
        "Player": lines["player_name"], "MIN": lines["min"], "PTS": lines["pts"],
        "REB": lines["reb"], "AST": lines["ast"], "STL": lines["stl"], "BLK": lines["blk"],
        "FG": made_attempted("fgm", "fga"), "3P": made_attempted("fg3m", "fg3a"),
        "FT": made_attempted("ftm", "fta"),
        "TOV": lines["tov"], "PF": lines["pf"], "+/-": lines["plus_minus"],
    })


def show_box_scores(game, team) -> None:
    """Player lines for both sides, then the team totals; ``game`` is ``team``'s row."""
    st.markdown("**Player stats**")
    sides = [(int(team["team_id"]), str(team["full_name"])), (int(game["opponent_id"]), str(game["opponent"]))]
    for tab, (side_id, _) in zip(st.tabs([name for _, name in sides]), sides):
        lines = player_box_score(int(game["game_id"]), side_id)
        if lines.empty:
            tab.info("No player stats for this game in the committed snapshot.")
        else:
            tab.dataframe(lines, width="stretch", hide_index=True, height="content",
                          column_config={"+/-": st.column_config.NumberColumn(format="%+d")})
    st.markdown("**Team totals**")
    st.dataframe(box_score(game, str(team["full_name"])),
                 width="stretch", hide_index=True, height="content")
    st.caption("Team turnovers can exceed the players' total: some are charged to the team only.")


# ---------------------------------------------------------------------------
# Games of the day
# ---------------------------------------------------------------------------

US_EASTERN = ZoneInfo("America/New_York")
GAME_DAYS = sorted(dt.date.fromisoformat(d) for d in schedule["game_date"].unique())


def nba_today() -> dt.date:
    """Today on the NBA's calendar (US Eastern), kept within the season."""
    today = dt.datetime.now(US_EASTERN).date()
    return min(max(today, GAME_DAYS[0]), GAME_DAYS[-1])


def neighbour_day(day: dt.date, step: int) -> dt.date | None:
    """The closest day with games before (-1) or after (1) ``day``."""
    if step < 0:
        return max((d for d in GAME_DAYS if d < day), default=None)
    return min((d for d in GAME_DAYS if d > day), default=None)


def games_on(day: dt.date) -> pd.DataFrame:
    """That day's games in tip-off order, with both scores where they are in."""
    slate = schedule[schedule["game_date"] == day.isoformat()]
    results = games[["game_id", "team_id", "pts", "overtimes"]]
    slate = slate.merge(results.rename(columns={"team_id": "home_id", "pts": "home_pts"}),
                        on=["game_id", "home_id"], how="left")
    return slate.merge(results.drop(columns="overtimes").rename(columns={"team_id": "away_id", "pts": "away_pts"}),
                       on=["game_id", "away_id"], how="left")


def clock_label(when: dt.datetime) -> str:
    return f"{when.hour % 12 or 12}:{when:%M} {'am' if when.hour < 12 else 'pm'}"


def tipoff_label(tipoff_utc: str, viewer_timezone: str | None) -> str:
    """US Eastern tip-off time, plus the viewer's own when that is different."""
    tipoff = dt.datetime.fromisoformat(tipoff_utc)
    eastern = tipoff.astimezone(US_EASTERN)
    label = f"{clock_label(eastern)} ET"
    try:
        local = tipoff.astimezone(ZoneInfo(viewer_timezone)) if viewer_timezone else eastern
    except (ZoneInfoNotFoundError, ValueError):
        local = eastern
    if local.replace(tzinfo=None) != eastern.replace(tzinfo=None):
        label += f" ({local:%a} {clock_label(local)} your time)"
    return label


def score_card(game) -> str:
    """HTML for one game: away team over home team, the winner in bold."""
    played = pd.notna(game["home_pts"])
    rows = ""
    for side, other in (("away", "home"), ("home", "away")):
        row = id_to_row[int(game[f"{side}_id"])]
        won = played and game[f"{side}_pts"] > game[f"{other}_pts"]
        points = int(game[f"{side}_pts"]) if played else ""
        rows += (
            f'<div style="display:flex;align-items:center;gap:8px;font-weight:{700 if won else 400};">'
            f'<span style="width:10px;height:18px;border-radius:2px;border:1px solid #8886;'
            f'background:{row["primary_color"]};"></span>'
            f'<span style="flex:1;">{html.escape(str(row["nickname"]))}</span>'
            f'<span style="font-size:1.15em;">{points}</span></div>'
        )
    return rows


@st.dialog("Box score", width="large")
def box_score_dialog(game_id: int, home_id: int) -> None:
    home = id_to_row[home_id]
    home_games = games_for_team(home_id)
    game = home_games[home_games["game_id"] == game_id].iloc[0]
    st.markdown(f"**{home['full_name']}** · {game_label(game)}")
    show_box_scores(game, home)


def go_to_day(day: dt.date) -> None:
    st.session_state.game_day = day


if "game_day" not in st.session_state:
    st.session_state.game_day = nba_today()

st.title("NBA Stats Map")
day = st.session_state.game_day
st.subheader("Games of the day" if day == nba_today() else f"Games on {day:%A} {day.day} {day:%B %Y}")
before, after = neighbour_day(day, -1), neighbour_day(day, 1)
with st.container(horizontal=True, vertical_alignment="bottom"):
    st.button("← Previous", on_click=go_to_day, args=(before,), disabled=before is None,
              help="The last day with games before this one")
    st.date_input("Day (US Eastern)", key="game_day", min_value=GAME_DAYS[0], max_value=GAME_DAYS[-1],
                  format="DD/MM/YYYY", width=170)
    st.button("Next →", on_click=go_to_day, args=(after,), disabled=after is None,
              help="The next day with games after this one")
    st.button("Today", on_click=go_to_day, args=(nba_today(),), disabled=day == nba_today())

slate = games_on(day)
if slate.empty:
    st.info("No games on this day. Use the arrows to jump to the nearest day with games.")
else:
    waiting = int(slate["home_pts"].isna().sum())
    note = f"{len(slate)} game{'s' if len(slate) != 1 else ''}"
    if waiting:
        note += " · scores appear after the next daily data update"
    st.caption(note)
    CARDS_PER_ROW = 3
    for start in range(0, len(slate), CARDS_PER_ROW):
        columns = st.columns(CARDS_PER_ROW)
        for column, (_, g) in zip(columns, slate.iloc[start:start + CARDS_PER_ROW].iterrows()):
            with column.container(border=True, gap="small"):
                st.markdown(score_card(g), unsafe_allow_html=True)
                if pd.notna(g["home_pts"]):
                    ot = overtime_label(int(g["overtimes"]))
                    st.caption(f"Final{f' ({ot})' if ot else ''} · {g['arena']}")
                    if st.button("Box score", key=f"day_game_{g['game_id']}", width="stretch"):
                        box_score_dialog(int(g["game_id"]), int(g["home_id"]))
                else:
                    started = dt.datetime.fromisoformat(g["tipoff_utc"]) < dt.datetime.now(dt.timezone.utc)
                    when = "Score not in yet" if started else tipoff_label(g["tipoff_utc"], st.context.timezone)
                    st.caption(f"{when} · {g['arena']}")

# ---------------------------------------------------------------------------
# Map
# ---------------------------------------------------------------------------

st.divider()
st.subheader("Team map")
st.caption(
    "All 50 US states + DC coloured by the NBA team that plays there. "
    "Click a state or a team pin to load that team's stats, then drill into a player."
)


def state_style(feature):
    name = feature["properties"]["name"]
    return {
        "fillColor": color_for_state(name),
        "color": "#ffffff",
        "weight": 1.2,
        "fillOpacity": 0.82 if name in state_to_team_ids else 1.0,
        # stable class name per state (also makes e2e tests addressable)
        "className": f"statepath statepath-{feature['properties']['abbr']}",
    }


def hover_style(feature):
    if feature["properties"]["name"] in state_to_team_ids:
        return {"fillOpacity": 1.0, "weight": 2.5}
    return {}


# No basemap tiles: roads, foreign borders and place names only compete with the
# team colours, so the states are drawn on a plain background.
m = folium.Map(
    location=MAP_CENTER,
    zoom_start=MAP_ZOOM,
    tiles=None,
    height=MAP_HEIGHT,
    zoom_snap=0.25,
    min_zoom=3,
    max_zoom=9,
)


class FitToWidth(MacroElement):
    """Show ``bounds`` at any page width, until the user touches the map.

    ``fit_bounds`` runs once, and the iframe may not have its final width by then.
    """

    _template = Template("""
        {% macro script(this, kwargs) %}
        (function (map) {
            var touched = false;
            function fit() {
                if (!touched) { map.fitBounds({{ this.bounds|tojson }}, {animate: false}); }
            }
            ["pointerdown", "wheel", "keydown"].forEach(function (type) {
                map.getContainer().addEventListener(
                    type, function () { touched = true; }, {capture: true, passive: true});
            });
            map.on("resize", fit);
            fit();
        })({{ this._parent.get_name() }});
        {% endmacro %}
    """)

    def __init__(self, bounds):
        super().__init__()
        self._name = "FitToWidth"
        self.bounds = bounds


FitToWidth(MAP_BOUNDS).add_to(m)

MAP_CSS = f"""
<style>
  .leaflet-container {{ background: {MAP_BACKGROUND}; font-family: "Source Sans Pro", system-ui, sans-serif; }}
  /* The browser's focus box around a clicked state; the yellow outline marks it. */
  .leaflet-container path:focus {{ outline: none; }}
  /* Decoration only: clicks must reach the pin or state underneath. */
  .selected-state, .pinlabel, .pinlabel * {{ pointer-events: none !important; }}
  .pinlabel span {{
      position: absolute; white-space: nowrap; line-height: 1;
      font-size: 11px; font-weight: 700; color: #1b2430; background: #fff;
      padding: 2px 4px; border-radius: 4px; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.3);
  }}
  .pinlabel .right {{ left: 11px; top: -8px; }}
  .pinlabel .left {{ right: 11px; top: -8px; }}
  .pinlabel .above {{ bottom: 11px; left: 0; transform: translateX(-50%); }}
  .pinlabel .below {{ top: 11px; left: 0; transform: translateX(-50%); }}
  .pinlabel .selected {{ font-size: 14px; background: {SELECTED_COLOR}; }}
  .pinlabel .selected.right {{ left: 15px; top: -9px; }}
  .pinlabel .selected.left {{ right: 15px; top: -9px; }}
  .pinlabel .selected.above {{ bottom: 15px; }}
  .pinlabel .selected.below {{ top: 15px; }}
  /* On a phone all 30 labels would cover the map; keep only the selected one. */
  @media (max-width: 600px) {{ .pinlabel span:not(.selected) {{ display: none; }} }}
  .leaflet-tooltip {{
      background: #1b2430; color: #fff; border: none; border-radius: 6px;
      padding: 6px 10px; font-size: 13px; box-shadow: 0 2px 10px rgba(0, 0, 0, 0.3);
  }}
  .leaflet-tooltip::before {{ display: none; }}
  .leaflet-bar {{ border: none !important; box-shadow: 0 1px 6px rgba(0, 0, 0, 0.25); }}
</style>
"""
m.get_root().html.add_child(folium.Element(MAP_CSS))

# State polygons — clickable; the feature itself is the click payload.
# No Leaflet popup: popups auto-pan and a large one occludes neighbouring
# features, which blocks clicking a neighbouring state or sibling pin.
for feature in states_geojson["features"]:
    gj = folium.GeoJson(
        feature,
        style_function=lambda _f, s=state_style(feature): s,
        highlight_function=lambda _f, s=hover_style(feature): s,
        tooltip=state_tooltip(feature["properties"]["name"]),
    )
    gj.add_to(m)

# Team pins — one per team at its arena city (fanned out when co-located),
# coloured with the team colour. These are what disambiguate shared states
# (e.g. Lakers vs Clippers in CA). They live in a feature group passed to
# st_folium separately, so selecting or filtering redraws only the pins and the
# user keeps their zoom and pan. The selected team is drawn last, on top.
sel_id = int(st.session_state.selected_team_id)
pins = folium.FeatureGroup(name="Teams")
for feature in states_geojson["features"]:
    if feature["properties"]["name"] == str(id_to_row[sel_id]["state"]):
        folium.GeoJson(
            feature,
            style_function=lambda _f: {
                "fill": False, "color": SELECTED_COLOR, "weight": 3, "className": "selected-state",
            },
        ).add_to(pins)
for _, row in teams.sort_values("team_id", key=lambda ids: ids == sel_id).iterrows():
    tid = int(row["team_id"])
    is_selected = tid == sel_id
    opacity = 1.0 if is_selected or tid in visible_team_ids else 0.25
    position = [row["map_latitude"], row["map_longitude"]]
    folium.CircleMarker(
        location=position,
        radius=PIN_RADIUS_SELECTED if is_selected else PIN_RADIUS,
        color=SELECTED_COLOR if is_selected else "#ffffff",
        weight=3.5 if is_selected else 2,
        fill=True,
        fill_color=str(row["primary_color"]),
        fill_opacity=opacity,
        opacity=opacity,
        tooltip=MARKER_TOOLTIP[tid],
        # stable class name so each pin is addressable (also aids e2e tests)
        class_name=f"nbapin nbapin-{row['abbreviation']}",
    ).add_to(pins)
    side = LABEL_SIDE.get(row["abbreviation"], "right") + (" selected" if is_selected else "")
    folium.Marker(
        location=position,
        icon=folium.DivIcon(
            html=f'<span class="{side}" style="opacity:{opacity}">{row["abbreviation"]}</span>',
            icon_size=(0, 0),
            class_name="pinlabel",
        ),
    ).add_to(pins)

# Legend — a folium.Element on the map's own root html (renders in st_folium).
# Collapsed by default: opened, it covers the California pins on narrow screens.
legend_rows = []
for _, row in teams.sort_values("abbreviation").iterrows():
    n = len(state_to_team_ids.get(str(row["state"]), []))
    extra = f" ×{n}" if n > 1 else ""
    legend_rows.append(
        f'<div style="display:flex;align-items:center;gap:6px;margin:1px 0;">'
        f'<span style="display:inline-block;width:11px;height:11px;'
        f'background:{row["primary_color"]};border:1px solid #888;"></span>'
        f'<span>{row["abbreviation"]}{extra}</span></div>'
    )
legend_html = (
    '<div style="position:absolute;bottom:14px;left:14px;z-index:9999;'
    "background:#fff;color:#1b2430;padding:8px 12px;box-shadow:0 1px 6px rgba(0,0,0,0.25);"
    'border-radius:8px;font-size:11px;line-height:1.15;font-family:sans-serif;'
    'max-height:250px;overflow:auto;">'
    '<details><summary style="cursor:pointer;"><b>Legend — NBA team (state colour)</b></summary>'
    '<div style="display:grid;grid-template-columns:repeat(2,minmax(78px,1fr));gap:0 12px;margin-top:4px;">'
    + "".join(legend_rows)
    + "</div>"
    f'<div style="display:flex;align-items:center;gap:6px;margin-top:5px;border-top:1px solid #ddd;padding-top:4px;">'
    f'<span style="display:inline-block;width:11px;height:11px;background:{NO_TEAM_COLOR};'
    f'border:1px solid #888;"></span><span>No NBA team</span></div>'
    "</details></div>"
)
m.get_root().html.add_child(folium.Element(legend_html))

map_result = st_folium(
    m,
    height=MAP_HEIGHT,
    use_container_width=True,
    feature_group_to_add=pins,
    returned_objects=[
        "last_object_clicked",
        "last_object_clicked_count",
        "last_active_drawing",
    ],
    key="nba_stats_map",
)

# --- handle a map click -----------------------------------------------------
click_count = (map_result or {}).get("last_object_clicked_count") or 0
if click_count != st.session_state._last_click_count:
    st.session_state._last_click_count = click_count
    target = resolve_click_target(map_result)
    if target is not None and target != sel_id:
        select_team(target)
        st.rerun()

st.caption(
    "Tip: California, New York and Texas host several teams — click the "
    "individual pins (LAL/LAC/GSW/SAC, NYK/BKN, DAL/HOU/SAS) to pick one. The LA and "
    "NYC pins are fanned out slightly so both are clickable at this zoom; hover "
    "a pin for its real arena."
)

# ---------------------------------------------------------------------------
# Team page
# ---------------------------------------------------------------------------

team = id_to_row[sel_id]
players_of_team = players[players["team_id"] == sel_id].sort_values("pts", ascending=False)

st.divider()
st.header(f"{team['full_name']} ({team['abbreviation']})")
st.caption(f"{team['arena']} · {team['city']}, {team['state']} · {team['conference']} / {team['division']}")

c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Record", str(team["record"]))
c2.metric("Conference seed", f"{int(team['seed'])}")
c3.metric("PPG", f"{team['ppg']:.1f}")
c4.metric("Opp PPG", f"{team['opp_ppg']:.1f}")
c5.metric("Point diff", f"{team['net_rating']:+.1f}", help="Average points scored minus points allowed per game.")
c6.metric("Last 10", str(team["l10"]))

# The snapshot's ``net_rating`` column is the standings' DiffPointsPG, i.e. a
# per-game point differential, not a per-100-possessions rating: label it so.
# Shooting columns are stored as fractions and formatted as percentages here.
TABLE_FORMAT = {
    **{c: st.column_config.NumberColumn(format="%.1f")
       for c in ("MIN", "PTS", "PPG", "Opp PPG", "REB", "AST", "STL", "BLK")},
    "Diff": st.column_config.NumberColumn(format="%+.1f", help="Point differential per game"),
    "Win%": st.column_config.NumberColumn(format="%.3f"),
    **{c: st.column_config.NumberColumn(format="percent") for c in ("FG%", "3P%", "FT%")},
}

# Scouting-style summary block, generated from the snapshot.
off_rank = int((teams["ppg"] > team["ppg"]).sum() + 1)
def_rank = int((teams["opp_ppg"] < team["opp_ppg"]).sum() + 1)
net_rank = int((teams["net_rating"] > team["net_rating"]).sum() + 1)
three_rank = int((teams["fg3_pct"] > team["fg3_pct"]).sum() + 1)
leader = players_of_team.iloc[0] if not players_of_team.empty else None

summary = [
    f"**{team['full_name']}** are {team['record']} on the season "
    f"(seed {int(team['seed'])} in the {team['conference']}; {team['conf_record']} in conference, "
    f"{team['div_record']} in the {team['division']}).",
    f"The offence puts up {team['ppg']:.1f} points per game ({off_rank} of 30) and concedes "
    f"{team['opp_ppg']:.1f} ({def_rank} of 30), a point differential of "
    f"{team['net_rating']:+.1f} per game ({net_rank} of 30).",
    f"Shooting splits: {team['fg_pct']*100:.1f}% FG, {team['fg3_pct']*100:.1f}% 3P ({three_rank} of 30), "
    f"{team['ft_pct']*100:.1f}% FT. They average {team['reb']:.1f} rebounds and "
    f"{team['ast']:.1f} assists, with {team['stl']:.1f} steals and {team['blk']:.1f} blocks per game.",
    f"Current streak: {team['streak'].replace(' ', '')} (last 10: {team['l10']}).",
]
if leader is not None:
    summary.append(
        f"Leading scorer: **{leader['player_name']}** at {leader['pts']:.1f} PPG over {int(leader['gp'])} games."
    )
st.info("  \n".join(summary))

st.subheader("Team stat line")
team_stat_row = pd.DataFrame(
    [
        {
            "Team": team["full_name"],
            "Conf": team["conference"],
            "Div": team["division"],
            "W": int(team["wins"]),
            "L": int(team["losses"]),
            "Win%": round(float(team["win_pct"]), 3),
            "PPG": team["ppg"],
            "Opp PPG": team["opp_ppg"],
            "Diff": team["net_rating"],
            "REB": team["reb"],
            "AST": team["ast"],
            "STL": team["stl"],
            "BLK": team["blk"],
            "FG%": team["fg_pct"],
            "3P%": team["fg3_pct"],
            "FT%": team["ft_pct"],
        }
    ]
)
st.dataframe(team_stat_row, width="stretch", hide_index=True, column_config=TABLE_FORMAT)

# ---------------------------------------------------------------------------
# Games: results so far, then the team and player box scores for one game
# ---------------------------------------------------------------------------

def open_clicked_game(table_key: str, picker_key: str, game_ids: list[int]) -> None:
    """Point the game picker at the row just clicked in the games table."""
    rows = st.session_state[table_key].selection.rows
    if rows:
        st.session_state[picker_key] = game_ids[rows[0]]


def clear_clicked_game() -> None:
    """Drop the table's row highlight once the picker shows some other game."""
    st.session_state.games_table_epoch += 1  # new widget key -> no selection


if "games_table_epoch" not in st.session_state:
    st.session_state.games_table_epoch = 0

team_games = games_for_team(sel_id)
st.subheader(f"Games — {team['abbreviation']} ({len(team_games)} played)")
if team_games.empty:
    st.info("No games played yet.")
else:
    f1, f2, f3 = st.columns(3)
    # Keyed by team, so the filters start fresh when another team is selected.
    site = f1.selectbox("Home or away", ["All", *sorted(team_games["site"].unique(), reverse=True)],
                        key=f"game_site_{sel_id}")
    result = f2.selectbox("Result", ["All", "Wins", "Losses"], key=f"game_result_{sel_id}")
    opponent = f3.selectbox("Opponent", ["All", *sorted(team_games["opponent"].unique())],
                            key=f"game_opponent_{sel_id}")
    shown = team_games
    if site != "All":
        shown = shown[shown["site"] == site]
    if result != "All":
        shown = shown[shown["result"] == result[0]]
    if opponent != "All":
        shown = shown[shown["opponent"] == opponent]

    if shown.empty:
        st.info("No games match these filters.")
    else:
        wins = int((shown["result"] == "W").sum())
        st.caption(f"Showing {len(shown)} of {len(team_games)} games · {wins}-{len(shown) - wins} "
                   f"· {team['abbreviation']} score first · tick a row to open that game")
        by_id = {int(g["game_id"]): g for _, g in shown.iterrows()}
        picker_key = f"game_select_{sel_id}"
        # Selections are row numbers, so the key changes whenever the rows do.
        table_key = f"games_table_{sel_id}_{site}_{result}_{opponent}_{st.session_state.games_table_epoch}"
        st.dataframe(
            pd.DataFrame({
                "Date": shown["date"],
                "Opponent": shown["opponent"],
                "Site": shown["site"],
                "Result": shown["result"],
                "Score": shown["pts"].astype(str) + "-" + shown["pts_opp"].astype(str),
                "OT": shown["overtimes"].map(overtime_label),
                "Margin": shown["pts"] - shown["pts_opp"],
            }),
            width="stretch", hide_index=True, height=min(320, 38 + 35 * len(shown)),
            key=table_key, selection_mode="single-row",
            on_select=lambda: open_clicked_game(table_key, picker_key, list(by_id)),
            column_config={
                "Date": st.column_config.DateColumn(format="D MMM YYYY"),
                "Margin": st.column_config.NumberColumn(format="%+d"),
            },
        )
        picked_game = st.selectbox("Game details", list(by_id), format_func=lambda i: game_label(by_id[i]),
                                   key=picker_key, on_change=clear_clicked_game)
        game = by_id[picked_game]
        show_box_scores(game, team)

# ---------------------------------------------------------------------------
# Player drill-down
# ---------------------------------------------------------------------------

st.subheader(f"Players — {team['abbreviation']} ({len(players_of_team)} on the season)")
st.caption("Select a player below to see their season averages.")

player_names = players_of_team["player_name"].tolist()
if player_names:
    picked = st.selectbox("Player", player_names, key=f"player_select_{sel_id}")
    prow = players_of_team[players_of_team["player_name"] == picked].iloc[0]
    st.caption(f"Age {int(prow['age'])}")
    player_metrics = [
        ("GP", f"{int(prow['gp'])}"),
        *((label, f"{prow[col]:.1f}") for label, col in
          (("MIN", "min"), ("PTS", "pts"), ("REB", "reb"), ("AST", "ast"), ("STL", "stl"), ("BLK", "blk"))),
        *((label, f"{prow[col] * 100:.1f}") for label, col in
          (("FG%", "fg_pct"), ("3P%", "fg3_pct"), ("FT%", "ft_pct"))),
    ]
    # Two rows of five: ten across truncates the numbers on a laptop screen.
    for start in (0, 5):
        for column, (label, value) in zip(st.columns(5), player_metrics[start:start + 5]):
            column.metric(label, value)

    st.markdown(f"**Roster — season averages ({team['abbreviation']})**")
    roster = players_of_team[
        ["player_name", "age", "gp", "min", "pts", "reb", "ast", "stl", "blk", "fg_pct", "fg3_pct", "ft_pct"]
    ].rename(
        columns={
            "player_name": "Player", "age": "Age", "gp": "GP", "min": "MIN",
            "pts": "PTS", "reb": "REB", "ast": "AST", "stl": "STL", "blk": "BLK",
            "fg_pct": "FG%", "fg3_pct": "3P%", "ft_pct": "FT%",
        }
    )
    st.dataframe(roster, width="stretch", hide_index=True, height=320, column_config=TABLE_FORMAT)
else:
    st.warning("No player rows in the committed snapshot for this team.")

# ---------------------------------------------------------------------------
# Results table (all filtered teams)
# ---------------------------------------------------------------------------

st.divider()
st.subheader(f"Results ({len(filtered_teams)} of {len(teams)} teams)")

view = filtered_teams[
    [
        "full_name", "abbreviation", "conference", "division", "city", "state",
        "record", "seed", "ppg", "opp_ppg", "net_rating", "win_pct",
        "fg_pct", "fg3_pct", "ft_pct", "reb", "ast",
    ]
].rename(
    columns={
        "full_name": "Team", "abbreviation": "Abbr", "conference": "Conf",
        "division": "Div", "city": "City", "state": "State", "record": "Record",
        "seed": "Seed", "ppg": "PPG", "opp_ppg": "Opp PPG", "net_rating": "Diff",
        "win_pct": "Win%", "fg_pct": "FG%", "fg3_pct": "3P%", "ft_pct": "FT%",
        "reb": "REB", "ast": "AST",
    }
).sort_values(["Conf", "Seed"])
if view.empty:
    st.info("No teams match these filters.")
else:
    st.dataframe(view, width="stretch", hide_index=True, height=380, column_config=TABLE_FORMAT)
st.download_button(
    "Download this table (CSV)",
    data=view.to_csv(index=False).encode("utf-8"),
    file_name=f"nba_team_stats_{SEASON_LABEL}.csv",
    mime="text/csv",
    disabled=view.empty,
)

# ---------------------------------------------------------------------------
# Footer
# ---------------------------------------------------------------------------

st.divider()
st.caption(
    "Unofficial app — not affiliated with or endorsed by the NBA. "
    f"Season {SEASON_LABEL} data courtesy of the NBA / stats.nba.com, retrieved via the "
    f"`nba_api` package as a static snapshot on {AS_OF_LABEL}. "
    "US state boundaries: US Census Bureau Cartographic Boundary Files "
    "(cb_2023_us_state_5m), public domain."
)
