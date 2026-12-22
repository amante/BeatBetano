# NBA — player/rotation audit and shadow candidate (PR 667)

## Correctness repairs

- Historical minutes count distinct player-games, exclude undated or late
  observations and conflicting duplicates. Current roster/status and scenario
  cutoffs use the actual issue time, not merely tipoff. The separate create-only
  availability capture uses its own explicit observation cutoff via
  `resolve_observation` for descriptive evidence collected after the seed;
  the forecast path uses `resolve` and cannot backdate those observations.
  The 2026-11-04 archive is replayed at its recorded capture time, not rewritten.
- Existing injury research allocator excludes players no longer in the current
  roster, respects individual regulation caps, and does not modify the input
  rotation rows. A known OUT with no quantifiable history blocks the combined
  injury adjustment rather than silently receiving replacement minutes.
- Production loss and gain use the *same* capped counterfactual allocation:
  each signed minute delta times the player's rate. Scoring rate is total
  points divided by the minutes of the very same valid scoring observations,
  not independent averages with differing sample coverage. This eliminates a
  spurious net improvement/loss when all players have identical rates.
  Non-scoring fields are descriptive; they are not additional ML multipliers.
- These calculation repairs can change the existing **experimental injury**
  adjustment. Frozen BASE and historical forecast artifacts are unchanged.

## Shadow candidate

The daily pregame module bundle emits a distinct, hash-linked
`rotation_role_candidate_667` supporting module (not an ML adjustment).
Uses existing current ESPN roster, selected lineup cascade (NBA/team official
when available, RotoWire/ESPN and existing fallback providers), reconciled
injury claims and dated ESPN individual boxscores. No new paid/market feed.
Never equate a projected lineup or unreported injury status with availability.

For each fixture/team, join exact roster IDs to distinct prior final-game
records by team and game ID. 3+ recent appearances required; last 5 are the
generic baseline. Role-specific minutes from last 15 appearances are shrunk
to generic with strength 3, at least two observed starts/nonstarts. This is
a fixed research heuristic, not a fitted hyperparameter. If the source
lineup is conflicted, late, incomplete or includes a verified OUT, fall back
to generic role. All allocations share 240 regulation minutes and 48-minute
maximum, or a lower source cap. Minutes are not a feasible substitution
schedule; position feasibility and OT are not modeled.

Report three paired counterfactuals: all-roster available generic weights,
availability-only (verified OUT removed, all unknowns explicitly assumed
available), and role-conditioned weights under that same scenario. All three
are research scenarios. Missing available history blocks allocation, missing OUT
history can leave conditional allocation available but blocks paired delta.
Report exact unknown IDs, evidence gaps, player production proxies, and signed
availability/role/combined changes; never add the combined and components.
Raw boxscore rates are not adjusted on/off, causal impact, or matchup defense.
No new shadow delta enters ML, player props or +20. The previous experimental
adjustment and this shadow comparison are distinct; no double application.

## Validation before adoption

Record the three variants and actual pregame capture times, lineups, roster,
reports and original forecast hashes daily. Evaluate on the same settled
fixtures, separately by confirmed/projected/unavailable lineup, OUT burden,
trades, returns and short rest. For minutes use player/team MAE, RMSE, signed
bias, coverage, starters/bench and regulation versus overtime separately;
compare with the last-five baseline under the same status information.
For output proxies use player and team residuals; test role-only and
availability-only ablation as paired comparisons. A probability mapping
would require an independently fitted, chronological training window with
Brier/log loss, reliability and paired uncertainty on later untouched seasons.
Keep shadow-only until that gate passes. No retrospective reconstruction of
unknown pregame lineup/availability evidence. Existing files may lack capture
timestamps; recapture going forward rather than filling them with hindsight.

Evidence: implementation and regression tests, not measured predictive gain.
Verdict: adopt correctness repairs; experiment with the shadow model.
