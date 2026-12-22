"""LAB: can the friend's suggested sites be read from a cloud server, and what do their
robots.txt files allow? No logins, no CAPTCHA solving - just one polite request per URL."""
import json
import re
import time
from pathlib import Path
from urllib.parse import quote

import feedparser
import requests

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36", "Accept-Language": "en-SG,en;q=0.9,zh;q=0.8"}
Q = "bath gift set"
QZ = "沐浴礼盒"          # bath gift box, for the Chinese sites
SITES = {
    "pinterest": ["https://www.pinterest.com/robots.txt", f"https://www.pinterest.com/search/pins/?q={quote(Q)}",
                  "https://www.pinterest.com/pinterest/official-news.rss",
                  f"https://www.pinterest.com/resource/BaseSearchResource/get/?data=" +
                  quote(json.dumps({"options": {"query": Q, "scope": "pins"}}))],
    "alibaba": ["https://www.alibaba.com/robots.txt",
                f"https://www.alibaba.com/trade/search?SearchText={quote(Q)}"],
    "huaban": ["https://huaban.com/robots.txt", f"https://huaban.com/search?q={quote(QZ)}",
               f"https://api.huaban.com/search?q={quote(QZ)}&sort=all&per_page=20&page=1",
               f"https://huaban.com/v3/search/file?text={quote(QZ)}&sort=all&limit=20&page=1"],
    "gtn9": ["https://www.gtn9.com/robots.txt", "https://www.gtn9.com/index.aspx",
             f"https://www.gtn9.com/search.aspx?key={quote(QZ)}"],
    "momoparty": ["https://www.momoparty.com/robots.txt", "https://www.momoparty.com/",
                  f"https://www.momoparty.com/search?q={quote(Q)}",
                  f"https://www.momoparty.com/search?q={quote(Q)}&view=json"],
    "etsy": ["https://www.etsy.com/robots.txt", f"https://www.etsy.com/search?q={quote(Q)}"],
    "curiousdisplay": ["https://curiousdisplay.com/robots.txt", "https://curiousdisplay.com/",
                       "https://curiousdisplay.com/feed/", f"https://curiousdisplay.com/?s={quote('bath')}&feed=rss2"],
}
BLOCK = re.compile(r"captcha|are you a robot|access denied|unusual traffic|verify you are human|"
                   r"punish|slide to verify|datadome|cf-chl|challenge-platform|log in to see|sign up to see", re.I)
rep = {}
for site, urls in SITES.items():
    rep[site] = []
    for u in urls:
        time.sleep(2)
        try:
            r = requests.get(u, headers=UA, timeout=25, allow_redirects=True)
            body = r.text[:400000]
            info = {"url": u, "status": r.status_code, "final": r.url, "bytes": len(r.content),
                    "ctype": r.headers.get("content-type", "")[:40],
                    "blocked_signs": sorted(set(m.lower() for m in BLOCK.findall(body)))[:6],
                    "img_tags": len(re.findall(r"<img\b", body)),
                    "jpg_urls": len(set(re.findall(r"https?://[^\"' ]+\.(?:jpe?g|png|webp)", body)))}
            if u.endswith("robots.txt"):
                info["robots"] = [l for l in body.splitlines()
                                  if re.match(r"\s*(user-agent|disallow|allow)\s*:", l, re.I)][:40]
            if "rss" in u or "feed" in u:
                f = feedparser.parse(r.content)
                info["feed_items"] = len(f.entries)
                info["feed_top"] = [e.get("title", "")[:60] for e in f.entries[:3]]
            if "json" in info["ctype"]:
                info["json_head"] = body[:300]
        except Exception as e:
            info = {"url": u, "error": repr(e)[:150]}
        rep[site].append(info)
        print(site, {k: v for k, v in info.items() if k not in ("robots",)}, flush=True)
(OUT / "sites_check.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
