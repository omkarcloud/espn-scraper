"""ESPN site API answers -> clean dicts for every /espn/* endpoint. Pure
functions, no network. The value rules (snake_case keys, numbers as
numbers, ISO dates, null for missing) and the records every endpoint shares
are in clean.py; the game parsers are in game_parsers.py and re-exported
here.

Statistics come from the site as parallel lists (a list of stat names, then
one list of values per row). Here every row is a {stat_name: value} object
with the site's own stat names in snake_case, and the answer carries
`columns`: one {key, label, name, description} per stat, so a caller can
print the table the page shows.
"""
import re
from datetime import datetime, timedelta
from urllib.parse import unquote

from espn import refs
from espn.clean import (article_row, athlete_ref, color, columns, image, injury_row, integer, iso, league_ref, link_of,
                        named_stats, number, plain, position_name, rest, season_ref, stat, stat_key, stat_legend,
                        stat_map, team_ref, text, tidy, us_date, venue_ref, video_row)
from espn.game_parsers import (game_state, parse_boxscore, parse_competition, parse_competitor,  # noqa: F401
                               parse_event, parse_game_details, parse_lineups, parse_odds_page, parse_plays,
                               parse_scoreboard, parse_summary, parse_summary_odds, parse_win_probability, play_row)


def _id(value):
    return text(str(value)) if value is not None and not isinstance(value, (dict, list, bool)) else None


