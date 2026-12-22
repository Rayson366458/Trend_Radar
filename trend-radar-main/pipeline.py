"""Scout on free sources -> score each search -> Google (SerpApi) only for the winners
-> download -> dates -> analyse -> dedupe. Saves everything in a run folder:
data/runs/<topic>/<timestamp>/{images/, manifest.csv, embeddings.npy, blocked.csv, run.json}
"""
import hashlib
import json
import re
import time
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import requests
import pandas as pd

import analyze
import config
import freshness
import query_board
from fetch import download_all
from sources import Candidate, SourceError, free_search, rss_feeds, serpapi_images, serpapi_news

DATA = Path(__file__).parent / "data" / "runs"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "topic"


SERP_CACHE_DAYS = 7          # a Google search repeated within a week is answered from our copy


SHOP_NAMES = {"amazon", "ebay", "etsy", "walmart", "target", "shopee", "lazada", "shein", "temu", "aliexpress",
              "alibaba", "made-in-china", "redbubble", "tiktok", "freepik", "shutterstock", "poshmark", "mercari",
              "depop", "carousell", "qoo10", "joom", "wish", "dhgate", "tokopedia", "rakuten", "flipkart",
              "kmart", "argos", "costco", "dreamstime", "alamy", "istockphoto", "gettyimages", "adobestock",
              "vecteezy", "123rf", "depositphotos", "pngtree"}


def _shop_filter(mode):
    blocked = tuple(re.findall(r"-site:(\S+)", mode["negative_terms"]))

    def shop_site(url):     # marketplaces / resale / stock, in any country (amazon.fr, ebay.co.uk, shopee.co.id)
        host = urlparse(url or "").netloc.lower().split(":")[0]
        if any(host == d or host.endswith("." + d) for d in blocked):
            return True
        return any(label in SHOP_NAMES for label in host.split("."))
    return shop_site


def _when(q, period):
    """Searches containing "site:" look at the past year (design sites post less often)."""
    return "y" if "site:" in q and period in ("w", "m") else period


PLAIN = {"design", "designs", "new", "the", "and", "for", "with", "site", "com", "net", "edition", "special"}


def query_stems(q: str, topic: str = "") -> list[str]:
    """The words of a search beyond the festival and year (e.g. 'packag', 'gift', 'bottl'),
    shortened so 'boxes' matches 'box' and 'bottles' matches 'bottle'."""
    out = []
    skip = {w for k in config.topic_keywords(topic or q, "") + [topic] for w in k.lower().split()}
    for w in re.findall(r"[a-z]{3,}", re.sub(r"site:\S+", "", q.lower())):
        if w in PLAIN or w in skip:
            continue
        w = re.sub(r"(es|s)$", "", w) if len(w) > 4 else w
        out.append(w[:5])
    return list(dict.fromkeys(out))


ROUNDUP = re.compile(r"gift guide|gift ideas|best .{0,30}gifts?|\bdeals?\b|\bsale\b|\b\d+ (best|things|gifts|ideas)\b|"
                     r"where to buy|what to buy|shopping list|stocking stuffers?|advent calendars? (for|of) 20", re.I)


LAUNCH = re.compile(r"unveil|launch|introduc|reveal|debut|releas|limited[- ]edition|special[- ]edition|"
                    r"collection|packaging|design|collab", re.I)


def news_ok(c, objects) -> bool:
    """A news article is worth a picture if it is about one launch (not a 'best gifts' roundup,
    whose lead picture is a collage) and, with extra keywords, mentions the object."""
    title = c.title or ""
    if ROUNDUP.search(title):
        return False
    words = [w.rstrip("s") for o in objects for w in o.lower().split() if len(w) > 2]
    return not words or any(w in title.lower() for w in words) or bool(LAUNCH.search(title))


