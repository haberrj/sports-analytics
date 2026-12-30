# Three-league V1 benchmark

These are retrospective estimates for deciding which pipeline to run. The data sources can revise historical records. They cannot reconstruct exactly what a provider showed every minute. This experiment evaluates game outcomes only. It makes no claim about sportsbook returns.

## What was selected

The first season used for ranking was 2022. The following season was reserved for scoring the unchanged choice. We rank on mean log loss, with Brier score, expected calibration error (ECE), accuracy and name as successive tie breakers. The model with the lowest loss sometimes predicted fewer winners correctly. That is consistent with the goal of producing usable probabilities. In production, set `NFL_MODEL`, `MLB_MODEL` and `NHL_MODEL` to `logistic`, `forest` or `xgboost`. Backtests never promote a model automatically.

| League | 2022 games | Logistic loss | Forest loss | XGBoost loss | Default |
|---|---:|---:|---:|---:|---|
| NFL | 282 | 0.65989 | 0.65810 | 0.65980 | Forest |
| MLB | 2,406 | 0.67865 | 0.68200 | 0.68109 | Logistic |
| NHL | 1,312 | 0.67213 | 0.67890 | 0.67581 | Logistic |

| 2023 holdout | Periods | Games | Log loss | Brier | ECE | Accuracy |
|---|---:|---:|---:|---:|---:|---:|
| NFL | 22 | 285 | 0.66826 | 0.23765 | 0.07567 | 61.75% |
| MLB | 182 | 2,416 | 0.68499 | 0.24598 | 0.01430 | 54.84% |
| NHL | 183 | 1,312 | 0.66874 | 0.23811 | 0.01789 | 59.07% |

The [frozen report](results/v1.json) records exact features, intervals, counts, comparison results for all three models and occupied calibration bins. ECE weights the absolute observed-versus-forecast difference in ten equal probability bins by count. The NFL forest's holdout calibration gap is sizeable. XGBoost had better ECE (0.02759) but worse loss. The NFL ranking was close on the selection season. Recheck calibration on a new period before relying on narrow differences.

## Temporal audit and feature sources

Each fold re-fits the vectorizer, median imputer and estimator on earlier eligible periods. The logistic pipeline also re-fits its scaler. All-empty columns are retained with constant imputation. Team IDs, game IDs, season, week, results, margins, odds and labels are excluded from inputs. Tests change future profiles, delay a result, remove a kickoff and replay a doubleheader. An undated NFL final makes league profiles from its week through season end ineligible because they could contain its statistics. The frozen NFL input has no undated finals. The production pipeline bypasses the legacy training pickle. Training and scoring exclude ties. A probability is conditional on a decisive result, with the away side the complement.

- **NFL.** nflverse schedule and weekly team stats from 2018 through 2023, including postseason. The training cutoff is the earliest kickoff of each league week or generation time, whichever comes first. The most recent strictly earlier weekly profile is used for each team. Byes retain the prior profile. A team without a current profile can use the immediately prior season's final profile. A missing pair is skipped. Final results only feed the derived aggregates. When a prior week's completion embargo extends beyond the current cutoff the fold's feature rows are withheld because league normalization could leak.
- **NFL inputs.** Neutral site comes from the schedule. Both teams contribute yards per attempt and per game for passing and rushing on offense and defense, passing and rushing EPA per game, and their league-relative strengths. Volume, completion rate, air yards, yards after catch, CPOE, per-attempt EPA, protection, scoring, penalties, turnover and pressure rates, opponent attempts and kicking derive from those same prior games. League ratios and EPA differences use the same through-week limit. First downs and third/fourth-down rates currently have no source in the importer. They are constant empty inputs in this archive. Postgame scores and derived totals are targets only. See the [profile definitions](../src/stats/nfl/derived.py).
- **MLB and NHL.** Regular season 2021–23 from MLB Stats API and NHL club schedules. Season is the starting year. Games use league-prefixed provider IDs. Team membership is season-specific. The 30 most recently released results per team, crossing seasons, yield mean runs or goals scored, mean allowed, and win fraction for both teams. The seventh field is the provider's neutral-site flag, default false. New teams without a prior game are skipped. These are computed from stored scores, never standings embedded in a schedule response.
- **Result availability.** Use a 06:00 America/New_York slate boundary. Embargo results until the next boundary and at least six hours after start or known resumption, whichever is later. An entire daily slate shares its pregame history. This excludes same-day doubleheader results. Games without a confirmed time are excluded. There were 69 such MLB finals across the three input years. The embargo is an approximation where providers lack completion timestamps. Retrospective corrections and missing suspension data remain limitations.
- **Model configuration.** See [engine.py](../src/predictions/pipeline/engine.py) and the project lock. Logistic C=0.01, up to 1,000 iterations. Forest uses 50 trees, depth 6, minimum leaf 15. XGBoost uses 40 trees, depth 3, learning rate 0.05, minimum child weight 5, row sample 0.85, column sample 0.8, L1 0 and L2 2. Stochastic estimators use seed 42 and one worker. A live snapshot stores training cutoff, generation time, model, version, context and matchup. Tree explanations perturb one input at a time to its training median. Logistic terms are standardized value times coefficient. Neither measures causal impact.

