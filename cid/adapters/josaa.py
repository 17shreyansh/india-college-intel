"""JoSAA opening/closing ranks (IITs, NITs, IIITs and other centrally funded technical institutions).

The public ORCR archive is an ASP.NET form with cascading dropdowns (year -> round -> institute type ->
institute -> programme -> seat type). Every level offers ALL, so one submit per (year, round) returns the
full table. No login or CAPTCHA is involved. Each response is stored in the raw store under a URL key
that encodes the request, so every claim is reproducible.

Claims (entity = institute): cutoff.closing_rank {rank, opening_rank, preparatory}, qualifiers
  {exam, authority, round, course_code, course, quota, category, gender}; identity.josaa_code; identity.name.
Ranks with a 'P' suffix are preparatory-course ranks and are flagged, not mixed with regular ranks.
"""
from __future__ import annotations

import logging
import re
import time
from collections import Counter, defaultdict

import lxml.html as L
import requests

from .. import db
from ..fetch import UA, store_response
from ..normalize import clean_ws
from ..resolve import Resolver

log = logging.getLogger("josaa")
METHOD = "html_table_v1"
ARCHIVE = "https://josaa.admissions.nic.in/applicant/seatmatrix/openingclosingrankarchieve.aspx"
P = "ctl00$ContentPlaceHolder1$"
CASCADE = ["ddlYear", "ddlroundno", "ddlInstype", "ddlInstitute", "ddlBranch", "ddlSeatType"]
RANK = re.compile(r"^(\d+)(P?)$")


class Form:
    def __init__(self, url: str, delay: float = 2.0):
        self.url, self.delay = url, delay
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.hidden: dict = {}
        self.selects: dict = {}

    def _req(self, method, **kw):
        err = None
        for k in range(5):
            try:
                time.sleep(self.delay)
                r = self.s.request(method, self.url, timeout=180, **kw)
                if r.status_code == 200:
                    return r
                err = f"HTTP {r.status_code}"
            except requests.RequestException as e:   # NIC portals reset connections intermittently
                err = str(e)
            time.sleep(5 * (k + 1))
        raise RuntimeError(f"{self.url}: {err}")

    def _parse(self, body: bytes):
        t = L.fromstring(body)
        self.hidden = {i.get("name"): i.get("value") or "" for i in t.xpath('//input[@type="hidden"]')}
        self.selects = {x.get("name"): [(o.get("value"), clean_ws(o.text_content())) for o in x.xpath("./option")]
                        for x in t.xpath("//select")}
        return t

    def load(self):
        self._parse(self._req("GET").content)

    def options(self, field):
        return [(v, tx) for v, tx in self.selects.get(P + field, []) if v not in ("0", "", None)]

    def postback(self, choice: dict, target: str):
        data = {**self.hidden, **choice, "__EVENTTARGET": target, "__EVENTARGUMENT": ""}
        self._parse(self._req("POST", data=data).content)

    def submit(self, choice: dict) -> bytes:
        data = {**self.hidden, **choice, P + "btnSubmit": "Submit", "__EVENTTARGET": ""}
        return self._req("POST", data=data).content


def fetch_orcr(year: str, rnd: str | None = None) -> tuple[str, bytes, dict]:
    """Walk the cascade with ALL at every level; return (round, html, {institute name: code})."""
    f = Form(ARCHIVE)
    f.load()
    choice: dict = {}
    inst_codes: dict = {}
    for field in CASCADE:
        opts = f.options(field)
        if field == "ddlYear":
            val = year
        elif field == "ddlroundno":
            val = rnd or opts[-1][0]          # default: the final round
            rnd = val
        else:
            if field == "ddlInstitute":
                inst_codes = {clean_ws(tx): v for v, tx in opts if v != "ALL"}
            val = next((v for v, tx in opts if tx.upper() == "ALL"), None)
            if val is None:
                raise RuntimeError(f"no ALL option for {field}")
        choice[P + field] = val
        f.postback(choice, P + field)
    return rnd, f.submit(choice), inst_codes


