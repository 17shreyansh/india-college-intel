"""Normalisation: institution names, states, Indian number/money formats."""
from __future__ import annotations

import re
import unicodedata

ABBREV = {
    "govt": "government", "gov": "government", "engg": "engineering", "engr": "engineering",
    "inst": "institute", "instt": "institute", "tech": "technology", "technol": "technology",
    "univ": "university", "vishwavidyalaya": "university", "vishwavidyalay": "university",
    "vidyalaya": "university", "mgmt": "management", "mgt": "management", "sci": "science",
    "sc": "science", "coll": "college", "clg": "college", "med": "medical", "pharm": "pharmacy",
    "res": "research", "edu": "education", "educ": "education", "natl": "national",
    "intl": "international", "st": "saint", "dr": "doctor", "smt": "", "shri": "", "sri": "",
    "shree": "", "sree": "", "mahavidyalaya": "college", "mahavidyalay": "college",
    "centre": "center", "pvt": "private", "ltd": "", "iit": "indian institute of technology",
    "nit": "national institute of technology", "iiit": "indian institute of information technology",
    "iim": "indian institute of management", "aiims": "all india institute of medical sciences",
    "iiser": "indian institute of science education and research",
    # renamed cities: map both sides to the current name so 'IIT Bombay' == 'IIT Mumbai'-style variants compare
    "bombay": "mumbai", "bangalore": "bengaluru", "madras": "chennai", "calcutta": "kolkata", "poona": "pune",
    "gurgaon": "gurugram", "trivandrum": "thiruvananthapuram", "mysore": "mysuru", "baroda": "vadodara",
    "banaras": "varanasi", "benares": "varanasi", "allahabad": "prayagraj", "cochin": "kochi",
    "mangalore": "mangaluru", "belgaum": "belagavi", "hubli": "hubballi", "gulbarga": "kalaburagi",
    "pondicherry": "puducherry", "trichy": "tiruchirappalli", "tiruchirapalli": "tiruchirappalli",
}
STOP = {"of", "the", "and", "for", "in", "at", "a"}
LEGAL = re.compile(r"\((autonomous|deemed[^)]*|a|an autonomous[^)]*|govt\.?|aided|unaided|private|pvt)\)|"
                   r"\b(autonomous|deemed to be university|deemed university|deemed-to-be university)\b", re.I)

STATES = {
    "andaman and nicobar islands": "Andaman and Nicobar Islands", "andhra pradesh": "Andhra Pradesh",
    "arunachal pradesh": "Arunachal Pradesh", "assam": "Assam", "bihar": "Bihar", "chandigarh": "Chandigarh",
    "chhattisgarh": "Chhattisgarh", "dadra and nagar haveli and daman and diu": "Dadra and Nagar Haveli and Daman and Diu",
    "delhi": "Delhi", "goa": "Goa", "gujarat": "Gujarat", "haryana": "Haryana", "himachal pradesh": "Himachal Pradesh",
    "jammu and kashmir": "Jammu and Kashmir", "jharkhand": "Jharkhand", "karnataka": "Karnataka", "kerala": "Kerala",
    "ladakh": "Ladakh", "lakshadweep": "Lakshadweep", "madhya pradesh": "Madhya Pradesh", "maharashtra": "Maharashtra",
    "manipur": "Manipur", "meghalaya": "Meghalaya", "mizoram": "Mizoram", "nagaland": "Nagaland", "odisha": "Odisha",
    "puducherry": "Puducherry", "punjab": "Punjab", "rajasthan": "Rajasthan", "sikkim": "Sikkim",
    "tamil nadu": "Tamil Nadu", "telangana": "Telangana", "tripura": "Tripura", "uttar pradesh": "Uttar Pradesh",
    "uttarakhand": "Uttarakhand", "west bengal": "West Bengal",
}
STATE_ALIASES = {
    "orissa": "odisha", "pondicherry": "puducherry", "nct of delhi": "delhi", "new delhi": "delhi",
    "uttaranchal": "uttarakhand", "j and k": "jammu and kashmir",
    "andaman and nicobar": "andaman and nicobar islands",
    "dadra and nagar haveli": "dadra and nagar haveli and daman and diu", "daman and diu": "dadra and nagar haveli and daman and diu",
    "the dadra and nagar haveli and daman and diu": "dadra and nagar haveli and daman and diu",
    "chattisgarh": "chhattisgarh",
    "tamilnadu": "tamil nadu", "telengana": "telangana", "west bangal": "west bengal",
}


def clean_ws(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace(" ", " ")).strip()


def norm_state(s: str | None) -> str | None:
    if not s:
        return None
    k = clean_ws(s).lower().replace("&", " and ")
    k = re.sub(r" +", " ", re.sub(r"[^a-z ]", "", k)).strip()
    k = STATE_ALIASES.get(k, k)
    return STATES.get(k)


def norm_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = LEGAL.sub(" ", s)
    # Drop parenthetical asides '(VJTI, Mumbai)' but keep ones that identify a distinct institution.
    s = re.sub(r"\(([^)]*)\)", lambda m: " " + " ".join(w for w in m.group(1).split()
                                                     if w in ("evening", "morning", "women", "womens", "girls", "boys")) + " ", s)
    s = re.sub(r"\s+[-,]\s*(affiliated to|approved by|managed by)\b.*$", " ", s)
    s = s.replace("&", " and ")
    s = re.sub(r"\b\d{3}\s?\d{3}\b", " ", s)   # pincodes '682 011' / '682011'
    s = re.sub(r"[.'`’]", "", s)           # Govt. -> govt, St.'s -> sts
    s = re.sub(r"\b([a-z]{3,}) s\b", r"\1s", s)   # 'Maharaja S College' (lost apostrophe) -> maharajas
    s = re.sub(r"[^a-z0-9]+", " ", s)
    out = []
    for t in s.split():
        t = ABBREV.get(t, t)
        out.extend(x for x in t.split() if x and x not in STOP)
    return " ".join(out)


_WORD_NUM = re.compile(r"\(.*?\)")


def parse_inr(raw: str | None) -> int | None:
    """'1,25,000', '1.25 L', 'Rs. 1.25 lakh', '1700000(Seventeen Laksh)', '2.5 Cr' -> rupees (int)."""
    if raw is None:
        return None
    s = _WORD_NUM.sub("", str(raw)).lower().replace("rs.", "").replace("rs", "").replace("₹", "").replace("inr", "")
    s = s.replace(",", "").strip()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(crore|cr|lakhs?|lacs?|lakh|l|k|thousand)?\b", s)
    if not m:
        return None
    v = float(m.group(1))
    mult = {"crore": 1e7, "cr": 1e7, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "l": 1e5,
            "k": 1e3, "thousand": 1e3}.get(m.group(2) or "", 1)
    return int(round(v * mult))


def parse_int(raw) -> int | None:
    if raw is None:
        return None
    s = clean_ws(str(raw)).replace(",", "")
    return int(s) if re.fullmatch(r"\d+", s) else None
