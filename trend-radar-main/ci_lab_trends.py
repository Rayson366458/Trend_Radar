"""LAB: what does Google Trends (via SerpApi) say is rising? Uses 1 SerpApi search per term."""
import json
import os
import sys
from pathlib import Path

from sources import trends

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
terms = (sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else "christmas bottle").split("|")
rep = {}
for term in terms:
    try:
        r = trends.rising(term, os.environ["SERPAPI_KEY"])
    except Exception as e:
        r = {"error": str(e)}
    rep[term] = r
    print(term, json.dumps(r, indent=1)[:3000], flush=True)
(OUT / "trends.json").write_text(json.dumps(rep, indent=1))
