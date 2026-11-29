"""Derived (clearly labelled) facts computed from other claims.

infer_state: an institution without a state whose city maps to exactly one state across the rest of the
data (>= 3 institutions, >= 95% agreement) gets location.state from source 'derived', method city_lookup_v1.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from . import db
from .normalize import norm_name


def infer_state() -> dict:
    n = Counter()
    with db.tx() as c:
        city_states = defaultdict(Counter)
        for city, st in c.execute("SELECT city, state FROM institution WHERE city IS NOT NULL AND state IS NOT NULL"):
            city_states[norm_name(city)][st] += 1
        lookup = {}
        for city, cnt in city_states.items():
            st, k = cnt.most_common(1)[0]
            if city and sum(cnt.values()) >= 3 and k / sum(cnt.values()) >= 0.95:
                lookup[city] = (st, k, sum(cnt.values()))
        rows = c.execute("SELECT id, city FROM institution WHERE state IS NULL AND city IS NOT NULL").fetchall()
        for iid, city in rows:
            hit = lookup.get(norm_name(city))
            if not hit:
                n["no_lookup"] += 1
                continue
            st, k, tot = hit
            c.execute("UPDATE institution SET state=%s WHERE id=%s", (st, iid))
            db.add_claim(c, entity_id=iid, attribute="location.state", value=st, source_code="derived",
                         method="city_lookup_v1", document_id=None,
                         evidence=f"city '{city}' -> {st} for {k}/{tot} institutions with known state")
            n["inferred"] += 1
    return dict(n)
