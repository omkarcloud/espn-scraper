"""The value rules every /espn/* answer follows, and the records every
endpoint shares (league, season, team, athlete, venue, game status).

ESPN serves 17 sports from one API, and each sport adds blocks of its own
(a baseball count, a golf hole, a fight's method of victory). So an answer
is built in two layers:

  * the records a caller joins on are written key by key here and in
    parsers.py, with the same keys for every sport (null when a sport has
    no such value);
  * what a sport adds on top goes through tidy(), which applies the value
    rules below to whatever the site sends, so nothing the site gives is
    dropped only because this file never heard of it.

The value rules:
  keys      snake_case; `url` / `href` become `link`; a true / false key
            reads as a question (is_ / has_)
  texts     trimmed; '', '-' and '--' are null; HTML becomes plain text
  numbers   a number written as text is a number ("125" -> 125), except
            where the digits are a name or an id (ids, jersey numbers,
            colours, display values such as "10-18" stay text)
  dates     ISO 8601 in UTC to the second ("2026-12-04T00:30Z" ->
            "2026-12-04T00:30:00Z")
  links     the site's list of links becomes one `link`: the page on
            www.espn.com; a logo or headshot object becomes its address
  noise     uid / guid / $ref / tracking and layout keys are left out
"""
import html
import re

from espn import refs
from scraper_utils.text import html_to_text

_EMPTY_TEXTS = {"", "-", "--", "---", "n/a", "na", "null", "undefined", "none"}
_NUMBER_RE = re.compile(r"^[+-]?(\d+(\.\d+)?|\.\d+)$")
_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?$")
_HTML_RE = re.compile(r"<(p|div|span|br|li|ul|ol|a|strong|b|em|i|h\d|table|tr|td|img|iframe|blockquote|aside|figure|photo\d*|video\d*|alsosee|inline\d*|offer)\b[^>]*>", re.I)
_CAMEL_1 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_2 = re.compile(r"([a-z0-9])([A-Z])")
_NOT_WORD = re.compile(r"[^A-Za-z0-9]+")

# Keys the site sends for its own apps: identifiers of its internal graph,
# tracking, layout and ad plumbing.
_DROP = {
    "uid", "guid", "$ref", "tracking", "authors", "contactInfo", "twitterUserName", "email", "trackingId", "analytics", "ticketsInfo", "tickets", "calendarIsWhitelist", "ads",
    "advertisingData", "advertising", "pixel", "metrics", "nowId", "dataSourceIdentifier", "contentKey", "allowAds",
    "allowSearch", "allowContentReactions", "allowComments", "inlines", "storyId", "appLinks", "deviceRestrictions",
    "geoRestrictions", "posterImages", "sharing", "playerSwitcher", "quicklinks", "promoModule", "meta",
    "wallclockAvailable", "onWatchESPN", "watchListenAvailable", "shop", "bettingUrl", "priority", "typeahead",
    "tsId", "isExternal", "linkCache", "lastUpdated", "peers", "sdr", "gamecastAvailable",
    "boxscoreAvailable", "boxscoreMinutes", "boxscoreSource", "commentaryAvailable", "liveAvailable", "previewAvailable",
    "recapAvailable", "summaryAvailable", "ticketsAvailable", "playByPlaySource", "pickcenterAvailable",
    "lineupAvailable", "actionsAvailable", "isLineupAvailable", "isActionsAvailable", "isCommentaryAvailable",
    "isPlayByPlayAvailable", "isSummaryAvailable", "isTicketsAvailable", "isPickcenterAvailable", "isWinProbabilityAvailable",
    "isBoxscoreAvailable", "isGamecastAvailable", "isConversationAvailable", "isPossessionArrowAvailable",
    "isRecapAvailable", "isLiveAvailable", "isOnWatchEspn", "isPreviewAvailable", "isTimeoutsAvailable", "isWallClockAvailable",
    "isHighlightsAvailable", "isShotChartAvailable", "isGameFlowAvailable", "isPlayerGridAvailable", "isCommentariesAvailable",
    "isLivePlayersAvailable", "isWagerAvailable", "isDrivechartAvailable", "onWatch",
}

