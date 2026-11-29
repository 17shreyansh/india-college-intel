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
    "chattisgarh": "chhattisgarh", "chhatisgarh": "chhattisgarh", "uttrakhand": "uttarakhand", "maharastra": "maharashtra",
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


# India Post: pincode prefix -> state. 3-digit entries override 2-digit zones that span states.
_PIN2 = {"11": "Delhi", "12": "Haryana", "13": "Haryana", "14": "Punjab", "15": "Punjab", "17": "Himachal Pradesh",
         "18": "Jammu and Kashmir", "19": "Jammu and Kashmir", "20": "Uttar Pradesh", "21": "Uttar Pradesh",
         "22": "Uttar Pradesh", "23": "Uttar Pradesh", "27": "Uttar Pradesh", "28": "Uttar Pradesh",
         "30": "Rajasthan", "31": "Rajasthan", "32": "Rajasthan", "33": "Rajasthan", "34": "Rajasthan",
         "36": "Gujarat", "37": "Gujarat", "38": "Gujarat", "39": "Gujarat", "40": "Maharashtra", "41": "Maharashtra",
         "42": "Maharashtra", "43": "Maharashtra", "44": "Maharashtra", "45": "Madhya Pradesh", "46": "Madhya Pradesh",
         "47": "Madhya Pradesh", "48": "Madhya Pradesh", "49": "Chhattisgarh", "50": "Telangana", "52": "Andhra Pradesh",
         "53": "Andhra Pradesh", "56": "Karnataka", "57": "Karnataka", "58": "Karnataka", "59": "Karnataka",
         "60": "Tamil Nadu", "61": "Tamil Nadu", "62": "Tamil Nadu", "63": "Tamil Nadu", "64": "Tamil Nadu",
         "67": "Kerala", "68": "Kerala", "69": "Kerala", "70": "West Bengal", "71": "West Bengal", "72": "West Bengal",
         "73": "West Bengal", "74": "West Bengal", "75": "Odisha", "76": "Odisha", "77": "Odisha", "78": "Assam",
         "80": "Bihar", "84": "Bihar", "85": "Bihar"}
_PIN3 = {"160": "Chandigarh", "403": "Goa", "737": "Sikkim",
         "744": "Andaman and Nicobar Islands", "682": "Kerala", "790": "Arunachal Pradesh", "791": "Arunachal Pradesh",
         "792": "Arunachal Pradesh", "793": "Meghalaya", "794": "Meghalaya", "795": "Manipur", "796": "Mizoram",
         "797": "Nagaland", "798": "Nagaland", "799": "Tripura", "244": "Uttarakhand", "246": "Uttarakhand",
         "247": "Uttarakhand", "248": "Uttarakhand", "249": "Uttarakhand", "262": "Uttarakhand", "263": "Uttarakhand",
         "814": "Jharkhand", "815": "Jharkhand", "816": "Jharkhand", "822": "Jharkhand", "825": "Jharkhand",
         "826": "Jharkhand", "827": "Jharkhand", "828": "Jharkhand", "829": "Jharkhand", "831": "Jharkhand",
         "832": "Jharkhand", "833": "Jharkhand", "834": "Jharkhand", "835": "Jharkhand", "500": "Telangana",
         "501": "Telangana", "502": "Telangana", "503": "Telangana", "504": "Telangana", "505": "Telangana",
         "506": "Telangana", "507": "Telangana", "508": "Telangana", "509": "Telangana", "515": "Andhra Pradesh",
         "516": "Andhra Pradesh", "517": "Andhra Pradesh", "518": "Andhra Pradesh", "520": "Andhra Pradesh",
         "521": "Andhra Pradesh", "522": "Andhra Pradesh", "523": "Andhra Pradesh", "524": "Andhra Pradesh"}
_PIN_RE = re.compile(r"(?<!\d)([1-9]\d{2})\s?(\d{3})(?!\d)")


def pincode_state(text: str | None) -> str | None:
    """State implied by the last 6-digit pincode in text ('Guntur -522601' -> Andhra Pradesh), else None."""
    if not text:
        return None
    m = None
    for m in _PIN_RE.finditer(text):
        pass
    if not m:
        return None
    p3 = m.group(1)
    return _PIN3.get(p3) or _PIN2.get(p3[:2])