def _pages(page, limit, total):
    """The pagination block route_glue lifts into the answer."""
    total = total or 0
    return {"page": page, "items_per_page": limit, "total_pages": -(-total // limit) if total and limit else 0,
            "total_count": total}


# ---- leagues ---------------------------------------------------------------------------

def parse_leagues(raw, sport):
    """A sport's league list -> rows a caller can pass as `league`. The
    cricket series the site lists without a slug cannot be asked for and
    are left out."""
    rows = []
    for league in (raw or {}).get("leagues") or []:
        if not isinstance(league, dict) or not text(league.get("slug")):
            continue
        season = league.get("season") if isinstance(league.get("season"), dict) else {}
        kind = season.get("type") if isinstance(season.get("type"), dict) else {}
        has_standings = league.get("hasStandings") if isinstance(league.get("hasStandings"), bool) else kind.get("hasStandings")
        rows.append({
            "slug": text(league.get("slug")),
            "id": _id(league.get("id")),
            "name": text(league.get("name")),
            "short_name": text(league.get("shortName")),
            "abbreviation": text(league.get("abbreviation")),
            "sport": sport,
            "has_standings": has_standings if isinstance(has_standings, bool) else None,
            "logo": image(league.get("logos")),
            "link": link_of(league.get("links")) or refs.league_link(refs.league_of(sport, league.get("slug"))),
        })
    return rows


def _season_type(kind):
    kind = kind if isinstance(kind, dict) else {}
    number_ = integer(kind.get("type"))
    week = kind.get("week") if isinstance(kind.get("week"), dict) else {}
    return {
        "id": _id(kind.get("id")),
        "type": refs.SEASON_TYPE_NAMES.get(number_),
        "name": text(kind.get("name")),
        "abbreviation": text(kind.get("abbreviation")),
        "start_date": iso(kind.get("startDate")),
        "end_date": iso(kind.get("endDate")),
        "current_week": integer(week.get("number")),
        "current_week_name": text(week.get("text")),
        "has_standings": kind.get("hasStandings") if isinstance(kind.get("hasStandings"), bool) else None,
    }


def _season(season):
    season = season if isinstance(season, dict) else {}
    kinds = season.get("types") if isinstance(season.get("types"), list) else []
    return {
        "year": integer(season.get("year")),
        "name": text(season.get("displayName")) or text(season.get("name")),
        "start_date": iso(season.get("startDate")),
        "end_date": iso(season.get("endDate")),
        "types": [_season_type(k) for k in kinds if isinstance(k, dict)],
    }


def parse_seasons(raw):
    """Every season the site has for a league, newest first, each with its
    parts (preseason, regular season, postseason) and their dates. The
    `year` is what the other endpoints take as `season`."""
    seasons = [_season(s) for s in (raw or {}).get("seasons") or [] if isinstance(s, dict)]
    return {"count": len(seasons), "seasons": seasons}


# ---- standings -------------------------------------------------------------------------

def _rank_of(stats):
    for key in ("rank", "playoff_seed"):
        value = stats.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
    return None


def _standing_entries(block):
    entries = []
    for entry in (block or {}).get("entries") or []:
        if not isinstance(entry, dict):
            continue
        stats = named_stats(entry.get("stats"))
        note = entry.get("note") if isinstance(entry.get("note"), dict) else {}
        entries.append({
            "rank": _rank_of(stats),
            "team": team_ref(entry.get("team")),
            "athlete": athlete_ref(entry.get("athlete")),
            "note": text(note.get("description")),
            "note_color": color(note.get("color")),
            "stats": stats,
        })
    if entries and all(e["rank"] is not None for e in entries):
        entries.sort(key=lambda e: e["rank"])
        ranks = [e["rank"] for e in entries]
        seeded = all(_rank_of({"rank": e["stats"].get("rank")}) is None for e in entries)
        if seeded and len(set(ranks)) == len(ranks):
            # a division's table carries the seeds of its conference (1, 5, 6, 9, 13): the rank is the place in this table
            for place, entry in enumerate(entries, 1):
                entry["rank"] = place
    return entries


def _standing_group(group):
    group = group if isinstance(group, dict) else {}
    block = group.get("standings") if isinstance(group.get("standings"), dict) else {}
    return {
        "id": _id(group.get("id")),
        "name": text(group.get("name")),
        "abbreviation": text(group.get("abbreviation")),
        "is_conference": group.get("isConference") if isinstance(group.get("isConference"), bool) else None,
        "entries": _standing_entries(block),
        "groups": [_standing_group(child) for child in group.get("children") or [] if isinstance(child, dict)],
    }


def _first_entry_stats(group):
    block = group.get("standings") if isinstance(group.get("standings"), dict) else {}
    for entry in block.get("entries") or []:
        if isinstance(entry, dict) and entry.get("stats"):
            return entry["stats"]
    for child in group.get("children") or []:
        found = _first_entry_stats(child) if isinstance(child, dict) else None
        if found:
            return found
    return None


def _first_block(group):
    if isinstance(group.get("standings"), dict):
        return group["standings"]
    for child in group.get("children") or []:
        found = _first_block(child) if isinstance(child, dict) else None
        if found:
            return found
    return None


def parse_standings(raw):
    """A standings answer -> the league's table as the site groups it:
    `groups` are conferences (each with its `groups` of divisions when the
    table is split that deep), and a league without conferences is one
    group. Entries are teams, or drivers / players for racing and others."""
    raw = raw if isinstance(raw, dict) else {}
    children = [c for c in raw.get("children") or [] if isinstance(c, dict)]
    own = raw.get("standings") if isinstance(raw.get("standings"), dict) else None
    groups = [_standing_group(child) for child in children]
    if own and own.get("entries"):
        groups.insert(0, _standing_group({"id": raw.get("id"), "name": raw.get("name"), "abbreviation": raw.get("abbreviation"),
                                          "standings": own}))
    block = _first_block(raw) or {}
    season = raw.get("season") if isinstance(raw.get("season"), dict) else {}
    kind = integer(block.get("seasonType"))
    year = integer(block.get("season")) or integer(season.get("year"))
    # the answer lists each season's parts: soccer numbers its one part 1 (the whole season), which is no preseason
    part = next((t for s in raw.get("seasons") or [] if isinstance(s, dict) and integer(s.get("year")) == year
                 for t in s.get("types") or [] if isinstance(t, dict) and integer(t.get("id")) == kind), None)
    if part and text(part.get("abbreviation")) not in ("pre", "reg", "post", "off"):
        kind = None
    # the answer's own `id` is its GROUP (NBA 7, Premier League 23); the league's id is the `l:` part of the uid (46, 700)
    league_id = re.search(r"(?:^|~)l:(\d+)", str(raw.get("uid") or ""))
    return {
        "league": {"id": league_id.group(1) if league_id else _id(raw.get("id")), "name": text(raw.get("name")),
                   "abbreviation": text(raw.get("abbreviation"))},
        "season": {
            "year": year,
            "name": text(block.get("seasonDisplayName")) or text(season.get("displayName")),
            "type": refs.SEASON_TYPE_NAMES.get(kind),
            "start_date": iso(season.get("startDate")),
            "end_date": iso(season.get("endDate")),
        },
        "columns": stat_legend(_first_entry_stats(raw) or []),
        "groups": groups,
    }


# ---- teams of a league -------------------------------------------------------------------

def parse_teams(raw):
    """The teams list of a league."""
    sport = ((raw or {}).get("sports") or [{}])[0] if isinstance((raw or {}).get("sports"), list) else {}
    league = (sport.get("leagues") or [{}])[0] if isinstance(sport.get("leagues"), list) else {}
    teams = [team_ref(row.get("team")) for row in league.get("teams") or [] if isinstance(row, dict)]
    return {
        "league": league_ref(league),
        "season": season_ref(league.get("season") or {"year": league.get("year")}),
        "teams": [t for t in teams if t],
    }


# ---- leaders ---------------------------------------------------------------------------

def _leader(row, rank):
    row = row if isinstance(row, dict) else {}
    athlete = row.get("athlete") if isinstance(row.get("athlete"), dict) else {}
    statistics = row.get("statistics") or athlete.get("statistics")
    team = row.get("team") if isinstance(row.get("team"), dict) else athlete.get("team")
    return {
        "rank": rank,
        "value": number(row.get("value")),
        "display_value": text(row.get("displayValue")),
        "athlete": athlete_ref({k: v for k, v in athlete.items() if k != "statistics"}, with_team=False) if athlete else None,
        "team": team_ref(team),
        "statistics": named_stats(statistics) if isinstance(statistics, list) else {},
    }


def _leader_categories(rows):
    out = []
    for category in rows or []:
        if not isinstance(category, dict):
            continue
        out.append({
            "key": stat_key(category.get("name") or "", category.get("displayName")),
            "name": text(category.get("displayName")),
            "abbreviation": text(category.get("abbreviation")),
            "leaders": [_leader(row, rank) for rank, row in enumerate(category.get("leaders") or [], 1) if isinstance(row, dict)],
        })
    return out


def parse_leaders(raw):
    """The stat leaders of a league: one category per stat (points per
    game, assists ...), each with its top players in order."""
    raw = raw if isinstance(raw, dict) else {}
    block = raw.get("leaders") if isinstance(raw.get("leaders"), dict) else {}
    return {
        "league": league_ref(raw.get("league")),
        "season": season_ref(raw.get("requestedSeason") or raw.get("currentSeason") or raw.get("season")),
        "categories": _leader_categories(block.get("categories")),
    }


def parse_soccer_leaders(raw):
    """Soccer's leaders (goals and assists), in the shape of parse_leaders."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "league": league_ref(raw.get("league")),
        "season": season_ref(raw.get("season")),
        "categories": _leader_categories(raw.get("stats")),
    }


# ---- the statistics tables ---------------------------------------------------------------

def _table_columns(categories):
    out = []
    for category in categories or []:
        if not isinstance(category, dict) or not category.get("names"):
            continue
        group = stat_key(category.get("name") or "")
        for column in columns(category.get("names"), category.get("labels"), category.get("displayNames"), category.get("descriptions")):
            out.append({"group": group, **column})
    return out


def _table_stats(row_categories, categories):
    """{group: {stat: value}} of one row of the player / team table."""
    names = {}
    for category in categories or []:
        if isinstance(category, dict) and category.get("names"):
            names.setdefault(category.get("name"), category["names"])
    stats, ranks = {}, {}
    for category in row_categories or []:
        if not isinstance(category, dict) or category.get("name") not in names:
            continue
        group = stat_key(category["name"])
        values = category.get("totals") if category.get("totals") else category.get("values")
        if group in stats or not values:
            continue
        stats[group] = stat_map(names[category["name"]], values)
        rank_row = stat_map(names[category["name"]], category.get("ranks") or [])
        if any(v is not None for v in rank_row.values()):
            ranks[group] = rank_row
    return stats, ranks


def _table_page(raw):
    block = (raw or {}).get("pagination") if isinstance((raw or {}).get("pagination"), dict) else {}
    return _pages(integer(block.get("page")) or 1, integer(block.get("limit")) or 50, integer(block.get("count")) or 0)


def parse_player_table(raw):
    """One page of the league's player statistics table."""
    raw = raw if isinstance(raw, dict) else {}
    categories = raw.get("categories") if isinstance(raw.get("categories"), list) else []
    page = _table_page(raw)
    players = []
    for index, row in enumerate(raw.get("athletes") or []):
        if not isinstance(row, dict):
            continue
        athlete = dict(row.get("athlete")) if isinstance(row.get("athlete"), dict) else {}
        team = {"id": athlete.get("teamId"), "name": athlete.get("teamName"), "abbreviation": athlete.get("teamShortName"),
                "logos": athlete.get("teamLogos")}
        own_teams = [t for t in athlete.get("teams") or [] if isinstance(t, dict) and t.get("id")]
        for key in ("teamId", "teamName", "teamShortName", "teamLogos", "teamUId", "teams", "type"):
            athlete.pop(key, None)
        stats, ranks = _table_stats(row.get("categories"), categories)
        players.append({
            "rank": (page["page"] - 1) * page["items_per_page"] + index + 1,
            "athlete": athlete_ref(athlete, with_team=False),
            "team": team_ref(own_teams[0]) if own_teams else team_ref(team),
            "stats": stats,
            "ranks": ranks or None,
        })
    return {
        "league": league_ref(raw.get("league")),
        "season": season_ref(raw.get("requestedSeason") or raw.get("currentSeason")),
        "columns": _table_columns(categories),
        "players": players,
        "pagination": page,
    }


def parse_team_table(raw):
    """The league's team statistics table: every team, one row."""
    raw = raw if isinstance(raw, dict) else {}
    categories = raw.get("categories") if isinstance(raw.get("categories"), list) else []
    teams = []
    for row in raw.get("teams") or []:
        if not isinstance(row, dict):
            continue
        stats, ranks = _table_stats(row.get("categories"), categories)
        teams.append({"team": team_ref(row.get("team")), "stats": stats, "ranks": ranks or None})
    return {
        "league": league_ref(raw.get("league")),
        "season": season_ref(raw.get("requestedSeason") or raw.get("currentSeason")),
        "columns": _table_columns(categories),
        "teams": teams,
    }


def parse_positions(raw):
    """The position groups a league's player table can be filtered by:
    {abbreviation, name or slug in lower case: the site's position id}.
    Only the groups (Guard, Forward, Center): the table answers no rows
    for a position inside a group (Point Guard)."""
    out = {}
    for row in raw if isinstance(raw, list) else (raw or {}).get("items") or []:
        if not isinstance(row, dict) or row.get("id") in (None, "0", 0) or row.get("parent"):
            continue
        if "coach" in str(row.get("name") or "").lower():
            continue
        for label in (row.get("abbreviation"), row.get("name"), row.get("slug")):
            if text(label):
                out.setdefault(text(label).lower(), str(row["id"]))
    return out


# ---- injuries, transactions, rankings ----------------------------------------------------

def parse_injuries(raw, long_notes=True):
    """The injury report of a league (or of one team): one row per player."""
    raw = raw if isinstance(raw, dict) else {}
    rows = []
    for item in raw.get("injuries") or []:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("injuries"), list):              # the league answer groups the rows by team
            team = team_ref({"id": item.get("id"), "displayName": item.get("displayName")})
            for injury in item["injuries"]:
                if isinstance(injury, dict):
                    rows.append(injury_row(injury, team, long_notes))
        else:
            rows.append(injury_row(item, team_ref(raw.get("team")), long_notes))
    return {"season": season_ref(raw.get("season")), "count": len(rows), "injuries": rows}