# A true / false key of the site -> the question it answers.
_FLAGS = {
    "active": "is_active", "winner": "is_winner", "starter": "is_starter", "completed": "is_completed",
    "leaf": "is_leaf", "premium": "is_premium", "indoor": "is_indoor", "grass": "is_grass",
    "neutralSite": "is_neutral_site", "conferenceCompetition": "is_conference_game",
    "playByPlayAvailable": "has_play_by_play", "recent": "is_recent", "timeValid": "is_time_set",
    "dateValid": "is_date_set", "major": "is_major", "didNotPlay": "is_dnp", "ejected": "is_ejected",
    "scoringPlay": "is_scoring_play", "shootingPlay": "is_shooting_play", "wasSuspended": "was_suspended",
    "featured": "is_featured", "home": "is_home", "subbedIn": "was_subbed_in", "subbedOut": "was_subbed_out",
    "advance": "is_advancing", "forfeit": "is_forfeit", "available": "is_available", "primary": "is_primary",
    "national": "is_national", "favorite": "is_favorite", "underdog": "is_underdog", "ascending": "is_ascending",
    "bye": "is_bye", "tied": "is_tied", "necessary": "is_necessary", "boxscoreAvailableFlag": "has_boxscore",
    "shootout": "is_shootout", "ownGoal": "is_own_goal", "penaltyKick": "is_penalty_kick", "redCard": "is_red_card",
    "yellowCard": "is_yellow_card", "scoreValueFlag": "is_score", "current": "is_current", "allStar": "is_all_star",
    "qualified": "is_qualified", "final": "is_final", "live": "is_live", "tbd": "is_tbd", "onBench": "is_on_bench",
}

# Keys whose digits are a name, not a quantity: they stay text.
_KEEP_TEXT = ("id", "name", "text", "value", "label", "abbreviation", "jersey", "slug", "code", "summary", "detail",
              "description", "headline", "title", "color", "caption", "alt", "note", "record", "comment", "story",
              "seed", "version", "key", "source", "byline")

_RENAME = {
    "href": "link", "url": "link", "displayClock": "clock_text", "jersey": "jersey_number",
    "displayJersey": "jersey_text", "shortDisplayName": "short_name", "homeAway": "home_away",
    "$t": "text", "alternativePlay": "alternative_play_id", "shortLinkText": "headline",
}


def snake(name):
    """'avgPoints' / 'Last Ten Games' / 'vs. Div.' / 'threePointPct-x' ->
    'avg_points' / 'last_ten_games' / 'vs_div' / 'three_point_pct_x'."""
    text_ = _CAMEL_2.sub(r"\1_\2", _CAMEL_1.sub(r"\1_\2", str(name)))
    return _NOT_WORD.sub("_", text_).strip("_").lower()


_SPACE_RUN = re.compile(r"[ \t\u00a0]{2,}")


def text(value):
    """A trimmed text with its runs of spaces made one ("New York
    Yankees": the site pads the team names of its older games); None for
    '', '-', '--' and anything that is not text. Line breaks stay."""
    if not isinstance(value, str):
        return None
    value = _SPACE_RUN.sub(" ", value.strip())
    return None if value.lower() in _EMPTY_TEXTS else value


_ENTITY_RE = re.compile(r"&(?:[a-zA-Z]{2,8}|#\d{1,6}|#x[0-9a-fA-F]{1,5});")


def plain(value):
    """text(), with HTML turned into plain text and entities ('&amp;') read."""
    value = text(value)
    if value and _HTML_RE.search(value):
        return text(html_to_text(value))
    if value and _ENTITY_RE.search(value):
        return text(html.unescape(value))
    return value


