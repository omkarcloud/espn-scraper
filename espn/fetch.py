"""ESPN transport: plain curl_cffi with chrome TLS on the JSON API that
www.espn.com's own pages call. No browser, no login, no cookie and no
token. One session per request thread on the exit config.ESPN_EXIT names
(the server's own IP in production); a retryable failure drops the session,
so the retry rides a fresh connection.

Three upstreams (every surface answered 200 from the pod on 2026-12-05,
notes/config/espn.md):

  the site API   https://site.web.api.espn.com   every call carries
                 region=us&lang=en&contentorigin=espn (odds are in the
                 answer only with region=us). {s} = sport, {l} = league.
    apis/site/v2/leagues/dropdown?sport={s}        the leagues of a sport
    apis/common/v3/sports/{s}/{l}/seasons          seasons and their parts
    apis/v2/sports/{s}/{l}/standings               standings (season, seasontype, level, sort)
    apis/site/v2/sports/{s}/{l}/teams              teams (limit up to 1,000, page)
    apis/site/v3/sports/{s}/{l}/leaders            stat leaders (season, limit per category)
    apis/site/v2/sports/soccer/{l}/statistics      soccer's leaders (the call above is 404 for soccer)
    apis/common/v3/sports/{s}/{l}/statistics/byathlete   the player table (page, limit, sort, ...)
    apis/common/v3/sports/{s}/{l}/statistics/byteam      the team table
    apis/site/v2/sports/{s}/{l}/injuries           injuries (team)
    apis/site/v2/sports/{s}/{l}/transactions       transactions (page, limit, season, dates, team)
    apis/site/v2/sports/{s}/{l}/rankings           polls and rankings (seasons, weeks)
    apis/v3/sports/{s}/{l}/odds                    today's lines
    apis/site/v2/sports/{s}/{l}/scoreboard         games of a day / month / year / week
    apis/site/v2/sports/{s}/{l}/scoreboard/{id}    one event of the scoreboard (tennis, golf, MMA, racing)
    apis/site/v2/sports/{s}/{l}/summary?event=     one game in full
    apis/site/v2/sports/{s}/{l}/games/{id}/odds    one game's odds page
    apis/site/v2/sports/{s}/{l}/teams/{id}[/roster|/schedule|/statistics|/depthcharts]
    apis/common/v3/sports/{s}/{l}/athletes/{id}[/overview|/bio|/gamelog|/stats|/splits]
    apis/site/v2/sports/{s}/{l}/news               headlines (limit up to 50, team)
    apis/search/v2                                 site search (query, type, limit up to 100)

  the article call   https://secure.espn.com/core/story/_/id/{id}?render=true&partial=article&xhr=1...
                 the call a story page makes for the next article: the
                 whole story as JSON.
  the content API    https://content.core.api.espn.com/v1/sports/news/{id}
                 the same story, used when the article call does not have it.

What the site answers for a thing it does not have differs by call (404, a
400, an empty object or a 200 with empty lists). The team and player calls
turn each into EspnNotFound here; for a league's own calls api.py checks
the league first, so a 400 / 404 there means "this league has none". The
site's own error texts name internal hosts and are never passed on.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  EspnUpstreamError  transport failure / 5xx / unexpected body   retryable
  EspnBlocked        401 / 403 / 429 / a challenge page          retryable
  EspnBadRequest     the site rejected the parameters (400)      never retried
  EspnNotFound       unknown league / game / team / player       never retried
"""
import threading

import config
import egress
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions

IMPERSONATE = "chrome"
API_TIMEOUT = 40            # the largest answers (a season of games, NFL statistics) are 10-15 MB

API = "https://site.web.api.espn.com"
ARTICLE_API = "https://secure.espn.com/core/story/_/id"
CONTENT_API = "https://content.core.api.espn.com/v1/sports/news"

# What the site's pages add to every API call. region=us is what puts the
# odds in an answer (the caller's own IP does not matter).
SITE_PARAMS = {"region": "us", "lang": "en", "contentorigin": "espn"}
# The article call's own fixed params, as a story page sends them.
ARTICLE_PARAMS = {"render": "true", "partial": "article", "xhr": "1", "device": "desktop", "lang": "en",
                  "region": "us", "site": "espn", "edition-host": "espn.com", "site-type": "full"}
