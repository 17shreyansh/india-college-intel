"""Template-aware extractor for NIRF "Data Submitted by Institution" PDFs (2019+ template).

Every extracted value is:
  * located (page, table, row, column) and stored with the verbatim row as evidence;
  * grounded: its raw cell text must appear in the page's own text layer, else it is discarded;
  * validated: ranges / internal consistency (placed <= graduating, salary in a sane band);
    failures are stored with status='rejected' so they are auditable but never served.
These figures are SELF-REPORTED by institutions to NIRF; serve them labelled as such.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

import pymupdf

from .. import db
from ..fetch import Fetcher, FetchError
from ..normalize import clean_ws, parse_inr, parse_int

log = logging.getLogger("nirf_pdf")
METHOD = "pdf_table_v1"
AY = re.compile(r"^\d{4}-\d{2}$")
LEVEL = re.compile(r"((?:UG|PG|PG-Integrated|PG-Int)\s*\[\s*[^\]]+\])\s*:\s*Placement", re.I)


def _c(x):
    return clean_ws((x or "").replace("\n", " "))


def _squash(s):
    return re.sub(r"\s+", "", s or "")


def _slug(s):
    s = re.sub(r"\(.*?\)", "", s.lower())
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:50]


def _level(s):
    s = _c(s)
    m = re.match(r"(UG|PG-Integrated|PG-Int|PG)\s*\[\s*(\d+)\s*Years?", s, re.I)
    return f"{m.group(1).upper()}-{m.group(2)}yr" if m else _slug(s)


class Extract:
    def __init__(self, c, iid, doc, ranking_year, category):
        self.c, self.iid, self.doc = c, iid, doc
        self.ry, self.cat = ranking_year, category
        self.n = Counter()
        self.fin_seen = Counter()

    def put(self, attr, value, raw, ay, quals, page_text, loc, evidence, ok=True):
        """Grounding check then write."""
        if raw is not None and _squash(str(raw)) not in page_text:
            self.n["ungrounded"] += 1
            return
        q = {"category": self.cat, "nirf_year": self.ry, **quals}
        db.add_claim(self.c, entity_id=self.iid, attribute=attr, value=value, source_code="nirf_data",
                     method=METHOD, document_id=self.doc.id, evidence=evidence[:600], raw_value=str(raw),
                     academic_year=ay, qualifiers=q, locator={"url": self.doc.url, **loc}, validation_ok=ok)
        self.n["claims" if ok else "rejected"] += 1


def placement_rows(X, rows, offset, hdr, lvl, ptxt, loc, ev):
    hl = [x.lower() for x in hdr]
    ig = next(i for i, x in enumerate(hl) if "graduating" in x)
    ip = next(i for i, x in enumerate(hl) if "placed" in x and "median" not in x)
    im = next((i for i, x in enumerate(hl) if "median" in x), None)
    ih = next((i for i, x in enumerate(hl) if "higher" in x), None)
    iin = next((i for i, x in enumerate(hl) if "intake" in x), None)
    iad = next((i for i, x in enumerate(hl) if "admitted in" in x), None)
    for ri, r in enumerate(rows, offset):
        if len(r) < len(hdr) or not AY.match(r[ig - 1] or ""):
            continue
        gy = r[ig - 1]
        q = {"program_level": lvl}
        e = ev(hdr) + " || " + ev(r)
        g, p = parse_int(r[ig]), parse_int(r[ip])
        if g is not None:
            X.put("placement.graduating", g, r[ig], gy, q, ptxt, loc(ri, ig), e)
        if p is not None:
            X.put("placement.placed", p, r[ip], gy, q, ptxt, loc(ri, ip), e, ok=(g is None or p <= g))
        if im is not None and (sal := parse_inr(r[im])) is not None:
            raw = re.match(r"[\d,\.]+", r[im].replace(" ", ""))
            X.put("placement.median_salary", {"inr": sal, "period": "per_annum", "self_reported": True},
                  raw.group(0).rstrip(".") if raw else r[im], gy, q, ptxt, loc(ri, im), e,
                  ok=50_000 <= sal <= 2_00_00_000)
        if ih is not None and (hs := parse_int(r[ih])) is not None:
            X.put("placement.higher_studies", hs, r[ih], gy, q, ptxt, loc(ri, ih), e)
        if iin is not None and AY.match(r[0]) and (v := parse_int(r[iin])) is not None:
            X.put("intake.first_year", v, r[iin], r[0], q, ptxt, loc(ri, iin), e)
        if iad is not None and AY.match(r[0]) and (v := parse_int(r[iad])) is not None:
            X.put("intake.first_year_admitted", v, r[iad], r[0], q, ptxt, loc(ri, iad), e)


FIN_WORDS = ("utilised amount", "library", "salaries", "sponsored", "consultancy", "executive development",
             "capital expenditure", "operational expenditure")


def extract(c, iid, doc, ranking_year, category) -> Counter:
    pdf = pymupdf.open(stream=doc.body, filetype="pdf")
    X = Extract(c, iid, doc, ranking_year, category)
    full = " ".join(p.get_text() for p in pdf)
    levels = [_level(m.group(1)) for m in LEVEL.finditer(re.sub(r"\s+", " ", full))]
    pl_i, last_pl = 0, None
    for pi, page in enumerate(pdf):
        ptxt = _squash(page.get_text())
        for ti, tb in enumerate(page.find_tables().tables):
            rows = [[_c(x) for x in r] for r in tb.extract()]
            if not rows:
                continue
            try:
                pl_i, last_pl = _table(X, rows, pi, ti, ptxt, levels, pl_i, last_pl)
            except Exception as e:   # one odd table must never sink the document
                X.n["table_error"] += 1
                log.debug("table error %s p%d t%d: %s", doc.url, pi + 1, ti, e)
    return X.n


def _table(X, rows, pi, ti, ptxt, levels, pl_i, last_pl):
    """Classify one table by its header and extract its claims. Returns updated placement-table state."""
    hdr = rows[0]
    h0 = hdr[0].lower()
    loc = lambda ri, ci=None: {"page": pi + 1, "table": ti, "row": ri, "col": ci}
    ev = lambda r: " | ".join(x for x in r if x)
    blob = " ".join(" ".join(r).lower() for r in rows)
    is_fin = h0 in ("financial year", "academic year") and any(w in blob for w in FIN_WORDS) \
        and len(hdr) > 1 and AY.match(hdr[1] or "")
    fin_seen = X.fin_seen

    # ---- Sanctioned intake: header 'Academic Year | 2023-24 | 2022-23 ...' -------------
    if not is_fin and h0 == "academic year" and len(hdr) > 2 and all(AY.match(x) for x in hdr[1:] if x):
        for ri, r in enumerate(rows[1:], 1):
            if not r[0].startswith(("UG", "PG")):
                continue
            for ci, ay in enumerate(hdr[1:], 1):
                v = parse_int(r[ci]) if ci < len(r) else None
                if v is not None and AY.match(ay):
                    X.put("intake.sanctioned", v, r[ci], ay, {"program_level": _level(r[0])}, ptxt,
                          loc(ri, ci), ev(hdr) + " || " + ev(r), ok=0 <= v <= 50000)

    # ---- Student strength ----------------------------------------------------------
    elif "all programs" in h0 or ("male" in " ".join(hdr).lower() and "total students" in " ".join(hdr).lower()):
        keys = []
        for hcell in hdr:
            hl = hcell.lower()
            # Most headers say "(Including male & female)", so match specific phrases first.
            keys.append("within_state" if "within state" in hl else
                        "outside_state" if "outside state" in hl else
                        "outside_country" if "outside country" in hl else
                        "economically_backward" if "economically" in hl else
                        "socially_challenged" if "socially" in hl else
                        "fee_reimbursed_govt" if "reimbursement" in hl and "government" in hl else
                        "fee_reimbursed_institution" if "reimbursement" in hl and "institution funds" in hl else
                        "fee_reimbursed_private" if "reimbursement" in hl and "private" in hl else
                        "no_fee_reimbursement" if "not receiving" in hl else
                        "female" if hl.startswith("no. of female") else
                        "male" if hl.startswith("no. of male") else
                        "total" if hl.startswith("total students") else None)
        for ri, r in enumerate(rows[1:], 1):
            if not r[0].startswith(("UG", "PG")):
                continue
            for ci, k in enumerate(keys):
                if k and ci < len(r) and (v := parse_int(r[ci])) is not None:
                    X.put(f"students.{k}", v, r[ci], None, {"program_level": _level(r[0])}, ptxt,
                          loc(ri, ci), ev(hdr) + " || " + ev(r))

    # ---- Placement & higher studies (2019+ layout) -------------------------------------
    elif any("placed" in x.lower() for x in hdr) and h0 == "academic year" and \
            any("graduating" in x.lower() for x in hdr):
        lvl = levels[pl_i] if pl_i < len(levels) else f"unknown_{pl_i}"
        pl_i += 1
        last_pl = {"hdr": hdr, "lvl": lvl}
        placement_rows(X, rows[1:], 1, hdr, lvl, ptxt, loc, ev)

    # ---- Placement table continued on the next page (no header row) -------------------
    elif last_pl and AY.match(hdr[0]) and len(hdr) == len(last_pl["hdr"]):
        placement_rows(X, rows, 0, last_pl["hdr"], last_pl["lvl"], ptxt, loc, ev)

    # ---- 2017 layout: Academic Year | Program | placed | higher studies | median ------------
    elif h0 == "academic year" and len(hdr) > 2 and hdr[1].lower() in ("program", "program level") \
            and any("placed" in x.lower() for x in hdr):
        hl = [x.lower() for x in hdr]
        ip = next(i for i, x in enumerate(hl) if "placed" in x)
        ih = next((i for i, x in enumerate(hl) if "higher" in x), None)
        im = next((i for i, x in enumerate(hl) if "median" in x), None)
        for ri, r in enumerate(rows[1:], 1):
            if len(r) < len(hdr) or not AY.match(r[0]):
                continue
            q, e = {"program_level": _level(r[1])}, ev(hdr) + " || " + ev(r)
            if (v := parse_int(r[ip])) is not None:
                X.put("placement.placed", v, r[ip], r[0], q, ptxt, loc(ri, ip), e)
            if ih is not None and (v := parse_int(r[ih])) is not None:
                X.put("placement.higher_studies", v, r[ih], r[0], q, ptxt, loc(ri, ih), e)
            if im is not None and (sal := parse_inr(r[im])) is not None:
                raw = re.match(r"[\d,\.]+", r[im].replace(" ", ""))
                X.put("placement.median_salary", {"inr": sal, "period": "per_annum", "self_reported": True},
                      raw.group(0).rstrip(".") if raw else r[im], r[0], q, ptxt, loc(ri, im), e,
                      ok=50_000 <= sal <= 2_00_00_000)
    elif h0 == "academic year" and len(hdr) > 2 and hdr[1].lower() == "program" \
            and any("graduating" in x.lower() for x in hdr):
        hl = [x.lower() for x in hdr]
        ig = next(i for i, x in enumerate(hl) if "graduating" in x)
        iad = next((i for i, x in enumerate(hl) if "first" in x), None)
        for ri, r in enumerate(rows[1:], 1):
            if len(r) < len(hdr) or not AY.match(r[0]):
                continue
            q, e = {"program_level": _level(r[1])}, ev(hdr) + " || " + ev(r)
            if (v := parse_int(r[ig])) is not None:
                X.put("placement.graduating", v, r[ig], r[0], q, ptxt, loc(ri, ig), e)
            if iad is not None and (v := parse_int(r[iad])) is not None:
                X.put("intake.first_year_admitted", v, r[iad], r[0], q, ptxt, loc(ri, iad), e)

    # ---- PhD -------------------------------------------------------------------------
    elif h0.startswith("ph.d"):
        mode, years = "enrolled", None
        for ri, r in enumerate(rows[1:], 1):
            if r[0].lower().startswith("no. of ph.d"):
                mode = "graduated"
                continue
            if not r[0] and any(AY.match(x) for x in r):
                years = r
                continue
            kind = {"full time": "full_time", "part time": "part_time"}.get(r[0].lower())
            if not kind:
                continue
            if mode == "enrolled":
                v = next((parse_int(x) for x in r[1:] if parse_int(x) is not None), None)
                raw = next((x for x in r[1:] if parse_int(x) is not None), None)
                if v is not None:
                    X.put(f"phd.enrolled.{kind}", v, raw, None, {}, ptxt, loc(ri), ev(r))
            elif years:
                for ci in range(1, len(r)):
                    if ci < len(years) and AY.match(years[ci]) and (v := parse_int(r[ci])) is not None:
                        X.put(f"phd.graduated.{kind}", v, r[ci], years[ci], {}, ptxt, loc(ri, ci), ev(r))

    # ---- Finance -----------------------------------------------------------------------
    elif is_fin:
        labels = " ".join(r[0].lower() for r in rows)
        sec = ("capex" if "capital expenditure" in labels or "library" in labels else
               "opex" if "operational" in labels or "salaries" in labels else
               "sponsored_research" if "sponsored" in labels else
               "consultancy" if "consultancy" in labels else
               "edp" if "executive development" in labels else f"other{fin_seen['o']}")
        fin_seen[sec] += 1
        for ri, r in enumerate(rows[1:], 1):
            lab = r[0]
            if not lab or "in words" in lab.lower() or "utilised amount" in " ".join(r).lower():
                continue
            for ci, fy in enumerate(hdr[1:], 1):
                if ci >= len(r) or not AY.match(fy) or not r[ci]:
                    continue
                m = re.match(r"^\s*(\d[\d,]*)", r[ci])
                if not m:
                    continue
                v = int(m.group(1).replace(",", ""))
                is_count = lab.lower().startswith("total no")
                X.put(f"finance.{sec}.{_slug(lab)}", v if is_count else {"inr": v}, m.group(1), fy, {},
                          ptxt, loc(ri, ci), ev(hdr) + " || " + ev(r))

    # ---- Facilities / faculty ----------------------------------------------------------
    else:
        for ri, r in enumerate(rows):
            if len(r) < 2 or not r[0]:
                continue
            lab = r[0].lower()
            if lab.startswith("number of faculty") and (v := parse_int(r[1])) is not None:
                X.put("faculty.count", v, r[1], None, {}, ptxt, loc(ri), ev(r), ok=v < 20000)
            elif re.match(r"\d\.\s*do your institution", lab) and r[1]:
                key = ("lifts_ramps" if "lift" in lab else "walking_aids" if "walking" in lab or "wheel" in lab
                       else "special_toilets" if "toilet" in lab else _slug(lab)[:30])
                X.put(f"facility.pcs.{key}", r[1], r[1], None, {}, ptxt, loc(ri), ev(r))
    return pl_i, last_pl


def run(years=(2025,), limit=None, workers=1, stored_only=False, new_only=False) -> dict:
    """stored_only: process only PDFs already in the raw store (lets extraction run beside a prefetch)."""
    f = Fetcher(min_delay=1.0)
    with db.tx() as c:
        stored = {r[0] for r in c.execute("SELECT url FROM document WHERE url LIKE '%%nirfpdfcdn%%'")}
        done = {r[0] for r in c.execute("""SELECT DISTINCT d.url FROM claim cl JOIN document d ON d.id=cl.document_id
                                           WHERE cl.source_id=(SELECT id FROM source WHERE code='nirf_data')""")} if new_only else set()
        jobs = c.execute(
            """SELECT DISTINCT ON (value_json->>'v') entity_id, value_json->>'v', academic_year, qualifiers->>'category'
               FROM claim WHERE attribute='nirf.data_pdf' AND academic_year = ANY(%s)
               ORDER BY value_json->>'v', academic_year DESC""", ([str(y) for y in years],)).fetchall()
    jobs.sort(key=lambda j: (-int(j[2]), j[3], j[1]))
    if stored_only:
        jobs = [j for j in jobs if j[1] in stored]
    if new_only:   # incremental: skip documents already extracted
        jobs = [j for j in jobs if j[1] not in done]
    if limit:
        jobs = jobs[:limit]
    log.info("NIRF data PDFs to process: %d (workers=%d)", len(jobs), workers)
    tot = Counter()
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for k, n in enumerate(ex.map(_work, jobs, chunksize=4), 1):
                tot.update(n)
                if k % 200 == 0:
                    log.info("  %d/%d %s", k, len(jobs), dict(tot))
        return dict(tot)
    for k, job in enumerate(jobs, 1):
        tot.update(_work(job, f))
        if k % 50 == 0:
            log.info("  %d/%d %s", k, len(jobs), dict(tot))
    return dict(tot)


_F = None


def _work(job, f=None) -> Counter:
    """Extract one PDF in its own transaction. Safe to run in parallel: the entity is already resolved."""
    global _F
    if f is None:
        _F = _F or Fetcher(min_delay=1.0)
        f = _F
    iid, url, ry, cat = job
    n = Counter()
    try:
        doc = f.get(url, "nirf_data", use_cache=True)
        if doc.body[:4] != b"%PDF":
            n["not_pdf"] += 1
            return n
        with db.tx() as c:
            n.update(extract(c, iid, doc, ry, cat))
        n["pdfs"] += 1
    except FetchError as e:
        n["fetch_error"] += 1
        log.warning("%s", e)
    except Exception as e:  # a bad PDF must not stop the batch
        n["parse_error"] += 1
        log.warning("parse failed %s: %s", url, e)
    return n
