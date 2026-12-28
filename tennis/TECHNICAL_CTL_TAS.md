# Technical CTL and tournament adaptation (research only)

BASE remains the existing overall player Elo. No dashboard or production changes.
No odds, prices or market inputs. No automatic promotion.

## Data hierarchy
1. Existing ESPN historical singles results and verified first-final timestamps:
   set game counts supply TAS. Source probe inventories actual competitor
   statistics, including missing/empty responses, without guessing field names.
2. Official ATP and WTA match stats (reviewed exact-match import). Public web
   pages are not a guaranteed bulk API; do not scrape blocked endpoints.
   The importer accepts integer counts only, separately from the history;
   actual capture timestamp gates availability. Record source link, exact ESPN
   tour/match/edition/player IDs, winner, and scope. Verify the attribution and
   permission for the intended use before importing. No fuzzy player matches.
   ATP: https://www.atptour.com/en/stats/leaderboard?page=serve
   WTA: https://www.wtatennis.com/ and official match-stat reports.
3. Sackmann / Match Charting: CC BY-NC-SA; not auto-ingested because intended
   downstream use and license must be verified. No unlicensed bulk fallback.
   Missing technical fields stay null; TAS remains independently available.
   No fabricated denominators from rounded percentages.

## Inputs and reproducibility
Run locally with repository history, or dispatch Tennis technical CTL and TAS
research. CI uploads a JSON report with actual HTTP probe status, historical
TAS diagnostics and strict observed-time comparison, even if technical evidence
is unavailable. Workflow is read-only and does not publish live probabilities.

The optional reviewed import is a JSON list of records:
```json
[{"tour":"ATP","match_id":"ESPN-match-id","tournament_id":"123-2026",
  "winner_id":"ESPN-player-a","scope":"completed_match","reviewed":true,
  "source_url":"https://www.atptour.com/actual-reviewed-match-page",
  "players":{"ESPN-player-a":{"serve_points":100,"first_in":60,"first_won":45,
     "second_won":20,"aces":7,"double_faults":4,"bp_converted":3,"bp_opportunities":5},
     "ESPN-player-b":{"serve_points":90,"first_in":50,"first_won":30,
     "second_won":20,"aces":3,"double_faults":7,"bp_converted":2,"bp_opportunities":6}}}]
```
Example only, not observed statistics. Run
`python -m tennis.technical_audit --reviewed-import reviewed.json --skip-probe`.
The separate `tennis/data/technical_evidence.json` is append-only by content
digest; never backdate. A conflicting count withholds the event. This is
a reviewed ingestion path, not automated scraping or an established live feed.

## Candidate model
TAS: standard completed-set game share against fixed expected game share
(logistic of 0.35 times the Elo difference), within the exact edition.
A minimum of two valid prior matches per player; shrink by four pseudo
matches, cap at +/-40 Elo. This proxy is a hypothesis, not an estimated
game-level probability model; set scores do not measure actual court speed.
The technical CTL reports first serve in/won, second serve won (double
faults included in attempts), ace/DF rates, total serve and return points,
BP converted/saved. Serve and return relative to the relevant tour/surface
pool, exponentially weighted 60-day half-life / 180-day window; at least
five matches and 200 effective points per player and metric. Shrink with
200 pseudo points; cap combined matchup at +/-60 Elo. Do not add the
component metrics as independent votes. A full point-level opponent-adjusted
serve/return estimator and real court speed are future research tasks.
Metadata uses the existing edition-specific registry, unknown stays unknown.

## Validation
2024 warmup; daily historical cutoffs in 2025 and 2026 with 48h start-time
embargo. These are retrospective proxies, not proof of historical timing.
TAS vs BASE on same matches only. Strict observed-time replay uses archived
availability before day cutoff, assesses TAS/technical/joint individually
and common cohort; actual predictions still require a prospective archive.
Brier, log loss, accuracy and reliability bins; counts always reported.
Do not tune on 2026. No adoption on a single season or a small cohort:
require a genuinely independent season, positive paired Brier and log-loss
improvements, reliability, uncertainty intervals, and ablations versus
hierarchical surface challenger and BASE. The fixed scale / prior are
predeclared hypotheses, not fitted values. No claim that CTL is operational
if the source probe returns no stats. Verdict: experiment only.