def collect_free(topic, queries, keywords, s, log):
    """Free scouting: Bing Images for every planned search, Bing News, design feeds.
    Returns (candidates, problems, results-per-search)."""
    cands, problems, found = [], [], {}
    mode = config.MODES[s.get("mode", config.DEFAULT_MODE)]
    period = s.get("period", "m")
    shop_site = _shop_filter(mode)
    if s.get("use_free", True):
        seen_sets = []
        objects = [o.lower() for o in config.extra_terms(s.get("extra", ""))]
        topic_words = [w for w in keywords if w not in objects] or keywords

        def bing(q):
            ask = s["max_per_query"] + 20          # room for the shop results dropped below
            got = free_search.images(q, _when(q, period), max_results=ask)
            if len(got) < 10 and _when(q, period) in ("w", "m"):
                got += free_search.images(q, "y", max_results=ask)
            site = re.search(r"site:(\S+)", q)
            if site:   # Bing sometimes ignores site: - keep only pages from that site
                dom = site.group(1).lower()
                got = [c for c in got if urlparse(c.page_url or "").netloc.lower().endswith(dom)]
            return got

        def fallback(got, q):
            """Bing sometimes answers a burst of searches with generic pictures that ignore
            the words: the same set again, or results that hardly mention the topic."""
            urls = {c.image_url for c in got}
            for pq, prev in seen_sets:
                if urls and len(urls) >= 5 and len(urls & prev) / len(urls) > 0.8:
                    return (f"{len(urls & prev)} of its {len(urls)} pictures are the same as for '{pq}' "
                            f"(first: {got[0].title[:50]!r})")
            if len(got) >= 10 and "site:" not in q:
                text = [f"{c.title} {c.page_url}".lower().replace("-", " ") for c in got]
                rel = np.mean([any(w in t for w in topic_words) for t in text])
                if rel < 0.15:
                    return f"only {rel:.0%} of results mention the topic"
                stems = query_stems(q, topic)
                if stems:
                    rel = np.mean([any(st in t for st in stems) for t in text])
                    if rel < 0.10:
                        return (f"only {rel:.0%} of results mention '{' / '.join(stems)}' "
                                f"(first: {got[0].title[:50]!r})")
            return ""

        fails_in_row, fallback_in_row = 0, 0
        for q in queries:
            if fails_in_row >= 3:
                problems.append({"site": "bing.com (free)", "url": q, "reason": "not tried: Bing kept failing"})
                continue
            try:
                try:
                    got = bing(q)
                except SourceError as e:          # often a short rate limit: wait and try once more
                    log(f"⚠️ {e} - trying again in 20 s")
                    time.sleep(20)
                    got = bing(q)
                why = fallback(got, q)
                if why and fallback_in_row < 3:
                    log(f"Bing images '{q}': {why} (Bing's fallback) - trying again in 15 s")
                    time.sleep(15)
                    got = bing(q)
                    why = fallback(got, q)
                if why:
                    fallback_in_row += 1
                    log(f"Bing images '{q}': {why} - skipped (not scored)")
                    problems.append({"site": "bing.com (free)", "url": q, "reason": "Bing answered with generic pictures"})
                    continue
                fallback_in_row = 0
                seen_sets.append((q, {c.image_url for c in got}))
                got = [c for c in got if not shop_site(c.page_url)][: s["max_per_query"]]
                for c in got:
                    c.extra["scope"] = "design site" if "site:" in q else "open web"
                cands += got
                found[q] = len(got)
                log(f"Bing images '{q}': {len(got)} results (after dropping shops and stock sites)")
                fails_in_row = 0
            except SourceError as e:              # skip this search, keep going with the others
                fails_in_row += 1
                problems.append({"site": "bing.com (free)", "url": q, "reason": str(e)})
                log(f"⚠️ {e} - skipped")
    news_q = config.expand_news_queries(topic, s.get("extra", ""))
    if s.get("use_free_news", True):
        for q in news_q:
            try:
                got = free_search.news(q, "m")
                objs = config.extra_terms(s.get("extra", ""))
                keep = [c for c in got if news_ok(c, objs)]
                cands += keep[:20]
                log(f"Bing News '{q}': {len(got)} articles, {len(keep)} about one launch"
                    + (f" mentioning {' / '.join(objs)}" if objs else ""))
            except SourceError as e:
                problems.append({"site": "bing.com news (free)", "url": q, "reason": str(e)})
                log(f"⚠️ {e} - skipped")
    if s.get("use_site_search", True) and s.get("use_rss"):
        # design sites' own search: brands' launches written up by packaging editors
        objects = config.extra_terms(s.get("extra", ""))
        words = [topic.strip()] + [f"{topic.strip()} {o}" for o in objects[:2]]
        urls = [u.format(q=requests.utils.quote(w.lower())) for u in config.SITE_SEARCH_FEEDS for w in words]
        topic_words = [w for w in keywords if w not in [o.lower() for o in objects]]
        obj_words = [w.rstrip("s") for o in objects for w in o.lower().split() if len(w) > 2]
        got, probs = rss_feeds.fetch(urls, topic_words, days=s.get("site_days", 400), log=log,
                                     require_any=obj_words, label="Design-site search", lead_if_none=True,
                                     max_images_per_article=2)
        seen_pages = {c.page_url for c in cands}
        got = [c for c in got if c.page_url not in seen_pages or c.image_url]
        cands += got
        problems += probs
    if s.get("use_rss"):
        objects = config.extra_terms(s.get("extra", ""))
        topic_words = [w for w in keywords if w not in [o.lower() for o in objects]]
        got, probs = rss_feeds.fetch(s["feeds"], topic_words, days=s["rss_days"], log=log,
                                     require_any=objects)
        cands += got
        problems += probs
    if s.get("use_inspiration", False):
        got, probs, site_counts = collect_inspiration(topic, keywords, s, log)
        cands += got
        problems += probs
        s["_site_counts"] = site_counts
    if s.get("extra_candidates"):          # used by the offline self-test
        cands += s["extra_candidates"]
    return cands, problems, found


