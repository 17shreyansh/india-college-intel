#!/usr/bin/env python3
"""India College Data Intelligence pipeline CLI.

  python run.py init
  python run.py prescan     # learn same-name families from stored pages (run before matching)
  python run.py nirf [--years 2025 2024 ...] [--category Engineering]
  python run.py nirf-pdf [--years 2025] [--limit N]
  python run.py pmvl
  python run.py nmc
  python run.py josaa [--years 2025 2024 2023]   # IIT/NIT/IIIT opening-closing ranks (final round)
  python run.py nba                  # NBA accredited programmes
  python run.py mhtcet                # Maharashtra engineering CAP cutoffs 2026-27
  python run.py naac               # NAAC grades (official list via Mendeley Data)
  python run.py aicte-mirror       # AICTE institutes + approved intake 2025-26 (mirror)
  python run.py ugc                 # UGC autonomous colleges (official list)
  python run.py aishe-mirror        # full AISHE directory via verified public mirror (~70k)
  python run.py aishe --file <All Colleges AISHE Dashboard.xlsx> [--kind college|university|standalone]
  python run.py relink      # re-score review queue with current rules, merge what passes
  python run.py resolve      # build resolved profile view + exports + coverage report
  python run.py all
"""
import argparse
import logging
import sys

from cid import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
ALL_YEARS = list(range(2025, 2015, -1))   # newest first: canonical names come from the latest data


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    ap.add_argument("--years", type=int, nargs="*")
    ap.add_argument("--category")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--file")
    ap.add_argument("--kind")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--new-only", action="store_true", help="nirf-pdf: skip documents already extracted")
    ap.add_argument("--stored-only", action="store_true", help="nirf-pdf: only PDFs already in the raw store")
    a = ap.parse_args(argv)
    db.init_schema()

    if a.cmd in ("prescan", "all"):
        from cid.ambiguity import prescan
        print("Prescan:", prescan())
    if a.cmd in ("nirf", "all"):
        from cid.adapters.nirf import NirfIngest, category_pages
        n = NirfIngest()
        for y in a.years or ALL_YEARS:
            if a.category:
                n.run_category(y, a.category, category_pages(n.f, y)[a.category])
            else:
                n.run_year(y)
        print("NIRF:", n.counts)
    if a.cmd in ("nirf-pdf", "all"):
        from cid.adapters.nirf_pdf import run as pdf_run
        print("NIRF PDFs:", pdf_run(years=a.years or [2025], limit=a.limit, workers=a.workers,
                                    stored_only=a.stored_only, new_only=a.new_only))
    if a.cmd in ("pmvl", "all"):  # noqa: E501 (order in 'all' is prescan, nirf, ... ; for a fresh build run pmvl first)
        from cid.adapters.pmvl import run as pmvl_run
        print("PM-Vidyalaxmi:", pmvl_run())
    if a.cmd in ("nmc", "all"):
        from cid.adapters.nmc import run as nmc_run
        print("NMC:", nmc_run())
    if a.cmd in ("mhtcet", "all"):
        from cid.adapters.mhtcet import run as cet_run
        print("MHT-CET:", cet_run(limit_docs=a.limit))
    if a.cmd in ("josaa", "all"):
        from cid.adapters.josaa import run as josaa_run
        print("JoSAA:", josaa_run(years=[str(y) for y in a.years] if a.years else ("2025", "2024", "2023")))
    if a.cmd in ("nba", "all"):
        from cid.adapters.nba import run as nba_run
        print("NBA:", nba_run())
    if a.cmd in ("aishe-mirror", "all"):
        from cid.adapters.aishe_mirror import run as mirror_run
        print("AISHE mirror:", mirror_run())
    if a.cmd in ("ugc", "all"):
        from cid.adapters.ugc import run as ugc_run
        print("UGC:", ugc_run())
    if a.cmd in ("naac", "all"):
        from cid.adapters.naac import run as naac_run
        print("NAAC:", naac_run())
    if a.cmd in ("aicte-mirror", "all"):
        from cid.adapters.aicte_mirror import run as aicte_run
        print("AICTE mirror:", aicte_run())
    if a.cmd == "aishe":
        from cid.adapters.aishe import run as aishe_run
        print("AISHE:", aishe_run(a.file, a.kind))
    if a.cmd in ("relink", "all"):
        from cid.merge import relink
        print("Relink:", relink())
    if a.cmd in ("derive", "relink", "all"):
        from cid.derive import infer_state
        print("Derive state:", infer_state())
    if a.cmd in ("resolve", "all"):
        from cid.serve import build
        print(build())


if __name__ == "__main__":
    sys.exit(main())
