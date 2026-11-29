#!/usr/bin/env python3
"""Pre-fetch NIRF data-submission PDFs into the raw store (newest first). Extraction replays later.

Usage: python scripts/prefetch_nirf_pdfs.py logs/nirf_pdf_urls.txt
Skips URLs already stored, so it can be stopped and resumed.
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cid import db  # noqa: E402
from cid.fetch import Fetcher, FetchError  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
urls = [u for u in Path(sys.argv[1]).read_text().split() if u]
with db.tx() as c:
    have = {r[0] for r in c.execute("SELECT url FROM document WHERE url LIKE '%%nirfpdfcdn%%'")}
todo = [u for u in urls if u not in have]
logging.info("%d urls, %d already stored, %d to fetch", len(urls), len(have), len(todo))
f = Fetcher(min_delay=1.0)
ok = err = 0
for i, u in enumerate(todo, 1):
    try:
        f.get(u, "nirf_data", use_cache=False)
        ok += 1
    except FetchError as e:
        err += 1
        logging.warning("%s", e)
    if i % 100 == 0:
        logging.info("%d/%d fetched ok=%d err=%d", i, len(todo), ok, err)
logging.info("done ok=%d err=%d", ok, err)
