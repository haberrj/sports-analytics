# Sports Analytics

Explore NFL, MLB and NHL games, team form, head-to-head results, playoff scenarios and historical forecasts. Follow teams, view authorized reports and review model calibration. Prices are hidden initially. The private ledger defaults to mock records. No wagers are placed.

Avoid gambling. It can cause addiction and financial loss. Never chase losses or borrow to gamble. Estimates are uncertain. See the [new tickets and review gates](docs/platform-tickets.md).

## Run locally

Use Docker Compose with a fresh project. Existing installations must follow the [offline upgrade guide](docs/operations.md) before starting the new services. Keep the environment file private.

```sh
python scripts/local_env.py
docker compose up -d --build
docker compose exec web python src/manage.py createsuperuser --database=accounts
```

Open [the dashboard](http://localhost:8001/) and create regular accounts under [Users](http://localhost:8001/admin/auth/user/). Keep staff privileges off for ordinary users. Public game and performance pages require no account. Bets and preferences require sign-in.

## Data and models

The worker imports prior seasons, refreshes current schedules hourly and runs forecasts automatically for eligible games. See the [worker and feature guide](docs/platform.md) for credentials, sources, quotas, licensed marks, optional AI and alerts. The following commands are for manual troubleshooting. The year denotes the season's starting year. Use the same command for an ongoing season to refresh results and schedules. Use `--force` when refreshing NFL data.

```sh
docker compose exec web python src/manage.py ingest_nfl --season 2023 --force
docker compose exec web python src/manage.py ingest_schedule MLB 2023
docker compose exec web python src/manage.py ingest_schedule NHL 2023
docker compose exec web python src/manage.py forecast backtest NFL --start 2023-07-01 --end 2024-07-01
docker compose exec web python src/manage.py forecast live NFL --days 7
docker compose exec web python src/manage.py forecast live MLB --days 3
docker compose exec web python src/manage.py forecast live NHL --days 3
```

`ingest_schedule --file` accepts a saved JSON response with MLB `teams` and `dates` arrays or a combined NHL `games` array. The NHL importer combines club schedules by game ID. Times without offsets fail validation. Undated games remain stored and ineligible for training.

`forecast backtest` saves per-game predictions, observed outcomes, per-period metrics, configuration and an overall report. It never switches the live model. `forecast live` appends a snapshot per eligible game and reports skipped game IDs. Refresh near the game date. If the slate is empty, check schedule freshness and training coverage before troubleshooting the model.

Configure BOOKMAKERS, ODDSPAPI_TOKEN and ODDS_DAILY_LIMIT for approved feeds. Tournament IDs are discovered automatically unless overridden. For a manual MLB import with a known provider ID and available provider quota, run the following.

```sh
docker compose exec worker python src/manage.py ingest_odds --sport MLB --tournament-id "$TOURNAMENT_ID" --bookmaker bwin.de --sportsbook bwin --country DE
```

The [OddsPapi sport catalogue](https://oddspapi.io/docs/coverage/sports) maps MLB, NFL and NHL to 13, 14 and 15. Use `--sport-id` for an explicit override. Check unmatched participants against league membership, orientation and the 30-minute start tolerance. Ambiguous matches are skipped. The website reads saved prices and requires no provider calls during page rendering.

## Verification and release

- [Research, temporal audit and frozen results](research/README.md)
- [Production deployment, rollback and health checks](docs/operations.md)
- [New website and server tickets](docs/platform-tickets.md)
- [Privacy, security and launch review](docs/launch.md)
- [Earlier issue coverage](docs/ticket-coverage.md)

With database settings and `DJANGO_SECRET_KEY` exported, run `uv sync --frozen`, `uv run pytest --cov=src`, `uv run ruff check .`, `uv run ruff format --check .` and `bazel test //...`. The required pull request test job includes `//src/integration:test_workflows`. See [testing](docs/testing.md) for local and container checks.
