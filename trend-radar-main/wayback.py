"""When did the Internet Archive (Wayback Machine) first see this page or image?

Free, no key: the public CDX API returns captures oldest-first, so limit=1 gives the
first capture. A page first archived years ago is a sign of a recycled design; a page
the archive has never seen is usually new. Every date is a lower bound ("online since
at least ...").

Polite by design: one request at a time per ~0.6 s, a total time budget per run, and
it stops for the rest of the run if the archive says it's busy (HTTP 429/503).
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests

import config

CDX = "https://web.archive.org/cdx/search/cdx"
MIN_INTERVAL_S = 1.2       # the archive started refusing at ~1.7 requests/s in CI


class Wayback:
    def __init__(self, budget_s: float = 45):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = config.USER_AGENT
        self.cache: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.last = 0.0
        self.busy = False
        self.deadline = time.monotonic() + budget_s

    def _wait(self):
        with self.lock:
            now = time.monotonic()
            sleep = self.last + MIN_INTERVAL_S - now
            self.last = max(now, self.last + MIN_INTERVAL_S)
        if sleep > 0:
            time.sleep(sleep)

    def first_capture(self, url: str) -> dict:
        """{'status': 'found'|'never archived'|'skipped: ...'|'error: ...', 'date': date|None}"""
        if not url or not url.startswith("http"):
            return {"status": "skipped: no url", "date": None}
        if url in self.cache:
            return self.cache[url]
        if self.busy:
            return {"status": "skipped: archive busy", "date": None}
        if time.monotonic() > self.deadline:
            return {"status": "skipped: time budget used", "date": None}
        self._wait()
        try:
            r = self.s.get(CDX, timeout=12, params={"url": url, "output": "json", "fl": "timestamp",
                                                     "limit": 1, "filter": "statuscode:200"})
            if r.status_code in (429, 503):
                wait = r.headers.get("Retry-After", "")
                if wait.isdigit() and int(wait) <= 10 and not getattr(self, "_retried", False):
                    self._retried = True             # honour one short Retry-After, then give up
                    time.sleep(int(wait))
                    return self.first_capture(url)
                self.busy = True
                res = {"status": f"error: archive busy ({r.status_code})", "date": None}
            elif r.status_code != 200:
                res = {"status": f"error: HTTP {r.status_code}", "date": None}
            else:
                rows = r.json() if r.text.strip() else []
                if len(rows) >= 2:                        # first row is the header
                    ts = rows[1][0]
                    res = {"status": "found", "date": date(int(ts[:4]), int(ts[4:6]), int(ts[6:8]))}
                else:
                    res = {"status": "never archived", "date": None}
        except (requests.RequestException, ValueError) as ex:
            res = {"status": f"error: {ex.__class__.__name__}", "date": None}
        self.cache[url] = res
        return res

    def first_captures(self, urls, workers: int = 1, progress=None) -> dict[str, dict]:
        urls = list(dict.fromkeys(u for u in urls if u))
        out, done = {}, 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for u, res in zip(urls, ex.map(self.first_capture, urls)):
                out[u] = res
                done += 1
                if progress:
                    progress(done, len(urls))
        return out
