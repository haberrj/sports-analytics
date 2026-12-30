# Verification

Use a development PostgreSQL database and a role with permission to create the temporary test database. Keep tests away from live data. The [local Compose setup](../README.md) includes the development dependencies and binds ports to loopback.

## Development container

```sh
docker compose up -d --build
docker compose exec web python src/manage.py check
docker compose exec web python src/manage.py makemigrations --check --dry-run
docker compose exec -e COVERAGE_FILE=/tmp/coverage web pytest -o cache_dir=/tmp/pytest --cov=src --cov-report=term-missing
```

## Local Python and Bazel

Use Python 3.12. Export the Django secret key and database settings in your shell. Set `POSTGRES_HOST=127.0.0.1` for the local Compose database. Django uses the same credentials for the test database. The test target under Bazel expects PostgreSQL on localhost with the development defaults in [settings](../src/config/settings.py) unless overridden by Bazel test environment flags.

```sh
uv sync --frozen
uv run python src/manage.py check
uv run python src/manage.py makemigrations --check --dry-run
uv run ruff check .
uv run ruff format --check .
uv run pytest --cov=src --cov-report=term-missing
bazel test //src/integration:test_workflows
bazel test //...
```

Coverage excludes migrations and tests. The configured minimum is 80%. The [pull request workflow](../.github/workflows/ci.yml) also runs the Bazel management target, checks migrations and builds all targets. When changing locked dependencies, keep the Python and Bazel requirement locks in sync and regenerate the Gazelle manifest with `bazel run //:gazelle_python_manifest.update`.

## What to verify on a release candidate

- Start from an empty database. Check the three league tabs, empty states, invalid URLs and signed-out redirects.
- Import schedules, generate forecasts and refresh an eligible market. Verify the model, implied probability, signed difference, best price and price history. Withdraw the offer or change the start time and confirm the old price cannot be recorded.
- At phone and desktop widths, sign in, save a mock record, change the odds format and inspect history. Verify a second account cannot see the first account's data. Confirm a final result settles against the original price.
- Inspect [the release checks](operations.md) for image, health and persistence verification. Use [the research procedure](../research/README.md) for historical replays. Historical downloads and live sportsbook API calls are excluded from normal test runs.
