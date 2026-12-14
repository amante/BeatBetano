## NHL current-season incremental data

Only the active NHL season was queried. Historical seasons were not downloaded.
**Baseline:** previous snapshot restored

| Report | Current rows | Added | Changed | Missing in latest |
|---|---:|---:|---:|---:|
| skater/summary | 809 | 50 | 207 | 12 |
| goalie/summary | 81 | 0 | 12 | 0 |
| team/summary | 32 | 0 | 15 | 0 |

The source returns cumulative season totals; three current-season reports are refreshed, while the delta is computed locally.
Missing from latest does not imply a trade, injury or departure without separate verification.
