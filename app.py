"""NBA Stats Map — a Streamlit + folium app.

Click a state polygon or a team pin on the map to select an NBA team and load
its 2025-26 season stats, then drill down into the roster and pick a player.

Runs fully offline: every number comes from the committed snapshot in ``data/``
(see ``scripts/build_data.py``). No API keys, no runtime network calls.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
TEAMS_CSV = DATA_DIR / "nba_teams.csv"
PLAYERS_CSV = DATA_DIR / "nba_players.csv"
STATES_GEOJSON = DATA_DIR / "us_states.geojson"

SEASON_LABEL = "2025-26"
MAP_HEIGHT = 620          # px — explicit, so the component iframe can be clamped
MAP_WIDTH = 1000          # px — explicit, so layout is deterministic
NO_TEAM_COLOR = "#d9d9d9"
MAP_CENTER = [39.5, -98.35]
MAP_ZOOM = 4

st.set_page_config(
    page_title="NBA Stats Map",
    page_icon="🏀",
    layout="wide",
    initial_sidebar_state="expanded",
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
          border: 1px solid #d0d0d0;
          border-radius: 6px;
      }}
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Data loading (committed snapshot only, cached)
# ---------------------------------------------------------------------------

@st.cache_data(show_spinner=False)
def load_teams() -> pd.DataFrame:
    df = pd.read_csv(TEAMS_CSV)
    df["latitude"] = df["latitude"].astype(float)
    df["longitude"] = df["longitude"].astype(float)
    return df


@st.cache_data(show_spinner=False)
def load_players() -> pd.DataFrame:
    return pd.read_csv(PLAYERS_CSV)


@st.cache_data(show_spinner=False)
def load_states_geojson() -> dict:
    with STATES_GEOJSON.open() as fh:
        return json.load(fh)


teams = load_teams()
players = load_players()
states_geojson = load_states_geojson()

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
    centroid; their popups/tooltips still name the real arena and city. Every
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

# Tooltip text is the click payload returned by st_folium — it also serves as
# the hover label, so it carries the real arena even for fanned-out pins.
MARKER_TOOLTIP = {
    int(r["team_id"]): f"{r['abbreviation']} · {r['full_name']} — {r['arena']}, {r['city']}, {r['state']}"
    for _, r in teams.iterrows()
}
tooltip_to_team_id = {v: k for k, v in MARKER_TOOLTIP.items()}
STATE_TOOLTIP = {f["properties"]["name"]: f["properties"]["name"] for f in states_geojson["features"]}
state_tooltip_to_name = {v: k for k, v in STATE_TOOLTIP.items()}


def primary_team_for_state(state_name: str):
    """Team id whose colour paints this state (None if the state has no team)."""
    if state_name in PRIMARY_STATE_TEAM:
        return abbr_to_id.get(PRIMARY_STATE_TEAM[state_name])
    ids = state_to_team_ids.get(state_name)
    return ids[0] if ids else None


def color_for_state(state_name: str) -> str:
    tid = primary_team_for_state(state_name)
    if tid is None:
        return NO_TEAM_COLOR
    return str(id_to_row[tid]["primary_color"])


def _state_name_from_drawing(payload: dict):
    """State name carried by a GeoJson click, or ``None``.

    A polygon click returns the clicked feature in ``last_active_drawing``. A
    team pin is a Leaflet ``CircleMarker`` whose ``toGeoJSON()`` carries no
    ``properties.name``, so a pin's drawing never resolves to a state here.
    """
    if not payload:
        return None
    drawing = payload.get("last_active_drawing")
    if isinstance(drawing, dict):
        props = drawing.get("properties")
        if isinstance(props, dict):
            name = props.get("name")
            if isinstance(name, str) and name.strip():
                return name.strip()
    return None


def resolve_click_target(payload: dict, *, prev_tooltip=None, prev_state=None):
    """Resolve a st_folium click payload to ``(team_id, signature)``.

    Returns ``(None, None)`` for a click that names no NBA team (a state with
    no team, a map pan, an unchanged repeat payload, ...).

    The two real payload shapes produced by streamlit-folium 0.29.0 are:

    * **team pin** — ``last_object_clicked_tooltip`` holds the pin's tooltip;
      ``last_active_drawing`` is ``None`` or the pin's own ``Point`` feature
      (no ``properties.name``).
    * **state polygon** — ``last_active_drawing`` is the clicked feature and
      ``properties.name`` is the state; ``onLayerClick`` does not propagate a
      folium ``GeoJson`` tooltip, so ``last_object_clicked_tooltip`` is ``None``
      or still the previous pin's label. State selection must therefore key off
      the drawing, never off the (stale) tooltip.

    ``prev_tooltip`` / ``prev_state`` are the values from the last click we
    acted on; they tell a fresh field from a stale one so a freshly clicked
    state is not masked by the pin tooltip that preceded it.
    """
    if not payload:
        return None, None

    raw_tip = payload.get("last_object_clicked_tooltip")
    tooltip = raw_tip.strip() if isinstance(raw_tip, str) else None
    state_name = _state_name_from_drawing(payload)

    tip_is_fresh = bool(tooltip) and tooltip != prev_tooltip
    drawing_is_fresh = bool(state_name) and state_name != prev_state

    # 1. A fresh pin tooltip wins — pins disambiguate shared states.
    if tip_is_fresh and tooltip in tooltip_to_team_id:
        return int(tooltip_to_team_id[tooltip]), f"tip:{tooltip}"

    # 2. A fresh polygon drawing names the state — resolved like the tooltip.
    if drawing_is_fresh and state_name in state_tooltip_to_name:
        target = primary_team_for_state(state_name)
        if target is not None:
            return int(target), f"state:{state_name}"

    # 3. Repeated pin click: the drawing carries no state (a pin's own Point
    #    feature, or nothing at all) and the tooltip is unchanged, so the
    #    tooltip is the only signal left. The signature guard in the caller
    #    stops this from re-firing on every rerun.
    if tooltip and tooltip in tooltip_to_team_id and state_name is None:
        return int(tooltip_to_team_id[tooltip]), f"tip:{tooltip}"

    # 4. Defensive: a state tooltip (streamlit-folium never actually emits one
    #    for a folium GeoJson, but keep the old handler's fallback).
    if tooltip and tooltip in state_tooltip_to_name and state_name is None:
        target = primary_team_for_state(state_tooltip_to_name[tooltip])
        if target is not None:
            return int(target), f"state:{state_tooltip_to_name[tooltip]}"

    return None, None


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

if "selected_team_id" not in st.session_state:
    st.session_state.selected_team_id = int(teams.iloc[0]["team_id"])
if "team_epoch" not in st.session_state:
    st.session_state.team_epoch = 0
# Last click we acted on. ``_last_click_tip`` is the pin tooltip, ``_last_click_state``
# the state from the drawing, and ``_last_click_sig`` the dedupe key — used to
# skip a repeat payload and to tell a fresh click field from a stale one.
if "_last_click_tip" not in st.session_state:
    st.session_state._last_click_tip = None
if "_last_click_state" not in st.session_state:
    st.session_state._last_click_state = None
if "_last_click_sig" not in st.session_state:
    st.session_state._last_click_sig = None


def select_team(team_id: int, *, from_click: bool) -> None:
    """Switch the selected team and force the sidebar widget to follow."""
    if team_id == st.session_state.selected_team_id:
        return
    st.session_state.selected_team_id = int(team_id)
    st.session_state.team_epoch += 1  # new widget key -> selectbox honours index
    if not from_click:
        # let the same map click select again after a manual change
        st.session_state._last_click_tip = None
        st.session_state._last_click_state = None
        st.session_state._last_click_sig = None


# ---------------------------------------------------------------------------
# Sidebar: filters + manual team selector (fallback when a click doesn't land)
# ---------------------------------------------------------------------------

with st.sidebar:
    st.title("🏀 NBA Stats Map")
    st.caption(f"Season {SEASON_LABEL} · committed snapshot")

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
        select_team(int(chosen), from_click=False)

    st.divider()
    st.subheader("Filters")
    conferences = ["All"] + sorted(teams["conference"].unique().tolist())
    conf = st.selectbox("Conference", conferences)
    divisions = ["All"] + sorted(teams["division"].unique().tolist())
    div = st.selectbox("Division", divisions)
    search = st.text_input("Team search", placeholder="e.g. Lakers, BOS, Heat")

    st.divider()
    st.caption(
        "Map pins and the table below respect the filters. Clicking a state "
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
# Map
# ---------------------------------------------------------------------------

st.title("NBA Stats Map")
st.caption(
    "All 50 US states + DC coloured by the NBA team that plays there. "
    "Click a state or a team pin to load that team's stats, then drill into a player."
)


def state_style(feature):
    name = feature["properties"]["name"]
    ids = state_to_team_ids.get(name, [])
    return {
        "fillColor": color_for_state(name),
        "color": "#555555",
        "weight": 1.0,
        "fillOpacity": 0.62 if ids else 0.28,
        "dashArray": "" if ids else "3,3",
        # stable class name per state (also makes e2e tests addressable)
        "className": f"statepath statepath-{feature['properties']['abbr']}",
    }


m = folium.Map(
    location=MAP_CENTER,
    zoom_start=MAP_ZOOM,
    tiles="OpenStreetMap",
    height=MAP_HEIGHT,
    control_scale=True,
)

# State polygons — clickable; the tooltip (state name) is the click payload.
# No Leaflet popup: popups auto-pan and a large one occludes neighbouring
# features, which blocks clicking a neighbouring state or sibling pin.
for feature in states_geojson["features"]:
    name = feature["properties"]["name"]
    ids = state_to_team_ids.get(name, [])
    tooltip = name if ids else f"{name} — no NBA team"
    gj = folium.GeoJson(
        feature,
        style_function=lambda _f, s=state_style(feature): s,
        tooltip=tooltip,
    )
    gj.add_to(m)

# Team pins — one per team at its arena city (fanned out when co-located),
# coloured with the team colour. These are what disambiguate shared states
# (e.g. Lakers vs Clippers in CA). Tooltip = hover label AND click payload.
for _, row in teams.iterrows():
    tid = int(row["team_id"])
    in_filter = tid in visible_team_ids
    colour = str(row["primary_color"])
    folium.CircleMarker(
        location=[row["map_latitude"], row["map_longitude"]],
        radius=7,
        color="#ffffff",
        weight=1.5,
        fill=True,
        fill_color=colour,
        fill_opacity=0.95 if in_filter else 0.35,
        tooltip=MARKER_TOOLTIP[tid],
        # stable class name so each pin is addressable (also aids e2e tests)
        class_name=f"nbapin nbapin-{row['abbreviation']}",
    ).add_to(m)

# Legend — a folium.Element on the map's own root html (renders in st_folium).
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
    '<div style="position:absolute;bottom:26px;left:14px;z-index:9999;'
    "background:rgba(255,255,255,0.94);padding:8px 10px;border:1px solid #999;"
    'border-radius:5px;font-size:11px;line-height:1.15;font-family:sans-serif;'
    'max-height:250px;overflow:auto;">'
    "<b>Legend — NBA team (state colour)</b>"
    '<div style="display:grid;grid-template-columns:repeat(2,minmax(78px,1fr));gap:0 12px;margin-top:4px;">'
    + "".join(legend_rows)
    + "</div>"
    f'<div style="display:flex;align-items:center;gap:6px;margin-top:5px;border-top:1px solid #ddd;padding-top:4px;">'
    f'<span style="display:inline-block;width:11px;height:11px;background:{NO_TEAM_COLOR};'
    f'border:1px dashed #888;"></span><span>No NBA team</span></div>'
    "</div>"
)
m.get_root().html.add_child(folium.Element(legend_html))

map_result = st_folium(
    m,
    height=MAP_HEIGHT,
    width=MAP_WIDTH,
    use_container_width=False,
    returned_objects=[
        "last_object_clicked_tooltip",
        "last_active_drawing",
        "last_clicked",
    ],
    key="nba_stats_map",
)

# --- handle a map click -----------------------------------------------------
# A state polygon click shows up only in ``last_active_drawing`` (a folium
# GeoJson's tooltip is not propagated by st_folium), so both fields are
# requested and ``resolve_click_target`` decides which one carries the click.
target, click_sig = resolve_click_target(
    map_result or {},
    prev_tooltip=st.session_state._last_click_tip,
    prev_state=st.session_state._last_click_state,
)
if click_sig is not None and click_sig != st.session_state._last_click_sig:
    raw_tip = (map_result or {}).get("last_object_clicked_tooltip")
    st.session_state._last_click_sig = click_sig
    if click_sig.startswith("state:"):
        # A polygon click leaves the tooltip untouched (it is still the last
        # pin's label), so keep the remembered pin tooltip and only advance the
        # state — that is what tells a later genuine pin click apart.
        st.session_state._last_click_state = _state_name_from_drawing(map_result or {})
    else:
        st.session_state._last_click_tip = raw_tip.strip() if isinstance(raw_tip, str) else None
        # A pin's drawing carries no state; clear it so re-clicking the state
        # that pin sits in is treated as fresh.
        st.session_state._last_click_state = None
    select_team(int(target), from_click=True)
    st.rerun()

st.caption(
    "Tip: California, New York and Texas host several teams — click the "
    "individual pins (LAL/LAC, NYK/BKN, DAL/HOU/SAS) to pick one. The LA and "
    "NYC pins are fanned out slightly so both are clickable at this zoom; hover "
    "a pin for its real arena."
)

# ---------------------------------------------------------------------------
# Team page
# ---------------------------------------------------------------------------

sel_id = int(st.session_state.selected_team_id)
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
c5.metric("Net rating", f"{team['net_rating']:+.1f}")
c6.metric("Last 10", str(team["l10"]))

# Scouting-style summary block, generated from the snapshot.
off_rank = int((teams["ppg"] > team["ppg"]).sum() + 1)
def_rank = int((teams["opp_ppg"] < team["opp_ppg"]).sum() + 1)
net_rank = int((teams["net_rating"] > team["net_rating"]).sum() + 1)
three_rank = int((teams["fg3_pct"] > team["fg3_pct"]).sum() + 1)
trend = "positive" if float(team["net_rating"]) > 0 else "negative"
leader = players_of_team.iloc[0] if not players_of_team.empty else None

summary = [
    f"**{team['full_name']}** are {team['record']} on the season "
    f"(seed {int(team['seed'])} in the {team['conference']}; {team['conf_record']} in conference, "
    f"{team['div_record']} in the {team['division']}).",
    f"The offence puts up {team['ppg']:.1f} points per game ({off_rank} of 30) and concedes "
    f"{team['opp_ppg']:.1f}, a net rating of {team['net_rating']:+.1f} "
    f"({net_rank} of 30) — a {trend} differential.",
    f"Shooting splits: {team['fg_pct']*100:.1f}% FG, {team['fg3_pct']*100:.1f}% 3P ({three_rank} of 30), "
    f"{team['ft_pct']*100:.1f}% FT. On the glass they average {team['reb']:.1f} rebounds and "
    f"{team['ast']:.1f} assists, with {team['stl']:.1f} steals and {team['blk']:.1f} blocks per game.",
    f"Current streak: {team['streak']} (last 10: {team['l10']}).",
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
            "Net": team["net_rating"],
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
st.dataframe(team_stat_row, width="stretch", hide_index=True)

# ---------------------------------------------------------------------------
# Player drill-down
# ---------------------------------------------------------------------------

st.subheader(f"Players — {team['abbreviation']} ({len(players_of_team)} on the season)")
st.caption("Select a player below to see their 2025-26 season averages.")

player_names = players_of_team["player_name"].tolist()
if player_names:
    picked = st.selectbox("Player", player_names, key=f"player_select_{sel_id}")
    prow = players_of_team[players_of_team["player_name"] == picked].iloc[0]
    p1, p2, p3, p4, p5, p6, p7, p8, p9, p10 = st.columns(10)
    p1.metric("GP", int(prow["gp"]))
    p2.metric("MIN", f"{prow['min']:.1f}")
    p3.metric("PTS", f"{prow['pts']:.1f}")
    p4.metric("REB", f"{prow['reb']:.1f}")
    p5.metric("AST", f"{prow['ast']:.1f}")
    p6.metric("STL", f"{prow['stl']:.1f}")
    p7.metric("BLK", f"{prow['blk']:.1f}")
    p8.metric("FG%", f"{prow['fg_pct']*100:.1f}")
    p9.metric("3P%", f"{prow['fg3_pct']*100:.1f}")
    p10.metric("FT%", f"{prow['ft_pct']*100:.1f}")

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Player": str(prow["player_name"]),
                    "Age": int(prow["age"]),
                    "GP": int(prow["gp"]),
                    "MIN": prow["min"],
                    "PTS": prow["pts"],
                    "REB": prow["reb"],
                    "AST": prow["ast"],
                    "STL": prow["stl"],
                    "BLK": prow["blk"],
                    "FG%": prow["fg_pct"],
                    "3P%": prow["fg3_pct"],
                    "FT%": prow["ft_pct"],
                }
            ]
        ),
        width="stretch",
        hide_index=True,
    )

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
    st.dataframe(roster, width="stretch", hide_index=True, height=320)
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
        "seed": "Seed", "ppg": "PPG", "opp_ppg": "Opp PPG", "net_rating": "Net",
        "win_pct": "Win%", "fg_pct": "FG%", "fg3_pct": "3P%", "ft_pct": "FT%",
        "reb": "REB", "ast": "AST",
    }
).sort_values(["Conf", "Seed"])
st.dataframe(view, width="stretch", hide_index=True, height=380)
st.download_button(
    "Download this table (CSV)",
    data=view.to_csv(index=False).encode("utf-8"),
    file_name=f"nba_team_stats_{SEASON_LABEL}.csv",
    mime="text/csv",
)

# ---------------------------------------------------------------------------
# Footer
# ---------------------------------------------------------------------------

st.divider()
st.caption(
    "Unofficial app — not affiliated with or endorsed by the NBA. "
    f"Season {SEASON_LABEL} data courtesy of the NBA / stats.nba.com, retrieved via the "
    "`nba_api` package and committed as a static snapshot. "
    "US state boundaries: US Census Bureau Cartographic Boundary Files "
    "(cb_2023_us_state_5m), public domain. "
    "Basemap tiles © OpenStreetMap contributors (ODbL)."
)
