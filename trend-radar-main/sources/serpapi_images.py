"""Google Images via SerpApi (https://serpapi.com). Free plan: 250 searches/month.

Each query page = 1 search. The app shows how many a run will use.
This is also the 'Tier 1' route to images on sites that block scrapers:
Google has already indexed them, and SerpApi returns a Google-hosted thumbnail.
"""
import requests

from .base import Candidate, SourceError

ENDPOINT = "https://serpapi.com/search.json"
PERIODS = {"Past week": "w", "Past month": "m", "Past year": "y", "Any time": None}


def search(query: str, api_key: str, period: str | None = "m", gl: str = "sg",
           hl: str = "en", pages: int = 1, negative_terms: str = "") -> list[Candidate]:
    if not api_key:
        raise SourceError("SerpApi key missing - add SERPAPI_KEY to .env or the sidebar.")
    out = []
    q = f"{query} {negative_terms}".strip()
    for page in range(pages):
        params = {"engine": "google_images", "q": q, "api_key": api_key,
                  "gl": gl, "hl": hl, "ijn": page}
        if period:
            params["tbs"] = f"qdr:{period}"   # Google's own recency filter
        r = requests.get(ENDPOINT, params=params, timeout=40)
        if r.status_code == 401:
            raise SourceError("SerpApi rejected the key (401). Check SERPAPI_KEY.")
        if r.status_code == 429:
            raise SourceError("SerpApi monthly quota or rate limit reached (429).")
        r.raise_for_status()
        data = r.json()
        if "error" in data:
            if "hasn't returned any results" in data["error"]:
                break
            raise SourceError(f"SerpApi: {data['error']}")
        for it in data.get("images_results", []):
            img = it.get("original") or it.get("thumbnail")
            if not img:
                continue
            out.append(Candidate(
                source="google_images", query=query, image_url=img,
                thumb_url=it.get("thumbnail", ""), page_url=it.get("link", ""),
                title=it.get("title", ""),
                extra={"site": it.get("source", "")},
            ))
    return out


def account_info(api_key: str) -> dict:
    """Free call (doesn't use a search) - shows searches left this month."""
    r = requests.get("https://serpapi.com/account.json", params={"api_key": api_key}, timeout=20)
    r.raise_for_status()
    return r.json()
