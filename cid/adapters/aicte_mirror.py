"""AICTE approved institutes + programme-wise approved intake (2025-26) via a public mirror.

facilities.aicte-india.org is unreachable from outside India and india-aicte.org serves a bot
challenge (not bypassed). github.com/anburocky3/indian-colleges-data mirrors the AICTE dashboard
(per-state files with programmes; last grabbed 2025-10-30, academic year 2025-26), pinned to a commit.
Stored as source 'aicte_mirror' (tier 3), ranked below official sources; verified at load time against
the Maharashtra CET seat matrix where both exist (see scripts/audit.py).
Claims: identity.aicte_id, identity.aicte_type, identity.women_only, identity.minority, contact.address,
location.district, identity.affiliating_university, intake.approved (per programme/course/shift).
"""
from __future__ import annotations

import json
import logging
from collections import Counter

from .. import db
from ..fetch import Fetcher
from ..normalize import clean_ws, norm_state, parse_int
from ..resolve import Resolver

log = logging.getLogger("aicte_mirror")
METHOD = "bulk_json_v1"
COMMIT = "12fe687c78a29de687bd1e1723ba6c0cd23ab40d"
BASE = f"https://raw.githubusercontent.com/anburocky3/indian-colleges-data/{COMMIT}/data/states/"
STATE_FILES = ["andaman-and-nicobar-islands", "andhra-pradesh", "arunachal-pradesh", "assam", "bihar", "chandigarh",
               "chhattisgarh", "dadra-and-nagar-haveli", "daman-and-diu", "delhi", "goa", "gujarat", "haryana",
               "himachal-pradesh", "jammu-and-kashmir", "jharkhand", "karnataka", "kerala", "madhya-pradesh",
               "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland", "odisha", "orissa", "puducherry",
               "punjab", "rajasthan", "sikkim", "tamil-nadu", "telangana", "tripura", "uttar-pradesh",
               "uttarakhand", "west-bengal"]
AY = "2025-26"


def run() -> dict:
    f = Fetcher(min_delay=1.0, timeout=180)
    tot = Counter()
    for sf in STATE_FILES:
        url = f"{BASE}{sf}.json"
        doc = f.get(url, "aicte_mirror")
        data = json.loads(doc.body)
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "aicte_mirror")[0]
            out = []
            for i, x in enumerate(data):
                aid = clean_ws(x.get("aicte_id") or "")
                name = clean_ws(x.get("institute_name") or "")
                if not aid or not name:
                    continue
                state = norm_state(x.get("state")) or norm_state(sf.replace("-", " "))
                district = clean_ws(x.get("district") or "").title() or None
                iid = R.resolve(scheme="aicte_id", value=aid, name=name, state=state, city=district, source_id=sid)
                ev = f"{aid} | {name} | {x.get('address') or ''} | {x.get('district') or ''} | {x.get('institution_type') or ''}"
                base = dict(entity_id=iid, document_id=doc.id, evidence=ev[:600], locator={"url": url, "index": i})
                out += [dict(base, attribute="identity.aicte_id", value=aid, raw_value=aid),
                        dict(base, attribute="identity.name", value=name, raw_value=name)]
                for key, attr in (("institution_type", "identity.aicte_type"), ("address", "contact.address"),
                                  ("university", "identity.affiliating_university")):
                    if v := clean_ws(x.get(key) or ""):
                        out.append(dict(base, attribute=attr, value=v, raw_value=v))
                for key, attr in (("women", "identity.women_only"), ("minority", "identity.minority")):
                    if (v := (x.get(key) or "").upper()) in ("Y", "N"):
                        out.append(dict(base, attribute=attr, value=v == "Y", raw_value=v))
                if district:
                    out.append(dict(base, attribute="location.district", value=district, raw_value=x.get("district")))
                if state:
                    out.append(dict(base, attribute="location.state", value=state, raw_value=x.get("state") or sf))
                for p in x.get("programmes") or []:
                    n = parse_int(p.get("intake"))
                    if n is None:
                        continue
                    q = {"authority": "AICTE", "programme": clean_ws(p.get("programme") or ""), "level": clean_ws(p.get("level") or ""),
                         "course": clean_ws(p.get("course") or ""), "shift": clean_ws(p.get("shift") or ""),
                         "mode": clean_ws(p.get("availability") or "")}
                    out.append(dict(base, attribute="intake.approved", value=n, raw_value=p.get("intake"),
                                    academic_year=AY, qualifiers=q))
                    tot["programmes"] += 1
                tot["institutes"] += 1
            res = db.bulk_add_claims(c, out, "aicte_mirror", METHOD)
            for k, v in R.stats.items():
                tot[f"resolver_{k}"] += v
            for k, v in res.items():
                tot[k] += v
        log.info("AICTE %s: %d institutes; running %s", sf, len(data), dict(tot))
    return dict(tot)
