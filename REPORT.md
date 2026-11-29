# India College Data Intelligence: run report

Generated 2026-11-29 01:03 UTC.

## Totals

| Metric | Value |
|---|---|
| Canonical institutions | 12,935 |
| Claims (all, incl. history) | 1,199,099 |
| Claims with status `active` | 1,193,597 |
| Claims with status `rejected` | 4,438 |
| Claims with status `superseded` | 1,064 |
| Raw documents stored (content-addressed) | 7,270 (174.8 MB) |
| Fetch outcome `changed` | 1 |
| Fetch outcome `error` | 15 |
| Fetch outcome `new` | 7,269 |
| Fetch outcome `not_modified` | 2 |
| Export `claims_resolved` rows | 1,192,216 |
| Export `nirf_rankings` rows | 11,920 |
| Export `placements` rows | 174,787 |
| Export `mbbs_seats` rows | 840 |
| Export `cutoffs` rows | 103,093 |
| Export `course_intake` rows | 160,344 |
| Export `identifiers` rows | 19,889 |
| Export `match_review_queue` rows | 3,327 |
| Export `change_events` rows | 727 |
| Export `conflicts` rows | 0 |

## Claims by source

| Source | Tier | Institutions | Claims |
|---|---|---|---|
| nirf_data | 2 | 908 | 720,091 |
| nirf | 2 | 11,137 | 335,551 |
| mhtcet | 3 | 388 | 125,183 |
| pmvl | 1 | 1,529 | 12,337 |
| nmc_seat_matrix | 2 | 840 | 5,937 |

## Coverage (share of canonical institutions with a resolved value)

| Field | Institutions | Coverage |
|---|---|---|
| AISHE code (canonical key) | 1,529 | 11.8% |
| State | 12,935 | 100.0% |
| City | 11,330 | 87.6% |
| Management | 2,251 | 17.4% |
| Any NIRF participation | 11,098 | 85.8% |
| NIRF institute ID | 1,039 | 8.0% |
| MBBS seats (NMC 2026-27) | 840 | 6.5% |
| Median salary (NIRF, self-reported) | 878 | 6.8% |
| Student strength (NIRF) | 837 | 6.5% |
| Faculty count (NIRF) | 702 | 5.4% |
| PM-Vidyalaxmi QHEI category | 1,434 | 11.1% |
| District | 0 | 0.0% |
| Maharashtra CET institute code | 387 | 3.0% |
| Any admission cutoff (MHT-CET 2026) | 387 | 3.0% |
| Course-level intake (MHT-CET 2026) | 380 | 2.9% |
| Establishment year | 0 | 0.0% |

## Entity resolution

| Match method | Identifiers |
|---|---|
| seed | 13,200 |
| fuzzy_auto | 5,746 |
| hard_key | 943 |
| pending human review (`match_review_queue.csv`) | 3,327 |

## Coverage by state (top 15)

| State | Institutions | with AISHE code | in NIRF | with median salary |
|---|---|---|---|---|
| Maharashtra | 2,426 | 172 | 1,960 | 97 |
| Tamil Nadu | 1,333 | 155 | 1,215 | 155 |
| Andhra Pradesh | 1,107 | 45 | 1,058 | 43 |
| Karnataka | 973 | 118 | 858 | 87 |
| Madhya Pradesh | 859 | 64 | 782 | 19 |
| Gujarat | 785 | 63 | 719 | 34 |
| Uttar Pradesh | 653 | 101 | 513 | 48 |
| Kerala | 597 | 82 | 524 | 58 |
| West Bengal | 556 | 74 | 477 | 41 |
| Telangana | 507 | 54 | 415 | 36 |
| Rajasthan | 406 | 45 | 328 | 23 |
| Haryana | 370 | 47 | 332 | 26 |
| Bihar | 310 | 30 | 263 | 8 |
| Assam | 277 | 36 | 235 | 12 |
| Jharkhand | 218 | 20 | 200 | 7 |

_Grounding failures are dropped before insert (counted in pipeline logs)._

## Quality audit

**Evidence re-verification** (random served claims; raw value must occur in the cited stored document):

| Source | Sampled | Verified | Rate |
|---|---|---|---|
| mhtcet | 150 | 150 | 100.0% |
| nirf | 150 | 148 | 98.7% |
| nirf_data | 150 | 150 | 100.0% |
| nmc_seat_matrix | 150 | 150 | 100.0% |
| pmvl | 150 | 150 | 100.0% |

**Cross-source corroboration** (independent sources about the same institution):

| Check | Pairs | Exact | Within 20% | Note |
|---|---|---|---|---|
| MHT-CET 2026-27 FE intake vs NIRF UG-4yr sanctioned intake (latest) | 9 | 22% | 33% | years differ (NIRF lags ~2-3 yrs); large gaps flag mis-matches or intake growth |
| NMC 2026-27 MBBS seats vs NIRF Medical UG sanctioned intake (latest) | 20 | 80% | 90% | seat increases since NIRF's data year explain most gaps |

**Entity integrity:** institutions holding two different values of a unique key (AISHE / NMC / NIRF institution / MHT-CET code): **0** (must be 0).

