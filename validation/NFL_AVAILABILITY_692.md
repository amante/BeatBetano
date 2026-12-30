# NFL 692 — Availability Delta and Starter Return Impact research

Experimental only. No change to Elo or PULSO, no odds input, no official
probability, no claim of causal or independently validated player effect.

## Evidence and boundaries
- nflverse schedules, PBP 2018–2024, PFR snaps, player ID crosswalk and archived
  injury reports 2020–2024. Official reference documentation:
  https://nflreadr.nflverse.com/articles/dictionary_snap_counts.html,
  https://nflreadr.nflverse.com/articles/dictionary_injuries.html,
  https://nflreadr.nflverse.com/reference/load_players.html.
- Require explicit timezone and latest nonconflicting report strictly before
  06:01 ET, the same cutoff as PR 691. Later pregame reports are not used. Injury
  report OUT is not a confirmed inactive. Unlisted, questionable, doubtful,
  conflicting and missing statuses are never treated as confirmed active. Since
  2025 the nflverse injury archive does not provide the same date_modified field;
  do not use those files retroactively. Future live capture should store
  actual reception timestamps and official inactives as distinct observations.
- PFR snap counts joined by game/team, GSIS/PFR crosswalk only, ambiguous IDs
  rejected (never join on player names). Require adequate coverage for both
  units and prior same-season team games. Actual current-game snaps, stats and
  outcomes are never predictors for that game. Snapshot availability of older
  PBP/snaps remains a date proxy, not verified publication chronology.
- Role categories QB, OL, EDGE (DE/EDGE), DT, LB (OLB remains ambiguous LB),
  CB, S, generic DB/DL, WR, TE, RB. A generic DB is not evidence of nickel,
  CB1/CB2, safety, man/zone, or a specific alignment. Role exposure is not
  position-adjusted individual ability. Explicitly report these unverified
  data gaps; keep them out of model until there is trustworthy role coverage.
- ESPN supplementary injury reports and the existing official-source
  reconciliation remain separate prospective inputs. For 2025+ depth charts,
  nflverse has timestamped snapshots; must validate roles and roster identity
  at forecast cutoff before connecting them. NGS and individual defensive/OL
  quality evidence are deferred, not inferred from snap share.

## Availability hypotheses
Recent exposure = player snap fraction over last eight same-franchise games
with usable snap coverage (zeros only on a covered game where absent).
Availability Delta for a reported OUT subtracts the exposure already embedded
in recent team performance, rather than a full-season healthy value.
Starter Return Impact is the positive gap between prior playing share and
recent share only if the previous report was OUT and the new report explicitly
says ACTIVE/AVAILABLE/CLEARED; no inference from absence from an injury list.
Uncertain exposure is separately modeled, not multiplied by invented availability
probabilities. Historical roles/replacements are prior-usage proxies; neither
is official. A backup candidate comes from the next observed depth group;
prevent assigning same reserve repeatedly. QB uses prior 8 appearances'
dropback EPA, shrunk by 40 pseudo dropbacks, requiring at least 20 observed
dropbacks for each QB. Missing quality remains explicit, not an assumed zero
difference. Other positions use participation only; no pressure attribution,
coverage grades, or individual replacement quality fabricated. Two exploratory
interactions: OL vs opponent front loss and CB/S joint exposure. No deterministic
point or probability haircut, no forced positive return impact.

## Paired validation
Compute PR691 strength features and prior-season EPA score distributions
before availability fitting. Evaluate only common eligible decisive outcomes
(ML conditional on no tie); keep raw Elo and EPA references, independently
chronologically fitted calibration-only baselines and additions: injury counts,
incremental exposure, exposure + QB quality + matchup. Logistic regularization
fixed C=0.1; no heldout parameter selection. Expanding years 2022, 2023, 2024
with minimum 150 train/100 test; missing coverage is reported, insufficient
folds do not imply improvement. Brier/log loss and reliability bins, raw and
calibrated comparison, role evidence, source hashes. No structural promotion
based on retrospective results. Full score distribution recalibration/prop
correlation remains PR694; no independent spread adjustment here.
