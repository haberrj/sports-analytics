# First refactor issue coverage

See [the website and platform follow-up](platform-tickets.md) for issues 86–123.

This maps the 61 open issues on 30 December 2026 to the work on `refactor/open-tickets`. The branch leaves issue state unchanged. Review [the run instructions](../README.md) and [the integration tests](../src/integration/test_workflows.py) alongside this list.

## Release checks

- **#34 needs a live release.** Both Compose configurations were validated. Local Gunicorn and PostgreSQL restart checks preserved an account, and the health and static routes responded. The container build, live Cloudflare route, production migration and redeployment still require verification. Follow [the release guide](operations.md) on the deployment host.
- **#39 has a hosted merge rule.** The [CI workflow](../.github/workflows/ci.yml) runs the Bazel test suite on pull requests. The active [develop](https://github.com/haberrj/sports-analytics/rules/21046544) and [master](https://github.com/haberrj/sports-analytics/rules/21046312) rulesets require the GitHub Actions `test` check on an up-to-date branch. Pushing this branch alone does not run pull request CI.
- **Odds verification used fixtures.** Test the licensed tournament, event names, supported market IDs, price freshness and outbound paths with real provider credentials before public use. No web request requires a provider credential.
- **The research is retrospective.** [The experiment notes](../research/README.md) describe source timing, approximations and usage conditions. Projected starters, historical availability and revised observations have limits. All experimental inputs stay outside the production defaults.

## NFL forecasts

Review [the chronological dataset](../src/predictions/pipeline/dataset.py), [forecast generation](../src/predictions/pipeline/engine.py), [saved records](../src/predictions/models.py) and [frozen results](../research/results/v1.json).

