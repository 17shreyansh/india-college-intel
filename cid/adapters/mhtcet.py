"""Maharashtra State CET Cell: engineering CAP-round cutoffs (closing rank + percentile).

Source PDFs (State CET Cell, Govt. of Maharashtra), one per round x quota list:
  2026ENGG_CAP{1..4}_{MH|AI}_CutOff.pdf  (MH = Maharashtra & minority seats, AI = All India seats)
Layout: institute "01002 - Govt College of Engineering, Amravati" -> course "0100219110 - Civil Engineering"
-> "Status: ..." -> seat level ("State Level", "Home University Seats Allotted to ...", ...) -> a header row
"Stage GOPENS GSCS ... TFWS EWS" -> stage rows "I 34692 59898 ..." with "(91.78)" percentiles beneath.

Parsing is by word coordinates: each value is assigned to the category column whose header is nearest in
x, so blank cells never shift values into the wrong category. Fast (~10 ms/page) and robust.
No personal data: these are aggregate closing ranks, not candidate lists.
Claims (entity = institute): cutoff.closing_rank {rank, percentile}, qualifiers
  {exam, quota_list, round, course_code, course, seat_level, category, stage}; identity.mhtcet_code; identity.name.
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict

import pymupdf

from .. import db
from ..fetch import Fetcher, FetchError
from ..normalize import clean_ws
from ..resolve import Resolver

log = logging.getLogger("mhtcet")
METHOD = "pdf_layout_v1"
BASE26 = "https://cappublicdocs2026.blob.core.windows.net/documents/"
DOCS = [  # (url, academic_year, round, quota_list) oldest round first, so later rounds supersede nothing
    *[(BASE26 + f"2026ENGG_CAP{r}_{q}_CutOff{'_V1' if (r, q) == (1, 'MH') else ''}.pdf", "2026-27", ["I", "II", "III", "IV"][r - 1], q)
      for r in (1, 2, 3, 4) for q in ("MH", "AI")],
    # Archive years (same layouts), hosted on the CET Cell's FE portal.
    *[(f"https://fe2026.mahacet.org/{y}/{y}ENGG_CAP{r}{'_AI' if q == 'AI' else ''}_CutOff.pdf",
       f"{y}-{str(y + 1)[2:]}", ["I", "II", "III", "IV"][r - 1], q)
      for y, rounds in ((2025, (1, 2, 3, 4)), (2024, (1, 2, 3)), (2023, (1, 2, 3)))
      for r in rounds for q in ("MH", "AI")],
]
INST = re.compile(r"^(\d{4,5})\s*-\s*(.+)$")
COURSE = re.compile(r"^(\d{9,10}[A-Z]?)\s*-\s*(.+)$")
CAT = re.compile(r"^[A-Z][A-Z0-9]{1,12}$")
ROMAN = re.compile(r"^(I|II|III|IV|V|VI|VII|VIII|IX|X)$")
NUM = re.compile(r"^\d{1,7}$")
PCT = re.compile(r"^\((\d{1,3}(?:\.\d+)?)\)$")
SKIP = re.compile(r"^(state common entrance|cut off list|degree courses|government of maharashtra|legends?:|"
                  r"d$|i$|r$|page \d+|.*\bmerit\b)", re.I)


def _rows(page):
    """Group words into visual rows: [(y, [(x0, x1, text), ...])] sorted top-to-bottom, left-to-right."""
    words = page.get_text("words")
    rows: list[list] = []
    for x0, y0, x1, y1, w, *_ in sorted(words, key=lambda w: (round(w[1]), w[0])):
        if rows and abs(rows[-1][0] - y0) <= 2.5:
            rows[-1][1].append((x0, x1, w))
        else:
            rows.append([y0, [(x0, x1, w)]])
    for r in rows:
        r[1].sort()
    return rows


def parse(body: bytes):
    """Yield dicts: inst_code, inst_name, course_code, course, status, level, category, stage, rank, pct, page."""
    pdf = pymupdf.open(stream=body, filetype="pdf")
    inst = course = status = level = None
    cols: list[tuple[float, str]] = []
    pending: dict | None = None   # last stage row waiting for its percentile row
    for pi, page in enumerate(pdf):
        for y, ws in _rows(page):
            toks = [w for _, _, w in ws]
            text = clean_ws(" ".join(toks))
            if not text or SKIP.match(text):
                continue
            if (m := INST.match(text)) and not COURSE.match(text):
                inst = (m.group(1).zfill(5), clean_ws(m.group(2)))
                course = level = status = None
                cols, pending = [], None
                continue
            if m := COURSE.match(text):
                course = (m.group(1), clean_ws(m.group(2)))
                level = status = None
                cols, pending = [], None
                continue
            if text.startswith("Status:"):
                status = clean_ws(text[7:]) or None
                continue
            if toks[0] == "Stage" and all(CAT.match(t) for t in toks[1:]) and len(toks) > 1:
                cols = [((x0 + x1) / 2, w) for x0, x1, w in ws[1:]]
                pending = None
                continue
            if ROMAN.match(toks[0]) and cols and len(toks) > 1 and all(NUM.match(t) or PCT.match(t) for t in toks[1:]):
                stage = toks[0]
                pending = {"stage": stage, "vals": {}}
                for x0, x1, w in ws[1:]:
                    if NUM.match(w):
                        cat = min(cols, key=lambda c: abs(c[0] - (x0 + x1) / 2))[1]
                        pending["vals"][cat] = [int(w), None]
                    elif (pm := PCT.match(w)) and pending["vals"]:
                        cat = min(cols, key=lambda c: abs(c[0] - (x0 + x1) / 2))[1]
                        if cat in pending["vals"]:
                            pending["vals"][cat][1] = float(pm.group(1))
                yield from _emit(pending, inst, course, status, level, pi, all_pct=False)
                continue
            if pending and all(PCT.match(t) for t in toks):
                for x0, x1, w in ws:
                    cat = min(cols, key=lambda c: abs(c[0] - (x0 + x1) / 2))[1]
                    if cat in pending["vals"]:
                        pending["vals"][cat][1] = float(PCT.match(w).group(1))
                yield from _emit(pending, inst, course, status, level, pi, all_pct=True)
                pending = None
                continue
            if status is None and course and not cols and ":" in text:
                status = text
                continue
            if course and ("Level" in text or "Seats" in text or "Allotted" in text):
                level = text
                cols, pending = [], None
                continue


def parse_ai(body: bytes):
    """All-India seat lists: flat rows 'Sr | rank (pct) | inst code - name | course | choice code | exam | type | seat type'.
    Columns are separated by the header words' x positions; wrapped name lines are appended by column."""
    pdf = pymupdf.open(stream=body, filetype="pdf")
    cur = None
    for pi, page in enumerate(pdf):
        rows = _rows(page)
        hx = {}
        for _, ws in rows[:15]:
            for x0, _, w in ws:
                if w in ("Institute", "Course", "Exam", "Type", "Choice") and w not in hx:
                    hx[w] = x0
        x_inst = hx.get("Choice", 172) + 50          # institute column starts just right of the choice code
        x_course = hx.get("Course", 537) - 25
        x_exam = hx.get("Exam", 647) - 15
        x_type = hx.get("Type", 717) - 5
        started = False
        for _, ws in rows:
            toks = [w for *_, w in ws]
            line = " ".join(toks)
            if line.startswith(("Cut Off Indicates", "Page ")) or re.match(r"^\d+ of \d+$", line):
                break                       # footer: legend / page number
            if len(toks) >= 4 and re.fullmatch(r"[\d,]+", toks[0]) and NUM.match(toks[1]) and PCT.match(toks[2]):
                started = True
                if cur:
                    yield cur
                inst = " ".join(w for x0, _, w in ws if x_inst - 5 <= x0 < x_course)
                m = INST.match(clean_ws(inst))
                cur = {"inst_code": m.group(1).zfill(5) if m else None, "inst_name": clean_ws(m.group(2)) if m else inst,
                       "course": " ".join(w for x0, _, w in ws if x_course <= x0 < x_exam),
                       "rank": int(toks[1]), "pct": float(PCT.match(toks[2]).group(1)),
                       "category": " ".join(w for x0, _, w in ws if x0 >= x_type + 40) or "AI",
                       "level": None, "course_code": None, "exam": None, "stage": "I", "status": None, "page": pi + 1}
                continue
            if not cur or not started:      # page header rows precede the first record
                continue
            for x0, _, w in ws:
                if re.fullmatch(r"\d{9,10}[A-Z]?", w) and x0 < x_inst:
                    cur["course_code"] = w
                elif w in ("JEE", "MHT-CET") and x_exam - 20 <= x0 < x_type:
                    cur["exam"] = w
                elif x_type <= x0 < x_type + 40:
                    cur["level"] = clean_ws(f"{cur['level'] or ''} {w}")
                elif x_inst - 5 <= x0 < x_course and not cur["course_code"]:
                    cur["inst_name"] = clean_ws(f"{cur['inst_name']} {w}")
                elif x_course <= x0 < x_exam:
                    cur["course"] = clean_ws(f"{cur['course']} {w}")
    if cur:
        yield cur


