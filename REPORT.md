# India College Data Intelligence: run report

Generated 2026-11-29 18:25 UTC.

## Totals

| Metric | Value |
|---|---|
| Canonical institutions | 14,049 |
| Claims (all, incl. history) | 1,483,921 |
| Claims with status `active` | 1,477,586 |
| Claims with status `rejected` | 4,438 |
| Claims with status `superseded` | 1,897 |
| Raw documents stored (content-addressed) | 7,305 (266.8 MB) |
| Fetch outcome `changed` | 3 |
| Fetch outcome `error` | 15 |
| Fetch outcome `new` | 7,302 |
| Fetch outcome `not_modified` | 11 |
| Export `claims_resolved` rows | 1,476,131 |
| Export `nirf_rankings` rows | 11,920 |
| Export `placements` rows | 174,787 |
| Export `mbbs_seats` rows | 840 |
| Export `cutoffs` rows | 371,794 |
| Export `course_intake` rows | 160,344 |
| Export `accreditations` rows | 13,073 |
| Export `identifiers` rows | 21,923 |
| Export `match_review_queue` rows | 4,026 |
| Export `change_events` rows | 1,560 |
| Export `conflicts` rows | 0 |

## Claims by source

| Source | Tier | Institutions | Claims |
|---|---|---|---|
| nirf_data | 2 | 908 | 720,091 |
| mhtcet | 3 | 404 | 362,254 |
| nirf | 2 | 11,136 | 335,551 |
| josaa | 3 | 128 | 33,946 |
| nba | 2 | 1,802 | 13,143 |
| pmvl | 1 | 1,529 | 12,337 |
| nmc_seat_matrix | 2 | 840 | 5,937 |
| derived | 4 | 662 | 662 |

## Coverage (share of canonical institutions with a resolved value)

| Field | Institutions | Coverage |
|---|---|---|
| AISHE code (canonical key) | 1,529 | 10.9% |
| State | 13,607 | 96.9% |
| City | 12,444 | 88.6% |
| Management | 2,251 | 16.0% |
| Any NIRF participation | 11,097 | 79.0% |
| NIRF institute ID | 1,039 | 7.4% |
| MBBS seats (NMC 2026-27) | 840 | 6.0% |
| Median salary (NIRF, self-reported) | 878 | 6.2% |
| Student strength (NIRF) | 837 | 6.0% |
| Faculty count (NIRF) | 702 | 5.0% |
| PM-Vidyalaxmi QHEI category | 1,434 | 10.2% |
| District | 0 | 0.0% |
| Maharashtra CET institute code | 403 | 2.9% |
| Any admission cutoff (JoSAA / MHT-CET) | 531 | 3.8% |
| JoSAA opening/closing ranks (2023-25) | 128 | 0.9% |
| NBA: currently accredited programme(s) | 1,116 | 7.9% |
| Course-level intake (MHT-CET 2026) | 380 | 2.7% |
| Establishment year | 0 | 0.0% |

## Entity resolution

| Match method | Identifiers |
|---|---|
| seed | 14,315 |
| fuzzy_auto | 6,665 |
| hard_key | 943 |
| pending human review (`match_review_queue.csv`) | 4,026 |

## Coverage by state (top 15)

| State | Institutions | with AISHE code | in NIRF | with median salary |
|---|---|---|---|---|
| Maharashtra | 2,595 | 172 | 1,959 | 97 |
| Tamil Nadu | 1,450 | 155 | 1,215 | 155 |
| Andhra Pradesh | 1,159 | 45 | 1,058 | 43 |
| Karnataka | 1,030 | 118 | 858 | 87 |
| Madhya Pradesh | 881 | 64 | 782 | 19 |
| Gujarat | 819 | 63 | 719 | 34 |
| Uttar Pradesh | 687 | 101 | 513 | 48 |
| Kerala | 638 | 82 | 524 | 58 |
| West Bengal | 569 | 74 | 477 | 41 |
| Telangana | 542 | 54 | 415 | 36 |
| nan | 442 | 0 | 0 | 0 |
| Rajasthan | 413 | 45 | 328 | 23 |
| Haryana | 392 | 47 | 332 | 26 |
| Bihar | 311 | 30 | 263 | 8 |
| Assam | 283 | 36 | 235 | 12 |

_Grounding failures are dropped before insert (counted in pipeline logs)._

## Quality audit

**Evidence re-verification** (random served claims; raw value must occur in the cited stored document):

| Source | Sampled | Verified | Rate |
|---|---|---|---|
| josaa | 150 | 150 | 100.0% |
| mhtcet | 150 | 150 | 100.0% |
| nba | 150 | 150 | 100.0% |
| nirf | 150 | 148 | 98.7% |
| nirf_data | 150 | 150 | 100.0% |
| nmc_seat_matrix | 150 | 150 | 100.0% |
| pmvl | 150 | 150 | 100.0% |

**Cross-source corroboration** (independent sources about the same institution):

| Check | Pairs | Exact | Within 20% | Note |
|---|---|---|---|---|
| MHT-CET 2026-27 FE intake vs NIRF UG-4yr sanctioned intake (latest) | 9 | 22% | 33% | years differ (NIRF lags ~2-3 yrs); large gaps flag mis-matches or intake growth |
| NMC 2026-27 MBBS seats vs NIRF Medical UG sanctioned intake (latest) | 20 | 80% | 90% | seat increases since NIRF's data year explain most gaps |

**Entity integrity:** institutions holding two different values of a unique key (AISHE / NMC / NIRF institution / MHT-CET / JoSAA code): **0** (must be 0).

