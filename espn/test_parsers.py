"""Offline tests for espn/parsers.py, espn/game_parsers.py and espn/clean.py
against the raw answers in fixtures/ (taken 2026-12-05 through the
research commands, untrimmed; the ones over 60 KB are gzipped).

    python -m pytest espn/test_parsers.py -q
"""
import gzip
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from espn import clean, parsers  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$")
CAMEL = re.compile(r"[a-z][A-Z]")


def load(name):
    """A fixture by its name without the extension (.json or .json.gz)."""
    path = os.path.join(FIXTURES, name + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    with gzip.open(path + ".gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def walk(value, path=""):
    """Every (path, key, value) of an answer, nested rows included."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield path, key, item
            yield from walk(item, f"{path}.{key}")
    elif isinstance(value, list):
        for item in value:
            yield from walk(item, path + "[]")


def assert_clean(answer):
    """The rules every answer keeps: snake_case keys, no `url` / tracking
    keys, no empty texts, colours with their #, dates in ISO 8601 UTC."""
    for path, key, value in walk(answer):
        where = f"{path}.{key}"
        assert not CAMEL.search(key), where
        assert key not in ("url", "href", "uid", "guid", "$ref", "tracking_id", "email", "twitter_user_name"), where
        assert "__" not in key, where
        if isinstance(value, str):
            assert value.strip() == value and value.lower() not in ("", "-", "--", "n/a", "null", "undefined", "none"), (where, value)
            if key in ("color", "alternate_color", "note_color"):
                assert value.startswith("#"), (where, value)
            if key in ("date", "end_date", "start_date", "published", "last_modified", "return_date", "date_of_birth"):
                assert ISO.match(value), (where, value)


# ---- clean.py: the helpers every parser shares ---------------------------------------------

def test_snake_reads_the_sites_stat_and_key_names():
    assert [clean.snake(name) for name in ("avgPoints", "gamesPlayed", "OTLosses", "vs. Div", "L10", "homeAway")] == [
        "avg_points", "games_played", "ot_losses", "vs_div", "l10", "home_away"]


def test_text_turns_the_sites_placeholders_into_none():
    assert [clean.text(value) for value in ("", "-", "--", " x ", "None", "n/a", None)] == [None, None, None, "x", None, None, None]
    assert clean.text("tbd") == "tbd"                      # a real value on a schedule


def test_text_makes_the_padded_names_of_older_games_one_spaced():
    assert clean.text("New York             Yankees") == "New York Yankees"         # the 2001 World Series, as the site sends it
    assert clean.team_ref({"id": "10", "displayName": "Arizona              Diamondbacks"})["name"] == "Arizona Diamondbacks"
    assert clean.text("first line\nsecond  line") == "first line\nsecond line"   # line breaks stay


def test_number_reads_numbers_written_as_text_only():
    assert [clean.number(value) for value in ("12", "12.5", "1,234", "-3", "+5", ".5")] == [12, 12.5, 1234, -3, 5, 0.5]
    assert [clean.number(value) for value in ("abc", "", None, "12-3", "50%", True)] == [None] * 6
    assert clean.integer("12.0") == 12 and clean.integer("x") is None


def test_stat_keeps_records_and_streaks_as_text():
    assert [clean.stat(value) for value in ("12", "0.750", ".750", "1,234")] == [12, 0.75, 0.75, 1234]
    assert [clean.stat(value) for value in ("L1", "18-6", "6' 5\"", "-")] == ["L1", "18-6", "6' 5\"", None]


def test_iso_writes_dates_to_the_second_in_utc():
    assert clean.iso("2026-12-05T01:32Z") == "2026-12-05T01:32:00Z"
    assert clean.iso("2026-12-05T01:32:10.000Z") == "2026-12-05T01:32:10Z"
    assert clean.iso("2026-12-05T08:02:53+00:00") == "2026-12-05T08:02:53Z"
    assert clean.iso("2026-12-05") == "2026-12-05"
    assert clean.iso("x") is None and clean.iso(None) is None
    assert clean.us_date("12/30/1984") == "1984-12-30" and clean.us_date("x") is None


def test_color_gets_its_hash_and_is_never_read_as_a_number():
    assert [clean.color(value) for value in ("000000", "c8102e", "#fff", None, "")] == ["#000000", "#c8102e", "#fff", None, None]


def test_plain_reads_html_and_entities():
    assert clean.plain("<p>a <b>b</b></p>") == "a b"
    assert clean.plain("a &amp; b") == "a & b" and clean.plain("it&#39;s") == "it's"
    assert clean.plain("Q&A; x") == "Q&A; x" and clean.plain("") is None


def test_tidy_normalizes_whatever_else_the_site_sends():
    tidy = clean.tidy({"displayName": "X", "isActive": True, "href": "https://a", "uid": "s:1", "color": "ffffff",
                       "nested": {"homeAway": "home", "url": "/nba/x", "id": "007", "value": "12", "date": "2026-12-05T01:32Z",
                                  "text": "<b>hi</b>", "empty": "-", "list": [{"shortName": "a", "$ref": "x"}]}})
    assert tidy == {"display_name": "X", "is_active": True, "link": "https://a", "color": "#ffffff",
                    "nested": {"home_away": "home", "link": "https://www.espn.com/nba/x", "id": "007", "value": "12",
                               "date": "2026-12-05T01:32:00Z", "text": "hi", "empty": None, "list": [{"short_name": "a"}]}}


def test_team_ref_composes_a_full_name_from_place_and_nickname():
    team = clean.team_ref({"id": 61, "location": "Georgia", "name": "Bulldogs", "nickname": "Georgia", "color": "ba0c2f"})
    assert (team["id"], team["name"], team["short_name"], team["nickname"], team["color"]) == (
        "61", "Georgia Bulldogs", "Bulldogs", "Bulldogs", "#ba0c2f")
    assert clean.team_ref({"id": "359", "location": "Arsenal", "name": "Arsenal"})["name"] == "Arsenal"
    assert clean.team_ref({"displayName": "Los Angeles Lakers", "name": "Lakers", "location": "Los Angeles"})["name"] == "Los Angeles Lakers"
    assert clean.team_ref(None) is None and clean.team_ref({}) is None


def test_athlete_ref_reads_the_id_from_the_player_link_when_none_is_sent():
    athlete = clean.athlete_ref({"displayName": "Luguentz Dort", "links": [
        {"rel": ["playercard", "desktop", "athlete"], "href": "https://www.espn.com/nba/player/_/id/4397020/luguentz-dort"}]})
    assert athlete["id"] == "4397020" and athlete["link"].endswith("/id/4397020/luguentz-dort")
    assert clean.athlete_ref({"id": 7, "displayName": "X"})["id"] == "7"
    assert clean.athlete_ref({}) is None


# ---- leagues/list, leagues/seasons -----------------------------------------------------------

def test_leagues_of_a_sport():
    rows = parsers.parse_leagues(load("leagues_dropdown_basketball"), "basketball")
    assert len(rows) == 15
    by_slug = {row["slug"]: row for row in rows}
    assert {"nba", "wnba", "mens-college-basketball", "fiba"} <= set(by_slug)
    assert by_slug["nba"]["abbreviation"] == "NBA" and by_slug["nba"]["sport"] == "basketball"
    assert by_slug["nba"]["link"].startswith("https://www.espn.com/")
    assert_clean(rows)


def test_cricket_leagues_carry_their_numeric_slug_and_a_series_without_one_is_left_out():
    raw = load("leagues_dropdown_cricket")
    rows = parsers.parse_leagues(raw, "cricket")
    assert len(rows) == 459 and all(row["slug"] for row in rows)
    assert rows[0]["slug"] == "24619" and rows[0]["id"] == "24619"
    assert len(rows) < len(raw["leagues"])                  # the site lists some series it has no slug for
    assert parsers.parse_leagues({}, "cricket") == []


def test_seasons_newest_first_with_their_parts():
    seasons = parsers.parse_seasons(load("seasons_nba"))
    assert seasons["count"] == 81 == len(seasons["seasons"])
    first = seasons["seasons"][0]
    assert (first["year"], first["name"], first["start_date"]) == (2027, "2026-27", "2026-09-30T07:00:00Z")
    assert len(first["types"]) == 5 and {"regular", "postseason"} <= {part["type"] for part in first["types"]}
    assert_clean(seasons)


# ---- leagues/standings ---------------------------------------------------------------------

def test_standings_by_division_nest_under_their_conference():
    table = parsers.parse_standings(load("st_nba_level_3"))
    assert table["season"]["year"] == 2027 and table["season"]["type"] == "regular"
    assert table["league"] == {"id": "46", "name": "National Basketball Association", "abbreviation": "NBA"}     # 7 is its group
    assert [(g["name"], len(g["entries"]), [(d["name"], len(d["entries"])) for d in g["groups"]]) for g in table["groups"]][0] == (
        "Eastern Conference", 0, [("Atlantic", 5), ("Central", 5), ("Southeast", 5)])
    entry = table["groups"][0]["groups"][0]["entries"][0]
    assert entry["rank"] == 1 and entry["team"]["abbreviation"] == "PHI"
    atlantic = table["groups"][0]["groups"][0]["entries"]                    # the rank is the place in the division,
    assert [(e["team"]["abbreviation"], e["rank"], e["stats"]["playoff_seed"]) for e in atlantic] == [      # not the conference seed
        ("PHI", 1, 1), ("BOS", 2, 5), ("NY", 3, 6), ("TOR", 4, 9), ("BKN", 5, 13)]
    assert entry["stats"]["wins"] == 18 and entry["stats"]["losses"] == 6 and entry["stats"]["win_percent"] == 0.75
    assert entry["stats"]["streak"] == "L1" and entry["stats"]["home"] == "10-3"         # a record stays text
    legend = {column["key"]: column for column in table["columns"]}
    assert legend["avg_points_against"]["label"] == "OPP PPG" and set(entry["stats"]) <= set(legend)
    assert_clean(table)


def test_standings_by_conference_and_for_the_nfl():
    by_conference = parsers.parse_standings(load("st_nba2_sort_playoffseed_asc"))
    assert [(g["name"], len(g["entries"]), len(g["groups"])) for g in by_conference["groups"]] == [
        ("Eastern Conference", 15, 0), ("Western Conference", 15, 0)]
    nfl = parsers.parse_standings(load("standings_nfl"))
    assert [len(g["entries"]) for g in nfl["groups"]] == [16, 16]
    assert [[e["rank"] for e in g["entries"]] for g in nfl["groups"]] == [list(range(1, 17))] * 2      # a conference: its seeds
    assert all(e["rank"] == e["stats"]["playoff_seed"] for g in nfl["groups"] for e in g["entries"])
    assert all(entry["team"]["id"] for group in nfl["groups"] for entry in group["entries"])


def test_soccer_standings_carry_the_zone_note_and_its_colour():
    table = parsers.parse_standings(load("standings_eng_1"))
    entry = table["groups"][0]["entries"][0]
    assert entry["team"]["name"] == "Arsenal" and entry["stats"]["points"] == 30 and entry["stats"]["overall"] == "9-3-1"
    assert entry["note"] == "Champions League" and entry["note_color"] == "#81D6AC"
    assert len(table["groups"][0]["entries"]) == 20
    assert table["league"]["id"] == "700"                    # the league's id; the answer's own `id` (23) is its group
    assert table["season"]["year"] == 2026 and table["season"]["type"] is None      # soccer's part 1 is the whole season
    assert_clean(table)


def test_racing_standings_rank_athletes_then_constructors():
    table = parsers.parse_standings(load("standings_f1"))
    assert [(group["name"], len(group["entries"])) for group in table["groups"]][0] == ("Driver Standings", 25)
    entry = table["groups"][0]["entries"][0]
    assert entry["team"] is None and entry["athlete"]["name"] == "Kimi Antonelli" and entry["athlete"]["country"] == "Italy"
    assert entry["stats"]["championship_pts"] == 427
    assert table["season"]["type"] == "regular" and table["league"]["id"] is None
    assert len(table["groups"]) == 2


def test_standings_of_a_league_without_a_table_are_empty():
    table = parsers.parse_standings(load("standings_notfound"))
    assert table["groups"] == [] and table["columns"] == [] and table["season"]["year"] is None
    assert parsers.parse_standings({})["groups"] == []


# ---- leagues/teams, leaders, statistics tables -------------------------------------------------

def test_teams_of_a_league_and_a_page_past_the_end():
    teams = parsers.parse_teams(load("teams_nba"))
    assert teams["league"]["slug"] == "nba" and len(teams["teams"]) == 30
    hawks = teams["teams"][0]
    assert (hawks["id"], hawks["name"], hawks["abbreviation"], hawks["color"], hawks["slug"]) == (
        "1", "Atlanta Hawks", "ATL", "#c8102e", "atlanta-hawks")
    assert hawks["link"] == "https://www.espn.com/nba/team/_/name/atl/atlanta-hawks"
    assert_clean(teams)
    assert parsers.parse_teams(load("teams_cfb_l50_page_20"))["teams"] == []


def test_leaders_by_category():
    leaders = parsers.parse_leaders(load("ld_nba_limit_3"))
    assert len(leaders["categories"]) == 16
    points = leaders["categories"][0]
    assert (points["key"], points["name"], points["abbreviation"]) == ("points_per_game", "Points Per Game", "PTS")
    assert len(points["leaders"]) == 3 and points["leaders"][0]["athlete"]["id"]
    assert isinstance(points["leaders"][0]["value"], (int, float))
    assert_clean(leaders)


def test_soccer_leaders_come_from_the_statistics_call():
    leaders = parsers.parse_soccer_leaders(load("statistics_eng_1"))
    assert leaders["league"]["slug"] == "eng.1"
    assert [(c["key"], c["name"], len(c["leaders"])) for c in leaders["categories"]][0] == ("goals_leaders", "Goals", 50)
    assert leaders["categories"][0]["leaders"][0]["athlete"]["name"]
    assert_clean(leaders)


def test_player_table_rows_and_pages():
    table = parsers.parse_player_table(load("by_nba_page_1"))
    assert table["pagination"] == {"page": 1, "items_per_page": 50, "total_pages": 7, "total_count": 315}
    assert len(table["players"]) == 50 and len(table["columns"]) == 37
    first = table["players"][0]
    assert first["rank"] == 1 and first["athlete"]["name"] == "Luka Doncic" and first["team"]["abbreviation"] == "LAL"
    assert set(first["stats"]) == {"general", "offensive", "defensive"}
    assert isinstance(first["stats"]["offensive"]["avg_points"], (int, float))
    assert {(column["group"], column["key"]) for column in table["columns"]} >= {("offensive", "avg_points")}
    assert_clean(table)
    past = parsers.parse_player_table(load("by_nba_page_9"))
    assert past["players"] == [] and past["pagination"]["page"] == 9 and past["pagination"]["total_count"] == 315


def test_team_table():
    table = parsers.parse_team_table(load("byteam_nba"))
    assert len(table["teams"]) == 30 and len(table["columns"]) == 72
    assert table["teams"][0]["team"]["id"] and isinstance(table["teams"][0]["stats"], dict)
    assert_clean(table)
    assert parsers.parse_team_table({})["teams"] == []


def test_positions_are_the_groups_a_player_table_filters_by():
    assert parsers.parse_positions(load("positions_nba")) == {
        "g": "3", "guard": "3", "gf": "4", "guard-forward": "4", "f": "7", "forward": "7", "c": "9", "center": "9"}
    assert parsers.parse_positions([]) == {} and parsers.parse_positions(None) == {}


# ---- injuries, transactions, rankings, odds ---------------------------------------------------

def test_injuries_carry_the_player_the_team_and_both_comments():
    report = parsers.parse_injuries(load("injuries_nba"), long_notes=True)
    assert report["count"] == 100 == len(report["injuries"])
    row = report["injuries"][0]
    assert (row["id"], row["status"], row["status_code"], row["date"]) == ("542387", "Out", "O", "2026-12-05T01:32:00Z")
    assert row["athlete"]["id"] == "4397020" and row["athlete"]["name"] == "Luguentz Dort"       # the id is read from the link
    assert all(item["athlete"]["id"] for item in report["injuries"])
    assert row["team"]["abbreviation"] == "ATL"
    assert row["short_comment"].startswith("Dort (shoulder)") and row["long_comment"].startswith("Dort will end his evening")
    assert_clean(report)


def test_the_long_injury_comment_is_left_out_when_the_switch_is_off():
    report = parsers.parse_injuries(load("injuries_nba"), long_notes=False)
    assert all(row["long_comment"] is None for row in report["injuries"])
    assert report["injuries"][0]["short_comment"].startswith("Dort (shoulder)")
    # the player's own notes carry the same long text: they are left out of every row
    assert "Dort will end his evening" not in json.dumps(report)
    assert all("notes" not in row["athlete"] for row in report["injuries"])


def test_injuries_of_one_team_and_of_a_league_that_reports_none():
    assert parsers.parse_injuries(load("inj_nba_team_13"))["count"] == 1
    none = parsers.parse_injuries(load("injuries_eng_1"))
    assert none["count"] == 0 and none["injuries"] == []


def test_transactions_and_a_page_past_the_end():
    page = parsers.parse_transactions(load("tx_nba_page_2"))
    assert page["pagination"] == {"page": 2, "items_per_page": 25, "total_pages": 19, "total_count": 453}
    first = page["transactions"][0]
    assert first["date"] == "2026-11-01T07:00:00Z" and first["team"]["abbreviation"] == "CHA"
    assert first["description"].startswith("Exercised the third-year team options")
    assert_clean(page)
    past = parsers.parse_transactions(load("tx_nba_page_99999"))
    assert past["transactions"] == [] and past["pagination"]["total_count"] == 453


def test_college_rankings_by_poll():
    rankings = parsers.parse_rankings(load("rk_cfb_seasons_without"))
    assert len(rankings["rankings"]) == 3
    assert rankings["latest_week"] == 14 and rankings["weeks"] == list(range(1, 15))     # the site's {display, week, type} rows
    poll = rankings["rankings"][0]
    assert (poll["name"], poll["short_name"], poll["type"], poll["week"]) == ("Playoff Committee Rankings", "CFP Rankings", "cfp", 14)
    assert len(poll["ranks"]) == 25 and len(poll["dropped_out"]) == 3
    top = poll["ranks"][0]
    assert top["rank"] == 1 and top["record"] == "11-1" and top["team"]["name"] == "Georgia Bulldogs"
    assert top["team"]["location"] == "Georgia" and top["team"]["color"] == "#ba0c2f"
    assert_clean(rankings)


def test_tennis_rankings_rank_players():
    rankings = parsers.parse_rankings(load("rankings_atp"))
    top = rankings["rankings"][0]["ranks"][0]
    assert top["rank"] == 1 and top["points"] == 10350 and top["team"] is None
    athlete = top["athlete"]
    assert (athlete["id"], athlete["name"], athlete["short_name"], athlete["country"]) == ("2375", "Alexander Zverev", "A. Zverev", "Germany")
    assert athlete["flag"].endswith("/ger.png")
    assert rankings["rankings"][0]["last_updated"] == "2026-11-26T08:00:00Z"
    assert_clean(rankings)


def test_mma_rankings_by_division_with_a_readable_headline():
    rankings = parsers.parse_rankings(load("rankings_ufc"))
    first = rankings["rankings"][0]
    assert first["name"] == "Men's Pound for Pound Rankings" and first["type"] == "pound-for-pound"
    assert first["headline"].startswith("ESPN's pound-for-pound rankings") and "%" not in first["headline"]
    assert first["ranks"][0]["athlete"]["name"] == "Kamaru Usman" and first["ranks"][0]["record"] == "21-5-0"
    assert first["gender"] == "MALE"


def test_league_odds_one_row_per_game_and_no_futures():
    odds = parsers.parse_league_odds(load("lg_odds_dates_without"))
    assert odds["provider"] == "DraftKings" and odds["count"] == 13 == len(odds["games"])
    game = odds["games"][0]
    assert list(game) == ["id", "name", "short_name", "date", "link", "status", "competitors", "odds"]
    assert (game["id"], game["name"], game["date"]) == ("401909452", "Boston Celtics at Detroit Pistons", "2026-12-06T00:30:00Z")
    assert all(row["id"] and row["odds"] for row in odds["games"])
    assert "futures" not in odds
    assert parsers.parse_league_odds({}) == {"provider": None, "count": 0, "games": []}


# ---- games/list ----------------------------------------------------------------------------

def test_scoreboard_of_a_day():
    board = parsers.parse_scoreboard(load("scoreboard_nba_20261203"))
    assert board["league"]["slug"] == "nba" and len(board["games"]) == 3
    game = board["games"][0]
    assert (game["id"], game["name"], game["date"]) == ("401910086", "Washington Wizards at Miami Heat", "2026-12-04T00:30:00Z")
    assert game["status"]["state"] == "final" and game["status"]["is_completed"] is True
    assert game["venue"]["name"] == "Kaseya Center" and game["competitions"] == []
    home = game["competitors"][0]
    assert (home["home_away"], home["team"]["name"], home["score"], home["is_winner"], home["record"]) == (
        "home", "Miami Heat", 125, True, "14-7")
    assert home["line_scores"] and home["leaders"]
    assert parsers.game_state(game) == "final"
    assert game["headlines"][0]["headline"].startswith("Heat erase 16-point deficit") and game["broadcasts"] == ["MNMT"]
    assert game["broadcast_details"] == [{"name": "MNMT", "type": "TV", "market": "Away", "language": "en", "region": "us"}]
    calendar = board["calendar"]                             # the date picker: every day of the season with games
    assert len(calendar["days"]) == 177 and calendar["days"][0] == "2026-10-03" and calendar["sections"] == []
    assert_clean(board)


def test_scoreboard_of_a_day_without_games_and_of_an_nfl_week():
    assert parsers.parse_scoreboard(load("sb_nba_dates_dates_20270415"))["games"] == []
    week = parsers.parse_scoreboard(load("sb_nfl_week"))
    assert week["week"] == 5 and len(week["games"]) == 15
    assert week["games"][0]["name"] == "Tampa Bay Buccaneers at Dallas Cowboys" and week["games"][0]["week"] == 5
    assert [team["name"] for team in week["teams_on_bye"]][0] == "Kansas City Chiefs"
    sections = week["calendar"]["sections"]
    assert [(part["label"], part["season_type"], len(part["weeks"])) for part in sections] == [
        ("Preseason", "preseason", 4), ("Regular Season", "regular", 18), ("Postseason", "postseason", 4), ("Off Season", "offseason", 0)]
    assert sections[1]["weeks"][0] == {"week": 1, "label": "Week 1", "detail": "Sep 6-15",
                                       "start_date": "2026-09-06T07:00:00Z", "end_date": "2026-09-16T06:59:00Z"}


def test_soccer_scoreboard_carries_form():
    board = parsers.parse_scoreboard(load("scoreboard_eng_1_20261128"))
    game = board["games"][0]
    assert game["id"] == "401879227"
    assert (game["venue"]["id"], game["venue"]["name"], game["venue"]["city"], game["venue"]["country"]) == (
        "190", "Elland Road", "Leeds", "England")         # the contest's venue: the event's own carries the name alone
    home = game["competitors"][0]
    assert (home["team"]["name"], home["score"], home["form"], home["record"]) == ("Leeds United", 3, "LWWWL", "5-5-2")


def test_baseball_scoreboard_carries_hits_errors_and_probables():
    board = parsers.parse_scoreboard(load("scoreboard_mlb_20260915"))
    assert len(board["games"]) == 15
    home = board["games"][0]["competitors"][0]
    assert (home["team"]["name"], home["score"], home["hits"], home["errors"]) == ("Tampa Bay Rays", 2, 6, 0)
    assert "probables" in home
    winner = board["games"][0]["featured_athletes"][0]
    assert (winner["role"], winner["role_code"], winner["athlete"]["name"], winner["team_id"]) == ("Winning Pitcher", "WP", "Bryan Baker", "30")
    assert winner["statistics"] == {"saves": 40, "losses": 2, "wins": 3, "era": 1.52, "errors": 1}
    assert {"name": "MLB.TV", "type": "Streaming", "market": "National", "language": "en", "region": "us"} in board["games"][0]["broadcast_details"]


def test_tennis_scoreboard_is_one_tournament_with_a_match_per_competition():
    board = parsers.parse_scoreboard(load("scoreboard_atp_20261115"))
    tournament = board["games"][0]
    assert (tournament["id"], tournament["name"]) == ("339-2026", "Nitto ATP Finals")
    assert tournament["draws"] == ["Men's Doubles", "Men's Singles"] and tournament["competitors"] == []
    assert len(tournament["competitions"]) == 30
    match = tournament["competitions"][0]
    assert match["draw"] == "Men's Doubles" and match["round"] == "Group Stage" and len(match["competitors"]) == 2
    assert_clean(board)


def test_golf_scoreboard_is_one_tournament_with_the_field():
    board = parsers.parse_scoreboard(load("scoreboard_pga_20261122"))
    tournament = board["games"][0]
    assert (tournament["id"], tournament["name"]) == ("401850981", "The RSM Classic")
    assert len(tournament["competitors"]) == 147
    leader = tournament["competitors"][0]
    assert leader["athlete"]["name"] == "Marco Penge" and leader["score"] == -16 and leader["team"] is None
    assert [(row["period"], row["value"]) for row in leader["line_scores"][:5]] == [(1, -4), (2, -5), (3, -2), (4, -5), (5, None)]
    out = next(c for c in tournament["competitors"] if c["athlete"]["name"] == "Camilo Villegas")
    assert [row["value"] for row in out["line_scores"]] == [5, None]          # a round not played is printed '-': no 0
    events = board["calendar"]["events"]                    # the season's tournaments, each an id games/details takes
    assert len(events) == 49 and events[0] == {"id": "401811927", "name": "The Sentry", "start_date": "2026-01-08T08:00:00Z",
                                               "end_date": "2026-01-11T08:00:00Z"}


def test_mma_scoreboard_is_one_card_with_a_fight_per_competition():
    board = parsers.parse_scoreboard(load("scoreboard_ufc_20261114"))
    card = board["games"][0]
    assert card["name"] == "UFC 334: Gane vs. Hokit" and card["venue"]["name"] == "Madison Square Garden"
    assert len(card["competitions"]) == 13
    fight = card["competitions"][0]
    assert fight["type"] == "Lightweight" and fight["competitors"][0]["athlete"]["name"] == "Evan Elder"
    assert fight["competitors"][0]["id"] == "5037883" and fight["competitors"][0]["record"] == "11-2-0"
    assert len(board["calendar"]["events"]) == 53 and board["calendar"]["events"][0]["id"] == "600057024"


def test_racing_scoreboard_is_one_weekend_with_a_session_per_competition():
    board = parsers.parse_scoreboard(load("scoreboard_f1_today"))
    weekend = board["games"][0]
    assert weekend["name"] == "Etihad Airways Abu Dhabi Grand Prix" and weekend["venue"]["name"] == "Yas Marina Circuit"
    assert [session["type"] for session in weekend["competitions"]][0] == "FP1" and len(weekend["competitions"]) == 5
    assert weekend["competitions"][0]["competitors"][0]["athlete"]["name"] == "Max Verstappen"
    races = board["calendar"]["events"]
    assert len(races) == 25 and (races[0]["id"], races[0]["name"]) == ("600057427", "Qatar Airways Australian Grand Prix")


@pytest.mark.parametrize("name, event_id, title, competitions", [
    ("event_atp_339-2026", "339-2026", "Nitto ATP Finals", 30),
    ("event_f1_600057451", "600057451", "Etihad Airways Abu Dhabi Grand Prix", 5),
    ("event_ufc_600061400", "600061400", "UFC 334: Gane vs. Hokit", 13),
])
def test_one_event_of_a_sport_without_game_summaries(name, event_id, title, competitions):
    event = parsers.parse_event(load(name))
    assert (event["id"], event["name"], event["status"]["state"]) == (event_id, title, "final")
    assert len(event["competitions"]) == competitions and event["competitors"] == []
    assert_clean(event)


# ---- one game: the six views of a summary --------------------------------------------------------

SUMMARIES = [
    # fixture, id, name, (home, home score, away, away score), plays, drives, commentary, lineups, win probability
    ("summary_nba_401909450", "401909450", "Philadelphia 76ers at Atlanta Hawks", ("ATL", 107, "PHI", 98), 444, 0, 0, 0, 444),
    ("summary_nfl_401873087", "401873087", "New Orleans Saints at Cincinnati Bengals", ("CIN", 19, "NO", 9), 182, 18, 0, 0, 183),
    ("summary_college_football_401856760", "401856760", "Georgia Tech Yellow Jackets at Georgia Bulldogs", ("UGA", 63, "GT", 0),
     158, 21, 0, 0, 159),
    ("summary_eng_1_401879227", "401879227", "Coventry City at Leeds United", ("LEE", 3, "COV", 0), 0, 0, 112, 2, 0),
    ("summary_mlb_401816943", "401816943", "Athletics at Tampa Bay Rays", ("TB", 2, "ATH", 1), 464, 0, 0, 2, 61),
    ("summary_nhl_401892843", "401892843", "Florida Panthers at Toronto Maple Leafs", ("TOR", 1, "FLA", 2), 312, 0, 0, 0, 0),
]


@pytest.mark.parametrize("name, game_id, title, score, plays, drives, commentary, lineups, points", SUMMARIES)
def test_summary_views(name, game_id, title, score, plays, drives, commentary, lineups, points):
    views = parsers.parse_summary(load(name), long_notes=True)
    assert set(views) == {"details", "boxscore", "plays", "lineups", "win_probability", "odds"}
    details = views["details"]
    assert (details["id"], details["name"], details["status"]["state"]) == (game_id, title, "final")
    sides = {side["home_away"]: side for side in details["competitors"]}
    assert (sides["home"]["team"]["abbreviation"], sides["home"]["score"],
            sides["away"]["team"]["abbreviation"], sides["away"]["score"]) == score
    assert sides["home"]["is_winner"] is (score[1] > score[3])
    assert details["has_boxscore"] is True and details["has_plays"] is (plays > 0 or commentary > 0)
    assert details["has_lineups"] is (lineups > 0) and details["has_win_probability"] is (points > 0)
    assert len(views["boxscore"]["teams"]) == 2 and all(team["statistics"] for team in views["boxscore"]["teams"])
    assert views["plays"]["plays_count"] == plays and len(views["plays"]["drives"]) == drives
    assert len(views["plays"]["commentary"]) == commentary
    assert len(views["lineups"]["teams"]) == lineups
    assert views["win_probability"]["points_count"] == points == len(views["win_probability"]["win_probability"])
    for view in views.values():
        assert_clean(view)


def test_basketball_plays_name_the_team_from_the_header():
    views = parsers.parse_summary(load("summary_nba_401909450"))
    play = views["plays"]["plays"][5]
    assert (play["id"], play["text"], play["period"], play["clock"]) == (
        "40190945013", "Tyrese Maxey makes free throw 2 of 2", 1, "11:38")
    assert (play["team_id"], play["team_name"], play["is_scoring_play"], play["score_value"]) == ("20", "Philadelphia 76ers", True, 1)
    assert "added_time" not in play and "play_text" not in play            # soccer's keys follow only when sent
    box = views["boxscore"]["teams"][0]
    assert box["team"]["abbreviation"] == "PHI" and len(box["player_groups"][0]["athletes"]) == 12
    point = views["win_probability"]["win_probability"][0]
    assert (point["home_win_percentage"], point["away_win_percentage"], point["clock"]) == (51.1, 48.9, "12:00")
    line = views["odds"]["lines"][0]
    assert (line["provider"], line["details"], line["spread"], line["over_under"]) == ("Draft Kings", "PHI -1.5", 1.5, 226.5)
    assert views["details"]["note"] == "NBA Cup - Quarterfinals" and views["details"]["attendance"] == 17756


def test_a_game_with_key_events_alone_has_plays():
    raw = load("summary_eng_1_401879227")
    raw.pop("commentary")                                   # a match the site keeps the goals and cards of, no commentary
    views = parsers.parse_summary(raw)
    assert len(views["plays"]["key_events"]) == 23 and views["plays"]["commentary"] == []
    assert views["details"]["has_plays"] is True


def test_football_plays_sit_in_their_drives_with_the_scoring_plays():
    plays = parsers.parse_plays(load("summary_nfl_401873087"))
    assert plays["plays"] == [] and len(plays["drives"]) == 18 and len(plays["scoring_plays"]) == 6
    assert sum(len(drive["plays"]) for drive in plays["drives"]) == plays["plays_count"] == 182
    assert plays["drives"][0]["team"]["id"] and plays["drives"][0]["plays"][0]["text"]
    box = parsers.parse_boxscore(load("summary_nfl_401873087"))
    assert [group["name"] for group in box["teams"][0]["player_groups"]][:3] == ["passing", "rushing", "receiving"]


def test_win_probability_reads_the_plays_of_the_drive_in_progress():
    raw = load("summary_nfl_401873087")
    final = parsers.parse_win_probability(raw)["win_probability"]
    assert (final[-1]["play_text"], final[-1]["period"], final[-1]["clock"]) == ("END GAME", 4, "0:00")
    raw["drives"]["current"] = raw["drives"]["previous"].pop()               # a live game: the last drive is the one in progress
    assert parsers.parse_win_probability(raw)["win_probability"] == final


def test_soccer_commentary_key_events_and_lineups():
    views = parsers.parse_summary(load("summary_eng_1_401879227"))
    assert len(views["plays"]["key_events"]) == 23
    line = views["plays"]["commentary"][5]
    assert line["text"].startswith("Jack Rudoni (Coventry City) wins a free kick") and line["clock"] == "4'"
    lineups = views["lineups"]
    assert [(team["team"]["abbreviation"], team["formation"], len(team["players"])) for team in lineups["teams"]] == [
        ("LEE", "3-4-2-1", 20), ("COV", "3-4-2-1", 20)]
    assert len(lineups["stats_legend"]) == 14
    assert len(views["details"]["scoring_details"]) == 3 and len(views["odds"]["lines"]) == 2


def test_baseball_lineups_and_grouped_team_statistics():
    views = parsers.parse_summary(load("summary_mlb_401816943"))
    assert [(team["team"]["abbreviation"], len(team["players"])) for team in views["lineups"]["teams"]] == [("TB", 11), ("ATH", 10)]
    box = views["boxscore"]["teams"][0]
    assert [(group["name"], len(group["athletes"])) for group in box["player_groups"]] == [("batting", 10), ("pitching", 4)]
    assert views["details"]["duration"] == "2:15"
    assert views["plays"]["plays"][5]["text"] == "Pitch 4 : Ball 2"


def test_hockey_plays_carry_their_coordinates():
    plays = parsers.parse_plays(load("summary_nhl_401892843"))
    play = plays["plays"][5]
    assert play["text"] == "Giveaway by Carter Verhaeghe" and play["team_name"] == "Florida Panthers" and play["x"] == 37


def test_an_old_game_has_a_box_score_and_nothing_live():
    views = parsers.parse_summary(load("summary_nba_old_190205007"))
    details = views["details"]
    assert (details["name"], details["date"], details["attendance"]) == (
        "Minnesota Timberwolves at Denver Nuggets", "1999-02-06T00:00:00Z", 17171)
    assert details["has_plays"] is False and details["has_win_probability"] is False and details["has_odds"] is False
    assert len(views["boxscore"]["teams"][0]["player_groups"][0]["athletes"]) == 14
    assert views["plays"]["plays_count"] == 0 and views["odds"]["lines"] == []


def test_a_game_to_come_has_odds_a_predictor_and_no_score():
    views = parsers.parse_summary(load("summary_nba_pre_401937101"))
    details = views["details"]
    assert details["status"]["state"] == "scheduled" and details["name"] == "Los Angeles Lakers at Oklahoma City Thunder"
    assert all(side["score"] is None and side["is_winner"] is None for side in details["competitors"])
    assert views["odds"]["lines"][0]["details"] == "LAL -2.5" and views["odds"]["predictor"]
    assert views["plays"]["plays_count"] == 0 and len(details["last_five_games"]) == 2


def test_a_games_injuries_name_the_player_and_the_injury():
    details = parsers.parse_game_details(load("summary_nba_401909450"), long_notes=True)
    rows = [row for team in details["injuries"] for row in team["injuries"]]
    assert len(rows) == 8 and all(row["athlete"]["id"] and row["status"] for row in rows)
    first = details["injuries"][0]["injuries"][0]
    assert (first["athlete"]["name"], first["status"], first["status_code"], first["injury_type"], first["side"]) == (
        "Luguentz Dort", "Day-To-Day", "DD", "Shoulder", "Left")
    assert first["return_date"] == "2026-12-12"
    # a game sends no comment with an injury; the switch still holds if one ever comes
    off = parsers.parse_game_details(load("summary_nba_401909450"), long_notes=False)
    assert all(row["long_comment"] is None for team in off["injuries"] for row in team["injuries"])


def test_a_summary_the_site_did_not_send_is_six_empty_views():
    views = parsers.parse_summary({})
    assert views["details"]["id"] is None and views["boxscore"]["teams"] == [] and views["plays"]["plays_count"] == 0
    assert views["lineups"]["teams"] == [] and views["win_probability"]["points_count"] == 0 and views["odds"]["lines"] == []


def test_the_odds_page_adds_opening_and_closing_lines():
    page = parsers.parse_odds_page(load("odds_nba_401909450"))
    assert len(page["page_lines"]) == 7 and page["predictor"]["name"] == "Matchup Predictor"
    recent = page["recent_games"]                           # each side's last games against the spread
    # the Hawks (1) were at home and won; an event's own `team` is the opponent, not the side the list belongs to
    assert [(side["team_id"], len(side["games"])) for side in recent] == [("1", 5), ("20", 5)]
    assert recent[0]["games"][0] == {"date": "2026-12-05T00:00:00Z", "home_away": "home", "result": "W", "score": "107-98",
                                     "link": "https://www.espn.com/nba/game/_/gameId/401909450", "spread": 1.5,
                                     "spread_result": None, "total": 226.5, "total_result": None}
    assert_clean(page)
    assert parsers.parse_odds_page({}) == {"page_lines": [], "predictor": None, "recent_games": []}


# ---- teams ---------------------------------------------------------------------------------

def test_one_team_in_full():
    team = parsers.parse_team(load("team_nba_13"))
    assert (team["id"], team["name"], team["abbreviation"], team["location"], team["nickname"]) == (
        "13", "Los Angeles Lakers", "LAL", "Los Angeles", "Lakers")
    assert (team["record"], team["standing"], team["color"]) == ("17-5", "1st in Pacific Division", "#552583")
    assert team["venue"]["name"] == "crypto.com Arena" and team["venue"]["is_indoor"] is True
    assert len(team["records"]) == 3 and len(team["next_games"]) == 1
    assert (team["division_id"], team["conference_id"]) == ("4", "6")
    assert_clean(team)


def test_a_team_whose_group_is_a_conference_has_no_division():
    raw = {"team": {"id": "61", "displayName": "Georgia Bulldogs", "groups": {"id": "8", "isConference": True, "parent": {"id": "80"}}}}
    team = parsers.parse_team(raw)
    assert (team["division_id"], team["conference_id"]) == (None, "8")


def test_a_team_the_site_does_not_know_has_no_id():
    assert parsers.parse_team(load("team_notfound"))["id"] is None


def test_roster_players_and_the_coach():
    roster = parsers.parse_roster(load("roster_nba_13"), past_salaries=True)
    assert roster["team"]["abbreviation"] == "LAL" and roster["count"] == 19 == len(roster["players"])
    assert len(roster["coaches"]) == 1
    player = roster["players"][0]
    assert (player["id"], player["name"], player["jersey_number"], player["position"]) == ("5113969", "Cameron Carr", "43", "G")
    assert (player["height"], player["height_inches"], player["weight_pounds"], player["date_of_birth"]) == ("6' 5\"", 77, 184, "2004-11-21")
    assert player["college"] == "Baylor" and player["birth_place"] == "Eden Prairie, MN, USA"
    assert_clean(roster)


def test_past_salaries_are_left_out_when_the_switch_is_off():
    with_past = {p["name"]: p for p in parsers.parse_roster(load("roster_nba_13"), past_salaries=True)["players"]}
    without = {p["name"]: p for p in parsers.parse_roster(load("roster_nba_13"), past_salaries=False)["players"]}
    assert with_past["Luka Doncic"]["salary"] == 49500000 == without["Luka Doncic"]["salary"]
    assert with_past["Luka Doncic"]["salaries"][:2] == [{"season": 2027, "salary": 49500000}, {"season": 2026, "salary": 54126450}]
    assert without["Luka Doncic"]["salaries"] == [{"season": 2027, "salary": 49500000}]
    assert all(len(player["salaries"]) <= 1 for player in without.values())
    # a player without a contract for the roster's season (2026-27) has no row: his last one is of a past season
    assert with_past["Austin Reaves"]["salaries"][0] == {"season": 2026, "salary": 13937574}
    assert without["Austin Reaves"]["salaries"] == [] and without["Austin Reaves"]["salary"] is None
    assert {row["season"] for player in without.values() for row in player["salaries"]} == {2027}


def test_a_football_roster_is_grouped_and_an_empty_one_is_empty():
    roster = parsers.parse_roster(load("roster_nfl_22"))
    assert len(roster["players"]) == 88
    assert {player["group"] for player in roster["players"]} == {"offense", "defense", "specialTeam", "injuredReserveOrOut", "practiceSquad"}
    assert parsers.parse_roster(load("roster_college_football_7"))["players"] == []


def test_team_schedule_and_a_season_without_games():
    schedule = parsers.parse_schedule(load("schedule_nba_13"))
    assert schedule["team"]["abbreviation"] == "LAL" and len(schedule["games"]) == 82
    game = schedule["games"][0]
    assert (game["id"], game["name"], game["date"]) == ("401909092", "Golden State Warriors at Los Angeles Lakers", "2026-10-22T02:00:00Z")
    assert game["status"]["state"] == "final" and game["attendance"] == 19057 and len(game["competitors"]) == 2
    assert_clean(schedule)
    assert parsers.parse_schedule(load("sched_nba_season_1990"))["games"] == []


def test_team_statistics_by_group_with_their_legend():
    statistics = parsers.parse_team_statistics(load("teamstats_nba_13"))
    assert statistics["team"]["abbreviation"] == "LAL" and set(statistics["stats"]) == {"general", "offensive", "defensive"}
    assert len(statistics["columns"]) == 46
    assert {(column["group"], column["key"]) for column in statistics["columns"]} >= {
        (group, key) for group, stats in statistics["stats"].items() for key in stats}
    assert_clean(statistics)
    assert parsers.parse_team_statistics({})["team"] is None


def test_depth_charts():
    nba = parsers.parse_depth_chart(load("depthcharts_nba_13"))
    assert nba["team"]["abbreviation"] == "LAL" and nba["count"] == 1 == len(nba["depth_charts"])
    nfl = parsers.parse_depth_chart(load("depthcharts_nfl_22"))
    assert nfl["team"]["name"] == "Arizona Cardinals" and nfl["count"] == 3
    chart = nfl["depth_charts"][0]
    assert (chart["id"], chart["name"], len(chart["positions"])) == ("16", "Base 4-3 D", 12)
    position = chart["positions"][0]
    assert (position["position"], position["position_name"], len(position["players"])) == ("LDE", "Left Defensive End", 3)
    assert position["players"][0]["name"] and position["players"][0]["id"]
    assert_clean(nfl)


# ---- players -------------------------------------------------------------------------------

def test_a_player_with_the_overview_and_the_bio():
    raw = load("athlete_nba_1966")
    player = parsers.parse_player(raw, load("athlete_overview_nba_1966"), load("athlete_bio_nba_1966"))
    assert (player["id"], player["name"], player["jersey_number"], player["position"]) == ("1966", "LeBron James", "23", "F")
    assert (player["date_of_birth"], player["height"], player["weight"], player["birth_place"]) == ("1984-12-30", "6' 9\"", "250 lbs", "Akron, OH")
    assert player["draft"] == "2003: Rd 1, Pk 1 (CLE)" and player["debut_year"] == 2003 and player["sport"] == "basketball"
    assert player["team"]["name"] == raw["athlete"]["team"]["displayName"]
    assert player["league"]["slug"] == "nba" and player["stats_summary"]["stats"]
    assert len(player["recent_games"]) == 5 and len(player["awards"]) == 12 and len(player["team_history"]) == 4
    assert len(player["news"]) == 13 and len(player["videos"]) == 10
    assert "email" not in json.dumps(player) and "twitter" not in json.dumps(player).lower().replace("twitter.com", "")
    assert_clean(player)


def test_a_player_without_the_two_added_calls_still_answers():
    player = parsers.parse_player(load("athlete_nba_1966"), None, None)
    assert player["id"] == "1966" and player["awards"] == [] and player["news"] == []


@pytest.mark.parametrize("name, player_id, full_name, facts", [
    ("athlete_nfl_3139477", "3139477", "Patrick Mahomes", {"position": "QB", "jersey_number": "15", "sport": "football",
                                                          "draft": "2017: Rd 1, Pk 10 (KC)"}),
    ("athlete_f1_4665", "4665", "Max Verstappen", {"country": "Netherlands", "sport": "racing", "date_of_birth": "1997-09-30"}),
    ("athlete_golf_3470", "3470", "Rory McIlroy", {"country": "Northern Ireland", "turned_pro": 2007, "date_of_birth": "1989-05-04"}),
    ("athlete_soccer_170672", "170672", "Aleksandar Djokovic", {"position": "F", "is_active": False, "sport": "soccer"}),
    ("athlete_tennis_296", "296", "Novak Djokovic", {"sport": "tennis", "debut_year": 2003, "experience": "23rd Season"}),
])
def test_a_player_of_every_kind_of_sport(name, player_id, full_name, facts):
    player = parsers.parse_player(load(name), None, None)
    assert (player["id"], player["name"]) == (player_id, full_name)
    assert {key: player[key] for key in facts} == facts
    assert player["link"].startswith("https://www.espn.com/")
    assert_clean(player)


def test_game_log_and_a_season_before_the_career():
    log = parsers.parse_game_log(load("athlete_gamelog_nba_1966"))
    assert log["season"] == 2027 and log["count"] == 20 == len(log["games"]) and len(log["seasons_available"]) == 24
    assert len(log["columns"]) == 14 and len(log["totals"]) == 5
    game = log["games"][0]
    assert (game["game_id"], game["date"], game["at_vs"], game["result"], game["score"]) == (
        "401909450", "2026-12-05T00:00:00Z", "@", "L", "107-98")
    assert game["opponent"]["abbreviation"] == "ATL" and (game["home_score"], game["away_score"]) == (107, 98)
    assert isinstance(game["stats"], dict) and set(game["stats"]) <= {c["key"] for c in log["columns"]}
    assert_clean(log)
    empty = parsers.parse_game_log(load("pl_gamelog_season_2003"))
    assert empty["games"] == [] and empty["count"] == 0


def test_career_statistics_tables():
    statistics = parsers.parse_player_statistics(load("athlete_stats_nba_1966"))
    assert statistics["season_type"] == "regular" and statistics["count"] == 3 == len(statistics["tables"])
    table = statistics["tables"][0]
    assert (table["key"], table["name"], len(table["columns"]), len(table["seasons"])) == ("averages", "Regular Season Averages", 18, 24)
    assert table["career"]["games_played"] == 1639 and table["career"]["avg_points"] == 26.7
    assert table["seasons"][0]["stats"]
    assert_clean(statistics)
    assert parsers.parse_player_statistics({})["tables"] == []


def test_splits_by_group():
    splits = parsers.parse_splits(load("athlete_splits_nba_1966"))
    assert (splits["name"], splits["season"], splits["count"]) == ("2026-27 Splits", 2027, 6)
    assert len(splits["columns"]) == 17 and len(splits["groups"]) == 6
    assert splits["groups"][0]["splits"] and splits["groups"][0]["splits"][0]["stats"]
    assert_clean(splits)
    assert parsers.parse_splits({})["groups"] == []


# ---- news and search -------------------------------------------------------------------------

def test_news_list_rows_carry_the_byline_and_no_contact_of_the_writer():
    raw = load("news_nba_limit50")
    news = parsers.parse_news(raw)
    assert news["title"] == "NBA News" and news["count"] == 50 == len(news["articles"])
    story = news["articles"][0]
    assert story["id"] == "50690481" and story["byline"] == "Tim MacMahon" and story["type"] == "HeadlineNews"
    assert story["headline"].startswith("Victor Wembanyama calls Spurs' starting five")
    assert story["published"] == "2026-12-05T08:02:53Z" and story["link"].startswith("https://www.espn.com/nba/story/_/id/50690481/")
    assert story["image"] and len(story["categories"]) == 5
    assert "story" not in story and "section" not in story            # a list sends neither
    assert_clean(news)
    assert parsers.parse_news(load("news_nba_team13"))["count"] == 10
    assert parsers.parse_news({})["articles"] == []


def test_article_in_full_from_the_story_call():
    article = parsers.parse_article(load("article_core_noslug"))
    assert (article["id"], article["byline"], article["section"]) == ("50690481", "Tim MacMahon", "NBA")
    assert article["story"].startswith("DALLAS -- Fresh off an NBA Finals appearance") and len(article["story"]) == 4427
    assert "<" not in article["story"]
    assert article["originally_posted"] == "2026-12-05T07:47:39Z" and article["is_live_blog"] is False
    assert len(article["keywords"]) == 5 and len(article["related"]) == 1 and article["videos"] == []
    assert_clean(article)


def test_article_from_the_content_api_reads_the_same():
    first = parsers.parse_article(load("article_core_noslug"))
    second = parsers.parse_article(load("article_content_api_50690481"))
    assert {key: second[key] for key in ("id", "headline", "byline", "published", "story", "section")} == {
        key: first[key] for key in ("id", "headline", "byline", "published", "story", "section")}
    assert parsers.parse_article({}) is None


def test_search_results_of_every_kind():
    found = parsers.parse_search(load("search_lebron"))
    assert found["count"] == 36 == len(found["results"])
    assert found["types"][0] == {"type": "player", "name": "Players", "total_count": 38}
    first = found["results"][0]
    assert (first["type"], first["id"], first["name"], first["league"], first["sport"]) == (
        "player", "1966", "LeBron James", "nba", "basketball")
    assert first["link"] == "https://www.espn.com/nba/player/_/id/1966/lebron-james"
    assert_clean(found)


def test_search_for_a_team_one_kind_and_nothing():
    lakers = parsers.parse_search(load("search_query_lakers"))
    assert lakers["count"] == 42 and len(lakers["types"]) == 6
    assert any(row["type"] == "team" and row["name"] == "Los Angeles Lakers" for row in lakers["results"])
    players = parsers.parse_search(load("search_type_player"))
    assert players["count"] == 9 and {row["type"] for row in players["results"]} == {"player"}
    assert players["results"][0]["name"] == "LeBron James"
    assert parsers.parse_search(load("search_nonsense")) == {"count": 0, "types": [], "results": []}
