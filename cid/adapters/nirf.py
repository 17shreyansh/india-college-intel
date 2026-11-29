"""NIRF adapter: every category x every year (2016-2025).

Page kinds per category:
  <Cat>Ranking.html        ranked table: Institute ID, Name, City, State, Score, Rank (+ parameter sub-scores, data PDF link)
  <Cat>Ranking150/200/..   rank-band tables (Name, City, State); band derived from the previous band's upper bound
  <Cat>RankingALL.html     all institutions that participated in that category/year
Claims: nirf.rank, nirf.rank_band, nirf.score, nirf.param.<TLR|RPC|GO|OI|PERCEPTION|...>, nirf.participated,
        nirf.data_pdf (URL, consumed by nirf_pdf), identity.name, location.city, location.state.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urljoin

import lxml.html as L

from .. import db
from ..fetch import Fetcher, FetchError
from ..normalize import clean_ws, norm_name, norm_state
from ..resolve import Resolver

log = logging.getLogger("nirf")
BASE = "https://www.nirfindia.org/Rankings/"
INDEX = {2016: "2016/Ranking2016.html", 2017: "2017/Ranking2017.html", 2018: "2018/Ranking2018.html",
         2019: "2019/Ranking2019.html", 2020: "2020/Ranking2020.html"}
CAT_2016 = {"engg.html": "Engineering", "mgmt.html": "Management", "pharma.html": "Pharmacy", "univ.html": "University"}
METHOD = "html_table_v1"


def _txt(el) -> str:
    """Cell text without nested 'More details' sub-tables."""
    own = " ".join(t for t in el.xpath("./text()|./a/text()|./span/text()|./b/text()|./strong/text()"))
    return clean_ws(own) or clean_ws(el.text_content())


def parse_tables(html: bytes, page_url: str):
    """Yield dict rows from every top-level table having a Name column."""
    t = L.fromstring(html)
    for ti, tb in enumerate(t.xpath("//table[not(ancestor::table)]")):
        rows = tb.xpath("./tr|./thead/tr|./tbody/tr")
        if not rows:
            continue
        hdr = [clean_ws(c.text_content()).lower() for c in rows[0].xpath("./th|./td")]
        if "name" not in hdr:
            continue
        idx = {k: i for i, k in enumerate(hdr)}
        for ri, tr in enumerate(rows[1:], start=1):
            tds = tr.xpath("./td")
            if len(tds) < len(hdr):
                continue
            rec = {"_table": ti, "_row": ri, "_evidence": clean_ws(" | ".join(_txt(td) for td in tds))[:500]}
            for k, i in idx.items():
                rec[k] = _txt(tds[i])
            pdf = tr.xpath(".//a[contains(@href,'.pdf')]/@href")
            rec["_pdf"] = urljoin(page_url, pdf[0]) if pdf else None
            sub = tr.xpath(".//table")
            if sub:
                h = [clean_ws(x.text_content()) for x in sub[0].xpath(".//th")]
                v = [clean_ws(x.text_content()) for x in sub[0].xpath(".//td")]
                rec["_params"] = {re.sub(r"\s*\(.*", "", a).upper(): b for a, b in zip(h, v)}
            yield rec


def category_pages(f: Fetcher, year: int) -> dict[str, str]:
    url = BASE + INDEX.get(year, f"{year}/Ranking.html")
    d = f.get(url, "nirf")
    t = L.fromstring(d.body)
    cats = {}
    for href in t.xpath("//a/@href"):
        h = href.split("#")[0].split("/")[-1]
        if year == 2016 and h in CAT_2016:
            cats[CAT_2016[h]] = urljoin(url, h)
        m = re.fullmatch(r"([A-Za-z]+)Ranking\.html", h)
        if m and year != 2016 and "/" not in href.replace("../", "").replace(f"{year}/", ""):
            cats[m.group(1)] = urljoin(url, h)
    return cats


def nirf_keys(ir: str) -> dict:
    """Stable per-institution keys hidden in NIRF IDs.

    2018+: IR-E-U-0456 / IR-O-U-0456 / IR-1-O-O-U-0456 -> nirf_inst 'U-0456' (same number across categories)
    2017 : IR17-ENGG-1-1-77 -> nirf_inst17 '77' ; 2016: NIRF-ENGG-INF-77 -> nirf_inst16 'INF-77'
    """
    ir = ir.strip().upper()
    if m := re.fullmatch(r"IR-(?:[0-9A-Z]+-)*?([UCIS])-(\d+)", ir):
        return {"nirf_inst": f"{m.group(1)}-{int(m.group(2))}"}
    if m := re.fullmatch(r"IR17-[A-Z]+-(?:\d+-)*(\d+)", ir):
        return {"nirf_inst17": str(int(m.group(1)))}
    if m := re.fullmatch(r"NIRF-[A-Z]+-((?:INF|\d)-)?(\d+)", ir):
        return {"nirf_inst16": f"{(m.group(1) or '').rstrip('-')}-{m.group(2)}"}
    return {}


class NirfIngest:
    def __init__(self, fetcher: Fetcher | None = None):
        self.f = fetcher or Fetcher(min_delay=1.0)
        self.counts = {"pages": 0, "rows": 0, "claims": 0}

    def claim(self, c, iid, attr, value, doc, rec, year, cat, raw=None):
        db.add_claim(c, entity_id=iid, attribute=attr, value=value, source_code="nirf", method=METHOD,
                     document_id=doc.id, evidence=rec["_evidence"], raw_value=raw, academic_year=str(year),
                     qualifiers={"category": cat}, locator={"url": doc.url, "table": rec["_table"], "row": rec["_row"]})
        self.counts["claims"] += 1

    def entity(self, R, rec, year, cat):
        name = rec.get("name") or rec.get("institute name")
        st, city = rec.get("state"), rec.get("city")
        iid_raw = rec.get("institute id")
        if iid_raw:
            return R.resolve(scheme="nirf_ir", value=iid_raw, name=name, state=st, city=city, keys=nirf_keys(iid_raw))
        return R.resolve(scheme="nirf_name", value=f"{norm_name(name)}|{norm_state(st) or st}|{(city or '').lower()}",
                         name=name, state=st, city=city)

    def common(self, c, iid, rec, doc, year, cat):
        name = rec.get("name")
        self.claim(c, iid, "identity.name", name, doc, rec, year, cat, raw=name)
        if rec.get("city"):
            self.claim(c, iid, "location.city", rec["city"], doc, rec, year, cat, raw=rec["city"])
        st = norm_state(rec.get("state"))
        if st:
            self.claim(c, iid, "location.state", st, doc, rec, year, cat, raw=rec.get("state"))

    def run_year(self, year: int):
        cats = category_pages(self.f, year)
        log.info("NIRF %s: %d categories %s", year, len(cats), list(cats))
        for cat, url in cats.items():
            try:
                self.run_category(year, cat, url)
            except FetchError as e:
                log.warning("skip %s %s: %s", year, cat, e)

    def run_category(self, year, cat, url):
        doc = self.f.get(url, "nirf")
        self.counts["pages"] += 1
        html = doc.body
        page = L.fromstring(html)
        links = {h.split("/")[-1] for h in page.xpath("//a/@href")}
        band_pages = sorted({(int(m.group(1)), h) for h in links
                             if (m := re.fullmatch(rf"{cat}Ranking(\d+)\.html", h, re.I))})
        all_page = next((h for h in links if re.fullmatch(rf"{cat}RankingALL\.html", h, re.I)), None)

        with db.tx() as c:
            # Same-page name clashes (live crawl without a prescan) become ambiguous before matching.
            from ..ambiguity import page_ambiguous, save
            save(c, page_ambiguous((r.get("name"), r.get("state"), r.get("city")) for r in parse_tables(html, doc.url)))
            R = Resolver(c)
            last_rank = 0
            for rec in parse_tables(html, doc.url):
                if not rec.get("name"):
                    continue
                iid = self.entity(R, rec, year, cat)
                self.counts["rows"] += 1
                self.common(c, iid, rec, doc, year, cat)
                self.claim(c, iid, "nirf.participated", True, doc, rec, year, cat)
                rank = rec.get("rank", "")
                if re.fullmatch(r"\d+", rank or ""):
                    last_rank = max(last_rank, int(rank))
                    self.claim(c, iid, "nirf.rank", {"rank": int(rank)}, doc, rec, year, cat, raw=rank)
                elif m := re.fullmatch(r"(\d+)\s*-\s*(\d+)", rank or ""):
                    self.claim(c, iid, "nirf.rank_band", {"min": int(m[1]), "max": int(m[2])}, doc, rec, year, cat, raw=rank)
                if rec.get("score"):
                    try:
                        self.claim(c, iid, "nirf.score", float(rec["score"]), doc, rec, year, cat, raw=rec["score"])
                    except ValueError:
                        pass
                for p, v in (rec.get("_params") or {}).items():
                    try:
                        self.claim(c, iid, f"nirf.param.{p}", float(v), doc, rec, year, cat, raw=v)
                    except ValueError:
                        pass
                if rec.get("_pdf"):
                    self.claim(c, iid, "nirf.data_pdf", rec["_pdf"], doc, rec, year, cat)
                if rec.get("institute id"):
                    self.claim(c, iid, "nirf.institute_id", rec["institute id"], doc, rec, year, cat)
        lo = (last_rank or 100) + 1
        for upper, h in band_pages:
            bdoc = self.f.get(urljoin(url, h), "nirf")
            self.counts["pages"] += 1
            with db.tx() as c:
                R = Resolver(c)
                for rec in parse_tables(bdoc.body, bdoc.url):
                    if not rec.get("name"):
                        continue
                    iid = self.entity(R, rec, year, cat)
                    self.counts["rows"] += 1
                    self.common(c, iid, rec, bdoc, year, cat)
                    self.claim(c, iid, "nirf.participated", True, bdoc, rec, year, cat)
                    self.claim(c, iid, "nirf.rank_band", {"min": lo, "max": upper}, bdoc, rec, year, cat,
                               raw=f"{lo}-{upper}")
                    if rec.get("_pdf"):
                        self.claim(c, iid, "nirf.data_pdf", rec["_pdf"], bdoc, rec, year, cat)
            lo = upper + 1
        if all_page:
            adoc = self.f.get(urljoin(url, all_page), "nirf")
            self.counts["pages"] += 1
            with db.tx() as c:
                R = Resolver(c)
                for rec in parse_tables(adoc.body, adoc.url):
                    if not rec.get("name"):
                        continue
                    iid = self.entity(R, rec, year, cat)
                    self.counts["rows"] += 1
                    self.common(c, iid, rec, adoc, year, cat)
                    self.claim(c, iid, "nirf.participated", True, adoc, rec, year, cat)
        log.info("  %s %s done: %s", year, cat, self.counts)