| Issue | Implementation and evidence |
|---|---|
| [#18 Implement chronological NFL backtesting](https://github.com/haberrj/sports-analytics/issues/18) | The forecast command refits each model on eligible earlier weeks and saves predictions, outcomes and metrics per week. |
| [#19 Select NFL V1 production model](https://github.com/haberrj/sports-analytics/issues/19) | The 2022 comparison selected random forest by log loss. Set `NFL_MODEL` to override it. |
| [#20 Implement upcoming-game prediction generation](https://github.com/haberrj/sports-analytics/issues/20) | `forecast live NFL` scores upcoming fixtures and reports specific skips when profiles or training classes are missing. |
| [#21 Persist NFL Predictions](https://github.com/haberrj/sports-analytics/issues/21) | Each run appends game-linked forecasts with generation time, version, training cutoff, home probability and the complementary away probability. |
| [#22 Integrate odds markets with NFL predictions](https://github.com/haberrj/sports-analytics/issues/22) | The detail page joins each pregame forecast to its game's available two-way moneylines. |
| [#23 Add prediction/backtesting tests](https://github.com/haberrj/sports-analytics/issues/23) | Tests cover rolling folds, future profiles, delayed results, probabilities, configuration and repeated prediction runs. |
| [#24 Audit NFL features for temporal correctness](https://github.com/haberrj/sports-analytics/issues/24) | The temporal audit covers every input family. Undated finals invalidate affected league profiles. Existing issues #61–66 track further NFL experiments. |
| [#25 Record NFL V1 baseline](https://github.com/haberrj/sports-analytics/issues/25) | The frozen report contains model settings, features, time intervals, scores and calibration bins. The NFL holdout has 285 games. |

## Website, tracking and operations

See [the views](../src/portal/views.py), [templates](../src/portal/templates), [price comparisons](../src/portal/markets.py), [betting models](../src/betting/models.py) and [production configuration](../docker-compose.yml).

| Issue | Implementation and evidence |
|---|---|
| [#26 Create website base layout and navigation](https://github.com/haberrj/sports-analytics/issues/26) | All product pages share the Bootstrap layout, header, navigation, content blocks and accessible navigation links. |
| [#27 Implement NFL games dashboard](https://github.com/haberrj/sports-analytics/issues/27) | The paginated dashboard lists upcoming and ongoing games plus recent results, forecasts and detail links. |
| [#28 Implement NFL game detail page](https://github.com/haberrj/sports-analytics/issues/28) | The detail page combines date, status, teams, model, scoring context, prices and tracking actions. |
| [#29 Display model predictions and probabilities](https://github.com/haberrj/sports-analytics/issues/29) | The most recent pregame snapshot supplies both estimates, model, version, generation time and training cutoff. |
| [#30 Display sportsbook odds and markets](https://github.com/haberrj/sports-analytics/issues/30) | The comparison groups prices by side and sportsbook region, flags the best available price and disables stale offers. |
| [#31 Compare model probabilities with market odds](https://github.com/haberrj/sports-analytics/issues/31) | Each offer shows the price, implied probability including margin, model probability and signed gap in percentage points. |
| [#32 Implement bet tracking](https://github.com/haberrj/sports-analytics/issues/32) | Authenticated users can record a mock or real selection. The server validates current availability, stake and mode, then copies the original price. |
| [#33 Implement bet history and performance](https://github.com/haberrj/sports-analytics/issues/33) | History shows pending, win, loss and void outcomes. Separate summaries compute total stake, profit and ROI on settled non-void stakes. |
| [#34 Deploy Website V1 to production](https://github.com/haberrj/sports-analytics/issues/34) | **Release pending.** Production configuration, migrations, serving and rollback instructions are in place. The live hostname, tunnel and container redeployment still need a release environment. |
| [#35 Add sportsbook outbound links](https://github.com/haberrj/sports-analytics/issues/35) | Eligible offers expose validated HTTPS event links with an external-site label. The product never signs into a sportsbook or submits a wager. |
| [#36 Implement user authentication](https://github.com/haberrj/sports-analytics/issues/36) | Django sessions protect the ledger and preferences. Tests verify anonymous redirects, account isolation and ignored ownership overrides. |
| [#37 Add prediction performance dashboard](https://github.com/haberrj/sports-analytics/issues/37) | Performance uses the last pregame estimate for each decisive final and shows backtest results separately. Both include calibration, log loss, Brier and accuracy. |
| [#38 Add responsive mobile layout](https://github.com/haberrj/sports-analytics/issues/38) | Chromium checks covered a 360 px mobile viewport and a 1280 px desktop viewport from games through recording, history, preferences and performance. |
| [#39 Add website integration tests](https://github.com/haberrj/sports-analytics/issues/39) | The integration target covers navigation, comparisons, authentication, user isolation, persistence and failure states. Both protected branches require the test job. |
| [#40 Add production monitoring and health checks](https://github.com/haberrj/sports-analytics/issues/40) | The database-backed health route returns 503 on database failure. Compose checks web and database health. Production errors go to stderr. |
| [#41 Improve loading, error, and empty states](https://github.com/haberrj/sports-analytics/issues/41) | Pages explain empty schedules, missing predictions, missing prices, feed failures and empty history. Invalid games return a friendly 404. |

## MLB and NHL forecasts

Both leagues use [the schedule importers](../src/ingestion/schedules.py), [forecast command](../src/predictions/management/commands/forecast.py), [shared engine](../src/predictions/pipeline/engine.py) and [market services](../src/betting/services).

| Issue | Implementation and evidence |
|---|---|
| [#43 Build MLB data ingestion pipeline](https://github.com/haberrj/sports-analytics/issues/43) | MLB Stats API schedule and team imports keep league-scoped IDs, season memberships, doubleheaders, game times and final scores. |
| [#44 Define MLB V1 feature set](https://github.com/haberrj/sports-analytics/issues/44) | Pregame features use the previous 30 available results per team, runs for and against, win fraction and neutral venue. |
| [#45 Implement MLB chronological training datasets](https://github.com/haberrj/sports-analytics/issues/45) | The dataset applies an explicit as-of limit, one cutoff per slate and a result embargo for doubleheaders and resumed games. |
| [#46 Implement MLB baseline models](https://github.com/haberrj/sports-analytics/issues/46) | Logistic regression, random forest and XGBoost share one set of pregame examples and fixed estimator settings. |
| [#47 Implement MLB chronological backtesting and evaluation](https://github.com/haberrj/sports-analytics/issues/47) | Daily refits preserve per-game probabilities and period reports. The holdout covers 2,416 games in 182 periods. |
| [#48 Select MLB V1 production model](https://github.com/haberrj/sports-analytics/issues/48) | Logistic regression had the lowest 2022 log loss. Set `MLB_MODEL` to override it. |
| [#49 Generate and persist MLB game predictions](https://github.com/haberrj/sports-analytics/issues/49) | `forecast live MLB` stores model details and probabilities in new snapshots and reports ineligible games. |
| [#50 Integrate MLB predictions with sportsbook markets](https://github.com/haberrj/sports-analytics/issues/50) | Participant matching, first-pitch tolerance and two-way full-game filtering map prices to MLB games. |
| [#51 Add MLB prediction pipeline tests](https://github.com/haberrj/sports-analytics/issues/51) | Tests exercise schedule replay, same-day isolation, delayed finals, all three estimators, saved history and event matching. |
| [#52 Build NHL data ingestion pipeline](https://github.com/haberrj/sports-analytics/issues/52) | NHL club schedules are deduplicated by game ID. Season membership, regulation, overtime and shootout results are retained. |
| [#53 Define NHL V1 feature set](https://github.com/haberrj/sports-analytics/issues/53) | Pregame features use goals for and against and win fraction over up to 30 available games per team plus neutral venue. |
| [#54 Implement NHL chronological training datasets](https://github.com/haberrj/sports-analytics/issues/54) | The same timed release rules apply across NHL daily slates. Teams without prior observations are skipped. |
| [#55 Implement NHL baseline models](https://github.com/haberrj/sports-analytics/issues/55) | The three estimators run against identical NHL rows with the same chronological validation procedure. |
| [#56 Implement NHL chronological backtesting and evaluation](https://github.com/haberrj/sports-analytics/issues/56) | The holdout covers 1,312 games in 183 periods. Each run stores per-game probabilities, daily scores and aggregate metrics. |
| [#57 Select NHL V1 production model](https://github.com/haberrj/sports-analytics/issues/57) | Logistic regression had the lowest 2022 log loss. Set `NHL_MODEL` to override it. |
| [#58 Generate and persist NHL game predictions](https://github.com/haberrj/sports-analytics/issues/58) | `forecast live NHL` appends versioned, time-stamped forecasts and lists skipped games. |
| [#59 Integrate NHL predictions with sportsbook markets](https://github.com/haberrj/sports-analytics/issues/59) | The NHL market catalogue restricts comparison to supported two-way winner markets including overtime. |
| [#60 Add NHL prediction pipeline tests](https://github.com/haberrj/sports-analytics/issues/60) | Tests cover repeated club schedules, overtime results, chronology, all estimators, persistence and price matching. |

## Research against the frozen baseline

The [evaluation script](../research/evaluate.py) writes individual experiments. The [NFL](../research/results/football.json), [MLB](../research/results/baseball.json) and [NHL](../research/results/hockey.json) reports include metrics and calibration bins alongside V1.

| Issue | Implementation and evidence |
|---|---|
| [#61 Evaluate advanced NFL feature candidates](https://github.com/haberrj/sports-analytics/issues/61) | A short-rest indicator and rest days worsened log loss. The production baseline stays fixed. |
| [#62 Evaluate NFL player availability and injury features](https://github.com/haberrj/sports-analytics/issues/62) | Injury reports modified before the two-hour cutoff improved loss and calibration. Missing reports and independent replication remain concerns. |
| [#63 Evaluate NFL quarterback strength modelling](https://github.com/haberrj/sports-analytics/issues/63) | Recent starter history, availability and smoothed passing efficiency produced worse loss. The starter is projected. |
| [#64 Evaluate NFL weather and venue features](https://github.com/haberrj/sports-analytics/issues/64) | Historical airport observations and surface and roof proxies provided no improvement. Publication timing is approximate. |
| [#65 Add NFL score and margin models](https://github.com/haberrj/sports-analytics/issues/65) | A separate Ridge margin model reduced mean absolute error from 11.29 to 10.99 points. Replay exports per-game margins. |
| [#66 Evaluate NFL simulation-based predictions](https://github.com/haberrj/sports-analytics/issues/66) | Simulating 50,000 draws from earlier margin errors performed worse than direct forecasts. |
| [#67 Evaluate MLB clutch and RISP features](https://github.com/haberrj/sports-analytics/issues/67) | Smoothed late-game and runners-in-scoring-position rates barely improved loss and worsened calibration. |
| [#68 Evaluate MLB starting pitcher strength features](https://github.com/haberrj/sports-analytics/issues/68) | Projected rotation strength improved loss. Openers and missing history use a prior. Late starter changes are unobserved. |
| [#69 Evaluate MLB bullpen strength and availability features](https://github.com/haberrj/sports-analytics/issues/69) | Relief quality and recent pitch workload were tested independently. Only the quality measure reduced loss. |
| [#70 Evaluate MLB park and weather context](https://github.com/haberrj/sports-analytics/issues/70) | Park scoring history and daily weather were tested separately. Neither offered a material improvement. |
| [#71 Evaluate MLB lineup and player availability features](https://github.com/haberrj/sports-analytics/issues/71) | Projected hitter quality and lineup continuity did not improve loss. Historical appearances cannot confirm late scratches. |
| [#72 Evaluate NHL goalie strength and availability features](https://github.com/haberrj/sports-analytics/issues/72) | A projected goalie, save rate and workload did not improve loss. This study has no verified pregame starter announcements. |
| [#73 Evaluate NHL shot quality and expected-goal features](https://github.com/haberrj/sports-analytics/issues/73) | Rolling expected goals improved loss and Brier but worsened calibration. The historical data may have been revised. |
| [#74 Evaluate NHL special teams features](https://github.com/haberrj/sports-analytics/issues/74) | Special teams were tested alone and with expected goals. The combination improved calibration relative to expected goals alone. |
| [#75 Evaluate NHL rest, travel, and schedule-density features](https://github.com/haberrj/sports-analytics/issues/75) | Rest, back-to-backs, games in seven days, travel distance and time zones produced a small change in loss. |

## Cross-sport experience

See [the shared layout](../src/portal/templates/base.html), [display filters](../src/portal/templatetags/display.py), [game details](../src/portal/templates/detail.html) and [snapshot importer](../src/betting/services/odds_importer.py).

| Issue | Implementation and evidence |
|---|---|
| [#76 Add cross-sport dashboard and navigation](https://github.com/haberrj/sports-analytics/issues/76) | Shared league navigation switches between NFL, MLB and NHL on games and performance pages. |
| [#77 Add configurable user preferences](https://github.com/haberrj/sports-analytics/issues/77) | Signed-in users can save decimal or American odds and a preferred sportsbook. Stored prices and model outputs stay unchanged. |
| [#78 Add richer model explanation views](https://github.com/haberrj/sports-analytics/issues/78) | The saved forecast includes logistic contributions or tree-model sensitivity where supported. The view explains the limits and handles missing terms. |
| [#79 Add market line-movement tracking](https://github.com/haberrj/sports-analytics/issues/79) | Each supported moneyline shows opening, intermediate and latest observations by side, region and timestamp. Suspensions and withdrawals preserve history. |