INSPIRATION_WINDOW = 365    # days: boards / shops show what designers saved this year
DEFAULT_SITES = ["alibaba.com", "etsy.com", "gtn9.com"]      # Pinterest has its own search + feeds
# Pinterest accounts whose RSS feeds worked from the cloud (26 Nov 2026); only pins mentioning
# the topic are kept. Add her own boards in the app.
DEFAULT_PIN_FEEDS = [f"https://www.pinterest.com/{a}/feed.rss" for a in
                     ("thedieline", "pentawards", "worldbranddesign", "packagingdesign", "sephora", "glossier",
                      "aesop")]
GENERIC = {"set", "sets", "gift", "gifts", "box", "boxes", "trend", "trends", "design", "new", "care", "personal",
           "gen", "the", "and", "for", "with", "limited", "edition"}


def pin_feed_url(u: str) -> str:
    """pinterest.com/name/board/ -> …/name/board.rss ; pinterest.com/name/ -> …/name/feed.rss"""
    u = u.strip()
    if u.endswith(".rss"):
        return u
    if not u.startswith("http"):
        u = "https://" + u
    parts = [p for p in urlparse(u).path.split("/") if p]
    base = "https://www.pinterest.com/"
    if len(parts) >= 2:
        return f"{base}{parts[0]}/{parts[1]}.rss"
    return f"{base}{parts[0]}/feed.rss" if parts else u
DEFAULT_SHOPS = ["https://curiousdisplay.com", "https://www.momoparty.com"]


def site_query(domain, topic, objects):
    """What to search for on a site that blocks robots (reached through image search)."""
    from sources.inspiration import to_chinese
    obj = objects[0] if objects else ""
    if domain == "gtn9.com":                       # Chinese design site
        return f"{to_chinese(f'{topic} {obj}')} 包装设计 site:gtn9.com"
    if domain == "alibaba.com":                    # components: bottles, pumps, boxes
        return f"{topic} {obj} packaging site:alibaba.com".replace("  ", " ")
    return f"{topic} {obj} site:{domain}".replace("  ", " ")


def collect_inspiration(topic, keywords, s, log):
    """Free inspiration sources: Huaban, shops' product lists, Pinterest board feeds, and
    Bing image search limited to sites that block robots. Returns (cands, problems, per-site counts)."""
    from sources import inspiration
    objects = config.extra_terms(s.get("extra", ""))
    words = [w for k in keywords + objects for w in k.lower().split() if w not in GENERIC] or \
        [w for k in keywords for w in k.lower().split()]
    cands, problems, site_counts = [], [], {}
    if s.get("use_huaban", True):
        for q in inspiration.huaban_queries(topic, objects, s.get("huaban_zh", "")):
            try:
                got = inspiration.huaban(q, limit=s.get("huaban_per_query", 40))
                cands += got
                log(f"Huaban '{q}': {len(got)} pins")
            except SourceError as e:
                problems.append({"site": "huaban.com", "url": q, "reason": str(e)})
                log(f"⚠️ {e}")
            time.sleep(2)
    for shop in s.get("shops", DEFAULT_SHOPS):
        try:
            got = inspiration.shopify(shop, words)
            cands += got
            log(f"Shop {shop}: {sum(c.extra.get('matched', False) for c in got)} matching products "
                f"+ {sum(not c.extra.get('matched', False) for c in got)} newest (theme ideas)")
        except SourceError as e:
            problems.append({"site": shop, "url": shop, "reason": str(e)})
    for feed in s.get("pinterest_feeds", []):
        try:
            got = inspiration.pinterest_feed(feed, words)
            cands += got
            log(f"Pinterest feed {feed}: {len(got)} matching pins")
        except SourceError as e:
            problems.append({"site": "pinterest.com", "url": feed, "reason": str(e)})
    for dom in s.get("sites", DEFAULT_SITES):
        q = site_query(dom, topic, objects)
        try:
            got = free_search.images(q, "y", max_results=40)
            got = [c for c in got if urlparse(c.page_url or "").netloc.lower().endswith(dom)
                   or urlparse(c.image_url or "").netloc.lower().endswith(dom.split(".")[0] + "img.com")]
            for c in got:
                c.extra["scope"] = "inspiration"
            site_counts[dom] = len(got)
            cands += got[:30]
            log(f"Bing images on {dom} '{q}': {len(got)} results from the site")
        except SourceError as e:
            site_counts[dom] = 0
            log(f"⚠️ {e}")
    return cands, problems, site_counts


