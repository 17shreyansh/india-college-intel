#!/usr/bin/env python3
"""Independent quality audit, appended to REPORT.md.

1. Evidence re-verification: a random sample of served claims is re-checked against the immutable raw
   document they cite (value text must occur in that document's text). Catches locator/storage bugs.
2. Cross-source corroboration (precision proxy, no human labels needed):
   * NIRF self-reported MBBS-level intake vs NMC seat matrix (same college, nearest year)
   * NIRF UG-4yr sanctioned intake vs MHT-CET course-level sanctioned intake (sum over courses)
   * Entity-resolution sanity: entities holding >1 value of a unique key (must be 0)
"""
import random
import re
import sys
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cid import db  # noqa: E402

random.seed(7)
RAW = db.ROOT / "data" / "raw"
_text_cache: dict[str, str] = {}


def doc_text(key: str, mime: str | None) -> str:
    if key not in _text_cache:
        b = (RAW / key).read_bytes()
        if b[:4] == b"%PDF":
            t = " ".join(p.get_text() for p in pymupdf.open(stream=b, filetype="pdf"))
        elif b[:2] == b"PK":   # xlsx: read cell values (the raw bytes are zip-compressed)
            import io
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True)
            t = " ".join(str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for v in row
                         if v is not None)
        else:
            t = re.sub(r"<[^>]+>", " ", b.decode("utf-8", "ignore"))
        _text_cache[key] = re.sub(r"\s+", "", t)
    return _text_cache[key]


