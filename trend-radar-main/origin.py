"""Where and when did this design first appear? Free reverse image search via
PicImageSearch (MIT, github.com/kitUIN/PicImageSearch) - no API keys, no SerpApi.

  TinEye   - matches sorted oldest-first, each with the date TinEye first crawled it
  Yandex   - pages that show the same or a very similar picture
  Bing     - pages that include the picture
  Google Lens (scraped) - visual matches

Dates: TinEye's crawl dates, plus the publish date of each matching page (read with
the app's page reader). Every date means "online since at least ...".

These engines don't offer a free official API; PicImageSearch reads their public
pages, so an engine can stop working or refuse cloud servers at any time. The
tracer simply reports which engines answered. Used on demand, one picture at a time.
"""
import asyncio
from datetime import date
from pathlib import Path

ENGINES = ("tineye", "yandex", "bing", "google_lens")


def _items(engine: str, resp) -> list[dict]:
    out = []
    if engine == "bing":
        raw = list(getattr(resp, "pages_including", []) or []) + list(getattr(resp, "visual_search", []) or [])
    else:
        raw = list(getattr(resp, "raw", []) or [])
    for it in raw:
        out.append({
            "engine": engine,
            "url": getattr(it, "url", "") or "",
            "image_url": getattr(it, "image_url", "") or getattr(it, "thumbnail", "") or "",
            "site": getattr(it, "domain", "") or getattr(it, "source", "") or getattr(it, "site_name", "") or "",
            "title": (getattr(it, "title", "") or "")[:160],
            "crawl_date": getattr(it, "crawl_date", None),
        })
    return out


async def _one(engine: str, client, url: str | None, file: str | None, timeout: float):
    from PicImageSearch import Bing, GoogleLens, Tineye, Yandex
    try:
        if engine == "tineye":
            eng = Tineye(client=client)
            call = eng.search(url=url, file=file, sort="crawl_date", order="asc")
        elif engine == "yandex":
            call = Yandex(client=client).search(url=url, file=file)
        elif engine == "bing":
            call = Bing(client=client).search(url=url, file=file)
        else:
            call = GoogleLens(client=client, search_type="exact_matches").search(url=url, file=file)
        resp = await asyncio.wait_for(call, timeout)
        items = _items(engine, resp)
        return engine, {"status": "ok", "count": len(items)}, items
    except Exception as ex:   # engine changed its page, refused us, timed out...
        return engine, {"status": f"error: {ex.__class__.__name__}: {str(ex)[:120]}", "count": 0}, []


async def _trace(url, file, engines, timeout):
    from PicImageSearch import Network
    async with Network(timeout=timeout) as client:
        return await asyncio.gather(*[_one(e, client, url, file, timeout) for e in engines])


# Image-model similarity that counts as "the same design". Calibrated on GitHub (24 Nov 2026):
# the same product photographed elsewhere scored 0.92-0.94; the same brand's OLDER packaging
# scored ~0.88; unrelated look-alikes 0.6-0.8.
SAME_DESIGN_SIM = 0.92


def _thumbs(matches, folder: Path, limit: int):
    """Download small pictures of the matches so we can compare them with ours."""
    import hashlib
    import io
    from concurrent.futures import ThreadPoolExecutor

    import requests
    from PIL import Image
    folder.mkdir(parents=True, exist_ok=True)

    def get(m):
        u = m.get("image_url") or ""
        if not u.startswith("http"):
            return None
        p = folder / (hashlib.sha1(u.encode()).hexdigest()[:16] + ".jpg")
        if p.exists():
            return str(p)
        try:
            r = requests.get(u, timeout=8, headers={"User-Agent": "Mozilla/5.0 (compatible; TrendRadar/0.3)"})
            im = Image.open(io.BytesIO(r.content)).convert("RGB")
            im.thumbnail((384, 384))
            im.save(p, "JPEG", quality=85)
            return str(p)
        except Exception:
            return None
    with ThreadPoolExecutor(max_workers=8) as ex:
        return list(ex.map(get, matches[:limit]))


def trace(image_url: str | None = None, file_path: str | None = None, engines=ENGINES,
          timeout: float = 25, read_pages: int = 10, reader=None, embedder=None,
          compare: int = 40, min_sim: float | None = None) -> dict:
    """Returns {'earliest': iso date|None, 'earliest_match': {...}, 'engines': {...}, 'matches': [...]}

    With an embedder, each match's thumbnail is compared with our picture and only
    matches that look like the same design (similarity >= min_sim) count for the date."""
    import tempfile

    from freshness import PageReader, _to_date
    min_sim = SAME_DESIGN_SIM if min_sim is None else min_sim
    file = file_path if file_path and Path(file_path).exists() else None
    results = asyncio.run(_trace(None if file else image_url, file, engines, timeout))
    engines_info, matches = {}, []
    for engine, info, items in results:
        engines_info[engine] = info
        matches += items
    if file and image_url and engines_info.get("bing", {}).get("count", 0) == 0 and "bing" in engines:
        # Bing only accepts a link, not an upload
        _, info, items = asyncio.run(_trace(image_url, None, ("bing",), timeout))[0]
        engines_info["bing"] = info
        matches += items
    seen, uniq = set(), []
    for m in matches:
        key = m.get("url") or m.get("image_url")
        if key and key not in seen:
            seen.add(key)
            uniq.append(m)
    matches = uniq
    for m in matches:
        d = _to_date(m.get("crawl_date")) if m.get("crawl_date") else None
        m["date"], m["date_how"] = (d.isoformat(), "TinEye first crawled") if d else (None, None)
        m["similarity"] = None
    if embedder is not None and file and matches:
        paths = _thumbs(matches, Path(tempfile.gettempdir()) / "trend_radar_trace", compare)
        ok = [(m, p) for m, p in zip(matches, paths) if p]
        if ok:
            q = embedder.images([file])[0]
            sims = embedder.images([p for _, p in ok]) @ q
            for (m, _), sim in zip(ok, sims):
                m["similarity"] = round(float(sim), 3)
        same = [m for m in matches if m["similarity"] is not None and m["similarity"] >= min_sim]
        same.sort(key=lambda m: -m["similarity"])
    else:
        same = matches
    for m in matches:
        m["same_design"] = m in same
    # publish dates of the matching pages that have no date yet (a few, politely)
    undated = [m["url"] for m in same if not m["date"] and m.get("url", "").startswith("http")]
    undated = list(dict.fromkeys(undated))[:read_pages]
    if undated:
        reader = reader or PageReader()
        pages = reader.read_many(undated)
        for m in matches:
            p = pages.get(m.get("url"), {})
            if not m["date"] and p.get("date"):
                m["date"], m["date_how"] = p["date"].isoformat(), f"page {p.get('how')}"
    dated = sorted((m for m in same if m["date"]), key=lambda m: m["date"])
    rest = sorted((m for m in matches if m not in dated), key=lambda m: -(m["similarity"] or 0))
    return {"earliest": dated[0]["date"] if dated else None,
            "earliest_match": dated[0] if dated else None,
            "n_same_design": len(same), "n_matches": len(matches),
            "engines": engines_info, "matches": dated + rest,
            "checked": date.today().isoformat()}
