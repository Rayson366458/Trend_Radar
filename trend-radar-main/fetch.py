"""Polite image downloader with block detection and fallback.

Fallback ladder for each image:
  1. full-size image from the original site
  2. if blocked (Cloudflare challenge, 403/429/503, HTML instead of image):
     log the site as blocked and use the search engine's thumbnail instead.
It never retries a blocked site aggressively and never tries to solve challenges.
"""
import hashlib
import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image

from config import (CDN_DELAY_S, CDN_HINTS, MAX_IMAGE_SIDE, PER_DOMAIN_DELAY_S,
                    THUMBNAIL_ONLY_DOMAINS, USER_AGENT)

BLOCK_MARKERS = ("just a moment", "cf-chl", "challenge-platform", "attention required",
                 "captcha", "access denied", "verify you are human", "perimeterx")


class DomainLimiter:
    def __init__(self, delay: float):
        self.delay, self.last, self.lock = delay, {}, threading.Lock()
        self.blocked: set[str] = set()

    def wait(self, domain: str):
        delay = CDN_DELAY_S if any(h in domain for h in CDN_HINTS) else self.delay
        while True:
            with self.lock:
                now = time.monotonic()
                t = self.last.get(domain, 0)
                if now - t >= delay:
                    self.last[domain] = now
                    return
                sleep = delay - (now - t)
            time.sleep(sleep)


def _domain(url: str) -> str:
    return urlparse(url).netloc.lower().replace("www.", "")


def _looks_blocked(resp: requests.Response) -> str | None:
    if resp.status_code in (401, 403, 429, 503):
        head = resp.text[:3000].lower() if "text" in resp.headers.get("content-type", "") else ""
        if any(m in head for m in BLOCK_MARKERS) or resp.headers.get("cf-mitigated"):
            return f"bot protection (HTTP {resp.status_code})"
        return f"HTTP {resp.status_code}"
    ctype = resp.headers.get("content-type", "")
    if "text/html" in ctype:
        head = resp.text[:3000].lower()
        if any(m in head for m in BLOCK_MARKERS):
            return "bot protection page"
        return "got a web page, not an image"
    return None


REFERERS = {"huaban.com": "https://huaban.com/", "pinimg.com": "https://www.pinterest.com/",
            "gtn9.com": "https://www.gtn9.com/"}


def _get_bytes(url: str, session: requests.Session, limiter: DomainLimiter):
    """Returns (bytes or None, problem or None)."""
    if url.startswith("file://"):            # used by the offline self-test
        p = Path(url[7:])
        return (p.read_bytes(), None) if p.exists() else (None, "missing file")
    dom = _domain(url)
    if dom in limiter.blocked:
        return None, "site already blocked this run"
    limiter.wait(dom)
    try:
        headers = {"User-Agent": USER_AGENT, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}
        ref = next((v for k, v in REFERERS.items() if dom.endswith(k)), None)
        if ref:                              # image hosts that only serve pictures to their own pages
            headers["Referer"] = ref
        r = session.get(url, timeout=25, headers=headers)
    except requests.RequestException as ex:
        return None, f"network: {ex.__class__.__name__}"
    problem = _looks_blocked(r)
    if problem:
        if "bot protection" in problem or r.status_code in (403, 429):
            limiter.blocked.add(dom)
        return None, problem
    return r.content, None


def _save(data: bytes, out_dir: Path) -> tuple[str, int, int] | None:
    try:
        im = Image.open(io.BytesIO(data))
        im = im.convert("RGB")
    except Exception:
        return None
    if min(im.size) < 120:            # icons, tracking pixels
        return None
    im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    h = hashlib.sha1(data).hexdigest()[:16]
    path = out_dir / f"{h}.jpg"
    if not path.exists():
        im.save(path, "JPEG", quality=88)
    return str(path), im.width, im.height


def download_all(candidates, out_dir: Path, workers: int = 8, progress=None):
    """Returns (rows, blocked_log). rows: dicts with candidate fields + local path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    limiter = DomainLimiter(PER_DOMAIN_DELAY_S)
    session = requests.Session()
    blocked_log, rows, seen = [], [], set()
    uniq = []
    for c in candidates:
        if c.image_url not in seen:
            seen.add(c.image_url)
            uniq.append(c)

    def work(c):
        dom = _domain(c.image_url)
        if c.thumb_url and any(dom == d or dom.endswith("." + d) for d in THUMBNAIL_ONLY_DOMAINS):
            data, problem = _get_bytes(c.thumb_url, session, limiter)   # known login wall
            used = "thumbnail"
            if data is None:
                return None
            saved = _save(data, out_dir)
            if not saved:
                return None
            path, w, h = saved
            return {**{k: v for k, v in c.__dict__.items() if k != "extra"},
                    "site": c.extra.get("site") or _domain(c.page_url or c.image_url),
                "scope": c.extra.get("scope", "feed" if c.source.startswith("rss") else ""),
                    "path": path, "width": w, "height": h, "image_used": used}
        data, problem = _get_bytes(c.image_url, session, limiter)
        used = "original"
        if data is None and c.thumb_url:
            blocked_log.append({"site": _domain(c.image_url), "url": c.image_url,
                                "reason": problem, "action": "used search thumbnail"})
            data, problem2 = _get_bytes(c.thumb_url, session, limiter)
            used = "thumbnail"
            if data is None:
                problem = problem2
        elif data is None:
            blocked_log.append({"site": _domain(c.image_url), "url": c.image_url,
                                "reason": problem, "action": "skipped"})
        if data is None:
            return None
        saved = _save(data, out_dir)
        if not saved:
            return None
        path, w, h = saved
        return {**{k: v for k, v in c.__dict__.items() if k != "extra"},
                "site": c.extra.get("site") or _domain(c.page_url or c.image_url),
                "scope": c.extra.get("scope", "feed" if c.source.startswith("rss") else ""),
                "path": path, "width": w, "height": h, "image_used": used}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, c) for c in uniq]
        for i, f in enumerate(as_completed(futs), 1):
            res = f.result()
            if res:
                rows.append(res)
            if progress:
                progress(i, len(futs))
    return rows, blocked_log
