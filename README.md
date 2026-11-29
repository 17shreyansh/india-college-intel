# India College Data Intelligence

A registry-first, claim-level evidence graph of Indian higher-education institutions, built to the
*Strategy, Architecture & Roadmap* guide. Every value is a **claim**: source, document hash, page/table/row
locator, verbatim evidence, extraction method, observed and last-verified dates, academic-year scope,
qualifiers and confidence. The college "profile" is a computed view over claims.

See `REPORT.md` for the numbers from the latest run. Headline (2026-11-29): **12,935 canonical institutions,
1.19 M resolved facts** from 7,270 stored source documents. That breaks down as NIRF 2016–2025 (11,920 rank rows; 5,448+1,497 data PDFs →
placements, median salary, intake, students, PhD, finances for ~900 institutions), 1,529 AISHE-coded institutions,
NMC MBBS seats for 838 colleges (2026–27), and 103,093 Maharashtra CAP 2026 cutoffs with course-level intake for 380 colleges.
Audit: 98.7–100% of sampled served claims re-verify against their stored source; 0 unique-key conflicts.

**Deliverables** (`dist/`): `cid_postgres.dump` (full evidence graph: `pg_restore -d cid dist/cid_postgres.dump`),
`india_college_exports.tar.gz` (CSV/Parquet exports), `india_college_intel_code.tar.gz` (this code).
Rebuild everything from the raw store with `scripts/rebuild.sh` (no re-crawl).

## What is ingested

| Tier | Source | Adapter | What it yields | Status |
|---|---|---|---|---|
| 1 | AISHE institution directory (OGL-India Excel) | `cid/adapters/aishe.py` | AISHE code, name, state, district, est. year, type, management, affiliating university | **Ready, needs input file.** `dashboard.aishe.gov.in` and the AIKosh API reset connections from outside India. Run from an Indian IP or pass the downloaded xlsx with `--file`. |
| 1 | PM-Vidyalaxmi QHEI list (MoE, published by PSU banks) | `cid/adapters/pmvl.py` | ~1,500 official AISHE codes + name/state/management/category: the AISHE crosswalk | Ingested |
| 2 | NIRF rankings 2016–2025, every category | `cid/adapters/nirf.py` | Rank, rank band, score, parameter scores (TLR/RPC/GO/OI/PR), participation, city/state | Ingested |
| 2 | NIRF institute data submissions (PDF) | `cid/adapters/nirf_pdf.py` | Sanctioned intake, student strength, placements, **median salary**, higher studies, PhD, capex/opex, research and consultancy funding, faculty, accessibility facilities | Ingested (self-reported, labelled) |
| 2 | NMC UG (MBBS) seat matrix 2026–27, three revisions | `cid/adapters/nmc.py` | NMC college code, management, MBBS seats; changes between revisions logged | Ingested |
| 3 | Maharashtra State CET Cell: engineering CAP 2026–27 | `cid/adapters/mhtcet.py` | Closing rank + percentile per institute × course × round (I–IV) × quota list (MH/AI) × seat level × category; course-level sanctioned intake with MS/minority/AI/institute/EWS/TFWS seat splits | Ingested |

Not reachable from the build container (connection reset): AICTE, JoSAA/CSAB, NAAC, NBA, PCI, NCTE, DCI,
KEA, WBJEE, data.gov.in. Those adapters are the next to write and should be run from an Indian network.
MCC (mcc.nic.in) refuses identifying bot User-Agents with 403. Per the guide we do not spoof a browser to
get around bot protection, so MCC needs permission or an Indian-network run with an agreed UA.
Merit lists (MHT-CET etc.) contain candidate names and are deliberately **not** ingested (DPDP-by-design).

## Design (as per the guide)

* **Raw first, immutable.** Every response is stored once under `data/raw/<sha[:2]>/<sha256>`, with a
  `document` row (URL, ETag, Last-Modified, content hash, normalised-text hash) and a `fetch_log` row.
  `CID_REPLAY=1` re-runs any extractor over stored documents without touching the network.
