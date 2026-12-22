"""Freshness check: is this design actually recent?

Google Images doesn't know when a design was published (its "past year" filter
is about when Google last saw the page), so for every result we:

  1. Read the real publish date from the source page (one polite visit):
     article:published_time / datePublished (JSON-LD) / <time datetime> /
     Behance "published_on" / etc.
  2. Apply text rules to the title and link: mentions only of earlier years
     ("Christmas 2023 packaging"), or the wrong zodiac animal for Lunar New Year.

Each image gets   fresh | unknown | old   plus the date we found and why.
"""
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests

import config
import wayback
from fetch import DomainLimiter, _domain

YEAR_RE = re.compile(r"(?<!\d)(20[12]\d)(?!\d)")
ZODIAC_ANIMALS = ["rat", "ox", "tiger", "rabbit", "dragon", "snake", "horse", "goat", "sheep",
                  "monkey", "rooster", "dog", "pig"]

# meta tags / JSON keys that hold a publish date, most reliable first
META_KEYS = ["article:published_time", "og:published_time", "datepublished", "publishdate",
             "pubdate", "date", "dc.date", "dc.date.issued", "sailthru.date", "parsely-pub-date",
             "article.published", "publish-date"]
# (modified/updated dates are deliberately ignored: an old project edited last week is not new)
JSON_KEYS = ["datePublished", "uploadDate", "dateCreated", "published_on", "publishedOn",
             "publishedAt", "published_at", "created_on", "createdOn"]
US_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(20[12]\d)")
DATE_RE = re.compile(r"(20[12]\d)[-/](\d{1,2})[-/](\d{1,2})")


def _to_date(v) -> date | None:
    if v is None:
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        n = int(v)
        if n > 10**11:            # milliseconds
            n //= 1000
        if 10**9 < n < 4 * 10**9:
            return datetime.fromtimestamp(n, tz=timezone.utc).date()
        return None
    m = DATE_RE.search(str(v))
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = US_DATE_RE.search(str(v))          # Google News: "11/20/2026, 08:00 AM, +0000 UTC"
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(str(v).strip()[:20], fmt).date()
        except ValueError:
            pass
    return None


