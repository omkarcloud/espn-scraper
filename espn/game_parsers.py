"""Games: the scoreboard's events and the blocks of a game summary -> clean
dicts. Pure functions, no network (parsers.py re-exports them).

One event shape serves every sport. A head-to-head game (NBA, NFL, soccer)
has one competition, so its competitors, venue and status sit on the game
itself and `competitions` is empty. An event that is several contests has
them in `competitions` instead: the matches of a tennis tournament (each
with its `round` and `draw`), the fights of an MMA card, the sessions of a
race weekend. A golf tournament is one competition with every player as a
competitor.
"""
import re

from espn import refs
from espn.clean import (article_row, athlete_ref, columns, image, injury_row, integer, iso, league_ref, link_of,
                        named_stats, number, plain, rest, season_ref, stat, stat_key, stat_legend, stat_map,
                        status_ref, team_ref, text, tidy, venue_ref, video_row)

_NO_COORDINATE = 100000000      # the site writes -214748340 for "no position on the court"


# ---- competitors -----------------------------------------------------------------------

def _score(value):
    """A score as a scoreboard ('125'), a schedule ({value, displayValue})
    or a golf leaderboard ('-16', 'E') writes it."""
    if isinstance(value, dict):
        shown = stat(value.get("displayValue"))
        return shown if shown is not None else number(value.get("value"))
    return stat(value)


def _record(records):
    """The overall record out of a competitor's records ('17-5')."""
    if isinstance(records, list):
        for row in records:
            if isinstance(row, dict) and (row.get("type") in ("total", "ytd") or row.get("name") in ("overall", "YTD", "Total")):
                return text(row.get("summary")) or text(row.get("displayValue"))
        first = records[0] if records and isinstance(records[0], dict) else {}
        return text(first.get("summary")) or text(first.get("displayValue"))
    return None


def _line_scores(rows):
    """A competitor's score by period. Golf nests the holes of a round
    under it and MMA each judge's card: those go through as `line_scores`."""
    out = []
    for index, row in enumerate(rows or [], 1):
        if not isinstance(row, dict):
            continue
        shown = stat(row.get("displayValue"))
        # the raw number only when nothing is printed: a printed '-' is a round not played, and its raw number is 0
        if shown is None and not isinstance(row.get("displayValue"), str):
            shown = number(row.get("value"))
        item = {"period": integer(row.get("period")) or index, "value": shown}
        extra = rest(row, "period", "value", "displayValue")
        if "linescores" in extra:              # golf: the holes of a round; MMA: each judge's card
            extra["line_scores"] = extra.pop("linescores")
        item.update(extra)
        out.append(item)
    return out


def _leader_groups(groups):
    """[{name, displayName, leaders: [{displayValue, value, athlete, team}]}] of a team or a game."""
    out = []
    for group in groups or []:
        if not isinstance(group, dict):
            continue
        rows = []
        for row in group.get("leaders") or []:
            if not isinstance(row, dict):
                continue
            rows.append({
                "value": number(row.get("value")),
                "display_value": text(row.get("displayValue")),
                "athlete": athlete_ref(row.get("athlete")),
                "team": team_ref(row.get("team")),
                **rest(row, "value", "displayValue", "athlete", "team", "rel", "uid", "teams"),
            })
        out.append({
            "key": stat_key(group.get("name") or "", group.get("displayName")),
            "name": text(group.get("displayName")),
            "abbreviation": text(group.get("abbreviation")) or text(group.get("shortDisplayName")),
            "leaders": rows,
        })
    return out


_COMPETITOR_KEYS = ("id", "uid", "type", "order", "homeAway", "winner", "team", "athlete", "score", "linescores", "statistics",
                    "leaders", "records", "record", "curatedRank", "roster")


def parse_competitor(competitor):
    """One side of a contest: a team, or a player (tennis, golf, MMA, racing)."""
    competitor = competitor if isinstance(competitor, dict) else {}
    rank = integer((competitor.get("curatedRank") or {}).get("current")) if isinstance(competitor.get("curatedRank"), dict) else None
    records = competitor.get("records") if isinstance(competitor.get("records"), list) else competitor.get("record")
    roster = competitor.get("roster") if isinstance(competitor.get("roster"), dict) else {}
    statistics = competitor.get("statistics") if isinstance(competitor.get("statistics"), list) else []
    athlete = athlete_ref(competitor.get("athlete"))
    if athlete and athlete["id"] is None and competitor.get("type") == "athlete" and competitor.get("id") is not None:
        athlete["id"] = text(str(competitor["id"]))         # a player competitor's id is the player's
    return {
        "id": text(str(competitor["id"])) if competitor.get("id") is not None else None,
        "type": text(competitor.get("type")) or ("athlete" if competitor.get("athlete") else "team" if competitor.get("team") else None),
        "order": integer(competitor.get("order")),
        "home_away": text(competitor.get("homeAway")),
        "is_winner": competitor.get("winner") if isinstance(competitor.get("winner"), bool) else None,
        "score": _score(competitor.get("score")),
        "team": team_ref(competitor.get("team")),
        "athlete": athlete,
        "rank": rank if rank and rank != 99 else None,
        "record": _record(records),
        "records": [{"name": text(r.get("name")) or text(r.get("type")), "type": text(r.get("type")),
                     "summary": text(r.get("summary")) or text(r.get("displayValue"))}
                    for r in (records if isinstance(records, list) else []) if isinstance(r, dict)],
        "line_scores": _line_scores(competitor.get("linescores")),
        "statistics": named_stats(statistics),
        "leaders": _leader_groups(competitor.get("leaders")),
        **({"doubles_team": tidy(roster)} if roster else {}),
        **rest(competitor, *_COMPETITOR_KEYS),
    }