def parse_transactions(raw):
    """One page of a league's transactions (signings, trades, waivers)."""
    raw = raw if isinstance(raw, dict) else {}
    rows = []
    for row in raw.get("transactions") or []:
        if isinstance(row, dict):
            rows.append({"date": iso(row.get("date")), "description": plain(row.get("description")),
                         "team": team_ref(row.get("team"))})
    limit = integer(raw.get("pageSize")) or 25
    return {
        "season": season_ref(raw.get("season")),
        "year": integer((raw.get("requestedYear") or {}).get("year")) if isinstance(raw.get("requestedYear"), dict) else None,
        "transactions": rows,
        "pagination": _pages(integer(raw.get("pageIndex")) or 1, limit, integer(raw.get("count")) or 0),
    }


def _rank_row(row):
    row = row if isinstance(row, dict) else {}
    return {
        "rank": integer(row.get("current")) or None,
        "previous_rank": integer(row.get("previous")) or None,
        "trend": stat(row.get("trend")),
        "points": number(row.get("points")),
        "first_place_votes": integer(row.get("firstPlaceVotes")),
        "record": text(row.get("recordSummary")),
        "team": team_ref(row.get("team")),
        "athlete": athlete_ref(row.get("athlete")),
        **rest(row, "current", "previous", "trend", "points", "firstPlaceVotes", "recordSummary", "team", "athlete",
               "date", "lastUpdated"),
    }