def collect_inspiration_paid(topic, s, log, store=None):
    """SerpApi part of the inspiration sources (each answer kept a week):
    Pinterest search (1), and Google Images on sites where free Bing found under 5 (capped)."""
    from sources import inspiration
    objects = config.extra_terms(s.get("extra", ""))
    cands, paid, reused = [], 0, 0
    if s.get("use_pinterest_search"):
        q = " ".join([topic] + objects[:1] + ["packaging design"])
        try:
            got, was_paid = _serp_cached(store, "pinterest", q, {}, lambda: inspiration.pinterest_search(
                q, s["serpapi_key"]), log)
            paid += was_paid
            reused += not was_paid
            cands += got
            log(f"Pinterest search (SerpApi) '{q}': {len(got)} pins")
        except SourceError as e:
            log(f"⚠️ {e}")
    if s.get("sites_google"):
        counts = s.get("_site_counts", {})
        weak = [d for d in s.get("sites", DEFAULT_SITES) if counts.get(d, 0) < 5][: s.get("sites_google_max", 3)]
        for dom in weak:
            q = site_query(dom, topic, objects)
            try:
                got, was_paid = _serp_cached(store, "images", q, {"period": "y", "gl": s.get("gl", "sg")},
                                             lambda: serpapi_images.search(q, s["serpapi_key"], period="y",
                                                                           gl=s.get("gl", "sg"), pages=1,
                                                                           negative_terms=""), log)
                paid += was_paid
                reused += not was_paid
                got = [c for c in got if dom.split(".")[0] in (c.page_url or "")]
                for c in got:
                    c.extra["scope"] = "inspiration"
                cands += got[:30]
                log(f"Google Images on {dom}: {len(got)} results from the site")
            except SourceError as e:
                log(f"⚠️ {e}")
                break
    return cands, paid, reused


def _serp_cached(store, kind, q, params, fetch, log):
    """SerpApi result for (kind, q, params): our saved copy if it is under a week old
    (costs nothing), else a real search, saved for next time. Returns (cands, paid)."""
    h = hashlib.sha1(json.dumps([kind, q, params], sort_keys=True).encode()).hexdigest()[:16]
    path = f"serpapi_cache/{h}.json"
    if store is not None:
        try:
            old = store.get_json(path, None)
            if old and datetime.fromisoformat(old["date"]) > datetime.now() - timedelta(days=SERP_CACHE_DAYS):
                log(f"Google {kind} '{q}': reused our copy from {old['date'][:10]} (no SerpApi search used)")
                return [Candidate(**c) for c in old["cands"]], False
        except Exception:
            pass
    cands = fetch()
    if store is not None:
        try:
            store.put_file(path, json.dumps({"date": datetime.now().isoformat(timespec="seconds"),
                                             "kind": kind, "query": q, "params": params,
                                             "cands": [asdict(c) for c in cands]}, default=str).encode(),
                           f"SerpApi copy: {q}"[:70])
        except Exception as e:
            log(f"(couldn't keep a copy of the Google results: {e})")
    return cands, True


def rising_searches(topic, s, log, store=None):
    """Google Trends rising searches for topic (+ object), kept 7 days (1 SerpApi search a week).
    Returns (trend dict, image-search ideas)."""
    from sources import trends
    objects = config.extra_terms(s.get("extra", ""))
    term = " ".join([topic.strip()] + objects[:1]).lower()
    path = f"serpapi_cache/trends_{hashlib.sha1(term.encode()).hexdigest()[:12]}.json"
    data, paid = None, False
    if store is not None:
        try:
            old = store.get_json(path, None)
            if old and datetime.fromisoformat(old["date"]) > datetime.now() - timedelta(days=SERP_CACHE_DAYS):
                data = old["trend"]
                log(f"Google Trends '{term}': reused our copy from {old['date'][:10]} (no SerpApi search used)")
        except Exception:
            pass
    if data is None:
        data, paid = trends.rising(term, s["serpapi_key"]), True
        if store is not None:
            try:
                store.put_file(path, json.dumps({"date": datetime.now().isoformat(timespec="seconds"),
                                                 "term": term, "trend": data}).encode(), f"Google Trends: {term}")
            except Exception:
                pass
    ideas = trends.search_ideas(data, topic, objects, config.topic_year(topic), limit=s.get("n_trending", 2))
    log(f"Google Trends '{term}': rising - " + ", ".join(f"{x['query']} ({x['growth']})" for x in data["rising"][:8]))
    return data, ideas, paid


