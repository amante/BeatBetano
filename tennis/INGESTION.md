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

## Surface + CTL challenger (PR 675)

This shadow leaves the general Elo v2 probabilities unchanged. The daily pipeline
archives each candidate in `source_model_output.surface_ctl_shadow` and exposes
research diagnostics in forecast_status. It is not a certified or separately
served predictor; a later PR must connect presentation and the prospective
paired settlement ledger. No bookmaker inputs, automatic promotion, or changes
to other sports.

- Surface evidence: exact ESPN tournament name, circuit and edition-year ID,
  matched to a small manually sourced official ATP/WTA/ITF catalog. Indoor/outdoor
  hard are pooled here; unknown or ambiguous editions are never imputed. The
  source URLs and knowledge timestamp are retained. Coverage is partial by
  design; the workflow's unmapped editions list drives additional review.
- Surface Elo: K=24; shrink per-player surface rating toward overall Elo with
  n/(n+12); at least five verified same-surface matches per player.
- CTL: weighted residual of match outcomes versus the chronological overall
  Elo replay's pre-update expectation, 180-day window, half-life 60 days, eight
  pseudo-observations, bounded residual and fixed 160 Elo-point scale. At least
  five recent matches per player. These are unfit research hyperparameters.
  Historical opponent expectations are reconstructed, not actual archived
  pregame predictions. ATP and WTA remain isolated.
- BASE / surface-only / CTL-only / combined: separate ablations. Combined is
  unavailable if either component lacks evidence. Probabilities remain raw,
  not calibrated. Compare Brier, log loss, reliability and accuracy on paired
  samples and a four-way common sample, separately by tour.
- Strict walk-forward: train on observed final evidence before UTC matchday.
  The 28,555 retrospectively imported rows cannot prove prior historical
  availability: no retroactively scored predictions or invented settlement
  timestamps. The acquired metadata is also restricted to the recorded
  verification timestamp. A zero retrospective sample is expected until
  real chronological observations exist.
- Independent evidence and data rights: official tournament pages/calendars
  are used for individual surface facts. Bulk external datasets and athlete
  crosswalks are not imported; source terms and independent coverage still
  need review. No claim that the 16 ESPN parsing incidents are repaired.
- Run Tennis surface Elo and CTL research to obtain a JSON artifact containing
  actual coverage, unmapped editions, paired metrics and the explicit
  experimental verdict. Use stable independent seasons and prospective
  evaluation before any calibration or promotion.


## Edition enrichment (PR 676)

The expanded `surface_editions.py` registry is a versioned, offline crosswalk
of circuit + edition year + reviewed ESPN display name. The ATP official
calendars (2024–27), WTA official 2026 calendar and individual WTA/ITF pages are
primary evidence. Archived year-specific WTA Tour and WTA 125 summaries,
Perfect Tennis's 2024 calendar, and Tennis Majors' 2027 schedule provide an
explicit secondary tier. URLs and conservative first-observed timestamps are
stored with the resolved metadata. No external scraping during daily runs.
Unknown aliases, seasons, conflicting surfaces and misleading labels (notably
the ESPN "FAGE WTA Finals Indian Wells" entries) remain unresolved. Court
setting is the scheduled tournament setting, not the actual match roof state;
unverified settings remain null. For example, Linz 2026 was indoor clay
rather than the prior indoor hard. WTA 125 is explicitly represented; future
125 calendars are incomplete and require maintenance.

Coverage is reported per tour with observed surface counts, source tiers,
court settings, unmatched editions and a 95% per-tour data-quality target.
A coverage target is not a model promotion threshold. The earlier 675
artifact supports a preliminary alias-level projection above 99% but the
workflow must measure the entire current history; it does not prove accuracy
of every identity or result. BASE code, inputs and probabilities are unchanged.
The challenger uses surface as before; indoor/outdoor is captured as metadata,
not a new performance coefficient.

### Historical diagnostic versus strict validation

The same workflow produces two distinct reports:
- Strict observed-time replay: original real availability gates, no fabricated
  timestamps, and only truly visible records before the matchday.
- `retrospective_research`: 2024 warmup, fixed parameters, 2025 and 2026
  separated, weekly Monday UTC cutoffs and a strict 48-hour start-time embargo
  for training. Metadata and outcomes are taken from the current archive;
  true settlement/availability in the past is not known. This is a diagnostic
  under a stated lag assumption, not a verified point-in-time backtest.
  No retrospective forecast is published or used as a prospective result.
  Each candidate is compared against BASE on exactly the same outcomes, and
  a four-way common cohort supports ablations. Report Brier, log loss,
  accuracy and reliability; no fitting to these evaluation years or automatic
  promotion. Qualifiers, WTA 125 and unusual formats are not yet modeled
  separately; segment analysis and mature prospective evaluation remain
  necessary before adoption.
