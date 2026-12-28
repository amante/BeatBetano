# Technical tennis source coverage — PR 679

ESPN remains the canonical fixture/result/identity source. PR 678's live
source probe (2026-10-28) returned 82 ATP and 207 WTA normal finals but
no individual statistics. Do not infer serve stats from set results.

## Source priority and permitted scope (review 2026-12-28)

- Reviewed official ATP/WTA match-level stats: PR 678's existing manual
  evidence intake remains the first priority. No undocumented automated
  ATP/WTA scraping or access-control bypass.
- TennisMyLife: https://stats.tennismylife.org/tennis-match-database
  publishes explicit downloads and a data dictionary including both
  players' serve point counts, first/second serve points won, ace/DF counts,
  BP saved/faced. Public terms only authorize personal, educational and
  non-commercial research; third-party rights may also apply. WTA reliability
  is stated to be less established than ATP. This PR performs a limited
  noncommercial **coverage audit**, not training or operational prediction.
  It processes the 2024–26 annual ATP and WTA main-tour CSVs in memory,
  uploads aggregate counts/digests only and never stores raw rows or identities
  in the repository, dashboard or artifacts. Written permission and review
  of intended use are needed before commercial integration.
- TennisData.App: https://tennisdata.app/downloads/ and
  https://tennisdata.app/terms/ permit downloaded data for original ML
  research/analysis, including commercial original outputs, but prohibit
  automatic scraping outside authorized API plans and raw redistribution.
  Free CSV downloads require browser security verification; whether the free
  files contain **all exact count denominators** remains unverified. Evaluate
  lawfully downloaded files locally before building a parser; do not bypass
  the verification or assume percentages are counts.
- Live Tennis API: https://livetennisapi.com/pricing and
  https://huggingface.co/datasets/livetennisapi/tennis-point-by-point.
  Free key history reads are limited (20 monthly); the public sample is
  CC BY-NC 4.0. Scores/server do not establish first vs second serve, ace or
  double fault. Candidate for separately licensed point-level research,
  not a substitute for exact box-score counts.
- Cito: https://tennisapi.dev/tennis-stats-api/ advertises the box-score
  endpoint with the Pro tier; free-plan availability is not established.
  No subscription or credentials created.

## Crosswalk methodology

Normalize accents/case/punctuation but never reorder tokens or fuzzy-match
names. Match winner and loser names, winner-oriented exact set score, tour
and tournament-week date window (-2 to +21 days; source week is NOT actual
match date). Reject known surface conflicts. Reject duplicate matches,
nonstandard results, invalid counts, nonreciprocal ID joins, and tournament
edition mappings without at least three mutually consistent matches.
The resulting crosswalk remains a *provisional research candidate*:
rounds and provider IDs must be reviewed before entry into the exact-ID
ledger. No source record may synthesize ESPN timestamps or replace existing
history. Empty fields remain unavailable. BP conversion = opponent's
BP faced minus opponent's BP saved; BP opportunities = opponent BP faced.
Only exact count fields, no odds fields, are parsed for statistics.
Complete two-player denominators are counted metric by metric.

## Execution
The read-only workflow Tennis technical source coverage tests the parser
and downloads the six provider CSVs without a key, only for the bounded
coverage audit. Aggregate JSON gives per-tour/year source coverage,
candidate crosswalk count, matches with usable serve/return metrics,
surface breakdown, exclusion reasons, source SHA-256 and real retrieval UTC.
Manual dispatch repeats the audit for the same seasons.
Any unreachable/empty/schema-incompatible source fails the coverage job,
while publishing the aggregate failure report. There is no scheduled or
production job, no bulk raw artifact, and no change to BASE/challenger/TAS.
The dataset has no proven historical availability timestamps; strict
technical historical sample count is zero. Coverage is not model accuracy.
