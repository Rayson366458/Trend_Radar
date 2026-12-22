"""Free image and news search: Bing, through the open-source `ddgs` library (MIT).
No key, no quota. Tested from GitHub's cloud servers (25 Nov 2026): Bing images and
Bing News answer; DuckDuckGo refused. On the same phrasing, Bing found about as many
on-target, recent pictures as Google via SerpApi, so it does the searching and SerpApi
is an optional top-up.

Bing has no official free API; ddgs reads its public results page, so it can stop
working. The pipeline then reports it and SerpApi (if allowed) still works.
"""
import threading
import time

from .base import Candidate, SourceError

PERIODS = {"w": "week", "m": "month", "y": "year", None: None}
MIN_GAP_S = 2.0          # space searches out: bursts made Bing return the same fallback set
_lock, _last = threading.Lock(), [0.0]


def _pace():
    with _lock:
        wait = _last[0] + MIN_GAP_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()


def _call(kind: str, query: str, **kw) -> list[dict]:
    """ddgs raises an error when Bing simply has no results - that is an empty answer, not a failure."""
    _pace()
    try:
        from ddgs import DDGS
        return getattr(DDGS(), kind)(query, region="sg-en", safesearch="moderate", backend="bing", **kw)
    except Exception as e:
        if "no results" in str(e).lower():
            return []
        label = "image search" if kind == "images" else "News search"
        raise SourceError(f"Free Bing {label} failed ({type(e).__name__}): {str(e)[:160]}")


def images(query: str, period: str | None = "m", max_results: int = 30) -> list[Candidate]:
    res = _call("images", query, timelimit=PERIODS.get(period), max_results=max_results)
    return [Candidate(source="bing", query=query, image_url=r["image"], thumb_url=r.get("thumbnail", ""),
                      page_url=r.get("url", ""), title=r.get("title", "") or "",
                      extra={"site": r.get("source", "") or ""})
            for r in res if r.get("image")]


def news(query: str, period: str | None = "m", max_results: int = 20) -> list[Candidate]:
    """Dated news articles; the pipeline fetches each article's own lead picture."""
    res = _call("news", query, timelimit=period if period in ("d", "w", "m") else None,  # news wants d/w/m
                max_results=max_results)
    return [Candidate(source="news", query=query, image_url=r.get("image") or "", thumb_url=r.get("image") or "",
                      page_url=r.get("url", ""), title=r.get("title", "") or "", published=r.get("date"),
                      extra={"site": r.get("source", "") or "", "scope": "news", "want_lead_image": True})
            for r in res if r.get("url")]
