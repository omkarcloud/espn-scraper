"""Cache TTL per /espn/* surface (cache.py, keyed on the validated params).

Sports data has two speeds. A live game moves every few seconds, so
anything that carries a score is kept for seconds while a game is on and
for hours once it is final. Everything else (a roster, a season's list,
the standings) moves with a game day at most.
"""
from datetime import timedelta

# games/list: a slate with a live game is kept for seconds, one whose
# games are all final for an hour (stat corrections), one still to come
# for minutes (odds, times and broadcasts move)
SCOREBOARD_LIVE_CACHE = timedelta(seconds=15)
SCOREBOARD_SCHEDULED_CACHE = timedelta(minutes=5)
SCOREBOARD_FINAL_CACHE = timedelta(hours=1)
# a game summary (details, box score, plays, lineups, win probability and
# odds are six views of one fetch): the same three speeds
GAME_LIVE_CACHE = timedelta(seconds=15)
GAME_SCHEDULED_CACHE = timedelta(minutes=5)
GAME_FINAL_CACHE = timedelta(hours=6)
# leagues/odds and a game's odds page: lines move through the day
ODDS_CACHE = timedelta(minutes=2)
# leagues/list and a league's sport: a league is added a few times a year
# (cricket series: weekly)
LEAGUES_CACHE = timedelta(hours=24)
# leagues/seasons, the position groups and the stat columns of a league
SEASONS_CACHE = timedelta(hours=24)
# leagues/standings, leaders, player-statistics, team-statistics and a
# team's or a player's statistics: recomputed after each game
STANDINGS_CACHE = timedelta(minutes=10)
STATISTICS_CACHE = timedelta(minutes=30)
# leagues/teams and teams/details (the record and next game are in it)
TEAMS_CACHE = timedelta(hours=24)
TEAM_CACHE = timedelta(minutes=30)
# teams/roster and teams/depth-chart: moves with a transaction or an injury
ROSTER_CACHE = timedelta(hours=1)
# teams/schedule: carries the scores of the games played
SCHEDULE_CACHE = timedelta(minutes=10)
# leagues/injuries, leagues/transactions: updated through the day
INJURIES_CACHE = timedelta(minutes=15)
TRANSACTIONS_CACHE = timedelta(minutes=30)
# leagues/rankings: a poll comes out once a week
RANKINGS_CACHE = timedelta(hours=1)
# players/*: the record, game log, career statistics and splits follow
# the player's last game
PLAYER_CACHE = timedelta(minutes=30)
# news/list: headlines turn over within minutes; a story's text is edited
# for a while after it is posted
NEWS_CACHE = timedelta(minutes=5)
ARTICLE_CACHE = timedelta(hours=1)
# search: the index follows the site's own content
SEARCH_CACHE = timedelta(minutes=30)
