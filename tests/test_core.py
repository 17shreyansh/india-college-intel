"""Regression tests: entity matching bands, normalisation, Indian money parsing.

Run: python -m pytest -q tests/
"""
import pytest

from cid.normalize import norm_name, norm_state, parse_inr
from cid.resolve import AUTO, REVIEW, Resolver

R = Resolver.__new__(Resolver)   # scoring needs no DB
ST = "Test State"   # these cases model matching WITHIN one state (resolver blocks by state)
R.ambiguous, R._state = set(), ST


def band(a, b, ca=None, cb=None, ambiguous=False):
    R._state = ST
    R.ambiguous = {(ST, norm_name(a)), (ST, norm_name(b))} if ambiguous else set()
    s = R.score(norm_name(a), norm_name(b), ca, cb)
    return "auto" if s >= AUTO else "review" if s >= REVIEW else "new"


# Different real institutions: must NEVER auto-merge.
DIFFERENT = [
    ("AMAL JYOTHI COLLEGE OF ENGINEERING", "NSS College of Engineering", None, None),
    ("Indian Institute of Technology Guwahati", "Indian Institute of Information Technology Guwahati", "Guwahati", "Guwahati"),
    ("Indian Institute of Technology Roorkee", "Roorkee Institute of Technology", "Roorkee", "Roorkee"),
    ("National Institute of Technology Patna", "Indian Institute of Technology Patna", "Patna", "Patna"),
    ("Mahendra College of Engineering", "Mahendra Engineering College", None, None),
    ("R.M.K. Engineering College", "National Engineering College", None, None),
    ("Government Engineering College", "Govt. Engineering College, RAMANAGARA", None, "Ramanagara"),
    ("Sher-e-Kashmir University of Agricultural Science and Technology of Kashmir",
     "Sher-e-Kashmir University of Agricultural Science and Technology of Jammu", None, "Jammu"),
    ("Government Degree College", "Government Degree College, Jaggampeta", None, "Jaggampeta"),
    ("Government Degree College", "Government Degree College", None, None),
    ("Government Degree College", "Government Degree College", "Rajahmundry", "Jaggampeta"),
    ("Government Dental College", "GOVERNMENT DENTAL COLLEGE, JAMNAGAR", "Ahmedabad", "Jamnagar"),
    ("Terna Public Charitable Trust's Terna Engineering College",
     "Terna Public Charitable Trust`s College of Engineering", None, None),
]

SAME = [
    ("Indian Institute Of Technology, Bombay", "Indian Institute of Technology Bombay", "Bombay", "Mumbai"),
    ("IIT Madras", "Indian Institute of Technology Madras", "Chennai", "Chennai"),
    ("Veermata Jijabai Technological Institute,  (VJTI, Mumbai)", "Veermata Jijabai Technological Institute", "Mumbai", "Mumbai"),
    ("Christ University", "Christ University, Bangalore", "Bengaluru", "Bangalore"),
    ("Christ University", "Christ University, Bangalore", "Bengaluru", None),
    ("R. M. K. College of Engineering and Technology", "RMK College of Engineering & Technology", None, None),
    ("Vignan`s Institute of Information Technology", "Vignan's Institute of Information Technology", "Visakhapatnam", "Visakhapatnam"),
    ("Indian Institute of Technology Kanpur", "Indian Institute of Technology, Kanpur", None, "Kanpur"),
    ("Government Dental College", "GOVERNMENT DENTAL COLLEGE, JAMNAGAR", "Jamnagar", "Jamnagar"),
]


@pytest.mark.parametrize("a,b,ca,cb", DIFFERENT)
def test_never_auto_merge_different(a, b, ca, cb):
    assert band(a, b, ca, cb) != "auto"


@pytest.mark.parametrize("a,b,ca,cb", SAME)
def test_auto_merge_same(a, b, ca, cb):
    assert band(a, b, ca, cb) == "auto"


@pytest.mark.parametrize("raw,inr", [("1700000(Seventeen Laksh)", 1700000), ("1.25 L", 125000),
                                      ("Rs. 1,25,000", 125000), ("2.5 Cr", 25000000), ("62,500/sem", 62500),
                                      ("₹ 4.5 lakh p.a.", 450000), (None, None), ("NA", None)])
def test_parse_inr(raw, inr):
    assert parse_inr(raw) == inr


@pytest.mark.parametrize("raw,st", [("Orissa", "Odisha"), ("NCT of Delhi", "Delhi"), ("J&K", "Jammu and Kashmir"),
                                     ("Dadra & Nagar Haveli and Daman & Diu", "Dadra and Nagar Haveli and Daman and Diu"),
                                     ("Andaman & Nicobar", "Andaman and Nicobar Islands"), ("Chattisgarh", "Chhattisgarh"),
                                     ("UTTAR PRADESH", "Uttar Pradesh"), ("Atlantis", None)])