def _emit(p, inst, course, status, level, pi, all_pct):
    """Stage rows are emitted once their percentile row is read (or immediately if inline)."""
    if not inst or not course:
        return
    if not all_pct and any(v[1] is None for v in p["vals"].values()):
        return  # wait for the percentile row
    for cat, (rank, pct) in p["vals"].items():
        yield {"inst_code": inst[0], "inst_name": inst[1], "course_code": course[0], "course": course[1],
               "status": status, "level": level or "State Level", "category": cat, "stage": p["stage"],
               "rank": rank, "pct": pct, "page": pi + 1}


SEAT_MATRIX = [("https://cappublicdocs2026.blob.core.windows.net/documents/2026_fe_seatmatrix_V1.pdf", "2026-27")]
SM_COLS = ["sanctioned", "ms", "minority", "all_india", "institute", "orphan_institutional", "orphan_non_institutional"]


def parse_seat_matrix(body: bytes):
    """Yield per-course intake: inst, course_code, course, SI + seat splits, EWS and TFWS seats."""
    pdf = pymupdf.open(stream=body, filetype="pdf")
    inst = None
    cur = None
    for pi, page in enumerate(pdf):
        lines = [clean_ws(l) for l in page.get_text().splitlines()]
        lines = [l for l in lines if l]
        i = 0
        while i < len(lines):
            l = lines[i]
            if (m := INST.match(l)) and not COURSE.match(l):
                inst = (m.group(1).zfill(5), clean_ws(m.group(2)))
            elif re.fullmatch(r"\d{9,10}[A-Z]?", l) and inst and i + 1 < len(lines):
                if cur:
                    yield cur
                j, name = i + 1, []
                while j < len(lines) and not NUM.match(lines[j]):
                    name.append(lines[j])
                    j += 1
                nums = []
                while j < len(lines) and NUM.match(lines[j]) and len(nums) < len(SM_COLS):
                    nums.append(int(lines[j]))
                    j += 1
                if len(nums) == len(SM_COLS):
                    cur = {"inst_code": inst[0], "inst_name": inst[1], "course_code": l, "course": " ".join(name),
                           "page": pi + 1, "ev": " | ".join([l, " ".join(name)] + [str(n) for n in nums]),
                           **dict(zip(SM_COLS, nums))}
                    i = j
                    continue
            elif cur and (m := re.match(r"Economically Weaker Section \(EWS\) Seats:\s*(\d+)", l)):
                cur["ews"] = int(m.group(1))
            elif cur and (m := re.match(r"Tu?i?tion Fee Waiver Scheme.*Seats:\s*(\d+)", l)):
                cur["tfws"] = int(m.group(1))
            i += 1
    if cur:
        yield cur


