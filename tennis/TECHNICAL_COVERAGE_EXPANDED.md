# PR 680 — coverage expansion and technical validation readiness

No model promotion or operational forecast. BASE, CTL, TAS and dashboard
are unchanged. This audit deliberately publishes only aggregate counts.

## New sources and provenance

- TennisMyLife documented ATP qualifying files:
  https://stats.tennismylife.org/tennis-match-database (2024, 2025, 2026).
  Noncommercial **coverage testing only**, separate from licensed source.
  No WTA qualifying CSV is listed on that page; WTA 125 gaps remain visible.
  The source is not cleared for commercial model use.
- TennisDataset.com and TennisAPI.dev, published by Cito-GG:
  https://github.com/Cito-GG/tennis-dataset/tree/db3d699191f4c19e03c73335499bf78cd8ade811
  exact revision `db3d699191f4c19e03c73335499bf78cd8ade811`;
  LICENSE states CC BY 4.0 for this repository, including commercial reuse
  with attribution. The published 30-day sample is not perpetual access to
  the paid historical/real-time API. Only the match and match-stats sample
  files are read. The pinned source is reproducible; no claim of new daily
  updates or of an ongoing free full feed. Capture time is the actual fetch
  time, not the match date. No odds, vendor Elo, market probability or rank
  fields are retained as features.
- TennisData.App is a separate candidate for long historical WTA/Challenger
  coverage; use only legitimately downloaded CSVs or its authorized API:
  https://tennisdata.app/downloads/ and https://tennisdata.app/terms/.
  Free file count schema still needs confirmation. Do not automate around
  browser security checks, redistribute raw data, or assume rate availability.

## Linkage rules and coverage

The prior PR uses winner-oriented scores, exact accent/case/punctuation
normalized names, source week plus -2/+21 day window, known surface,
reciprocal IDs and three-match edition consensus. The same guard applies
here. Qualifying files must match explicit ESPN qualifying round labels
(not quarterfinal QF or unspecific rounds). Cito actual match dates tighten
the window to +/-1 day. Its two tables require unique match ID, identical
tour/date/player IDs, names, and surface before validating exact counts.
No guessing of fractions or denominators. No merging duplicate rows.

Check reciprocal TennisMyLife IDs across main/qualifying files within each
tour/year and withhold conflicting IDs. Check conflicting non-null counts
on overlapping same-match sources; never prefer one silently. Keep source
rights separate. Report separate TML main and combined coverage, Cito licensed
coverage, qualifying and licensed incremental matches, union minus conflict,
and segments by verified tour level, qualifying/other/unknown round and
surface. Unknown stays unknown. All crosswalk matches remain provisional
until exact identities reviewed across seasons and accepted into the ledger.
Aggregate rights-separated counts are **not** combined training evidence.

## Validation gate

1. Review crosswalk with official match IDs and reconcile disagreement.
2. Only ingest sources permitted for intended model use into an append-only
   ledger with source revision/hash, review status and real acquisition UTC.
   Backfills of technical box scores cannot create historical observation.
3. Require both players to satisfy CTL's minimum effective points and matches;
   compare identical ATP/WTA cohorts, report coverage by level/surface.
4. Freeze hyperparameters before the independent prospective window. Compare
   BASE, hierarchical-surface, TAS, CTL and joint on same matches; Brier,
   log loss, reliability and paired uncertainty. Keep restricted research
   data out of commercial or operational model runs.
5. If no independent season and prospective evidence, report experiment only.

The workflow is read-only. It uploads aggregate JSON even on source failure.
Strict historical technical matches = 0, no fake retrospective backtest.
The Cito free sample is valuable for acquiring licensed counts but only a
limited snapshot. No claims of full WTA coverage or continuous free feed.
