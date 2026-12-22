# NBA audit 670: prospective tracking protocol

## Cohort and data integrity
Only future PULSO emissions carrying a sealed tracking issue are eligible; no
reconstruction of legacy runs. The record is created after model calculation,
before archive upload, with a runner UTC timestamp. A publication timestamp is
not proof of when a Pages deployment became visible. Each issue replays against
its same-run frozen snapshot and probability trace. The first eligible issue per
game is retained even if later injury reports or score-path availability improve.
All repeat games are excluded; identity conflicts are quarantined. No odds input.

Daily job at 13:45 UTC collects completed regular-season scoreboard outcomes using
the existing ESPN adapter. A separate existing pregame dispatch is scheduled at
14:00 UTC (Oct–Apr, New York scoreboard date). Manual runs remain available.
PBP is independently retrieved only for fixtures with a synthetic +20 forecast
and missing verified path (max 24 attempts per run); scoreboard lookups have a
10-date cap. Missing/failed observations are recorded and retried. The strict
PBP path requires clock/period coverage, monotone score increments, and exact
final scoreboard agreement, including overtime. This rejects corrected or
unusual score sequences conservatively; it does not prove every score change
was observed. Coverage is visible and not filled. Previously sealed results
are not silently overwritten; archive conflicts are excluded. The old
single-slate postmortem can continue for diagnostics.

## Evaluation and calibration
- Compare BASE (frozen statistical hybrid), existing sporting candidate, and
  #669 synthetic joint ML candidate on paired unique fixtures. Show active
  sporting adjustment subset and common three-model cohort. Stage-combination
  segments are descriptive, not causal ablations.
- Brier uses raw probabilities. Log loss uses fixed epsilon 1e-6 clipping for
  Monte Carlo boundary estimates, applied uniformly. Reliability uses 10 fixed
  bins and Wilson intervals. Calendar grouping in Santiago, season separation
  and week-cluster paired bootstrap (at least four weeks) are reported.
- Joint +20 events use strict observed score paths, separate denominators and
  both/either/win-and-lead outcomes. No BASE +20 probability is fabricated.
  A Beta(1,1)-smoothed past frequency reference starts after 30 verified events
  available before issue in that season, evaluated only on common games.
- DUAL includes only a descriptive ML calibration segment for ≤6 pp; no ticket
  authorization, no claim that this is sufficient.
- A fixed ridge-penalized intercept recalibration (penalty 20, at least 100
  same-season previously observed outcomes) is replayed chronologically for
  each model. Only outcome capture timestamps strictly earlier than issue are
  allowed. Raw vs recalibrated metrics use the same later fixtures. This is a
  replay, not an archived issued calibrated prediction and not an adaptive
  production update.

## Decision protocol
Keep all changes experimental and report daily. Before considering promotion,
require at least 200 paired games and 90% candidate coverage per evaluation
season, improvement on both Brier and log loss on an untouched independent
season, and positive week-cluster uncertainty bounds for both gains. These
thresholds are a proposed conservative protocol, not validated empirical
thresholds. Evaluate other seasons, reliability by probability/coverage segment,
specific failure cases, empirical block paths versus synthetic paths and
predeclared single-module ablations before a structural decision. Calibration
replay does not certify the BASE or challenger. No automatic promotion.
