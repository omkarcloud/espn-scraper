"""Reference resolvers, link builders and the choice tables for /espn/*.

ONE param per input: `league` accepts a league slug OR an espn.com link of
that league; `game`, `team`, `player` and `article` accept an id OR the
espn.com link of the page. Resolvers raise ValueError with a user-facing
message (RefField turns it into a 400).

Identifier shapes (site.web.api.espn.com, 2026-12-05):
  * league   the slug the site uses in its API paths: nba, nfl, eng.1,
             college-football, uefa.champions, atp, f1, ufc. Rugby, rugby
             league and cricket use numbers (180659 = Six Nations). A slug
             is unique across the 17 sports, so it also names the sport
             (espn/league_table.py). `<sport>/<slug>` is accepted for a
             league newer than the table (cricket/24619).
             Resolved form: "<sport>/<slug>"; "?/<slug>" when the table
             does not know the slug (api.py asks the live league list).
  * game     the event id, digits (401909450). A tennis tournament is
             <tournament>-<year> (339-2026). Page links:
             /nba/game/_/gameId/<id>/<slug>, /soccer/match/_/gameId/<id>,
             /nfl/boxscore/_/gameId/<id>, /golf/leaderboard?tournamentId=<id>,
             /mma/fightcenter/_/id/<id>/league/ufc, /f1/race/_/id/<id>.
  * team     the team id, digits (13), or its abbreviation in any case
             (LAL). Page links: /nba/team/_/name/lal/los-angeles-lakers,
             /soccer/club/_/id/359/arsenal, /college-football/team/_/id/333.
             The site does not accept the team's slug.
  * player   the athlete id, digits (1966). Page links:
             /nba/player/_/id/1966/lebron-james, /soccer/player/_/id/<id>,
             /racing/driver/_/id/<id>, /golf/player/_/id/<id>,
             /tennis/player/_/id/<id>, /mma/fighter/_/id/<id>.
  * article  the story id, digits (50690481). Page link:
             /nba/story/_/id/50690481/<slug>.

A link names the league only when its first path segment is a league
(/nba/, /college-football/). /soccer/ links mean "any soccer league", which
the site's API serves as soccer/all. A link under a sport that has several
leagues (/golf/, /tennis/, /racing/, /mma/ without /league/<slug>) names
none: the caller adds `league`.
"""
import re
from urllib.parse import parse_qs, unquote, urlparse

from espn.league_table import LEAGUES, SPORTS

SITE = "https://www.espn.com"
HOSTS = ("espn.com", "espn.in", "espn.co.uk", "espn.com.au", "espn.com.br", "espn.com.mx", "espn.ph", "espnfc.com")

# What a caller may type for a league the site names another way.
LEAGUE_ALIASES = {
    "ncaaf": "college-football",
    "cfb": "college-football",
    "ncaam": "mens-college-basketball",
    "ncaab": "mens-college-basketball",
    "ncaaw": "womens-college-basketball",
    "epl": "eng.1",
    "premier-league": "eng.1",
    "laliga": "esp.1",
    "la-liga": "esp.1",
    "bundesliga": "ger.1",
    "serie-a": "ita.1",
    "ligue-1": "fra.1",
    "mls": "usa.1",
    "nwsl": "usa.nwsl",
    "ucl": "uefa.champions",
    "champions-league": "uefa.champions",
    "europa-league": "uefa.europa",
    "world-cup": "fifa.world",
    "liga-mx": "mex.1",
    "nascar": "nascar-premier",
    "indycar": "irl",
    "formula-1": "f1",
    "afl": "afl",
    "nrl": "3",
    "six-nations": "180659",
}

# The first path segment of an espn.com link that is a sport, not a league,
# and what the API serves every league of that sport under.
_SPORT_SEGMENTS = {
    "soccer": "soccer/all",
    "football": "soccer/all",       # espn.co.uk, espn.in: /football/ is soccer
}
_SPORT_ONLY_SEGMENTS = {"golf", "tennis", "racing", "mma", "cricket", "rugby", "boxing", "olympics"}

LEAGUE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,59}$")
GAME_ID_RE = re.compile(r"^[0-9]{1,12}(-[0-9]{4})?$")
NUMERIC_ID_RE = re.compile(r"^[0-9]{1,12}$")
TEAM_ABBREVIATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9&'.-]{0,9}$")

_LEAGUE_HELP = ("Must be a league slug (nba, nfl, mlb, nhl, eng.1, college-football, atp, f1, ufc; "
                "/leagues/list has every one) or an espn.com link of that league.")
