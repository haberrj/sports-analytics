# Verification

Use a development PostgreSQL database and a role with permission to create the temporary test database. Keep tests away from live data. The [local Compose setup](../README.md) includes the development dependencies and binds ports to loopback.

## Development container

Run `docker compose exec web python src/manage.py check` and `docker compose exec web python src/manage.py check_partition`. Compose gives its runtime roles no database creation privileges. Use a disposable PostgreSQL database and test role for the full single-database pytest suite. Unset ACCOUNT_DB_HOST for that suite. The separate release probe exercises the split configuration.

## Browser, staging and security

The existing pull request job invokes [quality.sh](../scripts/quality.sh). It runs coverage, high-severity static analysis, a browser and accessibility gate, an isolated Compose release probe and filesystem and image scanning. It saves review screenshots and a CycloneDX inventory. Inspect all failures. Never pass production data or secrets to these tasks.

Run the browser gate alone with the following commands on a development machine. It seeds a temporary SQLite database, serves a loopback site, performs a 40-request smoke test with four clients and runs the same user flow at phone and desktop widths. The synthetic timing is a regression check, not a production capacity estimate.

```sh
uv run --frozen --with playwright==1.56.0 playwright install chromium
npm install --prefix /tmp/sports-check --ignore-scripts --no-audit --no-fund axe-core@4.10.3
AXE_PATH=/tmp/sports-check/node_modules/axe-core/axe.min.js uv run --frozen --with playwright==1.56.0 python scripts/browser_gate.py
```

The automated gate checks skip navigation, theme selection, accessible names and headings, risk notices, form submissions, layout overflow, and axe WCAG A/AA rules on key pages. For sign-off, test with real assistive technology, zoom, touch, long translated content, reduced motion and keyboard-only use. Compare screenshots after deliberate changes to colors or layout.

## Local Python and Bazel

Use Python 3.12. Export the Django secret key and database settings in your shell. Point POSTGRES_HOST at an isolated test server. Django uses the same role for temporary test databases. The test target under Bazel expects PostgreSQL on localhost with the development defaults in [settings](../src/config/settings.py) unless overridden by Bazel test environment flags.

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