# ---- competitions and events -------------------------------------------------------------

def _broadcasts(rows, single=None):
    """The channels a game is on, as names ('ESPN', 'NBA TV')."""
    names = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        media = row.get("media") if isinstance(row.get("media"), dict) else {}
        for name in [*(row.get("names") or []), media.get("shortName")]:
            if text(name) and text(name) not in names:
                names.append(text(name))
    if not names and text(single):
        names = [part.strip() for part in single.split("/") if part.strip()]
    return names


def _notes(rows):
    return [n for n in (plain(r.get("headline") or r.get("text")) if isinstance(r, dict) else plain(r) for r in rows or []) if n]


def _odds(rows):
    """The betting lines the site prints with a game."""
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        provider = row.get("provider") if isinstance(row.get("provider"), dict) else {}
        out.append({
            "provider": text(provider.get("name")) or text(provider.get("displayName")),
            "details": text(row.get("details")),
            "spread": number(row.get("spread")),
            "over_under": number(row.get("overUnder")),
            "over_odds": number(row.get("overOdds")),
            "under_odds": number(row.get("underOdds")),
            **rest(row, "provider", "details", "spread", "overUnder", "overOdds", "underOdds", "link", "header", "footer"),
        })
    return out


def _competition_extras(competition):
    """What only some sports (or only live games) send with a contest."""
    out = {}
    if competition.get("leaders"):
        out["leaders"] = _leader_groups(competition["leaders"])
    if competition.get("headlines"):
        out["headlines"] = [h for h in (tidy(x) for x in competition["headlines"]) if h]
    if competition.get("series"):
        out["series"] = tidy(competition["series"])
    if competition.get("situation"):
        out["situation"] = tidy(competition["situation"])
    details = [d for d in competition.get("details") or [] if isinstance(d, dict)]
    if details and any("clock" in d or "scoringPlay" in d for d in details):       # soccer: goals and cards
        out["scoring_details"] = [play_row(d) for d in details]
    elif details:                                                                    # MMA: how the fight ended
        out["details"] = [d for d in (tidy(x) for x in details) if d]
    if competition.get("format"):
        out["format"] = tidy(competition["format"])
    if competition.get("groups"):
        out["group"] = tidy(competition["groups"])
    status = competition.get("status") if isinstance(competition.get("status"), dict) else {}
    featured = [_featured_athlete(row) for row in status.get("featuredAthletes") or [] if isinstance(row, dict)]
    if featured:                                                                     # baseball: winning / losing pitcher, save
        out["featured_athletes"] = featured
    channels = [_channel(row) for row in competition.get("geoBroadcasts") or [] if isinstance(row, dict)]
    if any(channel["name"] for channel in channels):
        out["broadcast_details"] = [channel for channel in channels if channel["name"]]
    return out


def _featured_athlete(row):
    """A player a finished game singles out, with the season numbers shown next to the name."""
    team = row.get("team") if isinstance(row.get("team"), dict) else {}
    return {
        "role": text(row.get("displayName")) or text(row.get("name")),
        "role_code": text(row.get("abbreviation")),
        "athlete": athlete_ref(row.get("athlete"), with_team=False),
        "team_id": text(str(team["id"])) if team.get("id") is not None else None,
        "statistics": named_stats(row.get("statistics")),
    }


def _channel(row):
    """One channel a game is on: its name, kind (TV, Streaming), market (National, Home, Away), language and region."""
    part = lambda key: row.get(key) if isinstance(row.get(key), dict) else {}
    return {
        "name": text(part("media").get("shortName")),
        "type": text(part("type").get("shortName")),
        "market": text(part("market").get("type")),
        "language": text(row.get("lang")),
        "region": text(row.get("region")),
    }


_COMPETITION_KEYS = ("id", "uid", "date", "startDate", "endDate", "type", "status", "venue", "competitors", "broadcasts",
                     "broadcast", "geoBroadcasts", "notes", "odds", "attendance", "neutralSite", "format", "round",
                     "highlights", "headlines", "leaders", "series", "situation", "details", "groups", "tournamentId")


def parse_competition(competition):
    """One contest of an event."""
    competition = competition if isinstance(competition, dict) else {}
    kind = competition.get("type") if isinstance(competition.get("type"), dict) else {}
    return {
        "id": text(str(competition["id"])) if competition.get("id") is not None else None,
        "date": iso(competition.get("date")) or iso(competition.get("startDate")),
        "end_date": iso(competition.get("endDate")),
        "type": text(kind.get("text")) or text(kind.get("abbreviation")) or text(kind.get("slug")),
        "round": text((competition.get("round") or {}).get("displayName")) if isinstance(competition.get("round"), dict) else None,
        "status": status_ref(competition.get("status")),
        "venue": venue_ref(competition.get("venue")),
        "attendance": integer(competition.get("attendance")),
        "is_neutral_site": competition.get("neutralSite") if isinstance(competition.get("neutralSite"), bool) else None,
        "competitors": [parse_competitor(c) for c in competition.get("competitors") or [] if isinstance(c, dict)],
        "broadcasts": _broadcasts(competition.get("broadcasts"), competition.get("broadcast")),
        "notes": _notes(competition.get("notes")),
        "odds": _odds(competition.get("odds")),
        **_competition_extras(competition),
        **rest(competition, *_COMPETITION_KEYS),
    }


