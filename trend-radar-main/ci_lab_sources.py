"""LAB: which free sources answer properly right now?
- ddgs images: bing vs duckduckgo
- Bing News for brand searches
- design / trade sites' own search feeds (WordPress ?s=...&feed=rss2, Blogger /feeds/posts/default?q=)"""
import json
import time
from pathlib import Path

import feedparser
import requests

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"}
rep = {}


def ddgs_images(q, backend):
    from ddgs import DDGS
    try:
        r = DDGS().images(q, region="sg-en", safesearch="moderate", timelimit="month", max_results=30,
                          backend=backend)
        return [x.get("title", "") for x in r], ""
    except Exception as e:
        return [], repr(e)[:150]


for backend in ("bing", "duckduckgo"):
    for q in ["Christmas 2026 gift box design", "Hennessy Lunar New Year 2027", "Christmas limited edition bottle 2026"]:
        time.sleep(4)
        t, err = ddgs_images(q, backend)
        rep[f"images/{backend}/{q}"] = {"n": len(t), "err": err, "top": t[:5]}
        print(backend, q, len(t), err, t[:3], flush=True)

from ddgs import DDGS
for q in ["Hennessy Christmas 2026", "Lindt Christmas 2026", "Johnnie Walker Lunar New Year 2027",
          "Christmas 2026 limited edition gift box"]:
    time.sleep(4)
    try:
        r = DDGS().news(q, region="sg-en", safesearch="moderate", timelimit="m", max_results=15, backend="bing")
        rep[f"news/{q}"] = {"n": len(r), "top": [(x.get("date"), x.get("title"), x.get("url")) for x in r[:5]]}
    except Exception as e:
        rep[f"news/{q}"] = {"n": 0, "err": repr(e)[:150]}
    print("news", q, rep[f"news/{q}"].get("n"), rep[f"news/{q}"].get("top", [])[:2], flush=True)

SITES = {
    "thedieline.com": "https://thedieline.com/?s={q}&feed=rss2",
    "worldbranddesign.com": "https://worldbranddesign.com/?s={q}&feed=rss2",
    "lovelypackage.com": "https://lovelypackage.com/?s={q}&feed=rss2",
    "packagingoftheworld.com": "https://www.packagingoftheworld.com/feeds/posts/default?q={q}&alt=rss",
    "packagingoftheworld.com (wp)": "https://packagingoftheworld.com/?s={q}&feed=rss2",
    "moodiedavittreport.com": "https://www.moodiedavittreport.com/?s={q}&feed=rss2",
    "thespiritsbusiness.com": "https://www.thespiritsbusiness.com/?s={q}&feed=rss2",
    "packagingeurope.com": "https://packagingeurope.com/?s={q}&feed=rss2",
    "packagingnews.co.uk": "https://www.packagingnews.co.uk/?s={q}&feed=rss2",
    "designweek.co.uk": "https://www.designweek.co.uk/?s={q}&feed=rss2",
    "creativereview.co.uk": "https://www.creativereview.co.uk/?s={q}&feed=rss2",
    "bevnet.com": "https://www.bevnet.com/?s={q}&feed=rss2",
    "dezeen.com": "https://www.dezeen.com/?s={q}&feed=rss2",
    "designboom.com": "https://www.designboom.com/?s={q}&feed=rss2",
    "trendhunter.com": "https://www.trendhunter.com/rss?q={q}",
    "luxurylaunches.com": "https://luxurylaunches.com/?s={q}&feed=rss2",
    "drinksint.com": "https://drinksint.com/?s={q}&feed=rss2",
    "premiumbeautynews.com": "https://www.premiumbeautynews.com/?s={q}&feed=rss2",
    "cosmeticsbusiness.com": "https://cosmeticsbusiness.com/?s={q}&feed=rss2",
    "trbusiness.com": "https://www.trbusiness.com/?s={q}&feed=rss2",
    "the-spirits-business-holiday": "https://www.thespiritsbusiness.com/tag/christmas/feed/",
    "google-news-rss": "https://news.google.com/rss/search?q={q}&hl=en-SG&gl=SG&ceid=SG:en",
}
for name, url in SITES.items():
    for q in ("christmas", "christmas gift box", "lunar new year"):
        u = url.format(q=requests.utils.quote(q))
        try:
            r = requests.get(u, headers=UA, timeout=20)
            f = feedparser.parse(r.content)
            items = [(e.get("published", "")[:16], e.get("title", "")[:70]) for e in f.entries[:5]]
            rep[f"site/{name}/{q}"] = {"status": r.status_code, "n": len(f.entries), "ctype": r.headers.get("content-type"),
                                       "top": items}
        except Exception as e:
            rep[f"site/{name}/{q}"] = {"status": None, "n": 0, "err": repr(e)[:120]}
        d = rep[f"site/{name}/{q}"]
        print("site", name, q, d.get("status"), d.get("n"), d.get("top", [])[:2], flush=True)
        time.sleep(1)
(OUT / "sources_check.json").write_text(json.dumps(rep, indent=1, default=str))
