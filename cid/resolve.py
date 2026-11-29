"""Entity resolution onto canonical institutions (AISHE code is the canonical key when known).

Pipeline (guide §Institution identity):
 1. hard keys  - exact (scheme, value) already crosswalked, or an AISHE code
 2. blocking   - only compare within the same state
 3. normalise  - abbreviations, legal suffixes, stopwords (normalize.norm_name)
 4. score      - token_sort / token_set similarity + city agreement + discriminator penalty
 5. 3 bands    - >= AUTO: merge | REVIEW..AUTO: new provisional entity + review row | < REVIEW: new entity
 6. never destroy - merges are identifier links; review rows keep the evidence.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from rapidfuzz import fuzz

from .normalize import clean_ws, norm_name, norm_state

# Hard-key schemes where one institution has exactly one value: a different value vetoes a merge.
UNIQUE_SCHEMES = {"aishe", "nmc_college", "nirf_inst", "nirf_inst17", "nirf_inst16", "mhtcet_inst", "josaa_inst", "aicte_id", "naac_track"}
AUTO = 90.0     # order-sensitive ratio on city-stripped names, AND identical distinctive cores
REVIEW = 75.0
# Words that say *what kind* of institution it is, not *which* one. Deliberately excludes
# indian/national/international/information/all/women/... which DO distinguish IIT vs NIT vs IIIT.
GENERIC = set("institute technology university college engineering science sciences medical management "
              "research education center government private state central pharmacy studies school academy "
              "foundation trust society arts commerce law campus group institutions faculty department "
              "advanced professional polytechnic deemed".split())


def _tokens(nn: str) -> list[str]:
    """Join runs of single letters ('r m k' -> 'rmk') so initials compare as one token."""
    out, run = [], ""
    for t in nn.split():
        if len(t) == 1 and t.isalpha():
            run += t
            continue
        if run:
            out.append(run)
            run = ""
        out.append(t)
    if run:
        out.append(run)
    return out


# Words that are not GENERIC (they can distinguish, e.g. IIT vs NIT) but are too common to identify an
# institution on their own: a name whose distinctive tokens are ONLY these is treated as generic.
WEAK = set("degree women womens girls boys post graduate pg dental nursing mahila kanya model first grade junior "
           "senior evening day city new general national indian international regional district rural "
           "technical teachers training hindu muslim christian city".split())


def core(nn: str, cities: set[str]) -> Counter:
    """Distinctive tokens as a multiset ('Sher-e-Kashmir ... of Kashmir' has kashmir x2)."""
    return Counter(t for t in _tokens(nn) if t not in GENERIC and t not in cities and not t.isdigit())


def _city_tokens(*cities) -> set[str]:
    out = set()
    for c in cities:
        if c:
            out |= {t for t in norm_name(c).split() if len(t) > 2}
    return out


def _strip_city(tokens: list[str], ct: set[str]) -> list[str]:
    """Drop the record's own city from its name, tolerating spelling variants (Hissar/Hisar)."""
    if not ct:
        return tokens
    return [t for t in tokens if t not in ct and not (len(t) > 4 and any(fuzz.ratio(t, c) >= 85 for c in ct))]


def _fuzzy_equal_sets(a: Counter, b: Counter) -> bool:
    if a == b:
        return True
    if sum(a.values()) != sum(b.values()):
        return False
    rest = list(b.elements())
    for t in a.elements():
        m = next((u for u in rest if u == t or (len(t) > 4 and fuzz.ratio(t, u) >= 88)), None)
        if m is None:
            return False
        rest.remove(m)
    return True


_POSSESSIVE = re.compile(r"^.*?\b(?:society|sanstha|trust|mandal|samiti|sabha|foundation|education|educational|"
                         r"institutes?|vidyapeeth|shikshan|prasarak|seva)\s*[`'’]?s\b\s*", re.I)


def name_variants(raw: str) -> list[str]:
    """Normalised forms of one raw name: full; head before the first comma (locality tails such as
    'Borivali, Mumbai'); and the part after a trust/society possessive prefix
    ("Pradnya Niketan Education Society's Nagesh Karajagi Orchid College"). Short variants are dropped."""
    raw = clean_ws(raw)
    forms = [raw]
    if "," in raw:
        forms.append(raw.split(",")[0])
    for f in list(forms):
        t = _POSSESSIVE.sub("", f)
        if t != f:
            forms.append(t)
    out = []
    for f in forms:
        nn = norm_name(f)
        if nn and len(nn.split()) >= 2 and nn not in out:
            out.append(nn)
    return out or [norm_name(raw)]