_EVENT_KEYS = ("id", "uid", "date", "endDate", "name", "shortName", "season", "seasonType", "week", "competitions", "groupings",
               "links", "status", "venue", "venues", "circuit", "weather", "timeValid")


def parse_event(event):
    """One game or event of a scoreboard, a schedule or the event call."""
    event = event if isinstance(event, dict) else {}
    competitions, draws = [], []
    for grouping in event.get("groupings") or []:              # tennis: one grouping per draw (men's singles ...)
        draw = text(((grouping or {}).get("grouping") or {}).get("displayName"))
        for competition in (grouping or {}).get("competitions") or []:
            parsed = parse_competition(competition)
            parsed["draw"] = draw
            competitions.append(parsed)
        if draw:
            draws.append(draw)
    for competition in event.get("competitions") or []:
        parsed = parse_competition(competition)
        parsed["draw"] = None
        competitions.append(parsed)
    single = competitions[0] if len(competitions) == 1 else None
    season = dict(event.get("season")) if isinstance(event.get("season"), dict) else {}
    if isinstance(event.get("seasonType"), dict):
        season["type"] = event["seasonType"]
    week = event.get("week")
    venues = event.get("venues") if isinstance(event.get("venues"), list) else []
    venue = venue_ref(event.get("venue")) or venue_ref(event.get("circuit")) or venue_ref(venues[0] if venues else None)
    status = event.get("status") if isinstance(event.get("status"), dict) else None
    game = {
        "id": text(str(event["id"])) if event.get("id") is not None else None,
        "name": text(event.get("name")),
        "short_name": text(event.get("shortName")),
        "date": iso(event.get("date")),
        "end_date": iso(event.get("endDate")),
        "season": season_ref(season) if season else None,
        "week": integer(week.get("number") if isinstance(week, dict) else week),
        "link": link_of(event.get("links"), "summary", "event"),
        "status": status_ref(status) if status else (single or {}).get("status") or status_ref(None),
        "venue": _richer_venue(venue, (single or {}).get("venue")),
        "weather": tidy(event.get("weather")) if event.get("weather") else None,
    }
    if single:
        game.update({k: v for k, v in single.items() if k not in ("id", "date", "end_date", "status", "venue", "draw")})
        game["competitions"] = []
        game["id"] = game["id"] or single.get("id")            # a league odds row names its game on the competition only
        game["date"] = game["date"] or single["date"]
        game["end_date"] = game["end_date"] or single["end_date"]
        sides = {c["home_away"]: c["team"] for c in single["competitors"] if c["team"] and c["home_away"]}
        if not game["name"] and len(sides) == 2:               # a game summary's header carries no name
            game["name"] = f"{sides['away']['name']} at {sides['home']['name']}"
            if sides["away"]["abbreviation"] and sides["home"]["abbreviation"]:
                game["short_name"] = f"{sides['away']['abbreviation']} @ {sides['home']['abbreviation']}"
    else:
        game.update({"type": None, "round": None, "attendance": None, "is_neutral_site": None, "competitors": [],
                     "broadcasts": [], "notes": [], "odds": []})
        game["competitions"] = competitions
    game["draws"] = draws
    game.update(rest(event, *_EVENT_KEYS))
    return game


def _richer_venue(of_event, of_contest):
    """An event names its venue; its one contest often carries the same
    venue with the id and the address: that one wins."""
    if of_contest and (of_contest.get("id") or of_contest.get("city")) and not ((of_event or {}).get("id") or (of_event or {}).get("city")):
        return of_contest
    return of_event or of_contest


_EVENT_REF = re.compile(r"/events/([\w-]+)")


def _calendar(league):
    """The season calendar a scoreboard's date picker is built from: the
    days with games (`days`), the season's parts with their weeks
    (`sections`: NFL and college football), or the season's events
    (`events`: every golf tournament, race weekend or MMA card, each an
    id games/details takes)."""
    rows = league.get("calendar") if isinstance(league.get("calendar"), list) else []
    days = sorted({iso(row)[:10] for row in rows if isinstance(row, str) and iso(row)})
    sections, events = [], []
    for row in rows:
        if not isinstance(row, dict):
            continue
        ref = _EVENT_REF.search(str((row.get("event") or {}).get("$ref") or "")) if isinstance(row.get("event"), dict) else None
        if row.get("id") is not None or ref:
            events.append({"id": text(str(row["id"])) if row.get("id") is not None else ref.group(1), "name": text(row.get("label")),
                           "start_date": iso(row.get("startDate")), "end_date": iso(row.get("endDate"))})
            continue
        sections.append({
            "label": text(row.get("label")),
            "season_type": refs.SEASON_TYPE_NAMES.get(integer(row.get("value"))),
            "start_date": iso(row.get("startDate")),
            "end_date": iso(row.get("endDate")),
            "weeks": [{"week": integer(entry.get("value")), "label": text(entry.get("label")), "detail": text(entry.get("detail")),
                       "start_date": iso(entry.get("startDate")), "end_date": iso(entry.get("endDate"))}
                      for entry in row.get("entries") or [] if isinstance(entry, dict)],
        })
    if not days and not sections and not events:
        return None
    return {"start_date": iso(league.get("calendarStartDate")), "end_date": iso(league.get("calendarEndDate")),
            "days": days, "sections": sections, "events": events}


