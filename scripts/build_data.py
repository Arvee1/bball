"""Build the committed NBA data snapshot for the stats-map app.

Runs ONCE, offline-friendly afterwards. Pulls team stats / standings / player
season averages for the 2026-27 season from stats.nba.com via the ``nba_api``
package, joins them to a hardcoded team -> (city, state, arena, colour) map,
and writes committed files into ``data/``:

    data/nba_teams.csv     30 rows, one per NBA team (+ season stats)
    data/nba_players.csv   one row per player-team for 2026-27 (season averages)
    data/nba_games.csv     one row per team per completed game (box score totals)
    data/nba_player_games.csv  one row per player per completed game
    data/nba_schedule.csv  every regular-season game: date, tip-off, teams, arena
    data/snapshot.json     season and date of the snapshot, shown in the app
    data/us_states.geojson 50 US states + DC, simplified, from the US Census

The app at runtime reads ONLY these files: no network, no API keys.

Usage:
    python scripts/build_data.py [--season 2026-27] [--out data]

Regenerating needs network access to stats.nba.com and these build-only deps:
nba_api, pyshp, shapely (see README "Regenerating the data").
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Hardcoded team -> state / arena / colour map (spec item 3).
# id, abbr, full name, nickname, arena city, US state, arena, lat, lon,
# primary colour, conference, division.
#
# Team ids are the official NBA ids and are byte-identical to
# ``nba_api.stats.static.teams`` (the build asserts this, and that all 30 are
# present). Toronto plays in Canada, so it has no US state: it still gets a
# marker and stats, but colours no polygon.
# ---------------------------------------------------------------------------
TEAM_META = [
    (1610612737, "ATL", "Atlanta Hawks", "Hawks", "Atlanta", "Georgia", "State Farm Arena", 33.7573, -84.3963, "#E03A3E", "East", "Southeast"),
    (1610612751, "BKN", "Brooklyn Nets", "Nets", "Brooklyn", "New York", "Barclays Center", 40.6826, -73.9754, "#000000", "East", "Atlantic"),
    (1610612738, "BOS", "Boston Celtics", "Celtics", "Boston", "Massachusetts", "TD Garden", 42.3662, -71.0621, "#007A33", "East", "Atlantic"),
    (1610612766, "CHA", "Charlotte Hornets", "Hornets", "Charlotte", "North Carolina", "Spectrum Center", 35.2251, -80.8392, "#1D1160", "East", "Southeast"),
    (1610612741, "CHI", "Chicago Bulls", "Bulls", "Chicago", "Illinois", "United Center", 41.8807, -87.6742, "#CE1141", "East", "Central"),
    (1610612739, "CLE", "Cleveland Cavaliers", "Cavaliers", "Cleveland", "Ohio", "Rocket Arena", 41.4965, -81.6882, "#860038", "East", "Central"),
    (1610612742, "DAL", "Dallas Mavericks", "Mavericks", "Dallas", "Texas", "American Airlines Center", 32.7905, -96.8103, "#00538C", "West", "Southwest"),
    (1610612743, "DEN", "Denver Nuggets", "Nuggets", "Denver", "Colorado", "Ball Arena", 39.7487, -105.0077, "#0E2240", "West", "Northwest"),
    (1610612765, "DET", "Detroit Pistons", "Pistons", "Detroit", "Michigan", "Little Caesars Arena", 42.3411, -83.0553, "#C8102E", "East", "Central"),
    (1610612744, "GSW", "Golden State Warriors", "Warriors", "San Francisco", "California", "Chase Center", 37.7680, -122.3877, "#1D428A", "West", "Pacific"),
    (1610612745, "HOU", "Houston Rockets", "Rockets", "Houston", "Texas", "Toyota Center", 29.7508, -95.3621, "#CE1141", "West", "Southwest"),
    (1610612754, "IND", "Indiana Pacers", "Pacers", "Indianapolis", "Indiana", "Gainbridge Fieldhouse", 39.7639, -86.1555, "#002D62", "East", "Central"),
    (1610612746, "LAC", "LA Clippers", "Clippers", "Inglewood", "California", "Intuit Dome", 33.9494, -118.3417, "#C8102E", "West", "Pacific"),
    (1610612747, "LAL", "Los Angeles Lakers", "Lakers", "Los Angeles", "California", "Crypto.com Arena", 34.0430, -118.2673, "#552583", "West", "Pacific"),
    (1610612763, "MEM", "Memphis Grizzlies", "Grizzlies", "Memphis", "Tennessee", "FedExForum", 35.1382, -90.0505, "#5D76A9", "West", "Southwest"),
    (1610612748, "MIA", "Miami Heat", "Heat", "Miami", "Florida", "Kaseya Center", 25.7814, -80.1870, "#98002E", "East", "Southeast"),
    (1610612749, "MIL", "Milwaukee Bucks", "Bucks", "Milwaukee", "Wisconsin", "Fiserv Forum", 43.0451, -87.9170, "#00471B", "East", "Central"),
    (1610612750, "MIN", "Minnesota Timberwolves", "Timberwolves", "Minneapolis", "Minnesota", "Target Center", 44.9795, -93.2761, "#0C2340", "West", "Northwest"),
    (1610612740, "NOP", "New Orleans Pelicans", "Pelicans", "New Orleans", "Louisiana", "Smoothie King Center", 29.9490, -90.0821, "#0C2340", "West", "Southwest"),
    (1610612752, "NYK", "New York Knicks", "Knicks", "New York", "New York", "Madison Square Garden", 40.7505, -73.9934, "#F58426", "East", "Atlantic"),
    (1610612760, "OKC", "Oklahoma City Thunder", "Thunder", "Oklahoma City", "Oklahoma", "Paycom Center", 35.4634, -97.5151, "#007AC1", "West", "Northwest"),
    (1610612753, "ORL", "Orlando Magic", "Magic", "Orlando", "Florida", "Kia Center", 28.5392, -81.3839, "#0077C0", "East", "Southeast"),
    (1610612755, "PHI", "Philadelphia 76ers", "76ers", "Philadelphia", "Pennsylvania", "Xfinity Mobile Arena", 39.9012, -75.1720, "#006BB6", "East", "Atlantic"),
    (1610612756, "PHX", "Phoenix Suns", "Suns", "Phoenix", "Arizona", "Mortgage Matchup Center", 33.4457, -112.0712, "#1D1160", "West", "Pacific"),
    (1610612757, "POR", "Portland Trail Blazers", "Trail Blazers", "Portland", "Oregon", "Moda Center", 45.5316, -122.6668, "#E03A3E", "West", "Northwest"),
    (1610612758, "SAC", "Sacramento Kings", "Kings", "Sacramento", "California", "Golden 1 Center", 38.5802, -121.4996, "#5A2D81", "West", "Pacific"),
    (1610612759, "SAS", "San Antonio Spurs", "Spurs", "San Antonio", "Texas", "Frost Bank Center", 29.4271, -98.4375, "#000000", "West", "Southwest"),
    (1610612761, "TOR", "Toronto Raptors", "Raptors", "Toronto", "Ontario, Canada", "Scotiabank Arena", 43.6435, -79.3791, "#CE1141", "East", "Atlantic"),
    (1610612762, "UTA", "Utah Jazz", "Jazz", "Salt Lake City", "Utah", "Delta Center", 40.7683, -111.9011, "#002B5C", "West", "Northwest"),
    (1610612764, "WAS", "Washington Wizards", "Wizards", "Washington", "District of Columbia", "Capital One Arena", 38.8981, -77.0209, "#002B5C", "East", "Southeast"),
]

# Which team's colour wins when a state hosts several teams (spec item 1).
# Pins disambiguate on the map; this only decides the polygon colour.
PRIMARY_STATE_TEAM = {
    "California": "LAL",
    "New York": "NYK",
    "Texas": "DAL",
}

SEASON = "2026-27"

CENSUS_URL = "https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_state_5m.zip"
CENSUS_LICENCE = "US Census Bureau Cartographic Boundary Files, public domain"

# 50 states + DC. Territories (PR, VI, GU, AS, MP) are dropped.
STATE_FIPS_KEEP = 56  # STATEFP <= 56 keeps 01-56 incl. DC; drops 60/66/69/72/78

STATE_ABBRS = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI",
    "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN",
    "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
    "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA",
    "WV", "WI", "WY",
}


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------------------
# 1. NBA data via nba_api
# ---------------------------------------------------------------------------

def fetch_nba_data(season: str):
    from nba_api.stats.endpoints import (
        leaguedashplayerstats,
        leaguedashteamstats,
        leaguegamelog,
        leaguestandingsv3,
        scheduleleaguev2,
    )
    from nba_api.stats.static import teams as static_teams

    def pull(label, fn, attempts=4):
        last = None
        for i in range(1, attempts + 1):
            try:
                log(f"  pulling {label} (attempt {i}/{attempts}) ...")
                return fn()
            except Exception as exc:  # noqa: BLE001 - retry any transport error
                last = exc
                log(f"    {label} failed: {type(exc).__name__}: {exc}")
                time.sleep(3 * i)
        raise SystemExit(f"could not pull {label} after {attempts} attempts: {last}")

    log("Fetching NBA data from stats.nba.com (season %s) ..." % season)
    team_stats_df = pull(
        "LeagueDashTeamStats",
        lambda: leaguedashteamstats.LeagueDashTeamStats(
            season=season,
            per_mode_detailed="PerGame",
            season_type_all_star="Regular Season",
        ).get_data_frames()[0],
    )
    standings_df = pull(
        "LeagueStandingsV3",
        lambda: leaguestandingsv3.LeagueStandingsV3(
            season=season, season_type="Regular Season"
        ).get_data_frames()[0],
    )
    players_df = pull(
        "LeagueDashPlayerStats",
        lambda: leaguedashplayerstats.LeagueDashPlayerStats(
            season=season,
            per_mode_detailed="PerGame",
            season_type_all_star="Regular Season",
        ).get_data_frames()[0],
    )
    games_df = pull(
        "LeagueGameLog",
        lambda: leaguegamelog.LeagueGameLog(
            season=season,
            season_type_all_star="Regular Season",
            player_or_team_abbreviation="T",
        ).get_data_frames()[0],
    )
    player_games_df = pull(
        "LeagueGameLog (players)",
        lambda: leaguegamelog.LeagueGameLog(
            season=season,
            season_type_all_star="Regular Season",
            player_or_team_abbreviation="P",
        ).get_data_frames()[0],
    )
    schedule_df = pull(
        "ScheduleLeagueV2",
        lambda: scheduleleaguev2.ScheduleLeagueV2(season=season).get_data_frames()[0],
    )
    static = static_teams.get_teams()
    return team_stats_df, standings_df, players_df, games_df, player_games_df, schedule_df, static


def build_teams_table(team_stats_df, standings_df, static):
    import pandas as pd

    meta = pd.DataFrame(
        TEAM_META,
        columns=[
            "team_id", "abbreviation", "full_name", "nickname", "city", "state",
            "arena", "latitude", "longitude", "primary_color", "conference",
            "division",
        ],
    )

    # Sanity: our hardcoded ids/abbrs must match nba_api's static teams exactly.
    static_by_id = {t["id"]: t for t in static}
    missing = set(meta["team_id"]) - set(static_by_id)
    if missing:
        raise SystemExit(f"team ids not in nba_api static teams: {sorted(missing)}")
    for _, row in meta.iterrows():
        api_abbr = static_by_id[row["team_id"]]["abbreviation"]
        if api_abbr != row["abbreviation"]:
            raise SystemExit(
                f"abbr mismatch for {row['team_id']}: {api_abbr} != {row['abbreviation']}"
            )
    log(f"  team map sanity OK: {len(meta)} hardcoded teams == static teams")

    ts = team_stats_df.rename(
        columns={
            "TEAM_ID": "team_id", "GP": "gp", "W": "wins", "L": "losses",
            "W_PCT": "win_pct", "PTS": "ppg", "FG_PCT": "fg_pct",
            "FG3_PCT": "fg3_pct", "FT_PCT": "ft_pct", "REB": "reb",
            "AST": "ast", "STL": "stl", "BLK": "blk", "TOV": "tov",
            "PLUS_MINUS": "plus_minus",
        }
    )[[
        "team_id", "gp", "wins", "losses", "win_pct", "ppg", "fg_pct", "fg3_pct",
        "ft_pct", "reb", "ast", "stl", "blk", "tov", "plus_minus",
    ]]

    st = standings_df.rename(
        columns={
            "TeamID": "team_id", "WINS": "s_wins", "LOSSES": "s_losses",
            "WinPCT": "s_win_pct", "PlayoffRank": "seed", "LeagueRank": "league_rank",
            "PointsPG": "standings_ppg", "OppPointsPG": "opp_ppg",
            "DiffPointsPG": "net_rating", "Record": "record",
            "ConferenceRecord": "conf_record", "DivisionRecord": "div_record",
            "DivisionRank": "div_rank", "L10": "l10",
            "strCurrentStreak": "streak",
        }
    )[[
        "team_id", "seed", "league_rank", "opp_ppg", "net_rating", "record",
        "conf_record", "div_record", "div_rank", "l10", "streak",
    ]]

    out = meta.merge(ts, on="team_id", how="left").merge(st, on="team_id", how="left")

    if len(out) != 30:
        raise SystemExit(f"expected 30 teams, got {len(out)}")
    if out["ppg"].isna().any() or out["record"].isna().any():
        bad = out.loc[out["ppg"].isna() | out["record"].isna(), "abbreviation"].tolist()
        raise SystemExit(f"teams missing stats/standings: {bad}")
    for col in ("ppg", "opp_ppg", "net_rating", "fg_pct", "fg3_pct", "ft_pct"):
        out[col] = out[col].astype(float).round(3)
    out["win_pct"] = out["win_pct"].astype(float).round(3)
    log(f"  teams table: {len(out)} rows, {out['team_id'].nunique()} unique team ids")
    return out


def build_players_table(players_df, teams_table):
    import pandas as pd

    p = players_df.rename(
        columns={
            "PLAYER_ID": "player_id", "PLAYER_NAME": "player_name",
            "TEAM_ID": "team_id", "TEAM_ABBREVIATION": "team_abbreviation",
            "AGE": "age", "GP": "gp", "MIN": "min", "PTS": "pts", "REB": "reb",
            "AST": "ast", "STL": "stl", "BLK": "blk", "FG_PCT": "fg_pct",
            "FG3_PCT": "fg3_pct", "FT_PCT": "ft_pct", "TOV": "tov",
            "OREB": "oreb", "DREB": "dreb",
        }
    )
    keep = [
        "player_id", "player_name", "team_id", "team_abbreviation", "age", "gp",
        "min", "pts", "reb", "ast", "stl", "blk", "fg_pct", "fg3_pct", "ft_pct",
        "tov", "oreb", "dreb",
    ]
    p = p[keep].copy()

    # Drop the league "TOT"/multi-team aggregate rows: keep only rows that join
    # 1:1 to one of the 30 real team ids.
    real_ids = set(teams_table["team_id"].tolist())
    dropped = int((~p["team_id"].isin(real_ids)).sum())
    if dropped:
        log(f"  dropping {dropped} player rows with a non-team id (TOT/aggregate)")
    p = p[p["team_id"].isin(real_ids)].copy()

    joined_ids = set(p["team_id"].unique())
    if joined_ids != real_ids:
        raise SystemExit(
            f"player rows join to {len(joined_ids)} team ids, expected 30 "
            f"(missing: {sorted(real_ids - joined_ids)})"
        )
    for col in ("min", "pts", "reb", "ast", "stl", "blk", "fg_pct", "fg3_pct", "ft_pct"):
        p[col] = p[col].astype(float).round(3)
    p["gp"] = p["gp"].astype(int)
    p["age"] = p["age"].fillna(0).astype(int)
    p = p.sort_values(["team_id", "pts"], ascending=[True, False]).reset_index(drop=True)
    log(f"  players table: {len(p)} rows across {p['team_id'].nunique()} team ids")
    return p


def build_games_table(games_df, teams_table):
    """One row per team per completed game; the opponent's row has the same game_id."""
    g = games_df[games_df["WL"].isin(["W", "L"])].copy()  # drop games in progress
    if not (g.groupby("GAME_ID")["TEAM_ID"].nunique() == 2).all() or g.duplicated(["GAME_ID", "TEAM_ID"]).any():
        raise SystemExit("game log: every game must have exactly two team rows")
    if set(g["TEAM_ID"]) - set(teams_table["team_id"]):
        raise SystemExit("game log: unknown team id")

    pair_sum = g.groupby("GAME_ID")["TEAM_ID"].transform("sum")
    g["opponent_id"] = pair_sum - g["TEAM_ID"]
    # "ATL vs. BOS" is a home game and "ATL @ BOS" an away game. At a neutral
    # site the feed can mark both teams as away.
    away = g["MATCHUP"].str.contains(" @ ", regex=False)
    both_away = away.groupby(g["GAME_ID"]).transform("all")
    g["site"] = away.map({True: "Away", False: "Home"}).mask(both_away, "Neutral")
    # 240 player-minutes in regulation, plus 25 for each overtime.
    g["overtimes"] = ((g["MIN"] - 240) / 25).round().clip(lower=0).astype(int)

    stats = ["PTS", "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "OREB", "DREB",
             "REB", "AST", "STL", "BLK", "TOV", "PF"]
    out = g[["GAME_ID", "GAME_DATE", "TEAM_ID", "opponent_id", "site", "WL", "overtimes", *stats]]
    out = out.rename(columns={"WL": "result"}).rename(columns=str.lower)
    out[[c.lower() for c in stats]] = out[[c.lower() for c in stats]].astype(int)
    out = out.sort_values(["game_date", "game_id", "team_id"]).reset_index(drop=True)

    played = out.groupby("team_id").size().reindex(teams_table["team_id"], fill_value=0)
    behind = teams_table.loc[(played.values != teams_table["gp"].values), "abbreviation"].tolist()
    if behind:
        log(f"  WARNING: game log and team records disagree for {behind}; re-run once games finish")
    log(f"  games table: {out['game_id'].nunique()} games, {out['game_date'].min()} to {out['game_date'].max()}")
    return out


