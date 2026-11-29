"""Re-link pass: re-score the human-review queue with the CURRENT matching rules and merge what now passes.

Merges are reversible and auditable: the absorbed entity keeps its row, gets institution_relation
(from=absorbed, rel='merged_into', to=survivor), and its claims/identifiers/aliases move to the survivor.
A merge never happens across a unique-key conflict (two AISHE codes, two NMC codes, ...).
"""
from __future__ import annotations

import logging
from collections import Counter

from . import db
from .normalize import norm_name
from .resolve import AUTO, UNIQUE_SCHEMES, Resolver, name_variants

log = logging.getLogger("merge")


def merge(c, absorbed: int, survivor: int, reason: str):
    c.execute("""UPDATE institution_identifier SET institution_id=%s WHERE institution_id=%s""", (survivor, absorbed))
    c.execute("""INSERT INTO institution_alias SELECT %s, alias, norm_alias, source_id FROM institution_alias
                 WHERE institution_id=%s ON CONFLICT DO NOTHING""", (survivor, absorbed))
    c.execute("DELETE FROM institution_alias WHERE institution_id=%s", (absorbed,))
    # Claims: move; if the survivor already has the identical claim, keep the survivor's and retire the copy.
    c.execute("""UPDATE claim a SET status='superseded', superseded_by=b.id FROM claim b
                 WHERE a.entity_id=%s AND b.entity_id=%s AND a.attribute=b.attribute
                   AND coalesce(a.academic_year,'')=coalesce(b.academic_year,'') AND a.qualifiers=b.qualifiers
                   AND a.source_id=b.source_id AND md5(a.value_json::text)=md5(b.value_json::text)""", (absorbed, survivor))
    c.execute("""UPDATE claim SET entity_id=%s WHERE entity_id=%s AND superseded_by IS NULL""", (survivor, absorbed))
    c.execute("""UPDATE claim SET entity_id=%s WHERE entity_id=%s""", (-absorbed, absorbed))   # retired copies keep history
    c.execute("""UPDATE institution s SET aishe_code=coalesce(s.aishe_code, a.aishe_code), city=coalesce(s.city, a.city),
                 kind=coalesce(s.kind, a.kind) FROM institution a WHERE s.id=%s AND a.id=%s""", (survivor, absorbed))
    c.execute("UPDATE institution SET aishe_code=NULL WHERE id=%s", (absorbed,))
    c.execute("""INSERT INTO institution_relation(from_id, rel, to_id) VALUES (%s,'merged_into',%s)
                 ON CONFLICT DO NOTHING""", (absorbed, survivor))


def relink() -> dict:
    n = Counter()
    with db.tx() as c:
        R = Resolver(c)
        rows = c.execute("""
            SELECT m.id, x.institution_id, m.candidate_id, m.raw_name, m.raw_state, a.city, b.city, b.norm_name
            FROM match_review m
            JOIN institution_identifier x ON x.scheme=m.scheme AND x.value=m.value
            JOIN institution a ON a.id=x.institution_id
            JOIN institution b ON b.id=m.candidate_id
            WHERE m.status='pending' AND x.institution_id<>m.candidate_id
              AND NOT EXISTS (SELECT 1 FROM institution_relation r WHERE r.from_id IN (x.institution_id, m.candidate_id))
            ORDER BY m.score DESC""").fetchall()
        for rid, src, cand, raw, st, city_a, city_b, cand_nn in rows:
            R._state = st
            names_b = [cand_nn] + [r[0] for r in c.execute(
                "SELECT norm_alias FROM institution_alias WHERE institution_id=%s", (cand,))]
            s = max(R.score(f, nb, city_a, city_b) for f in name_variants(raw) for nb in names_b)
            if s < AUTO:
                n["still_review"] += 1
                continue
            keys = dict(c.execute("SELECT scheme, value FROM institution_identifier WHERE institution_id=%s AND scheme = ANY(%s)",
                                  (src, list(UNIQUE_SCHEMES))).fetchall())
            if R._key_conflict(cand, keys):
                n["blocked_by_key"] += 1
                c.execute("UPDATE match_review SET status='rejected' WHERE id=%s", (rid,))
                continue
            # Survivor: the one with an AISHE code, else the candidate.
            has_aishe = c.execute("SELECT aishe_code IS NOT NULL FROM institution WHERE id=%s", (src,)).fetchone()[0]
            survivor, absorbed = (src, cand) if has_aishe and not c.execute(
                "SELECT aishe_code IS NOT NULL FROM institution WHERE id=%s", (cand,)).fetchone()[0] else (cand, src)
            merge(c, absorbed, survivor, f"relink score {s:.1f}")
            c.execute("UPDATE match_review SET status='approved' WHERE id=%s", (rid,))
            n["merged"] += 1
    log.info("relink: %s", dict(n))
    return dict(n)