_GAME_HELP = ("Must be a game id (401909450) or an espn.com game link "
              "(https://www.espn.com/nba/game/_/gameId/401909450).")
_TEAM_HELP = ("Must be a team id (13), a team abbreviation (LAL) or an espn.com team link "
              "(https://www.espn.com/nba/team/_/name/lal/los-angeles-lakers).")
_PLAYER_HELP = ("Must be a player id (1966) or an espn.com player link "
                "(https://www.espn.com/nba/player/_/id/1966/lebron-james).")
_ARTICLE_HELP = ("Must be an article id (50690481) or an espn.com story link "
                 "(https://www.espn.com/nba/story/_/id/50690481).")


# ---- links -> paths ----------------------------------------------------------

def _site_url(value):
    """A parsed espn.com link, or None when the value is not a link; a
    link to another site raises ValueError."""
    if not value.startswith(("http://", "https://", "//", "www.", "espn.")):
        return None
    url = value
    if url.startswith("//"):
        url = "https:" + url
    elif not url.startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in HOSTS):
        raise ValueError("Must be an espn.com link.")
    return parsed


def _segments(parsed):
    return [unquote(s) for s in (parsed.path or "").split("/") if s]


def _after(segments, *names):
    """The path segment that follows the first of `names` ('/_/id/1966/...' -> 1966)."""
    for name in names:
        if name in segments:
            at = segments.index(name)
            if at + 1 < len(segments):
                return segments[at + 1]
    return None


def _query_value(parsed, *names):
    query = parse_qs(parsed.query or "")
    for name in names:
        if query.get(name):
            return query[name][0].strip()
    return None


def league_of(sport, slug):
    return f"{sport}/{slug}"


def _known(slug):
    """A slug or alias of the table -> "<sport>/<slug>", else None."""
    slug = LEAGUE_ALIASES.get(slug, slug)
    row = LEAGUES.get(slug)
    return league_of(row[0], slug) if row else None


def _league_of_link(segments):
    """The league a link's path names, or None when it names none."""
    if not segments:
        return None
    named = _after(segments, "league")                  # /mma/fightcenter/_/id/<id>/league/ufc, /soccer/table/_/league/eng.1
    if named and _known(named.lower()):
        return _known(named.lower())
    first = segments[0].lower()
    if first in _SPORT_SEGMENTS:
        return _SPORT_SEGMENTS[first]
    if first in _SPORT_ONLY_SEGMENTS:
        return None
    return _known(first)


# ---- resolvers ---------------------------------------------------------------

def resolve_league(value):
    """League slug, alias, `<sport>/<slug>` or league link -> "<sport>/<slug>"
    ("?/<slug>" for a well-formed slug the table does not have)."""
    value = (value or "").strip()
    parsed = _site_url(value)
    if parsed is not None:
        segments = _segments(parsed)
        league = _league_of_link(segments)
        if league and not league.endswith("/all"):
            return league
        named = _query_value(parsed, "league") or _after(segments, "name")       # /soccer/league/_/name/eng.1
        if named and _known(named.lower()):
            return _known(named.lower())
        raise ValueError(_LEAGUE_HELP)
    slug = value.lower()
    if "/" in slug:
        sport, _, rest = slug.partition("/")
        if sport in SPORTS and LEAGUE_SLUG_RE.match(rest):
            return league_of(sport, LEAGUE_ALIASES.get(rest, rest))
        raise ValueError(_LEAGUE_HELP)
    slug = slug.replace(" ", "-")
    if not LEAGUE_SLUG_RE.match(slug):
        raise ValueError(_LEAGUE_HELP)
    return _known(slug) or league_of("?", slug)


def _ref(parsed, segments, id_value, pattern, help_text):
    if not id_value or not pattern.match(id_value):
        raise ValueError(help_text)
    return {"id": id_value, "league": _league_of_link(segments)}


def resolve_game(value):
    """Game id or game link -> {"id", "league"} (league None when the value
    does not name one)."""
    value = (value or "").strip()
    parsed = _site_url(value)
    if parsed is None:
        if GAME_ID_RE.match(value):
            return {"id": value, "league": None}
        raise ValueError(_GAME_HELP)
    segments = _segments(parsed)
    found = (_after(segments, "gameId", "tournamentId", "eventId", "raceId")
             or _query_value(parsed, "gameId", "tournamentId", "eventId", "raceId", "id"))
    if not found and any(s in segments for s in ("fightcenter", "race", "event", "match", "game")):
        found = _after(segments, "id")
    return _ref(parsed, segments, found, GAME_ID_RE, _GAME_HELP)


