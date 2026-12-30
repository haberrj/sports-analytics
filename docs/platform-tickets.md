# Website and server work for issues 86–123

This batch covers 37 web and server tickets. Issue 105 and the Android portion of issue 112 are excluded. Existing issue [#34](https://github.com/haberrj/sports-analytics/issues/34) requires a separately authorized production release. The table describes implementation and external checks, without changing issue status.

| Issue | Branch implementation | Follow-up or scope |
| --- | --- | --- |
| [#86](https://github.com/haberrj/sports-analytics/issues/86) | Persistent schedule, odds and forecast refreshes | Configure covered books, tournament mappings and quotas. Verify real licensed feeds in staging |
| [#87](https://github.com/haberrj/sports-analytics/issues/87) | Header account navigation, initials and safe avatar choices | Check long display names and keyboard navigation |
| [#88](https://github.com/haberrj/sports-analytics/issues/88) | Private PostgreSQL routing, verified TLS, encrypted fields, import and rotation | Provision encrypted storage and escrow. Rehearse cutover on an authorized copy |
| [#89](https://github.com/haberrj/sports-analytics/issues/89) | Cookie settings, consent records, export, correction and deletion | Review processing inventory, vendors, retention and lawful bases with qualified counsel |
| [#90](https://github.com/haberrj/sports-analytics/issues/90) | Gated hosted subscriptions, ad-free access and consent-based contextual copy | Obtain pricing, payment provider, advertising and territory approvals |
| [#91](https://github.com/haberrj/sports-analytics/issues/91) | Per-outcome price, raw probability, edge, expected return, FAQ, examples and both team badges | Supply licensed artwork. Abbreviations are used otherwise |
| [#92](https://github.com/haberrj/sports-analytics/issues/92) | Cited, constrained optional context and separate prospective scoring | Approve provider and budget. Collect held-out samples before model or chat rollout |
| [#93](https://github.com/haberrj/sports-analytics/issues/93) | Authorized JSON, RSS and X ingestion, source IDs, conflicts and version history | Configure verified sources and commercial rights |
| [#94](https://github.com/haberrj/sports-analytics/issues/94) | Server-rendered system, light and dark preferences | Browser checks cover persistence and OS changes |
| [#95](https://github.com/haberrj/sports-analytics/issues/95) | Staff-only operations, subscriptions, support and audited actions | Assign minimum staff permissions |
| [#96](https://github.com/haberrj/sports-analytics/issues/96) | Structured request timing, correlation IDs, incidents, quota alerts, public status | Configure webhook and independent outage monitoring |
| [#97](https://github.com/haberrj/sports-analytics/issues/97) | Pull request gates, disposable staging, migrations, browser checks, local load probe and rollback | Verify full Docker run and representative load in staging |
| [#98](https://github.com/haberrj/sports-analytics/issues/98) | Encrypted dump streams, retention command and isolated restore drill | Schedule on an off-site mount. Confirm recovery objectives |
| [#99](https://github.com/haberrj/sports-analytics/issues/99) | Verification, reset, optional TOTP, rate limits and session revocation | Configure SMTP and staff access policy |
| [#100](https://github.com/haberrj/sports-analytics/issues/100) | Authorization, CSP, input controls, network guards, key rotation and threat model | Independent assessment and network restrictions remain operator tasks |
| [#101](https://github.com/haberrj/sports-analytics/issues/101) | CI scanning and CycloneDX inventory, disclosure and remediation policy | Review hosted scanner results and arrange a separately authorized security assessment |
| [#102](https://github.com/haberrj/sports-analytics/issues/102) | Encrypted queue, optional inbox and email delivery, retry and unsubscribe | Test deliverability and suppression at the chosen SMTP provider |
| [#103](https://github.com/haberrj/sports-analytics/issues/103) | Responsive navigation, tour, help, support and language preference | Full localization and PWA delivery are deferred |
| [#104](https://github.com/haberrj/sports-analytics/issues/104) | Operator, notice, cancellation, refund, terms, preview indexing and launch gates | Operator disclosures, legal sign-off and commercial rights are pending |
| [#105](https://github.com/haberrj/sports-analytics/issues/105) | Android companion | Excluded by request |
| [#106](https://github.com/haberrj/sports-analytics/issues/106) | Reusable module boundaries and package versioning decision | Keep deployments independent. Extract packages when a second consumer is ready |
| [#107](https://github.com/haberrj/sports-analytics/issues/107) | Historical performance, chronological comparisons, calibration, misses and model filters | Generate matched backtests and review sample size |
| [#108](https://github.com/haberrj/sports-analytics/issues/108) | Price movements and last observed pregame comparison | Historical coverage starts at first ingestion |
| [#109](https://github.com/haberrj/sports-analytics/issues/109) | Team, player and standing views with timestamps and fallback states | NFL statistics use stored box scores. Other player detail requires authorized reports |
| [#110](https://github.com/haberrj/sports-analytics/issues/110) | Private favorites with personalized matchups and reports | Opt in under profile settings |
| [#111](https://github.com/haberrj/sports-analytics/issues/111) | Risk controls, country and age acknowledgement, external support | Verify jurisdiction-specific requirements independently |
| [#112](https://github.com/haberrj/sports-analytics/issues/112) | Bilingual web warnings, mock default, hide and revoke controls, restricted links | Android excluded. Legal review required before activation |
| [#113](https://github.com/haberrj/sports-analytics/issues/113) | Environment separation, per-feature controls and gradual rollouts | Use independent secrets for each deployment |
| [#114](https://github.com/haberrj/sports-analytics/issues/114) | Read-only OpenAPI v1, compatibility tests and transactional email templates | Verify SMTP and contracts at deployment |
| [#115](https://github.com/haberrj/sports-analytics/issues/115) | Private support cases, published feedback voting, announcements and onboarding | Assign support staff and publish reviewed updates |
| [#116](https://github.com/haberrj/sports-analytics/issues/116) | Hosted invoices and cancellation, promotions, referrals, audits, fraud limits | Configure provider-side restrictions and reconcile events |
| [#117](https://github.com/haberrj/sports-analytics/issues/117) | Chromium checks for keyboard, accessibility tree, contrast, responsive flows and screenshots | Add manual screen-reader and device review before release |
| [#118](https://github.com/haberrj/sports-analytics/issues/118) | Audited staff API for aggregate health, payment totals, returning accounts and costs | Future central administrator portal remains separate |
| [#119](https://github.com/haberrj/sports-analytics/issues/119) | Head-to-head statistics filtered by opponent and season | Sample counts appear alongside results |
| [#120](https://github.com/haberrj/sports-analytics/issues/120) | League-specific playoff seeding and repeatable title and qualification scenarios | Ranking ties and simulated game outcomes are approximations |
| [#121](https://github.com/haberrj/sports-analytics/issues/121) | Historical archive, model provenance and accuracy intervals | Interval assumptions and sample limitations are displayed |
| [#122](https://github.com/haberrj/sports-analytics/issues/122) | Transactional validation, quarantines, duplicate and overdue checks and alerts | Investigate incidents and replay repaired sources |
| [#123](https://github.com/haberrj/sports-analytics/issues/123) | Filtered source-linked news, injury and lineup reports | Only configured authorized sources supply content |

See the [operations guide](operations.md), [platform configuration](platform.md), [launch checklist](launch.md), [OpenAPI document](../src/portal/openapi.json) and [tests](testing.md). The earlier backlog is mapped in [the first refactor](ticket-coverage.md).
