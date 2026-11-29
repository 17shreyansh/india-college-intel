"""PM-Vidyalaxmi Quality Higher Education Institutions (QHEI) list.

The Ministry of Education's QHEI list carries official AISHE codes; public-sector banks republish it
as PDF. It is the richest freely reachable AISHE-code crosswalk: every row gives an AISHE code +
name + state + management, so fuzzy matches onto NIRF entities attach a canonical AISHE key.
Claims: identity.aishe_code, identity.name, identity.management, location.state, pmvl.qhei_category.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

import pymupdf

from .. import db
from ..fetch import Fetcher, FetchError
from ..normalize import clean_ws, norm_state
from ..resolve import Resolver

log = logging.getLogger("pmvl")
METHOD = "pdf_table_v1"
# Newest first: the latest list wins identity claims; older lists corroborate / add delisted rows.
LISTS = [
    ("https://www.canarabank.bank.in/documents/d/guest/1441-pm-vidyalaxmi-01102026", "2026-10-01"),
    ("https://jkb.bank.in/sites/default/files/PM_VL_Institutes_14.05.2026%20(1).pdf", "2026-05-14"),
    ("https://www.unionbankofindia.bank.in/pdf/Annexure-I-11-02-26.pdf", "2026-02-11"),
    ("https://www.indianbank.bank.in/wp-content/uploads/2025/12/PM-VIDYALAXMI-904-QHEI.pdf", "2025-12"),
]
CODE = re.compile(r"^[UCS]-\d{2,6}$")


def _c(x):
    return clean_ws((x or "").replace("\n", " "))


def rows_from_pdf(body: bytes):
    pdf = pymupdf.open(stream=body, filetype="pdf")
    cols = None
    for pi, page in enumerate(pdf):
        ptxt = re.sub(r"\s+", "", page.get_text())
        for ti, tb in enumerate(page.find_tables().tables):
            for ri, r in enumerate(tb.extract()):
                r = [_c(x) for x in r]
                low = [x.lower() for x in r]
                if any("aishe" in x for x in low):
                    cols = {
                        "code": next(i for i, x in enumerate(low) if "aishe" in x),
                        "name": next((i for i, x in enumerate(low) if "name" in x and "state" not in x), None),
                        "state": next((i for i, x in enumerate(low) if "state" in x), None),
                        "mgmt": next((i for i, x in enumerate(low) if "management" in x), None),
                        "cat": next((i for i, x in enumerate(low) if "category" in x), None),
                    }
                    if cols["name"] is None:   # e.g. header '952 QHEIs (Quality Higher Education Institutions)'
                        used = {v for v in cols.values() if v is not None}
                        cols["name"] = next((i for i, x in enumerate(low) if i not in used
                                             and not re.match(r"^(s\.?\s*no|sl|sr)", x)), None)
                    continue
                if not cols:
                    continue
                code = r[cols["code"]].replace(" ", "") if cols["code"] < len(r) else ""
                if not CODE.match(code):
                    continue
                g = lambda k: r[cols[k]] if cols.get(k) is not None and cols[k] < len(r) else None
                yield {"code": code, "name": g("name"), "state": g("state"), "mgmt": g("mgmt"), "cat": g("cat"),
                       "_loc": {"page": pi + 1, "table": ti, "row": ri}, "_ev": " | ".join(x for x in r if x),
                       "_grounded": re.sub(r"\s+", "", code) in ptxt}


def run() -> dict:
    f = Fetcher(min_delay=2.0)
    tot = Counter()
    for url, as_of in LISTS:
        try:
            doc = f.get(url, "pmvl")
        except FetchError as e:
            log.warning("%s", e)
            tot["fetch_error"] += 1
            continue
        if doc.body[:4] != b"%PDF":
            tot["not_pdf"] += 1
            continue
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "pmvl")[0]
            n = 0
            for rec in rows_from_pdf(doc.body):
                if not rec["name"] or not rec["_grounded"] or len(rec["name"].split()) < 2:   # page-break fragments
                    tot["skipped"] += 1
                    continue
                kind = {"U": "university", "C": "college", "S": "standalone"}[rec["code"][0]]
                iid = R.resolve(scheme="aishe", value=rec["code"], name=rec["name"], state=rec["state"],
                                kind=kind, aishe_code=rec["code"], source_id=sid)
                c.execute("UPDATE institution SET kind=coalesce(kind,%s) WHERE id=%s", (kind, iid))
                kw = dict(source_code="pmvl", method=METHOD, document_id=doc.id, evidence=rec["_ev"],
                          academic_year=None, qualifiers={"list_as_of": as_of},
                          locator={"url": url, **rec["_loc"]})
                db.add_claim(c, entity_id=iid, attribute="identity.aishe_code", value=rec["code"], **kw)
                db.add_claim(c, entity_id=iid, attribute="identity.kind", value=kind, **kw)
                db.add_claim(c, entity_id=iid, attribute="identity.name", value=rec["name"], raw_value=rec["name"], **kw)
                if st := norm_state(rec["state"]):
                    db.add_claim(c, entity_id=iid, attribute="location.state", value=st, raw_value=rec["state"], **kw)
                if rec["mgmt"]:
                    db.add_claim(c, entity_id=iid, attribute="identity.management", value=rec["mgmt"], **kw)
                if rec["cat"]:
                    db.add_claim(c, entity_id=iid, attribute="pmvl.qhei_category", value=rec["cat"], **kw)
                n += 1
            tot["rows"] += n
            log.info("PMVL %s (%s): %d rows; resolver %s", url, as_of, n, dict(R.stats))
            for k, v in R.stats.items():
                tot[k] += v
    return dict(tot)