def number(value):
    """A number, or a number written as text ('125', '.773', '+8.5',
    '1,204') -> int / float; None for anything else (bools included)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return int(value) if isinstance(value, float) and value == int(value) else value
    if isinstance(value, str):
        candidate = value.strip().replace(",", "")
        if _NUMBER_RE.match(candidate):
            parsed = float(candidate)
            return int(parsed) if parsed == int(parsed) and "." not in candidate else parsed
    return None


def integer(value):
    """number(), kept only when it is whole."""
    parsed = number(value)
    if isinstance(parsed, float) and parsed == int(parsed):
        return int(parsed)
    return parsed if isinstance(parsed, int) else None


def stat(value):
    """A statistic as the site prints it -> a number when it is one
    ('36.3', '.773', '+5', '1,204'), the text when it is not ('10-18',
    'W3', '35:12'), None for '', '-' and '--'."""
    if isinstance(value, bool):
        return None
    parsed = number(value)
    if parsed is not None:
        return parsed
    return text(value) if isinstance(value, str) else None


def iso(value):
    """The site's date ('2026-12-04T00:30Z', '2026-09-30T07:00:00.000+00:00')
    -> '2026-12-04T00:30:00Z' in UTC; a bare date stays a date; None for
    anything else."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    found = _DATE_RE.match(value)
    if not found:
        return value if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None
    day, hour, minute, second, zone = found.groups()
    stamp = f"{day}T{hour}:{minute}:{second or '00'}"
    if zone and zone not in ("Z", "+00:00", "+0000", "-00:00"):
        from datetime import datetime, timedelta
        sign = 1 if zone[0] == "+" else -1
        digits = zone[1:].replace(":", "")
        offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:4]))
        try:
            stamp = (datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S") - sign * offset).strftime("%Y-%m-%dT%H:%M:%S")
        except (ValueError, OverflowError):
            return None
    return stamp + "Z"


def us_date(value):
    """'12/30/1984' (the site's month-first birth date) -> '1984-12-30'."""
    found = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", (value or "").strip()) if isinstance(value, str) else None
    if not found:
        return iso(value)[:10] if iso(value) else None
    month, day, year = found.groups()
    return f"{year}-{int(month):02d}-{int(day):02d}"


def color(value):
    """A colour the site writes as six hex digits ('552583') -> '#552583';
    one that already has its '#' stays; None for anything else."""
    value = text(value)
    if value and re.fullmatch(r"[0-9a-fA-F]{6}|[0-9a-fA-F]{3}", value):
        return "#" + value.lower()
    return value


def image(value):
    """A logo / headshot / flag as the site sends it (an address, an object
    with `href`, a list of them) -> the address."""
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("href") or value.get("url")
    return refs.absolute_link(value)


def link_of(links, *wanted):
    """The page on www.espn.com out of the site's list of links: the first
    whose `rel` has one of `wanted`, else the first desktop link, else the
    first link. A dict of {web: {href}} (news) is read too."""
    if isinstance(links, dict):
        web = links.get("web") or links.get("mobile") or {}
        return refs.absolute_link(web.get("href") if isinstance(web, dict) else web)
    if not isinstance(links, list):
        return None
    rows = [row for row in links if isinstance(row, dict) and row.get("href")]
    for name in wanted:
        for row in rows:
            if name in (row.get("rel") or []) and "desktop" in (row.get("rel") or [name, "desktop"]):
                return refs.absolute_link(row["href"])
    for row in rows:
        if "desktop" in (row.get("rel") or []):
            return refs.absolute_link(row["href"])
    return refs.absolute_link(rows[0]["href"]) if rows else None


def _is_image(value):
    return isinstance(value, dict) and "href" in value and set(value) <= {"href", "alt", "rel", "width", "height", "lastUpdated"}


def _key(key, value):
    if key in _RENAME:
        return _RENAME[key]
    if key.endswith("Url"):
        return snake(key[:-3]) + "_link"
    name = snake(key)
    if isinstance(value, bool):
        if key in _FLAGS:
            return _FLAGS[key]
        if not name.startswith(("is_", "has_", "can_", "are_", "was_", "should_", "does_")):
            return "is_" + name
    return name


def tidy(value, key=""):
    """Whatever the site sends -> the same data under the value rules of
    this module (see the top). Dicts and lists are walked; a dict that ends
    up empty is None."""
    if isinstance(value, dict):
        if _is_image(value):
            return refs.absolute_link(value.get("href"))
        out = {}
        for raw_key, item in value.items():
            if raw_key in _DROP or raw_key.startswith(("$", "__")):
                continue
            if raw_key == "links":
                out.setdefault("link", link_of(item))
                continue
            if raw_key in ("logos", "logo", "headshot", "flag", "logoDark") and isinstance(item, (list, dict, str)):
                name = {"logos": "logo", "logoDark": "logo_dark"}.get(raw_key, raw_key)
                if raw_key == "flag" and isinstance(item, dict) and text(item.get("alt")):
                    out.setdefault("country", text(item.get("alt")))
                out[name] = image(item)
                continue
            out[_key(raw_key, item)] = tidy(item, raw_key)
        return out or None
    if isinstance(value, list):
        return [tidy(item, key) for item in value]
    if isinstance(value, str):
        cleaned = text(value)
        if cleaned is None:
            return None
        lowered = snake(key)
        if "color" in lowered:
            return color(cleaned)
        stamp = iso(cleaned)
        if stamp and "T" in cleaned:
            return stamp
        if lowered in ("link", "href", "url") or lowered.endswith(("_link", "_url")) or key in ("href", "url"):
            return refs.absolute_link(cleaned) or cleaned
        if _HTML_RE.search(cleaned):
            return text(html_to_text(cleaned))
        if lowered != "display_clock" and not any(word in lowered for word in _KEEP_TEXT):
            parsed = number(cleaned)
            if parsed is not None:
                return parsed
        return cleaned
    if isinstance(value, float):
        return number(value)
    return value


def rest(value, *handled):
    """tidy() of a record without the keys a parser already wrote."""
    if not isinstance(value, dict):
        return {}
    return tidy({k: v for k, v in value.items() if k not in handled}) or {}


# ---- the shared records ----------------------------------------------------------------

def league_ref(league):
    """{id, slug, name, abbreviation} of the site's league object."""
    league = league if isinstance(league, dict) else {}
    return {
        "id": text(str(league["id"])) if league.get("id") is not None else None,
        "slug": text(league.get("slug")),
        "name": text(league.get("name")) or text(league.get("displayName")),
        "abbreviation": text(league.get("abbreviation")) or text(league.get("shortName")),
    }


def season_ref(season):
    """{year, name, type, type_name} of the site's season object; the type
    is preseason / regular / postseason / offseason when the site numbers
    it 1-4 (soccer and others number a season's parts their own way: null)."""
    if not isinstance(season, dict):
        return {"year": integer(season), "name": None, "type": None, "type_name": None}
    kind = season.get("type")
    kind_number = integer(kind.get("type") if isinstance(kind, dict) and "type" in kind else
                          (kind.get("id") if isinstance(kind, dict) else kind))
    return {
        "year": integer(season.get("year")),
        "name": text(season.get("displayName")) or text(season.get("name")),
        "type": refs.SEASON_TYPE_NAMES.get(kind_number),
        "type_name": (text(kind.get("name")) if isinstance(kind, dict) else None) or text(season.get("slug")),
    }


_TEAM_KEYS = ("id", "uid", "guid", "slug", "location", "name", "nickname", "abbreviation", "displayName", "shortDisplayName",
              "color", "alternateColor", "logo", "logos", "logoDark", "links", "isActive", "active", "shortName",
              "seasonSummary", "recordSummary", "standingSummary")


def team_ref(team):
    """The team record every endpoint shares; None when there is no team.
    Whatever else the site sends with a team follows the fixed keys."""
    if not isinstance(team, dict) or not (team.get("id") or team.get("displayName") or team.get("name")):
        return None
    place, nick = text(team.get("location")), text(team.get("name"))
    full = text(team.get("displayName"))
    if not full and place and nick and not nick.lower().startswith(place.lower()):
        full = f"{place} {nick}"                                # the rankings send "Georgia" + "Bulldogs" and no full name
    return {
        "id": text(str(team["id"])) if team.get("id") is not None else None,
        "name": full or nick or place,
        "short_name": text(team.get("shortDisplayName")) or text(team.get("shortName")) or nick,
        "abbreviation": text(team.get("abbreviation")),
        "location": place,
        "nickname": nick if full else None,
        "slug": text(team.get("slug")),
        "color": color(team.get("color")),
        "alternate_color": color(team.get("alternateColor")),
        "logo": image(team.get("logo") or team.get("logos")),
        "link": link_of(team.get("links"), "clubhouse") or refs.absolute_link(team.get("clubhouse")),
        **{k: v for k, v in rest(team, *_TEAM_KEYS, "clubhouse").items()
           if v is not None and (not isinstance(v, (dict, list)) or k == "uniform")},
    }


_ATHLETE_KEYS = ("id", "uid", "guid", "displayName", "fullName", "name", "shortName", "firstName", "lastName", "jersey",
                 "position", "headshot", "links", "flag", "team", "teams", "slug", "active", "status",
                 "shortname", "flagAltText")


def position_name(position):
    """A position as the site writes it (an object or a text) -> its abbreviation or name."""
    if isinstance(position, dict):
        return text(position.get("abbreviation")) or text(position.get("displayName")) or text(position.get("name"))
    return text(position)


_LINK_ID = re.compile(r"/id/(\d+)(?:/|$)")


def _id_in_link(link):
    """'https://www.espn.com/nba/player/_/id/4397020/luguentz-dort' -> '4397020'."""
    found = _LINK_ID.search(link or "")
    return found.group(1) if found else None


def athlete_ref(athlete, with_team=True):
    """The player record every endpoint shares; None when there is no
    player. Whatever else the site sends with a player follows the fixed keys."""
    if not isinstance(athlete, dict) or not (athlete.get("id") or athlete.get("displayName") or athlete.get("fullName")):
        return None
    flag = athlete.get("flag") if isinstance(athlete.get("flag"), dict) else {}
    position = athlete.get("position")
    card = link_of(athlete.get("links"), "playercard")
    out = {
        # the injuries list sends a player without an id: the player page's link carries it
        "id": text(str(athlete["id"])) if athlete.get("id") is not None else _id_in_link(card),
        "name": text(athlete.get("displayName")) or text(athlete.get("fullName")) or text(athlete.get("name")),
        "short_name": text(athlete.get("shortName")) or text(athlete.get("shortname")),       # the rankings write it lower-case
        "jersey_number": text(athlete.get("jersey")),
        "position": position_name(position),
        "country": text(flag.get("alt")) or text(athlete.get("flagAltText")) or text(athlete.get("citizenship")),
        "headshot": image(athlete.get("headshot")),
        "link": card,
    }
    if text(athlete.get("firstName")) or text(athlete.get("lastName")):
        out["first_name"], out["last_name"] = text(athlete.get("firstName")), text(athlete.get("lastName"))
    if isinstance(position, dict) and (text(position.get("displayName")) or text(position.get("name"))):
        out["position_name"] = text(position.get("displayName")) or text(position.get("name"))
    if athlete.get("flag"):                                      # an object, or (rankings) the picture's address
        out["flag"] = image(athlete["flag"])
    if isinstance(athlete.get("active"), bool):
        out["is_active"] = athlete["active"]
    if athlete.get("status"):
        status = athlete["status"]
        out["status"] = text(status.get("name")) if isinstance(status, dict) else text(status)
    if with_team:
        team = athlete.get("team") if isinstance(athlete.get("team"), dict) else None
        if team is None and isinstance(athlete.get("teams"), list) and athlete["teams"]:
            team = athlete["teams"][0] if isinstance(athlete["teams"][0], dict) else None
        out["team"] = team_ref(team)
    out.update({key: value for key, value in rest(athlete, *_ATHLETE_KEYS, "citizenship").items() if value is not None})
    return out


def venue_ref(venue):
    """{id, name, city, state, country, ...} of a venue; None without one."""
    if not isinstance(venue, dict) or not (venue.get("fullName") or venue.get("displayName") or venue.get("id") or venue.get("shortName")):
        return None
    address = venue.get("address") if isinstance(venue.get("address"), dict) else {}
    images = venue.get("images") if isinstance(venue.get("images"), list) else []
    return {
        "id": text(str(venue["id"])) if venue.get("id") is not None else None,
        "name": text(venue.get("fullName")) or text(venue.get("displayName")) or text(venue.get("shortName")),
        "city": text(address.get("city")),
        "state": text(address.get("state")),
        "country": text(address.get("country")),
        "address": text(address.get("address1")) or text(address.get("summary")),
        "zip_code": text(str(address["zipCode"])) if address.get("zipCode") else None,
        "capacity": integer(venue.get("capacity")),
        "is_indoor": venue.get("indoor") if isinstance(venue.get("indoor"), bool) else None,
        "is_grass": venue.get("grass") if isinstance(venue.get("grass"), bool) else None,
        "image": image(images),
        **rest(venue, "id", "uid", "guid", "fullName", "displayName", "shortName", "address", "capacity", "indoor", "grass", "images"),
    }


def status_ref(status):
    """A game's status: state is scheduled / live / final."""
    status = status if isinstance(status, dict) else {}
    kind = status.get("type") if isinstance(status.get("type"), dict) else {}
    return {
        "state": refs.STATE_NAMES.get(kind.get("state")),
        "name": text(kind.get("description")),
        "detail": text(kind.get("detail")),
        "short_detail": text(kind.get("shortDetail")),
        "code": text(kind.get("name")),
        "is_completed": kind.get("completed") if isinstance(kind.get("completed"), bool) else None,
        "period": integer(status.get("period")),
        "clock_seconds": number(status.get("clock")),
        "clock_text": text(status.get("displayClock")),
        **rest(status, "type", "period", "clock", "displayClock"),
        **{k: v for k, v in rest(kind, "id", "name", "state", "completed", "description", "detail", "shortDetail").items()},
    }


def stat_key(name, label=None):
    """The key a statistic is answered under: its name (else its label) in snake_case."""
    return snake(name) or snake(label or "") or "value"


def stat_map(keys, values):
    """Two parallel lists the site sends (stat names, then one row of
    values) -> {snake_case name: value}. A name used twice keeps both, the
    second as <name>_2."""
    out = {}
    for index, name in enumerate(keys or []):
        key = stat_key(name) if name else f"column_{index + 1}"
        while key in out:
            key += "_2"
        out[key] = stat(values[index]) if isinstance(values, list) and index < len(values) else None
    return out


def columns(names, labels=None, display_names=None, descriptions=None):
    """The legend of a stat table: one {key, label, name, description} per column."""
    labels, display_names, descriptions = labels or [], display_names or [], descriptions or []
    at = lambda rows, i: text(rows[i]) if i < len(rows) and isinstance(rows[i], str) else None
    seen, out = set(), []
    for index, name in enumerate(names or []):
        key = stat_key(name) if name else f"column_{index + 1}"
        while key in seen:
            key += "_2"
        seen.add(key)
        out.append({"key": key, "label": at(labels, index), "name": at(display_names, index),
                    "description": at(descriptions, index)})
    return out


def named_stats(stats):
    """The site's list of {name, displayValue, value, ...} statistics ->
    {snake_case name: value}; the printed value wins ('W3', '9-2', .773),
    the raw number is used when nothing is printed."""
    out = {}
    for row in stats or []:
        if not isinstance(row, dict):
            continue
        key = stat_key(row.get("name") or row.get("type") or row.get("abbreviation") or "", row.get("displayName"))
        shown = row.get("displayValue") if row.get("displayValue") is not None else row.get("summary")
        value = stat(shown)
        if value is None and not text(shown if isinstance(shown, str) else None):
            value = number(row.get("value"))
        while key in out:
            key += "_2"
        out[key] = value
    return out


def stat_legend(stats):
    """The legend of a list of {name, displayName, abbreviation,
    description} statistics: one {key, label, name, description} each."""
    seen, out = set(), []
    for row in stats or []:
        if not isinstance(row, dict):
            continue
        key = stat_key(row.get("name") or row.get("type") or row.get("abbreviation") or "", row.get("displayName"))
        if key in seen:
            continue
        seen.add(key)
        out.append({"key": key, "label": text(row.get("abbreviation")) or text(row.get("shortDisplayName")),
                    "name": text(row.get("displayName")) or text(row.get("shortDisplayName")),
                    "description": text(row.get("description"))})
    return out


# ---- more shared records: injuries, articles, videos -------------------------------------

def injury_row(injury, team=None, long_notes=True):
    """One injury report line. `long_notes` False leaves out the long
    comment (config.ESPN_INJURY_LONG_NOTES: the site's pages print the
    short one only)."""
    injury = injury if isinstance(injury, dict) else {}
    kind = injury.get("type") if isinstance(injury.get("type"), dict) else {}
    details = injury.get("details") if isinstance(injury.get("details"), dict) else {}
    fantasy = details.get("fantasyStatus") if isinstance(details.get("fantasyStatus"), dict) else {}
    athlete = athlete_ref(injury.get("athlete"))
    if athlete:
        # the player's `notes` repeat the short and the long comment below: the long one would slip
        # past the config switch there
        athlete.pop("notes", None)
    if athlete and athlete.get("team") is None and team:
        athlete["team"] = team
    return {
        "id": text(str(injury["id"])) if injury.get("id") is not None else None,
        "status": text(injury.get("status")),
        "status_code": text(kind.get("abbreviation")),
        "date": iso(injury.get("date")),
        "athlete": athlete,
        "team": (athlete or {}).get("team") or team,
        "injury_type": text(details.get("type")),
        "location": text(details.get("location")),
        "detail": text(details.get("detail")),
        "side": text(details.get("side")),
        "return_date": iso(details.get("returnDate")),
        "fantasy_status": text(fantasy.get("description")),
        "short_comment": plain(injury.get("shortComment")),
        "long_comment": plain(injury.get("longComment")) if long_notes else None,
        "source": text((injury.get("source") or {}).get("description")) if isinstance(injury.get("source"), dict) else None,
    }


def _picture(picture):
    if not isinstance(picture, dict):
        return None
    return {
        "link": refs.absolute_link(picture.get("url") or picture.get("href")),
        "caption": text(picture.get("caption")) or text(picture.get("name")),
        "credit": text(picture.get("credit")),
        "alt": text(picture.get("alt")),
        "type": text(picture.get("type")),
        "width": integer(picture.get("width")),
        "height": integer(picture.get("height")),
    }


def _category(category):
    """What an article is filed under: a league, a team, a player, a topic."""
    if not isinstance(category, dict) or not text(category.get("description")):
        return None
    kind = text(category.get("type"))
    inner = category.get(kind) if kind and isinstance(category.get(kind), dict) else {}
    own_id = category.get(f"{kind}Id") if kind else None
    link = None
    for side in ("web", "mobile"):
        hrefs = ((inner.get("links") or {}).get(side) or {}) if isinstance(inner.get("links"), dict) else {}
        for value in hrefs.values() if isinstance(hrefs, dict) else []:
            if isinstance(value, dict) and value.get("href"):
                link = link or refs.absolute_link(value["href"])
    return {
        "type": kind,
        "id": text(str(own_id)) if own_id is not None else None,
        "name": text(category.get("description")),
        "abbreviation": text(inner.get("abbreviation")),
        "link": link,
    }


def article_row(article, with_story=False):
    """One story as a news list, a game and the article call carry it.
    The writers' email and Twitter handle the site sends with a story are
    left out: the byline is what a story page prints."""
    if not isinstance(article, dict) or not (article.get("id") or article.get("headline")):
        return None
    links = article.get("links") if isinstance(article.get("links"), dict) else {}
    pictures = [p for p in (_picture(x) for x in article.get("images") or []) if p and p["link"]]
    # what a story's own call carries and a list leaves out: there only when sent
    full = {
        "title": plain(article.get("title")) or plain(article.get("linkText")),
        "section": text(article.get("section")),
        "source": text(article.get("source")),
        "originally_posted": iso(article.get("originallyPosted")),
        "is_live_blog": article.get("isLiveBlog") if isinstance(article.get("isLiveBlog"), bool) else None,
        "game_id": text(str(article["gameId"])) if article.get("gameId") else None,
        "keywords": [k for k in (text(x) for x in article.get("keywords") or []) if k],
    }
    out = {
        "id": text(str(article["id"])) if article.get("id") is not None else None,
        "type": text(article.get("type")),
        "headline": plain(article.get("headline")),
        "description": plain(article.get("description")),
        "byline": text(article.get("byline")),
        "published": iso(article.get("published")),
        "last_modified": iso(article.get("lastModified")),
        "is_premium": article.get("premium") if isinstance(article.get("premium"), bool) else None,
        "link": link_of(links) or refs.story_link(article.get("id")),
        "image": pictures[0]["link"] if pictures else None,
        "images": pictures,
        "categories": [c for c in (_category(x) for x in article.get("categories") or []) if c],
        **{key: value for key, value in full.items() if with_story or value not in (None, [])},
    }
    if with_story:
        out["story"] = text(html_to_text(article.get("story"))) if isinstance(article.get("story"), str) else None
        out["related"] = [r for r in (related_row(x) for x in article.get("related") or []) if r]
        videos = article.get("video") if isinstance(article.get("video"), list) else []
        out["videos"] = [v for v in (video_row(x) for x in videos) if v]
    return out


def related_row(item):
    """A story or clip an article links to."""
    if not isinstance(item, dict) or not (item.get("id") or item.get("headline")):
        return None
    links = item.get("links") if isinstance(item.get("links"), dict) else {}
    pictures = [p for p in (_picture(x) for x in item.get("images") or []) if p and p["link"]]
    return {
        "id": text(str(item["id"])) if item.get("id") is not None else None,
        "type": text(item.get("type")),
        "headline": plain(item.get("headline")) or plain(item.get("title")),
        "description": plain(item.get("description")),
        "published": iso(item.get("published")) or iso(item.get("originalPublishDate")),
        "link": link_of(links),
        "image": pictures[0]["link"] if pictures else refs.absolute_link(item.get("thumbnail")),
    }


def video_row(video):
    """One clip: its page, its thumbnail and the stream the page plays."""
    if not isinstance(video, dict) or not (video.get("id") or video.get("headline")):
        return None
    links = video.get("links") if isinstance(video.get("links"), dict) else {}
    source = links.get("source") if isinstance(links.get("source"), dict) else {}
    hls = source.get("HLS") if isinstance(source.get("HLS"), dict) else {}
    restrictions = video.get("timeRestrictions") if isinstance(video.get("timeRestrictions"), dict) else {}
    return {
        "id": text(str(video["id"])) if video.get("id") is not None else None,
        "headline": plain(video.get("headline")) or plain(video.get("title")),
        "description": plain(video.get("description")) or plain(video.get("caption")),
        "duration_seconds": integer(video.get("duration")),
        "published": iso(video.get("originalPublishDate")) or iso(video.get("published")),
        "last_modified": iso(video.get("lastModified")),
        "expires": iso(restrictions.get("expirationDate")),
        "source": text(video.get("source")),
        "thumbnail": refs.absolute_link(video.get("thumbnail")),
        "link": link_of(links),
        "stream_link": refs.absolute_link(hls.get("href")) or refs.absolute_link(source.get("href")),
        "mp4_link": refs.absolute_link(source.get("href")),
    }