def test_norm_state(raw, st):
    assert norm_state(raw) == st


from cid.adapters.nirf import nirf_keys  # noqa: E402


@pytest.mark.parametrize("ir,key", [("IR-E-U-0456", {"nirf_inst": "U-456"}), ("IR-O-U-0456", {"nirf_inst": "U-456"}),
                                     ("IR-1-O-O-U-0246", {"nirf_inst": "U-246"}), ("IR-2-C-OC-I-1323", {"nirf_inst": "I-1323"}),
                                     ("IR17-ENGG-1-1-77", {"nirf_inst17": "77"}), ("NIRF-ENGG-INF-77", {"nirf_inst16": "INF-77"})])
def test_nirf_keys(ir, key):
    assert nirf_keys(ir) == key


def test_same_name_family_needs_matching_city():
    # 'University of Agricultural Sciences' exists in Bengaluru, Dharwad and Raichur (learned as ambiguous).
    n = "University of Agricultural Sciences"
    assert band(n, n, "Raichur", "Bengaluru", ambiguous=True) != "auto"
    assert band(n, n, None, "Bengaluru", ambiguous=True) != "auto"       # city-less record: human decides
    assert band(n, n, "Bengaluru", "Bangalore", ambiguous=True) == "auto"


def test_city_field_noise_tolerated_for_unique_names():
    # One institution, different city fields across NIRF years: must still merge.
    assert band("Goa Institute of Management", "Goa Institute of Management", "Sanquelim", "Panaji") == "auto"
    assert band("Guru Jambheshwar University of Science and Technology, Hissar",
                "Guru Jambheshwar University of Science and Technology", "Hisar", "Hisar") == "auto"
    assert band("Maharaja's College, Ernakulam- 682 011", "Maharaja S College, Ernakulam", "Ernakulam", "Ernakulam") == "auto"


from cid.ambiguity import page_ambiguous  # noqa: E402


def test_family_detection():
    fam = page_ambiguous([("University of Agricultural Sciences", "Karnataka", "Bengaluru"),
                          ("University of Agricultural Sciences, Dharwad", "Karnataka", "Dharwad")])
    assert fam  # the name itself is shared across cities
    not_fam = page_ambiguous([("Anand Agricultural University", "Gujarat", "Anand"),
                              ("Navsari Agricultural University", "Gujarat", "Navsari")])
    assert not not_fam  # the city IS the distinguishing part of each name


def test_city_written_in_name_confirms_family_member():
    n1, n2 = "Jaipuria Institute of Management, Noida", "Jaipuria Institute of Management"
    assert band(n1, n2, None, "Noida", ambiguous=True) == "auto"
    assert band(n1, n2, None, "Lucknow", ambiguous=True) != "auto"


from cid.resolve import name_variants  # noqa: E402


def best_band(raw, cand, ca=None, cb=None):
    R.ambiguous, R._state = set(), ST
    s = max(R.score(f, norm_name(cand), ca, cb) for f in name_variants(raw))
    return "auto" if s >= AUTO else "review" if s >= REVIEW else "new"


def test_variants_link_locality_and_trust_prefixes():
    assert best_band("St. Francis Institute of Technology,Borivali, Mumbai", "St. Francis Institute of Technology",
                     "Mumbai", "Mumbai") == "auto"
    assert best_band("Pradnya Niketan Education Society's Nagesh Karajagi Orchid College of Engineering & Technology, Solapur",
                     "Nagesh Karajagi Orchid College of Engineering and Technology, Solapur.", "Solapur", "Solapur") == "auto"
    # generic tail after a trust prefix must not merge across cities
    assert best_band("Shri Shivaji Education Society's College of Engineering and Technology, Akola",
                     "College of Engineering and Technology", "Akola", "Dhamangaon") != "auto"


def test_stateless_matching_needs_city():
    # JoSAA/NBA records carry no state: 'IIIT <city>' names must never collapse across cities.
    R._state = None
    try:
        s = R.score(norm_name("Indian Institute of Information Technology (IIIT) Nagpur"),
                    norm_name("Indian Institute of Information Technology Lucknow"), "Nagpur", "Lucknow")
        assert s < AUTO
        s = R.score(norm_name("Indian Institute of Information Technology Lucknow"),
                    norm_name("Indian Institute of Information Technology, Lucknow"), "Lucknow", None)
        assert s >= AUTO          # city written in the other name confirms it
    finally:
        R._state = ST