def parse_scoreboard(raw):
    """A scoreboard answer -> {league, season, week, teams_on_bye, calendar, games}."""
    raw = raw if isinstance(raw, dict) else {}
    league = (raw.get("leagues") or [{}])[0] if isinstance(raw.get("leagues"), list) else {}
    league = league if isinstance(league, dict) else {}
    season = raw.get("season") if isinstance(raw.get("season"), dict) else (league.get("season") or {})
    week = raw.get("week")
    resting = week.get("teamsOnBye") if isinstance(week, dict) else None
    return {
        "league": league_ref(league),
        "season": season_ref(league.get("season") or season),
        "week": integer(week.get("number") if isinstance(week, dict) else week),
        "teams_on_bye": [team for team in (team_ref(row) for row in resting or []) if team],
        "calendar": _calendar(league),
        "games": [parse_event(event) for event in raw.get("events") or [] if isinstance(event, dict)],
    }


def game_state(game):
    """scheduled / live / final of a parsed game."""
    return ((game or {}).get("status") or {}).get("state")


# ---- plays -----------------------------------------------------------------------------

_PLAY_KEYS = ("id", "sequenceNumber", "sequence", "type", "text", "shortText", "shortDescription", "awayScore", "homeScore",
              "period", "clock", "scoringPlay", "scoreValue", "team", "participants", "wallclock", "coordinate", "modified",
              "priority", "time", "play", "source", "teamParticipants", "addedClock")


def _participants(rows):
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        athlete = row.get("athlete") if isinstance(row.get("athlete"), dict) else {}
        out.append({
            "athlete_id": text(str(athlete["id"])) if athlete.get("id") is not None else None,
            "name": text(athlete.get("displayName")) or text(athlete.get("fullName")),
            "role": text(row.get("type")),
            **rest(row, "athlete", "type"),
        })
    return out


def play_row(play, team_names=None):
    """One play, scoring play, key event or commentary line. A play names
    its team by id alone in most sports: `team_names` ({id: name}, from
    the game's header) fills the name. The keys only some sports send
    (type_code, play_text, period_half, clock_seconds, added_time) follow
    when they carry a value."""
    play = play if isinstance(play, dict) else {}
    inner = play.get("play") if isinstance(play.get("play"), dict) else {}          # a soccer commentary line wraps its play
    source = {**inner, **{k: v for k, v in play.items() if k != "play"}} if inner else play
    kind = source.get("type") if isinstance(source.get("type"), dict) else {}
    period = source.get("period") if isinstance(source.get("period"), dict) else {}
    clock = source.get("clock") if isinstance(source.get("clock"), dict) else (source.get("time") if isinstance(source.get("time"), dict) else {})
    team = source.get("team") if isinstance(source.get("team"), dict) else {}
    coordinate = source.get("coordinate") if isinstance(source.get("coordinate"), dict) else {}
    x, y = number(coordinate.get("x")), number(coordinate.get("y"))
    if x is not None and abs(x) > _NO_COORDINATE:
        x = y = None
    added = source.get("addedClock") if isinstance(source.get("addedClock"), dict) else {}
    team_id = text(str(team["id"])) if team.get("id") is not None else None
    some_sports = {
        "type_code": text(kind.get("type")) or text(kind.get("abbreviation")),
        "play_text": plain(inner.get("text")) if inner else None,
        "period_half": text(period.get("type")),
        "clock_seconds": number(clock.get("value")),
        "added_time": text(added.get("displayValue")),
    }
    return {
        "id": text(str(source["id"])) if source.get("id") is not None else None,
        "sequence": integer(source.get("sequenceNumber") if source.get("sequenceNumber") is not None else source.get("sequence")),
        "type": text(kind.get("text")),
        "text": plain(play.get("text")) or plain(inner.get("text")),
        "short_text": plain(source.get("shortText")) or plain(source.get("shortDescription")),
        "period": integer(period.get("number")),
        "period_name": text(period.get("displayValue")),
        "clock": text(clock.get("displayValue")),
        "home_score": integer(source.get("homeScore")),
        "away_score": integer(source.get("awayScore")),
        "is_scoring_play": source.get("scoringPlay") if isinstance(source.get("scoringPlay"), bool) else None,
        "score_value": integer(source.get("scoreValue")),
        "team_id": team_id,
        "team_name": text(team.get("displayName")) or text(team.get("abbreviation")) or (team_names or {}).get(team_id),
        "participants": _participants(source.get("participants")),
        "x": x,
        "y": y,
        "time": iso(source.get("wallclock")),
        **{key: value for key, value in some_sports.items() if value is not None},
        **rest(source, *_PLAY_KEYS),
    }