def collect_google(winners, topic, s, log, store=None):
    """Paid top-up for the searches that did best on Bing. Returns (cands, problems, paid, reused)."""
    cands, problems, paid, reused = [], [], 0, 0
    mode = config.MODES[s.get("mode", config.DEFAULT_MODE)]
    period = s.get("period", "m")
    for q in winners:
        neg = "" if "site:" in q else mode["negative_terms"]
        params = {"period": _when(q, period), "gl": s["gl"]}
        try:
            got, was_paid = _serp_cached(
                store, "images", q, params,
                lambda: serpapi_images.search(q, s["serpapi_key"], period=params["period"], gl=s["gl"],
                                              pages=1, negative_terms=neg), log)
            paid += was_paid
            reused += not was_paid
            for c in got:
                c.extra["scope"] = "design site" if "site:" in q else "open web"
            cands += got[: s["max_per_query"]]
            if was_paid:
                log(f"Google Images (SerpApi) '{q}': {len(got)} results")
        except SourceError as e:
            problems.append({"site": "serpapi.com", "url": q, "reason": str(e)})
            log(f"⚠️ {e}")
            break
    if s.get("use_news"):
        for q in config.expand_news_queries(topic, s.get("extra", "")):
            params = {"gl": s["gl"], "days": s.get("news_days", 60)}
            try:
                got, was_paid = _serp_cached(
                    store, "news", q, params,
                    lambda: serpapi_news.search(q, s["serpapi_key"], gl=s["gl"], days=params["days"]), log)
                paid += was_paid
                reused += not was_paid
                cands += [c for c in got if news_ok(c, config.extra_terms(s.get("extra", "")))]
            except Exception as e:
                problems.append({"site": "serpapi.com (news)", "url": q, "reason": str(e)[:200]})
                break
    return cands, problems, paid, reused


def _preview_rows(rows):
    keep = ("path", "site", "title", "page_url", "freshness", "fresh_date", "date_source", "crop_box")
    return [{k: r.get(k) for k in keep} for r in rows]


def _download(cands, img_dir, reader, log, progress=None):
    """News articles get their own lead picture; then download everything. Returns (rows, blocked)."""
    lead = [c for c in cands if c.extra.get("want_lead_image") and c.page_url]
    if lead:   # news articles: use the article's own lead picture instead of a tiny thumbnail
        t = time.time()
        metas = reader.read_many([c.page_url for c in lead])
        for c in lead:
            og = metas.get(c.page_url, {}).get("og_image")
            if og:
                c.image_url = og
        log(f"Fetched lead images for {len(lead)} news articles in {time.time() - t:.0f}s")
    t = time.time()
    rows, blocked = download_all(cands, img_dir,
                                 progress=(lambda i, n: progress("Downloading", i, n)) if progress else None)
    log(f"Downloaded {len(rows)} images ({len(blocked)} blocked/failed) in {time.time() - t:.0f}s")
    return rows, blocked


def _dates(df, check, topic, s, reader, log, progress=None, wayback_s=45):
    """Publish dates for the pictures in `check` (on target); the rest are marked 'not checked'
    - no point reading pages for pictures that will be hidden anyway."""
    df = df.copy()
    df["freshness"], df["fresh_date"], df["date_source"] = "unknown", None, "none"
    df["fresh_why"], df["wayback"] = "date not checked (doesn't show what you searched for)", None
    idx = np.where(check)[0]
    if not len(idx):
        return df
    t = time.time()
    window = s.get("fresh_days", config.FRESH_WINDOW_DAYS)
    insp = (df["scope"] == "inspiration").to_numpy() if "scope" in df else np.zeros(len(df), bool)
    for part, win in ((idx[~insp[idx]], window), (idx[insp[idx]], max(window, INSPIRATION_WINDOW))):
        if not len(part):       # design boards and shops: a pin from this year still counts as recent
            continue
        recs = df.iloc[part].astype(object).where(df.iloc[part].notna(), None).to_dict("records")  # NaN -> None
        rows = freshness.assess(recs, topic, win, reader,
                                use_wayback=s.get("use_wayback", True), wayback_budget_s=wayback_s,
                                progress=(lambda i, n: progress("Checking dates", i, n)) if progress else None)
        for col in ("freshness", "fresh_date", "date_source", "fresh_why", "wayback"):
            df.loc[df.index[part], col] = [r.get(col) for r in rows]
    fc = df.iloc[idx]["freshness"].value_counts().to_dict()
    wb = int((df.iloc[idx]["date_source"] == "wayback").sum())
    log(f"Dates for {len(idx)} on-target pictures (last {window} days): {fc.get('fresh', 0)} recent, "
        f"{fc.get('unknown', 0)} no date, {fc.get('old', 0)} outdated ({wb} dated by the Wayback Machine) "
        f"- {time.time() - t:.0f}s")
    return df


def _preview(df, mask, on_preview):
    if on_preview is None or df.empty:
        return
    d = df[mask]
    if "fresh_date" in d:
        d = d.assign(_o=d["freshness"].map({"fresh": 0, "unknown": 1, "old": 2}).fillna(1),
                     _d=d["fresh_date"].fillna("").astype(str)).sort_values(["_o", "_d"], ascending=[True, False])
    on_preview(_preview_rows(d.to_dict("records")))