def parse_rankings(raw):
    """The polls and rankings of a league (AP Top 25, CFP, ATP / WTA, UFC
    divisions): each with its ranked teams or players."""
    raw = raw if isinstance(raw, dict) else {}
    rankings = []
    for row in raw.get("rankings") or []:
        if not isinstance(row, dict):
            continue
        occurrence = row.get("occurrence") if isinstance(row.get("occurrence"), dict) else {}
        rankings.append({
            "id": _id(row.get("id")),
            "name": text(row.get("name")),
            "short_name": text(row.get("shortName")),
            "type": text(row.get("type")),
            "headline": text(unquote(row["headline"])) if isinstance(row.get("headline"), str) else None,    # MMA sends it %-encoded
            "date": iso(row.get("date")),
            "last_updated": iso(row.get("lastUpdated")) or iso(row.get("update")),
            "gender": text(row.get("gender")),
            "week": integer(occurrence.get("number")) if occurrence.get("type") == "week" else None,
            "week_name": text(occurrence.get("displayValue")),
            "season": season_ref(row.get("season")) if row.get("season") else None,
            "ranks": [_rank_row(r) for r in row.get("ranks") or [] if isinstance(r, dict)],
            "others_receiving_votes": [_rank_row(r) for r in row.get("others") or [] if isinstance(r, dict)],
            "dropped_out": [_rank_row(r) for r in row.get("droppedOut") or [] if isinstance(r, dict)],
        })
    # the site lists a week as {display, week, type}; the preseason poll is week 1 of its own part, so a number can come twice
    weeks = [integer((w.get("week") if w.get("value") is None else w.get("value")) if isinstance(w, dict) else w)
             for w in raw.get("weeks") or []]
    latest_week = raw.get("latestWeek") if isinstance(raw.get("latestWeek"), dict) else {}
    return {
        "season": season_ref(raw.get("requestedSeason") or raw.get("latestSeason")),
        "latest_week": integer(latest_week.get("number")),
        "weeks": list(dict.fromkeys(w for w in weeks if w is not None)),
        "rankings": rankings,
    }


# What the odds list sends of a game: who plays, when, and the lines (no venue, season or broadcasts).
_ODDS_ROW_KEYS = ("id", "name", "short_name", "date", "link", "status", "competitors", "odds")


def parse_league_odds(raw):
    """Today's betting lines of a league: one row per game, with the
    bookmaker's spread, moneyline and total. The site's futures (who wins
    the title) are not part of this endpoint."""
    raw = raw if isinstance(raw, dict) else {}
    provider = raw.get("provider") if isinstance(raw.get("provider"), dict) else {}
    games = []
    for line in raw.get("lines") or []:
        for event in (line or {}).get("events") or [] if isinstance(line, dict) else []:
            if isinstance(event, dict):
                game = parse_event(event)
                games.append({key: game.get(key) for key in _ODDS_ROW_KEYS})
    return {
        "provider": text(provider.get("displayName")) or text(provider.get("name")),
        "count": len(games),
        "games": games,
    }


# ---- one team ----------------------------------------------------------------------------

def _team_record(record):
    rows = []
    for item in (record or {}).get("items") or [] if isinstance(record, dict) else []:
        if isinstance(item, dict):
            rows.append({"type": text(item.get("type")), "name": text(item.get("description")),
                         "summary": text(item.get("summary")), "stats": named_stats(item.get("stats"))})
    return rows


def _team_head(team):
    """The team block of a roster / schedule / statistics answer."""
    ref = team_ref(team)
    if ref is None:
        return None
    return {**ref, "record": text((team or {}).get("recordSummary")), "standing": text((team or {}).get("standingSummary"))}


def parse_team(raw):
    """One team in full."""
    team = (raw or {}).get("team") if isinstance((raw or {}).get("team"), dict) else {}
    franchise = team.get("franchise") if isinstance(team.get("franchise"), dict) else {}
    groups = team.get("groups") if isinstance(team.get("groups"), dict) else {}
    records = _team_record(team.get("record"))
    overall = next((r for r in records if r["type"] == "total"), records[0] if records else None)
    core = team_ref(team) or {}
    return {
        **{k: core.get(k) for k in ("id", "name", "short_name", "abbreviation", "location", "nickname", "slug", "color",
                                    "alternate_color", "logo", "link")},
        "logo_dark": next((image(l) for l in team.get("logos") or [] if isinstance(l, dict) and "dark" in (l.get("rel") or [])), None),
        "is_active": team.get("isActive") if isinstance(team.get("isActive"), bool) else None,
        "record": (overall or {}).get("summary"),
        "standing": text(team.get("standingSummary")),
        "records": records,
        # the team's own group is its division, or (isConference) its conference: then the parent is the league's level above
        "division_id": None if groups.get("isConference") is True else _id(groups.get("id")),
        "conference_id": _id(groups.get("id")) if groups.get("isConference") is True else
                         (_id((groups.get("parent") or {}).get("id")) if isinstance(groups.get("parent"), dict) else None),
        "venue": venue_ref(franchise.get("venue")) or venue_ref(team.get("venue")),
        "next_games": [parse_event(e) for e in team.get("nextEvent") or [] if isinstance(e, dict)],
        **rest(team, "id", "uid", "guid", "slug", "location", "name", "nickname", "abbreviation", "displayName",
               "shortDisplayName", "color", "alternateColor", "logo", "logos", "links", "isActive", "record", "standingSummary",
               "groups", "franchise", "venue", "nextEvent"),
    }


