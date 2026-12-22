"""LAB: run the inspiration sources as the app would, for a topic. SerpApi: Pinterest search (1)
+ Google on sites where Bing found little (capped by LAB_SITES_GOOGLE, default 2)."""
import io
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import requests
from PIL import Image, ImageDraw

import config
import pipeline
from sources import inspiration

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
topic, obj = (sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else "Bath gift set+").split("+")
rep = {"feeds": {}}
for acct in ["thedieline", "lovelypackage", "packagingoftheworld", "pentawards", "worldbranddesign",
             "dielinepackaging", "packagingdesign", "behance", "designboom", "wallpapermag", "sephora",
             "glossier", "aesop"]:
    url = f"https://www.pinterest.com/{acct}/feed.rss"
    try:
        n = len(inspiration.pinterest_feed(url, []))
    except Exception as e:
        n = f"error {e}"
    rep["feeds"][acct] = n
    print("feed", acct, n, flush=True)
good_feeds = [f"https://www.pinterest.com/{a}/feed.rss" for a, n in rep["feeds"].items() if isinstance(n, int) and n > 0]
s = dict(extra=obj, use_huaban=True, shops=pipeline.DEFAULT_SHOPS, pinterest_feeds=good_feeds,
         sites=pipeline.DEFAULT_SITES, serpapi_key=os.environ.get("SERPAPI_KEY", ""),
         use_pinterest_search=True, sites_google=True, sites_google_max=int(os.environ.get("LAB_SITES_GOOGLE", "2")),
         gl="sg")
kw = config.topic_keywords(topic, obj)
cands, probs, counts = pipeline.collect_inspiration(topic, kw, s, print)
s["_site_counts"] = counts
paid_c, paid, reused = pipeline.collect_inspiration_paid(topic, s, print, None)
cands += paid_c
rep["serpapi_used"] = paid
by = defaultdict(list)
for c in cands:
    by[pipeline.origin_of(c.source, c.query)].append(c)
rep["by_origin"] = {k: len(v) for k, v in by.items()}
rep["examples"] = {k: [(c.title[:60], c.published, c.page_url[:80]) for c in v[:4]] for k, v in by.items()}
print(json.dumps(rep, indent=1, ensure_ascii=False, default=str), flush=True)
UA = {"User-Agent": inspiration.UA["User-Agent"]}
for k, v in by.items():
    ims = []
    for c in v[:24]:
        try:
            ref = next((r for d, r in {"huaban": "https://huaban.com/", "pinimg": "https://www.pinterest.com/"}.items()
                        if d in c.image_url), "")
            im = Image.open(io.BytesIO(requests.get(c.image_url, headers={**UA, "Referer": ref}, timeout=20).content))
            im = im.convert("RGB")
            im.thumbnail((150, 150))
            ims.append((im, (c.published or "?")[:7]))
        except Exception:
            pass
    if ims:
        sh = Image.new("RGB", (8 * 150, ((len(ims) + 7) // 8) * 164), "white")
        d = ImageDraw.Draw(sh)
        for i, (im, lab) in enumerate(ims):
            sh.paste(im, ((i % 8) * 150, (i // 8) * 164 + 14))
            d.text(((i % 8) * 150 + 2, (i // 8) * 164), lab, fill="blue")
        sh.save(OUT / f"src_{pipeline.slug(k)}.jpg", quality=85)
(OUT / "insp_run.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False, default=str))
