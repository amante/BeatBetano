# PR 681: frozen tennis integrated shadow

The actual PR 677 report (tennis-redesign-677.json) yielded the following
2025-only coefficients. The exact report and history hashes are in
`integrated_config_681.json`. 2026 was already examined, so it is not an
independent holdout. Select the same joint family for ATP and WTA, without
WTA125 interaction, not by optimizing 2026.

| Tour | Temperature | Surface offset multiplier | Conditional CTL weight |
| --- | ---: | ---: | ---: |
| ATP | 1.03125 | 0.0625 | 0 |
| WTA | 1.09375 | 0.0625 | 0 |

These fit slopes slightly sharpen probabilities, not a guaranteed correction
of overconfidence. The temperature was estimated on the complete 2025
surface/CTL cohort, so calibrated BASE and hierarchical estimates are
withheld outside the same feature eligibility definition. Raw existing BASE
remains unchanged and present as the reference. No odds are used.

## Runtime outputs (independent fields, not replacement)

- `base`: unchanged player Elo, checked against original source output.
- `base_calibrated`: frozen experimental 2025 temperature-only comparator.
- `hierarchical`: fitted joint model from PR677 (surface residual weight,
  conditional result CTL weight zero; WTA125 coefficient not enabled).
- `tas_only`: fixed same-edition game-share adaptation hypothesis from PR678.
- `integrated_available`: hierarchical prediction plus TAS logit adjustment
  when both players have sufficient same-edition prior results; otherwise
  explicitly labelled core-only. It is partial and unvalidated.
- `technical_only` and `full_integrated`: null. The newly located licensed Cito
  sample remains a provisional crosswalk, not the necessary exact-ID,
  permission-reviewed, point-in-time evidence. TennisMyLife has restricted
  usage and must not be incorporated into operational forecasts. No
  substitute or fabricated technical probability.

This is a research model, not a selection policy. The existing five-sport
pipeline calls the integrated attach independently of the legacy research
attach; failures preserve BASE and existing research. Source event shadow
fields flow into the existing source_model_output in immutable forecast
revisions (the daily publisher checks the original source event hash). No
change to publication selection, forecast release registry or dashboard.
The next PR must expose and settle these recorded shadows separately.

## Evaluation

The read-only workflow compares the frozen model in 2026 using the same
weekly Monday UTC/48h start embargo proxy as PR677. It reports per-variant
same-match BASE comparisons, Brier, log loss, reliability, accuracy and
weekly block intervals, plus the same-event TAS common cohort. TAS weekly
availability is deliberately limited; the daily alternative is PR678.
The model did not tune any weights on this diagnostic, but 2026 is not a
fresh holdout and actual historical timestamps were unavailable. The
technical full-model count is zero. The upcoming independent season must
track actual observed pregame revisions before any adoption; require same
matches, separate coverage, probability quality, failure modes, uncertainty,
stability and sufficient sample. No claims of independent validation.

Run `python -m tennis.integrated_shadow --history frontend/data/history.json`.
