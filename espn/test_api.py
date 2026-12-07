"""Offline tests for espn/api.py and the transport's reading of the site's
answers (fetch.py). No network: the fetch calls are replaced by the raw
answers in fixtures/, the HTTP session by a fake.

    python -m pytest espn/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cache  # noqa: E402
import config  # noqa: E402
from espn import api, fetch  # noqa: E402
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
NBA = "basketball/nba"


def load(name):
    path = os.path.join(FIXTURES, name + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    with gzip.open(path + ".gz", "rt", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    """api.py runs through cache.cached_call: switched off here so every
    test sees its own fixture (with DATABASE_HOST set, cache.storage is the
    real database)."""
    monkeypatch.setattr(cache, "storage", lambda: None, raising=False)
    monkeypatch.setattr(config, "CACHE_ENABLED", False, raising=False)


def answers(monkeypatch, name, *results):
    """Replaces api.<name>: each call records its args and answers the next
    of `results` (the last one again when they run out); an exception is raised."""
    calls, queue = [], list(results)

    def fake(*args, **kwargs):
        calls.append((args, kwargs))
        result = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(api, name, fake)
    return calls


# ---- fetch.py: what each answer of the site is read as ------------------------------------------

class Response:
    def __init__(self, status=200, payload=None, text=None):
        self.status_code = status
        self.text = text if text is not None else json.dumps(payload)
        self.content = self.text.encode()

    def json(self):
        return json.loads(self.text)


class Session:
    def __init__(self, *responses):
        self.responses, self.sent = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.sent.append((url, dict(params or {}), dict(headers or {})))
        answer = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def session(monkeypatch):
    """fetch.py on a scripted session, with the retry's sleeps and session drops switched off."""
    def use(*responses):
        fake = Session(*responses)
        monkeypatch.setattr(fetch, "_session", lambda: fake)
        monkeypatch.setattr(fetch, "_drop_session", lambda: None)
        monkeypatch.setattr("time.sleep", lambda seconds: None)
        return fake
    return use


@pytest.mark.parametrize("status, body, error", [
    (404, '{"code":404}', fetch.EspnNotFound),
    (400, '{"code":400,"message":"Failed to get league summary"}', fetch.EspnBadRequest),
    (403, "<html>Forbidden</html>", fetch.EspnBlocked),
    (429, "", fetch.EspnBlocked),
    (202, "", fetch.EspnBlocked),                                           # the edge's check page
    (500, '{"code":0,"detail":"general error: unknown error"}', fetch.EspnNoView),
    (500, '{"code":2400}', fetch.EspnNoView),
    (500, "<html>Internal Server Error</html>", fetch.EspnUpstreamError),
    (500, json.dumps({"code": 0, "athlete": {"id": "1"}}), fetch.EspnUpstreamError),
    (502, '{"code":0}', fetch.EspnUpstreamError),
    (504, "", fetch.EspnUpstreamError),
])
def test_what_a_status_is_read_as(status, body, error):
    with pytest.raises(error) as raised:
        fetch._classify(Response(status, text=body), "player 1966")
    assert type(raised.value) is error
    assert "espn.pvt" not in str(raised.value)


def test_the_error_classes_map_onto_the_shared_ones():
    assert issubclass(fetch.EspnNoView, fetch.EspnNotFound) and issubclass(fetch.EspnNotFound, NotFound)
    assert issubclass(fetch.EspnBadRequest, BadRequest) and issubclass(fetch.EspnBlocked, Blocked)
    assert issubclass(fetch.EspnBlocked, fetch.EspnUpstreamError) and issubclass(fetch.EspnUpstreamError, UpstreamError)
    assert not issubclass(fetch.EspnNoView, UpstreamError)                   # so it is never retried


def test_a_call_carries_the_sites_fixed_params_and_page_headers(session):
    fake = session(Response(200, {"events": []}))
    assert fetch.fetch_scoreboard(NBA, dates="20261203", limit=5000) == {"events": []}
    url, params, headers = fake.sent[0]
    assert url == "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
    assert params == {"region": "us", "lang": "en", "contentorigin": "espn", "dates": "20261203", "limit": 1000}
    assert headers["origin"] == "https://www.espn.com" and headers["referer"] == "https://www.espn.com/"
    assert "accept-language" not in {key.lower() for key in headers}       # the session's profile sends its own