def parse(body: bytes):
    t = L.fromstring(body)
    tables = t.xpath("//table")
    if not tables:
        return
    tb = max(tables, key=lambda x: len(x.xpath(".//tr")))
    rows = tb.xpath(".//tr")
    hdr = [clean_ws(c.text_content()).lower() for c in rows[0].xpath("./th|./td")]
    idx = {h: i for i, h in enumerate(hdr)}
    need = ["institute", "academic program name", "quota", "seat type", "gender", "opening rank", "closing rank"]
    if not all(n in idx for n in need):
        raise RuntimeError(f"unexpected JoSAA header: {hdr}")
    for ri, tr in enumerate(rows[1:], 1):
        cells = [clean_ws(c.text_content()) for c in tr.xpath("./td")]
        if len(cells) < len(hdr):
            continue
        rec = {n: cells[idx[n]] for n in need}
        rec["_row"] = ri
        rec["_ev"] = " | ".join(cells)
        yield rec


def _city(name: str) -> str | None:
    """'Birla Institute of Technology, Mesra, Ranchi' -> Ranchi; 'Indian Institute of Technology Bhubaneswar' -> Bhubaneswar."""
    tail = name.split(",")[-1] if "," in name else name.split()[-1]
    tail = re.sub(r"\b(off-?campus|campus)\b", "", tail, flags=re.I).strip(" -()")
    return tail.split()[-1] if tail else None


def _inst_kind(name: str) -> str:
    n = name.lower()
    return ("IIT" if "indian institute of technology" in n or "indian institute  of technology" in n else
            "NIT" if "national institute of technology" in n else
            "IIIT" if "information technology" in n else "GFTI")


def run(years=("2025", "2024", "2023")) -> dict:
    tot = Counter()
    for year in years:
        try:
            rnd, body, codes = fetch_orcr(year)
        except Exception as e:
            log.warning("JoSAA %s: %s", year, e)
            tot["fetch_error"] += 1
            continue
        url_key = f"{ARCHIVE}?year={year}&round={rnd}&instype=ALL&institute=ALL&program=ALL&seattype=ALL"
        doc_id = store_response(url_key, body, "josaa")
        recs = list(parse(body))
        by_inst = defaultdict(list)
        for r in recs:
            if r["institute"]:              # skip blank footer rows
                by_inst[r["institute"]].append(r)
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "josaa")[0]
            rows = []
            for name, rs in by_inst.items():
                code = codes.get(name) or "name:" + name
                iid = R.resolve(scheme="josaa_inst", value=code, name=name, state=None,
                                city=_city(name), kind="university", source_id=sid)
                kw = dict(source_code="josaa", method=METHOD, document_id=doc_id, evidence=name, locator={"url": url_key})
                db.add_claim(c, entity_id=iid, attribute="identity.name", value=name, raw_value=name, **kw)
                db.add_claim(c, entity_id=iid, attribute="identity.josaa_code", value=code, **kw)
                db.add_claim(c, entity_id=iid, attribute="identity.josaa_type", value=_inst_kind(name), **kw)
                exam = "JEE(Advanced)" if _inst_kind(name) == "IIT" else "JEE(Main)"
                for r in rs:
                    o, cl = RANK.match(r["opening rank"]), RANK.match(r["closing rank"])
                    if not cl:
                        tot["unparsed_rank"] += 1
                        continue
                    rows.append({"entity_id": iid, "attribute": "cutoff.closing_rank",
                                 "value": {"rank": int(cl.group(1)), "opening_rank": int(o.group(1)) if o else None,
                                           "preparatory": bool(cl.group(2))},
                                 "raw_value": r["closing rank"], "academic_year": f"{year}-{str(int(year) + 1)[2:]}",
                                 "qualifiers": {"exam": exam, "authority": "JoSAA", "round": rnd, "course": r["academic program name"],
                                                "quota": r["quota"], "category": r["seat type"], "gender": r["gender"]},
                                 "document_id": doc_id, "locator": {"url": url_key, "row": r["_row"]}, "evidence": r["_ev"]})
            res = db.bulk_add_claims(c, rows, "josaa", METHOD)
            log.info("JoSAA %s round %s: %d institutes, %d rows %s; resolver %s", year, rnd, len(by_inst), len(rows), res,
                     dict(R.stats))
        tot[f"rows_{year}"] = len(rows)
        tot[f"institutes_{year}"] = len(by_inst)
    return dict(tot)
