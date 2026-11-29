"""NMC UG (MBBS) seat matrix adapter.

Revisions are processed oldest -> newest so that each newer value supersedes the older claim and
emits a change_event (seat increases, approvals after appeal, colleges dropped).
Claims: intake.mbbs_seats (total for the AY), intake.mbbs_seats_renewed, intake.mbbs_seats_increased,
        identity.nmc_code, identity.management, identity.name, location.state.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

import pymupdf

from .. import db
from ..fetch import Fetcher, FetchError
from ..normalize import clean_ws, norm_name, norm_state, parse_int
from ..resolve import Resolver

log = logging.getLogger("nmc")
METHOD = "pdf_table_v1"
# (url, as_of, academic_year) oldest first
REVISIONS = [
    ("https://nmc.org.in/whats-new/download/1812", "2026-07-14", "2026-27"),
    ("https://nmc.org.in/whats-new/download/1024", "2026-09-01", "2026-27"),
    ("https://nmc.org.in/whats-new/download/1870", "2026-09-18", "2026-27"),
]
CODE = re.compile(r"^[A-Z]{2,4}/\d{2,4}/[A-Z]{1,2}/\d+$")


def _c(x):
    return clean_ws((x or "").replace("\n", " "))


def rows(body: bytes):
    pdf = pymupdf.open(stream=body, filetype="pdf")
    for pi, page in enumerate(pdf):
        ptxt = re.sub(r"\s+", "", page.get_text())
        for ti, tb in enumerate(page.find_tables().tables):
            for ri, r in enumerate(tb.extract()):
                r = [_c(x) for x in r]
                ci = next((i for i, x in enumerate(r)
                           if CODE.match(x.replace(" ", "")) or x.lower() == "new establishment"), None)
                if ci is None or ci < 1 or len(r) < ci + 4:
                    continue
                nums = [parse_int(x) for x in r[ci + 3:]]
                total = next((n for n in reversed(nums) if n is not None), None)
                yield {"state": r[ci - 1], "code": r[ci].replace(" ", ""), "name": r[ci + 1], "mgmt": r[ci + 2],
                       "renewed": nums[0] if nums else None,
                       "increased": nums[-2] if len(nums) >= 2 else None, "total": total,
                       "raw_total": next((x for x in reversed(r[ci + 3:]) if parse_int(x) is not None), None),
                       "_loc": {"page": pi + 1, "table": ti, "row": ri}, "_ev": " | ".join(x for x in r if x),
                       "_ptxt": ptxt}


def run() -> dict:
    f = Fetcher(min_delay=2.0)
    tot = Counter()
    for url, as_of, ay in REVISIONS:
        try:
            doc = f.get(url, "nmc_seat_matrix")
        except FetchError as e:
            log.warning("%s", e)
            tot["fetch_error"] += 1
            continue
        if doc.body[:4] != b"%PDF":
            tot["not_pdf"] += 1
            continue
        n = 0
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "nmc_seat_matrix")[0]
            for rec in rows(doc.body):
                if rec["total"] is None or not rec["name"]:
                    continue
                if re.sub(r"\s+", "", rec["code"]) not in rec["_ptxt"]:
                    tot["ungrounded"] += 1
                    continue
                new_est = rec["code"].lower() == "newestablishment"
                if new_est:   # no NMC code assigned yet: key on state + normalised name
                    scheme, value = "nmc_new", f"{norm_state(rec['state'])}|{norm_name(rec['name'])}"
                else:
                    scheme, value = "nmc_college", rec["code"]
                iid = R.resolve(scheme=scheme, value=value, name=rec["name"], state=rec["state"],
                                kind="college", source_id=sid)
                kw = dict(source_code="nmc_seat_matrix", method=METHOD, document_id=doc.id, evidence=rec["_ev"],
                          locator={"url": url, "as_of": as_of, **rec["_loc"]})
                ok = 0 <= rec["total"] <= 500
                db.add_claim(c, entity_id=iid, attribute="intake.mbbs_seats", value=rec["total"], raw_value=rec["raw_total"],
                             academic_year=ay, qualifiers={"program": "MBBS"}, validation_ok=ok, **kw)
                if rec["renewed"] is not None:
                    db.add_claim(c, entity_id=iid, attribute="intake.mbbs_seats_renewed", value=rec["renewed"],
                                 academic_year=ay, qualifiers={"program": "MBBS"}, **kw)
                if rec["increased"] is not None:
                    db.add_claim(c, entity_id=iid, attribute="intake.mbbs_seats_increased", value=rec["increased"],
                                 academic_year=ay, qualifiers={"program": "MBBS"}, **kw)
                if new_est:
                    db.add_claim(c, entity_id=iid, attribute="identity.nmc_status", value="new_establishment", **kw)
                else:
                    db.add_claim(c, entity_id=iid, attribute="identity.nmc_code", value=rec["code"], **kw)
                db.add_claim(c, entity_id=iid, attribute="identity.name", value=rec["name"], raw_value=rec["name"], **kw)
                if rec["mgmt"]:
                    db.add_claim(c, entity_id=iid, attribute="identity.management", value=rec["mgmt"], **kw)
                if st := norm_state(rec["state"]):
                    db.add_claim(c, entity_id=iid, attribute="location.state", value=st, raw_value=rec["state"], **kw)
                n += 1
            log.info("NMC %s as of %s: %d colleges; resolver %s", url, as_of, n, dict(R.stats))
        tot[f"rows_{as_of}"] = n
    return dict(tot)