def test_an_upstream_failure_is_retried_and_a_not_found_is_not(session, monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    fake = session(Response(503, text=""), Response(200, {"ok": True}))
    assert fetch.fetch_summary(NBA, "401909450") == {"ok": True} and len(fake.sent) == 2
    fake = session(Response(503, text=""))
    with pytest.raises(fetch.EspnUpstreamError):
        fetch.fetch_summary(NBA, "401909450")
    assert len(fake.sent) == 3
    for response in (Response(404, text='{"code":404}'), Response(500, text='{"code":2400}')):
        fake = session(response)
        with pytest.raises(fetch.EspnNotFound):
            fetch.fetch_summary(NBA, "1")
        assert len(fake.sent) == 1


def test_a_page_where_json_was_expected_is_a_block_and_a_wrong_shape_an_upstream_error(session, monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 1)
    session(Response(200, text="<html>Access Denied</html>"))
    with pytest.raises(fetch.EspnBlocked):
        fetch.fetch_summary(NBA, "1")
    session(Response(200, text="[1, 2]"))
    with pytest.raises(fetch.EspnUpstreamError):
        fetch.fetch_summary(NBA, "1")
    session(Response(200, text='[{"id": "1"}]'))
    assert fetch.fetch_positions(NBA) == [{"id": "1"}]                      # the positions call answers a list


def test_an_unknown_team_and_player_are_not_found(session):
    session(Response(200, {}))                                              # the site answers an unknown team with {}
    with pytest.raises(fetch.EspnNotFound, match="team zzz not found"):
        fetch.fetch_team(NBA, "zzz")
    session(Response(400, text='{"code":400}'))
    with pytest.raises(fetch.EspnNotFound, match="player 999999999 not found"):
        fetch.fetch_athlete(NBA, "999999999")


# ---- api.py: checking a league -------------------------------------------------------------------

def test_a_league_of_the_table_passes_without_a_call(monkeypatch):
    calls = answers(monkeypatch, "fetch_leagues", {})
    assert api._league("basketball/nba") == NBA and api._league("?/nba") == NBA
    assert api._league("soccer/all") == "soccer/all"
    assert api._league("?/all") == "soccer/all"          # the league_slug an answer read from a soccer link carries
    assert calls == []


def test_a_league_outside_the_table_is_looked_up_in_the_live_list(monkeypatch):
    monkeypatch.setattr(api, "_sport_leagues", lambda sport: [{"slug": "99999"}] if sport == "cricket" else [])
    assert api._league("?/99999") == "cricket/99999"
    with pytest.raises(NotFound, match="league zzleague not found"):
        api._league("?/zzleague")


def test_leagues_list_of_one_sport(monkeypatch):
    answers(monkeypatch, "fetch_leagues", load("leagues_dropdown_basketball"))
    listing = api.leagues_list("basketball")
    assert listing["sport"] == "basketball" and listing["count"] == 15 == len(listing["leagues"])


# ---- api.py: a known league that has none of a thing ---------------------------------------------

def test_a_league_without_a_team_table_answers_no_rows(monkeypatch):
    answers(monkeypatch, "fetch_team_table", fetch.EspnNoView("team statistics of soccer/eng.1 not found"))
    table = api.leagues_team_statistics("soccer/eng.1")
    assert (table["league_slug"], table["sport"], table["count"], table["teams"]) == ("eng.1", "soccer", 0, [])


def test_a_league_that_reports_no_injuries_answers_no_rows(monkeypatch):
    answers(monkeypatch, "fetch_injuries", fetch.EspnBadRequest("the site rejected injuries"))
    assert api.leagues_injuries("racing/f1")["injuries"] == []


def test_a_real_upstream_failure_is_not_turned_into_an_empty_answer(monkeypatch):
    answers(monkeypatch, "fetch_team_table", fetch.EspnUpstreamError("HTTP 503 for team statistics"))
    with pytest.raises(UpstreamError):
        api.leagues_team_statistics(NBA)


def test_the_long_injury_comment_follows_the_config_switch(monkeypatch):
    answers(monkeypatch, "fetch_injuries", load("injuries_nba"))
    monkeypatch.setattr(config, "ESPN_INJURY_LONG_NOTES", True)
    assert api.leagues_injuries(NBA)["injuries"][0]["long_comment"].startswith("Dort will end his evening")
    monkeypatch.setattr(config, "ESPN_INJURY_LONG_NOTES", False)
    report = api.leagues_injuries(NBA)
    assert report["count"] == 100 and all(row["long_comment"] is None for row in report["injuries"])


def test_transactions_echo_the_page_they_were_asked_for(monkeypatch):
    calls = answers(monkeypatch, "fetch_transactions", load("tx_nba_page_2"))
    page = api.leagues_transactions(NBA, page=2, limit=25)
    assert page["pagination"] == {"page": 2, "items_per_page": 25, "total_pages": 19, "total_count": 453}
    assert calls[0][0][:3] == (NBA, 2, 25)


def test_player_statistics_sort_is_checked_against_the_tables_own_columns(monkeypatch):
    calls = answers(monkeypatch, "fetch_player_table", load("by_nba_page_1"))
    table = api.leagues_player_statistics(NBA, sort=["offensive", "avg_points", "asc"])
    assert table["pagination"]["page"] == 1 and len(table["players"]) == 50
    assert calls[-1][0][5] == "offensive.avgPoints:asc"                     # the site's own name of the column
    with pytest.raises(ValueError, match="sort: no column offensive.zzz"):
        api.leagues_player_statistics(NBA, sort=["offensive", "zzz", "desc"])


def test_player_statistics_sort_sends_the_sites_own_name_of_the_group(monkeypatch):
    table = {"categories": [{"name": "defensiveInterceptions", "names": ["interceptionYards"]}]}
    calls = answers(monkeypatch, "fetch_player_table", table)
    api.leagues_player_statistics("football/nfl", sort=["defensive_interceptions", "interception_yards", "desc"])
    assert calls[-1][0][5] == "defensiveInterceptions.interceptionYards:desc"


def test_player_statistics_position_is_a_group_of_the_league(monkeypatch):
    calls = answers(monkeypatch, "fetch_player_table", load("by_nba_page_1"))
    answers(monkeypatch, "fetch_positions", load("positions_nba"))
    api.leagues_player_statistics(NBA, position="G")
    assert calls[-1][0][6] == "3"
    with pytest.raises(ValueError, match="position: no position group 'QB'"):
        api.leagues_player_statistics(NBA, position="QB")


def test_player_statistics_position_is_for_basketball_only(monkeypatch):
    table = answers(monkeypatch, "fetch_player_table", load("by_nba_page_1"))
    positions = answers(monkeypatch, "fetch_positions", load("positions_nba"))
    for league in ("football/nfl", "hockey/nhl", "baseball/mlb", "soccer/eng.1"):        # their groups answer no rows
        with pytest.raises(ValueError, match="position: only basketball leagues"):
            api.leagues_player_statistics(league, position="G")
    assert table == [] and positions == []                  # refused before any call
    api.leagues_player_statistics("basketball/wnba", position="G")
    assert len(table) == 1


# ---- api.py: games ------------------------------------------------------------------------------

def test_games_list_filters_by_status_itself_and_echoes_the_date(monkeypatch):
    calls = answers(monkeypatch, "fetch_scoreboard", load("scoreboard_nba_20261203"))
    board = api.games_list(NBA, date="20261203", status="post")
    assert (board["league_slug"], board["date"], board["status"], board["count"]) == ("nba", "2026-12-03", "final", 3)
    assert calls[0][0][:2] == (NBA, "20261203") and "post" not in calls[0][0]       # the site has no such filter
    assert api.games_list(NBA, date="20261203", status="pre")["games"] == []
    assert api.games_list(NBA, date="202612")["date"] == "2026-12"
    assert api.games_list(NBA)["date"] is None


def test_games_list_reads_a_date_the_site_refuses_as_a_bad_param(monkeypatch):
    answers(monkeypatch, "fetch_scoreboard", fetch.EspnBadRequest("the site rejected games"))
    with pytest.raises(ValueError, match="date:"):
        api.games_list(NBA, date="19000101")


def test_the_six_views_of_a_game_come_from_one_summary(monkeypatch):
    calls = answers(monkeypatch, "fetch_summary", load("summary_nba_401909450"))
    answers(monkeypatch, "fetch_game_odds", load("odds_nba_401909450"))
    details = api.games_details("401909450", NBA)
    assert (details["id"], details["league_slug"], details["sport"], details["name"]) == (
        "401909450", "nba", "basketball", "Philadelphia 76ers at Atlanta Hawks")
    head = {"id": "401909450", "league_slug": "nba", "name": "Philadelphia 76ers at Atlanta Hawks",
            "date": "2026-12-05T00:00:00Z", "status": "final"}
    for view in (api.games_boxscore, api.games_plays, api.games_lineups, api.games_win_probability, api.games_odds):
        answer = view("401909450", NBA)
        assert {key: answer[key] for key in head} == head
    assert api.games_plays("401909450", NBA)["plays_count"] == 444
    odds = api.games_odds("401909450", NBA)
    assert len(odds["lines"]) == 1 and len(odds["open_close_lines"]) == 7 and odds["predictor"]["name"] == "Matchup Predictor"
    assert [len(side["games"]) for side in odds["recent_games"]] == [5, 5]
    assert all(call[0] == (NBA, "401909450") for call in calls)


def test_a_game_without_an_odds_page_still_answers_its_lines(monkeypatch):
    answers(monkeypatch, "fetch_summary", load("summary_eng_1_401879227"))
    answers(monkeypatch, "fetch_game_odds", fetch.EspnBadRequest("the site rejected odds"))
    odds = api.games_odds("401879227", "soccer/eng.1")
    assert len(odds["lines"]) == 2 and odds["open_close_lines"] == [] and odds["recent_games"] == []


def test_an_unknown_game_is_not_found(monkeypatch):
    answers(monkeypatch, "fetch_summary", fetch.EspnNotFound("game 1 not found"))
    with pytest.raises(NotFound, match="game 1 not found in league nba"):
        api.games_details("1", NBA)
    answers(monkeypatch, "fetch_summary", fetch.EspnBadRequest("the site rejected game 1"))
    with pytest.raises(NotFound, match="game 1 not found in league nba"):
        api.games_plays("1", NBA)


def test_a_sport_whose_games_are_events_answers_the_event_and_empty_views(monkeypatch):
    summary = answers(monkeypatch, "fetch_summary", {})
    answers(monkeypatch, "fetch_event", load("event_ufc_600061400"))
    details = api.games_details("600061400", "mma/ufc")
    assert (details["id"], details["sport"], details["name"]) == ("600061400", "mma", "UFC 334: Gane vs. Hokit")
    assert len(details["competitions"]) == 13 and details["league"]["slug"] == "ufc"
    assert api.games_plays("600061400", "mma/ufc")["plays"] == [] and api.games_odds("600061400", "mma/ufc")["lines"] == []
    assert summary == []
    answers(monkeypatch, "fetch_event", {})
    with pytest.raises(NotFound, match="game 5 not found in league ufc"):
        api.games_details("5", "mma/ufc")


# ---- api.py: teams ------------------------------------------------------------------------------

def test_a_team_and_its_abbreviation_as_a_filter(monkeypatch):
    calls = answers(monkeypatch, "fetch_team", load("team_nba_13"))
    team = api.teams_details("lal", NBA)
    assert (team["league_slug"], team["sport"], team["id"], team["name"]) == ("nba", "basketball", "13", "Los Angeles Lakers")
    assert api._team_id(NBA, {"id": "lal", "league": None}) == "13" and api._team_id(NBA, {"id": "13", "league": None}) == "13"
    assert [call[0] for call in calls] == [(NBA, "lal"), (NBA, "lal")]


def test_an_unknown_team_is_not_found(monkeypatch):
    answers(monkeypatch, "fetch_team", fetch.EspnNotFound("team zzz not found"))
    with pytest.raises(NotFound, match="team zzz not found in league nba"):
        api.teams_details("zzz", NBA)
    answers(monkeypatch, "fetch_roster", fetch.EspnNotFound("team zzz not found"))
    with pytest.raises(NotFound, match="team zzz not found in league nba"):
        api.teams_roster("zzz", NBA)


def test_past_salaries_follow_the_config_switch(monkeypatch):
    answers(monkeypatch, "fetch_roster", load("roster_nba_13"))
    monkeypatch.setattr(config, "ESPN_PAST_SALARIES", True)
    assert max(len(player["salaries"]) for player in api.teams_roster("13", NBA)["players"]) > 1
    monkeypatch.setattr(config, "ESPN_PAST_SALARIES", False)
    roster = api.teams_roster("13", NBA)
    assert roster["count"] == 19 and max(len(player["salaries"]) for player in roster["players"]) == 1


def test_a_config_switch_is_part_of_the_cache_key(monkeypatch):
    """Turned off, a switch takes its value out of every answer at once: an
    answer cached while it was on is under another key."""
    keys = []

    def cached_call(namespace, data, fn, ttl):
        keys.append((namespace, dict(data)))
        return fn(**data)
    monkeypatch.setattr(api, "cached_call", cached_call)
    answers(monkeypatch, "fetch_roster", load("roster_nba_13"))
    answers(monkeypatch, "fetch_injuries", load("injuries_nba"))
    for switch in (True, False):
        monkeypatch.setattr(config, "ESPN_PAST_SALARIES", switch)
        monkeypatch.setattr(config, "ESPN_INJURY_LONG_NOTES", switch)
        roster, report = api.teams_roster("13", NBA), api.leagues_injuries(NBA)
        assert (max(len(player["salaries"]) for player in roster["players"]) > 1) is switch
        assert any(row["long_comment"] for row in report["injuries"]) is switch
    assert keys == [("espn.roster", {"league": NBA, "team": "13", "past_salaries": True}),
                    ("espn.injuries", {"league": NBA, "team": None, "long_notes": True}),
                    ("espn.roster", {"league": NBA, "team": "13", "past_salaries": False}),
                    ("espn.injuries", {"league": NBA, "team": None, "long_notes": False})]


def test_a_soccer_schedule_adds_the_games_to_come(monkeypatch):
    played = {"team": {"id": "359", "displayName": "Arsenal"}, "events": [{"id": "1", "name": "A at B"}]}
    coming = {"events": [{"id": "1", "name": "A at B"}, {"id": "2", "name": "C at D"}]}
    calls = answers(monkeypatch, "fetch_schedule", played, coming)
    schedule = api.teams_schedule("359", "soccer/eng.1")
    assert [game["id"] for game in schedule["games"]] == ["1", "2"]
    assert calls[1][1] == {"fixture": "true"}
    calls = answers(monkeypatch, "fetch_schedule", load("schedule_nba_13"))
    assert len(api.teams_schedule("13", NBA)["games"]) == 82 and len(calls) == 1


def test_a_team_without_statistics_answers_its_head_and_no_stats(monkeypatch):
    answers(monkeypatch, "fetch_team", load("team_nba_13"))
    answers(monkeypatch, "fetch_team_statistics", fetch.EspnNotFound("no statistics"))
    statistics = api.teams_statistics("13", NBA, season=1950)
    assert statistics["team"]["name"] == "Los Angeles Lakers" and not statistics["stats"]


# ---- api.py: players ----------------------------------------------------------------------------

def athlete_calls(monkeypatch, parts):
    """fetch_athlete answering by part: {None: record, "overview": ..., "stats": ...}; an exception is raised."""
    calls = []

    def fake(league, player, part=None, **params):
        calls.append((league, player, part, params))
        answer = parts[part]
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(api, "fetch_athlete", fake)
    return calls


def test_a_player_is_the_record_with_the_overview_and_the_bio(monkeypatch):
    calls = athlete_calls(monkeypatch, {None: load("athlete_nba_1966"), "overview": load("athlete_overview_nba_1966"),
                                        "bio": load("athlete_bio_nba_1966")})
    player = api.players_details("1966", NBA)
    assert (player["league_slug"], player["sport"], player["id"], player["name"]) == ("nba", "basketball", "1966", "LeBron James")
    assert len(player["awards"]) == 12 and len(player["news"]) == 13
    assert sorted(call[2] or "" for call in calls) == ["", "bio", "overview"]


def test_a_player_of_a_sport_without_a_bio_still_answers(monkeypatch):
    athlete_calls(monkeypatch, {None: load("athlete_golf_3470"), "overview": fetch.EspnNotFound("x"),
                                "bio": fetch.EspnNoView("player 3470 not found")})       # the site's 500 for a golfer's bio
    player = api.players_details("3470", "golf/pga")
    assert (player["id"], player["name"], player["awards"]) == ("3470", "Rory McIlroy", [])
    assert (player["league_slug"], player["sport"]) == ("pga", "golf")      # a golfer's record names no sport


def test_an_unknown_player_is_not_found_on_every_player_endpoint(monkeypatch):
    gone = fetch.EspnNotFound("player 999999999 not found")
    athlete_calls(monkeypatch, {None: gone, "overview": gone, "bio": gone, "gamelog": gone, "splits": gone,
                                "stats": fetch.EspnNoView("player 999999999 not found")})    # stats answers the site's 500
    for endpoint in (api.players_details, api.players_game_log, api.players_statistics, api.players_splits):
        with pytest.raises(NotFound, match="player 999999999 not found in league nba"):
            endpoint("999999999", NBA)


def test_a_known_player_of_a_sport_without_the_table_answers_no_rows(monkeypatch):
    none = fetch.EspnNotFound("Statistics not found")
    athlete_calls(monkeypatch, {None: load("athlete_tennis_296"), "stats": none, "splits": none, "gamelog": none})
    statistics = api.players_statistics("296", "tennis/atp")
    assert (statistics["player_id"], statistics["league_slug"], statistics["tables"]) == ("296", "atp", [])
    assert api.players_splits("296", "tennis/atp")["groups"] == []
    assert api.players_game_log("296", "tennis/atp")["games"] == []


def test_player_tables_pass_their_filters_on(monkeypatch):
    calls = athlete_calls(monkeypatch, {"gamelog": load("athlete_gamelog_nba_1966"), "stats": load("athlete_stats_nba_1966"),
                                        "splits": load("athlete_splits_nba_1966")})
    assert api.players_game_log("1966", NBA, season=2025)["count"] == 20
    assert api.players_statistics("1966", NBA, season_type="3")["count"] == 3
    assert api.players_splits("1966", NBA)["count"] == 6
    assert [(call[2], call[3]) for call in calls] == [("gamelog", {"season": 2025}), ("stats", {"seasontype": "3"}),
                                                     ("splits", {"season": None})]


# ---- api.py: news and search ---------------------------------------------------------------------

def test_news_list_keeps_to_its_limit(monkeypatch):
    calls = answers(monkeypatch, "fetch_news", load("news_nba_limit50"))
    news = api.news_list(NBA, limit=7)
    assert (news["league_slug"], news["count"], len(news["articles"])) == ("nba", 7, 7)
    assert calls[0][0] == (NBA, 7, None)


def test_an_article_falls_back_to_the_content_api(monkeypatch):
    answers(monkeypatch, "fetch_article", fetch.EspnNotFound("article not found"))
    second = answers(monkeypatch, "fetch_article_content", load("article_content_api_50690481"))
    article = api.news_details("50690481")
    assert article["id"] == "50690481" and article["story"].startswith("DALLAS --") and len(second) == 1
    answers(monkeypatch, "fetch_article", load("article_core_noslug"))
    second = answers(monkeypatch, "fetch_article_content", {})
    assert api.news_details("50690481")["byline"] == "Tim MacMahon" and second == []


def test_an_unknown_article_is_not_found(monkeypatch):
    answers(monkeypatch, "fetch_article", fetch.EspnNotFound("article not found"))
    answers(monkeypatch, "fetch_article_content", fetch.EspnBadRequest("the site rejected the article"))
    with pytest.raises(NotFound, match="article 1 not found"):
        api.news_details("1")


def test_search_echoes_the_query_and_the_public_type(monkeypatch):
    calls = answers(monkeypatch, "fetch_search", load("search_type_player"))
    found = api.search("lebron", type="clips", limit=5)
    assert (found["query"], found["type"], found["count"]) == ("lebron", "video", 9)
    assert calls[0][0] == ("lebron", 5, "clips")
    answers(monkeypatch, "fetch_search", load("search_nonsense"))
    assert api.search("zzzzqqq") == {"query": "zzzzqqq", "type": None, "count": 0, "types": [], "results": []}