## Research decisions

Each row adds one candidate group to that league's frozen V1 model, except for the separate simulation. The same 2023 games and training boundaries are used within each league. The experimental covariates may include observations up to two hours before that individual game. This requires a later forecast refresh than a single weekly job. The evaluation checks held-out IDs and V1 metrics against the stored backtest. The JSON files preserve calibration bins. Positive indications are exploratory. Testing many groups on one season inflates the chance of a lucky improvement. No experimental feature was promoted.

### NFL

[Detailed results](results/football.json)

| Issue and hypothesis | Log loss | Brier | ECE | Accuracy |
|---|---:|---:|---:|---:|
| #61 Short rest impairs performance | 0.67050 | 0.23900 | 0.06652 | 57.19% |
| #62 Availability changes team strength | 0.66295 | 0.23510 | 0.03112 | 61.40% |
| #63 Projected QB adds signal beyond team stats | 0.67658 | 0.24178 | 0.05475 | 58.95% |
| #64 Venue and weather affect matchups | 0.67531 | 0.24095 | 0.05377 | 58.95% |
| #66 Simulated margin improves uncertainty | 0.69205 | 0.24581 | 0.06998 | 61.05% |

Rest uses days since the last released game capped at 14 and an indicator below five days. Injury counts use nflverse reports modified strictly before kickoff minus two hours. They separate out, doubtful/questionable and QB out. Later edits are excluded. Missing reports can resemble good health. Injuries are the strongest follow-up, subject to confirming timestamp coverage on another season. The projected QB is the most recent starter in six games not listed out. Use team pass EPA in that player's last 16 starts divided by attempts plus 100, prior starts and a starter-change indicator. Limited history shrinks to zero. This is a proxy for intended starters and can miss transfers or late changes.

The venue experiment combines a fixed home-team roof and surface proxy with lagged weather. It does not use final roof state or kickoff observations. The mapping simplifies stadium changes and neutral venues. No advantage was demonstrated.

**#65** models final home minus away points separately with standardized Ridge regression (alpha 200). Mean absolute error was 10.99 points against 11.29 for always predicting zero. RMSE was 14.12 and mean signed error was −0.65. The replay writes game ID, period, projected margin and actual margin for spread analysis. For #66, each week's first 80% of prior rows fit a separate margin model. Errors on the remaining prior rows form the noise distribution. Add 50,000 resampled residuals (seed 42) to the full fit's margin and count positive draws. Loss exceeded both direct V1 and the injury variant. Keep the regression for analysis only.

### MLB

[Detailed results](results/baseball.json)

| Issue and hypothesis | Log loss | Brier | ECE | Accuracy |
|---|---:|---:|---:|---:|
| #67 Situational hitting persists | 0.68478 | 0.24586 | 0.01978 | 54.43% |
| #68 Rotation strength changes win odds | 0.68324 | 0.24511 | 0.01261 | 55.63% |
| #69 Bullpen quality matters | 0.68412 | 0.24555 | 0.01528 | 55.50% |
| #69 Recent relief workload matters | 0.68507 | 0.24602 | 0.01439 | 54.97% |
| #70 Persistent park effects | 0.68499 | 0.24597 | 0.01901 | 54.93% |
| #70 Daily conditions | 0.68508 | 0.24603 | 0.01632 | 54.80% |
| #71 Projected lineup strength and continuity | 0.68538 | 0.24618 | 0.01433 | 55.01% |

Retrosheet play data supplies earlier games only. Match on date, home club, opponent and game number. Omit uncertain suspended games from play histories. Use the last 30 matched games for batting average with runners on second/third and in the seventh inning or later within one run. Shrink both toward .250 with 50 at-bats. The rotation proxy selects a starter from five to seven days earlier who faced at least 12 batters. Unknowns and openers fall back to a prior. Estimate strikeouts minus walks per plate appearance over 300 appearances with a 100-batter prior at .15. Relief quality uses the same prior across 30 games. Workload uses the preceding three days of relief pitches on completed plate appearances. Estimate park scoring from 100 prior venue games shrunk toward nine runs over 50 games. The weather proxy separates covered parks. Project nine hitters by frequency in three prior games and use their smoothed batting average over the last 200 plate appearances and lineup continuity. The rotation forecast and lineup features use only past appearances. Late scratches and confirmed availability remain unobserved. Rotation strength merits replication, while situational hitting barely moved loss and worsened calibration.

### NHL

