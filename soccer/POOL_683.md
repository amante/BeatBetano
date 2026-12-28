# PR 683 — approved 38-competition soccer pool

The user authorized 38 competitions: 18 European top divisions, Championship as
the **only** second division, 10 Americas top divisions, five international cups,
and four Asia-Pacific top divisions. See soccer/competitions.py for exact slugs.
The original eight calendar feeds and their labels remain. No predictions are
introduced for the added leagues. The EPL BASE is unchanged and not certified.
Spain's second division, 2. Bundesliga, Serie B and Ligue 2 are excluded.

## Source and identity gates

ESPN remains the existing primary scoreboard provider. The new league codes
are candidate mappings until the provider returns the exact slug in its league
metadata. An empty response with verified identity is not equivalent to an
unreachable/unknown source. Wrong or missing metadata, malformed events and
possibly truncated responses mark the competition partial. A conflicting
provider event identity is quarantined, not merged across leagues. Successful
partial data from other competitions remains usable. No odds are retained.

The collector uses at most four concurrent soccer requests; yesterday/today
share the overlapping date cache. Each requested Chile date has 38 explicitly
reported coverage states. PULSO displays verified response coverage, not
historical completeness. Observation timestamps are capture times, not official
settlement times; PR684 will introduce strict training and final-result lineage.

The read-only source audit checks each configured slug against a recent 30-day
scoreboard window. Its artifact records source state and count, including empty,
partial and unavailable responses. It does not assert continuous availability,
a complete season, permission for new use or predictive certification.

## Historical candidates and next step

- OpenFootball JSON: https://github.com/openfootball/football.json (CC0).
  2025-26 files exist for major European leagues, Championship, Portugal,
  Netherlands, Belgium, Turkey, Scotland, Austria and Greece.
- https://github.com/openfootball/south-america and
  https://github.com/openfootball/world for some Americas leagues.
- https://github.com/openfootball/champions-league for European cup research.
- https://github.com/schochastics/football-data (ODC attribution), historical
  result research through 2023, not a source of live data. Verify league/season,
  identity, scoring format, rights and completeness before incorporation.
- ESPN slug discovery reference (unofficial):
  https://github.com/0xShakhawat/ESPN-API/blob/main/docs/sports/soccer.md
  The live audit is authoritative for response identity, not this list.

Missing or unverified feeds remain in the approved registry and are shown as
unavailable; they must not be treated as zero matches or substituted by an
unmapped source. Additional data-provider fallback requires verified IDs and
permissions in PR684. No new predictor is enabled; no coefficient changes.