def build_player_games_table(player_games_df, games_table):
    """One row per player per game in ``games_table`` (only players who appeared)."""
    stats = ["MIN", "PTS", "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "OREB", "DREB",
             "REB", "AST", "STL", "BLK", "TOV", "PF", "PLUS_MINUS"]
    p = player_games_df[player_games_df["GAME_ID"].isin(games_table["game_id"])]
    if p.duplicated(["GAME_ID", "PLAYER_ID"]).any():
        raise SystemExit("player game log: a player appears twice in one game")
    out = p[["GAME_ID", "TEAM_ID", "PLAYER_ID", "PLAYER_NAME", *stats]].rename(columns=str.lower)
    out[[c.lower() for c in stats]] = out[[c.lower() for c in stats]].astype(int)
    out = out.sort_values(["game_id", "team_id", "pts", "min", "player_id"],
                          ascending=[True, True, False, False, True]).reset_index(drop=True)

    team_pts = games_table.set_index(["game_id", "team_id"])["pts"]
    player_pts = out.groupby(["game_id", "team_id"])["pts"].sum().reindex(team_pts.index)
    behind = sorted({game_id for game_id, _ in team_pts.index[player_pts != team_pts]})
    if behind:
        log(f"  WARNING: player and team points disagree in games {behind}; re-run later")
    log(f"  player games table: {len(out)} rows across {out['game_id'].nunique()} games")
    return out


