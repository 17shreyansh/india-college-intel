"""NBA (National Board of Accreditation) accredited programmes.

The 'Accredited Programs' section links one page per discipline/tier (Engineering UG Tier I/II, PG,
Diploma, Management, Pharmacy, MCA, Architecture, Hospitality ...). Each page is a single table:
Name of the Institution | Program | Level | Accreditation Status | Accreditation Period.
Claims (entity = institution): accreditation.nba {program, level, status, period, valid_from, valid_to}
scoped by academic_year = last accredited AY, qualifiers {discipline, program, level}.
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from urllib.parse import urljoin

import lxml.html as L

from .. import db
from ..fetch import Fetcher, FetchError
from ..normalize import clean_ws
from ..resolve import Resolver

log = logging.getLogger("nba")
METHOD = "html_table_v1"
HOME = "https://www.nbaind.org/"
AY = re.compile(r"(20\d\d)\s*[-–]\s*(\d{2,4})")
CURRENT_YEAR = 2026


def discipline_pages(f: Fetcher) -> dict[str, str]:
    doc = f.get(HOME, "nba")
    t = L.fromstring(doc.body)
    pages = {}
    for a in t.xpath('//a[contains(@href,"AccreditedProgram?ID=")]'):
        label = clean_ws(a.text_content())
        # The menu splits one discipline over two links ('Engineering(UG Tier I/', 'Tier II'); keep the parent text.
        parent = clean_ws(a.getparent().text_content()) if a.getparent() is not None else label
        url = urljoin(HOME, a.get("href"))
        pages.setdefault(url, label if len(label) > 6 else f"{parent[:40]} {label}")
    return {v: k for k, v in pages.items()}


def parse(body: bytes):
    t = L.fromstring(body)
    tables = t.xpath("//table")
    if not tables:
        return
    tb = max(tables, key=lambda x: len(x.xpath(".//tr")))
    rows = tb.xpath(".//tr")
    hdr = [clean_ws(c.text_content()).lower() for c in rows[0].xpath("./th|./td")]
    for ri, tr in enumerate(rows[1:], 1):
        cells = [clean_ws(c.text_content()) for c in tr.xpath("./td")]
        if len(cells) < 5 or not cells[0]:
            continue
        yield {"institution": cells[0], "program": cells[1], "level": cells[2], "status": cells[3],
               "period": cells[4], "_row": ri, "_ev": " | ".join(cells)}


def period_years(period: str) -> tuple[int | None, int | None]:
    """Validity window as calendar years (accreditation ends 30 June / 31 December of the last year).
    'Academic Year 2024-25, 2025-26, 2026-27' -> (2024, 2027); '1st January 2026 to 31st December 2028' ->
    (2026, 2028); '3 YEARS W.E.F. 01-07-2017' -> (2017, 2020)."""
    ays = AY.findall(period)
    if ays:
        starts = sorted(int(a) for a, _ in ays)
        return starts[0], starts[-1] + 1
    years = sorted(int(y) for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", period))
    if not years:
        return None, None
    m = re.search(r"(\d+)\s*YEARS?\s*W\.?E\.?F", period, re.I)
    if m:
        return years[0], years[0] + int(m.group(1))
    return years[0], years[-1]


def _city(name: str) -> str | None:
    parts = [p.strip(" .()") for p in re.split(r"[,(]", name) if p.strip(" .()")]
    return parts[-1] if len(parts) > 1 and len(parts[-1]) < 40 else None


def run() -> dict:
    f = Fetcher(min_delay=2.0, timeout=180)
    tot = Counter()
    for label, url in discipline_pages(f).items():
        try:
            doc = f.get(url, "nba")
        except FetchError as e:
            log.warning("%s", e)
            tot["fetch_error"] += 1
            continue
        recs = list(parse(doc.body))
        by_inst = defaultdict(list)
        for r in recs:
            by_inst[r["institution"]].append(r)
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "nba")[0]
            rows = []
            for name, rs in by_inst.items():
                iid = R.resolve(scheme="nba_name", value=name.lower(), name=name, state=None, city=_city(name),
                                source_id=sid)
                for r in rs:
                    vf, vt = period_years(r["period"])
                    rows.append({"entity_id": iid, "attribute": "accreditation.nba",
                                 "value": {"status": r["status"], "period": r["period"], "valid_from_year": vf,
                                           "valid_to_year": vt, "expired": bool(vt and vt < CURRENT_YEAR)},
                                 "raw_value": r["status"], "academic_year": f"{vt - 1}-{str(vt)[2:]}" if vt else None,
                                 "qualifiers": {"discipline": label, "program": r["program"], "level": r["level"]},
                                 "document_id": doc.id, "locator": {"url": url, "row": r["_row"]}, "evidence": r["_ev"]})
            res = db.bulk_add_claims(c, rows, "nba", METHOD)
            log.info("NBA %s: %d programmes at %d institutions %s; resolver %s", label, len(rows), len(by_inst), res,
                     dict(R.stats))
            tot["programmes"] += len(rows)
            tot["institutions"] += len(by_inst)
    return dict(tot)
