"""Design & packaging magazine RSS feeds. No API key. Keeps only recent articles that
mention the topic, and takes the article's lead image(s)."""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import feedparser
import requests

from config import USER_AGENT
from .base import Candidate

IMG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.I)


def _entry_images(e) -> list[str]:
    urls = []
    for m in e.get("media_content", []) or []:
        if m.get("url") and (m.get("medium") in (None, "image") or "image" in m.get("type", "")):
            urls.append(m["url"])
    for m in e.get("media_thumbnail", []) or []:
        if m.get("url"):
            urls.append(m["url"])
    for enc in e.get("enclosures", []) or []:
        if "image" in enc.get("type", "") and enc.get("href"):
            urls.append(enc["href"])
    html = " ".join([e.get("summary", "")] + [c.get("value", "") for c in e.get("content", []) or []])
    urls += IMG_RE.findall(html)
    clean = [u for u in dict.fromkeys(urls) if u.startswith("http") and not u.endswith(".gif")]
    return clean


def _published(e):
    t = e.get("published_parsed") or e.get("updated_parsed")
    return datetime(*t[:6], tzinfo=timezone.utc) if t else None


def fetch(feed_urls: list[str], keywords: list[str], days: int = 45,
          max_images_per_article: int = 3, log=print,
          require_any: list[str] | None = None, label: str = "RSS",
          lead_if_none: bool = False) -> tuple[list[Candidate], list[dict]]:
    """Returns (candidates, problems). An article must mention one of `keywords` and, if
    given, also one of `require_any` (e.g. the object: 'bottle')."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    kw = [k.lower() for k in keywords]
    req = [r.lower() for r in (require_any or [])]
    out, problems = [], []
    for url in feed_urls:
        site = urlparse(url).netloc.replace("www.", "")
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=25)
            if r.status_code != 200 or "Just a moment" in r.text[:2000]:
                problems.append({"site": site, "url": url, "reason": f"feed HTTP {r.status_code}"})
                continue
            feed = feedparser.parse(r.content)
        except Exception as ex:  # network errors etc.
            problems.append({"site": site, "url": url, "reason": f"feed error: {ex.__class__.__name__}"})
            continue
        hits = 0
        for e in feed.entries:
            pub = _published(e)
            if pub and pub < cutoff:
                continue
            text = f"{e.get('title', '')} {e.get('summary', '')}".lower()
            if not any(k in text for k in kw):
                continue
            if req and not any(r in text for r in req):
                continue
            imgs = _entry_images(e)[:max_images_per_article]
            if not imgs and lead_if_none and e.get("link"):
                out.append(Candidate(source=f"rss:{site}", query=url, image_url="", page_url=e["link"],
                                     title=e.get("title", ""), published=pub.date().isoformat() if pub else None,
                                     extra={"want_lead_image": True, "scope": "design site"}))
                hits += 1
            for img in imgs:
                out.append(Candidate(
                    source=f"rss:{site}", query=url, image_url=img,
                    page_url=e.get("link", ""), title=e.get("title", ""),
                    published=pub.date().isoformat() if pub else None,
                    extra={"scope": "design site"} if label != "RSS" else {},
                ))
                hits += 1
        log(f"{label} {site}: {len(feed.entries)} articles, {hits} matching images")
    return out, problems
