"""Offline tests for the /espn/* request schemas and the reference
resolvers behind them.

    python -m pytest espn/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from espn import refs, schemas  # noqa: E402
from espn.league_table import LEAGUES, SPORTS  # noqa: E402
from schema_fields import load_query  # noqa: E402

GAME_LINK = "https://www.espn.com/nba/game/_/gameId/401909450/76ers-hawks"
TEAM_LINK = "https://www.espn.com/nba/team/_/name/lal/los-angeles-lakers"
PLAYER_LINK = "https://www.espn.com/nba/player/_/id/1966/lebron-james"
STORY_LINK = "https://www.espn.com/nba/story/_/id/50690481/victor"


def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query):
    data, error = load_query(schema, query)
    assert data is None
    return error["error"]


# ---- the league table ----------------------------------------------------------------------

def test_the_league_table_names_every_sport_and_the_big_leagues():
    assert len(SPORTS) == 17 and len(LEAGUES) > 800
    assert {sport for sport, _abbreviation, _name in LEAGUES.values()} <= set(SPORTS)
    assert LEAGUES["nba"] == ("basketball", "NBA", "National Basketball Association")
    assert LEAGUES["eng.1"][0] == "soccer" and LEAGUES["f1"][0] == "racing" and LEAGUES["atp"][0] == "tennis"


# ---- resolvers -------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("nba", "basketball/nba"),
    ("NBA", "basketball/nba"),
    ("basketball/nba", "basketball/nba"),
    ("ncaaf", "football/college-football"),
    ("epl", "soccer/eng.1"),
    ("eng.1", "soccer/eng.1"),
    ("soccer/eng.1", "soccer/eng.1"),
    ("soccer/all", "soccer/all"),
    ("f1", "racing/f1"),
    ("nrl", "rugby-league/3"),
    ("https://www.espn.com/nba/scoreboard", "basketball/nba"),
    ("https://www.espn.com/college-football/", "football/college-football"),
    ("https://www.espn.com/soccer/league/_/name/eng.1", "soccer/eng.1"),
    ("zzleague", "?/zzleague"),                # a slug outside the table: the API looks it up in the live list
    ("8048", "?/8048"),                        # a cricket series
])
def test_resolve_league(value, expected):
    assert refs.resolve_league(value) == expected


def test_resolve_league_refuses_nothing_at_all():
    with pytest.raises(ValueError, match="league slug"):
        refs.resolve_league("")


@pytest.mark.parametrize("value, expected", [
    ("401909450", {"id": "401909450", "league": None}),
    ("339-2026", {"id": "339-2026", "league": None}),                         # a tennis tournament
    (GAME_LINK, {"id": "401909450", "league": "basketball/nba"}),
    ("https://www.espn.com/nba/boxscore/_/gameId/401909450", {"id": "401909450", "league": "basketball/nba"}),
    ("https://www.espn.com/soccer/match/_/gameId/401879227", {"id": "401879227", "league": "soccer/all"}),
    ("https://www.espn.com/tennis/scoreboard/_/tournamentId/339-2026", {"id": "339-2026", "league": None}),
])
def test_resolve_game(value, expected):
    assert refs.resolve_game(value) == expected


@pytest.mark.parametrize("value, expected", [
    ("13", {"id": "13", "league": None}),
    ("LAL", {"id": "lal", "league": None}),
    (TEAM_LINK, {"id": "lal", "league": "basketball/nba"}),
    ("https://www.espn.com/soccer/club/_/id/359/arsenal", {"id": "359", "league": "soccer/all"}),
    ("https://www.espn.com/college-football/team/_/id/61/georgia-bulldogs", {"id": "61", "league": "football/college-football"}),
])
def test_resolve_team(value, expected):
    assert refs.resolve_team(value) == expected


@pytest.mark.parametrize("value, expected", [
    ("1966", {"id": "1966", "league": None}),
    (PLAYER_LINK, {"id": "1966", "league": "basketball/nba"}),
    ("https://www.espn.com/soccer/player/_/id/170672", {"id": "170672", "league": "soccer/all"}),
    ("https://www.espn.com/mma/fighter/_/id/3088812/kamaru-usman", {"id": "3088812", "league": None}),     # the sport, not the league
    ("https://www.espn.com/racing/driver/_/id/4665/max-verstappen", {"id": "4665", "league": None}),
])
def test_resolve_player(value, expected):
    assert refs.resolve_player(value) == expected


@pytest.mark.parametrize("value", ["50690481", STORY_LINK, "https://www.espn.com/nba/story?id=50690481"])
def test_resolve_article(value):
    assert refs.resolve_article(value) == "50690481"


@pytest.mark.parametrize("resolver, value, says", [
    (refs.resolve_game, "abc", "game id"),
    (refs.resolve_team, "a b", "team id"),
    (refs.resolve_team, "", "team id"),
    (refs.resolve_player, "abc", "player id"),
    (refs.resolve_article, "abc", "article id"),
])
def test_resolvers_say_what_they_take(resolver, value, says):
    with pytest.raises(ValueError, match=says):
        resolver(value)


def test_links_the_answers_are_built_with():
    assert refs.absolute_link("/nba/team/_/name/lal") == "https://www.espn.com/nba/team/_/name/lal"
    assert refs.absolute_link("http://www.espn.com/x") == "https://www.espn.com/x"
    assert refs.absolute_link("") is None and refs.absolute_link(None) is None and refs.absolute_link(5) is None
    assert refs.league_parts("basketball/nba") == ("basketball", "nba")
    assert refs.league_link("soccer/eng.1") == "https://www.espn.com/soccer/league/_/name/eng.1"
    assert refs.league_link("?/zz") is None
    assert refs.story_link("50690481") == "https://www.espn.com/story/_/id/50690481" and refs.story_link(None) is None


def test_the_choice_tables_map_public_words_to_the_sites_values():
    assert refs.SEASON_TYPES == {"preseason": "1", "regular": "2", "postseason": "3"}
    assert refs.SEASON_TYPE_NAMES[4] == "offseason"                   # still read: a calendar names its off season
    assert refs.STANDINGS_LEVELS == {"league": "1", "conference": "2", "division": "3"}
    assert refs.GAME_STATES == {"scheduled": "pre", "live": "in", "final": "post"}
    assert refs.STATE_NAMES == {"pre": "scheduled", "in": "live", "post": "final"}
    assert refs.SEARCH_TYPES["video"] == "clips" and set(refs.SEARCH_TYPES) == {"player", "team", "league", "article", "video"}


# ---- leagues/* -------------------------------------------------------------------------

def test_leagues_list_takes_an_optional_sport():
    assert ok(schemas.LeaguesListSchema, {}) == {"sport": None}
    assert ok(schemas.LeaguesListSchema, {"sport": "Basketball"}) == {"sport": "basketball"}
    assert "sport: Must be one of: football, basketball" in bad(schemas.LeaguesListSchema, {"sport": "curling"})


def test_league_is_required_and_unknown_params_are_refused():
    assert ok(schemas.LeagueSchema, {"league": "NBA"}) == {"league": "basketball/nba"}
    assert "league: Missing data" in bad(schemas.LeagueSchema, {})
    assert "x: Unknown field" in bad(schemas.LeagueSchema, {"league": "nba", "x": "1"})


def test_standings_params():
    assert ok(schemas.StandingsSchema, {"league": "nba", "season": "2025", "season_type": "regular", "level": "division"}) == {
        "league": "basketball/nba", "season": 2025, "season_type": "2", "level": "3"}
    assert ok(schemas.StandingsSchema, {"league": "nba"}) == {"league": "basketball/nba", "season": None, "season_type": None, "level": None}
    assert "level: Must be one of: league, conference, division." in bad(schemas.StandingsSchema, {"league": "nba", "level": "x"})
    assert "season: Not a valid integer." in bad(schemas.StandingsSchema, {"league": "nba", "season": "abc"})
    assert "season: Must be a year from 1900" in bad(schemas.StandingsSchema, {"league": "nba", "season": "1800"})
    assert "season_type: Must be one of" in bad(schemas.StandingsSchema, {"league": "nba", "season_type": "x"})


def test_teams_list_pages():
    assert ok(schemas.TeamsListSchema, {"league": "nba"}) == {"league": "basketball/nba", "page": 1, "limit": 50}
    assert ok(schemas.TeamsListSchema, {"league": "nba", "page": "2", "limit": "1000"})["limit"] == 1000
    assert "limit: Must be greater than or equal to 1 and less than or equal to 1000." in bad(
        schemas.TeamsListSchema, {"league": "nba", "limit": "1001"})
    assert "page:" in bad(schemas.TeamsListSchema, {"league": "nba", "page": "0"})


def test_leaders_limit():
    assert ok(schemas.LeadersSchema, {"league": "nba"}) == {"league": "basketball/nba", "season": None, "limit": 10}
    assert "limit:" in bad(schemas.LeadersSchema, {"league": "nba", "limit": "51"})


def test_player_statistics_filters_and_sort():
    data = ok(schemas.PlayerStatisticsSchema, {"league": "nba", "sort": "offensive.avg_points:asc", "position": "G", "conference": "5",
                                               "qualified": "false", "season_type": "postseason", "season": "2025"})
    assert data == {"league": "basketball/nba", "season": 2025, "season_type": "3", "sort": ["offensive", "avg_points", "asc"],
                    "position": "G", "conference": 5, "qualified": False, "page": 1, "limit": 50}
    assert ok(schemas.PlayerStatisticsSchema, {"league": "nba", "sort": "offensive.avgPoints"})["sort"] == ["offensive", "avgPoints", "desc"]
    assert ok(schemas.PlayerStatisticsSchema, {"league": "nba"})["sort"] is None
    assert "sort: Must be <group>.<key>" in bad(schemas.PlayerStatisticsSchema, {"league": "nba", "sort": "points"})
    assert "qualified: Must be true or false." in bad(schemas.PlayerStatisticsSchema, {"league": "nba", "qualified": "x"})


@pytest.mark.parametrize("schema, query, allowed", [
    (schemas.StandingsSchema, {"league": "nba"}, "preseason, regular"),                  # no postseason table
    (schemas.PlayerStatisticsSchema, {"league": "nba"}, "regular, postseason"),          # no preseason table
    (schemas.TeamStatisticsSchema, {"league": "nba"}, "regular, postseason"),
    (schemas.GamesListSchema, {"league": "nba"}, "preseason, regular, postseason"),
    (schemas.TeamScheduleSchema, {"team": "13", "league": "nba"}, "preseason, regular, postseason"),
])
def test_season_type_takes_only_the_parts_the_site_has_rows_for(schema, query, allowed):
    assert f"season_type: Must be one of: {allowed}." in bad(schema, {**query, "season_type": "offseason"})
    for kind in allowed.split(", "):
        assert ok(schema, {**query, "season_type": kind})["season_type"] == refs.SEASON_TYPES[kind]


def test_team_statistics_params():
    assert ok(schemas.TeamStatisticsSchema, {"league": "nba", "season": "2025", "season_type": "postseason"}) == {
        "league": "basketball/nba", "season": 2025, "season_type": "3"}
    assert "season:" in bad(schemas.TeamStatisticsSchema, {"league": "nba", "season": "1800"})


def test_injuries_take_a_team_as_id_abbreviation_or_link():
    assert ok(schemas.InjuriesSchema, {"league": "nba"}) == {"league": "basketball/nba", "team": None}
    assert ok(schemas.InjuriesSchema, {"league": "nba", "team": "LAL"})["team"] == {"id": "lal", "league": None}
    assert ok(schemas.InjuriesSchema, {"league": "nba", "team": TEAM_LINK})["team"] == {"id": "lal", "league": "basketball/nba"}
    assert "team: Must be a team id" in bad(schemas.InjuriesSchema, {"league": "nba", "team": "a b"})


def test_transactions_params():
    assert ok(schemas.TransactionsSchema, {"league": "nba", "date": "2026-11-01", "team": "13", "page": "2", "limit": "50"}) == {
        "league": "basketball/nba", "season": None, "date": "20261101", "team": {"id": "13", "league": None}, "page": 2, "limit": 50}
    assert "date: Must be a day (2026-12-03), a month (2026-12) or a year (2026)." in bad(
        schemas.TransactionsSchema, {"league": "nba", "date": "11/01/2026"})


def test_rankings_params():
    assert ok(schemas.RankingsSchema, {"league": "college-football", "season": "2026", "week": "5"}) == {
        "league": "football/college-football", "season": 2026, "week": 5}
    assert "week:" in bad(schemas.RankingsSchema, {"league": "atp", "week": "0"})


# ---- games/* ---------------------------------------------------------------------------

def test_games_list_dates_are_a_day_a_month_or_a_year():
    assert ok(schemas.GamesListSchema, {"league": "nba"}) == {
        "league": "basketball/nba", "date": None, "week": None, "season_type": None, "group": None, "status": None, "limit": 100}
    assert ok(schemas.GamesListSchema, {"league": "nba", "date": "2026-12-03"})["date"] == "20261203"
    assert ok(schemas.GamesListSchema, {"league": "nba", "date": "2026-12"})["date"] == "202612"
    assert ok(schemas.GamesListSchema, {"league": "nfl", "date": "2026", "week": "5", "season_type": "regular"}) == {
        "league": "football/nfl", "date": "2026", "week": 5, "season_type": "2", "group": None, "status": None, "limit": 100}
    assert "date: Must be a day" in bad(schemas.GamesListSchema, {"league": "nba", "date": "12-03-2026"})
    assert "date: Not a real date." in bad(schemas.GamesListSchema, {"league": "nba", "date": "2026-13-01"})


def test_games_list_status_group_and_limit():
    data = ok(schemas.GamesListSchema, {"league": "nba", "date": "2026-12-03", "status": "final", "limit": "5"})
    assert data["status"] == "post" and data["limit"] == 5
    assert ok(schemas.GamesListSchema, {"league": "mens-college-basketball", "group": "50"})["group"] == 50
    assert "status: Must be one of: scheduled, live, final." in bad(schemas.GamesListSchema, {"league": "nba", "status": "done"})
    assert "limit:" in bad(schemas.GamesListSchema, {"league": "nba", "limit": "1001"})


def test_a_game_needs_its_league_unless_the_link_names_it():
    assert ok(schemas.GameSchema, {"game": "401909450", "league": "nba"}) == {"game": "401909450", "league": "basketball/nba"}
    assert ok(schemas.GameSchema, {"game": GAME_LINK}) == {"game": "401909450", "league": "basketball/nba"}
    assert ok(schemas.GameSchema, {"game": "https://www.espn.com/soccer/match/_/gameId/401879227"})["league"] == "soccer/all"
    assert ok(schemas.GameSchema, {"game": GAME_LINK, "league": "wnba"})["league"] == "basketball/wnba"       # the param wins
    assert "league: Required with this game" in bad(schemas.GameSchema, {"game": "401909450"})
    assert "game: Must be a game id" in bad(schemas.GameSchema, {"game": "abc", "league": "nba"})
    assert "game: Missing data" in bad(schemas.GameSchema, {"league": "nba"})


# ---- teams/* and players/* -----------------------------------------------------------------

def test_a_team_needs_its_league_unless_the_link_names_it():
    assert ok(schemas.TeamSchema, {"team": "LAL", "league": "nba"}) == {"team": "lal", "league": "basketball/nba"}
    assert ok(schemas.TeamSchema, {"team": TEAM_LINK}) == {"team": "lal", "league": "basketball/nba"}
    assert "league: Required with this team" in bad(schemas.TeamSchema, {"team": "13"})


def test_team_schedule_and_season_params():
    assert ok(schemas.TeamScheduleSchema, {"team": "13", "league": "nba", "season": "2025", "season_type": "postseason"}) == {
        "team": "13", "league": "basketball/nba", "season": 2025, "season_type": "3"}
    assert ok(schemas.TeamSeasonSchema, {"team": "13", "league": "nba", "season": "2025"}) == {
        "team": "13", "league": "basketball/nba", "season": 2025}
    assert "season:" in bad(schemas.TeamSeasonSchema, {"team": "13", "league": "nba", "season": "x"})


def test_a_player_needs_its_league_unless_the_link_names_it():
    assert ok(schemas.PlayerSchema, {"player": "1966", "league": "nba"}) == {"player": "1966", "league": "basketball/nba"}
    assert ok(schemas.PlayerSchema, {"player": PLAYER_LINK}) == {"player": "1966", "league": "basketball/nba"}
    assert "league: Required with this player" in bad(schemas.PlayerSchema, {"player": "1966"})
    assert "league: Required with this player" in bad(
        schemas.PlayerSchema, {"player": "https://www.espn.com/mma/fighter/_/id/3088812/kamaru-usman"})
    assert "player: Must be a player id" in bad(schemas.PlayerSchema, {"player": "abc", "league": "nba"})


def test_player_season_and_statistics_params():
    assert ok(schemas.PlayerSeasonSchema, {"player": "1966", "league": "nba", "season": "2025"}) == {
        "player": "1966", "league": "basketball/nba", "season": 2025}
    assert ok(schemas.PlayerStatsSchema, {"player": "1966", "league": "nba", "season_type": "postseason"})["season_type"] == "3"
    assert "season_type: Must be one of: regular, postseason." in bad(
        schemas.PlayerStatsSchema, {"player": "1966", "league": "nba", "season_type": "preseason"})
    assert "season:" in bad(schemas.PlayerSeasonSchema, {"player": "1966", "league": "nba", "season": "x"})


# ---- news/* and search -----------------------------------------------------------------------

def test_news_list_params():
    assert ok(schemas.NewsListSchema, {"league": "nba"}) == {"league": "basketball/nba", "team": None, "limit": 25}
    assert ok(schemas.NewsListSchema, {"league": "nba", "team": "13", "limit": "50"}) == {
        "league": "basketball/nba", "team": {"id": "13", "league": None}, "limit": 50}
    assert "limit:" in bad(schemas.NewsListSchema, {"league": "nba", "limit": "51"})


def test_article_is_an_id_or_a_story_link():
    assert ok(schemas.ArticleSchema, {"article": STORY_LINK}) == {"article": "50690481"}
    assert "article: Must be an article id" in bad(schemas.ArticleSchema, {"article": "abc"})
    assert "article: Missing data" in bad(schemas.ArticleSchema, {})


def test_search_params():
    assert ok(schemas.SearchSchema, {"query": " lebron "}) == {"query": "lebron", "type": None, "limit": 10}
    assert ok(schemas.SearchSchema, {"query": "lebron", "type": "video", "limit": "100"}) == {"query": "lebron", "type": "clips", "limit": 100}
    assert "type: Must be one of: player, team, league, article, video." in bad(schemas.SearchSchema, {"query": "lebron", "type": "x"})
    assert "query: Must not be empty." in bad(schemas.SearchSchema, {"query": ""})
    assert "limit:" in bad(schemas.SearchSchema, {"query": "lebron", "limit": "101"})


def test_every_field_of_every_schema_says_what_it_is():
    found = 0
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and name.endswith("Schema") and hasattr(schema, "_declared_fields") and schema._declared_fields:
            for field_name, field in schema._declared_fields.items():
                assert (field.metadata or {}).get("description"), f"{name}.{field_name} has no description"
                found += 1
    assert found > 60


# ---- empty params (a form or an automation that sends every field) -------------------

from marshmallow import Schema as _Schema  # noqa: E402
from schema_fields import load_query as _load_query  # noqa: E402

_REQUIRED = {"article": "12345678",
             "game": "401909450",
             "league": "nba",
             "player": "3470",
             "query": "lakers",
             "team": "13"}
# what a schema needs besides the values above before it loads at all
_ALSO = {"GameSchema": {"league": "nba"},
         "PlayerSchema": {"league": "nba"},
         "PlayerSeasonSchema": {"league": "nba"},
         "PlayerStatsSchema": {"league": "nba"},
         "TeamScheduleSchema": {"league": "nba"},
         "TeamSchema": {"league": "nba"},
         "TeamSeasonSchema": {"league": "nba"}}
_EVERY_SCHEMA = [value for value in vars(schemas).values()
                 if isinstance(value, type) and issubclass(value, _Schema) and value.__module__ == schemas.__name__
                 and value is not schemas.BaseSchema and not value.__name__.startswith("_")]


@pytest.mark.parametrize("schema", _EVERY_SCHEMA, ids=lambda s: s.__name__)
def test_an_empty_optional_param_is_the_absent_param(schema):
    # `page=` was refused as not a valid integer, `sort=` lost its default, a text with a length check was a 500
    fields = {field.data_key or name: field for name, field in schema().fields.items()}
    also = _ALSO.get(schema.__name__, {})
    base = {**{key: _REQUIRED[key] for key, field in fields.items() if field.required}, **also}
    expected, error = _load_query(schema, base)
    assert error is None, error
    for key, field in fields.items():
        for empty in ("", "  "):
            data, error = _load_query(schema, dict(base, **{key: empty}))
            if field.required:
                assert data is None and key in error["errors"], key
            elif key not in also:
                assert error is None and data == expected, key
    everything = {key: "" for key in fields if key not in base}
    assert _load_query(schema, dict(base, **everything)) == (expected, None)