def _drive(drive, team_names=None):
    drive = drive if isinstance(drive, dict) else {}
    edge = lambda side: tidy(drive.get(side)) if isinstance(drive.get(side), dict) else None
    return {
        "id": text(str(drive["id"])) if drive.get("id") is not None else None,
        "description": text(drive.get("description")),
        "team": team_ref(drive.get("team")),
        "result": text(drive.get("displayResult")) or text(drive.get("result")),
        "result_code": text(drive.get("shortDisplayResult")) or text(drive.get("result")),
        "is_score": drive.get("isScore") if isinstance(drive.get("isScore"), bool) else None,
        "yards": integer(drive.get("yards")),
        "offensive_plays": integer(drive.get("offensivePlays")),
        "time_elapsed": text((drive.get("timeElapsed") or {}).get("displayValue")) if isinstance(drive.get("timeElapsed"), dict) else None,
        "start": edge("start"),
        "end": edge("end"),
        "plays": [play_row(p, team_names) for p in drive.get("plays") or [] if isinstance(p, dict)],
        **rest(drive, "id", "description", "team", "result", "displayResult", "shortDisplayResult", "isScore", "yards",
               "offensivePlays", "timeElapsed", "start", "end", "plays"),
    }


def parse_plays(raw):
    """The play-by-play of a game summary: `plays` for basketball, hockey
    and baseball; `drives` (each with its plays) for football; `commentary`
    and `key_events` for soccer. A sport's missing lists are empty."""
    raw = raw if isinstance(raw, dict) else {}
    drives = raw.get("drives") if isinstance(raw.get("drives"), dict) else {}
    drive_rows = [*(drives.get("previous") or []), *([drives["current"]] if isinstance(drives.get("current"), dict) else [])]
    names = _header_team_names(raw)
    rows = lambda key: [play_row(p, names) for p in raw.get(key) or [] if isinstance(p, dict)]
    plays = rows("plays")
    return {
        "plays_count": len(plays) or sum(len(d.get("plays") or []) for d in drive_rows if isinstance(d, dict)),
        "plays": plays,
        "drives": [_drive(d, names) for d in drive_rows if isinstance(d, dict)],
        "scoring_plays": rows("scoringPlays"),
        "key_events": rows("keyEvents"),
        "commentary": rows("commentary"),
    }


def _header_team_names(raw):
    """{team id: team name} of the two sides in a game summary's header."""
    header = raw.get("header") if isinstance(raw.get("header"), dict) else {}
    names = {}
    for competition in header.get("competitions") or []:
        for competitor in (competition or {}).get("competitors") or [] if isinstance(competition, dict) else []:
            team = competitor.get("team") if isinstance(competitor, dict) and isinstance(competitor.get("team"), dict) else {}
            if team.get("id") is not None and text(team.get("displayName")):
                names[str(team["id"])] = text(team.get("displayName"))
    return names


# ---- box score -------------------------------------------------------------------------

def _team_statistics(rows):
    """A team's box score statistics. Most sports send a flat list; baseball
    groups it (batting, pitching, fielding): {group: {stat: value}}."""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    if rows and all(isinstance(r.get("stats"), list) for r in rows):
        return {stat_key(r.get("name") or "", r.get("displayName")): named_stats(r["stats"]) for r in rows}
    return named_stats(rows)


def _team_legend(rows):
    rows = [r for r in rows or [] if isinstance(r, dict)]
    if rows and all(isinstance(r.get("stats"), list) for r in rows):
        return [{**item, "group": stat_key(r.get("name") or "", r.get("displayName"))} for r in rows for item in stat_legend(r["stats"])]
    return [{**item, "label": text(r.get("label")) or item["label"], "group": None}
            for r in rows for item in stat_legend([r])]


def _box_athlete(row, keys):
    row = row if isinstance(row, dict) else {}
    flag = lambda name: row.get(name) if isinstance(row.get(name), bool) else None
    return {
        "athlete": athlete_ref(row.get("athlete"), with_team=False),
        "is_starter": flag("starter"),
        "is_active": flag("active"),
        "is_dnp": flag("didNotPlay"),
        "is_ejected": flag("ejected"),
        "reason": text(row.get("reason")) if row.get("didNotPlay") else None,
        "stats": stat_map(keys, row.get("stats") or []),
        **rest(row, "athlete", "starter", "active", "didNotPlay", "ejected", "reason", "stats"),
    }


def _box_group(group):
    group = group if isinstance(group, dict) else {}
    keys = group.get("keys") or group.get("names") or group.get("labels") or []
    return {
        "name": text(group.get("name")) or text(group.get("type")),
        "title": text(group.get("text")) or text(group.get("displayName")),
        "columns": columns(keys, group.get("labels"), group.get("names") if group.get("keys") else None, group.get("descriptions")),
        "athletes": [_box_athlete(a, keys) for a in group.get("athletes") or [] if isinstance(a, dict)],
        "totals": stat_map(keys, group.get("totals") or []) if group.get("totals") else None,
    }