# The search call's own fixed params, as the search page sends them.
SEARCH_PARAMS = {"region": "us", "lang": "en", "page": "1", "platform": "web", "features": "multiview",
                 "dtciVideoSearch": "true", "playabilitySource": "playbackId"}

# The headers of a call www.espn.com's page makes to the site API.
API_HEADERS = {
    "accept": "*/*",
    "origin": "https://www.espn.com",
    "priority": "u=1, i",
    "referer": "https://www.espn.com/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
}
# The headers of the article call a story page makes (same site: secure.espn.com).
ARTICLE_HEADERS = dict(API_HEADERS)

MAX_SCOREBOARD_LIMIT = 1000     # 1,001 silently answers 25 games
MAX_TEAMS_LIMIT = 1000
MAX_TABLE_LIMIT = 1000          # the player table and transactions: a larger value silently answers 25
MAX_NEWS_LIMIT = 50
MAX_SEARCH_LIMIT = 100          # the site refuses more: "limit must be equal or less than 100"


class EspnUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class EspnBlocked(EspnUpstreamError, Blocked):
    """401 / 403 / 429, or a page where JSON was expected — retryable."""


class EspnBadRequest(BadRequest):
    """The site rejected the parameters (HTTP 400) — never retried."""


class EspnNotFound(NotFound):
    """No such league, game, team, player or article — never retried."""


class EspnNoView(EspnNotFound):
    """The site's own "no such table" answer: HTTP 500 with its short JSON
    error object ({"code": 0, "detail": "general error: unknown error"} or
    {"code": 2400}). It is what a view a sport or a player does not have
    answers (a golfer's bio, soccer's team table, the stats of an unknown
    player), the same on every call — never retried."""


# ---- sessions ------------------------------------------------------------------------

# One curl session per request thread (a curl handle must not be shared
# across threads). The calls are stateless: no cookie or token is carried.
_local = threading.local()


def _session():
    return sessions.thread_session(
        _local, lambda: egress.exit_session(config.ESPN_EXIT, impersonate=IMPERSONATE))


def _drop_session():
    """Close the thread's session so the retry rides a fresh connection / exit."""
    sessions.drop(_local)


def _retrying(fn):
    """fn() under the shared retry policy: only EspnUpstreamError (Blocked
    included) is retried; NotFound and BadRequest surface at once."""
    return retry.run(fn, config, EspnUpstreamError, lambda e: _drop_session())


# ---- one request ---------------------------------------------------------------------

def _classify(resp, label):
    """A 200 passes. 404 -> NotFound; 400 -> BadRequest; 401 / 403 / 429
    and the edge's 202 check page -> Blocked; a 500 that carries the site's
    own error object -> NoView; anything else -> upstream error. The site's
    error text is not passed on (it names internal hosts)."""
    status = resp.status_code
    if status == 200:
        return
    if status == 404:
        raise EspnNotFound(f"{label} not found")
    if status == 400:
        raise EspnBadRequest(f"the site rejected {label}")
    if status in (202, 401, 403, 429):
        raise EspnBlocked(f"HTTP {status} for {label}")
    if status == 500 and _is_site_error(resp):
        raise EspnNoView(f"{label} not found")
    raise EspnUpstreamError(f"HTTP {status} for {label}")


SITE_ERROR_MAX_BYTES = 300      # the site's error object is 13-50 bytes; a real answer is never this short and code-only


def _is_site_error(resp):
    """True for the site's own short JSON error object (see EspnNoView): an
    object whose only keys are code / detail / message."""
    if len(resp.content or b"") > SITE_ERROR_MAX_BYTES:
        return False
    try:
        payload = resp.json()
    except Exception:
        return False
    return isinstance(payload, dict) and "code" in payload and set(payload) <= {"code", "detail", "message"}


def _json(resp, label, kind=dict):
    try:
        payload = resp.json()
    except Exception:
        raise EspnBlocked(f"non-JSON answer for {label}: {resp.text[:120]!r}")
    if not isinstance(payload, kind):
        raise EspnUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
    return payload