def extract_meta(html: str, base_url: str = "") -> dict:
    """Publish date, its source, and the page's lead image (og:image)."""
    out = {"date": None, "how": None, "og_image": None}
    low = html[:400_000]
    # <meta property|name|itemprop="..." content="...">
    metas = {}
    for m in re.finditer(r"<meta\s[^>]*>", low, re.I):
        tag = m.group(0)
        k = re.search(r'(?:property|name|itemprop)\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        v = re.search(r'content\s*=\s*["\']([^"\']*)["\']', tag, re.I)
        if k and v:
            metas.setdefault(k.group(1).lower(), v.group(1))
    if metas.get("og:image"):
        out["og_image"] = urljoin(base_url, metas["og:image"])
    for k in META_KEYS:
        d = _to_date(metas.get(k))
        if d:
            out.update(date=d, how=f"meta {k}")
            return out
    # JSON-LD and inline JSON
    for k in JSON_KEYS:
        m = re.search(r'"%s"\s*:\s*"?([^",}]+)' % k, low)
        d = _to_date(m.group(1)) if m else None
        if d:
            out.update(date=d, how=f"json {k}")
            return out
    m = re.search(r'<time[^>]+datetime\s*=\s*["\']([^"\']+)["\']', low, re.I)
    d = _to_date(m.group(1)) if m else None
    if d:
        out.update(date=d, how="<time> tag")
        return out
    # date in the URL path, e.g. /2026/11/14/
    m = re.search(r"/(20[12]\d)/(\d{2})/(\d{2})/", base_url)
    if m:
        out.update(date=date(int(m.group(1)), int(m.group(2)), int(m.group(3))), how="url")
    return out


class PageReader:
    """Fetches pages politely (robots.txt respected, >= 1 s per site) and caches results."""

    def __init__(self):
        self.limiter = DomainLimiter(config.PER_DOMAIN_DELAY_S)
        self.session = requests.Session()
        self.robots: dict[str, robotparser.RobotFileParser | None] = {}
        self.cache: dict[str, dict] = {}
        self.lock = threading.Lock()

    def _allowed(self, url: str) -> bool:
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        with self.lock:
            if root not in self.robots:
                rp = robotparser.RobotFileParser()
                try:
                    r = self.session.get(root + "/robots.txt", timeout=10,
                                         headers={"User-Agent": config.USER_AGENT})
                    rp.parse(r.text.splitlines() if r.status_code == 200 else [])
                    self.robots[root] = rp
                except requests.RequestException:
                    self.robots[root] = None
            rp = self.robots[root]
        return True if rp is None else rp.can_fetch("TrendRadar", url)

    def read(self, url: str) -> dict:
        if not url or not url.startswith("http"):
            return {"status": "no page"}
        if url in self.cache:
            return self.cache[url]
        dom = _domain(url)
        if any(dom == d or dom.endswith("." + d) for d in config.THUMBNAIL_ONLY_DOMAINS):
            res = {"status": "login wall"}
        elif dom in self.limiter.blocked:
            res = {"status": "site blocked"}
        elif not self._allowed(url):
            res = {"status": "robots.txt disallows"}
        else:
            self.limiter.wait(dom)
            try:
                r = self.session.get(url, timeout=15, headers={"User-Agent": config.USER_AGENT})
                if r.status_code in (403, 429, 503):
                    self.limiter.blocked.add(dom)
                    res = {"status": f"HTTP {r.status_code}"}
                elif r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
                    res = {"status": f"HTTP {r.status_code}"}
                else:
                    res = {"status": "ok", **extract_meta(r.text, r.url)}
            except requests.RequestException as ex:
                res = {"status": f"network: {ex.__class__.__name__}"}
        self.cache[url] = res
        return res

    def read_many(self, urls, workers: int = 8, progress=None) -> dict[str, dict]:
        urls = list(dict.fromkeys(u for u in urls if u))
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for u, res in zip(urls, ex.map(self.read, urls)):
                done += 1
                if progress:
                    progress(done, len(urls))
        return {u: self.cache.get(u, {"status": "?"}) for u in urls}


def text_verdict(text: str, topic: str) -> tuple[str | None, str]:
    """('old', why) if the title/link only mentions earlier years or the wrong zodiac."""
    t = text.lower()
    want = config.topic_year(topic)
    festival = config._best_key(topic.lower(), config.FESTIVAL_MONTH) is not None
    years = [int(y) for y in YEAR_RE.findall(t)]
    # festivals: last year's edition is already old; other topics: allow last year too
    oldest_ok = want if festival else want - 1
    if years and max(years) < oldest_ok:
        return "old", f"mentions {max(years)}"
    if any(k in topic.lower() for k in ("lunar new year", "chinese new year", "cny")):
        animal = config.ZODIAC.get(want)
        for a in ZODIAC_ANIMALS:
            if a != animal and not (animal == "goat" and a == "sheep") and \
                    re.search(rf"year of (?:the )?{a}\b", t):
                return "old", f"year of the {a} (expected {animal})"
    if years and max(years) >= want:
        return "fresh", f"mentions {max(years)}"
    return None, ""


def _decide(verdict: str | None, d: date | None, source: str, window_days: int, today: date) -> str:
    """fresh / unknown / old from the text verdict and the best date we have."""
    if verdict == "old":
        return "old"
    if not d:
        return "unknown"
    age = (today - d).days
    if source == "wayback":
        # The archive's first capture of a URL. A shop/brand page reused every season can be
        # archived for years, so if the title names the right year we trust the title.
        if verdict == "fresh":
            return "fresh"
        return "fresh" if age <= window_days else "old"
    # a launch that names the coming festival's year (e.g. "Year of the Goat 2027") is
    # current even if it was announced early, as long as it's within a year
    return "fresh" if age <= window_days or (verdict == "fresh" and age <= 365) else "old"


def assess(rows: list[dict], topic: str, window_days: int, reader: PageReader | None = None,
           progress=None, use_wayback: bool = True, wayback_budget_s: float = 60) -> list[dict]:
    """Adds freshness, fresh_date, date_source, fresh_why, wayback to each row."""
    reader = reader or PageReader()
    need = [r.get("page_url") for r in rows if not r.get("published")]
    pages = reader.read_many(need, progress=progress) if need else {}
    today = date.today()
    pending = []
    for r in rows:
        verdict, vwhy = text_verdict(f"{r.get('title', '')} {r.get('page_url', '')}", topic)
        d = _to_date(r.get("published")) if r.get("published") else None
        source, how = ("feed", "feed/news date") if d else ("none", None)
        if not d:
            meta = pages.get(r.get("page_url"), {})
            d, how = meta.get("date"), meta.get("how")
            source = "page" if d else "none"
            if not d:
                how = meta.get("status", "no page")
        if d and d > today:           # bogus future dates
            d, source = None, "none"
        r["_verdict"], r["_vwhy"], r["_how"] = verdict, vwhy, how
        r["fresh_date"], r["date_source"], r["wayback"] = (d.isoformat() if d else None), source, None
        if source == "none" and verdict != "old":
            pending.append(r)
    # Wayback Machine: when was this page (or image) first archived?
    if use_wayback and pending:
        wb = wayback.Wayback(budget_s=wayback_budget_s)
        urls = [r.get("page_url") or r.get("image_url") for r in pending]
        found = wb.first_captures(urls, progress=(lambda i, n: progress(i, n)) if progress else None)
        for r, u in zip(pending, urls):
            res = found.get(u, {"status": "skipped", "date": None})
            r["wayback"] = res["status"] + (f" {res['date'].isoformat()}" if res.get("date") else "")
            if res.get("date"):
                r["fresh_date"], r["date_source"] = res["date"].isoformat(), "wayback"
                r["_how"] = "first archived by the Wayback Machine"
            elif res["status"] == "never archived":
                r["_how"] = f"{r['_how']}; never archived by the Wayback Machine (usually means new)"
    for r in rows:
        d = _to_date(r["fresh_date"]) if r.get("fresh_date") else None
        verdict, vwhy, how = r.pop("_verdict"), r.pop("_vwhy"), r.pop("_how")
        fresh = _decide(verdict, d, r["date_source"], window_days, today)
        if verdict == "old":
            why = vwhy
        elif d:
            when = "online since" if r["date_source"] == "wayback" else "published"
            why = f"{when} {d.isoformat()} ({(today - d).days} days ago, {how})" + (f"; {vwhy}" if verdict else "")
        elif verdict == "fresh":
            why = f"no date found; {vwhy}"
        else:
            why = f"no date found ({how})"
        r["freshness"], r["fresh_why"] = fresh, why
    return rows


def recheck(df, topic: str, window_days: int):
    """Re-apply the window to saved results (dates already known) without new lookups."""
    today = date.today()
    n = len(df)
    titles = df["title"].fillna("").astype(str) if "title" in df else [""] * n
    pages = df["page_url"].fillna("").astype(str) if "page_url" in df else [""] * n
    dates = df["fresh_date"] if "fresh_date" in df else [None] * n
    sources = df["date_source"] if "date_source" in df else ["page"] * n
    out = []
    for title, page, fd, src in zip(titles, pages, dates, sources):
        verdict, _ = text_verdict(f"{title} {page}", topic)
        d = _to_date(fd) if isinstance(fd, str) else None
        out.append(_decide(verdict, d, src if isinstance(src, str) else "page", window_days, today))
    return out


if __name__ == "__main__":   # quick manual check: python freshness.py URL
    import sys
    print(json.dumps(PageReader().read(sys.argv[1]), default=str, indent=2))
