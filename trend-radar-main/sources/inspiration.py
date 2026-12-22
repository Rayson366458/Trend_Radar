"""Inspiration sources suggested by the curator - design boards and shops rather than
news. All free except the Pinterest search through SerpApi.

- Huaban (花瓣, China's design-board site): its website's own search data, a few
  searches per run, Chinese keywords. Each pin has the date it was pinned.
- Pinterest: (a) the RSS feeds of public boards/accounts she chooses (free);
  (b) Pinterest search through SerpApi (1 search, kept a week - see pipeline).
- Shopify shops (Curious Display, momoparty): their public product lists, with the
  date each product was added.
- Sites that block robots (Alibaba, Etsy, GTN9, Pinterest search pages) are reached
  through image search limited to that site - see pipeline.collect_sites.
"""
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote

import feedparser
import requests

from .base import Candidate, SourceError

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36", "Accept-Language": "en-SG,en;q=0.9,zh;q=0.8"}

# English -> Chinese for Huaban / GTN9 searches (longest phrases first). Edit freely.
ZH = {
    "bath gift set": "沐浴礼盒", "bathing gift set": "沐浴礼盒", "body wash": "沐浴露", "bath": "沐浴",
    "gen z": "Z世代", "personal care": "个护", "beauty trend": "美妆", "beauty": "美妆", "skincare": "护肤",
    "skin care": "护肤", "hair care": "洗护", "shampoo": "洗发水", "hand cream": "护手霜", "perfume": "香水",
    "fragrance": "香氛", "candle": "香薰蜡烛", "lipstick": "口红", "makeup": "彩妆", "cosmetics": "化妆品",
    "gift set": "礼盒", "gift box": "礼盒", "box": "盒", "bottle": "瓶", "jar": "罐", "tin": "铁盒",
    "tube": "软管", "pump": "泵头", "cap": "瓶盖", "packaging": "包装", "label": "标签",
    "christmas": "圣诞", "lunar new year": "新年", "chinese new year": "春节", "valentine": "情人节",
    "mid-autumn": "中秋", "mid autumn": "中秋", "mooncake": "月饼", "tea": "茶", "chocolate": "巧克力",
    "wine": "酒", "whisky": "威士忌", "limited edition": "限定", "pattern": "图案",
    "illustration": "插画", "display": "陈列",
}
HAS_CJK = re.compile(r"[一-鿿]")


def to_chinese(text: str) -> str:
    """Rough English -> Chinese keyword translation (Chinese text is kept as typed)."""
    if HAS_CJK.search(text):
        return text.strip()
    t, found = " " + " ".join(text.lower().split()) + " ", []
    for en in sorted(ZH, key=len, reverse=True):          # longest phrase wins, kept in reading order
        i = t.find(f" {en} ")
        if i >= 0:
            found.append((i, ZH[en]))
            t = t[:i] + " " + "#" * len(en) + " " + t[i + len(en) + 2:]
    return " ".join(dict.fromkeys(z for _, z in sorted(found)))


def huaban_queries(topic: str, objects: list[str], extra_zh: str = "") -> list[str]:
    if extra_zh.strip():
        return [q.strip() for q in re.split(r"[,，\n]", extra_zh) if q.strip()][:4]
    t = to_chinese(topic)
    objs = [to_chinese(o) for o in objects if to_chinese(o)]
    if objs:
        qs = [f"{t} {o} 包装设计" for o in objs[:2]] + [f"{t} {objs[0]}"]
    else:
        qs = [f"{t} 包装设计", f"{t} 设计" if "礼盒" in t else f"{t} 礼盒", t]
    return [" ".join(q.split()) for q in dict.fromkeys(qs) if q.strip()]


def huaban(query: str, limit: int = 40) -> list[Candidate]:
    try:
        r = requests.get(f"https://huaban.com/v3/search/file?text={quote(query)}&sort=all&limit={limit}&page=1",
                         headers=UA, timeout=25)
        data = r.json()
    except Exception as e:
        raise SourceError(f"Huaban search failed: {str(e)[:150]}")
    out = []
    for p in data.get("pins", []):
        key = (p.get("file") or {}).get("key")
        if not key:
            continue
        ts = p.get("created_at")
        out.append(Candidate(
            source="huaban", query=query, image_url=f"https://gd-hbimg.huaban.com/{key}_fw658webp",
            page_url=f"https://huaban.com/pins/{p.get('pin_id')}", title=str(p.get("raw_text") or "")[:200],
            published=datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if ts else None,
            extra={"scope": "inspiration", "likes": p.get("like_count", 0), "repins": p.get("repin_count", 0)}))
    return out