def parse_boxscore(raw):
    """The box score of a game summary: per team its statistics, and its
    players' lines in the groups the sport uses (one for basketball;
    passing, rushing, receiving ... for football; batting and pitching for
    baseball; forwards, defenses and goalies for hockey)."""
    box = raw.get("boxscore") if isinstance(raw, dict) and isinstance(raw.get("boxscore"), dict) else {}
    players = {}
    for side in box.get("players") or []:
        team = side.get("team") if isinstance(side, dict) and isinstance(side.get("team"), dict) else {}
        players[str(team.get("id"))] = [_box_group(g) for g in side.get("statistics") or [] if isinstance(g, dict)]
    teams = []
    for side in box.get("teams") or []:
        if not isinstance(side, dict):
            continue
        team = side.get("team") if isinstance(side.get("team"), dict) else {}
        details = side.get("details") if isinstance(side.get("details"), list) else []
        teams.append({
            "team": team_ref(team),
            "home_away": text(side.get("homeAway")),
            "statistics": _team_statistics(side.get("statistics")),
            "statistics_legend": _team_legend(side.get("statistics")),
            "notes": _team_statistics(details) if details else None,
            "player_groups": players.pop(str(team.get("id")), []),
        })
    for side in box.get("players") or []:                       # a team with player lines only
        team = side.get("team") if isinstance(side, dict) and isinstance(side.get("team"), dict) else {}
        if str(team.get("id")) in players:
            teams.append({"team": team_ref(team), "home_away": None, "statistics": {}, "statistics_legend": [],
                          "notes": None, "player_groups": players.pop(str(team.get("id")))})
    return {"teams": teams}


# ---- lineups ---------------------------------------------------------------------------

def _lineup_player(row):
    row = row if isinstance(row, dict) else {}
    flag = lambda name: row.get(name) if isinstance(row.get(name), bool) else None
    stats = row.get("stats") if isinstance(row.get("stats"), list) else []
    athlete = athlete_ref(row.get("athlete"), with_team=False)
    return {
        "athlete": athlete,
        "jersey_number": text(row.get("jersey")) or (athlete or {}).get("jersey_number"),
        "position": (text(row["position"].get("abbreviation")) or text(row["position"].get("displayName")))
                    if isinstance(row.get("position"), dict) else None,
        "position_name": text(row["position"].get("displayName")) if isinstance(row.get("position"), dict) else None,
        "is_starter": flag("starter"),
        "is_active": flag("active"),
        "was_subbed_in": flag("subbedIn"),
        "was_subbed_out": flag("subbedOut"),
        "formation_place": integer(row.get("formationPlace")),
        "bat_order": integer(row.get("batOrder")),
        "stats": named_stats(stats),
        **rest(row, "athlete", "jersey", "position", "starter", "active", "subbedIn", "subbedOut", "formationPlace",
               "batOrder", "stats", "media"),
    }


def parse_lineups(raw):
    """The lineups of a game summary (soccer and baseball send them): per
    team its formation and every player of the match-day squad."""
    out = []
    for side in (raw.get("rosters") if isinstance(raw, dict) else None) or []:
        if not isinstance(side, dict):
            continue
        out.append({
            "team": team_ref(side.get("team")),
            "home_away": text(side.get("homeAway")),
            "is_winner": side.get("winner") if isinstance(side.get("winner"), bool) else None,
            "formation": text(side.get("formation")) if not isinstance(side.get("formation"), dict) else text(side["formation"].get("name")),
            "uniform": tidy(side.get("uniform")) if side.get("uniform") else None,
            "players": [_lineup_player(p) for p in side.get("roster") or [] if isinstance(p, dict)],
        })
    legend = []
    for side in (raw.get("rosters") if isinstance(raw, dict) else None) or []:
        for player in (side or {}).get("roster") or []:
            if isinstance(player, dict) and player.get("stats"):
                legend = stat_legend(player["stats"])
                break
        if legend:
            break
    return {"teams": out, "stats_legend": legend}


# ---- win probability -------------------------------------------------------------------

def parse_win_probability(raw):
    """The win probability after each play, joined to the play it follows."""
    raw = raw if isinstance(raw, dict) else {}
    plays = {}
    for play in raw.get("plays") or []:
        if isinstance(play, dict) and play.get("id") is not None:
            plays[str(play["id"])] = play
    drives = raw.get("drives") if isinstance(raw.get("drives"), dict) else {}
    for drive in [*(drives.get("previous") or []), drives.get("current")]:      # a live game's drive in progress, as parse_plays
        for play in (drive.get("plays") if isinstance(drive, dict) else None) or []:
            if isinstance(play, dict) and play.get("id") is not None:
                plays[str(play["id"])] = play
    rows = []
    for row in raw.get("winprobability") or []:
        if not isinstance(row, dict):
            continue
        home, tie = number(row.get("homeWinPercentage")), number(row.get("tiePercentage"))
        play = plays.get(str(row.get("playId"))) or {}
        period = play.get("period") if isinstance(play.get("period"), dict) else {}
        clock = play.get("clock") if isinstance(play.get("clock"), dict) else {}
        rows.append({
            "play_id": text(str(row["playId"])) if row.get("playId") is not None else None,
            "home_win_percentage": round(home * 100, 1) if home is not None else None,
            "away_win_percentage": round((1 - home - (tie or 0)) * 100, 1) if home is not None else None,
            "tie_percentage": round(tie * 100, 1) if tie is not None else None,
            "period": integer(period.get("number")),
            "clock": text(clock.get("displayValue")),
            "home_score": integer(play.get("homeScore")),
            "away_score": integer(play.get("awayScore")),
            "play_text": plain(play.get("text")),
            **rest(row, "playId", "homeWinPercentage", "tiePercentage"),
        })
    return {"points_count": len(rows), "win_probability": rows}


# ---- odds ------------------------------------------------------------------------------