def _salary_rows(contracts, past_seasons=True, this_season=None):
    """A player's salary per season, newest first. `past_seasons` False
    keeps the row of `this_season` (the roster's own season) alone: a
    player whose last contract is of an earlier season then has no row."""
    rows = []
    for contract in contracts or []:
        if isinstance(contract, dict) and contract.get("salary") is not None:
            season = contract.get("season") if isinstance(contract.get("season"), dict) else {}
            rows.append({"season": integer(season.get("year")), "salary": number(contract.get("salary")),
                         **rest(contract, "salary", "season", "birdStatus", "baseYearCompensation", "poisonPillProvision",
                                "incomingTradeValue", "outgoingTradeValue", "minimumSalaryException", "optionType",
                                "salaryRemaining", "yearsRemaining", "tradeKicker", "tradeRestriction", "unsignedForeignPick",
                                "active")})
    rows.sort(key=lambda r: r["season"] or 0, reverse=True)
    if past_seasons:
        return rows
    return [r for r in rows if r["season"] == this_season][:1] if this_season else rows[:1]


def roster_player(athlete, group=None, past_salaries=True, season=None):
    """One player of a roster (`season`: the roster's season year)."""
    athlete = athlete if isinstance(athlete, dict) else {}
    birth = athlete.get("birthPlace") if isinstance(athlete.get("birthPlace"), dict) else {}
    college = athlete.get("college") if isinstance(athlete.get("college"), dict) else {}
    experience = athlete.get("experience")
    contract = athlete.get("contract") if isinstance(athlete.get("contract"), dict) else {}
    contract_season = contract.get("season") if isinstance(contract.get("season"), dict) else {}
    this_season = integer(contract_season.get("year")) or season         # the contract the roster page prints, else the roster's season
    salaries = _salary_rows(athlete.get("contracts"), past_salaries, this_season)
    injuries = [injury_row(x) for x in athlete.get("injuries") or [] if isinstance(x, dict)]
    core = athlete_ref({k: v for k, v in athlete.items() if k in ("id", "displayName", "fullName", "shortName", "firstName",
                                                               "lastName", "jersey", "position", "headshot", "links",
                                                               "flag", "status", "citizenship")}, with_team=False) or {}
    return {
        **core,
        "group": text(group),
        "age": integer(athlete.get("age")),
        "date_of_birth": (iso(athlete.get("dateOfBirth")) or "")[:10] or None,
        "height": text(athlete.get("displayHeight")),
        "height_inches": number(athlete.get("height")),
        "weight": text(athlete.get("displayWeight")),
        "weight_pounds": number(athlete.get("weight")),
        "birth_place": ", ".join(p for p in (text(birth.get("city")), text(birth.get("state")), text(birth.get("country"))) if p) or None,
        "college": text(college.get("name")) or text(college.get("shortName")),
        "experience_years": integer(experience.get("years") if isinstance(experience, dict) else experience),
        "debut_year": integer(athlete.get("debutYear")),
        "salary": salaries[0]["salary"] if salaries else None,
        "salaries": salaries,
        "injuries": [{k: i[k] for k in ("status", "date", "injury_type", "detail", "short_comment")} for i in injuries],
        **rest(athlete, "id", "uid", "guid", "displayName", "fullName", "shortName", "firstName", "lastName", "jersey", "position",
               "headshot", "links", "flag", "status", "citizenship", "age", "dateOfBirth", "displayHeight", "height",
               "displayWeight", "weight", "birthPlace", "college", "experience", "debutYear", "contracts", "contract",
               "injuries", "teams", "alternateIds", "slug"),
    }


def parse_roster(raw, past_salaries=True):
    """A team's roster: every player, with the squad group the site files
    him under where it groups them (NFL offense / defense, MLB pitchers)."""
    raw = raw if isinstance(raw, dict) else {}
    season = season_ref(raw.get("season"))["year"]
    players = []
    for item in raw.get("athletes") or []:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("items"), list):
            players += [roster_player(a, item.get("position"), past_salaries, season) for a in item["items"] if isinstance(a, dict)]
        else:
            players.append(roster_player(item, None, past_salaries, season))
    coaches = []
    for coach in raw.get("coach") or []:
        if isinstance(coach, dict):
            coaches.append({"id": _id(coach.get("id")),
                            "name": " ".join(p for p in (text(coach.get("firstName")), text(coach.get("lastName"))) if p) or None,
                            "experience_years": integer(coach.get("experience"))})
    return {
        "team": _team_head(raw.get("team")),
        "season": season_ref(raw.get("season")),
        "coaches": coaches,
        "count": len(players),
        "players": players,
    }


def parse_schedule(raw):
    """A team's games of a season, played and to come."""
    raw = raw if isinstance(raw, dict) else {}
    games = [parse_event(e) for e in raw.get("events") or [] if isinstance(e, dict)]
    bye = raw.get("byeWeek")
    return {
        "team": _team_head(raw.get("team")),
        "season": season_ref(raw.get("requestedSeason") or raw.get("season")),
        "bye_week": integer(bye),
        "count": len(games),
        "games": games,
    }


