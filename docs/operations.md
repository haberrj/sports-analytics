# Website V1 operations

The default branch is develop. The existing release workflow builds and deploys a Docker image on pushes to master. A feature-branch push does not release anything. These commands are for an approved deployment on the existing tunnel host.

## Configuration

Keep a private `.env` beside Compose. Restrict its file permissions. Preserve the existing PostgreSQL credentials, volume and Compose project name when upgrading. For a fresh install, generate independent strong secrets and a Django key with at least 50 characters. Replace the placeholders below. For local development include localhost and 127.0.0.1 in the host list.

```dotenv
DJANGO_SECRET_KEY=<random-secret>
ALLOWED_HOSTS=sports.example.org
POSTGRES_DB=nfl_analysis
POSTGRES_USER=nfl
POSTGRES_PASSWORD=<database-password>
CLOUDFLARE_TUNNEL_TOKEN=<tunnel-secret>
ODDSPAPI_TOKEN=<provider-secret>
ODDS_FRESH_MINUTES=60
NFL_MODEL=forest
MLB_MODEL=logistic
NHL_MODEL=logistic
```

Use the existing Cloudflare public hostname, route it to `http://web:8000`, preserve the Host header and terminate HTTPS at the trusted tunnel. Disable edge caching for authenticated pages. The application trusts the forwarded protocol on this private network. Do not expose the origin or database. Keep cloudflared and the origin on a trusted network. The production file publishes no host ports, uses a named database volume and starts the tunnel only after web is healthy. The local override publishes loopback ports and enables debug. Always specify the single production file on the server.

The image collects static assets at build time, then runs Gunicorn as an unprivileged user. WhiteNoise serves local assets. A pinned Bootstrap stylesheet uses a CDN with an integrity check. Production forces DEBUG off, redirects HTTP except for health checks, enables secure cookies and sets one-hour HSTS. Django's deploy check warns about HSTS preload and subdomain coverage. Leave those options disabled unless the domain owner confirms their scope.

## Test an isolated release

Run `python scripts/check_release.py --config-only` from the repository root with Compose v2 installed. This validates the production services without starting containers. Run `python scripts/check_release.py` on a local Docker host to also build the image, start a temporary database, migrate it and test the app before and after a web restart and a recreation of both services. The probe checks the health response, homepage, login form, stylesheet, HTTPS handling and persistence of a temporary account.

The [script](../scripts/check_release.py) uses a random Compose project, private network, generated credentials and a separate named volume. It disables the tunnel, ignores the deployment environment file and removes its own containers and volume on exit. The locally built image remains available. Check the real public route separately after release.

## Release and verify

Check the remote deployment secrets and the branch's database backup before releasing. Pin WEB_IMAGE to the release commit. Keep a database backup outside the repository. The master workflow already pulls the image and runs migrations before bringing up services. To perform the same operation manually on the matching checkout, use the following commands.

```sh
export WEB_IMAGE=haberrj/sports-analytics:"$RELEASE_SHA"
dc() { docker compose -f docker-compose.yml --profile production "$@"; }
dc config --quiet
dc pull web
dc up -d --wait db
dc exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "$BACKUP_PATH"
dc run --rm --no-deps web python src/manage.py check --deploy
dc run --rm --no-deps web python src/manage.py migrate --noinput
dc up -d --no-build --wait
dc ps
curl --fail --silent --show-error "https://$PUBLIC_HOST/health/"
```

Check the hostname serves the dashboard, stylesheet, login, and a saved user preference. Record a disposable mock entry on staging and check its ID after `dc restart web` and a subsequent `dc up -d --force-recreate --wait web`. Verify that no database port is published. Confirm the application reconnects after a planned database restart in staging. Avoid deleting the volume. Revert to the prior image and matching checkout if the release fails. Check schema compatibility before rolling back and rehearse a restore on an isolated database first.

## Operating the data feeds

Use the commands in the repository README via `dc exec -T web python src/manage.py ...`. Run schedule ingestion before forecasts, refresh the current season after final scores and run odds imports within the permitted API quota. Schedule these commands on the host if unattended refresh is desired. They are separate from web startup. Avoid overlapping imports for one league. Re-run after schedule changes. The model requires prior observations for both teams and both target classes. Backtests retrain frequently and should run outside peak hours.

- A healthy `/health/` returns 200 after a database query. HTTP 503 indicates the database query failed. Monitor this route from outside the tunnel as well. A healthy response does not imply fresh odds or forecasts.
- Use `dc logs --tail 100 web db cloudflared` for failures. Check credentials, host routing, pending migrations, volume ownership and forwarded HTTPS headers. Do not share secrets or signed provider URLs in logs.
- A confirmed price expires after `ODDS_FRESH_MINUTES`. Rescheduling, suspension or withdrawal from a successful full tournament response disables the offer. Price history is retained. An ingestion failure shows a warning. A subsequent successful import clears it. Check token, tournament, league, country and sportsbook settings before retrying.
- The ledger uses one consistent currency per user. Won bets pay stake times saved decimal price rounded to cents. Lost bets pay zero. Ties and cancellations return the stake. Postponements remain pending. Profit and ROI exclude void and pending stakes. These generic rules omit taxes, commissions and sportsbook-specific exceptions.