def _analyse(rows, embedder, keywords, s, log, progress=None):
    df = pd.DataFrame(rows).drop_duplicates("path").reset_index(drop=True)
    if df.empty:
        return df, np.zeros((0, 1), dtype=np.float32)
    t = time.time()
    emb = embedder.images(df["path"].tolist(),
                          progress=(lambda i, n: progress("Analysing images", i, n)) if progress else None)
    log(f"Analysed {len(df)} images in {time.time() - t:.0f}s")
    df = analyze.score(df, emb, embedder, keywords, s.get("mode", config.DEFAULT_MODE))
    return df, emb


def origin_of(source: str, query: str) -> str:
    """Which source a picture came from, in plain words (for the gallery filter and scores)."""
    source, query = str(source or ""), str(query or "")
    m = re.search(r"site:(\S+)", query)
    if m and source in ("bing", "google_images"):
        return f"{m.group(1)} (via {'Google' if source == 'google_images' else 'Bing'})"
    if source == "huaban":
        return "Huaban"
    if source == "pinterest":
        return "Pinterest board" if query.startswith("http") else "Pinterest search"
    if source.startswith("shop:"):
        return source[5:]
    if source.startswith("rss"):
        return "design feeds"
    if "news" in source:
        return "news"
    return {"bing": "Bing images", "google_images": "Google images"}.get(source, source)


def presentable(df, emb, embedder, objects):
    """On target and presented like a product shot - what the live preview shows."""
    if df.empty:
        return np.zeros(0, dtype=bool)
    return on_target(df, emb, embedder, objects) & (analyze.shot_score(emb, embedder) >= 0.5) \
        & (df["keep_score"] >= 0.5).to_numpy()


def on_target(df, emb, embedder, objects, thr=0.5):
    """Picture shows the object (with extra keywords) or passes the product-design gate."""
    if df.empty:
        return np.zeros(0, dtype=bool)
    if objects:
        best = np.max([analyze.object_score(emb, embedder, o) for o in objects], axis=0)
        return best >= 0.5
    return (df["keep_score"] >= thr).to_numpy()


