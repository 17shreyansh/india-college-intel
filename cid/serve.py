"""Resolution + serving layer.

resolved_claim  : one winning claim per (entity, attribute, academic_year, qualifiers), chosen by the
                  per-attribute source precedence in attribute_policy, then confidence, then recency.
                  Each winner carries is_stale (older than the attribute's max age) and n_conflicting
                  (other active sources disagreeing for the same scope).
institution_profile : flat, one row per institution, computed from resolved claims (never hand-edited).
Exports         : data/exports/*.csv + *.parquet, plus REPORT.md (coverage, precision proxies, health).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import duckdb
import pandas as pd

from . import db

OUT = db.ROOT / "data" / "exports"

RESOLVED_SQL = r"""
DROP MATERIALIZED VIEW IF EXISTS institution_profile;
DROP MATERIALIZED VIEW IF EXISTS resolved_claim;
CREATE MATERIALIZED VIEW resolved_claim AS
WITH c AS (
  SELECT cl.*, s.code AS source_code, p.source_order, p.max_age_days
  FROM claim cl
  JOIN source s ON s.id = cl.source_id
  LEFT JOIN LATERAL (
     SELECT source_order, max_age_days FROM attribute_policy ap
     WHERE cl.attribute LIKE ap.attribute_prefix || '%'
     ORDER BY length(ap.attribute_prefix) DESC LIMIT 1) p ON true
  WHERE cl.status = 'active'
), vals AS (
  SELECT entity_type, entity_id, attribute, coalesce(academic_year,'') AS ay, qualifiers,
         count(DISTINCT md5(value_json::text)) AS n_values
  FROM c GROUP BY 1,2,3,4,5
), ranked AS (
  SELECT c.*, v.n_values,
    row_number() OVER w AS rn
  FROM c JOIN vals v ON v.entity_type=c.entity_type AND v.entity_id=c.entity_id AND v.attribute=c.attribute
                     AND v.ay=coalesce(c.academic_year,'') AND v.qualifiers=c.qualifiers
  WINDOW w AS (PARTITION BY c.entity_type, c.entity_id, c.attribute, coalesce(c.academic_year,''), c.qualifiers
               ORDER BY coalesce(array_position(c.source_order, c.source_code), 99), c.confidence DESC,
                        c.last_verified_at DESC, c.id DESC)
)
SELECT id AS claim_id, entity_type, entity_id, attribute, value_json, raw_value, academic_year, qualifiers,
       source_code, source_tier, method, confidence, evidence_text, locator, document_id,
       observed_at, last_verified_at,
       (max_age_days IS NOT NULL AND last_verified_at < now() - make_interval(days => max_age_days)) AS is_stale,
       n_values - 1 AS n_conflicting