def resolve_team(value):
    """Team id, abbreviation or team link -> {"id", "league"}; the id is
    digits or the abbreviation in lower case."""
    value = (value or "").strip()
    parsed = _site_url(value)
    if parsed is None:
        if NUMERIC_ID_RE.match(value):
            return {"id": value, "league": None}
        if TEAM_ABBREVIATION_RE.match(value):
            return {"id": value.lower(), "league": None}
        raise ValueError(_TEAM_HELP)
    segments = _segments(parsed)
    if not any(s in segments for s in ("team", "club")):
        raise ValueError(_TEAM_HELP)
    by_id = _after(segments, "id")
    if by_id:
        return _ref(parsed, segments, by_id, NUMERIC_ID_RE, _TEAM_HELP)
    name = (_after(segments, "name") or "").lower()
    return _ref(parsed, segments, name, TEAM_ABBREVIATION_RE, _TEAM_HELP)


def resolve_player(value):
    """Player id or player link -> {"id", "league"}."""
    value = (value or "").strip()
    parsed = _site_url(value)
    if parsed is None:
        if NUMERIC_ID_RE.match(value):
            return {"id": value, "league": None}
        raise ValueError(_PLAYER_HELP)
    segments = _segments(parsed)
    if not any(s in segments for s in ("player", "driver", "fighter", "athlete")):
        raise ValueError(_PLAYER_HELP)
    return _ref(parsed, segments, _after(segments, "id") or _query_value(parsed, "id", "playerId"),
                NUMERIC_ID_RE, _PLAYER_HELP)


def resolve_article(value):
    """Article id or story link -> the id."""
    value = (value or "").strip()
    parsed = _site_url(value)
    if parsed is None:
        if NUMERIC_ID_RE.match(value):
            return value
        raise ValueError(_ARTICLE_HELP)
    segments = _segments(parsed)
    found = _after(segments, "id") or _query_value(parsed, "id")
    if not found or not NUMERIC_ID_RE.match(found) or not any(s in segments for s in ("story", "recap", "preview", "blog")):
        raise ValueError(_ARTICLE_HELP)
    return found


# ---- links -------------------------------------------------------------------

def absolute_link(href):
    """A link the API returns -> an absolute https link on www.espn.com
    ("/nba/team/_/name/lal" and "http://www.espn.com/x" included); None for
    None, '' and anything that is not text."""
    if not href or not isinstance(href, str):
        return None
    href = href.strip()
    if not href:
        return None
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("http://"):
        return "https://" + href[7:]
    if href.startswith("https://"):
        return href
    if href.startswith("/"):
        return SITE + href
    return None


def league_parts(league):
    """"basketball/nba" -> ("basketball", "nba")."""
    sport, _, slug = (league or "").partition("/")
    return sport, slug


def league_link(league):
    """The league's home on the site: /nba/, /soccer/league/_/name/eng.1."""
    sport, slug = league_parts(league)
    if not slug or sport == "?":
        return None
    if sport == "soccer":
        return f"{SITE}/soccer/league/_/name/{slug}"
    if sport in ("football", "basketball", "baseball", "hockey") or slug in ("f1",):
        return f"{SITE}/{slug}/"
    return f"{SITE}/{sport}/"


def story_link(article_id):
    return f"{SITE}/story/_/id/{article_id}" if article_id else None


# ---- choice tables -------------------------------------------------------------

# public value -> the site's `seasontype`
SEASON_TYPES = {"preseason": "1", "regular": "2", "postseason": "3"}         # "4" (offseason) has no rows in any call
SEASON_TYPE_NAMES = {1: "preseason", 2: "regular", 3: "postseason", 4: "offseason"}

# public value -> the site's standings `level` (how deep the table is split)
STANDINGS_LEVELS = {"league": "1", "conference": "2", "division": "3"}

# public value -> the state the site writes on a game (status.type.state)
GAME_STATES = {"scheduled": "pre", "live": "in", "final": "post"}
STATE_NAMES = {"pre": "scheduled", "in": "live", "post": "final"}

# public value -> the site's search `type`
SEARCH_TYPES = {"player": "player", "team": "team", "league": "league", "article": "article", "video": "clips"}

# Sports whose game is not a head-to-head with a summary: the site answers
# their event from the scoreboard call instead (fetch.fetch_event).
EVENT_SPORTS = ("tennis", "golf", "mma", "racing")
