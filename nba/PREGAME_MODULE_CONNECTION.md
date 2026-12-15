# NBA pregame model: connection audit

This document describes the current production path and separates it from research candidates. A captured field is not automatically a model input, and a candidate change is not a validated improvement.

## Forecast layers

| Layer | Current role | What reaches the probability |
|---|---|---|
| Base | Frozen statistical hybrid selected from Elo/Challenger by guardrails. Published and scored as the official Base. | No bookmaker odds; frozen after pregame emission. |
| Experimental | Separate challenger built from evidence available before tipoff. | Injury/availability, player matchups, and travel may alter its candidate probability when their own gates pass. Never replaces Base. |
| Descriptive | Context and player prop projections. | Does not change win probability. |

## Module connection map

| Module | Captured / connected | Effect on Experimental | Remaining gate |
|---|---|---|---|
| NBA injury report | Official PDF when reachable; CBS, ESPN and RotoWire are reconciled as separate non-official claims to roster identities. | OUT claims can enter the injury scenario with historical production and replacement minutes. | Incomplete history blocks individual estimates. Conflicts remain unresolved. Provider claims never become official statuses. |
| Availability and minutes | Historical rotation, teammate absences, and replacement production are assembled point-in-time. | Alters the injury candidate when required players and minutes are covered. | Requires complete identities, prior player history and a feasible 240-minute allocation. |
| RotoWire starting five | Expected five captured with source, status and time; roster reconciliation is separate. | Starter role weights can change minute allocation inside an eligible injury scenario; lineup-based matchup assignments can enter the matchup candidate. | Projected is not confirmed. A lineup by itself has no independently validated team-win coefficient. |
| Player matchups | Historical NBA matchup observations plus today’s projected positional assignments. | Can change the Experimental when a bounded matchup candidate passes its evidence checks. | Today’s defender assignment is estimated by position, not confirmed. |
| Rest and travel | Schedule-derived rest, prior venue, approximate distance and time-zone change. | Can change Experimental only when the chronological travel evaluation allows the candidate. | Distance is approximate; no actual flight or game-end time. |
| Player PTS/REB/AST and props | Descriptive player projections and game-by-game history. | No effect on win probability. | Requires separate prop outcome validation before describing probabilities. |
| RotoWire market | Display-only ML, spread and total context. | No effect. | Never an input or anchor for the sporting forecast. |
| Advanced player impact | Schema and feature research exist; an authorized, reliable automated feed is not connected. | No effect. | Need dated player/team impact data with reliable IDs and lawful access. |

## Injury-status play rates

The prospective ledger preserves pregame claims and later joins them to player boxscores. The latest published summary audited on 2026-12-15 has 42 CBS questionable observations and 51 ESPN questionable observations, but no settled RotoWire cohort yet. Official NBA questionable coverage is only 3 observations. These are descriptive rates with wide uncertainty; they are not currently availability weights. Questionable/doubtful combinations remain conditional, unweighted scenarios.

Do not infer a player-specific chance to play from the status label alone. Add source-specific experimental weights only after the prospective cohort has adequate coverage and an explicit calibration/holdout rule. No new injury URL is needed now: RotoWire capture is connected and must accumulate settled observations.

## Priority order

1. Preserve and settle RotoWire pregame statuses; then evaluate source-specific play-rate calibration before weighting uncertain-player scenarios.
2. Measure how often lineup, minutes, matchup and travel evidence is captured, enters the Experimental, and moves its probability. Keep stage-level deltas separate from individual-module attribution.
3. Identify and connect a dated, authorized advanced-impact dataset. Until then, report that specific evidence gap rather than filling it with a proxy.
4. Compare Base and Experimental chronologically with Brier, log loss and calibration on untouched future data. No promotion from a single slate.
5. Keep the main PULSO row compact: Base, Experimental, delta and short state; place module details and provenance in a collapsed audit section.

## Definitions

- **Captured:** source data was collected and tied to a pregame fixture.
- **Entered Experimental:** a field was accepted by a candidate stage.
- **Changed Experimental:** that stage changed its probability.
- **Validated:** prospective/holdout evidence supports the candidate; this is not implied by successful execution or a non-zero delta.
- **Base:** the published statistical probability; never overwritten by these research changes.