def _get(url, params, label, headers=API_HEADERS, timeout=API_TIMEOUT, kind=dict):
    """GET -> the decoded JSON (an object, unless `kind` says a list)."""
    def once():
        try:
            resp = _session().get(url, params=params, headers=headers, timeout=timeout)
        except Exception as e:
            raise EspnUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
        _classify(resp, label)
        return _json(resp, label, kind)
    return _retrying(once)


def _api(path, params, label, kind=dict):
    """One site API call; params whose value is None are left out."""
    sent = {k: v for k, v in (params or {}).items() if v is not None}
    return _get(f"{API}/{path}", {**SITE_PARAMS, **sent}, label, kind=kind)


def _sports(version, league, rest=""):
    """apis/<version>/sports/<sport>/<league>[/<rest>]."""
    return f"apis/{version}/sports/{league}" + (f"/{rest}" if rest else "")


# ---- leagues -------------------------------------------------------------------------

def fetch_leagues(sport):
    """The leagues of a sport. A sport the site has no list for answers none."""
    try:
        payload = _api("apis/site/v2/leagues/dropdown", {"sport": sport}, f"leagues of {sport}")
    except EspnBadRequest:
        return {"leagues": []}
    return payload


def fetch_seasons(league):
    return _api(_sports("common/v3", league, "seasons"), {"limit": 200},
                                                f"seasons of {league}")


def fetch_standings(league, season=None, season_type=None, level=None):
    """Standings; a league without any answers {"children": []}."""
    params = {"season": season, "seasontype": season_type, "level": level}
    return _api(_sports("v2", league, "standings"), params, f"standings of {league}")


def fetch_teams(league, page, limit):
    params = {"limit": min(limit, MAX_TEAMS_LIMIT), "page": page}
    return _api(_sports("site/v2", league, "teams"), params, f"teams of {league}")


def fetch_leaders(league, season=None, limit=10):
    return _api(_sports("site/v3", league, "leaders"), {"season": season, "limit": limit}, f"leaders of {league}")


def fetch_soccer_leaders(league, season=None):
    return _api(_sports("site/v2", league, "statistics"), {"season": season}, f"leaders of {league}")


def fetch_player_table(league, page, limit, season=None, season_type=None, sort=None, position=None,
                       conference=None, qualified=None):
    params = {"page": page, "limit": min(limit, MAX_TABLE_LIMIT), "season": season, "seasontype": season_type,
              "sort": sort, "position": position, "conference": conference,
              "isqualified": None if qualified is None else str(bool(qualified)).lower()}
    return _api(_sports("common/v3", league, "statistics/byathlete"), params, f"player statistics of {league}")


def fetch_positions(league):
    """The position groups the player table can be filtered by."""
    return _api(_sports("common/v3", league, "positions"), {}, f"positions of {league}", kind=list)


def fetch_team_table(league, season=None, season_type=None):
    params = {"season": season, "seasontype": season_type}
    return _api(_sports("common/v3", league, "statistics/byteam"), params, f"team statistics of {league}")


def fetch_injuries(league, team=None):
    return _api(_sports("site/v2", league, "injuries"), {"team": team},
                                                f"injuries of {league}")


def fetch_transactions(league, page, limit, season=None, dates=None, team=None):
    params = {"page": page, "limit": min(limit, MAX_TABLE_LIMIT), "season": season, "dates": dates, "team": team}
    return _api(_sports("site/v2", league, "transactions"), params,
                                                f"transactions of {league}")


def fetch_rankings(league, season=None, week=None):
    params = {"seasons": season, "weeks": week}
    return _api(_sports("site/v2", league, "rankings"), params, f"rankings of {league}")


def fetch_league_odds(league):
    return _api(_sports("v3", league, "odds"), {}, f"odds of {league}")


# ---- games ---------------------------------------------------------------------------

def fetch_scoreboard(league, dates=None, week=None, season_type=None, group=None, limit=MAX_SCOREBOARD_LIMIT):
    """The games of a day (YYYYMMDD), a month (YYYYMM), a year (YYYY) or a
    week. Unknown league -> NotFound; a date the site refuses -> BadRequest."""
    params = {"dates": dates, "week": week, "seasontype": season_type, "groups": group,
              "limit": min(limit, MAX_SCOREBOARD_LIMIT)}
    return _api(_sports("site/v2", league, "scoreboard"), params, f"games of {league}")


