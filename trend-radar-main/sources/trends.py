"""Google Trends: searches that are *rising* for a topic, e.g. "christmas bottle" ->
"owala christmas", "stanley holiday 2026". What people suddenly look for is an early sign
of what is becoming popular.

Google Trends has no free open API (pytrends was archived in April 2025; the official API
is an invitation-only alpha), and its website blocks cloud servers. SerpApi's Google Trends
engine works; one lookup = 1 SerpApi search, so the pipeline keeps each answer for 7 days
(the same topic again within a week costs nothing)."""
import re

import requests

from .base import SourceError

ENDPOINT = "https://serpapi.com/search.json"


def rising(term: str, api_key: str, geo: str = "", months: int = 3) -> dict:
    """{"rising": [{"query", "growth"}], "top": [...]} for the last `months` months.
    growth: e.g. "+350%" or "Breakout" (more than +5000%)."""
    if not api_key:
        raise SourceError("Google Trends needs the SerpApi key")
    params = {"engine": "google_trends", "q": term, "data_type": "RELATED_QUERIES",
              "date": f"today {months}-m", "api_key": api_key}
    if geo:
        params["geo"] = geo
    try:
        r = requests.get(ENDPOINT, params=params, timeout=40)
        data = r.json()
    except Exception as e:
        raise SourceError(f"Google Trends (SerpApi) failed: {e}")
    if data.get("error"):
        if "hasn't returned any results" in data["error"].lower():
            return {"rising": [], "top": []}
        raise SourceError(f"Google Trends (SerpApi): {data['error']}")
    rq = data.get("related_queries", {}) or {}

    def rows(key):
        return [{"query": x.get("query", ""), "growth": x.get("value", ""),
                 "value": x.get("extracted_value", 0)} for x in rq.get(key, []) or [] if x.get("query")]
    return {"rising": rows("rising"), "top": rows("top")}


def search_ideas(trend: dict, topic: str, objects: list[str], year: int, limit: int = 3) -> list[dict]:
    """Rising searches worth turning into image searches (design-ish, mention the topic or
    object, not 'diy', 'recipe', ...)."""
    from .suggest import SKIP
    t_words = [w for w in re.findall(r"[a-z0-9']+", topic.lower()) if len(w) > 2]
    objs = [o.lower() for o in objects]
    out = []
    for x in trend.get("rising", []):
        q = " ".join(x["query"].lower().split())
        if SKIP.search(q):
            continue
        if objs and not any(o in q for o in objs):          # "christmas jellycat" isn't a bottle
            continue
        if not objs and not any(w in q for w in t_words):
            continue
        if any(int(y) < year for y in re.findall(r"\b(20\d\d)\b", q)):
            continue
        out.append({"text": q, "growth": x["growth"]})
        if len(out) >= limit:
            break
    return out