def build_schedule_table(schedule_df, games_table, teams_table):
    """One row per regular-season game, played or not. Dates are US Eastern."""
    real_ids = set(teams_table["team_id"])
    s = schedule_df[
        schedule_df["gameId"].str.startswith("002")  # regular season
        & schedule_df["homeTeam_teamId"].isin(real_ids)  # matchups still to be decided have no teams
        & schedule_df["awayTeam_teamId"].isin(real_ids)
    ]
    out = s.rename(columns={
        "gameId": "game_id", "gameDateTimeUTC": "tipoff_utc", "homeTeam_teamId": "home_id",
        "awayTeam_teamId": "away_id", "arenaName": "arena", "arenaCity": "city",
    })
    out["game_date"] = out["gameDateEst"].str[:10]
    out = out[["game_id", "game_date", "tipoff_utc", "home_id", "away_id", "arena", "city"]]
    if out["game_id"].duplicated().any():
        raise SystemExit("schedule: duplicate game ids")
    unknown = sorted(set(games_table["game_id"]) - set(out["game_id"]))
    if unknown:
        raise SystemExit(f"schedule: played games missing from it: {unknown}")
    out = out.sort_values(["game_date", "tipoff_utc", "game_id"]).reset_index(drop=True)
    log(f"  schedule table: {len(out)} games, {out['game_date'].min()} to {out['game_date'].max()}")
    return out