def fetch_summary(league, game):
    """One game in full. Unknown id, or an id of another league -> NotFound."""
    return _api(_sports("site/v2", league, "summary"), {"event": game}, f"game {game}")


def fetch_event(league, game):
    """One event as the scoreboard carries it (a tennis or golf tournament,
    an MMA card, a race weekend). Unknown id -> NotFound."""
    return _api(_sports("site/v2", league, f"scoreboard/{game}"), {}, f"game {game}")


def fetch_game_odds(league, game):
    """The odds page of a game; a league without one answers BadRequest."""
    return _api(_sports("site/v2", league, f"games/{game}/odds"), {}, f"odds of game {game}")


# ---- teams ---------------------------------------------------------------------------

def fetch_team(league, team):
    """One team. The site answers an unknown team with an empty object."""
    payload = _unknown_team(team, lambda: _api(_sports("site/v2", league, f"teams/{team}"), {}, f"team {team}"))
    if not isinstance(payload.get("team"), dict) or not payload["team"].get("id"):
        raise EspnNotFound(f"team {team} not found")
    return payload


def _unknown_team(team, fn):
    """fn(), where the site's 400 / 404 means it has no such team (or league)."""
    try:
        return fn()
    except (EspnBadRequest, EspnNotFound):
        raise EspnNotFound(f"team {team} not found")


def fetch_roster(league, team):
    return _unknown_team(team, lambda: _api(_sports("site/v2", league, f"teams/{team}/roster"), {}, f"roster of team {team}"))


def fetch_schedule(league, team, season=None, season_type=None, fixture=None):
    params = {"season": season, "seasontype": season_type, "fixture": fixture}
    return _unknown_team(team, lambda: _api(_sports("site/v2", league, f"teams/{team}/schedule"), params,
                                            f"schedule of team {team}"))


def fetch_team_statistics(league, team, season=None):
    """A team's season statistics; the site answers 404 for a team (or a
    season) it keeps none for, which reads as NotFound here."""
    return _api(_sports("site/v2", league, f"teams/{team}/statistics"), {"season": season}, f"statistics of team {team}")


def fetch_depth_chart(league, team):
    return _unknown_team(team, lambda: _api(_sports("site/v2", league, f"teams/{team}/depthcharts"), {},
                                            f"depth chart of team {team}"))


# ---- players -------------------------------------------------------------------------

def fetch_athlete(league, player, part=None, **params):
    """A player's record (part None) or one of its parts: overview, bio,
    gamelog, stats, splits. Unknown id, or a player of another league ->
    NotFound; so is a part the site keeps none of for the sport."""
    rest = f"athletes/{player}" + (f"/{part}" if part else "")
    try:
        return _api(_sports("common/v3", league, rest), params, f"player {player}")
    except EspnBadRequest:
        raise EspnNotFound(f"player {player} not found")


# ---- news and search -----------------------------------------------------------------

def fetch_news(league, limit, team=None):
    params = {"limit": min(limit, MAX_NEWS_LIMIT), "team": team}
    return _api(_sports("site/v2", league, "news"), params, f"news of {league}")


def fetch_article(article):
    """One story as the story page's own article call answers it."""
    payload = _get(f"{ARTICLE_API}/{article}", dict(ARTICLE_PARAMS), f"article {article}", headers=ARTICLE_HEADERS)
    if not isinstance(payload.get("content"), dict):
        raise EspnNotFound(f"article {article} not found")
    return payload


def fetch_article_content(article):
    """The same story from the content API ({"headlines": [story]})."""
    payload = _get(f"{CONTENT_API}/{article}", {}, f"article {article}")
    if not payload.get("headlines"):
        raise EspnNotFound(f"article {article} not found")
    return payload


def fetch_search(query, limit, kind=None):
    """Site search. No result answers an empty object."""
    params = {**SEARCH_PARAMS, "limit": min(limit, MAX_SEARCH_LIMIT), "query": query}
    if kind:
        params["type"] = kind
    return _get(f"{API}/apis/search/v2", params, f"search {query!r}")
