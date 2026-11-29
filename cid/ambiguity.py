"""Learn same-name families (one name, several distinct institutions in a state) from the data itself.

Evidence used:
  * an NIRF page listing the same (city-stripped) name twice with different cities
    (e.g. 'University of Agricultural Sciences' Bengaluru / Dharwad / Raichur on one Agriculture page);
  * an AISHE-coded list carrying the same name under two different AISHE codes in one state
    (e.g. several 'Government Medical College' rows).
For these names the resolver demands a confirmed matching city; elsewhere city-field noise is tolerated.
"""
from __future__ import annotations

import logging
from collections import defaultdict

from rapidfuzz import fuzz

from . import db
from .normalize import norm_name, norm_state
from .resolve import _city_tokens, _strip_city, _tokens

log = logging.getLogger("ambiguity")
RAW = db.ROOT / "data" / "raw"


def key(name: str, city: str | None) -> str:
    return " ".join(_strip_city(_tokens(norm_name(name)), _city_tokens(city)))


def _distinct_cities(cities) -> bool:
    cs = [norm_name(c) for c in cities if c]
    for i, x in enumerate(cs):
        for y in cs[i + 1:]:
            if not (x == y or x in y or y in x or fuzz.ratio(x, y) >= 80):
                return True
    return False


def _name_lacks_city(name: str, city: str | None) -> bool:
    toks = _tokens(norm_name(name))
    return bool(city) and _strip_city(toks, _city_tokens(city)) == toks


def page_ambiguous(records) -> dict[tuple[str, str], str]:
    """records: iterable of (name, state, city). Returns {(state, key): evidence} for same-page name clashes.

    A family needs >= 2 different cities under one city-stripped name AND at least one member whose name does
    not carry its own city: 'University of Agricultural Sciences' (Bengaluru) vs '..., Dharwad' is a family;
    'Anand Agricultural University' vs 'Navsari Agricultural University' is not (the city IS the name)."""
    groups = defaultdict(list)
    for name, state, city in records:
        if name:
            groups[(norm_state(state) or state, key(name, city))].append((name, city or ""))
    out = {}
    for k, members in groups.items():
        if _distinct_cities(c for _, c in members) and any(_name_lacks_city(n, c) for n, c in members):
            out[k] = "same page: " + "; ".join(sorted({f"{n} ({c})" for n, c in members}))
    return out


def code_ambiguous(records) -> dict[tuple[str, str], str]:
    """records: iterable of (name, state, code). Same name under 2+ codes in one state."""
    groups = defaultdict(set)
    for name, state, code in records:
        if name:
            groups[(norm_state(state) or state, key(name, None))].add(code)
    return {k: "codes: " + ", ".join(sorted(v)) for k, v in groups.items() if len(v) > 1}


def save(conn, found: dict) -> int:
    n = 0
    for (st, nn), ev in found.items():
        r = conn.execute("INSERT INTO ambiguous_name VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING 1",
                         (st or "", nn, ev[:500])).fetchone()
        n += bool(r)
    return n


def prescan() -> dict:
    """Scan every stored NIRF ranking page and AISHE-coded list for same-name families."""
    from .adapters.nirf import parse_tables
    from .adapters.pmvl import rows_from_pdf
    from .adapters.nmc import rows as nmc_rows
    found: dict = {}
    with db.tx() as c:
        docs = c.execute("""SELECT d.url, d.storage_key, s.code FROM document d JOIN source s ON s.id=d.source_id
                            WHERE s.code IN ('nirf','pmvl','nmc_seat_matrix')""").fetchall()
    pages = 0
    for url, keyp, src in docs:
        body = (RAW / keyp).read_bytes()
        try:
            if src == "nirf" and "Ranking" in url:
                found.update(page_ambiguous((r.get("name"), r.get("state"), r.get("city"))
                                            for r in parse_tables(body, url)))
                pages += 1
            elif src == "pmvl" and body[:4] == b"%PDF":
                found.update(code_ambiguous((r["name"], r["state"], r["code"]) for r in rows_from_pdf(body)))
            elif src == "nmc_seat_matrix" and body[:4] == b"%PDF":
                found.update(code_ambiguous((r["name"], r["state"], r["code"]) for r in nmc_rows(body)
                                            if r["code"].lower() != "newestablishment"))
        except Exception as e:  # one bad document must not stop the scan
            log.warning("prescan %s: %s", url, e)
    with db.tx() as c:
        added = save(c, found)
    log.info("prescan: %d NIRF pages, %d ambiguous names (%d new)", pages, len(found), added)
    return {"nirf_pages": pages, "ambiguous_names": len(found), "new": added}