def main():
    out = ["", "## Quality audit", ""]
    with db.tx() as c:
        # 1. evidence re-verification, stratified by source
        rows = c.execute("""
            SELECT * FROM (
              SELECT r.source_code, r.attribute, r.raw_value, d.storage_key, d.mime,
                     row_number() OVER (PARTITION BY r.source_code ORDER BY md5(r.claim_id::text)) rn
              FROM resolved_claim r JOIN document d ON d.id = r.document_id
              WHERE r.raw_value IS NOT NULL AND length(r.raw_value) BETWEEN 1 AND 200) x
            WHERE rn <= 150""").fetchall()
        res: dict[str, list[int]] = {}
        for src, attr, raw, key, mime, _ in rows:
            ok = re.sub(r"\s+", "", raw) in doc_text(key, mime) or \
                re.sub(r"\s+", "", raw.replace("'", "&#39;").replace("&", "&amp;")) in doc_text(key, mime)
            res.setdefault(src, [0, 0])
            res[src][0] += ok
            res[src][1] += 1
        out += ["**Evidence re-verification** (random served claims; raw value must occur in the cited stored document):", "",
                "| Source | Sampled | Verified | Rate |", "|---|---|---|---|"]
        for src, (ok, n) in sorted(res.items()):
            out.append(f"| {src} | {n} | {ok} | {ok / n:.1%} |")

        # 2a. NIRF intake vs MHT-CET sanctioned intake (Maharashtra engineering, UG 4-year)
        pairs = c.execute("""
            WITH cet AS (SELECT entity_id, sum((value_json->>'v')::int) seats FROM resolved_claim
                         WHERE source_code='mhtcet' AND attribute='intake.sanctioned' GROUP BY 1),
                 nirf AS (SELECT DISTINCT ON (entity_id) entity_id, (value_json->>'v')::int seats, academic_year
                          FROM resolved_claim WHERE source_code='nirf_data' AND attribute='intake.sanctioned'
                            AND qualifiers->>'program_level'='UG-4yr' ORDER BY entity_id, academic_year DESC)
            SELECT cet.seats, nirf.seats FROM cet JOIN nirf USING (entity_id)""").fetchall()
        out += ["", "**Cross-source corroboration** (independent sources about the same institution):", "",
                "| Check | Pairs | Exact | Within 20% | Note |", "|---|---|---|---|---|"]
        if pairs:
            ex = sum(a == b for a, b in pairs)
            w20 = sum(abs(a - b) <= 0.2 * max(a, b) for a, b in pairs)
            out.append(f"| MHT-CET 2026-27 FE intake vs NIRF UG-4yr sanctioned intake (latest) | {len(pairs)} | "
                       f"{ex / len(pairs):.0%} | {w20 / len(pairs):.0%} | years differ (NIRF lags ~2-3 yrs); large gaps flag mis-matches or intake growth |")
        # 2b. NMC MBBS seats vs NIRF intake for medical colleges (UG 5.5-year programmes report as UG-5yr / UG-6yr)
        pairs = c.execute("""
            WITH nmc AS (SELECT entity_id, (value_json->>'v')::int seats FROM resolved_claim WHERE attribute='intake.mbbs_seats'),
                 nirf AS (SELECT DISTINCT ON (entity_id) entity_id, (value_json->>'v')::int seats FROM resolved_claim
                          WHERE source_code='nirf_data' AND attribute='intake.sanctioned'
                            AND qualifiers->>'category'='Medical' AND qualifiers->>'program_level' IN ('UG-5yr','UG-6yr','UG-5.5yr')
                          ORDER BY entity_id, academic_year DESC)
            SELECT nmc.seats, nirf.seats FROM nmc JOIN nirf USING (entity_id)""").fetchall()
        if pairs:
            ex = sum(a == b for a, b in pairs)
            w20 = sum(abs(a - b) <= 0.2 * max(a, b) for a, b in pairs)
            out.append(f"| NMC 2026-27 MBBS seats vs NIRF Medical UG sanctioned intake (latest) | {len(pairs)} | "
                       f"{ex / len(pairs):.0%} | {w20 / len(pairs):.0%} | seat increases since NIRF's data year explain most gaps |")
        # 2c. AICTE approved UG intake (mirror) vs MHT-CET sanctioned FE intake (official), Maharashtra 2025/26
        pairs = c.execute("""
            WITH cet AS (SELECT entity_id, sum((value_json->>'v')::int) seats FROM resolved_claim
                         WHERE source_code='mhtcet' AND attribute='intake.sanctioned' GROUP BY 1),
                 ai AS (SELECT entity_id, sum((value_json->>'v')::int) seats FROM resolved_claim
                        WHERE source_code='aicte_mirror' AND attribute='intake.approved'
                          AND qualifiers->>'level'='UNDER GRADUATE' AND qualifiers->>'programme' ILIKE 'ENGINEERING%%'
                        GROUP BY 1)
            SELECT cet.seats, ai.seats FROM cet JOIN ai USING (entity_id)""").fetchall()
        if pairs:
            ex = sum(a == b for a, b in pairs)
            w20 = sum(abs(a - b) <= 0.2 * max(a, b) for a, b in pairs)
            out.append(f"| MHT-CET 2026-27 FE intake vs AICTE (mirror) 2025-26 UG engineering intake | {len(pairs)} | "
                       f"{ex / len(pairs):.0%} | {w20 / len(pairs):.0%} | validates the AICTE mirror and the entity links |")
        # 3. unique-key integrity
        dup = c.execute("""SELECT count(*) FROM (SELECT institution_id, scheme FROM institution_identifier
                           WHERE scheme IN ('aishe','nmc_college','nirf_inst','mhtcet_inst','josaa_inst','aicte_id','naac_track') GROUP BY 1,2 HAVING count(*)>1) x""").fetchone()[0]
        out += ["", f"**Entity integrity:** institutions holding two different values of a unique key "
                    f"(AISHE / NMC / NIRF / MHT-CET / JoSAA / AICTE / NAAC): **{dup}** (must be 0).", ""]
    rep = db.ROOT / "REPORT.md"
    txt = rep.read_text()
    txt = txt.split("\n## Quality audit")[0].rstrip() + "\n" + "\n".join(out) + "\n"
    rep.write_text(txt)
    print("\n".join(out))


if __name__ == "__main__":
    main()