def run_seat_matrix() -> dict:
    f = Fetcher(min_delay=2.0, timeout=180)
    tot = Counter()
    for url, ay in SEAT_MATRIX:
        doc = f.get(url, "mhtcet")
        recs = list(parse_seat_matrix(doc.body))
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "mhtcet")[0]
            rows = []
            for r in recs:
                iid = R.resolve(scheme="mhtcet_inst", value=r["inst_code"], name=r["inst_name"], state="Maharashtra",
                                city=_city(r["inst_name"]), kind="college", source_id=sid)
                q = {"authority": "CET Cell Maharashtra", "program": "B.E./B.Tech (FE)", "course_code": r["course_code"],
                     "course": r["course"]}
                for k in SM_COLS + ["ews", "tfws"]:
                    if r.get(k) is None:
                        continue
                    attr = "intake.sanctioned" if k == "sanctioned" else f"intake.seats.{k}"
                    rows.append({"entity_id": iid, "attribute": attr, "value": r[k], "raw_value": str(r[k]),
                                 "academic_year": ay, "qualifiers": q, "document_id": doc.id,
                                 "locator": {"url": url, "page": r["page"]}, "evidence": r["ev"]})
            res = db.bulk_add_claims(c, rows, "mhtcet", METHOD)
            log.info("MHT-CET seat matrix %s: %d courses at %d institutes, %d claims %s", ay, len(recs),
                     len({r['inst_code'] for r in recs}), len(rows), res)
            tot["courses"] += len(recs)
            tot["claims"] += len(rows)
    return dict(tot)