# ---------------------------------------------------------------------------
# 2. US states GeoJSON from the US Census (public domain)
# ---------------------------------------------------------------------------

def fetch_census_zip(dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        log(f"  using cached {dest}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"  downloading {CENSUS_URL}")
    req = urllib.request.Request(CENSUS_URL, headers={"User-Agent": "bball-data-build/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as fh:
        fh.write(resp.read())
    log(f"  saved {dest} ({dest.stat().st_size/1e6:.2f} MB)")
    return dest


def _round_coords(geom, ndigits=4):
    """Round a shapely geometry's coordinates to cut file size."""
    from shapely.geometry import mapping, shape
    d = mapping(geom)
    def rnd(seq):
        return [[round(x, ndigits), round(y, ndigits)] for x, y in seq]
    def walk(g):
        t = g["type"]
        if t == "Polygon":
            g["coordinates"] = [rnd(r) for r in g["coordinates"]]
        elif t == "MultiPolygon":
            g["coordinates"] = [[rnd(r) for r in poly] for poly in g["coordinates"]]
        return g
    return shape(walk(d))


def build_states_geojson(workdir: Path, tolerance: float = 0.01) -> dict:
    import shapefile  # pyshp
    from shapely.geometry import MultiPolygon, Polygon, shape
    from shapely.ops import unary_union
    from shapely.validation import make_valid

    zip_path = fetch_census_zip(workdir / "cb_2023_us_state_5m.zip")
    extract_dir = workdir / "cb_2023_us_state_5m"
    if not extract_dir.exists():
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(extract_dir)
    shp = next(extract_dir.glob("*.shp"))
    log(f"  reading {shp.name}")

    reader = shapefile.Reader(str(shp))
    field_names = [f[0] for f in reader.fields[1:]]
    idx_name = field_names.index("NAME")
    idx_abbr = field_names.index("STUSPS")
    idx_fips = field_names.index("STATEFP")

    features = []
    kept_area = 0.0
    src_area_total = 0.0
    src_points = 0
    for rec in reader.iterShapeRecords():
        abbr = rec.record[idx_abbr]
        if abbr not in STATE_ABBRS:
            continue
        geom = shape(rec.shape.__geo_interface__)
        if not geom.is_valid:
            geom = make_valid(geom)
        geom = unary_union(geom)  # dissolve any interior overlaps -> valid
        if not geom.is_valid:
            geom = make_valid(geom)
        src_area_total += geom.area
        simplified = geom.simplify(tolerance, preserve_topology=True)
        if simplified.is_empty:
            simplified = geom
        # keep only polygonal parts
        if simplified.geom_type == "Polygon":
            simplified = MultiPolygon([simplified])
        if not isinstance(simplified, MultiPolygon) or simplified.is_empty:
            raise SystemExit(f"bad geometry for {abbr}")
        simplified = _round_coords(simplified)
        kept_area += simplified.area
        src_points += sum(len(ring.coords) for poly in simplified.geoms for ring in [poly.exterior, *poly.interiors])
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "name": rec.record[idx_name],
                    "abbr": abbr,
                    "fips": str(rec.record[idx_fips]).zfill(2),
                },
                "geometry": simplified.__geo_interface__,
            }
        )

    if len(features) != 51:
        raise SystemExit(f"expected 51 state features (50 + DC), got {len(features)}")
    features.sort(key=lambda f: f["properties"]["abbr"])
    fc = {"type": "FeatureCollection", "features": features}
    log(
        f"  states geojson: {len(features)} features, {src_points} points, "
        f"area kept {kept_area:.1f} deg^2 vs source {src_area_total:.1f} deg^2 "
        f"({100 * kept_area / src_area_total:.1f}% of source area)"
    )
    return fc


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Build the committed NBA data snapshot")
    ap.add_argument("--season", default=SEASON)
    ap.add_argument("--out", default="data")
    ap.add_argument("--cache", default=".build_cache")
    ap.add_argument("--tolerance", type=float, default=0.004)
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    workdir = Path(args.cache)
    workdir.mkdir(parents=True, exist_ok=True)

    team_stats_df, standings_df, players_df, games_df, player_games_df, schedule_df, static = fetch_nba_data(args.season)
    log("Building teams table ...")
    teams = build_teams_table(team_stats_df, standings_df, static)
    log("Building players table ...")
    players = build_players_table(players_df, teams)
    log("Building games table ...")
    games = build_games_table(games_df, teams)
    log("Building player games table ...")
    player_games = build_player_games_table(player_games_df, games)
    log("Building schedule table ...")
    schedule = build_schedule_table(schedule_df, games, teams)
    log("Building states GeoJSON (US Census, public domain) ...")
    states = build_states_geojson(workdir, tolerance=args.tolerance)

    teams_path = out_dir / "nba_teams.csv"
    players_path = out_dir / "nba_players.csv"
    states_path = out_dir / "us_states.geojson"
    teams.to_csv(teams_path, index=False)
    players.to_csv(players_path, index=False)
    games_path = out_dir / "nba_games.csv"
    games.to_csv(games_path, index=False)
    player_games_path = out_dir / "nba_player_games.csv"
    player_games.to_csv(player_games_path, index=False)
    schedule_path = out_dir / "nba_schedule.csv"
    schedule.to_csv(schedule_path, index=False)
    with states_path.open("w") as fh:
        json.dump(states, fh, separators=(",", ":"))
    snapshot = {"season": args.season, "as_of": dt.date.today().isoformat()}
    (out_dir / "snapshot.json").write_text(json.dumps(snapshot, indent=2) + "\n")

    log("")
    log("WROTE:")
    log(f"  {teams_path}   {teams_path.stat().st_size/1e3:.1f} KB, {len(teams)} teams")
    log(f"  {players_path}   {players_path.stat().st_size/1e3:.1f} KB, {len(players)} player rows")
    log(f"  {games_path}   {games_path.stat().st_size/1e3:.1f} KB, {len(games)} team-game rows")
    log(f"  {player_games_path}   {player_games_path.stat().st_size/1e6:.2f} MB, {len(player_games)} player-game rows")
    log(f"  {schedule_path}   {schedule_path.stat().st_size/1e3:.1f} KB, {len(schedule)} scheduled games")
    log(f"  {states_path}   {states_path.stat().st_size/1e6:.2f} MB, {len(states['features'])} states")

    # final sanity gates (spec verification list)
    assert len(teams) == 30, "team count != 30"
    assert teams["team_id"].nunique() == 30, "unique team ids != 30"
    assert players["team_id"].nunique() == 30, "player->team join != 30 ids"
    assert states_path.stat().st_size < 10 * 1024 * 1024, "geojson >= 10 MB"
    log("")
    log(f"SANITY OK: 30 teams, player rows join to 30 team ids, geojson "
        f"{states_path.stat().st_size/1e6:.2f} MB < 10 MB")
    log(f"US states covered: {sorted({t for t in teams.loc[teams['state'].str.contains(',')==False, 'state']})!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