def parse_team_statistics(raw):
    """A team's season statistics: {group: {stat: value}}, with the legend
    and, where the site ranks a stat, the team's rank in it."""
    raw = raw if isinstance(raw, dict) else {}
    results = raw.get("results") if isinstance(raw.get("results"), dict) else {}
    block = results.get("stats") if isinstance(results.get("stats"), dict) else {}
    stats, ranks, legend = {}, {}, []
    for category in block.get("categories") or []:
        if not isinstance(category, dict):
            continue
        group = stat_key(category.get("name") or "", category.get("displayName"))
        rows = [r for r in category.get("stats") or [] if isinstance(r, dict)]
        stats[group] = named_stats(rows)
        rank_row = {stat_key(r.get("name") or ""): integer(r.get("rank")) for r in rows if r.get("rank") is not None}
        if rank_row:
            ranks[group] = rank_row
        legend += [{"group": group, **item} for item in stat_legend(rows)]
    opponent = results.get("opponent")
    return {
        "team": _team_head(raw.get("team")),
        "season": season_ref(raw.get("requestedSeason") or raw.get("season")),
        "columns": legend,
        "stats": stats,
        "ranks": ranks or None,
        "opponent_stats": {stat_key(c.get("name") or ""): named_stats(c.get("stats")) for c in opponent
                           if isinstance(c, dict)} if isinstance(opponent, list) else None,
    }


def parse_depth_chart(raw):
    """A team's depth chart: per formation, every position with its
    players in order (starter first)."""
    raw = raw if isinstance(raw, dict) else {}
    charts = []
    for chart in raw.get("depthchart") or []:
        if not isinstance(chart, dict):
            continue
        positions = []
        for key, slot in (chart.get("positions") or {}).items() if isinstance(chart.get("positions"), dict) else []:
            if not isinstance(slot, dict):
                continue
            position = slot.get("position") if isinstance(slot.get("position"), dict) else {}
            parent = position.get("parent") if isinstance(position.get("parent"), dict) else {}
            players = []
            for depth, athlete in enumerate(slot.get("athletes") or [], 1):
                if isinstance(athlete, dict):
                    injuries = [i for i in athlete.get("injuries") or [] if isinstance(i, dict)]
                    players.append({"depth": depth, "id": _id(athlete.get("id")),
                                    "name": text(athlete.get("displayName")), "short_name": text(athlete.get("shortName")),
                                    "link": link_of(athlete.get("links"), "playercard"),
                                    "injury_status": text(injuries[0].get("status")) if injuries else None})
            positions.append({
                "position": text(position.get("abbreviation")) or key.upper(),
                "position_name": (text(position.get("displayName")) or text(position.get("name")) or "").strip() or None,
                "position_group": text(parent.get("displayName")) or text(parent.get("name")),
                "players": players,
            })
        charts.append({"id": _id(chart.get("id")), "name": text(chart.get("name")), "positions": positions})
    return {
        "team": _team_head(raw.get("team")),
        "season": season_ref(raw.get("season")) if raw.get("season") else None,
        "count": len(charts),
        "depth_charts": charts,
    }


# ---- one player --------------------------------------------------------------------------

_ZONES = {"PST": 8, "PDT": 7, "EST": 5, "EDT": 4, "CST": 6, "CDT": 5, "MST": 7, "MDT": 6, "UTC": 0, "GMT": 0}


def _java_date(value):
    """'Fri Dec 04 19:05:46 PST 2026' (how the fantasy note is stamped) ->
    '2026-12-05T03:05:46Z'; an ISO date passes through; None for anything else."""
    if not isinstance(value, str):
        return None
    found = re.fullmatch(r"\w{3} (\w{3}) (\d{1,2}) (\d{2}:\d{2}:\d{2}) ([A-Z]{3}) (\d{4})", value.strip())
    if not found or found.group(4) not in _ZONES:
        return iso(value)
    month, day, clock, zone, year = found.groups()
    try:
        moment = datetime.strptime(f"{year} {month} {int(day):02d} {clock}", "%Y %b %d %H:%M:%S")
    except ValueError:
        return None
    return (moment + timedelta(hours=_ZONES[zone])).strftime("%Y-%m-%dT%H:%M:%SZ")


def _split_table(block):
    """{labels, names, displayNames, splits: [{displayName, stats}]} -> {columns, rows}."""
    if not isinstance(block, dict) or not block.get("names"):
        return None
    names = block["names"]
    return {
        "name": text(block.get("displayName")),
        "columns": columns(names, block.get("labels"), block.get("displayNames"), block.get("descriptions")),
        "rows": [{"name": text(s.get("displayName")), "stats": stat_map(names, s.get("stats") or [])}
                 for s in block.get("splits") or [] if isinstance(s, dict)],
    }


def _game_line(event):
    """A game as a player's log or overview lists it."""
    event = event if isinstance(event, dict) else {}
    return {
        "game_id": _id(event.get("id")),
        "date": iso(event.get("gameDate")),
        "link": link_of(event.get("links"), "summary"),
        "at_vs": text(event.get("atVs")),
        "opponent": team_ref(event.get("opponent")),
        "team": team_ref(event.get("team")),
        "result": text(event.get("gameResult")),
        "score": text(event.get("score")),
        "home_team_id": _id(event.get("homeTeamId")),
        "away_team_id": _id(event.get("awayTeamId")),
        "home_score": stat(event.get("homeTeamScore")),
        "away_score": stat(event.get("awayTeamScore")),
        "league": text(event.get("leagueAbbreviation")) or text(event.get("leagueName")),
        "note": text(event.get("eventNote")),
        **rest(event, "id", "gameDate", "links", "atVs", "opponent", "team", "gameResult", "score", "homeTeamId", "awayTeamId",
               "homeTeamScore", "awayTeamScore", "leagueAbbreviation", "leagueName", "leagueShortName", "eventNote"),
    }


def _recent_games(block):
    """The "recent games" table of a player's overview."""
    if not isinstance(block, dict):
        return []
    events = block.get("events") if isinstance(block.get("events"), dict) else {}
    out = []
    for table in block.get("statistics") or []:
        if not isinstance(table, dict):
            continue
        for row in table.get("events") or []:
            if isinstance(row, dict):
                out.append({**_game_line(events.get(str(row.get("eventId"))) or {"id": row.get("eventId")}),
                            "stats": stat_map(table.get("names") or [], row.get("stats") or [])})
    return out


