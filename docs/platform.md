# Sports data, accounts and optional services

See [operations](operations.md) for environments and recovery, [launch review](launch.md) for responsibilities, and [issue mapping](platform-tickets.md) for scope. Use JSON values in the environment, quoted as one value in Compose .env files. No API credentials, commercial prices or rights are bundled.

## Schedule and results

The worker starts with Compose. Each enabled league gets a background thread. Reports, mail and health have separate loops. The database holds due times, ten-minute leases, advisory locks, failure counts, daily provider reservations and last results. A tick checks due work every 20 seconds. A failed operation backs off from one minute to an hour and respects numeric Retry-After responses up to a day. Monitor stuck jobs independently in case the worker itself stops.

| Setting | Default | Meaning |
| --- | --- | --- |
| ENABLED_LEAGUES | NFL,MLB,NHL | Register only leagues with schedule, market and model implementations |
| BACKFILL_YEARS | 2 | Load prior seasons once, with at least one prior year |
| SCHEDULE_MINUTES | 60 | Refresh current season, results and model inputs |
| ODDS_MINUTES | 30 | Poll configured bookmakers when a game is scheduled in the next seven days |
| ODDS_FRESH_MINUTES | 60 | Maximum age since a price was checked |
| NFL_MODEL, MLB_MODEL, NHL_MODEL | forest, logistic, logistic | Explicit live estimators, independently selected |
| ODDS_DAILY_LIMIT | 0 | Maximum automated provider requests per UTC day. Zero disables requests |
| ODDS_REQUEST_SECONDS | 2 | Minimum spacing between reservations, at least one second |

The historical cursor advances per completed season. Offseason slates skip odds and forecasts. A valid schedule wakes the forecast job. A fingerprint includes model version, date, kickoff, teams, scores, availability and NFL profile changes. Eligible estimates train on available historical data and append immutable observations. Insufficient coverage appears as a skipped reason. Backtests never promote a model. Web responses use current stored snapshots and never call a sports, news or AI provider.

Only use licensed data. Set ODDSPAPI_TOKEN in the worker after verifying coverage, countries, rate limits and settlement rules. For example, a licensed configuration might include the following.

```dotenv
BOOKMAKERS='[{"key":"bwin.de","country":"DE","slug":"bwin","leagues":["NFL","NHL","MLB"]}]'
TOURNAMENTS='{}'
```

