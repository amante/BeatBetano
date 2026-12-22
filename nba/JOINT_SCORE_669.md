# NBA audit 669 — joint outcome shadow benchmark

The final-issue #668 paired efficiency projections feed a single reproducible
score-path simulation (12,000 draws, seed derived from fixture ID and method).
The candidate is archived inside the sealed module context and carried into
PULSO JSON as `joint_score_research`. It does not overwrite frozen Hybrid BASE,
the existing injury/matchup/travel research candidate, or the empirical
conditional rotation path. It is not a recommended probability or ticket.

Regulation uses the two projected possession counts with common rounding and
alternating scoring opportunities distributed across four quarters. Ties run
additional five-minute overtime periods. ML, first-passage +20 per team, either
and both teams reaching +20, and win-and-+20 are counted from the same draws.
Home and away +20 are not complements. DUAL balance is at most six percentage
points; this is only necessary, never sufficient.

**Limitations:** maximum-entropy scoring support 0–4 is a synthetic reference,
not observed shot/run frequencies. The model lacks empirical pace dispersion,
within-game lineup switches, score-state/clock effects, home advantage beyond
input data, end-game fouling and validated scoring correlation. Per-possession
scoring draws are conditionally independent, not an empirical transition model.
Monte Carlo standard error measures simulation noise only, not model error.
The empirical block bootstrap in score_path.py remains separate; do not promote
or pool these estimates without an out-of-sample comparison. Missing or invalid
paired input or simulation finishing after tipoff returns unavailable, not 50%.
No market input. DUAL does not authorize either ticket.

Validation before adoption (#670): store immutable snapshot-linked candidates
before tipoff; compare paired ML Brier/log loss/reliability against frozen BASE,
existing sporting candidate and empirical path on identical fixtures. Evaluate
+20 independently using verified full game play-by-play (including overtime)
and report coverage, Brier/log loss, observed vs predicted, uncertainty and
joint event consistency. Separate seasons and walk forward; evaluate effects of
distribution choice, empirical blocks, home advantage, pace dispersion and
rotation as ablations. Require independent-season improvement and check
calibration in the DUAL band. No tuning from the evaluation dataset.
