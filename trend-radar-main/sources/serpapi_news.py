"""Google News via SerpApi - dated articles about new launches (limited editions,
holiday collections, packaging redesigns). Each article has a publish date, so
these are the most reliably *current* results. 1 search per query.

The article's lead image (og:image) is fetched by the pipeline; the Google News
thumbnail is kept as the fallback.
"""
import requests

from .base import Candidate, SourceError

ENDPOINT = "https://serpapi.com/search.json"


def _items(results):
    for it in results:
        if it.get("highlight"):
            yield it["highlight"]
        for st in it.get("stories") or []:
            yield st
        if it.get("link"):
            yield it


def search(query: str, api_key: str, gl: str = "sg", hl: str = "en", days: int = 60,
           limit: int = 25) -> list[Candidate]:
    if not api_key:
        raise SourceError("SerpApi key missing - add SERPAPI_KEY to Secrets.")
    q = f"{query} when:{days}d" if days else query       # Google News recency operator
    r = requests.get(ENDPOINT, timeout=40, params={"engine": "google_news", "q": q, "api_key": api_key,
                                                   "gl": gl, "hl": hl})
    if r.status_code == 401:
        raise SourceError("SerpApi rejected the key (401).")
    if r.status_code == 429:
        raise SourceError("SerpApi monthly quota or rate limit reached (429).")
    r.raise_for_status()
    data = r.json()
    if "error" in data:
        if "hasn't returned any results" in data["error"]:
            return []
        raise SourceError(f"SerpApi (news): {data['error']}")
    out, seen = [], set()
    for it in _items(data.get("news_results", [])):
        link = it.get("link")
        if not link or link in seen:
            continue
        seen.add(link)
        thumb = it.get("thumbnail") or it.get("thumbnail_small") or ""
        src = it.get("source") or {}
        out.append(Candidate(
            source="news", query=query, image_url=thumb, thumb_url=thumb, page_url=link,
            title=it.get("title", ""), published=it.get("date"),
            extra={"site": src.get("name", "") if isinstance(src, dict) else str(src),
                   "scope": "news", "want_lead_image": True},
        ))
    return out[:limit]      # Google's own ranking; each article costs a page visit + image analysis