* **Polite fetching.** Identifying User-Agent, robots.txt honoured, one request at a time per host
  with a 1–2 s gap, retries with backoff, conditional GET.
* **Claims, not columns** (`schema.sql`). Identical re-observations bump `last_verified_at`; a new value
  for the same scope supersedes the old claim and writes a `change_event`.
* **Grounding.** PDF extractors only keep a value whose raw text appears in that page's text layer;
  range/consistency checks (placed ≤ graduating, salary band, seat counts) store failures as
  `status='rejected'`, so they are auditable but never served.
* **Entity resolution** (`cid/resolve.py`): hard keys (AISHE code, NIRF ID, NMC code), state blocking,
  name normalisation (abbreviations, renamed cities, legal suffixes), and three bands. Auto-merge
  requires identical *distinctive* tokens, order-sensitive similarity and no city conflict. The middle
  band creates a provisional entity plus a `match_review` row. Two different AISHE codes are never
  merged. Regression cases are in `tests/test_core.py`.
* **Resolution** (`cid/serve.py`): `resolved_claim` picks one winner per (entity, attribute, year,
  qualifiers) by per-attribute source precedence (`attribute_policy`), then confidence, then recency.
  It flags staleness (max age per attribute) and cross-source conflicts, which go to `conflicts.csv`.

## Run

```bash
service postgresql start            # Postgres 16; DSN via CID_DSN (default dbname=cid)
pip install psycopg[binary] pymupdf rapidfuzz lxml requests pandas pyarrow duckdb openpyxl pytest
python run.py pmvl                  # AISHE-coded spine (crosswalk)
python run.py nirf                  # all years, all categories
python run.py nmc                   # MBBS seat matrix revisions
python run.py mhtcet                # Maharashtra engineering CAP cutoffs + seat matrix 2026-27
python run.py nirf-pdf --years 2025 # institute data PDFs
python run.py aishe --file "All Colleges AISHE Dashboard.xlsx"   # when available
python run.py relink                # re-score review queue with current rules, merge what passes
python run.py resolve               # resolved view + exports + REPORT.md
python scripts/audit.py             # evidence re-verification + cross-source corroboration
python -m pytest -q tests/
```

## Outputs (`data/exports/`, CSV + Parquet)

| File | Contents |
|---|---|
| `institutions` | One row per canonical institution: identity, AISHE code, location, latest NIRF rank per category, MBBS seats, latest median salary / placement rate, students, faculty, PhD, sources, freshness |
| `claims_resolved` (.parquet / .csv.gz) | Every winning fact, with source URL, document SHA-256, locator, verbatim evidence, confidence, staleness |
| `nirf_rankings` | Long form: institution × year × category → rank / band / score |
| `placements` | Graduating, placed, median salary and higher studies by programme level and year (self-reported) |
| `mbbs_seats` | NMC 2026–27 seats per college with NMC code and as-of date |
| `cutoffs` | Closing rank and percentile per institute × course × round × quota × seat level × category (MHT-CET 2026) |
| `course_intake` | Course-level sanctioned intake and seat splits (MHT-CET seat matrix) plus NIRF programme-level intake |
| `identifiers` | Crosswalk: AISHE / NIRF ID / NMC code ↔ institution, with match method and score |
| `match_review_queue` | Uncertain matches for a human to approve or reject |
| `change_events` | Values that changed between observations (e.g. seat-matrix revisions) |
| `conflicts` | Losing claims that disagree with the winner, with both pieces of evidence |

## Caveats

* NIRF placement, salary, finance and strength figures are **self-reported** by institutions. They are
  labelled as such in every export and should never be the sole basis of a ranking.
* No personal data is stored: no student names, faculty details or personal phone numbers.
* Coverage is limited to institutions that appear in at least one ingested source. The full ~64.7k
  AISHE universe arrives with the AISHE adapter run.
