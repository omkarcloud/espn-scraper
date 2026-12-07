"""Marshmallow request schemas for every /espn/* route.

ONE param per input (never a sibling `url` / `id` pair):

    league    a league slug (nba, nfl, eng.1, college-football, atp, f1,
              ufc; /leagues/list has every one) OR an espn.com link
              of that league
    game      a game id (401909450) OR an espn.com game link
    team      a team id (13), a team abbreviation (LAL) OR an espn.com
              team link
    player    a player id (1966) OR an espn.com player link
    article   an article id (50690481) OR an espn.com story link

A game, team or player id is only unique inside its league, so those three
come with `league`. A link that names the league (/nba/game/_/gameId/...)
needs no `league` beside it; a bare id, or a link under a sport with many
leagues (/golf/, /tennis/, /racing/), does.
"""
import re
from datetime import date

from marshmallow import ValidationError, post_load, pre_load, validate

from schema_fields import BaseSchema as _SharedBaseSchema
from schema_fields import (ChoiceField, Flag, LimitField, PageField, PositiveInt, QueryField, RefField,
                           StrippedString)
from espn import refs
from espn.fetch import MAX_NEWS_LIMIT, MAX_SCOREBOARD_LIMIT, MAX_SEARCH_LIMIT, MAX_TABLE_LIMIT, MAX_TEAMS_LIMIT
from espn.league_table import SPORTS

MAX_PAGE = 10000            # a page past the end is an empty page
MAX_LEADERS = 50            # leaders per category; the site's answer grows to 24 MB at 100
FIRST_SEASON = 1900

_SORT_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)\.([A-Za-z0-9][A-Za-z0-9_]*)(?::(asc|desc))?$", re.I)
_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


class LeagueRefField(RefField):
    resolver = staticmethod(refs.resolve_league)


class GameRefField(RefField):
    resolver = staticmethod(refs.resolve_game)


class TeamRefField(RefField):
    resolver = staticmethod(refs.resolve_team)


class PlayerRefField(RefField):
    resolver = staticmethod(refs.resolve_player)


class ArticleRefField(RefField):
    resolver = staticmethod(refs.resolve_article)


class SeasonField(PositiveInt):
    """A season year, four digits. For a season that spans two years the
    site uses the year it ends in for the NBA and NHL (2027 = 2026-27) and
    the year it starts in for the NFL and soccer. The range is checked on
    every call against today's year; the Range below states it for the
    docs (read once, when the module loads)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("validate", validate.Range(min=FIRST_SEASON, max=date.today().year + 2))
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        if not FIRST_SEASON <= value <= date.today().year + 2:
            raise ValidationError(f"Must be a year from {FIRST_SEASON} to {date.today().year + 2}.")
        return value


class DatesField(StrippedString):
    """A day (2026-12-03), a month (2026-12) or a year (2026) -> the
    site's 20261203 / 202612 / 2026. A day is a US Eastern day."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        found = _DATE_RE.match(value)
        if not found:
            raise ValidationError("Must be a day (2026-12-03), a month (2026-12) or a year (2026).")
        year, month, day = found.groups()
        try:
            date(int(year), int(month or 1), int(day or 1))
        except ValueError:
            raise ValidationError("Not a real date.")
        if not FIRST_SEASON <= int(year) <= date.today().year + 2:
            raise ValidationError(f"The year must be from {FIRST_SEASON} to {date.today().year + 2}.")
        return year + (month or "") + (day or "")


