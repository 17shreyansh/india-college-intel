"""Postgres access + claim writing helpers."""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

DSN = os.environ.get("CID_DSN", "dbname=cid")
ROOT = Path(__file__).resolve().parent.parent

SOURCES = {
    # code: (name, tier, licence, homepage)
    "aishe_dir": ("AISHE Institution Directory", 1, "Open Government License - India", "https://dashboard.aishe.gov.in/hedirectory/"),
    "pmvl": ("PM-Vidyalaxmi QHEI list (MoE, AISHE-coded, published by banks)", 1, "Public government notification", "https://www.pmvidyalaxmi.co.in/"),
    "nirf": ("NIRF India Rankings (MoE)", 2, "Public government data", "https://www.nirfindia.org/"),
    "nirf_data": ("NIRF institute data submissions (self-reported)", 2, "Public government data", "https://www.nirfindia.org/"),
    "nmc_seat_matrix": ("NMC UG (MBBS) seat matrix", 2, "Public government data", "https://www.nmc.org.in/"),
    "ugc": ("UGC (University Grants Commission) official lists", 1, "Public government data", "https://www.ugc.gov.in/"),
    "aishe_mirror": ("AISHE institution directory (verified public mirror; official site geo-blocked)", 3,
                     "OGL-India data; mirror MIT", "https://github.com/BrahmjotSingh0/aishe-institutions-list"),
    "naac_mirror": ("NAAC list of accredited HEIs (official spreadsheet re-published on Mendeley Data)", 2,
                    "Public government data", "https://data.mendeley.com/datasets/fnxv9w77hf/1"),
    "aicte_mirror": ("AICTE approved institutes & intake 2025-26 (public mirror of AICTE dashboard)", 3,
                     "Public government data; mirror licence per repo", "https://github.com/anburocky3/indian-colleges-data"),
    "derived": ("Derived by this pipeline (labelled; never shown as source data)", 4, "n/a", ""),
    "nba": ("NBA accredited programmes", 2, "Public government data", "https://www.nbaind.org/"),
    "josaa": ("JoSAA opening/closing ranks (IITs, NITs, IIITs, GFTIs)", 3, "Public government data", "https://josaa.nic.in/"),
    "mhtcet": ("State CET Cell Maharashtra: engineering CAP cutoffs", 3, "Public government data", "https://cetcell.mahacet.org/"),
}

# Confidence components (guide: tier weight x method weight x recency x corroboration x validation).
TIER_WEIGHT = {1: 1.0, 2: 0.95, 3: 0.9, 4: 0.75, 5: 0.3}
METHOD_WEIGHT = {
    "bulk_xlsx_v1": 1.0, "html_table_v1": 0.99, "pdf_table_v1": 0.95,
    "pdf_text_v1": 0.9, "pdf_layout_v1": 0.95, "city_lookup_v1": 0.85, "bulk_json_v1": 0.97, "llm_v1": 0.7,
}


# Attributes that legitimately hold several values at once (name variants, city spellings, IDs):
# a new value is an alias, not a change, so it neither supersedes nor emits a change_event.
MULTI_VALUED = {"identity.name", "location.city", "nirf.institute_id", "nirf.data_pdf"}


def connect():
    return psycopg.connect(DSN, autocommit=False)