def _city(name: str) -> str | None:
    parts = [p.strip() for p in name.split(",") if p.strip()]
    return parts[-1] if len(parts) > 1 and len(parts[-1]) < 40 else None


def run(limit_docs: int | None = None) -> dict:
    out = run_cutoffs(limit_docs)
    out.update({"seat_matrix_" + k: v for k, v in run_seat_matrix().items()})
    return out


def run_cutoffs(limit_docs: int | None = None) -> dict:
    f = Fetcher(min_delay=2.0, timeout=180)
    tot = Counter()
    for url, ay, rnd, quota in DOCS[:limit_docs]:
        try:
            doc = f.get(url, "mhtcet")
        except FetchError as e:
            log.warning("%s", e)
            tot["fetch_error"] += 1
            continue
        if doc.body[:4] != b"%PDF":
            tot["not_pdf"] += 1
            continue
        recs = list(parse_ai(doc.body) if quota == "AI" else parse(doc.body))
        recs = [r for r in recs if r["inst_code"] and r["course_code"]]
        by_inst = defaultdict(list)
        for r in recs:
            by_inst[(r["inst_code"], r["inst_name"])].append(r)
        with db.tx() as c:
            R = Resolver(c)
            sid = db.source(c, "mhtcet")[0]
            rows = []
            for (code, name), rs in by_inst.items():
                iid = R.resolve(scheme="mhtcet_inst", value=code, name=name, state="Maharashtra", city=_city(name),
                                kind="college", source_id=sid)
                db.add_claim(c, entity_id=iid, attribute="identity.mhtcet_code", value=code, source_code="mhtcet",
                             method=METHOD, document_id=doc.id, evidence=f"{code} - {name}", locator={"url": url})
                db.add_claim(c, entity_id=iid, attribute="identity.name", value=name, raw_value=name, source_code="mhtcet",
                             method=METHOD, document_id=doc.id, evidence=f"{code} - {name}", locator={"url": url})
                if st := rs[0]["status"]:
                    db.add_claim(c, entity_id=iid, attribute="identity.mhtcet_status", value=st, source_code="mhtcet",
                                 method=METHOD, document_id=doc.id, evidence=st, academic_year=ay, locator={"url": url})
                for r in rs:
                    ok = 1 <= r["rank"] <= 500000 and (r["pct"] is None or 0 <= r["pct"] <= 100)
                    if not ok:
                        tot["rejected"] += 1
                        continue
                    rows.append({
                        "entity_id": iid, "attribute": "cutoff.closing_rank",
                        "value": {"rank": r["rank"], "percentile": r["pct"]}, "raw_value": str(r["rank"]),
                        "academic_year": ay,
                        "qualifiers": {"exam": r.get("exam") or ("MHT-CET" if quota == "MH" else "unspecified"), "authority": "CET Cell Maharashtra", "quota_list": quota,
                                       "round": rnd, "course_code": r["course_code"], "course": r["course"],
                                       "seat_level": r["level"] or "All India", "category": r["category"], "stage": r["stage"]},
                        "document_id": doc.id, "locator": {"url": url, "page": r["page"]},
                        "evidence": f"{code} | {r['course_code']} {r['course']} | {r['level']} | {r['category']} "
                                    f"stage {r['stage']}: {r['rank']} ({r['pct']})"})
            res = db.bulk_add_claims(c, rows, "mhtcet", METHOD)
            log.info("MHT-CET %s %s %s: %d institutes, %d cutoffs %s; resolver %s", ay, rnd, quota, len(by_inst),
                     len(rows), res, dict(R.stats))
            tot["institutes_" + quota + rnd] = len(by_inst)
            tot["cutoffs"] += len(rows)
            for k, v in res.items():
                tot[k] += v
    return dict(tot)