[Detailed results](results/hockey.json). Game summaries, goalie appearances and expected goals are credited to [MoneyPuck.com](https://moneypuck.com/data.htm). Use these experiments for non-commercial research only unless separately licensed.

| Issue and feature group | Log loss | Brier | ECE | Accuracy |
|---|---:|---:|---:|---:|
| #72 Projected goalie and usage | 0.66994 | 0.23867 | 0.02424 | 59.15% |
| #73 Expected goals for and against | 0.66566 | 0.23664 | 0.02611 | 59.68% |
| #74 Special teams alone | 0.66937 | 0.23838 | 0.01124 | 58.54% |
| #74 Special teams with expected goals | 0.66586 | 0.23673 | 0.01695 | 59.76% |
| #75 Rest, workload, distance and time zones | 0.66828 | 0.23786 | 0.01769 | 58.99% |

Expected goals improved loss and Brier but worsened calibration. Adding special teams to expected goals reduced ECE from 0.02611 to 0.01695 while slightly worsening loss. The schedule effect was small, and the goalie projection lost to V1. Replicate on another season before promotion.

Goalie deployment may shift save percentage. Estimate a probable goalie from the most frequent primary goalie in six prior games, preferring an alternative on back-to-backs. Estimate save percentage over 30 appearances with a .900 prior over 100 shots and include recent start share. This is a projection. Confirmed lineups are unavailable. Shot quality uses 30 prior games of expected goals for and against. The source's historical estimates can be revised, so their vintage is uncertain. Power play and penalty kill use 5-on-4 goals scored and 4-on-5 goals allowed per 60 minutes with a one-hour, six-goal prior. Schedule fatigue uses capped rest, back-to-backs, games in seven days, approximate great-circle distance and signed UTC-offset change since the prior venue. Travel is set to zero after long gaps or for unknown locations. These are city estimates, not actual itineraries.

## Reproduction and data attribution

The [input manifest](inputs.json) pins archive checksums. The [download script](sources.py) records the source URLs. Do not commit raw feeds, account data or secrets. Provider archives can be revised. A changed checksum means a new benchmark, even if only metadata changed. Use the exact retained source versions for a byte-identical input replay.

- [nflverse](https://github.com/nflverse/nflverse-data) weekly team statistics and injury reports, plus [nfldata](https://github.com/nflverse/nfldata) schedules. The archive loader maps OAK to LV for team stats and uses the existing importers with saved provider responses.
- [MLB](https://statsapi.mlb.com/) and [NHL](https://api-web.nhle.com/) schedules. Respect provider usage terms. [Retrosheet](https://www.retrosheet.org/downloads/plays.html) provided the parsed play data. The information used here was obtained free of charge from and is copyrighted by Retrosheet. Interested parties may contact Retrosheet at www.retrosheet.org.
- [Meteostat](https://meteostat.net/) historical airport weather. The [station list](stations.txt) maps club keys to local file labels and station IDs. Temperature and wind use reported observations from ISD Lite, GHCNh or METAR only, rounded down to the hour two hours before start. Missing or covered conditions use 15°C and zero wind with a missing flag. The historical archive cannot establish exact publication time.
- [MoneyPuck.com](https://moneypuck.com/data.htm) supplied team summaries and goalie data for the hockey experiments. No raw third-party data is redistributed.

Use a separate empty research database, Python 3.12 and exported Django configuration. The recorded experiments ran on SQLite. The main test suite also runs against PostgreSQL. From the repository root, after checking data permissions, run the following. Omit `--fetch` when using local archives. Replace the archive directory with your own private path if needed.

```sh
set -e
uv sync --frozen
export PYTHONPATH="$PWD/src" DJANGO_SETTINGS_MODULE=config.settings
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 POLARS_MAX_THREADS=2
mkdir -p data/replay
uv run python research/sources.py data/archive --fetch
uv run python src/manage.py migrate
uv run python research/load_archive.py data/archive
for sport in NFL NHL MLB; do
  month=07
  if [ "$sport" = MLB ]; then month=03; fi
  for year in 2022 2023; do
    uv run python src/manage.py forecast backtest "$sport" \
      --start "$year-$month-01" --end "$((year+1))-$month-01" > "data/replay/$sport-$year.json"
  done
  uv run python research/evaluate.py "$sport" data/archive "data/replay/$sport.json"
done
uv run python research/verify.py --experiments data/replay
```

The [verification script](verify.py) reconstructs the six sets of evaluation periods, checks the recorded outcome and training cutoff of each stored forecast, and recomputes scores and calibration bins. The reference runs cover 766 periods, 8,013 games and 24,039 estimates across the three models. The optional `--experiments` directory adds a comparison against the archived feature and margin results. Use the same software versions and source snapshots when investigating discrepancies.

The selection and holdout windows are disjoint by period cutoff. Each run stores every model's predictions for identical games. The saved report keeps the full calibration curves. Never interpret a win-probability gap or a backtest as assurance of profitability.
