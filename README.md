# 🚀 ESPN Scraper

ESPN Scraper is a **free and open-source** scraper that gets you **unlimited** live scores, stats and news from ESPN for free.

## ✨ What Can I Get?

- 🏈 **Every game of 812 leagues in 17 sports** — live scores, box scores, play-by-play, win probability, lineups, odds, officials & attendance
- 🏀 **22,000+ players with this season's stats** — profiles, career stats, game logs, splits, salaries, injuries & fantasy outlook
- 🕰️ **Scores back to Super Bowl I (1967)** — every season's schedules, standings, stat leaders, polls & rankings
- 📰 **Full ESPN stories, 23,000+ about LeBron alone** — headline, byline, full text & images, plus transactions & injury reports

## 🏈 Example: A Full ESPN Game

```json
{
  "id": "401772988",
  "note": "Super Bowl LX",
  "name": "Seattle Seahawks at New England Patriots",
  "date": "2026-02-08T23:30:00Z",
  "link": "https://www.espn.com/nfl/game/_/gameId/401772988/seahawks-patriots",
  "status": { "state": "final", "detail": "Final", "is_completed": true },
  "venue": { "name": "Levi's Stadium", "city": "Santa Clara", "state": "CA", "country": "USA", "is_grass": true },
  "attendance": 70823,
  "broadcasts": ["NBC", "Peacock"],
  "competitors": [
    { "home_away": "home", "is_winner": false, "score": 13, "record": "14-3",
      "team": { "name": "New England Patriots", "abbreviation": "NE" },
      "line_scores": [{ "period": 1, "value": 0 }, { "period": 2, "value": 0 }, { "period": 3, "value": 0 }, { "period": 4, "value": 13 }] },
    { "home_away": "away", "is_winner": true, "score": 29, "record": "14-3",
      "team": { "name": "Seattle Seahawks", "abbreviation": "SEA" },
      "line_scores": [{ "period": 1, "value": 3 }, { "period": 2, "value": 6 }, { "period": 3, "value": 3 }, { "period": 4, "value": 17 }] }
  ],
  "officials": [{ "name": "Dana McKenzie", "role": "Down Judge" }, { "name": "Greg Steed", "role": "Back Judge" }],
  "team_leaders": [
    { "team": { "name": "Seattle Seahawks", "abbreviation": "SEA" },
      "leaders": [
        { "key": "passing_yards", "leaders": [{ "value": 202, "display_value": "19/38, 202 YDS, 1 TD", "athlete": { "name": "Sam Darnold", "position": "QB" } }] },
        { "key": "rushing_yards", "leaders": [{ "value": 135, "display_value": "27 CAR, 135 YDS", "athlete": { "name": "Kenneth Walker III", "position": "RB" } }] }
      ] }
  ],
  "videos": [{ "headline": "Seattle's AJ Barner scores the first TD of Super Bowl LX", "duration_seconds": 36 }]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free ESPN Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/espn-scraper
cd espn-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

No browser and no proxy needed: ESPN answers your own connection, and every request is plain HTTP.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/games/details?game=401772988&league=nfl"
```

```json
{
  "id": "401772988",
  "league_slug": "nfl",
  "sport": "football",
  "note": "Super Bowl LX",
  "name": "Seattle Seahawks at New England Patriots",
  "short_name": "SEA @ NE",
  "date": "2026-02-08T23:30:00Z",
  "link": "https://www.espn.com/nfl/game/_/gameId/401772988/seahawks-patriots",
  "status": { "state": "final", "detail": "Final", "is_completed": true },
  "venue": { "id": "4738", "name": "Levi's Stadium", "city": "Santa Clara", "state": "CA", "zip_code": "95054" },
  "attendance": 70823,
  "is_neutral_site": true,
  "broadcasts": ["NBC", "Peacock"],
  "competitors": [
    { "home_away": "home", "is_winner": false, "score": 13, "record": "14-3", "team": { "id": "17", "name": "New England Patriots", "abbreviation": "NE" } },
    { "home_away": "away", "is_winner": true, "score": 29, "record": "14-3", "team": { "id": "26", "name": "Seattle Seahawks", "abbreviation": "SEA" } }
  ]
}
```

All 30 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

30 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Game Details | `/games/details` | A whole game in one call: score, venue, officials and leaders |
| Scoreboard | `/games/list` | Every game of a day, week, month or year, back to 1967 |
| Game Box Score / Play-by-Play | `/games/boxscore`, `/games/plays` | Every player's stat line and every play of a game |
| Game Win Probability / Odds | `/games/win-probability`, `/games/odds` | Win chances after every play, plus spreads, moneylines and totals |
| Game Lineups | `/games/lineups` | Formations, starters and subs with each player's match stats |
| Search | `/search` | ESPN IDs for any player, team, league, story or video |
| Player Details | `/players/details` | A full player profile: bio, draft, stats, awards and news |
| Player Career Stats / Game Log / Splits | `/players/statistics`, `/players/game-log`, `/players/splits` | A player's career, game-by-game and split stats |
| Team Details / Roster / Schedule | `/teams/details`, `/teams/roster`, `/teams/schedule` | A team's profile, its players with salaries, and every game |
| Team Statistics / Depth Chart | `/teams/statistics`, `/teams/depth-chart` | A team's season stats and its starters at every position |
| Standings / Stat Leaders | `/leagues/standings`, `/leagues/leaders` | Any league's table and its top players in every category |
| Player Stats Table / Team Stats Table | `/leagues/player-statistics`, `/leagues/team-statistics` | Every player's and team's season stats, sortable, with ranks |
| Injury Report / Transactions | `/leagues/injuries`, `/leagues/transactions` | Who is out, who signed and who was traded |
| League Odds / Rankings | `/leagues/odds`, `/leagues/rankings` | Today's betting lines, plus the AP Top 25, CFP and tennis rankings |
| Teams | `/leagues/teams` | Every team of a league with its colors and logo |
| News / Article Details | `/news/list`, `/news/details` | ESPN's latest stories, and any story in full |
| Seasons / Leagues | `/leagues/seasons`, `/leagues/list` | Every season and every league ESPN covers |

## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/espn-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=espn-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/espn-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=espn-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://espn-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/games/details",
    params={"game": "401772988", "league": "nfl"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about ESPN Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/espn-scraper-github-whatsapp)

[![Ask Us by Email about ESPN Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20ESPN%20Scraper%20API&body=I%20need%20help%20using%20the%20ESPN%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/espn-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/espn-scraper)
