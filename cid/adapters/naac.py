"""NAAC accreditation (grade, CGPA, cycle, declaration date) via a public research-data mirror.

naac.gov.in / assessmentonline.naac.gov.in are unreachable from outside India. NAAC's own
'list of accredited HEIs' spreadsheets are re-published on Mendeley Data (dataset fnxv9w77hf),
file LC_14082025.xlsx = list as on 14.08.2025 (sheets 'Universities', 'Colleges'; extra XLSTAT
sheets are the uploader's analysis and are ignored). Every row carries an AISHE code, so linking is by
hard key; the AISHE code + name agreement is measured and reported at load time.
Claims: accreditation.naac {grade, cgpa, cycle, declared, valid_to_estimate}, identity.naac_track_id.
NAAC accreditation is valid 5 years from declaration (7 for A++ under the 2020 framework is NOT assumed);
valid_to_estimate = declared + 5 years and is labelled as an estimate.
"""
from __future__ import annotations

import io
import logging
import re
from collections import Counter
from datetime import date

import openpyxl
from rapidfuzz import fuzz

from .. import db
from ..fetch import Fetcher
from ..normalize import clean_ws, norm_name
from ..resolve import Resolver

log = logging.getLogger("naac")
METHOD = "bulk_xlsx_v1"
FILES = [  # newest first
    ("https://data.mendeley.com/public-files/datasets/fnxv9w77hf/files/52733808-d28a-4b47-94a6-e212b2ae7b0c/file_downloaded",
     "2025-08-14"),
]
GRADES = {"A++", "A+", "A", "B++", "B+", "B", "C", "D"}
CODE = re.compile(r"^[UCS]-\d{1,6}$")


def rows(body: bytes):
    wb = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    for ws in wb.worksheets:
        if ws.title not in ("Universities", "Colleges"):
            continue
        it = ws.iter_rows(values_only=True)
        hdr = [clean_ws(str(h or "")).lower() for h in next(it)]
        ix = {h: i for i, h in enumerate(hdr)}
        for ri, r in enumerate(it, 2):
            g = lambda k: clean_ws(str(r[ix[k]])) if k in ix and r[ix[k]] is not None else None
            if not g("hei name"):
                continue
            yield {"sheet": ws.title, "row": ri, "name": g("hei name"), "track": g("track-id"),
                   "aishe": (g("aishe-id") or "").replace(" ", "").upper(), "univ": g("affiliating university"),
                   "address": g("address"), "cycle": g("current cycle number"), "cgpa": g("current cgpa"),
                   "grade": (g("current grade") or "").upper(), "declared": g("date of declaration"),
                   "ev": " | ".join(clean_ws(str(x)) for x in r if x is not None)[:600]}


def _date(s):
    m = re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s or "")
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


def run() -> dict:
    f = Fetcher(min_delay=2.0, timeout=180)
    tot = Counter()
    for url, as_of in FILES:
        doc = f.get(url, "naac_mirror")
        recs = list(rows(doc.body))
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "naac_mirror")[0]
            out = []
            for r in recs:
                if r["grade"] not in GRADES:
                    tot["bad_grade"] += 1
                    continue
                code = r["aishe"] if CODE.match(r["aishe"]) else None
                if code:
                    known = c.execute("SELECT canonical_name FROM institution WHERE aishe_code=%s", (code,)).fetchone()
                    if known:
                        agree = fuzz.token_set_ratio(norm_name(known[0]), norm_name(r["name"])) >= 80
                        tot["aishe_name_agree" if agree else "aishe_name_disagree"] += 1
                iid = R.resolve(scheme="naac_track", value=r["track"] or f"{r['sheet']}:{r['row']}", name=r["name"],
                                state=None, city=None, aishe_code=code,
                                kind="university" if r["sheet"] == "Universities" else "college", source_id=sid)
                d = _date(r["declared"])
                try:
                    cgpa = float(r["cgpa"])
                except (TypeError, ValueError):
                    cgpa = None
                base = dict(entity_id=iid, document_id=doc.id, evidence=r["ev"],
                            locator={"url": url, "sheet": r["sheet"], "row": r["row"], "list_as_of": as_of})
                out.append(dict(base, attribute="accreditation.naac", raw_value=r["grade"],
                                academic_year=None, qualifiers={"list_as_of": as_of},
                                value={"grade": r["grade"], "cgpa": cgpa, "cycle": r["cycle"],
                                       "declared": d.isoformat() if d else r["declared"],
                                       "valid_to_estimate": f"{d.year + 5}-{d.month:02d}-{d.day:02d}" if d else None,
                                       "expired_estimate": bool(d and date(d.year + 5, d.month, min(d.day, 28)) < date(2026, 11, 29))}))
                if r["track"]:
                    out.append(dict(base, attribute="identity.naac_track_id", value=r["track"], raw_value=r["track"]))
                if r["univ"]:
                    out.append(dict(base, attribute="identity.affiliating_university", value=r["univ"], raw_value=r["univ"]))
                if r["address"]:
                    out.append(dict(base, attribute="contact.address", value=r["address"], raw_value=r["address"]))
                tot[r["sheet"].lower()] += 1
            res = db.bulk_add_claims(c, out, "naac_mirror", METHOD)
            tot.update({f"resolver_{k}": v for k, v in R.stats.items()})
            tot.update(res)
    log.info("NAAC: %s", dict(tot))
    return dict(tot)