def shopify(shop: str, words: list[str], newest: int = 0, limit: int = 250) -> list[Candidate]:
    """Products whose title/tags/type mention any of `words`, plus the shop's newest few
    (theme ideas). Shopify stores publish /products.json with the date each was added."""
    try:
        r = requests.get(f"{shop.rstrip('/')}/products.json?limit={limit}", headers=UA, timeout=25)
        prods = r.json().get("products", [])
    except Exception as e:
        raise SourceError(f"{shop}: product list failed: {str(e)[:150]}")
    words = [w.lower() for w in words if len(w) > 2]

    def text(p):
        tags = p.get("tags", "")
        return " ".join([p.get("title", ""), p.get("product_type", ""),
                         " ".join(tags) if isinstance(tags, list) else str(tags)]).lower()
    hits = [p for p in prods if any(w in text(p) for w in words)]
    newest_p = sorted(prods, key=lambda p: p.get("created_at", ""), reverse=True)[:newest]
    out, seen = [], set()
    for p in hits + newest_p:
        if p["id"] in seen or not p.get("images"):
            continue
        seen.add(p["id"])
        out.append(Candidate(
            source=f"shop:{shop.split('//')[-1].replace('www.', '')}", query=shop,
            image_url=p["images"][0]["src"], page_url=f"{shop.rstrip('/')}/products/{p.get('handle', '')}",
            title=p.get("title", ""), published=(p.get("created_at") or "")[:10] or None,
            extra={"scope": "inspiration", "matched": p in hits}))
    return out


def pinterest_feed(url: str, words: list[str], days: int = 365) -> list[Candidate]:
    """Pins from a public board / account RSS feed (…/board.rss or …/feed.rss)."""
    try:
        r = requests.get(url, headers=UA, timeout=25)
        feed = feedparser.parse(r.content)
    except Exception as e:
        raise SourceError(f"Pinterest feed failed: {str(e)[:150]}")
    words = [w.lower() for w in words if len(w) > 2]
    out = []
    for e in feed.entries:
        html = e.get("summary", "") or e.get("description", "")
        m = re.search(r'<img[^>]+src="([^"]+)"', html)
        if not m:
            continue
        text = (e.get("title", "") + " " + re.sub("<[^>]+>", " ", html)).lower()
        if words and not any(w in text for w in words):
            continue
        img = re.sub(r"/\d+x/", "/736x/", m.group(1))       # bigger version of the pin picture
        pub = e.get("published_parsed")
        out.append(Candidate(source="pinterest", query=url, image_url=img, page_url=e.get("link", ""),
                             title=e.get("title", ""), published=time.strftime("%Y-%m-%d", pub) if pub else None,
                             extra={"scope": "inspiration"}))
    return out


def pinterest_search(query: str, api_key: str) -> list[Candidate]:
    """Pinterest search through SerpApi (1 search)."""
    try:
        r = requests.get("https://serpapi.com/search.json",
                         params={"engine": "pinterest", "q": query, "api_key": api_key}, timeout=60)
        data = r.json()
    except Exception as e:
        raise SourceError(f"Pinterest search (SerpApi) failed: {str(e)[:150]}")
    if data.get("error"):
        raise SourceError(f"Pinterest search (SerpApi): {data['error']}")
    out = []
    for p in data.get("pins", []) or []:
        img = p.get("image") or p.get("original") or p.get("thumbnail")
        if isinstance(img, dict):
            img = img.get("original") or img.get("url")
        if not img:
            continue
        out.append(Candidate(source="pinterest", query=query, image_url=img,
                             page_url=p.get("link") or p.get("pin_url") or "", title=p.get("title", "") or "",
                             published=(p.get("created_at") or p.get("date") or None),
                             extra={"scope": "inspiration"}))
    return out