def parse_player(raw, overview=None, bio=None):
    """One player: the record, and what the overview and bio calls add
    (season and career lines, recent games, awards, team history, the
    latest fantasy note, news)."""
    raw = raw if isinstance(raw, dict) else {}
    athlete = raw.get("athlete") if isinstance(raw.get("athlete"), dict) else {}
    overview = overview if isinstance(overview, dict) else {}
    bio = bio if isinstance(bio, dict) else {}
    summary = athlete.get("statsSummary") if isinstance(athlete.get("statsSummary"), dict) else {}
    shown = ("displayBirthPlace", "displayHeight", "displayWeight", "displayDOB", "displayJersey", "displayExperience",
             "displayDraft", "statsSummary", "age", "debutYear", "type", "team", "college", "collegeTeam", "collegeAthlete")
    core = athlete_ref({k: v for k, v in athlete.items() if k not in shown}, with_team=False) or {}
    college = athlete.get("college") or athlete.get("collegeTeam")
    note = overview.get("rotowire") if isinstance(overview.get("rotowire"), dict) else None
    history = []
    for row in bio.get("teamHistory") or []:
        if isinstance(row, dict):
            history.append({"team": team_ref(row), "seasons": text(row.get("seasons")),
                            "seasons_count": integer(row.get("seasonCount"))})
    awards = bio.get("awards") or overview.get("awards") or []
    return {
        **core,
        "sport": text(athlete.get("type")),
        "date_of_birth": us_date(athlete.get("displayDOB")) or (iso(athlete.get("dateOfBirth")) or "")[:10] or None,
        "age": integer(athlete.get("age")),
        "height": text(athlete.get("displayHeight")),
        "weight": text(athlete.get("displayWeight")),
        "birth_place": text(athlete.get("displayBirthPlace")),
        "experience": text(athlete.get("displayExperience")),
        "draft": text(athlete.get("displayDraft")),
        "debut_year": integer(athlete.get("debutYear")),
        "college": (text(college.get("name")) or text(college.get("displayName"))) if isinstance(college, dict) else None,
        "team": team_ref(athlete.get("team")),
        "league": league_ref(raw.get("league")),
        "season": season_ref(raw.get("season")) if raw.get("season") else None,
        "stats_summary": {"name": text(summary.get("displayName")), "stats": named_stats(summary.get("statistics")),
                          "ranks": {stat_key(s.get("name") or ""): text(s.get("rankDisplayValue"))
                                    for s in summary.get("statistics") or [] if isinstance(s, dict) and s.get("rankDisplayValue")} or None}
                         if summary else None,
        "statistics": _split_table(overview.get("statistics")),
        "next_game": tidy({k: v for k, v in (overview.get("nextGame") or {}).items() if k != "statistics"})
                     if isinstance(overview.get("nextGame"), dict) else None,
        "recent_games": _recent_games(overview.get("gameLog")),
        "fantasy_note": {"headline": plain(note.get("headline")), "story": plain(note.get("story")),
                         "published": _java_date(note.get("published"))} if note else None,
        "fantasy": tidy(overview.get("fantasy")) if overview.get("fantasy") else None,
        "awards": [{"id": _id(a.get("id")), "name": text(a.get("name")), "count": text(a.get("displayCount")),
                    "seasons": [integer(s) if integer(s) is not None else text(s) for s in a.get("seasons") or []]}
                   for a in awards if isinstance(a, dict)],
        "team_history": history,
        "news": [a for a in (article_row(x) for x in overview.get("news") or []) if a],
        "videos": [v for v in (video_row(x) for x in raw.get("videos") or []) if v],
    }


def _filters(rows):
    """The choices the site offers for a player table: {filter name: [values]}."""
    out = {}
    for row in rows or []:
        if isinstance(row, dict) and text(row.get("name")):
            out[stat_key(row["name"])] = {
                "selected": text(str(row.get("value"))) if row.get("value") is not None else None,
                "options": [{"value": text(str(o.get("value"))), "name": text(o.get("displayValue"))}
                            for o in row.get("options") or [] if isinstance(o, dict) and o.get("value") is not None],
            }
    return out


def parse_game_log(raw):
    """A player's games of a season, newest first, each with his line."""
    raw = raw if isinstance(raw, dict) else {}
    names = raw.get("names") or []
    events = raw.get("events") if isinstance(raw.get("events"), dict) else {}
    games, totals = [], []
    for part in raw.get("seasonTypes") or []:
        if not isinstance(part, dict):
            continue
        part_name = text(part.get("displayName"))
        for category in part.get("categories") or []:
            if not isinstance(category, dict):
                continue
            for row in category.get("events") or []:
                if isinstance(row, dict):
                    games.append({**_game_line(events.get(str(row.get("eventId"))) or {"id": row.get("eventId")}),
                                  "season_type": part_name, "split": text(category.get("displayName")),
                                  "stats": stat_map(names, row.get("stats") or [])})
            if category.get("totals"):
                totals.append({"season_type": part_name, "name": text(category.get("displayName")), "type": text(category.get("type")),
                               "stats": stat_map(names, category["totals"])})
        summary = part.get("summary") if isinstance(part.get("summary"), dict) else {}
        for row in summary.get("stats") or []:
            if isinstance(row, dict):
                totals.append({"season_type": part_name, "name": text(row.get("displayName")), "type": text(row.get("type")),
                               "stats": stat_map(names, row.get("stats") or [])})
    seasons = (_filters(raw.get("filters")).get("season") or {})
    return {
        "season": integer(seasons.get("selected")),
        "seasons_available": [integer(o["value"]) for o in seasons.get("options") or [] if integer(o["value"]) is not None],
        "columns": columns(names, raw.get("labels"), raw.get("displayNames")),
        "count": len(games),
        "games": games,
        "totals": totals,
    }


