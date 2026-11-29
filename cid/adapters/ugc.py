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
from ..normalize import STATES, clean_ws, norm_state, pincode_state

STATES_UPPER = {k.upper(): v for k, v in STATES.items()}
from ..resolve import Resolver

log = logging.getLogger("ugc")
METHOD = "pdf_table_v1"
AUTONOMOUS = "https://www.ugc.gov.in/pdfnews/8688705_List-of-Autonomous-Colleges.pdf"
AY = re.compile(r"(20\d\d)\s*-\s*(20\d\d|\d\d)")
CURRENT_AY_START = 2026


def _c(x):
    return clean_ws((x or "").replace("\n", " "))


def parse_autonomous(body: bytes):
    """Headings 'STATE: X' and 'AFFILIATING UNIVERSITY: Y' precede each college table (carried across pages)."""
    pdf = pymupdf.open(stream=body, filetype="pdf")
    state = univ = None
    for pi, page in enumerate(pdf):
        heads = []
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                txt = _c("".join(s["text"] for s in line["spans"]))
                if m := re.match(r"^STATE\s*:\s*(.+)$", txt, re.I):
                    heads.append((line["bbox"][1], "state", norm_state(m.group(1)) or _c(m.group(1)).title()))
                elif m := re.match(r"^AFFILIATING UNIVERSITY\s*:\s*(.+)$", txt, re.I):
                    heads.append((line["bbox"][1], "univ", _c(m.group(1)).rstrip(".")))
        heads.sort(key=lambda h: h[0])
        for tb in page.find_tables().tables:
            data = tb.extract()
            first_row = " ".join(_c(x).upper() for x in data[0]) if data else ""
            # College tables: headed 'NAME OF THE COLLEGE', or a header-less continuation starting at a serial no.
            # The front summary table ('NAME OF STATE' / 'UNIVERSITY NAME') is skipped.
            if not data or "NAME OF STATE" in first_row or "UNIVERSITY NAME" in first_row or not (
                    "NAME OF THE COLLEGE" in first_row or re.match(r"^\d+\.?$", _c(data[0][0]))):
                continue
            for ri, row in enumerate(tb.rows):
                y = row.bbox[1]
                for hy, kind, val in heads:
                    if hy <= y:
                        if kind == "state":
                            state = val
                        else:
                            univ = val
                            # The PDF omits some STATE headings (e.g. Odisha): a university heading that names
                            # a state ('ODISHA UNIVERSITY OF HEALTH SCIENCES') switches to that state.
                            named = _state_in(val)
                            if named and named != state:
                                state = named
                cells = [_c(x) for x in data[ri]]
                if len(cells) < 4 or not re.match(r"^\d+\.?$", cells[0]) or norm_state(cells[1]):
                    continue        # summary-table continuation rows carry a state name, not a college
                name, first, period = cells[1], cells[2], cells[3]
                ys = [int(a) for a, _ in AY.findall(period)]
                # Headings are sometimes missing from the PDF; a pincode in the name is the stronger signal.
                pst = pincode_state(name)
                if pst and pst != state:
                    state_src = "pincode"
                else:
                    state_src = "heading"
                yield {"name": name, "state": pst or state, "state_src": state_src, "university": univ, "first": first,
                       "valid_from": min(ys) if ys else None, "valid_to": (max(ys) + 1) if ys else None,
                       "period": period, "page": pi + 1, "ev": " | ".join(cells)}


def _state_in(text: str) -> str | None:
    t = " " + re.sub(r"[^A-Za-z ]", " ", text).upper() + " "
    for k in sorted(STATES_UPPER, key=len, reverse=True):
        if f" {k} " in t:
            return STATES_UPPER[k]
    return None


def _city(name: str) -> str | None:
    tail = re.split(r",", name)[-1] if "," in name else ""
    tail = re.sub(r"[-–]?\s*\d{3}\s?\d{3}.*$", "", tail).strip(" .-–")
    return tail.split()[-1] if tail else None


def run() -> dict:
    f = Fetcher(min_delay=2.0, timeout=180)
    doc = f.get(AUTONOMOUS, "ugc")
    recs, seen = [], {}
    for r in parse_autonomous(doc.body):     # rows split across a page break repeat the serial: keep the fuller
        sn = r["ev"].split(" | ")[0].rstrip(".")
        if sn not in seen or len(r["name"]) > len(seen[sn]["name"]):
            seen[sn] = r
    recs = list(seen.values())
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
            if r["university"]:
                rows.append({"entity_id": iid, "attribute": "identity.affiliating_university", "value": r["university"],
                             "raw_value": r["university"], "qualifiers": {}, "document_id": doc.id,
                             "locator": {"url": AUTONOMOUS, "page": r["page"]}, "evidence": r["ev"]})
            if r["state"]:
                rows.append({"entity_id": iid, "attribute": "location.state", "value": r["state"], "raw_value": r["state"],
                             "qualifiers": {}, "document_id": doc.id, "locator": {"url": AUTONOMOUS, "page": r["page"]},
                             "evidence": r["ev"]})
        res = db.bulk_add_claims(c, rows, "ugc", METHOD)
        tot.update({f"resolver_{k}": v for k, v in R.stats.items()})
        tot.update(res)
    log.info("UGC autonomous: %s", dict(tot))
    return dict(tot)