def run(topic: str, queries: list[str], keywords: list[str], s: dict, embedder, log=print,
        progress=None, on_preview=None, store=None, plan=None) -> Path:
    run_dir = DATA / slug(topic) / datetime.now().strftime("%Y%m%d-%H%M%S")
    img_dir = run_dir / "images"
    lines, _log = [], log

    def log(m):                       # keep the log with the run, so problems can be looked at later
        lines.append(f"{datetime.now():%H:%M:%S} {m}")
        _log(m)
    log(f"Run folder: {run_dir}")
    extra = s.get("extra", "")
    objects = config.extra_terms(extra)
    plan_rows = query_board.plan_for(queries, plan or [], topic, extra)
    pat_of = {p["query"]: p for p in plan_rows}

    # 0) what is rising on Google (optional; 1 SerpApi search per topic per week)
    trend, used_trends = None, 0
    if s.get("use_trends") and s.get("serpapi_key"):
        try:
            trend, ideas, paid = rising_searches(topic, s, log, store)
            used_trends = int(paid)
            year = config.topic_year(topic)
            for x in ideas:
                q = x["text"] if re.search(r"\b20\d\d\b", x["text"]) else f"{x['text']} {year}"
                if q.lower() not in [p.lower() for p in queries]:
                    queries = queries + [q]
                    row = {"query": q, "pattern": query_board.pattern_of(q, topic, objects, year),
                           "source": "trending", "value": query_board.PRIOR_Q, "new": True, "growth": x["growth"]}
                    plan_rows.append(row)
                    pat_of[q] = row
                    log(f"Added rising search '{q}' ({x['growth']} on Google Trends)")
        except Exception as e:
            log(f"(Google Trends skipped: {e})")

    # 1) scout: free sources only (+ the paid inspiration lookups, each kept a week)
    cands, problems, found = collect_free(topic, queries, keywords, s, log)
    log(f"Found {len(cands)} candidate images on free sources")
    used_insp = 0
    if s.get("use_inspiration") and s.get("serpapi_key"):
        got, used_insp, reused_insp = collect_inspiration_paid(topic, s, log, store)
        have = {c.image_url for c in cands}
        cands += [c for c in got if c.image_url not in have]
    reader = freshness.PageReader()
    rows, blocked = _download(cands, img_dir, reader, log, progress)
    df, emb = _analyse(rows, embedder, keywords, s, log, progress)
    on = on_target(df, emb, embedder, objects)
    shown = presentable(df, emb, embedder, objects)
    by_origin = {}
    if not df.empty:
        df["origin"] = [origin_of(a, b) for a, b in zip(df["source"], df["query"])]
    _preview(df, shown, on_preview)                     # only pictures that pass the checks
    df = _dates(df, on, topic, s, reader, log, progress)
    _preview(df, shown, on_preview)

    if not df.empty:     # how each source did: pictures, on target, product shots, recent
        g = df.assign(_on=on, _shot=shown, _fresh=(df["freshness"] == "fresh") & on).groupby("origin")
        by_origin = {k: {"pictures": int(len(v)), "on_target": int(v["_on"].sum()),
                         "product_shots": int(v["_shot"].sum()), "recent": int(v["_fresh"].sum())}
                     for k, v in g}
        for k, v in sorted(by_origin.items(), key=lambda kv: -kv[1]["product_shots"]):
            log(f"Source {k}: {v['pictures']} pictures, {v['on_target']} on target, "
                f"{v['product_shots']} product shots, {v['recent']} dated recent")

    # 2) score every search on what it found
    qual = query_board.quality(df.to_dict("records"), found, on)
    for q, d in sorted(qual.items(), key=lambda kv: -kv[1]["q"]):
        log(f"Search score {d['q']:.2f}  '{q}'  ({d['on']} on target of {d['found']}, {d['fresh']} dated recent)")

    # 3) paid top-up only for the best searches, never paying twice for the same one
    used, reused, winners, rescued, gqual = 0, 0, [], False, {}
    health = {"planned": len(queries) if s.get("use_free", True) else 0, "answered": len(found)}
    thin = s.get("use_free", True) and len(found) < max(3, len(queries) // 2)
    if thin:
        log(f"⚠️ Free Bing answered only {len(found)} of {len(queries)} searches")
    gmax = s.get("google_max", 3)
    ranked = [q for q, d in sorted(qual.items(), key=lambda kv: -kv[1]["q"]) if d["q"] > 0]
    if s.get("use_google") and s.get("serpapi_key"):
        winners = ranked[:gmax]
    if thin and s.get("serpapi_key") and (s.get("use_google") or s.get("rescue_google")):
        # Bing failed: let Google answer the planned searches Bing couldn't (still capped)
        brand_q = {p["query"] for p in plan_rows if p.get("source") in ("brand", "brand_news")}
        missing = [q for q in queries if q not in found and q not in winners and "site:" not in q]
        missing.sort(key=lambda q: q not in brand_q)       # brand searches are the most specific
        winners = (winners + missing)[:gmax]
        rescued = bool(winners)
        log(f"Using Google for {len(winners)} searches instead (capped at {gmax})")
    if (winners or s.get("use_news")) and s.get("serpapi_key"):
        g, probs, used, reused = collect_google(winners, topic, s, log, store)
        problems += probs
        shop_site = _shop_filter(config.MODES[s.get("mode", config.DEFAULT_MODE)])
        g = [c for c in g if not shop_site(c.page_url)]          # e.g. amazon.ie, SHEIN UK slip past -site:
        have = {c.image_url for c in cands}
        g_total = {}
        for c in g:
            if c.source == "google_images":
                g_total[c.query] = g_total.get(c.query, 0) + 1
        g = [c for c in g if c.image_url not in have]
        g_new = {}
        for c in g:
            if c.source == "google_images":
                g_new[c.query] = g_new.get(c.query, 0) + 1
        log(f"Google top-up: {len(g)} new pictures from {len(winners)} best searches "
            f"({used} SerpApi searches used, {reused} reused from our copies)")
        if g:
            rows2, blocked2 = _download(g, img_dir, reader, log, progress)
            blocked += blocked2
            df2, emb2 = _analyse(rows2, embedder, keywords, s, log, progress)
            if not df2.empty:
                # how Google did on the same searches, counting only pictures Bing hadn't found
                on2 = on_target(df2, emb2, embedder, objects)
                df2 = _dates(df2, on2, topic, s, reader, log, progress, wayback_s=20)
                gqual = query_board.quality(df2.to_dict("records"), g_new, on2)
                for q, d in gqual.items():
                    d["results"] = g_total.get(q, 0)
                    log(f"Google score {d['q']:.2f}  '{q}'  ({d['found']} new of {d['results']} results, "
                        f"{d['on']} on target, {d['fresh']} dated recent)")
                df2["origin"] = [origin_of(a, b) for a, b in zip(df2["source"], df2["query"])]
                if df.empty:
                    df, emb = df2, emb2
                else:
                    df, emb = pd.concat([df, df2], ignore_index=True), np.vstack([emb, emb2])
    if df.empty:
        run_dir.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(problems + blocked).to_csv(run_dir / "blocked.csv", index=False)
        why = "; ".join(f"{p['site']}: {p['reason']}" for p in problems[:6]) or "no matches"
        raise RuntimeError(f"No images found. Problems: {why}")
    df["pattern"] = [pat_of.get(q, {}).get("pattern", "") for q in df["query"]]
    df["found_by"] = [pat_of.get(q, {}).get("source", "") for q in df["query"]]

    t = time.time()
    df, emb = analyze.dedupe(df, emb)
    log(f"{len(df)} images after removing duplicates ({time.time() - t:.0f}s)")

    # zoom in on the product (on-target pictures only)
    df["crop_box"] = ""
    if objects and s.get("crop", True):
        try:
            import crop
            t = time.time()
            idx = np.where(on_target(df, emb, embedder, objects))[0]
            shots = analyze.shot_score(emb, embedder)
            idx = idx[np.argsort(-shots[idx])]          # product shots first (crop_all stops at 80)
            boxes = crop.crop_all(df["path"].iloc[idx].tolist(), objects, log=log,
                                  progress=(lambda i, n: progress("Zooming in on products", i, n)) if progress else None)
            df["crop_box"] = df["path"].map(boxes).fillna("")
            log(f"Zoomed in on {len(boxes)} of {len(idx)} pictures ({time.time() - t:.0f}s)")
        except Exception as e:
            log(f"(zooming in skipped: {e})")

    # 4) learn: update the query board, and turn the best pictures' titles into new phrasings
    phrases, board_note = [], ""
    try:
        best = df.assign(on=on_target(df, emb, embedder, objects))
        best = best[best["on"] & (best["freshness"] != "old")].sort_values("keep_score", ascending=False)
        titles = best["title"].dropna().astype(str).head(30).tolist() + list(s.get("liked_titles", []))
        if s.get("use_keybert", True) and len(titles) >= 3:
            import keyphrases
            t = time.time()
            phrases = keyphrases.extract(titles, topic, objects)
            log(f"KeyBERT phrases from the best titles: {', '.join(phrases) or 'none'} ({time.time() - t:.0f}s)")
    except Exception as e:
        log(f"(KeyBERT skipped: {e})")
    found_brands = []
    try:                    # brands behind recent, on-target pictures and news -> brand searches next time
        import brands
        fresh = df[(df["freshness"] == "fresh")]
        titles = fresh["title"].dropna().astype(str).tolist() + list(s.get("liked_titles", []))
        found_brands = brands.discover(titles, topic, objects)
        if found_brands:
            log(f"Brands seen in recent titles: {', '.join(found_brands)}")
    except Exception as e:
        log(f"(brand finding skipped: {e})")
    if store is not None:
        def change(b):
            b = query_board.record(b or query_board.empty(), plan_rows, qual, topic, extra)
            query_board.add_phrases(b, phrases, topic, extra)
            query_board.add_brands(b, found_brands, topic, extra)
            return b
        try:
            store.update_json(query_board.BOARD, change, query_board.empty(), f"Query board: {topic}")
        except Exception as e:
            board_note = f"query board not saved: {e}"
            log(f"⚠️ {board_note}")

    run_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(run_dir / "manifest.csv", index=False)
    np.save(run_dir / "embeddings.npy", emb)
    pd.DataFrame(problems + blocked).to_csv(run_dir / "blocked.csv", index=False)
    (run_dir / "run.json").write_text(json.dumps({
        "topic": topic, "queries": queries, "keywords": keywords,
        "created": datetime.now().isoformat(timespec="seconds"),
        "serpapi_searches": used + used_trends + used_insp, "serpapi_reused": reused, "google_queries": winners,
        "trends": trend,
        "plan": plan_rows, "query_scores": qual, "keybert_phrases": phrases, "board_note": board_note, "brands_found": found_brands,
        "by_origin": by_origin, "free_health": health, "google_rescue": rescued, "google_scores": gqual, "log": lines[-400:],
        "settings": {k: v for k, v in s.items()
                     if not k.endswith(("key", "secret")) and not k.startswith("_")
                     and k not in ("extra_candidates", "liked_titles")},
    }, indent=2, default=str))
    return run_dir


def load_run(run_dir: Path):
    df = pd.read_csv(run_dir / "manifest.csv")
    emb = np.load(run_dir / "embeddings.npy")
    b = run_dir / "blocked.csv"
    try:
        blocked = pd.read_csv(b) if b.exists() and b.stat().st_size > 1 else pd.DataFrame()
    except pd.errors.EmptyDataError:
        blocked = pd.DataFrame()
    meta = json.loads((run_dir / "run.json").read_text())
    return df, emb, blocked, meta


def list_runs(topic_slug: str | None = None) -> list[Path]:
    if not DATA.exists():
        return []
    pattern = f"{topic_slug}/*/run.json" if topic_slug else "*/*/run.json"
    return sorted((p.parent for p in DATA.glob(pattern)), reverse=True)
