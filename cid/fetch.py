"""Polite, conditional, content-addressed fetcher.

- One request at a time per host with a minimum delay (default 1.5 s).
- robots.txt respected (a missing/forbidden robots.txt is treated as allow-all, per RFC 9309).
- Conditional GET (If-None-Match / If-Modified-Since) from the last stored document.
- Every response body stored immutably under data/raw/<sha[:2]>/<sha256>.
- Text-hash change detection: same normalised text -> outcome 'unchanged'.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import urllib.robotparser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests

from . import db

UA = "Mozilla/5.0 (compatible; IndiaCollegeIntelBot/0.1; +https://github.com/india-college-intel)"
RAW = db.ROOT / "data" / "raw"


@dataclass
class Doc:
    id: int
    url: str
    body: bytes
    path: Path
    outcome: str  # new | changed | unchanged | not_modified
    mime: str | None


class FetchError(Exception):
    pass


class Fetcher:
    def __init__(self, min_delay: float = 1.5, timeout: float = 60, retries: int = 4):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "text/html,application/pdf,application/xhtml+xml,*/*;q=0.8",
                               "Accept-Language": "en-IN,en;q=0.9"})
        self.min_delay = min_delay
        self.timeout = timeout
        self.retries = retries
        self._last: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._glock = threading.Lock()

    # ---- politeness -------------------------------------------------------
    def _host_lock(self, host):
        with self._glock:
            return self._locks.setdefault(host, threading.Lock())

    def _allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.s.get(base + "/robots.txt", timeout=20)
                if r.status_code == 200 and "text/plain" in r.headers.get("content-type", ""):
                    rp.parse(r.text.splitlines())
                    self._robots[base] = rp
                else:
                    self._robots[base] = None
            except requests.RequestException:
                self._robots[base] = None
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(UA, url)

    # ---- main -------------------------------------------------------------
    def get(self, url: str, source_code: str, *, conditional: bool = True, use_cache: bool | None = None) -> Doc:
        """Fetch url. use_cache=True returns the latest stored copy without hitting the network.

        CID_REPLAY=1 makes every fetch replay from the raw store (re-run improved extractors over history)."""
        if use_cache is None:
            use_cache = os.environ.get("CID_REPLAY") == "1"
        with db.tx() as c:
            prev = c.execute(
                """SELECT id, etag, last_modified, storage_key, text_sha256, mime FROM document
                   WHERE url=%s ORDER BY fetched_at DESC LIMIT 1""", (url,)).fetchone()
        if use_cache and prev:
            path = RAW / prev[3]
            return Doc(prev[0], url, path.read_bytes(), path, "cached", prev[5])

        if not self._allowed(url):
            self._log(url, None, "robots_denied", None, None)
            raise FetchError(f"robots.txt disallows {url}")

        headers = {}
        if conditional and prev:
            if prev[1]:
                headers["If-None-Match"] = prev[1]
            if prev[2]:
                headers["If-Modified-Since"] = prev[2]

        host = urlparse(url).netloc
        err = None
        for attempt in range(self.retries):
            with self._host_lock(host):
                wait = self.min_delay - (time.monotonic() - self._last.get(host, 0))
                if wait > 0:
                    time.sleep(wait)
                try:
                    r = self.s.get(url, headers=headers, timeout=self.timeout)
                    err = None
                except requests.RequestException as e:
                    err = str(e)
                    r = None
                finally:
                    self._last[host] = time.monotonic()
            if r is not None and r.status_code in (429, 500, 502, 503, 504):
                err = f"HTTP {r.status_code}"
            elif r is not None:
                break
            time.sleep(min(60, 2 ** attempt * 3))
        if r is None or err:
            self._log(url, getattr(r, "status_code", None), "error", err, None)
            raise FetchError(f"{url}: {err}")

        if r.status_code == 304 and prev:
            self._log(url, 304, "not_modified", None, prev[0])
            path = RAW / prev[3]
            return Doc(prev[0], url, path.read_bytes(), path, "not_modified", prev[5])
        if r.status_code != 200:
            self._log(url, r.status_code, "error", f"HTTP {r.status_code}", None)
            raise FetchError(f"{url}: HTTP {r.status_code}")

        body = r.content
        mime = r.headers.get("content-type", "").split(";")[0].strip() or None
        sha = hashlib.sha256(body).hexdigest()
        tsha = text_hash(body, mime)
        key = f"{sha[:2]}/{sha}"
        path = RAW / key
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        outcome = "new" if not prev else ("unchanged" if prev[4] == tsha else "changed")
        with db.tx() as c:
            sid = db.source(c, source_code)[0]
            row = c.execute(
                """INSERT INTO document(source_id,url,final_url,content_sha256,text_sha256,mime,http_status,
                                        etag,last_modified,bytes,storage_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (url, content_sha256) DO UPDATE SET fetched_at=now(), etag=EXCLUDED.etag,
                       last_modified=EXCLUDED.last_modified
                   RETURNING id""",
                (sid, url, r.url, sha, tsha, mime, r.status_code, r.headers.get("etag"),
                 r.headers.get("last-modified"), len(body), key)).fetchone()
            c.execute("INSERT INTO fetch_log(url,status,outcome,document_id) VALUES (%s,%s,%s,%s)",
                      (url, r.status_code, outcome, row[0]))
        return Doc(row[0], url, body, path, outcome, mime)

    def _log(self, url, status, outcome, error, doc_id):
        with db.tx() as c:
            c.execute("INSERT INTO fetch_log(url,status,outcome,error,document_id) VALUES (%s,%s,%s,%s,%s)",
                      (url, status, outcome, error, doc_id))


def store_response(url_key: str, body: bytes, source_code: str, mime: str = "text/html", status: int = 200) -> int:
    """Register a response obtained outside Fetcher.get (e.g. an ASP.NET form POST) in the raw store.
    url_key should encode the request (e.g. '...aspx?year=2025&round=6') so the evidence is reproducible."""
    sha = hashlib.sha256(body).hexdigest()
    key = f"{sha[:2]}/{sha}"
    path = RAW / key
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    with db.tx() as c:
        sid = db.source(c, source_code)[0]
        row = c.execute(
            """INSERT INTO document(source_id,url,final_url,content_sha256,text_sha256,mime,http_status,bytes,storage_key)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (url, content_sha256) DO UPDATE SET fetched_at=now() RETURNING id""",
            (sid, url_key, url_key, sha, text_hash(body, mime), mime, status, len(body), key)).fetchone()
        c.execute("INSERT INTO fetch_log(url,status,outcome,document_id) VALUES (%s,%s,'new',%s)", (url_key, status, row[0]))
    return row[0]


_TAGS = re.compile(rb"<(script|style)[^>]*>.*?</\1>|<[^>]+>", re.S | re.I)


def text_hash(body: bytes, mime: str | None) -> str:
    """Hash of boilerplate-insensitive text so date widgets/nonce churn don't count as change."""
    if mime and "html" in mime:
        t = _TAGS.sub(b" ", body)
        t = re.sub(rb"nonce=\"[^\"]*\"|\d{1,2}:\d{2}(:\d{2})?|\s+", b" ", t)
        return hashlib.sha256(t.strip()).hexdigest()
    return hashlib.sha256(body).hexdigest()
