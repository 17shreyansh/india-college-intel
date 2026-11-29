"""AISHE institution directory adapter (Tier 1 spine).

Input: the official directory export(s), e.g. "All Colleges AISHE Dashboard.xlsx" (AIKosh, OGL-India),
or the per-type downloads from https://dashboard.aishe.gov.in/hedirectory/ (University / College /
Standalone). Pass a local file or an https URL. The dashboard and AIKosh API reset connections from
non-Indian networks, so run this from India or download the file manually and pass --file.

Columns are mapped by header text, so the college, university and standalone layouts all work:
AISHE Code | Name | State | District | Year of Establishment | Location | College/University Type |
Management | Affiliated University Name | Affiliated University Type | Website ...
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
from collections import Counter
from pathlib import Path

import openpyxl

from .. import db
from ..fetch import RAW, Fetcher
from ..normalize import clean_ws, norm_state
from ..resolve import Resolver

log = logging.getLogger("aishe")
METHOD = "bulk_xlsx_v1"
CODE = re.compile(r"^[UCS]-\d{2,6}$")
FIELDS = {
    "code": ["aishe code", "aishe_code", "aishecode"],
    "name": ["name of the institution", "institution name", "name of institution", "college name", "name"],
    "state": ["state"], "district": ["district"],
    "est_year": ["year of establishment", "establishment year", "year of est"],
    "location": ["location"], "type": ["college type", "institution type", "standalone type", "type"],
    "management": ["management"], "aff_name": ["affiliated university name", "affiliating university", "university name"],
    "aff_type": ["affiliated university type", "university type"], "website": ["website", "web site"],
}


def _map_header(cells):
    low = [clean_ws(str(c or "")).lower() for c in cells]
    out: dict[str, int] = {}
    for exact in (True, False):          # exact header matches win over substring matches
        for k, alts in FIELDS.items():
            if k in out:
                continue
            for a in alts:
                hit = [i for i, h in enumerate(low) if (h == a if exact else a in h) and i not in out.values()]
                if hit:
                    out[k] = hit[0]
                    break
    if "aff_type" in out and "aff_name" not in out and "type" not in out:
        out["type"] = out.pop("aff_type")   # university file: 'University Type' is its own type
    return out if "code" in out and "name" in out else None


def _register_document(path_or_url: str) -> tuple[int, bytes]:
    if path_or_url.startswith("http"):
        d = Fetcher(min_delay=2.0).get(path_or_url, "aishe_dir")
        return d.id, d.body
    body = Path(path_or_url).read_bytes()
    sha = hashlib.sha256(body).hexdigest()
    key = f"{sha[:2]}/{sha}"
    (RAW / key).parent.mkdir(parents=True, exist_ok=True)
    (RAW / key).write_bytes(body)
    with db.tx() as c:
        sid = db.source(c, "aishe_dir")[0]
        row = c.execute(
            """INSERT INTO document(source_id,url,content_sha256,text_sha256,mime,http_status,bytes,storage_key)
               VALUES (%s,%s,%s,%s,%s,200,%s,%s) ON CONFLICT (url, content_sha256) DO UPDATE SET fetched_at=now()
               RETURNING id""",
            (sid, "file://" + Path(path_or_url).name, sha, sha,
             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", len(body), key)).fetchone()
    return row[0], body


def run(path_or_url: str, kind_hint: str | None = None) -> dict:
    if not path_or_url:
        raise SystemExit("aishe: pass --file <xlsx path or URL>")
    doc_id, body = _register_document(path_or_url)
    wb = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    tot = Counter()
    for ws in wb.worksheets:
        cols = None
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "aishe_dir")[0]
            for ri, row in enumerate(ws.iter_rows(values_only=True), 1):
                if cols is None:
                    cols = _map_header(row)
                    continue
                g = lambda k: clean_ws(str(row[cols[k]])) if k in cols and cols[k] < len(row) and row[cols[k]] is not None else None
                code = (g("code") or "").replace(" ", "").upper()
                if not CODE.match(code) or not g("name"):
                    tot["skipped"] += 1
                    continue
                kind = kind_hint or {"U": "university", "C": "college", "S": "standalone"}[code[0]]
                st = norm_state(g("state"))
                iid = R.resolve(scheme="aishe", value=code, name=g("name"), state=g("state"), kind=kind,
                                aishe_code=code, source_id=sid)
                c.execute("UPDATE institution SET kind=coalesce(kind,%s), district=coalesce(district,%s) WHERE id=%s",
                          (kind, g("district"), iid))
                ev = " | ".join(clean_ws(str(x)) for x in row if x is not None)
                kw = dict(source_code="aishe_dir", method=METHOD, document_id=doc_id, evidence=ev[:600],
                          locator={"sheet": ws.title, "row": ri})
                db.add_claim(c, entity_id=iid, attribute="identity.aishe_code", value=code, **kw)
                db.add_claim(c, entity_id=iid, attribute="identity.name", value=g("name"), raw_value=g("name"), **kw)
                db.add_claim(c, entity_id=iid, attribute="identity.kind", value=kind, **kw)
                if st:
                    db.add_claim(c, entity_id=iid, attribute="location.state", value=st, raw_value=g("state"), **kw)
                for k, attr in [("district", "location.district"), ("location", "location.area_type"),
                                ("type", "identity.type"), ("management", "identity.management"),
                                ("aff_name", "identity.affiliating_university"), ("website", "contact.website")]:
                    if v := g(k):
                        db.add_claim(c, entity_id=iid, attribute=attr, value=v, raw_value=v, **kw)
                if (y := g("est_year")) and re.fullmatch(r"\d{4}(\.0)?", y):
                    yi = int(float(y))
                    db.add_claim(c, entity_id=iid, attribute="identity.established_year", value=yi, raw_value=y,
                                 validation_ok=1800 <= yi <= 2027, **kw)
                tot["rows"] += 1
            for k, v in R.stats.items():
                tot[k] += v
        log.info("AISHE sheet %s: %s", ws.title, dict(tot))
    return dict(tot)
