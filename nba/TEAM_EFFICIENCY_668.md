# NBA — possession efficiency / Four Factors / fatigue audit (668)

## Correctness fixes and coverage

- The daily workflow now captures the recent team boxscores with a target of
  eight games per team (up to 200 distinct games) before filling the global
  sample; requests are bounded and parallel, and coverage/errors are retained.
  A versioned cache path recaptures missing duration and shooting counts
  rather than rewriting old immutable observations. Existing prepared
  archives remain valid but lack optional features and may require recapture.
- ESPN final team boxscores retain raw FGA, FTA, OREB, TOV, FGM, 3PM, FTM, DREB
  when actually exposed, and explicitly observed period/duration. A pair
  must reconcile against final fixture identity and scores and precede issue.
- ORtg = 100 * sum(points) / sum(own estimated possessions);
  DRtg = 100 * sum(opponent points) / sum(opponent estimated possessions).
  These are exposure-weighted rates, not equal-weight averages of game rates.
  Possession counts use FGA + 0.44*FTA - OREB + total TOV. This is an
  estimate, not an exact possession path. Net rating is the difference.
- Pace = 48 * sum(paired mean possessions) / sum(observed game minutes);
  overtime contributes 5 minutes per completed period. Require three valid
  duration pairs or leave pace null. Historical raw possessions per game
  are separately retained and never mislabeled regulation pace.
- The same expected game pace anchors both sides. The recent side-count
  imbalance is shrunken by n/(n+10) and capped at two possessions; the two
  projections conserve combined volume. This difference is a heuristic,
  not a validated possession model. PPP = mean(own ORtg, rival DRtg)/100;
  points = own projected possessions * PPP. Matchup audit reuses PPP rather
  than recalculating it from rounded/other denominators.

## Four Factors (fractions; no percentage scaling ambiguity)

| Factor | Numerator / denominator |
|---|---|
| eFG | (FGM + 0.5*3PM) / FGA |
| Turnover rate | total TOV / estimated offensive possessions |
| OREB% | OREB / (OREB + opponent DREB) |
| Free-throw attempt rate | FTA / FGA |

Valid numerator and denominator must come from the same observation. Each
factor has its own exposure count and at least three games; absent fields
remain null. The defensive side is the opponent's offense in paired games.
These are descriptive diagnostics, not additional points adjustments: ORtg
already incorporates shot, turnover, rebound and free-throw outcomes. The
alternative FTM/FGA formulation is not silently substituted for FTA/FGA.

Actual scoring possession percentage is distinct from PPP. The existing
verified normalized LiveData possession-path extractor now returns the fraction
of all offensive possessions with points > 0 (and allowed rate), including
turnovers in the denominator. It needs at least three reconciled final paths.
The automatic boxscore workflow still cannot infer this metric; incomplete
or unreconciled possession archives remain unavailable for it.

## Source hierarchy and publication

- Primary: current ESPN final paired team boxscores, lagged capture history.
- Secondary: NBA Stats official season aggregate, both teams from the same
  dated response, checked by franchise ID, capture cutoff, season and sample.
  It is a *separate* whole-pair scoring fallback when the recent ESPN pair
  lacks pace/ratings. Never combine ESPN rates and NBA season pace into an
  unlabeled pseudo-sample. The official fallback uses a shared regulation pace
  because it does not contain a side-count differential.
- Existing NBA LiveData final boxscore/path research remains independent;
  prior archived artifacts are not rewritten. The NBA Stats request uses
  prior US league dates and stamps successful response acquisition.
- Daily module bundle calculates the report once on the final issued snapshot
  and publishes it as `supporting_modules.team_efficiency_668`. The score
  audit and possession candidate consume that same artifact, including when
  part of the initial slate has started. No new ML stage is authorized.
- Public methodology: [NBA Stats glossary](https://www.nba.com/stats/help/glossary)
  and [NBA Stats FAQ](https://www.nba.com/stats/help/faq). Endpoints already
  in the repository are ESPN summary and NBA Stats leaguedashteamstats.

## Fatigue

The old live travel path appended future fixtures without season metadata,
resetting the historical state; later future rows could become prior venues.
Each forecast now uses only the same completed, deduplicated current-season
prefix. Reject future-dated observations when explicit timing is available.
Fit the existing travel experiment as a residual to the selected Hybrid
baseline (which can already use rest), with the same bounded delta in
holdout scoring and daily inference; do not add an independent rest bonus.
The gate requires both Brier and log loss to improve on the chronological
holdout, not evidence of independent prospective validity.

The `player_workload_668` shadow module reports verified appearance minutes
in the 48h/96h windows, including recorded games for former teams if captured;
no evidence is null, not zero fatigue. It is explicitly a partial sample,
without actual sleep/travel/conditioning or a causal load penalty.

## Adoption rules

Adopt the arithmetic and temporal repairs. Experiment with the projections,
Four Factors and player workload; no new stage changes ML in this PR. The
existing experimental travel gate may now produce an adjustment if it has
valid evidence and passes holdout; BASE remains untouched.

Freeze daily original observations and model version, compare paired common
cohorts against previous arithmetic and simple team averages. Evaluate
pace/points/margin MAE and signed bias, separately for regulation vs OT,
source fallback and injury burden. Test factor-only and fatigue-only
ablations before adding any feature to ML. Use chronological walk-forward,
Brier/log loss/reliability and paired uncertainty on untouched later seasons.
No claim of predictive gain from these synthetic regression tests.
