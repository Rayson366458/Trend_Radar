"""LAB: why does Bing (via ddgs) sometimes return the same pictures for different searches?
Compares ddgs with direct calls to Bing's public image results page (fresh session each
search). Reports results, overlap between different searches, and topic mentions."""
import json
import re
import sys
import time
from html import unescape
from pathlib import Path

import requests

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
QUERIES = ["Christmas 2026 gift set design", "Christmas 2026 limited edition packaging",
           "Christmas 2026 packaging design", "Christmas limited edition bottle 2026",
           "Christmas 2026 bottle collaboration", "Lunar New Year 2027 gift box design"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
AGE = {"month": 44640, "year": 525600}


def via_ddgs(q, period):
    from ddgs import DDGS
    try:
        r = DDGS().images(q, region="sg-en", safesearch="moderate", timelimit=period, max_results=35,
                          backend="bing")
    except Exception as e:
        return [], repr(e)[:120]
    return [(x["image"], x.get("title", ""), x.get("url", "")) for x in r], ""


def _parse(html):
    out = []
    for m in re.findall(r'class="iusc"[^>]*?\sm="([^"]+)"', html) + re.findall(r'\sm="([^"]+)"[^>]*class="iusc"', html):
        try:
            d = json.loads(unescape(m))
        except Exception:
            continue
        if d.get("murl"):
            out.append((d["murl"], d.get("t", ""), d.get("purl", "")))
    seen, uniq = set(), []
    for o in out:
        if o[0] not in seen:
            seen.add(o[0])
            uniq.append(o)
    return uniq


def direct(q, period, endpoint):
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "en-SG,en;q=0.9"})
    params = {"q": q, "first": "1", "count": "35", "cw": "1177", "ch": "800", "setlang": "en", "cc": "SG"}
    if period:
        params["qft"] = f"+filterui:age-lt{AGE[period]}"
    if endpoint == "async":
        params.update({"async": "1", "mmasync": "1"})
        url = "https://www.bing.com/images/async"
    else:
        params.update({"form": "HDRSC3"})
        url = "https://www.bing.com/images/search"
    try:
        r = s.get(url, params=params, timeout=20)
        return _parse(r.text), "" if r.ok else f"HTTP {r.status_code}"
    except Exception as e:
        return [], repr(e)[:120]


MODES = {"ddgs": via_ddgs, "direct_async": lambda q, p: direct(q, p, "async"),
         "direct_page": lambda q, p: direct(q, p, "page")}
gap = float(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else 3.0
rep = {}
for rnd in (1, 2):
    for name, fn in MODES.items():
        sets, info = [], {}
        for q in QUERIES:
            time.sleep(gap)
            res, err = fn(q, "month")
            urls = {r[0] for r in res}
            words = q.lower().split()[:2]
            info[q] = {"n": len(res), "err": err,
                       "mention": sum(any(w in (t + u).lower() for w in words) for _, t, u in res),
                       "max_overlap_with_earlier": round(max([len(urls & p) / max(len(urls), 1) for p in sets],
                                                             default=0), 2),
                       "top": [t[:60] for _, t, _ in res[:3]]}
            sets.append(urls)
            print(rnd, name, q, info[q]["n"], info[q]["mention"], info[q]["max_overlap_with_earlier"], err,
                  flush=True)
        rep[f"round{rnd}_{name}"] = info
(OUT / "bing_modes.json").write_text(json.dumps(rep, indent=1))
