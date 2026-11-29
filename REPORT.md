# India College Data Intelligence: run report

Generated 2026-11-29 19:27 UTC.

## Totals

| Metric | Value |
|---|---|
| Canonical institutions | 75,973 |
| Claims (all, incl. history) | 1,839,672 |
| Claims with status `active` | 1,833,298 |
| Claims with status `rejected` | 4,438 |
| Claims with status `superseded` | 1,936 |
| Raw documents stored (content-addressed) | 7,307 (278.7 MB) |
| Fetch outcome `changed` | 3 |
| Fetch outcome `error` | 15 |
| Fetch outcome `new` | 7,304 |
| Fetch outcome `not_modified` | 11 |
| Export `claims_resolved` rows | 1,829,695 |
| Export `nirf_rankings` rows | 11,920 |
| Export `placements` rows | 174,787 |
| Export `mbbs_seats` rows | 840 |
| Export `cutoffs` rows | 371,794 |
| Export `course_intake` rows | 160,344 |
| Export `accreditations` rows | 13,073 |
| Export `identifiers` rows | 92,337 |
| Export `match_review_queue` rows | 7,376 |
| Export `change_events` rows | 1,596 |
| Export `conflicts` rows | 0 |

## Claims by source

| Source | Tier | Institutions | Claims |
|---|---|---|---|
| nirf_data | 2 | 912 | 720,091 |
| mhtcet | 3 | 404 | 362,254 |
| aishe_mirror | 3 | 70,011 | 350,049 |
| nirf | 2 | 11,132 | 335,551 |
| josaa | 3 | 128 | 33,946 |
| nba | 2 | 1,802 | 13,143 |
| pmvl | 1 | 1,529 | 12,337 |
| nmc_seat_matrix | 2 | 840 | 5,937 |
| ugc | 1 | 1,861 | 5,601 |
| derived | 4 | 763 | 763 |

## Coverage (share of canonical institutions with a resolved value)

| Field | Institutions | Coverage |
|---|---|---|
| AISHE code (canonical key) | 70,045 | 92.2% |
| State | 75,632 | 99.6% |
| City | 75,339 | 99.2% |
| Management | 2,249 | 3.0% |
| Any NIRF participation | 11,092 | 14.6% |
| NIRF institute ID | 1,037 | 1.4% |
| MBBS seats (NMC 2026-27) | 840 | 1.1% |
| Median salary (NIRF, self-reported) | 878 | 1.2% |
| Student strength (NIRF) | 837 | 1.1% |
| Faculty count (NIRF) | 702 | 0.9% |
| PM-Vidyalaxmi QHEI category | 1,434 | 1.9% |
| District | 69,983 | 92.1% |
| Maharashtra CET institute code | 403 | 0.5% |
| Any admission cutoff (JoSAA / MHT-CET) | 531 | 0.7% |
| JoSAA opening/closing ranks (2023-25) | 128 | 0.2% |
| NBA: currently accredited programme(s) | 1,116 | 1.5% |
| UGC autonomous college (2026 list) | 1,837 | 2.4% |
| Course-level intake (MHT-CET 2026) | 380 | 0.5% |
| Establishment year | 0 | 0.0% |

## Entity resolution

| Match method | Identifiers |
|---|---|
| seed | 76,280 |
| fuzzy_auto | 15,114 |
| hard_key | 943 |
| pending human review (`match_review_queue.csv`) | 7,376 |

## Coverage by state (top 15)

| State | Institutions | with AISHE code | in NIRF | with median salary |
|---|---|---|---|---|
| Uttar Pradesh | 12,968 | 12,734 | 513 | 48 |
| Maharashtra | 10,410 | 8,829 | 1,958 | 97 |
| Karnataka | 7,266 | 6,823 | 858 | 87 |
| Rajasthan | 5,619 | 5,500 | 328 | 23 |
| Tamil Nadu | 4,586 | 4,079 | 1,215 | 155 |
| Madhya Pradesh | 4,379 | 4,079 | 782 | 19 |
| Gujarat | 3,973 | 3,711 | 719 | 34 |
| Andhra Pradesh | 3,813 | 3,251 | 1,057 | 43 |
| Telangana | 3,034 | 2,771 | 415 | 36 |
| West Bengal | 2,668 | 2,545 | 477 | 41 |
| Odisha | 2,498 | 2,400 | 145 | 19 |
| Kerala | 2,479 | 2,256 | 524 | 58 |
| Bihar | 1,816 | 1,746 | 263 | 8 |
| Haryana | 1,741 | 1,599 | 331 | 26 |
| Punjab | 1,541 | 1,471 | 191 | 27 |

_Grounding failures are dropped before insert (counted in pipeline logs)._

## Quality audit

**Evidence re-verification** (random served claims; raw value must occur in the cited stored document):

| Source | Sampled | Verified | Rate |
|---|---|---|---|
| aishe_mirror | 150 | 150 | 100.0% |
| josaa | 150 | 150 | 100.0% |
| mhtcet | 150 | 150 | 100.0% |
| nba | 150 | 150 | 100.0% |
| nirf | 150 | 148 | 98.7% |
| nirf_data | 150 | 150 | 100.0% |
| nmc_seat_matrix | 150 | 150 | 100.0% |
| pmvl | 150 | 150 | 100.0% |
| ugc | 150 | 147 | 98.0% |

**Cross-source corroboration** (independent sources about the same institution):

| Check | Pairs | Exact | Within 20% | Note |
|---|---|---|---|---|
| MHT-CET 2026-27 FE intake vs NIRF UG-4yr sanctioned intake (latest) | 9 | 22% | 33% | years differ (NIRF lags ~2-3 yrs); large gaps flag mis-matches or intake growth |
| NMC 2026-27 MBBS seats vs NIRF Medical UG sanctioned intake (latest) | 20 | 80% | 90% | seat increases since NIRF's data year explain most gaps |

**Entity integrity:** institutions holding two different values of a unique key (AISHE / NMC / NIRF institution / MHT-CET / JoSAA code): **0** (must be 0).

