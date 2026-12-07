"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from espn import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # Super Bowl LX in full: score, line scores, venue, attendance, officials, TV, leaders and injuries
    save("games_details.json", run(schemas.GameSchema, api.games_details, game='401772988', league='nfl'))

    # the NBA's Christmas Day 2025: every game with its teams, scores, status, venue and TV
    save("games_list.json", run(schemas.GamesListSchema, api.games_list, league='nba', date='2025-12-25'))

    # Super Bowl LX box score: both teams' stats and every player's stat line
    save("games_boxscore.json", run(schemas.GameSchema, api.games_boxscore, game='401772988', league='nfl'))
