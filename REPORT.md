# India College Data Intelligence: run report

Generated 2026-11-29 19:40 UTC.

## Totals

| Metric | Value |
|---|---|
| Canonical institutions | 81,966 |
| Claims (all, incl. history) | 2,047,511 |
| Claims with status `active` | 2,040,939 |
| Claims with status `rejected` | 4,438 |
| Claims with status `superseded` | 2,134 |
| Raw documents stored (content-addressed) | 7,344 (306.1 MB) |
| Fetch outcome `changed` | 3 |
| Fetch outcome `error` | 15 |
| Fetch outcome `new` | 7,341 |
| Fetch outcome `not_modified` | 11 |
| Export `claims_resolved` rows | 2,012,555 |
| Export `nirf_rankings` rows | 11,920 |
| Export `placements` rows | 174,787 |
| Export `mbbs_seats` rows | 840 |
| Export `cutoffs` rows | 371,794 |
| Export `course_intake` rows | 218,445 |
| Export `accreditations` rows | 21,136 |
| Export `identifiers` rows | 113,528 |
| Export `match_review_queue` rows | 9,637 |
| Export `change_events` rows | 1,792 |
| Export `conflicts` rows | 0 |

## Claims by source

| Source | Tier | Institutions | Claims |
|---|---|---|---|
| nirf_data | 2 | 912 | 720,091 |
| mhtcet | 3 | 411 | 362,254 |
| aishe_mirror | 3 | 70,011 | 350,049 |
| nirf | 2 | 11,070 | 335,551 |
| aicte_mirror | 3 | 13,089 | 176,090 |
| josaa | 3 | 128 | 33,946 |
| naac_mirror | 2 | 8,063 | 31,746 |
| nba | 2 | 1,802 | 13,143 |
| pmvl | 1 | 1,529 | 12,337 |
| nmc_seat_matrix | 2 | 840 | 5,937 |
| ugc | 1 | 1,861 | 5,601 |
| derived | 4 | 766 | 766 |

## Coverage (share of canonical institutions with a resolved value)

| Field | Institutions | Coverage |
|---|---|---|
| AISHE code (canonical key) | 70,091 | 85.5% |
| State | 81,585 | 99.5% |
| City | 81,303 | 99.2% |
| Management | 2,249 | 2.7% |
| Any NIRF participation | 11,029 | 13.5% |
| NIRF institute ID | 1,037 | 1.3% |
| MBBS seats (NMC 2026-27) | 840 | 1.0% |
| Median salary (NIRF, self-reported) | 878 | 1.1% |
| Student strength (NIRF) | 837 | 1.0% |
| Faculty count (NIRF) | 702 | 0.9% |
| PM-Vidyalaxmi QHEI category | 1,434 | 1.7% |
| District | 76,674 | 93.5% |
| Maharashtra CET institute code | 403 | 0.5% |
| Any admission cutoff (JoSAA / MHT-CET) | 531 | 0.6% |
| JoSAA opening/closing ranks (2023-25) | 128 | 0.2% |
| NBA: currently accredited programme(s) | 1,116 | 1.4% |
| UGC autonomous college (2026 list) | 1,837 | 2.2% |
| NAAC grade (list as on 14.08.2025) | 8,049 | 9.8% |
| AICTE ID | 13,075 | 16.0% |
| AICTE approved intake 2025-26 | 13,071 | 15.9% |
| Address | 19,062 | 23.3% |
| Course-level intake (MHT-CET 2026) | 380 | 0.5% |
| Establishment year | 0 | 0.0% |

## Entity resolution

| Match method | Identifiers |
|---|---|
| seed | 82,435 |
| fuzzy_auto | 22,140 |
| hard_key | 8,953 |
| pending human review (`match_review_queue.csv`) | 9,637 |

## Coverage by state (top 15)

| State | Institutions | with AISHE code | in NIRF | with median salary |
|---|---|---|---|---|
| Uttar Pradesh | 13,464 | 12,734 | 510 | 48 |
| Maharashtra | 11,155 | 8,829 | 1,936 | 97 |
| Karnataka | 8,075 | 6,824 | 852 | 87 |
| Rajasthan | 5,836 | 5,500 | 327 | 23 |
| Tamil Nadu | 5,127 | 4,079 | 1,207 | 155 |
| Madhya Pradesh | 4,771 | 4,079 | 782 | 19 |
| Gujarat | 4,292 | 3,711 | 719 | 34 |
| Andhra Pradesh | 4,215 | 3,251 | 1,052 | 43 |
| Telangana | 3,296 | 2,771 | 414 | 36 |
| Kerala | 2,780 | 2,256 | 518 | 58 |
| West Bengal | 2,737 | 2,545 | 477 | 41 |
| Odisha | 2,710 | 2,400 | 145 | 19 |
| Bihar | 2,161 | 1,746 | 263 | 8 |
| Haryana | 1,927 | 1,599 | 329 | 26 |
| Punjab | 1,769 | 1,471 | 188 | 27 |

_Grounding failures are dropped before insert (counted in pipeline logs)._

## Quality audit

**Evidence re-verification** (random served claims; raw value must occur in the cited stored document):

| Source | Sampled | Verified | Rate |
|---|---|---|---|
| aicte_mirror | 150 | 150 | 100.0% |
| aishe_mirror | 150 | 150 | 100.0% |
| josaa | 150 | 150 | 100.0% |
| mhtcet | 150 | 150 | 100.0% |
| naac_mirror | 150 | 150 | 100.0% |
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
| MHT-CET 2026-27 FE intake vs AICTE (mirror) 2025-26 UG engineering intake | 193 | 61% | 89% | validates the AICTE mirror and the entity links |

**Entity integrity:** institutions holding two different values of a unique key (AISHE / NMC / NIRF / MHT-CET / JoSAA / AICTE / NAAC): **0** (must be 0).

