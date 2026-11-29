"""UGC: approved autonomous colleges (official PDF, 'as on' date in the title).

Layout: state headings ('ANDHRA PRADESH') and university headings precede tables of
S.NO. | NAME OF THE COLLEGE | YEAR OF CONFERMENT FOR THE FIRST TIME | PERIOD OF VALIDITY.
The state for each row is the nearest state heading above it (carried across pages).
Claims: identity.ugc_autonomous {status, first_conferred, valid_from, valid_to, expired}.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

import pymupdf

from .. import db
from ..fetch import Fetcher
from ..normalize import clean_ws, norm_state
from ..resolve import Resolver

log = logging.getLogger("ugc")
METHOD = "pdf_table_v1"
AUTONOMOUS = "https://www.ugc.gov.in/pdfnews/8688705_List-of-Autonomous-Colleges.pdf"
AY = re.compile(r"(20\d\d)\s*-\s*(20\d\d|\d\d)")
CURRENT_AY_START = 2026


def _c(x):
    return clean_ws((x or "").replace("\n", " "))


def parse_autonomous(body: bytes):
    pdf = pymupdf.open(stream=body, filetype="pdf")
    state = None
    for pi, page in enumerate(pdf):
        heads = []
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                txt = _c("".join(s["text"] for s in line["spans"]))
                st = norm_state(txt)
                if st and txt.upper() == txt:
                    heads.append((line["bbox"][1], st))
        for tb in page.find_tables().tables:
            hdr = [_c(x).upper() for x in tb.extract()[0]] if tb.extract() else []
            for ri, row in enumerate(tb.rows):
                cells = [_c(x) for x in tb.extract()[ri]]
                y = row.bbox[1]
                above = [s for hy, s in heads if hy <= y]
                if above:
                    state = above[-1]
                if len(cells) < 4 or not re.match(r"^\d+\.?$", cells[0]) or "COLLEGE" not in " ".join(hdr):
                    continue
                name, first, period = cells[1], cells[2], cells[3]
                ys = [int(a) for a, _ in AY.findall(period)]
                yield {"name": name, "state": state, "first": first, "valid_from": min(ys) if ys else None,
                       "valid_to": (max(ys) + 1) if ys else None, "period": period, "page": pi + 1,
                       "ev": " | ".join(cells)}


def _city(name: str) -> str | None:
    tail = re.split(r",", name)[-1] if "," in name else ""
    tail = re.sub(r"[-–]?\s*\d{3}\s?\d{3}.*$", "", tail).strip(" .-–")
    return tail.split()[-1] if tail else None


def run() -> dict:
    f = Fetcher(min_delay=2.0, timeout=180)
    doc = f.get(AUTONOMOUS, "ugc")
    recs = list(parse_autonomous(doc.body))
    tot = Counter(rows=len(recs), no_state=sum(1 for r in recs if not r["state"]))
    with db.tx() as c:
        R = Resolver(c)
        sid = db.source(c, "ugc")[0]
        rows = []
        for r in recs:
            iid = R.resolve(scheme="ugc_autonomous", value=f"{r['state']}|{r['name'].lower()}", name=r["name"],
                            state=r["state"], city=_city(r["name"]), kind="college", source_id=sid)
            vt = r["valid_to"]
            rows.append({"entity_id": iid, "attribute": "identity.ugc_autonomous",
                         "value": {"status": "autonomous", "first_conferred": r["first"], "period": r["period"],
                                   "valid_from_year": r["valid_from"], "valid_to_year": vt,
                                   "expired": bool(vt and vt <= CURRENT_AY_START)},
                         "raw_value": r["period"], "academic_year": None, "qualifiers": {"list_as_of": "2026-06-30"},
                         "document_id": doc.id, "locator": {"url": AUTONOMOUS, "page": r["page"]}, "evidence": r["ev"]})
            if r["state"]:
                rows.append({"entity_id": iid, "attribute": "location.state", "value": r["state"], "raw_value": r["state"],
                             "qualifiers": {}, "document_id": doc.id, "locator": {"url": AUTONOMOUS, "page": r["page"]},
                             "evidence": r["ev"]})
        res = db.bulk_add_claims(c, rows, "ugc", METHOD)
        tot.update({f"resolver_{k}": v for k, v in R.stats.items()})
        tot.update(res)
    log.info("UGC autonomous: %s", dict(tot))
    return dict(tot)