class SortField(StrippedString):
    """'offensive.avg_points:desc' -> ("offensive", "avg_points", "desc"):
    a column of the player table as its `columns` name it (group.key)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        found = _SORT_RE.match(value)
        if not found:
            raise ValidationError("Must be <group>.<key> of a column the answer lists, with an optional direction "
                                  "(offensive.avg_points:desc).")
        group, key, direction = found.groups()
        return [group.lower(), key, (direction or "desc").lower()]


def _league(**kwargs):
    kwargs.setdefault("metadata", {"description": "league slug (nba, nfl, mlb, nhl, eng.1, college-football; "
                                                  "/leagues/list has every one) or an espn.com league link"})
    return LeagueRefField(**kwargs)


def _season(what="season year (2026); for the NBA and NHL the year the season ends in (2027 = 2026-27). "
                 "Default: the current season"):
    return SeasonField(metadata={"description": what})


def _season_type(*kinds):
    """The part of a season, limited to the parts the endpoint's site call
    answers rows for (compared value by value on 2026-12-07: no call has an
    offseason table, the player and team tables have no preseason, the
    standings no postseason)."""
    kinds = kinds or ("preseason", "regular", "postseason")
    words = ", ".join(kinds[:-1]) + " or " + kinds[-1]
    return ChoiceField({kind: refs.SEASON_TYPES[kind] for kind in kinds},
                       metadata={"description": f"{words}. Default: the current one"})


class BaseSchema(_SharedBaseSchema):
    """The base of every /espn/* schema."""

    @pre_load
    def empty_is_absent(self, data, **kwargs):
        """An optional param sent empty (`page=`, `sort=`: a form or an
        automation that sends every field) is the absent param. Left in, it
        lost its default, a number or a flag was refused as not valid, and a
        text with a length check was a 500 (the check got None). A required
        param sent empty is still refused."""
        required = {field.data_key or name for name, field in self.fields.items() if field.required}
        return {key: value for key, value in data.items()
                if key in required or not (isinstance(value, str) and not value.strip())}


class _WithLeagueOfRef(BaseSchema):
    """A schema whose id-or-link param may name the league itself: the
    league comes from `league`, else from the link; a bare id needs `league`."""
    REF = None

    @post_load
    def _join_league(self, data, **kwargs):
        ref = data.get(self.REF)
        if isinstance(ref, dict):
            league = data.get("league") or ref.get("league")
            if not league:
                raise ValidationError({"league": [f"Required with this {self.REF}: an id is only unique inside its league, "
                                                  "and this link does not name one (nba, nfl, eng.1, atp, f1 ...)."]})
            data[self.REF] = ref["id"]
            data["league"] = league
        return data


def _optional_league(what):
    return LeagueRefField(required=False, load_default=None,
                          metadata={"description": f"the {what}'s league slug (nba, eng.1, atp); needed with an id, "
                                                   "not with a link that names the league"})


# ---- leagues ---------------------------------------------------------------------------

class LeaguesListSchema(BaseSchema):
    sport = ChoiceField(list(SPORTS), metadata={"description": "one sport: " + ", ".join(SPORTS) + ". Default: every sport"})


class LeagueSchema(BaseSchema):
    league = _league()


class StandingsSchema(BaseSchema):
    league = _league()
    season = _season()
    season_type = _season_type("preseason", "regular")
    level = ChoiceField(dict(refs.STANDINGS_LEVELS),
                        metadata={"description": "how deep the table is split: league (one table), conference or "
                                                 "division. Default: the league's own grouping"})


class TeamsListSchema(BaseSchema):
    league = _league()
    page = PageField(max_page=MAX_PAGE, metadata={"description": "page number, from 1"})
    limit = LimitField(default=50, max_size=MAX_TEAMS_LIMIT, metadata={"description": "teams per page, up to 1000"})


class LeadersSchema(BaseSchema):
    league = _league()
    season = _season()
    limit = LimitField(default=10, max_size=MAX_LEADERS, metadata={"description": "players per stat category, up to 50"})


class PlayerStatisticsSchema(BaseSchema):
    league = _league()
    season = _season()
    season_type = _season_type("regular", "postseason")
    sort = SortField(metadata={"description": "column to sort by, as <group>.<key> of the answer's `columns` plus an "
                                              "optional :asc or :desc (offensive.avg_points:desc)"})
    position = StrippedString(load_default=None,
                              metadata={"description": "basketball leagues only: only players of this position group, as "
                                                       "its abbreviation or name (G, F, C; GF = guard-forward)"})
    conference = PositiveInt(max_value=99999, metadata={"description": "only players of this conference: the conference's "
                                                                      "id in /leagues/standings (5 = NBA East, 6 = NBA West)"})
    qualified = Flag(metadata={"description": "true (default): only players with enough games to qualify for the "
                                              "rankings; false: every player"})
    page = PageField(max_page=MAX_PAGE, metadata={"description": "page number, from 1"})
    limit = LimitField(default=50, max_size=MAX_TABLE_LIMIT, metadata={"description": "players per page, up to 1000"})


class TeamStatisticsSchema(BaseSchema):
    league = _league()
    season = _season()
    season_type = _season_type("regular", "postseason")


class InjuriesSchema(BaseSchema):
    league = _league()
    team = TeamRefField(required=False, load_default=None,
                        metadata={"description": "only this team: its id (13), abbreviation (LAL) or espn.com team link"})


class TransactionsSchema(BaseSchema):
    league = _league()
    season = _season("season year (2026). Default: the current one")
    date = DatesField(metadata={"description": "only this day (2026-12-01), month (2026-12) or year (2026)"})
    team = TeamRefField(required=False, load_default=None,
                        metadata={"description": "only this team: its id (13), abbreviation (LAL) or espn.com team link"})
    page = PageField(max_page=MAX_PAGE, metadata={"description": "page number, from 1"})
    limit = LimitField(default=25, max_size=MAX_TABLE_LIMIT, metadata={"description": "transactions per page, up to 1000"})


class RankingsSchema(BaseSchema):
    league = _league(metadata={"description": "a league with polls or rankings: college-football, "
                                              "mens-college-basketball, womens-college-basketball, atp, wta, ufc"})
    season = _season("season year (2025). Default: the current one")
    week = PositiveInt(max_value=30, metadata={"description": "poll week of the season (college). Default: the latest"})


# ---- games -----------------------------------------------------------------------------

class GamesListSchema(BaseSchema):
    league = _league()
    date = DatesField(metadata={"description": "a day (2026-12-03, US Eastern), a month (2026-12) or a year (2026). "
                                               "Default: today, or the next day with games"})
    week = PositiveInt(max_value=30, metadata={"description": "week of the season, for leagues played by week (NFL, "
                                                              "college football); the year goes in `date` (2026)"})
    season_type = _season_type()
    group = PositiveInt(max_value=99999, metadata={"description": "college sports: a conference id, or 50 for all of "
                                                                 "Division I basketball and 80 for all of FBS football. "
                                                                 "Default: the Top 25"})
    status = ChoiceField(dict(refs.GAME_STATES), metadata={"description": "only games that are scheduled, live or final"})
    limit = LimitField(default=100, max_size=MAX_SCOREBOARD_LIMIT, metadata={"description": "games to return, up to 1000"})


class GameSchema(_WithLeagueOfRef):
    REF = "game"
    game = GameRefField(metadata={"description": "game id (401909450) or an espn.com game link"})
    league = _optional_league("game")


# ---- teams -----------------------------------------------------------------------------

class TeamSchema(_WithLeagueOfRef):
    REF = "team"
    team = TeamRefField(metadata={"description": "team id (13), team abbreviation (LAL) or an espn.com team link"})
    league = _optional_league("team")


class TeamScheduleSchema(TeamSchema):
    season = _season()
    season_type = _season_type()


class TeamSeasonSchema(TeamSchema):
    season = _season()


# ---- players ---------------------------------------------------------------------------

class PlayerSchema(_WithLeagueOfRef):
    REF = "player"
    player = PlayerRefField(metadata={"description": "player id (1966) or an espn.com player link"})
    league = _optional_league("player")


class PlayerSeasonSchema(PlayerSchema):
    season = _season()


class PlayerStatsSchema(PlayerSchema):
    season_type = ChoiceField({"regular": "2", "postseason": "3"},
                              metadata={"description": "regular (default) or postseason"})


# ---- news and search -------------------------------------------------------------------

class NewsListSchema(BaseSchema):
    league = _league()
    team = TeamRefField(required=False, load_default=None,
                        metadata={"description": "only this team's news: its id (13), abbreviation (LAL) or espn.com team link"})
    limit = LimitField(default=25, max_size=MAX_NEWS_LIMIT, metadata={"description": "articles to return, up to 50"})


class ArticleSchema(BaseSchema):
    article = ArticleRefField(metadata={"description": "article id (50690481) or an espn.com story link"})


class SearchSchema(BaseSchema):
    query = QueryField(metadata={"description": "what to search for: a player, a team, a league, a topic"})
    type = ChoiceField(dict(refs.SEARCH_TYPES),
                       metadata={"description": "only one kind of result: player, team, league, article or video"})
    limit = LimitField(default=10, max_size=MAX_SEARCH_LIMIT, metadata={"description": "results per kind, up to 100"})
