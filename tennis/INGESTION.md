# Tennis v2 ingestion and baseline

Daily and backfill use the same ESPN singles parser, with match IDs scoped by ATP/WTA.
The tournament identifier, match round and participant IDs are stored separately.
The feed exposes extraction issues and ignores doubles. Results of retirements, walkovers,
cancellations and conflicting completions cannot train Elo. A previously observed
identical final retains its initial availability timestamp. Historical data are stamped
with the actual first observed final as a conservative upper bound on settlement.
Historical import therefore supports future predictions; it cannot prove historical
point-in-time availability. Missing old timestamps are deliberately excluded.

## Operational verification

1. Run Tennis historical results backfill with dry_run enabled for 2026-07-01 through
   2026-07-14 (Wimbledon). Inspect ATP and WTA results by tournament and compare a
   sample including a singles draw, qualification, doubles, a retirement and match date.
   Diagnostics are uploaded to the run artifact. An empty calendar is distinct from
   a parse error; the output is not proof of coverage against official draws.
2. After checking coverage, run 2024-01-01 through 2026-12-22 with dry_run disabled
   (adjust end date to the latest finished day). The workflow shares concurrency
   with the five-sport daily publication to avoid racing history writes.
3. Run Five-sport daily fixtures and results on a day with upcoming singles.
   Verify a candidate Elo forecast only when both players have at least five distinct
   eligible matches captured before the cutoff. Inspect feed errors and exclusions.
4. If the ESPN range lacks coverage, compare independent public results (e.g. permitted
   archival CSVs or Open Tennis Data) by edition, match date and athlete identity before
   importing them. Cross-provider athlete joins, independent coverage verification, and
   automatic alternate-source ingestion remain follow-up tasks. Never join by names
   alone or fabricate historical timestamps.

No model weights, odds inputs, release approval or CTL/TAS code were changed.

## ESPN schema regression (2026-12-22)

Run 51157528574 failed with 955 missing-athlete-ID diagnostics. Live ESPN
payloads for 2026-06-10 through 2026-07-14 show the identifier in
`competitors[].id` and `competitors[].uid`, while `athlete` holds the name.
Both endpoints can contain both men's and women's draws. The parser now
validates the identity fields and selects the requested singles circuit
from the draw. A local live run of the original July 1–14 range recovered
433 normal completed singles (ATP 135, WTA 298), with no parser issues.
Coverage remains subject to independent draw reconciliation. Failed runs
also write the summary artifact and keep history unchanged.