def _line(row):
    """One bookmaker's line of a game (the summary's pickcenter / odds rows)."""
    row = row if isinstance(row, dict) else {}
    provider = row.get("provider") if isinstance(row.get("provider"), dict) else {}
    link = row.get("link") if isinstance(row.get("link"), dict) else {}
    side = lambda name: rest(row.get(name), "team", "teamId") or None if isinstance(row.get(name), dict) else None
    market = lambda name: rest(row.get(name), "displayName", "shortDisplayName") or None if isinstance(row.get(name), dict) else None
    return {
        "provider": text(provider.get("name")) or text(provider.get("displayName")),
        "provider_id": text(str(provider["id"])) if provider.get("id") is not None else None,
        "details": text(row.get("details")),
        "spread": number(row.get("spread")),
        "over_under": number(row.get("overUnder")),
        "over_odds": number(row.get("overOdds")),
        "under_odds": number(row.get("underOdds")),
        "home_team_odds": side("homeTeamOdds"),
        "away_team_odds": side("awayTeamOdds"),
        "draw_odds": side("drawOdds"),
        "moneyline": market("moneyline"),
        "point_spread": market("pointSpread"),
        "total": market("total"),
        "link": refs.absolute_link(link.get("href")),
        **rest(row, "provider", "details", "spread", "overUnder", "overOdds", "underOdds", "homeTeamOdds", "awayTeamOdds",
               "drawOdds", "moneyline", "pointSpread", "total", "link", "header", "footer"),
    }


def _predictor(block):
    if not isinstance(block, dict) or not (block.get("homeTeam") or block.get("awayTeam")):
        return None
    side = lambda name: {"team_id": text(str(block[name].get("id"))) if block[name].get("id") is not None else None,
                         "win_percentage": number(block[name].get("gameProjection")),
                         "loss_percentage": number(block[name].get("teamChanceLoss")),
                         **rest(block[name], "id", "gameProjection", "teamChanceLoss")} if isinstance(block.get(name), dict) else None
    return {"name": text(block.get("header")), "home": side("homeTeam"), "away": side("awayTeam")}


def parse_summary_odds(raw):
    """The odds a game summary carries: every bookmaker's line (spread,
    moneyline and total, each at open and at close), each team's record
    against the spread and, before the game, ESPN's own win prediction."""
    raw = raw if isinstance(raw, dict) else {}
    lines = [row for row in [*(raw.get("pickcenter") or []), *(raw.get("odds") or [])] if isinstance(row, dict)]
    seen, unique = set(), []
    for line in (_line(row) for row in lines):
        key = (line["provider_id"], line["details"], line["spread"], line["over_under"])
        if key not in seen:
            seen.add(key)
            unique.append(line)
    spread_records = []
    for side in raw.get("againstTheSpread") or []:
        if isinstance(side, dict):
            spread_records.append({"team": team_ref(side.get("team")),
                                   "records": [r for r in (tidy(x) for x in side.get("records") or []) if r]})
    return {
        "lines": unique,
        "against_the_spread": spread_records,
        "predictor": _predictor(raw.get("predictor")),
    }


def _six_pack_market(block):
    """{home: {close: {line, odds}, open}, away, ...} of the odds page."""
    return rest(block, "displayName", "shortDisplayName") or None if isinstance(block, dict) else None


def parse_odds_page(raw):
    """The odds page of a game (pro leagues): the bookmaker's six numbers
    (spread, moneyline, total for each side, at open and at close)."""
    raw = raw if isinstance(raw, dict) else {}
    lines = []
    odds = raw.get("odds") if isinstance(raw.get("odds"), dict) else {}
    six = odds.get("sixPack") if isinstance(odds.get("sixPack"), dict) else {}
    provider = odds.get("provider") if isinstance(odds.get("provider"), dict) else {}
    for row in six.get("odds") or []:
        if not isinstance(row, dict):
            continue
        link = row.get("link") if isinstance(row.get("link"), dict) else {}
        lines.append({
            "provider": text(provider.get("name")) or text(provider.get("displayName")),
            "name": text(row.get("displayName")),
            "type": text(row.get("type")),
            "moneyline": _six_pack_market(row.get("moneyline")),
            "point_spread": _six_pack_market(row.get("pointSpread")),
            "total": _six_pack_market(row.get("total")),
            "link": refs.absolute_link(link.get("href")),
            **rest(row, "displayName", "type", "moneyline", "pointSpread", "total", "link"),
        })
    return {"page_lines": lines, "predictor": _predictor(raw.get("predictor")), "recent_games": _recent_games(raw.get("recentSchedule"))}


def _recent_games(blocks):
    """The odds page's "recent games" of each side: the score, and how the
    game ended against the spread and the total."""
    teams = []
    for block in blocks or []:
        games = []
        for event in (block or {}).get("events") or [] if isinstance(block, dict) else []:
            if not isinstance(event, dict):
                continue
            part = lambda key: event.get(key) if isinstance(event.get(key), dict) else {}
            games.append({
                "date": iso(event.get("date")),
                "home_away": text(event.get("homeAway")),
                "result": text(part("game").get("outcome")),
                "score": text(part("game").get("value")),
                "link": link_of(part("game").get("links"), "now", "summary"),
                "spread": number(part("spread").get("value")),
                "spread_result": text(part("spread").get("outcome")),
                "total": number(part("total").get("value")),
                "total_result": text(part("total").get("outcome")),
            })
        if games:
            # the block names its own side; an event's `team` is the opponent of that game
            team = block["team"].get("id") if isinstance(block.get("team"), dict) else None
            teams.append({"team_id": text(str(team)) if team is not None else None, "games": games})
    return teams