def parse_player_statistics(raw):
    """A player's career statistics: per table (averages, totals ...) one
    row per season and team, plus the career line."""
    raw = raw if isinstance(raw, dict) else {}
    teams = raw.get("teams") if isinstance(raw.get("teams"), dict) else {}
    by_id = {str(t.get("id")): t for t in teams.values() if isinstance(t, dict)}
    tables = []
    for category in raw.get("categories") or []:
        if not isinstance(category, dict):
            continue
        names = category.get("names") or []
        rows = []
        for row in category.get("statistics") or []:
            if not isinstance(row, dict):
                continue
            season = row.get("season") if isinstance(row.get("season"), dict) else {}
            team = teams.get(row.get("teamSlug")) or by_id.get(str(row.get("teamId")))
            rows.append({
                "season": integer(season.get("year")),
                "season_name": text(season.get("displayName")),
                "team": team_ref(team) or team_ref({"id": row.get("teamId"), "slug": row.get("teamSlug")}),
                "position": text(row.get("position")),
                "stats": stat_map(names, row.get("stats") or []),
            })
        tables.append({
            "key": stat_key(category.get("name") or "", category.get("displayName")),
            "name": text(category.get("displayName")),
            "columns": columns(names, category.get("labels"), category.get("displayNames"), category.get("descriptions")),
            "seasons": rows,
            "career": stat_map(names, category["totals"]) if category.get("totals") else None,
        })
    filters = _filters(raw.get("filters"))
    return {
        "season_type": refs.SEASON_TYPE_NAMES.get(integer((filters.get("seasontype") or {}).get("selected"))),
        "count": len(tables),
        "tables": tables,
    }


def parse_splits(raw):
    """A player's season splits: home / away, by month, by result, by
    opponent ..., one line each."""
    raw = raw if isinstance(raw, dict) else {}
    names = raw.get("names") or []
    groups = []
    for category in raw.get("splitCategories") or []:
        if not isinstance(category, dict):
            continue
        groups.append({
            "key": stat_key(category.get("name") or "", category.get("displayName")),
            "name": text(category.get("displayName")),
            "splits": [{"name": text(s.get("displayName")), "abbreviation": text(s.get("abbreviation")),
                        "stats": stat_map(names, s.get("stats") or [])}
                       for s in category.get("splits") or [] if isinstance(s, dict)],
        })
    seasons = (_filters(raw.get("filters")).get("season") or {})
    return {
        "name": text(raw.get("displayName")),
        "season": integer(seasons.get("selected")),
        "seasons_available": [integer(o["value"]) for o in seasons.get("options") or [] if integer(o["value"]) is not None],
        "columns": columns(names, raw.get("labels"), raw.get("displayNames"), raw.get("descriptions")),
        "count": len(groups),
        "groups": groups,
    }


# ---- news and search ---------------------------------------------------------------------

def parse_news(raw):
    """A league's (or a team's) headlines, newest first."""
    raw = raw if isinstance(raw, dict) else {}
    rows = [a for a in (article_row(x) for x in raw.get("articles") or []) if a]
    return {"title": text(raw.get("header")), "count": len(rows), "articles": rows}


def parse_article(raw):
    """One story in full, from the article call ({"content": story}) or
    from the content API ({"headlines": [story]})."""
    raw = raw if isinstance(raw, dict) else {}
    story = raw.get("content") if isinstance(raw.get("content"), dict) else None
    if story is None and isinstance(raw.get("headlines"), list) and raw["headlines"]:
        story = raw["headlines"][0]
    return article_row(story, with_story=True)


_UID_ID = re.compile(r"~[a-z]:(\d+)$")


def _search_row(row, kind):
    row = row if isinstance(row, dict) else {}
    links = row.get("link") if isinstance(row.get("link"), dict) else {}
    pictures = row.get("image") if isinstance(row.get("image"), dict) else {}
    link = refs.absolute_link(links.get("web")) if isinstance(links.get("web"), str) else link_of(links)
    found = _UID_ID.search(row.get("uid") or "") or re.search(r"/(?:id|gameId)/(\d+)", link or "")
    own_id = found.group(1) if found else (_id(row.get("id")) if re.fullmatch(r"\d+", str(row.get("id") or "")) else None)
    return {
        "type": text(row.get("type")) or kind,
        "id": own_id,
        "name": plain(row.get("displayName")) or plain(row.get("title")),
        "description": plain(row.get("description")),
        "subtitle": plain(row.get("subtitle")),
        "league": text(row.get("defaultLeagueSlug")),
        "sport": text(row.get("sport")),
        "date": iso(row.get("date")) or iso(row.get("published")),
        "image": refs.absolute_link(pictures.get("default")) or image(row.get("images")),
        "link": link,
        **rest(row, "id", "uid", "guid", "type", "displayName", "title", "description", "subtitle", "defaultLeagueSlug", "sport",
               "date", "published", "image", "images", "link", "nowId", "isPremium", "premium"),
    }


def parse_search(raw):
    """Site search: the results of every kind the site answered (players,
    teams, leagues, articles, videos), in the site's order."""
    raw = raw if isinstance(raw, dict) else {}
    results, counts = [], []
    for group in raw.get("results") or []:
        if not isinstance(group, dict):
            continue
        kind = text(group.get("type"))
        rows = [_search_row(row, kind) for row in group.get("contents") or [] if isinstance(row, dict)]
        for row in rows:
            row["group"] = kind
        results += rows
    for kind in raw.get("resultTypes") or []:
        if isinstance(kind, dict):
            counts.append({"type": text(kind.get("type")), "name": text(kind.get("displayName")),
                           "total_count": integer(kind.get("totalFound"))})
    return {"count": len(results), "types": counts, "results": results}
