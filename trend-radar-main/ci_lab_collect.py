"""LAB: run the app's free collection step and print what Bing returned per search."""
import sys
from collections import Counter

import config
import pipeline
import query_board
from sources import suggest

topic, obj = (sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else "Christmas+").split("+")
objs = config.extra_terms(obj)
plan = query_board.plan(topic, obj, query_board.empty(), {}, suggest.ideas(topic, objs, config.topic_year(topic)))
qs = [p["query"] for p in plan]
st = dict(use_free=True, use_free_news=True, use_rss=False, max_per_query=30, period="m", extra=obj,
          mode=config.DEFAULT_MODE)
cands, probs, found = pipeline.collect_free(topic, qs, config.topic_keywords(topic, obj), st, print)
print("FOUND", found)
by_q = Counter(c.query for c in cands)
for q in qs:
    titles = [c.title[:60] for c in cands if c.query == q][:4]
    print("##", q, by_q.get(q, 0), titles)
