"""AISHE institution directory via a verified public mirror (the official dashboard is geo-blocked from
outside India).

Mirror: github.com/BrahmjotSingh0/aishe-institutions-list (MIT; data sourced from the AISHE dashboard's
institution directory, OGL-India), pinned to a commit for reproducibility.
Verification (2026-11-29) against government-published AISHE codes (PM-Vidyalaxmi list, 1,529 codes):
96.3% present, name agreement 99.0%, state agreement 99.5%. It is therefore stored as its own source
('aishe_mirror', tier 3) ranked BELOW official sources: an official record always wins a disagreement.
When the official AISHE file is available, `run.py aishe --file ...` supersedes it.

Claims: identity.aishe_code, identity.name, identity.kind, location.state, location.district.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter

from .. import db
from ..fetch import Fetcher
from ..normalize import clean_ws, norm_state
from ..resolve import Resolver

log = logging.getLogger("aishe_mirror")
METHOD = "bulk_json_v1"
COMMIT = "0fc395ecb9d3e60d76ddeb9ce0d3853d4b52282e"
URL = f"https://raw.githubusercontent.com/BrahmjotSingh0/aishe-institutions-list/{COMMIT}/data/institutions.json"
CODE = re.compile(r"^[UCSR]-\d{1,6}$")
KIND = {"U": "university", "C": "college", "S": "standalone", "R": "research_institute"}
ORDER = {"U": 0, "S": 1, "R": 2, "C": 3}   # universities first: colleges often mention them


def run(batch: int = 2000) -> dict:
    doc = Fetcher(min_delay=1.0, timeout=180).get(URL, "aishe_mirror")
    data = json.loads(doc.body)
    recs, seen = [], set()
    for i, x in enumerate(data):
        code = (x.get("aishe_code") or "").strip().upper()
        if not CODE.match(code) or code in seen or not x.get("name"):
            continue
        seen.add(code)
        recs.append((i, code, clean_ws(x["name"]), x.get("state"), clean_ws(x.get("district") or "") or None))
    recs.sort(key=lambda r: (ORDER[r[1][0]], r[3] or "", r[1]))
    log.info("AISHE mirror: %d unique coded records", len(recs))
    tot = Counter()
    for start in range(0, len(recs), batch):
        chunk = recs[start:start + batch]
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "aishe_mirror")[0]
            rows = []
            for i, code, name, state, district in chunk:
                kind = KIND[code[0]]
                iid = R.resolve(scheme="aishe", value=code, name=name, state=state, city=district, kind=kind,
                                aishe_code=code, source_id=sid)
                c.execute("""UPDATE institution SET kind=coalesce(kind,%s), district=coalesce(district,%s),
                             aishe_code=coalesce(aishe_code,%s) WHERE id=%s
                             AND NOT EXISTS (SELECT 1 FROM institution o WHERE o.aishe_code=%s AND o.id<>%s)""",
                          (kind, district, code, iid, code, iid))
                ev = f"{code} | {name} | {state} | {district or ''}"
                base = dict(entity_id=iid, document_id=doc.id, evidence=ev, locator={"url": URL, "index": i})
                rows += [dict(base, attribute="identity.aishe_code", value=code, raw_value=code),
                         dict(base, attribute="identity.name", value=name, raw_value=name),
                         dict(base, attribute="identity.kind", value=kind)]
                if st := norm_state(state):
                    rows.append(dict(base, attribute="location.state", value=st, raw_value=state))
                if district:
                    rows.append(dict(base, attribute="location.district", value=district, raw_value=district))
            res = db.bulk_add_claims(c, rows, "aishe_mirror", METHOD)
            for k, v in R.stats.items():
                tot[k] += v
            for k, v in res.items():
                tot["claims_" + k] += v
        log.info("  %d/%d %s", min(start + batch, len(recs)), len(recs), dict(tot))
    tot["records"] = len(recs)
    return dict(tot)