Set ODDS_DAILY_LIMIT to the permitted budget, accounting for discovery, markets, participants and odds requests. Use only approved operators. [Tournament discovery](https://oddspapi.io/en/docs/get-tournaments) requires one exact league match. It caches the ID for seven days. Override a league with an integer ID in TOURNAMENTS. Investigate ambiguous teams, kickoff offsets and missing IDs before overriding. Different regional prices never compete in one comparison. Historical prices are retained when a current offer vanishes. The closing comparison uses the last observed change recorded before kickoff. Late imports do not qualify. It does not imply a book was accepting that price at close.

## Authorized reports

SPORTS_FEEDS accepts a list. A source must be explicitly authorized. Run only on trusted, reviewed hosts. Example fixture configuration using a reserved hostname and fictional provider IDs follows.

```json
[
  {
    "id": "club-desk",
    "url": "https://feeds.example.org/status",
    "format": "json",
    "league": "NHL",
    "topic": "injury",
    "teams": {"club7": "NHL:7"},
    "players": {"player42": "nhl-player-42"},
    "authorized": false,
    "reliability": "club",
    "minutes": 20,
    "fresh_minutes": 720,
    "daily_limit": 80,
    "cost_micros": 0,
    "token_env": "NEWS_TOKEN"
  }
]
```

JSON sources return an items array. Each item supplies id, title, url and an offset-aware published timestamp. For injury or lineup items also supply team, player_id, status and optionally player and numeric stats. The mapping values must match actual Team.external_id values and a stable player key across sources. Use a single team property on a source to associate its RSS or X reports. RSS expects channel items with link, title and pubDate. The authorized X adapter expects data with id, text and created_at. Request timestamps from the API and use X_TOKEN. No scraping. The worker accepts NEWS_TOKEN, X_TOKEN and CONTEXT_TOKEN by default. Keep tokens out of URLs.

Start news at ten minutes and injury or lineup polling at twenty. Shorter lineup cadence can be configured within contracted quotas. Set fresh_minutes only where the provider promises regular publication. A stale report, provider failure, conflicting status or correction remains distinguishable from a new observation. Content hashes suppress repeated versions. New evidence wakes the context and notification jobs. Email and inbox notifications require explicit preferences. The service sends at most three optional updates per account per day, omits sensitive details and links to the news page. It retries delivery with exponential delays up to six attempts. Unsubscription stops queued optional email. Verification and password reset messages have one-hour links. SMTP uses EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD and DEFAULT_FROM_EMAIL.

## Research and context

For locally licensed team artwork place approved PNG or WebP assets under src/portal/static/licensed, then rebuild. TEAM_LOGOS maps league plus a colon plus the entire Team.external_id to a filename. For example, `{"MLB:MLB:121":"club121.png"}` uses the MLB importer’s full external ID. Unknown, missing or unapproved assets fall back to team abbreviations. Keep rights evidence and expiry dates separately.

Use the performance page to filter live forecasts or a chronological backtest by league, model and season. Each game counts once per model. The archive retains superseded forecasts and misses. Calibration uses grouped probabilities. Wilson intervals describe sample accuracy only. The experimental scores are league-wide, paired on the same completed games and separate from the filtered baseline table.

The standings page uses the [NFL](https://www.nfl.com/standings/playoff-picture), [MLB](https://www.mlb.com/news/mlb-playoff-format-faq) and [NHL](https://www.nhl.com/info/standings-info/playoff-format) current playoff formats. Missing divisions or incomplete league membership suppress the bracket. A fixed seed produces 200 scenarios with the same inputs. A missing forecast uses a fair coin. Simulated regulation results, simplified ranking ties, smoothed season win odds and independent games omit home advantage, overtime and series dependence. Historical seasons replay the current format. These are exploratory scenarios.

Keep CONTEXT_PROVIDER empty before provider and data-use approval. The optional service uses an OpenAI-compatible chat-completions endpoint or a structured endpoint receiving model, instructions, evidence and max_tokens. Example keys follow.

```json
{"approved":false,"model":"reviewed-model","format":"structured","url":"https://model.example.org/analyze","token_env":"CONTEXT_TOKEN","daily_units":0,"units_per_request":1,"unit_cost_micros":0}
```

Set FEATURES.context to true only after review. The schema accepts abstain, signals containing an existing evidence id and an allowed kind, and a nullable home probability from zero to one. The service never renders raw model prose. It caches immutable source evidence, assessment time, model, constrained summary and signals. Conflicting or invalid evidence yields abstention. FEATURES.experiment independently controls storing experimental probabilities. Compare sample size, calibration, log loss and Brier score against the matched statistical baseline on prospective pregame snapshots. No estimates are automatically promoted. Budgets represent reserved units, not reconciled invoices. Set conservative units per request and a provider-side hard limit. Conversational access is deferred until evaluation.

## Operations

Start at /operations/ with active staff status and portal.view_job. Investigate overdue schedules, missing training rows, unmatched fixtures, open quarantines, stale sources, failed mail and quota consumption. Public /status/ and /api/v1/status/ omit provider and account details. Monitor /health/ and the scheduler boolean externally. Alert if health fails twice or the heartbeat is absent for more than two minutes. Configure ALERT_WEBHOOK for an approved HTTPS receiver. It receives environment, product and incident label once per open incident. A dead worker cannot send its own outage alert.

The monitor opens incidents for repeated delays, failed jobs, missing results, unmatched events, quarantines, stale reports, delivery problems and 80% budget use. Quarantine rejects malformed imports in a transaction. Correct the source or mapping, replay the affected season and confirm recovery before unpausing dependent work. On a cost incident disable the provider, check the contract and reconcile reserved units with actual invoices. Inspect sensitive data only with specific permission. Keep trace IDs in support cases and omit request URLs.

```sh
docker compose exec worker python src/manage.py worker --local-check
docker compose exec worker python src/manage.py worker --once
docker compose exec worker python src/manage.py worker --once --force
```

The first command performs monitoring only. The other commands can make provider requests. Force bypasses due times while retaining leases and budgets. The original ingest and forecast commands remain available for troubleshooting. Manual provider commands use the original client, so reserve their quota separately. Review the [versioned API](../src/portal/openapi.json). The staff endpoint exposes counts, payments by currency in minor units, quota and cost estimates. Returning accounts are older than 30 days with a login within 30 days. This is a proxy for retention.

## Reuse decision

Use this repository as the first versioned consumer. Auth and encrypted storage live in vault, billing in portal.billing, consent and flags in portal.guard, reporting in portal.operations, worker scheduling in portal.jobs and provider validation in portal.context. Extract neutral interfaces only when another consumer can run the same contract tests. Start with theme tokens, webhook validation, delivery, budget reservations and deployment probes. Keep terms, source rights, league-specific rules and payment approval local to each product. Publish packages with semantic versions, explicit migration notes and pinned consumer versions. Maintain independent keys, accounts, databases, deployments and incident response. The future control centre may read the authenticated, audited v1 aggregate API only. No shared user database or cross-product session is needed.