FROM ranked WHERE rn = 1;
CREATE INDEX ON resolved_claim(entity_id, attribute);
"""

# Attributes where disagreement is a real conflict (identity names/cities legitimately vary by year).
CONFLICT_ATTRS = ("intake.", "nirf.rank", "nirf.score", "placement.", "identity.aishe_code", "identity.nmc_code")


def _q(c, sql, params=None) -> pd.DataFrame:
    cur = c.execute(sql, params or ())
    cols = [d.name for d in cur.description]
    return pd.DataFrame(cur.fetchall(), columns=cols)


def _v(x):
    if isinstance(x, dict):
        if set(x) == {"v"}:
            return x["v"]
        if "inr" in x:
            return x["inr"]
        if "rank" in x:
            return x["rank"]
        if "min" in x and "max" in x:
            return f"{x['min']}-{x['max']}"
    return x


def build() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    with db.tx() as c:
        c.execute(RESOLVED_SQL)
        # Flag cross-source conflicts on the losing claims (kept, never deleted) for the review queue.
        c.execute("""
          UPDATE claim cl SET status='conflict'
          FROM resolved_claim r
          WHERE r.entity_id=cl.entity_id AND r.attribute=cl.attribute
            AND coalesce(r.academic_year,'')=coalesce(cl.academic_year,'') AND r.qualifiers=cl.qualifiers
            AND r.claim_id<>cl.id AND cl.status='active' AND r.value_json<>cl.value_json
            AND cl.source_id <> (SELECT id FROM source WHERE code=r.source_code)
            AND (""" + " OR ".join(f"cl.attribute LIKE '{a}%%'" for a in CONFLICT_ATTRS) + ")")
        c.execute("REFRESH MATERIALIZED VIEW resolved_claim")
        rc = _q(c, """SELECT r.entity_id, r.attribute, r.value_json, r.academic_year, r.qualifiers, r.source_code,
                             r.confidence, r.is_stale, r.last_verified_at
                      FROM resolved_claim r""")
        # Entities merged into another (institution_relation merged_into) are history, not profiles.
        inst = _q(c, """SELECT id, canonical_name, kind, state, district, city, aishe_code FROM institution i
                        WHERE NOT EXISTS (SELECT 1 FROM institution_relation r WHERE r.from_id=i.id AND r.rel='merged_into')""")
        idents = _q(c, "SELECT institution_id, scheme, value, match_method, match_score FROM institution_identifier")

    rc["value"] = rc["value_json"].map(_v)
    rc["cat"] = rc["qualifiers"].map(lambda q: (q or {}).get("category"))
    rc["level"] = rc["qualifiers"].map(lambda q: (q or {}).get("program_level"))

    prof = inst.set_index("id").copy()

    def pick(attr, order=("aishe_dir", "pmvl", "nmc_seat_matrix", "nirf")):
        d = rc[rc.attribute == attr].copy()
        d["o"] = d.source_code.map({s: i for i, s in enumerate(order)}).fillna(9)
        d = d.sort_values(["entity_id", "o", "academic_year", "last_verified_at"],
                          ascending=[True, True, False, False], na_position="last")
        return d.drop_duplicates("entity_id").set_index("entity_id")

    for attr, col in [("identity.name", "name"), ("location.city", "city"), ("location.state", "state"),
                      ("location.district", "district"), ("identity.management", "management"),
                      ("identity.type", "type"), ("identity.affiliating_university", "affiliating_university"),
                      ("identity.established_year", "established_year"), ("contact.website", "website"),
                      ("pmvl.qhei_category", "pmvl_qhei_category"), ("identity.nmc_code", "nmc_code"),
                      ("identity.mhtcet_code", "mhtcet_code"), ("identity.josaa_code", "josaa_code"),
                      ("identity.aicte_id", "aicte_id"), ("identity.aicte_type", "aicte_type"),
                      ("contact.address", "address")]:
        p = pick(attr)
        prof[col] = p["value"].reindex(prof.index).combine_first(prof[col]) if col in prof else p["value"]
    prof["name"] = prof["name"].fillna(prof["canonical_name"])

    ids = idents.groupby(["institution_id", "scheme"])["value"].apply(lambda s: ";".join(sorted(s))).unstack()
    prof["nirf_ids"] = ids.get("nirf_ir")

    # NIRF: latest rank (or band) per category + participation history
    nr = rc[rc.attribute.isin(["nirf.rank", "nirf.rank_band"])].copy()
    nr["y"] = nr.academic_year.astype(int)
    latest = nr.sort_values("y").drop_duplicates(["entity_id", "cat"], keep="last")
    for cat in ["Overall", "University", "College", "Engineering", "Management", "Medical", "Pharmacy",
                "Law", "Dental", "Architecture", "Research", "Agriculture"]:
        d = latest[latest.cat == cat].set_index("entity_id")
        prof[f"nirf_{cat.lower()}_rank"] = d["value"].astype(str)
        prof[f"nirf_{cat.lower()}_year"] = d["y"]
    part = rc[rc.attribute == "nirf.participated"]
    prof["nirf_years_participated"] = part.groupby("entity_id").academic_year.nunique()
    prof["nirf_categories"] = part.groupby("entity_id").cat.apply(lambda s: ";".join(sorted(set(s))))

    # NMC seats (latest AY)
    ms = rc[rc.attribute == "intake.mbbs_seats"].sort_values("academic_year").drop_duplicates("entity_id", keep="last").set_index("entity_id")
    prof["mbbs_seats"] = ms["value"]
    prof["mbbs_seats_ay"] = ms["academic_year"]

    # NIRF self-reported outcomes: most recent graduating year, UG-4yr preferred else UG-3yr, PG-2yr
    def latest_level(attr, levels=("UG-4yr", "UG-3yr", "UG-5yr", "PG-2yr")):
        d = rc[(rc.attribute == attr) & rc.level.isin(levels)].copy()
        d["lo"] = d.level.map({l: i for i, l in enumerate(levels)})
        d = d.sort_values(["entity_id", "lo", "academic_year"], ascending=[True, True, False])
        return d.drop_duplicates("entity_id").set_index("entity_id")
    med = latest_level("placement.median_salary")
    prof["median_salary_inr"] = med["value"]
    prof["median_salary_level"] = med["level"]
    prof["median_salary_grad_year"] = med["academic_year"]
    def _one(attr):
        # Same figure can be filed under several NIRF categories/submission years: keep the latest submission.
        d = rc[rc.attribute == attr].copy()
        d["ny"] = d["qualifiers"].map(lambda q: (q or {}).get("nirf_year") or "")
        d = d.sort_values("ny").drop_duplicates(["entity_id", "level", "academic_year"], keep="last")
        return d.set_index(["entity_id", "level", "academic_year"])["value"]
    g, pl = _one("placement.graduating"), _one("placement.placed")
    keyed = med.reset_index().set_index(["entity_id", "level", "academic_year"]).index
    prof["placed"] = pd.Series(pl.reindex(keyed).values, index=med.index)
    prof["graduating"] = pd.Series(g.reindex(keyed).values, index=med.index)
    prof["placement_rate"] = (pd.to_numeric(prof["placed"], errors="coerce") /
                              pd.to_numeric(prof["graduating"], errors="coerce")).round(3)
    st = rc[rc.attribute == "students.total"].copy()
    st["value"] = pd.to_numeric(st["value"], errors="coerce")
    st = st.sort_values("last_verified_at").drop_duplicates(["entity_id", "level"], keep="last")
    prof["students_total"] = st.groupby("entity_id")["value"].sum()
    fc = rc[rc.attribute == "faculty.count"].sort_values("last_verified_at").drop_duplicates("entity_id", keep="last")
    prof["faculty_count"] = fc.set_index("entity_id")["value"]
    phd = rc[rc.attribute.str.startswith("phd.enrolled")].copy()
    phd["value"] = pd.to_numeric(phd["value"], errors="coerce")
    phd = phd.sort_values("last_verified_at").drop_duplicates(["entity_id", "attribute"], keep="last")
    prof["phd_enrolled"] = phd.groupby("entity_id")["value"].sum()

    # Maharashtra CET: courses offered and sanctioned FE intake (2026-27 seat matrix)
    si = rc[(rc.attribute == "intake.sanctioned") & (rc.source_code == "mhtcet")].copy()
    si["value"] = pd.to_numeric(si["value"], errors="coerce")
    prof["fe_courses_mh"] = si.groupby("entity_id").size()
    prof["fe_sanctioned_intake_mh"] = si.groupby("entity_id")["value"].sum()
    co = rc[(rc.attribute == "cutoff.closing_rank")]
    prof["n_cutoffs"] = co.groupby("entity_id").size()

    # NBA: programmes with a currently valid accreditation (expired ones are history, not current status)
    nba = rc[rc.attribute == "accreditation.nba"]
    valid = nba[nba["value_json"].map(lambda v: isinstance(v, dict) and not v.get("expired"))]
    prof["nba_accredited_programmes"] = valid.groupby("entity_id").size()
    prof["nba_programmes_ever"] = nba.groupby("entity_id").size()
    na = rc[rc.attribute == "accreditation.naac"].drop_duplicates("entity_id").set_index("entity_id")
    prof["naac_grade"] = na["value_json"].map(lambda v: v.get("grade") if isinstance(v, dict) else None)
    prof["naac_cgpa"] = na["value_json"].map(lambda v: v.get("cgpa") if isinstance(v, dict) else None)
    prof["naac_declared"] = na["value_json"].map(lambda v: v.get("declared") if isinstance(v, dict) else None)
    ai = rc[(rc.attribute == "intake.approved") & (rc.source_code == "aicte_mirror")].copy()
    ai["value"] = pd.to_numeric(ai["value"], errors="coerce")
    prof["aicte_programmes"] = ai.groupby("entity_id").size()
    prof["aicte_total_intake"] = ai.groupby("entity_id")["value"].sum()
    au = rc[rc.attribute == "identity.ugc_autonomous"].drop_duplicates("entity_id").set_index("entity_id")
    prof["ugc_autonomous"] = au["value_json"].map(lambda v: (not v.get("expired")) if isinstance(v, dict) else None)
    prof["ugc_autonomous_valid_to"] = au["value_json"].map(lambda v: v.get("valid_to_year") if isinstance(v, dict) else None)
    js = rc[(rc.attribute == "cutoff.closing_rank") & (rc.source_code == "josaa")]
    prof["josaa_cutoffs"] = js.groupby("entity_id").size()

    srcs = rc.groupby("entity_id").source_code.apply(lambda s: ";".join(sorted(set(s))))
    prof["sources"] = srcs
    prof["n_resolved_facts"] = rc.groupby("entity_id").size()
    prof["last_verified_at"] = rc.groupby("entity_id").last_verified_at.max()
    prof["any_stale"] = rc.groupby("entity_id").is_stale.any()

    cols = ["name", "aishe_code", "kind", "type", "management", "state", "district", "city", "established_year",
            "affiliating_university", "address", "website", "aicte_id", "aicte_type", "nmc_code", "mhtcet_code", "josaa_code", "nirf_ids", "pmvl_qhei_category",
            "nirf_overall_rank", "nirf_overall_year", "nirf_university_rank", "nirf_university_year",
            "nirf_college_rank", "nirf_college_year", "nirf_engineering_rank", "nirf_engineering_year",
            "nirf_management_rank", "nirf_management_year", "nirf_medical_rank", "nirf_medical_year",
            "nirf_pharmacy_rank", "nirf_pharmacy_year", "nirf_law_rank", "nirf_law_year",
            "nirf_dental_rank", "nirf_dental_year", "nirf_architecture_rank", "nirf_architecture_year",
            "nirf_research_rank", "nirf_research_year", "nirf_agriculture_rank", "nirf_agriculture_year",
            "nirf_years_participated", "nirf_categories", "mbbs_seats", "mbbs_seats_ay",
            "median_salary_inr", "median_salary_level", "median_salary_grad_year", "graduating", "placed",
            "placement_rate", "students_total", "faculty_count", "phd_enrolled",
            "fe_courses_mh", "fe_sanctioned_intake_mh", "n_cutoffs", "josaa_cutoffs",
            "naac_grade", "naac_cgpa", "naac_declared",
            "nba_accredited_programmes", "nba_programmes_ever", "ugc_autonomous", "ugc_autonomous_valid_to",
            "aicte_programmes", "aicte_total_intake",
            "sources", "n_resolved_facts", "last_verified_at", "any_stale"]
    prof = prof.reindex(columns=cols)
    prof.index.name = "institution_id"
    prof = prof.sort_values(["state", "name"])
    for col in prof.columns:
        if prof[col].dtype == object:
            prof[col] = prof[col].map(lambda x: None if x is None or (isinstance(x, float) and pd.isna(x)) or x == "nan" else x)
    prof.to_csv(OUT / "institutions.csv")
    prof.reset_index().astype({c: "string" for c in prof.columns if prof[c].dtype == object}).to_parquet(
        OUT / "institutions.parquet", index=False)

    # Long-form exports with provenance
    with db.tx() as c:
        exports = {
            "claims_resolved": """SELECT r.entity_id AS institution_id, i.canonical_name, r.attribute, r.value_json::text AS value,
                       r.raw_value, r.academic_year, r.qualifiers::text AS qualifiers, r.source_code, r.method, r.confidence,
                       r.is_stale, r.n_conflicting, r.evidence_text, r.locator->>'url' AS source_url,
                       r.locator::text AS locator, d.content_sha256 AS document_sha256, r.last_verified_at
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                LEFT JOIN document d ON d.id=r.document_id ORDER BY 1,3,6""",
            "nirf_rankings": """SELECT r.entity_id AS institution_id, i.canonical_name, i.state, r.academic_year AS nirf_year,
                       r.qualifiers->>'category' AS category,
                       CASE WHEN r.attribute='nirf.rank' THEN (r.value_json->>'rank') END AS rank,
                       CASE WHEN r.attribute='nirf.rank_band' THEN (r.value_json->>'min')||'-'||(r.value_json->>'max') END AS rank_band,
                       (SELECT (s.value_json->>'v')::float FROM resolved_claim s WHERE s.entity_id=r.entity_id AND s.attribute='nirf.score'
                          AND s.academic_year=r.academic_year AND s.qualifiers=r.qualifiers) AS score,
                       r.locator->>'url' AS source_url
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                WHERE r.attribute IN ('nirf.rank','nirf.rank_band') ORDER BY 4 DESC,5,6::int NULLS LAST""",
            "placements": """SELECT r.entity_id AS institution_id, i.canonical_name, i.state, r.qualifiers->>'program_level' AS program_level,
                       r.academic_year AS graduating_year, r.attribute, r.value_json::text AS value,
                       r.qualifiers->>'nirf_year' AS nirf_year, r.qualifiers->>'category' AS nirf_category,
                       'self-reported to NIRF' AS caveat, r.evidence_text, r.locator->>'url' AS source_url, r.locator->>'page' AS page
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                WHERE r.attribute LIKE 'placement.%%' ORDER BY 2,4,5,6""",
            "mbbs_seats": """SELECT r.entity_id AS institution_id, i.canonical_name, i.state,
                       (SELECT s.value_json->>'v' FROM resolved_claim s WHERE s.entity_id=r.entity_id AND s.attribute='identity.nmc_code' LIMIT 1) AS nmc_code,
                       r.academic_year, (r.value_json->>'v')::int AS mbbs_seats, r.locator->>'as_of' AS as_of,
                       r.locator->>'url' AS source_url, r.evidence_text
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                WHERE r.attribute='intake.mbbs_seats' ORDER BY 3,2""",
            "cutoffs": """SELECT r.entity_id AS institution_id, i.canonical_name, r.source_code,
                       (SELECT s.value_json->>'v' FROM resolved_claim s WHERE s.entity_id=r.entity_id AND s.attribute='identity.mhtcet_code' LIMIT 1) AS mhtcet_code,
                       r.academic_year, r.qualifiers->>'authority' AS authority, r.qualifiers->>'quota_list' AS quota_list,
                       r.qualifiers->>'round' AS round, r.qualifiers->>'course_code' AS course_code, r.qualifiers->>'course' AS course,
                       r.qualifiers->>'seat_level' AS seat_level, r.qualifiers->>'category' AS category, r.qualifiers->>'stage' AS stage,
                       r.qualifiers->>'quota' AS josaa_quota, r.qualifiers->>'gender' AS gender, r.qualifiers->>'exam' AS exam,
                       (r.value_json->>'opening_rank')::int AS opening_rank, (r.value_json->>'preparatory')::bool AS preparatory,
                       (r.value_json->>'rank')::int AS closing_rank, (r.value_json->>'percentile')::float AS closing_percentile,
                       r.locator->>'url' AS source_url, r.locator->>'page' AS page
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                WHERE r.attribute='cutoff.closing_rank' ORDER BY r.source_code, i.canonical_name, r.academic_year, r.qualifiers->>'round', r.qualifiers->>'course'""",
            "course_intake": """SELECT r.entity_id AS institution_id, i.canonical_name, r.academic_year, r.source_code,
                       r.qualifiers->>'course_code' AS course_code, r.qualifiers->>'course' AS course,
                       r.qualifiers->>'program_level' AS program_level, r.attribute, (r.value_json->>'v')::int AS seats,
                       r.locator->>'url' AS source_url, r.locator->>'page' AS page
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                WHERE r.attribute LIKE 'intake.%%' AND r.attribute <> 'intake.mbbs_seats' ORDER BY 2, 5, 3, 8""",
            "accreditations": """SELECT r.entity_id AS institution_id, i.canonical_name, i.state,
                       r.qualifiers->>'discipline' AS discipline, r.qualifiers->>'program' AS program, r.qualifiers->>'level' AS level,
                       r.value_json->>'status' AS status, (r.value_json->>'valid_from_year')::int AS valid_from_year,
                       (r.value_json->>'valid_to_year')::int AS valid_to_year, (r.value_json->>'expired')::bool AS expired,
                       r.value_json->>'period' AS period_text, r.locator->>'url' AS source_url
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                WHERE r.attribute='accreditation.nba'
                UNION ALL
                SELECT r.entity_id, i.canonical_name, i.state, 'NAAC (institution)', NULL, NULL,
                       (r.value_json->>'grade') || ' / CGPA ' || coalesce(r.value_json->>'cgpa','?'),
                       left(r.value_json->>'declared',4)::int, left(r.value_json->>'valid_to_estimate',4)::int,
                       (r.value_json->>'expired_estimate')::bool, 'declared ' || (r.value_json->>'declared'),
                       r.locator->>'url'
                FROM resolved_claim r JOIN institution i ON i.id=r.entity_id
                WHERE r.attribute='accreditation.naac' ORDER BY 2,4,5""",
            "identifiers": """SELECT x.institution_id, i.canonical_name, i.state, x.scheme, x.value, x.match_method, x.match_score
                FROM institution_identifier x JOIN institution i ON i.id=x.institution_id ORDER BY 1,4""",
            "match_review_queue": """SELECT id, scheme, value, raw_name, raw_state, candidate_id, candidate_name, score, status
                FROM match_review WHERE status='pending' ORDER BY score DESC""",
            "change_events": """SELECT e.at, e.entity_id AS institution_id, i.canonical_name, e.attribute, e.academic_year,
                       e.qualifiers::text AS qualifiers, e.old_value::text AS old_value, e.new_value::text AS new_value
                FROM change_event e JOIN institution i ON i.id=e.entity_id ORDER BY e.at DESC""",
            "conflicts": """SELECT cl.entity_id AS institution_id, i.canonical_name, cl.attribute, cl.academic_year,
                       cl.qualifiers::text AS qualifiers, cl.value_json::text AS losing_value, s.code AS losing_source,
                       r.value_json::text AS winning_value, r.source_code AS winning_source, cl.evidence_text AS losing_evidence,
                       r.evidence_text AS winning_evidence
                FROM claim cl JOIN source s ON s.id=cl.source_id JOIN institution i ON i.id=cl.entity_id
                JOIN resolved_claim r ON r.entity_id=cl.entity_id AND r.attribute=cl.attribute
                     AND coalesce(r.academic_year,'')=coalesce(cl.academic_year,'') AND r.qualifiers=cl.qualifiers
                WHERE cl.status='conflict'""",
        }
        sizes = {}
        for name, sql in exports.items():
            df = _q(c, sql)
            big = name in ("claims_resolved", "placements")
            (OUT / f"{name}.csv").unlink(missing_ok=True) if big else None
            df.to_csv(OUT / (f"{name}.csv.gz" if big else f"{name}.csv"), index=False)
            if name == "claims_resolved":
                # One file per source keeps every file far below GitHub's 100 MB limit.
                (OUT / "claims_resolved.parquet").unlink(missing_ok=True)
                part = OUT / "claims_resolved"
                part.mkdir(exist_ok=True)
                for old_f in part.glob("*.parquet"):
                    old_f.unlink()
                for src, g in df.groupby("source_code"):
                    g.astype("string").to_parquet(part / f"source={src}.parquet", index=False, compression="zstd")
            else:
                df.astype("string").to_parquet(OUT / f"{name}.parquet", index=False, compression="zstd")
            sizes[name] = len(df)
        stats = report(c, prof, sizes)
    return {"institutions": len(prof), **sizes, **stats}


def report(c, prof: pd.DataFrame, sizes: dict) -> dict:
    n = len(prof)
    one = lambda sql: c.execute(sql).fetchone()[0]
    claims = one("SELECT count(*) FROM claim")
    by_status = dict(c.execute("SELECT status, count(*) FROM claim GROUP BY 1").fetchall())
    docs = one("SELECT count(*) FROM document")
    raw_bytes = one("SELECT coalesce(sum(bytes),0) FROM document")
    fetch = dict(c.execute("SELECT outcome, count(*) FROM fetch_log GROUP BY 1").fetchall())
    by_source = c.execute("""SELECT s.code, s.tier, count(DISTINCT cl.entity_id), count(*)
                             FROM claim cl JOIN source s ON s.id=cl.source_id GROUP BY 1,2 ORDER BY 4 DESC""").fetchall()
    match = dict(c.execute("SELECT match_method, count(*) FROM institution_identifier GROUP BY 1").fetchall())
    ungrounded_note = "Grounding failures are dropped before insert (counted in pipeline logs)."
    cov_fields = [("aishe_code", "AISHE code (canonical key)"), ("state", "State"), ("city", "City"),
                  ("management", "Management"), ("nirf_years_participated", "Any NIRF participation"),
                  ("nirf_ids", "NIRF institute ID"), ("mbbs_seats", "MBBS seats (NMC 2026-27)"),
                  ("median_salary_inr", "Median salary (NIRF, self-reported)"),
                  ("students_total", "Student strength (NIRF)"), ("faculty_count", "Faculty count (NIRF)"),
                  ("pmvl_qhei_category", "PM-Vidyalaxmi QHEI category"), ("district", "District"),
                  ("mhtcet_code", "Maharashtra CET institute code"), ("n_cutoffs", "Any admission cutoff (JoSAA / MHT-CET)"),
                  ("josaa_cutoffs", "JoSAA opening/closing ranks (2023-25)"),
                  ("nba_accredited_programmes", "NBA: currently accredited programme(s)"),
                  ("ugc_autonomous", "UGC autonomous college (2026 list)"),
                  ("naac_grade", "NAAC grade (list as on 14.08.2025)"),
                  ("aicte_id", "AICTE ID"), ("aicte_total_intake", "AICTE approved intake 2025-26"),
                  ("address", "Address"),
                  ("fe_sanctioned_intake_mh", "Course-level intake (MHT-CET 2026)"),
                  ("established_year", "Establishment year")]
    lines = [f"# India College Data Intelligence: run report", "",
             f"Generated {dt.datetime.now().strftime('%Y-%m-%d %H:%M')} UTC.", "",
             "## Totals", "",
             f"| Metric | Value |", "|---|---|",
             f"| Canonical institutions | {n:,} |",
             f"| Claims (all, incl. history) | {claims:,} |",
             *[f"| Claims with status `{k}` | {v:,} |" for k, v in sorted(by_status.items())],
             f"| Raw documents stored (content-addressed) | {docs:,} ({raw_bytes/1e6:,.1f} MB) |",
             *[f"| Fetch outcome `{k}` | {v:,} |" for k, v in sorted(fetch.items())],
             *[f"| Export `{k}` rows | {v:,} |" for k, v in sizes.items()], "",
             "## Claims by source", "", "| Source | Tier | Institutions | Claims |", "|---|---|---|---|",
             *[f"| {a} | {b} | {c_:,} | {d:,} |" for a, b, c_, d in by_source], "",
             "## Coverage (share of canonical institutions with a resolved value)", "",
             "| Field | Institutions | Coverage |", "|---|---|---|"]
    for col, label in cov_fields:
        k = int(prof[col].notna().sum()) if col in prof else 0
        lines.append(f"| {label} | {k:,} | {k / max(n, 1):.1%} |")
    lines += ["", "## Entity resolution", "", "| Match method | Identifiers |", "|---|---|",
              *[f"| {k} | {v:,} |" for k, v in sorted(match.items(), key=lambda x: -x[1])],
              f"| pending human review (`match_review_queue.csv`) | {sizes.get('match_review_queue', 0):,} |", "",
              "## Coverage by state (top 15)", "", "| State | Institutions | with AISHE code | in NIRF | with median salary |",
              "|---|---|---|---|---|"]
    g = prof.groupby("state", dropna=False).agg(n=("name", "size"), a=("aishe_code", "count"),
                                                 nirf=("nirf_years_participated", "count"),
                                                 sal=("median_salary_inr", "count")).sort_values("n", ascending=False)
    for st, r in g.head(15).iterrows():
        lines.append(f"| {st} | {r.n:,} | {r.a:,} | {r.nirf:,} | {r.sal:,} |")
    lines += ["", f"_{ungrounded_note}_", ""]
    (db.ROOT / "REPORT.md").write_text("\n".join(lines))
    return {"claims": claims, "documents": docs}