class Resolver:
    def __init__(self, conn):
        self.c = conn
        self.by_state: dict[str | None, list[tuple[int, str, str | None]]] = defaultdict(list)
        self.city: dict[int, str | None] = {}      # current city per entity (learned cities update this)
        for iid, nn, st, city in conn.execute("SELECT id, norm_name, state, city FROM institution"):
            self._add(st, (iid, nn, None))
            self.city[iid] = city or None
        for iid, na, st, city in conn.execute(
                """SELECT a.institution_id, a.norm_alias, i.state, i.city FROM institution_alias a
                   JOIN institution i ON i.id=a.institution_id"""):
            self.by_state[st].append((iid, na, None))
        self.ambiguous: set[tuple[str | None, str]] = {
            (st or None, nn) for st, nn in conn.execute("SELECT state, norm_name FROM ambiguous_name")}
        self._state: str | None = None
        self.stats = defaultdict(int)

    # -------------------------------------------------------------------
    def score(self, a: str, b: str, city_a: str | None, city_b: str | None) -> float:
        """Similarity of two normalised names in one state, 0-100. Bands: >=AUTO merge, >=REVIEW human."""
        # Each name loses its OWN city only (stripping the other side's city over-merges).
        cta, ctb = _city_tokens(city_a), _city_tokens(city_b)
        ta, tb = _strip_city(_tokens(a), cta), _strip_city(_tokens(b), ctb)
        sa, sb = " ".join(ta), " ".join(tb)
        # A leftover token that is the OTHER record's city is fine ('Christ University Bengaluru' vs city Bengaluru).
        ca = core(" ".join(_strip_city(ta, ctb)), set())
        cb = core(" ".join(_strip_city(tb, cta)), set())
        if city_a and city_b:
            x, y = norm_name(city_a), norm_name(city_b)
            city_conflict = not (x == y or x in y or y in x or fuzz.ratio(x, y) >= 80)
        else:
            city_conflict = False
        city_confirmed = bool(city_a and city_b and not city_conflict)
        # A record without a city field may still name its city ('Jaipuria Institute of Management, Noida').
        if not city_confirmed and (bool(city_a) != bool(city_b)):
            named = set(_tokens(b if city_a else a))
            other = cta if city_a else ctb
            city_confirmed = bool(other) and other <= named
        st = getattr(self, "_state", None)
        amb = getattr(self, "ambiguous", set())
        # Without a state (JoSAA, NBA) every name is a potential same-name family across India
        # ('Indian Institute of Information Technology' + city): a matching city is then mandatory.
        ambiguous = st is None or any((st, n) in amb for n in (a, b, sa, sb))
        strong_a = [t for t in ca if t not in WEAK]
        strong_b = [t for t in cb if t not in WEAK]

        # 0. Identical names carrying a distinctive token ('IIT Kanpur': 'kanpur' identifies it).
        if a == b and not ambiguous and any(t not in WEAK for t in core(a, set())):
            return 100.0

        # 1. Generic-only names ("Government Degree College", "Women's College"): exact name AND same known city.
        if not strong_a and not strong_b:
            same = sa == sb
            return 100.0 if (same and city_confirmed) else (REVIEW if same and not city_conflict else 0.0)

        # 2. Known same-name family (learned from data): only a confirmed matching city may merge.
        if ambiguous and not city_confirmed:
            return REVIEW + 5 if (a == b or sa == sb) else min(REVIEW, fuzz.token_sort_ratio(sa, sb))
        # Otherwise the city FIELD is noisy across years (locality vs district) and must not veto a match.
        if not ambiguous:
            city_conflict = False

        if a == b and not city_conflict:
            return 100.0
        if _fuzzy_equal_sets(ca, cb):
            # Order-sensitive: 'X College of Engg' != 'X Engg College'. Also compare with both records'
            # cities removed (city written in the name on one side, in the city field on the other).
            both = cta | ctb
            s = max(fuzz.ratio(sa, sb), fuzz.ratio(" ".join(_strip_city(_tokens(a), both)),
                                                   " ".join(_strip_city(_tokens(b), both))))
        else:
            ka, kb = set(ca), set(cb)
            inter = len(ka & kb) / max(1, len(ka | kb))
            s = min(REVIEW + 10, fuzz.token_sort_ratio(sa, sb)) if inter >= 0.5 else 0.0
            s = min(s, AUTO - 0.1)          # never auto-merge when distinctive tokens differ
        if city_conflict:
            s = min(s, AUTO - 0.1) - 10
        return s

    def best(self, nn: str, state: str | None, city: str | None, keys: dict | None = None,
             variants: list[str] | None = None):
        self._state = state
        forms0 = variants or [nn]
        if state and len(self.by_state.get(state, [])) <= 600:
            cands = self.by_state.get(state, [])
        elif state:
            # Large state (thousands of colleges): only names sharing a distinctive token, plus
            # generic-only names (which need an exact name + city anyway) via their exact form.
            idx = self._token_index()
            keys_ = {t for f in forms0 for t in _tokens(f) if t not in GENERIC and t not in WEAK and len(t) > 2}
            seen, cands = set(), []
            for t in keys_:
                for x in idx.get((state, t), ()):
                    if (x[0], x[1]) not in seen:
                        seen.add((x[0], x[1]))
                        cands.append(x)
            for f in forms0:
                for x in self._exact.get((state, f), ()):
                    if (x[0], x[1]) not in seen:
                        seen.add((x[0], x[1]))
                        cands.append(x)
        else:
            # No state (JoSAA, NBA): block on shared distinctive tokens via an inverted index.
            idx = self._token_index()
            keys_ = {t for f in forms0 for t in _tokens(f) if t not in GENERIC and t not in WEAK and len(t) > 2}
            seen, cands = set(), []
            for t in keys_:
                for x in idx.get(t, ()):
                    if x not in seen:
                        seen.add(x)
                        cands.append(x)
        per_id: dict[int, tuple[float, str]] = {}
        forms = variants or [nn]
        for iid, cn, _ in cands:
            s = max(self.score(f, cn, city, self.city.get(iid)) for f in forms)
            if iid not in per_id or s > per_id[iid][0]:
                per_id[iid] = (s, cn)
        for iid, (s, cn) in sorted(per_id.items(), key=lambda kv: -kv[1][0]):
            if s < REVIEW:
                break
            if keys and self._key_conflict(iid, keys):
                self.stats["blocked_by_key"] += 1
                continue
            return (iid, s, cn)
        return None

    def _token_index(self):
        """Inverted index: token -> entries (state-less lookups) and (state, token) -> entries."""
        if getattr(self, "_tix", None) is None:
            self._tix = defaultdict(list)
            self._exact = defaultdict(list)
            for st, v in self.by_state.items():
                for entry in v:
                    self._index_entry(st, entry)
        return self._tix

    def _index_entry(self, st, entry):
        self._exact[(st, entry[1])].append(entry)
        for t in set(_tokens(entry[1])):
            if t not in GENERIC and t not in WEAK and len(t) > 2:
                self._tix[t].append(entry)
                self._tix[(st, t)].append(entry)

    def _add(self, st, entry):
        """Register a name under its state (and in the token indexes once they exist)."""
        self.by_state[st].append(entry)
        if getattr(self, "_tix", None) is not None:
            self._index_entry(st, entry)

    def _key_conflict(self, iid: int, keys: dict) -> bool:
        """True if the entity already holds a DIFFERENT value for any unique hard-key scheme we carry."""
        for scheme, val in keys.items():
            if scheme not in UNIQUE_SCHEMES:
                continue
            r = self.c.execute("SELECT 1 FROM institution_identifier WHERE institution_id=%s AND scheme=%s AND value<>%s LIMIT 1",
                               (iid, scheme, val)).fetchone()
            if r:
                return True
        return False

    # -------------------------------------------------------------------
    def resolve(self, *, scheme: str, value: str, name: str, state: str | None = None, city: str | None = None,
                kind: str | None = None, aishe_code: str | None = None, source_id: int | None = None,
                allow_fuzzy: bool = True, keys: dict | None = None) -> int:
        """keys: extra hard identifiers {scheme: value}; unique schemes also veto conflicting fuzzy merges."""
        c = self.c
        name = clean_ws(name)
        st = norm_state(state) or (state if state else None)
        nn = norm_name(name)

        keys = dict(keys or {})
        keys[scheme] = value
        if aishe_code:
            keys["aishe"] = aishe_code
        for sch, val in keys.items():
            row = c.execute("SELECT institution_id FROM institution_identifier WHERE scheme=%s AND value=%s",
                            (sch, val)).fetchone()
            if row and not self._key_conflict(row[0], keys):
                self.stats["hard_existing" if sch == scheme else f"hard_{sch}"] += 1
                for s2, v2 in keys.items():
                    self._link(row[0], s2, v2, "hard_key", 100)
                self._alias(row[0], name, nn, source_id)
                self._learn_city(row[0], city)
                return row[0]

        if aishe_code:
            row = c.execute("SELECT id FROM institution WHERE aishe_code=%s", (aishe_code,)).fetchone()
            if not row:
                row = c.execute("SELECT institution_id FROM institution_identifier WHERE scheme='aishe' AND value=%s",
                                (aishe_code,)).fetchone()
            if row:
                iid = row[0]
                self.stats["hard_aishe"] += 1
                self._link(iid, scheme, value, "hard_key", 100)
                self._alias(iid, name, nn, source_id)
                return iid

        if allow_fuzzy:
            b = self.best(nn, st, city, keys, variants=name_variants(name))
            if b and b[1] >= AUTO and not (aishe_code and self._has_other_aishe(b[0], aishe_code)):
                iid = b[0]
                self.stats["fuzzy_auto"] += 1
                for s2, v2 in keys.items():
                    self._link(iid, s2, v2, "fuzzy_auto", b[1])
                self._learn_city(iid, city)
                if aishe_code:
                    self._set_aishe(iid, aishe_code)
                self._alias(iid, name, nn, source_id)
                return iid
        else:
            b = None

        iid = c.execute(
            """INSERT INTO institution(canonical_name, norm_name, kind, state, city, aishe_code)
               VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
            (name, nn, kind, st, city, aishe_code)).fetchone()[0]
        self._add(st, (iid, nn, None))
        self.city[iid] = city or None
        for s2, v2 in keys.items():
            self._link(iid, s2, v2, "seed", None)
        self._alias(iid, name, nn, source_id)
        if b and b[1] >= REVIEW:
            self.stats["review"] += 1
            cand = c.execute("SELECT canonical_name FROM institution WHERE id=%s", (b[0],)).fetchone()[0]
            c.execute("""INSERT INTO match_review(scheme,value,raw_name,raw_state,candidate_id,candidate_name,score)
                         VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                      (scheme, value, name, st, b[0], cand, round(b[1], 1)))
        else:
            self.stats["new"] += 1
        return iid

    # -------------------------------------------------------------------
    def _learn_city(self, iid, city):
        """A city-less entity (e.g. from an AISHE-coded list) takes the city of its first matched record, so a
        same-named institution in another city ('JNTU' Hyderabad/Kakinada/Anantapur) can no longer merge into it."""
        if city and not self.city.get(iid):
            self.city[iid] = city
            self.c.execute("UPDATE institution SET city=%s WHERE id=%s AND city IS NULL", (city, iid))

    def _has_other_aishe(self, iid, code):
        r = self.c.execute("SELECT aishe_code FROM institution WHERE id=%s", (iid,)).fetchone()
        return bool(r and r[0] and r[0] != code)

    def _set_aishe(self, iid, code):
        self.c.execute("UPDATE institution SET aishe_code=%s WHERE id=%s AND aishe_code IS NULL "
                       "AND NOT EXISTS (SELECT 1 FROM institution WHERE aishe_code=%s)", (code, iid, code))
        self._link(iid, "aishe", code, "hard_key", 100)

    def _link(self, iid, scheme, value, method, score):
        self.c.execute("""INSERT INTO institution_identifier VALUES (%s,%s,%s,%s,%s)
                          ON CONFLICT (scheme, value) DO NOTHING""", (iid, scheme, value, method, score))

    def _alias(self, iid, name, nn, source_id):
        r = self.c.execute("""INSERT INTO institution_alias VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING 1""",
                           (iid, name, nn, source_id)).fetchone()
        if r:
            st = self.c.execute("SELECT state FROM institution WHERE id=%s", (iid,)).fetchone()[0]
            self._add(st, (iid, nn, None))
