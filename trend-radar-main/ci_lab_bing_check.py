"""LAB: is free Bing (ddgs) answering properly right now? Raw results for a few searches,
plus Google Autocomplete for the same topic. No SerpApi."""
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path

import config
import pipeline
from sources import free_search, suggest

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
topic, obj = (sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else "Christmas+bottle").split("+")
rep = {"ddgs": version("ddgs"), "topic": topic, "object": obj, "searches": {}}
queries = config.expand_queries(topic, obj)[:5]
words = config.topic_keywords(topic, "")
for q in queries:
    row = {}
    for period in ("m", "y"):
        t = time.time()
        try:
            got = free_search.images(q, period, max_results=50)
            err = ""
        except Exception as e:
            got, err = [], repr(e)
        rel = sum(any(w in f"{c.title} {c.page_url}".lower() for w in words) for c in got)
        row[period] = {"n": len(got), "error": err, "mention_topic": rel, "s": round(time.time() - t, 1),
                       "sample": [f"{c.title[:70]} | {c.page_url[:90]}" for c in got[:8]]}
    rep["searches"][q] = row
    print(q, {p: (v["n"], v["mention_topic"], v["error"][:80]) for p, v in row.items()}, flush=True)
rep["autocomplete_raw"] = {s: suggest.suggest(s) for s in suggest.seeds(topic, [obj] if obj else [],
                                                                        config.topic_year(topic))[:3]}
rep["autocomplete_ideas"] = suggest.ideas(topic, [obj] if obj else [], config.topic_year(topic))
st = dict(use_free=True, use_free_news=False, use_rss=False, max_per_query=30, period="m", extra=obj,
          mode=config.DEFAULT_MODE)
cands, probs, found = pipeline.collect_free(topic, config.expand_queries(topic, obj), words + [obj], st, print)
rep["collect_free"] = {"found": found, "problems": probs, "n": len(cands)}
(OUT / "bing_check.json").write_text(json.dumps(rep, indent=1))
print(json.dumps(rep["collect_free"], indent=1))