@contextmanager
def tx():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema():
    with tx() as c:
        c.execute((ROOT / "schema.sql").read_text())
        for code, (name, tier, lic, home) in SOURCES.items():
            c.execute(
                """INSERT INTO source(code,name,tier,licence,homepage) VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT (code) DO UPDATE SET name=EXCLUDED.name, tier=EXCLUDED.tier,
                   licence=EXCLUDED.licence, homepage=EXCLUDED.homepage""",
                (code, name, tier, lic, home),
            )
        policies = [
            ("nirf.", ["nirf"], 400),
            ("placement.", ["nirf_data"], 400),
            ("intake.", ["nmc_seat_matrix", "mhtcet", "aicte_mirror", "nirf_data"], 400),
            ("students.", ["nirf_data"], 400),
            ("phd.", ["nirf_data"], 400),
            ("finance.", ["nirf_data"], 400),
            ("pmvl.", ["pmvl"], 400),
            ("identity.", ["aishe_dir", "pmvl", "ugc", "aishe_mirror", "nmc_seat_matrix", "mhtcet", "josaa", "nirf"], 730),
            ("location.", ["aishe_dir", "pmvl", "aishe_mirror", "ugc", "nmc_seat_matrix", "mhtcet", "nirf", "derived"], 730),
            ("cutoff.", ["josaa", "mhtcet"], 400),
            ("accreditation.", ["nba", "naac_mirror"], 1100),
            ("facility.", ["nirf_data"], 730),
        ]
        for p, order, age in policies:
            c.execute(
                """INSERT INTO attribute_policy VALUES (%s,%s,%s)
                   ON CONFLICT (attribute_prefix) DO UPDATE SET source_order=EXCLUDED.source_order,
                   max_age_days=EXCLUDED.max_age_days""",
                (p, order, age),
            )


_source_cache: dict[str, tuple[int, int]] = {}


def source(conn, code: str) -> tuple[int, int]:
    if code not in _source_cache:
        row = conn.execute("SELECT id, tier FROM source WHERE code=%s", (code,)).fetchone()
        if not row:
            raise KeyError(code)
        _source_cache[code] = (row[0], row[1])
    return _source_cache[code]


def add_claim(conn, *, entity_id: int, attribute: str, value, source_code: str, method: str,
              document_id: int | None, evidence: str | None, raw_value: str | None = None,
              academic_year: str | None = None, qualifiers: dict | None = None,
              locator: dict | None = None, entity_type: str = "institution",
              validation_ok: bool = True) -> int:
    """Insert a claim, or bump last_verified_at if the identical claim already exists.

    Emits a change_event when the same (entity, attribute, year, qualifiers, source) now has a new value.
    """
    sid, tier = source(conn, source_code)
    q = qualifiers or {}
    conf = TIER_WEIGHT.get(tier, 0.5) * METHOD_WEIGHT.get(method, 0.8) * (1.0 if validation_ok else 0.5)
    vj = Jsonb(value if isinstance(value, dict) else {"v": value})
    row = conn.execute(
        """INSERT INTO claim(entity_type, entity_id, attribute, value_json, raw_value, academic_year,
                             qualifiers, document_id, locator, evidence_text, method, source_id,
                             source_tier, confidence, status)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (entity_type, entity_id, attribute, coalesce(academic_year,''), qualifiers,
                        source_id, md5(value_json::text))
           DO UPDATE SET last_verified_at = now(), document_id = EXCLUDED.document_id,
                         locator = EXCLUDED.locator, evidence_text = EXCLUDED.evidence_text
           RETURNING id, (xmax = 0) AS inserted""",
        (entity_type, entity_id, attribute, vj, raw_value, academic_year, Jsonb(q), document_id,
         Jsonb(locator) if locator else None, evidence, method, sid, tier, round(conf, 3),
         "active" if validation_ok else "rejected"),
    ).fetchone()
    claim_id, inserted = row
    if inserted and attribute not in MULTI_VALUED:
        prev = conn.execute(
            """SELECT id, value_json FROM claim
               WHERE entity_type=%s AND entity_id=%s AND attribute=%s AND coalesce(academic_year,'')=coalesce(%s,'')
                 AND qualifiers=%s AND source_id=%s AND id<>%s AND status='active' AND superseded_by IS NULL""",
            (entity_type, entity_id, attribute, academic_year, Jsonb(q), sid, claim_id),
        ).fetchall()
        for pid, pval in prev:
            conn.execute("UPDATE claim SET superseded_by=%s, status='superseded' WHERE id=%s", (claim_id, pid))
            conn.execute(
                """INSERT INTO change_event(entity_id, attribute, academic_year, qualifiers, old_value,
                                            new_value, kind, claim_id) VALUES (%s,%s,%s,%s,%s,%s,'value_changed',%s)""",
                (entity_id, attribute, academic_year, Jsonb(q), Jsonb(pval), vj, claim_id),
            )
    return claim_id


