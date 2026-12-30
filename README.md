# Sports Analytics

Browse NFL, MLB and NHL games, compare pregame estimates with two-way moneylines and keep a private mock or real bet ledger. The site does not place wagers. It works with an empty database.

## Run locally

Use Python 3.12 and uv, or Docker Compose. Create a local `.env` from the [deployment guide](docs/operations.md). The default Compose override binds only to loopback and runs Django in development mode.

```sh
docker compose up -d --build
docker compose exec web python src/manage.py migrate
docker compose exec web python src/manage.py createsuperuser
```

Open [the dashboard](http://localhost:8001/) and create regular accounts under [Users](http://localhost:8001/admin/auth/user/). Keep staff privileges off for ordinary users. Public game and performance pages require no account. Bets and preferences require sign-in.

## Data and models

Run each command with the web container's environment. Load multiple prior seasons before generating estimates. The year denotes the season's starting year. Use the same command for an ongoing season to refresh results and schedules. Use `--force` when refreshing NFL data.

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

For each licensed feed, configure `ODDSPAPI_TOKEN`, pick the tournament ID in OddsPapi and repeat for each bookmaker. Example for MLB with a provider tournament ID in your shell.

```sh
docker compose exec web python src/manage.py ingest_odds --sport MLB --tournament-id "$TOURNAMENT_ID" --bookmaker bwin.de --sportsbook bwin --country DE
```

The [OddsPapi sport catalogue](https://oddspapi.io/docs/coverage/sports) maps MLB, NFL and NHL to 13, 14 and 15. Use `--sport-id` for an explicit override. Check unmatched participants against league membership, orientation and the 30-minute start tolerance. Ambiguous matches are skipped. The website reads saved prices and requires no provider calls during page rendering.

## Verification and release

- [Research, temporal audit and frozen results](research/README.md)
- [Production deployment, rollback and health checks](docs/operations.md)
- [Issue coverage and remaining external checks](docs/ticket-coverage.md)

With database settings and `DJANGO_SECRET_KEY` exported, run `uv sync --frozen`, `uv run pytest --cov=src`, `uv run ruff check .`, `uv run ruff format --check .` and `bazel test //...`. The required pull request test job includes `//src/integration:test_workflows`. See [testing](docs/testing.md) for local and container checks.
