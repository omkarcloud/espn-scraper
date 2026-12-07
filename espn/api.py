"""The /espn/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching (cache.cached_call) sits here, on the upstream pieces as well as
on the answers, so endpoints that read the same thing pay one fetch:

  espn.summary     one game summary, parsed once: games/details, boxscore,
                   plays, lineups, win-probability and odds are six views
                   of it. A final game is kept for hours, a live one for
                   seconds (cache_config.py)
  espn.team        a team's record: teams/details answers it, and every
                   `team` filter given as an abbreviation reads its id there
  espn.leagues     a sport's league list: leagues/list answers it, and a
                   league newer than the built-in table is found in it

Every `league` is checked before a call is made (the table in
league_table.py, else the live list), so an unknown league is a 404 with a
plain message, and a 400 / 404 from the site on a known league means "this
league has none of that": an empty answer, not an error.
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import config
from cache import cached_call
from espn import cache_config as ttl
from espn import parsers
from espn import refs
from espn.clean import snake
from espn.fetch import (EspnBadRequest, EspnNotFound, fetch_article, fetch_article_content, fetch_athlete,
                        fetch_depth_chart, fetch_event, fetch_game_odds, fetch_injuries, fetch_leaders, fetch_league_odds,
                        fetch_leagues, fetch_news, fetch_player_table, fetch_positions, fetch_rankings, fetch_roster,
                        fetch_schedule, fetch_scoreboard, fetch_search, fetch_seasons, fetch_soccer_leaders,
                        fetch_standings, fetch_summary, fetch_team, fetch_team_statistics, fetch_team_table, fetch_teams,
                        fetch_transactions)
from espn.league_table import LEAGUES, SPORTS
from scraper_utils import fanout

SPORT_WORKERS = 6           # leagues/list without a sport reads the 17 lists side by side, once a day
PLAYER_WORKERS = 3          # players/details is three calls (record, overview, bio)

_NONE = (EspnNotFound, EspnBadRequest)      # what the site answers on a known league that has none of a thing


# ---- pools -----------------------------------------------------------------------------

_pools = {}
_pools_lock = threading.Lock()


def _pool(name, workers):
    """A long-lived worker pool: each worker keeps its own HTTP session between calls."""
    with _pools_lock:
        if name not in _pools:
            _pools[name] = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"espn-{name}")
        return _pools[name]


# ---- leagues: the list, and checking a `league` ----------------------------------------

def _fetch_sport_leagues(sport):
    return parsers.parse_leagues(fetch_leagues(sport), sport)


def _sport_leagues(sport):
    return cached_call("espn.leagues", {"sport": sport}, _fetch_sport_leagues, ttl.LEAGUES_CACHE)


def _all_leagues():
    lists = fanout.on_pool(_pool("sports", SPORT_WORKERS), [partial(_sport_leagues, sport) for sport in SPORTS])
    return [row for rows in lists for row in rows]


def leagues_list(sport=None):
    rows = _sport_leagues(sport) if sport else _all_leagues()
    return {"sport": sport, "count": len(rows), "leagues": rows}


def _league(league):
    """The checked "<sport>/<slug>" of a resolved `league`. A slug of the
    built-in table passes as it is; any other is looked up in the live
    list. Unknown -> NotFound."""
    sport, slug = refs.league_parts(league)
    row = LEAGUES.get(slug)
    if row and sport in (row[0], "?"):
        return refs.league_of(row[0], slug)
    if slug == "all" and sport in ("soccer", "?"):      # every soccer league at once: the site's own pseudo-league
        return refs.league_of("soccer", "all")           # (an answer read from a soccer link says league_slug "all")
    for candidate in ([sport] if sport != "?" else SPORTS):
        if any(known["slug"] == slug for known in _sport_leagues(candidate)):
            return refs.league_of(candidate, slug)
    raise EspnNotFound(f"league {slug} not found; /leagues/list has every league")


def _league_slug(league):
    return refs.league_parts(league)[1]


def _or_none(fn):
    """fn(), or None when the site says a known league has none of it."""
    try:
        return fn()
    except _NONE:
        return None


def _with_league(answer, league):
    """`league` first in an answer: the slug a caller passes back."""
    sport, slug = refs.league_parts(league)
    return {"league_slug": slug, "sport": sport, **answer}


# ---- leagues/* -------------------------------------------------------------------------

def _seasons(league):
    return _with_league(parsers.parse_seasons(_or_none(lambda: fetch_seasons(league)) or {}), league)


def leagues_seasons(league):
    return cached_call("espn.seasons", {"league": _league(league)}, _seasons, ttl.SEASONS_CACHE)


def _standings(league, season, season_type, level):
    raw = _or_none(lambda: fetch_standings(league, season, season_type, level)) or {}
    return _with_league(parsers.parse_standings(raw), league)


def leagues_standings(league, season=None, season_type=None, level=None):
    data = {"league": _league(league), "season": season, "season_type": season_type, "level": level}
    return cached_call("espn.standings", data, _standings, ttl.STANDINGS_CACHE)


def _teams(league, page, limit):
    parsed = parsers.parse_teams(_or_none(lambda: fetch_teams(league, page, limit)) or {})
    rows = parsed["teams"]
    return _with_league({**parsed, "pagination": {"page": page, "items_per_page": limit, "total_pages": None,
                                                  "total_count": None, "has_next": len(rows) >= limit}}, league)


def leagues_teams(league, page=1, limit=50):
    return cached_call("espn.teams", {"league": _league(league), "page": page, "limit": limit}, _teams, ttl.TEAMS_CACHE)


def _leaders(league, season, limit):
    if refs.league_parts(league)[0] == "soccer":         # the leaders call is 404 for soccer; its page reads this one
        parsed = parsers.parse_soccer_leaders(_or_none(lambda: fetch_soccer_leaders(league, season)) or {})
        for category in parsed["categories"]:
            category["leaders"] = category["leaders"][:limit]
    else:
        parsed = parsers.parse_leaders(_or_none(lambda: fetch_leaders(league, season, limit)) or {})
    return _with_league({**parsed, "count": len(parsed["categories"])}, league)


def leagues_leaders(league, season=None, limit=10):
    data = {"league": _league(league), "season": season, "limit": limit}
    return cached_call("espn.leaders", data, _leaders, ttl.STATISTICS_CACHE)


def _fetch_table_names(league):
    """{group: {snake_case key: the site's own "<group>.<stat>"}} of a league's player table."""
    raw = _or_none(lambda: fetch_player_table(league, 1, 1)) or {}
    names = {}
    for category in raw.get("categories") or []:
        if isinstance(category, dict) and category.get("names"):
            # the site sorts on its own names of both parts (a group can be camelCase too: defensiveInterceptions)
            names.setdefault(snake(category.get("name") or ""), {snake(n): f"{category.get('name') or ''}.{n}" for n in category["names"]})
    return names


def _fetch_position_ids(league):
    return parsers.parse_positions(_or_none(lambda: fetch_positions(league)) or [])


def _site_sort(league, sort):
    """('offensive', 'avg_points', 'desc') -> the site's 'offensive.avgPoints:desc'."""
    if not sort:
        return None
    group, key, direction = sort
    names = cached_call("espn.table_names", {"league": league}, _fetch_table_names, ttl.SEASONS_CACHE)
    real = (names.get(group) or {}).get(snake(key))
    if not real:
        known = ", ".join(f"{g}.{k}" for g, keys in names.items() for k in list(keys)[:2]) or "none: this league has no player table"
        raise ValueError(f"sort: no column {group}.{key} in this league's player table; use <group>.<key> of the answer's "
                         f"`columns` ({known} ...).")
    return f"{real}:{direction}"


POSITION_SPORTS = ("basketball",)       # the only player tables the site filters by position (2026-12-07: the NFL,
                                        # college football, MLB and NHL groups answer no rows, soccer has no table)


def _site_position(league, position):
    if not position:
        return None
    if refs.league_parts(league)[0] not in POSITION_SPORTS:
        raise ValueError("position: only basketball leagues (nba, wnba, mens-college-basketball, "
                         "womens-college-basketball) filter players by position; leave it out for this league.")
    ids = cached_call("espn.positions", {"league": league}, _fetch_position_ids, ttl.SEASONS_CACHE)
    found = ids.get(position.lower()) or (position if position in ids.values() else None)
    if not found:
        known = ", ".join(sorted(k.upper() for k in ids if len(k) <= 3)) or "none"
        raise ValueError(f"position: no position group {position!r} in this league; one of: {known}.")
    return found


def _player_statistics(league, season, season_type, sort, position, conference, qualified, page, limit):
    raw = _or_none(lambda: fetch_player_table(league, page, limit, season, season_type, _site_sort(league, sort),
                                              _site_position(league, position), conference, qualified)) or {}
    parsed = parsers.parse_player_table(raw)
    # the site echoes the page it was asked for only when it has rows; a page past the end still says its number
    parsed["pagination"]["page"] = page
    parsed["pagination"]["items_per_page"] = limit
    if parsed["pagination"]["total_count"]:
        parsed["pagination"]["total_pages"] = -(-parsed["pagination"]["total_count"] // limit)
    return _with_league(parsed, league)


def leagues_player_statistics(league, season=None, season_type=None, sort=None, position=None, conference=None,
                              qualified=None, page=1, limit=50):
    data = {"league": _league(league), "season": season, "season_type": season_type, "sort": sort, "position": position,
            "conference": conference, "qualified": qualified, "page": page, "limit": limit}
    return cached_call("espn.player_statistics", data, _player_statistics, ttl.STATISTICS_CACHE)


def _team_table(league, season, season_type):
    parsed = parsers.parse_team_table(_or_none(lambda: fetch_team_table(league, season, season_type)) or {})
    return _with_league({**parsed, "count": len(parsed["teams"])}, league)


def leagues_team_statistics(league, season=None, season_type=None):
    data = {"league": _league(league), "season": season, "season_type": season_type}
    return cached_call("espn.team_statistics", data, _team_table, ttl.STATISTICS_CACHE)


def _injuries(league, team, long_notes):
    raw = _or_none(lambda: fetch_injuries(league, team)) or {}
    return _with_league(parsers.parse_injuries(raw, long_notes=long_notes), league)


def leagues_injuries(league, team=None):
    league = _league(league)
    # the switch is part of the key: turned off, no answer cached with the long comments is served
    data = {"league": league, "team": _team_id(league, team) if team else None, "long_notes": bool(config.ESPN_INJURY_LONG_NOTES)}
    return cached_call("espn.injuries", data, _injuries, ttl.INJURIES_CACHE)


def _transactions(league, season, date, team, page, limit):
    parsed = parsers.parse_transactions(_or_none(lambda: fetch_transactions(league, page, limit, season, date, team)) or {})
    parsed["pagination"]["page"] = page
    parsed["pagination"]["items_per_page"] = limit
    if parsed["pagination"]["total_count"]:
        parsed["pagination"]["total_pages"] = -(-parsed["pagination"]["total_count"] // limit)
    return _with_league(parsed, league)


def leagues_transactions(league, season=None, date=None, team=None, page=1, limit=25):
    league = _league(league)
    data = {"league": league, "season": season, "date": date, "team": _team_id(league, team) if team else None,
            "page": page, "limit": limit}
    return cached_call("espn.transactions", data, _transactions, ttl.TRANSACTIONS_CACHE)


def _rankings(league, season, week):
    parsed = parsers.parse_rankings(_or_none(lambda: fetch_rankings(league, season, week)) or {})
    return _with_league({**parsed, "count": len(parsed["rankings"])}, league)


def leagues_rankings(league, season=None, week=None):
    data = {"league": _league(league), "season": season, "week": week}
    return cached_call("espn.rankings", data, _rankings, ttl.RANKINGS_CACHE)


def _league_odds(league):
    return _with_league(parsers.parse_league_odds(_or_none(lambda: fetch_league_odds(league)) or {}), league)


def leagues_odds(league):
    return cached_call("espn.league_odds", {"league": _league(league)}, _league_odds, ttl.ODDS_CACHE)


# ---- games/list ------------------------------------------------------------------------

def _scoreboard(league, date, week, season_type, group, limit):
    try:
        raw = fetch_scoreboard(league, date, week, season_type, group, limit)
    except EspnNotFound:
        raw = {}
    except EspnBadRequest:
        raise ValueError("date: the site has no games list for this league with these date, week and group values.")
    return _with_league(parsers.parse_scoreboard(raw), league)


def _scoreboard_ttl(data, result):
    states = {parsers.game_state(game) for game in result.get("games") or []}
    for game in result.get("games") or []:
        states |= {(c.get("status") or {}).get("state") for c in game.get("competitions") or []}
    if "live" in states:
        return ttl.SCOREBOARD_LIVE_CACHE
    return ttl.SCOREBOARD_FINAL_CACHE if states and states <= {"final"} else ttl.SCOREBOARD_SCHEDULED_CACHE


def games_list(league, date=None, week=None, season_type=None, group=None, status=None, limit=100):
    data = {"league": _league(league), "date": date, "week": week, "season_type": season_type, "group": group, "limit": limit}
    board = cached_call("espn.scoreboard", data, _scoreboard, _scoreboard_ttl)
    games = board["games"]
    if status:                                          # ours: the site has no such filter
        wanted = refs.STATE_NAMES[status]
        games = [g for g in games if parsers.game_state(g) == wanted
                 or any((c.get("status") or {}).get("state") == wanted for c in g.get("competitions") or [])]
    return {**{k: v for k, v in board.items() if k != "games"}, "date": _shown_date(date), "status": refs.STATE_NAMES.get(status),
            "count": len(games), "games": games}


def _shown_date(dates):
    """'20261203' / '202612' / '2026' -> '2026-12-03' / '2026-12' / '2026'."""
    if not dates:
        return None
    return "-".join(part for part in (dates[:4], dates[4:6], dates[6:8]) if part)


# ---- one game --------------------------------------------------------------------------

def _is_event_sport(league):
    return refs.league_parts(league)[0] in refs.EVENT_SPORTS


def _fetch_summary(league, game):
    """One game, parsed once into the six views. A sport whose games are
    events (a tournament, a card, a race weekend) has no summary: its
    event is the details and the other views are empty."""
    if _is_event_sport(league):
        try:
            raw = fetch_event(league, game)
        except EspnBadRequest:
            raise EspnNotFound(f"game {game} not found")
        event = parsers.parse_event(raw)
        if not event["id"]:
            raise EspnNotFound(f"game {game} not found")
        views = parsers.parse_summary({})
        views["details"] = {**views["details"], **event, "league": {"id": None, "slug": _league_slug(league), "name": None,
                                                                     "abbreviation": None}}
        return views
    try:
        raw = fetch_summary(league, game)
    except EspnBadRequest:
        raise EspnNotFound(f"game {game} not found")
    views = parsers.parse_summary(raw, long_notes=config.ESPN_INJURY_LONG_NOTES)
    if not views["details"]["id"]:
        views["details"]["id"] = game
    return views


def _summary_ttl(data, result):
    state = ((result.get("details") or {}).get("status") or {}).get("state")
    states = {state} | {(c.get("status") or {}).get("state") for c in (result.get("details") or {}).get("competitions") or []}
    if "live" in states:
        return ttl.GAME_LIVE_CACHE
    return ttl.GAME_FINAL_CACHE if states - {None} <= {"final"} and states - {None} else ttl.GAME_SCHEDULED_CACHE


def _summary(league, game):
    league = _league(league)
    try:
        return league, cached_call("espn.summary", {"league": league, "game": game}, _fetch_summary, _summary_ttl)
    except EspnNotFound:
        raise EspnNotFound(f"game {game} not found in league {_league_slug(league)}")


def _game_head(league, views):
    details = views["details"]
    return {"id": details.get("id"), "league_slug": _league_slug(league), "name": details.get("name"),
            "date": details.get("date"), "status": (details.get("status") or {}).get("state")}


def games_details(game, league):
    league, views = _summary(league, game)
    details = views["details"]
    return {"id": details.get("id"), "league_slug": _league_slug(league), "sport": refs.league_parts(league)[0],
            **{k: v for k, v in details.items() if k != "id"}}


def games_boxscore(game, league):
    league, views = _summary(league, game)
    return {**_game_head(league, views), **views["boxscore"]}


def games_plays(game, league):
    league, views = _summary(league, game)
    return {**_game_head(league, views), **views["plays"]}


def games_lineups(game, league):
    league, views = _summary(league, game)
    return {**_game_head(league, views), **views["lineups"]}


def games_win_probability(game, league):
    league, views = _summary(league, game)
    return {**_game_head(league, views), **views["win_probability"]}


def _odds_page(league, game):
    """The game's odds page; pro leagues have one, others answer 400 / 404."""
    return parsers.parse_odds_page(_or_none(lambda: fetch_game_odds(league, game)) or {})


def games_odds(game, league):
    league, views = _summary(league, game)
    odds = dict(views["odds"])
    page = {"page_lines": [], "predictor": None, "recent_games": []}
    if not _is_event_sport(league):
        page = cached_call("espn.odds_page", {"league": league, "game": game}, _odds_page, ttl.ODDS_CACHE)
    return {**_game_head(league, views), "lines": odds["lines"], "open_close_lines": page["page_lines"],
            "against_the_spread": odds["against_the_spread"], "predictor": odds["predictor"] or page["predictor"],
            "recent_games": page.get("recent_games") or []}


# ---- teams -----------------------------------------------------------------------------

def _fetch_team(league, team):
    return _with_league(parsers.parse_team(fetch_team(league, team)), league)


def _team(league, team):
    """A team's record (cached). Unknown team -> NotFound."""
    try:
        return cached_call("espn.team", {"league": league, "team": team}, _fetch_team, ttl.TEAM_CACHE)
    except EspnNotFound:
        raise EspnNotFound(f"team {team} not found in league {_league_slug(league)}")


def _team_id(league, team):
    """The numeric id of a `team` filter ({"id", "league"} from the
    schema): an abbreviation is read from the team's record."""
    ref = team["id"] if isinstance(team, dict) else team
    return ref if ref.isdigit() else _team(league, ref)["id"]


def teams_details(team, league):
    return _team(_league(league), team)


def _roster(league, team, past_salaries):
    parsed = parsers.parse_roster(fetch_roster(league, team), past_salaries=past_salaries)
    return _with_league(parsed, league)


def teams_roster(team, league):
    league = _league(league)
    # the switch is part of the key: turned off, no answer cached with the past salaries is served
    data = {"league": league, "team": team, "past_salaries": bool(config.ESPN_PAST_SALARIES)}
    try:
        return cached_call("espn.roster", data, _roster, ttl.ROSTER_CACHE)
    except EspnNotFound:
        raise EspnNotFound(f"team {team} not found in league {_league_slug(league)}")


def _schedule(league, team, season, season_type):
    raw = fetch_schedule(league, team, season, season_type)
    if refs.league_parts(league)[0] == "soccer" and not season:
        # soccer answers the games played; the games to come are a second call (fixture=true)
        upcoming = _or_none(lambda: fetch_schedule(league, team, season, season_type, fixture="true")) or {}
        seen = {e.get("id") for e in raw.get("events") or [] if isinstance(e, dict)}
        raw = {**raw, "events": [*(raw.get("events") or []),
                                 *[e for e in upcoming.get("events") or [] if isinstance(e, dict) and e.get("id") not in seen]]}
    return _with_league(parsers.parse_schedule(raw), league)


def teams_schedule(team, league, season=None, season_type=None):
    league = _league(league)
    data = {"league": league, "team": team, "season": season, "season_type": season_type}
    try:
        return cached_call("espn.schedule", data, _schedule, ttl.SCHEDULE_CACHE)
    except EspnNotFound:
        raise EspnNotFound(f"team {team} not found in league {_league_slug(league)}")


def _team_statistics(league, team, season):
    head = _team(league, team)                           # an unknown team is a 404 here; the site's own 404 below
    raw = _or_none(lambda: fetch_team_statistics(league, head["id"], season)) or {}    # means "no statistics kept"
    parsed = parsers.parse_team_statistics(raw)
    if parsed["team"] is None:
        parsed["team"] = {k: head.get(k) for k in ("id", "name", "short_name", "abbreviation", "location", "nickname", "slug",
                                                   "color", "alternate_color", "logo", "link", "record", "standing")}
    return _with_league(parsed, league)


def teams_statistics(team, league, season=None):
    data = {"league": _league(league), "team": team, "season": season}
    return cached_call("espn.team_stats", data, _team_statistics, ttl.STATISTICS_CACHE)


def _depth_chart(league, team):
    return _with_league(parsers.parse_depth_chart(fetch_depth_chart(league, team)), league)


def teams_depth_chart(team, league):
    league = _league(league)
    try:
        return cached_call("espn.depth_chart", {"league": league, "team": team}, _depth_chart, ttl.ROSTER_CACHE)
    except EspnNotFound:
        raise EspnNotFound(f"team {team} not found in league {_league_slug(league)}")


# ---- players ---------------------------------------------------------------------------

def _player(league, player):
    """The record, with the overview and bio the player page also loads;
    those two only add to it, so one of them missing does not fail the answer."""
    record, overview, bio = fanout.on_pool(_pool("player", PLAYER_WORKERS), [
        partial(fetch_athlete, league, player),
        partial(_or_none, partial(fetch_athlete, league, player, "overview")),
        partial(_or_none, partial(fetch_athlete, league, player, "bio")),
    ])
    parsed = parsers.parse_player(record, overview, bio)
    if not parsed.get("id"):
        raise EspnNotFound(f"player {player} not found")
    if not parsed.get("sport"):                          # a golfer's record names no sport: the league's own
        parsed["sport"] = refs.league_parts(league)[0]
    return _with_league(parsed, league)


def _player_call(namespace, data, fn):
    try:
        return cached_call(namespace, data, fn, ttl.PLAYER_CACHE)
    except EspnNotFound:
        raise EspnNotFound(f"player {data['player']} not found in league {_league_slug(data['league'])}")


def players_details(player, league):
    return _player_call("espn.player", {"league": _league(league), "player": player}, _player)


def _player_part(league, player, part, parse, **params):
    """One of a player's tables. The site answers 404 both for an unknown
    player and for a sport it keeps no such table for: the player's own
    record tells the two apart."""
    try:
        raw = fetch_athlete(league, player, part, **params)
    except EspnNotFound:
        fetch_athlete(league, player)                    # unknown player -> NotFound
        raw = {}
    return {"player_id": player, **_with_league(parse(raw), league)}


def _game_log(league, player, season):
    return _player_part(league, player, "gamelog", parsers.parse_game_log, season=season)


def players_game_log(player, league, season=None):
    return _player_call("espn.game_log", {"league": _league(league), "player": player, "season": season}, _game_log)


def _player_statistics_of(league, player, season_type):
    return _player_part(league, player, "stats", parsers.parse_player_statistics, seasontype=season_type)


def players_statistics(player, league, season_type=None):
    data = {"league": _league(league), "player": player, "season_type": season_type}
    return _player_call("espn.player_stats", data, _player_statistics_of)


def _splits(league, player, season):
    return _player_part(league, player, "splits", parsers.parse_splits, season=season)


def players_splits(player, league, season=None):
    return _player_call("espn.splits", {"league": _league(league), "player": player, "season": season}, _splits)


# ---- news and search -------------------------------------------------------------------

def _news(league, team, limit):
    parsed = parsers.parse_news(_or_none(lambda: fetch_news(league, limit, team)) or {})
    parsed["articles"] = parsed["articles"][:limit]
    parsed["count"] = len(parsed["articles"])
    return _with_league(parsed, league)


def news_list(league, team=None, limit=25):
    league = _league(league)
    data = {"league": league, "team": _team_id(league, team) if team else None, "limit": limit}
    return cached_call("espn.news", data, _news, ttl.NEWS_CACHE)


def _article(article):
    """One story: the story page's own article call, else the content API
    (an older story the first no longer serves)."""
    try:
        parsed = parsers.parse_article(fetch_article(article))
    except _NONE:
        parsed = None
    if not parsed or not parsed.get("headline"):
        try:
            parsed = parsers.parse_article(fetch_article_content(article))
        except EspnBadRequest:
            parsed = None
    if not parsed:
        raise EspnNotFound(f"article {article} not found")
    return parsed


def news_details(article):
    return cached_call("espn.article", {"article": article}, _article, ttl.ARTICLE_CACHE)


def _search(query, type, limit):
    parsed = parsers.parse_search(fetch_search(query, limit, type))
    return {"query": query, "type": next((name for name, token in refs.SEARCH_TYPES.items() if token == type), None),
            **parsed}


def search(query, type=None, limit=10):
    return cached_call("espn.search", {"query": query, "type": type, "limit": limit}, _search, ttl.SEARCH_CACHE)
