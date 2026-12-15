# NBA integrated model — baseline, research candidate, and validation

PULSO publishes two distinct layers:

1. **Base:** the frozen, odds-free Elo/Challenger/Hybrid probability selected by guardrails. It is the official probability used for prospective scoring.
2. **Experimental:** a separate research candidate. Source-backed injury and replacement scenarios, estimated positional matchups, and travel can adjust this candidate when their individual data and calculation gates pass.

The Base is never overwritten by an experimental adjustment. Market odds are display-only and never enter either sporting calculation.

## Data path

The daily workflow freezes a hash-linked pregame snapshot, collects supporting evidence, reconciles identities and timestamps, and publishes the module context alongside the probability trace. RotoWire projected lineups and its public NBA injury report are captured as provider evidence, not as official NBA confirmation. CBS, ESPN, RotoWire and the official league report remain distinct sources. Claims observed after tipoff or unresolved against the current roster must not become pregame inputs.

The following can affect the Experimental when their candidate artifacts pass their checks:

- Injury availability and historical replacement-minute/output scenario.
- Positional matchup scenario using historical matchup data and estimated current assignments.
- Travel/rest candidate when the chronological evaluation gate permits it.

A module can be captured without entering a candidate; it can enter a shared stage without having its own attributable delta; and a candidate change does not imply predictive improvement.

## What is not yet established

The separate integrated_model.json remains a stricter completeness gate. Its integrated_p_home stays null until all required sporting evidence and an independently validated impact model satisfy that contract. This is distinct from PULSO’s published Base and from the explicitly unvalidated Experimental candidate; a successful workflow is not proof of a complete production sporting-impact model.

The injury-status ledger currently reports descriptive source/status play rates, not calibrated player-availability weights. The latest published audit on 2026-12-15 does not yet contain a settled RotoWire cohort. RotoWire claims need to accumulate point-in-time captures and boxscore settlements before source-specific weights can be evaluated.

Advanced player-impact data with reliable player/team crosswalks, point-in-time timestamps and authorized access is not yet connected. Player props are descriptive and do not affect game winner probability. Lineup and matchup assignments remain projected/estimated unless independently confirmed.

## Promotion rule

Keep the Experimental separate until it improves on Base on untouched chronological data and passes calibration, coverage, robustness and independent review. Do not change coefficients in response to a single game or slate. A module's effect must be attributed to its stage when multiple modules share that stage.