def j(v):
    return json.dumps(v, ensure_ascii=False)


def bulk_add_claims(conn, rows: list[dict], source_code: str, method: str) -> dict:
    """Set-based add_claim for high-volume sources (cutoffs). Same semantics as add_claim:
    identical re-observation -> bump last_verified_at; new value for same scope -> supersede + change_event.
    Each row: entity_id, attribute, value, academic_year, qualifiers, document_id, locator, evidence, raw_value."""
    if not rows:
        return {"inserted": 0, "reverified": 0, "changed": 0}
    sid, tier = source(conn, source_code)
    conf = round(TIER_WEIGHT.get(tier, 0.5) * METHOD_WEIGHT.get(method, 0.8), 3)
    conn.execute("""CREATE TEMP TABLE IF NOT EXISTS _bulk_claim (entity_id bigint, attribute text, value_json jsonb,
                    raw_value text, academic_year text, qualifiers jsonb, document_id bigint, locator jsonb,
                    evidence_text text) ON COMMIT DELETE ROWS""")
    with conn.cursor().copy("COPY _bulk_claim FROM STDIN") as cp:
        for r in rows:
            v = r["value"]
            cp.write_row((r["entity_id"], r["attribute"], json.dumps(v if isinstance(v, dict) else {"v": v}, ensure_ascii=False),
                          r.get("raw_value"), r.get("academic_year"), json.dumps(r.get("qualifiers") or {}, ensure_ascii=False),
                          r.get("document_id"), json.dumps(r.get("locator")) if r.get("locator") else None, r.get("evidence")))
    conn.execute("DROP TABLE IF EXISTS _bulk_new")
    conn.execute("""CREATE TEMP TABLE _bulk_new AS
        WITH ins AS (
          INSERT INTO claim(entity_type, entity_id, attribute, value_json, raw_value, academic_year, qualifiers,
                            document_id, locator, evidence_text, method, source_id, source_tier, confidence)
          SELECT DISTINCT ON (entity_id, attribute, coalesce(academic_year,''), qualifiers, md5(value_json::text))
                 'institution', entity_id, attribute, value_json, raw_value, academic_year, qualifiers, document_id,
                 locator, evidence_text, %s, %s, %s, %s FROM _bulk_claim   -- sources repeat rows verbatim
          ON CONFLICT (entity_type, entity_id, attribute, coalesce(academic_year,''), qualifiers, source_id, md5(value_json::text))
          DO UPDATE SET last_verified_at = now(), document_id = EXCLUDED.document_id, locator = EXCLUDED.locator
          RETURNING id, (xmax = 0) AS inserted, entity_id, attribute, academic_year, qualifiers, value_json)
        SELECT * FROM ins""", (method, sid, tier, conf))
    ins, rev = conn.execute("SELECT count(*) FILTER (WHERE inserted), count(*) FILTER (WHERE NOT inserted) FROM _bulk_new").fetchone()
    changed = conn.execute("""
        WITH old AS (
          UPDATE claim o SET superseded_by = n.id, status = 'superseded'
          FROM _bulk_new n
          WHERE n.inserted AND o.entity_type='institution' AND o.entity_id = n.entity_id AND o.attribute = n.attribute
            AND coalesce(o.academic_year,'') = coalesce(n.academic_year,'') AND o.qualifiers = n.qualifiers
            AND o.source_id = %s AND o.id <> n.id AND o.status = 'active' AND o.superseded_by IS NULL
          RETURNING o.entity_id, o.attribute, o.academic_year, o.qualifiers, o.value_json AS old_value, n.value_json AS new_value, n.id)
        INSERT INTO change_event(entity_id, attribute, academic_year, qualifiers, old_value, new_value, kind, claim_id)
        SELECT entity_id, attribute, academic_year, qualifiers, old_value, new_value, 'value_changed', id FROM old
        RETURNING 1""", (sid,)).fetchall()
    conn.execute("TRUNCATE _bulk_claim")
    return {"inserted": ins, "reverified": rev, "changed": len(changed)}
