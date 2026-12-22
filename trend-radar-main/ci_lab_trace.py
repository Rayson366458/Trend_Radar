"""LAB: do PicImageSearch's free engines answer from a cloud server, and do their
dates make sense? Uses design-feed pictures whose publish date we already know."""
import json
import time
from pathlib import Path

import analyze
import config
import origin
from fetch import download_all
from sources import rss_feeds

OUT = Path("ci_out"); OUT.mkdir(exist_ok=True)
feeds = config.MODES[config.DEFAULT_MODE]["feeds"][:5]
cands, _ = rss_feeds.fetch(feeds, [""], days=120, log=print)
seen, picked = set(), []
for c in cands:                      # one picture per article, varied sites
    if c.page_url not in seen:
        seen.add(c.page_url)
        picked.append(c)
picked = picked[:6]
rows, _ = download_all(picked, Path("lab_trace_imgs"))
emb = analyze.load_embedder(list(config.MODELS)[0])
report = {"cases": []}
for r in rows:
    for mode in ("file",):
        t = time.time()
        res = origin.trace(image_url=r["image_url"], file_path=r["path"], embedder=emb, min_sim=0.0,
                           read_pages=25)
        report["cases"].append({
            "mode": mode, "title": r["title"][:90], "site": r["site"], "feed_date": r.get("published"),
            "seconds": round(time.time() - t, 1), "engines": res["engines"], "earliest": res["earliest"],
            "earliest_match": res["earliest_match"],
            "sample": [{k: m.get(k) for k in ("engine", "similarity", "site", "date", "title", "url")}
                       for m in sorted(res["matches"], key=lambda m: -(m["similarity"] or 0))[:25]],
        })
        print(json.dumps(report["cases"][-1], default=str)[:700], flush=True)
ok = {}
for c in report["cases"]:
    for e, info in c["engines"].items():
        ok.setdefault(f"{e}/{c['mode']}", []).append(info["status"] == "ok" and info["count"] > 0)
report["engine_success_rate"] = {k: f"{sum(v)}/{len(v)}" for k, v in ok.items()}
(OUT / "lab_trace.json").write_text(json.dumps(report, indent=2, default=str))
print(json.dumps(report["engine_success_rate"], indent=1))