# ---- game details ----------------------------------------------------------------------

def _officials(rows):
    out = []
    for row in rows or []:
        if isinstance(row, dict):
            position = row.get("position") if isinstance(row.get("position"), dict) else {}
            out.append({"name": text(row.get("displayName")) or text(row.get("fullName")),
                        "role": text(position.get("displayName")) or text(position.get("name")),
                        "order": integer(row.get("order"))})
    return out


def _team_blocks(rows, key, build):
    """[{team, <key>: [...]}] of a summary block that is split by team."""
    out = []
    for side in rows or []:
        if isinstance(side, dict):
            out.append({"team": team_ref(side.get("team")), key: [build(x) for x in side.get(key) or [] if isinstance(x, dict)],
                        **rest(side, "team", key, "displayOrder")})
    return out


def _summary_standings(block):
    """The standings table a game page prints beside the game."""
    groups = []
    for group in (block or {}).get("groups") or [] if isinstance(block, dict) else []:
        if not isinstance(group, dict):
            continue
        entries = []
        for entry in ((group.get("standings") or {}).get("entries") or []):
            if isinstance(entry, dict):
                entries.append({
                    "team_id": text(str(entry["id"])) if entry.get("id") is not None else None,
                    "team": text(entry.get("team")) if isinstance(entry.get("team"), str) else (team_ref(entry.get("team")) or {}).get("name"),
                    "link": refs.absolute_link(entry.get("link")),
                    "logo": image(entry.get("logo")),
                    "stats": named_stats(entry.get("stats")),
                })
        groups.append({"name": text(group.get("header")) or text(group.get("name")), "entries": entries,
                       **rest(group, "header", "name", "standings", "href")})
    return groups


def parse_game_details(raw, long_notes=True):
    """A game summary without its long lists (box score, plays, lineups,
    win probability and odds have endpoints of their own)."""
    raw = raw if isinstance(raw, dict) else {}
    header = raw.get("header") if isinstance(raw.get("header"), dict) else {}
    competitions = header.get("competitions") if isinstance(header.get("competitions"), list) else []
    event = {**header, "links": header.get("links") or header.get("linksv4"), "competitions": competitions[:1]}
    game = parse_event(event)
    info = raw.get("gameInfo") if isinstance(raw.get("gameInfo"), dict) else {}
    info_venue = venue_ref(info.get("venue"))
    for key in ("league", "linksv4", "game_note", "alt_game_note"):
        game.pop(key, None)
    recap = raw.get("article") if isinstance(raw.get("article"), dict) else None
    news = raw.get("news") if isinstance(raw.get("news"), dict) else {}
    return {
        "id": game.pop("id"),
        "league": league_ref(header.get("league")),
        "note": text(header.get("gameNote")) or text((competitions[0] if competitions else {}).get("altGameNote")),
        **game,
        "venue": info_venue or game.get("venue"),
        "attendance": integer(info.get("attendance")) or game.get("attendance"),
        "duration": text(info.get("gameDuration")),
        "weather": tidy(info.get("weather")) if info.get("weather") else game.get("weather"),
        "officials": _officials(info.get("officials")),
        "format": tidy(raw.get("format")) if raw.get("format") else game.get("format"),
        "team_leaders": _team_blocks(raw.get("leaders"), "leaders",
                                     lambda group: _leader_groups([group])[0]),
        "season_series": [s for s in (tidy(x) for x in raw.get("seasonseries") or []) if s],
        "last_five_games": [{"team": team_ref(side.get("team")), "games": [g for g in (tidy(x) for x in side.get("events") or []) if g]}
                            for side in raw.get("lastFiveGames") or [] if isinstance(side, dict)],
        "injuries": [{"team": team_ref(side.get("team")),
                      "injuries": [injury_row(x, team_ref(side.get("team")), long_notes) for x in side.get("injuries") or []
                                   if isinstance(x, dict)]}
                     for side in raw.get("injuries") or [] if isinstance(side, dict)],
        "standings": _summary_standings(raw.get("standings")),
        "recap": article_row(recap, with_story=True) if recap else None,
        "news": [a for a in (article_row(x) for x in news.get("articles") or []) if a],
        "videos": [v for v in (video_row(x) for x in raw.get("videos") or []) if v],
        "has_boxscore": bool((raw.get("boxscore") or {}).get("players") or (raw.get("boxscore") or {}).get("teams")),
        "has_plays": bool(raw.get("plays") or raw.get("drives") or raw.get("commentary") or raw.get("keyEvents")
                          or raw.get("scoringPlays")),          # every list games/plays answers
        "has_lineups": bool(raw.get("rosters")),
        "has_win_probability": bool(raw.get("winprobability")),
        "has_odds": bool(raw.get("pickcenter") or raw.get("odds")),
    }


def parse_summary(raw, long_notes=True):
    """One game summary -> the six answers the /espn/games/* endpoints
    slice (api.py caches this once per game)."""
    return {
        "details": parse_game_details(raw, long_notes),
        "boxscore": parse_boxscore(raw),
        "plays": parse_plays(raw),
        "lineups": parse_lineups(raw),
        "win_probability": parse_win_probability(raw),
        "odds": parse_summary_odds(raw),
    }
