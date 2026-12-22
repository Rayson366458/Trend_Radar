"""LAB: DuckDuckGo images via ddgs with the right time filter letters."""
import time
from ddgs import DDGS
for q in ["Christmas 2026 gift box design", "Hennessy Lunar New Year 2027", "Christmas limited edition bottle 2026",
          "Lindt Christmas 2026 gift box", "Christmas 2026 packaging design"]:
    for tl in ("m", "y", None):
        time.sleep(4)
        try:
            r = DDGS().images(q, region="sg-en", safesearch="moderate", timelimit=tl, max_results=40,
                              backend="duckduckgo")
            print("ddg", tl, q, len(r), [x.get("title", "")[:60] for x in r[:3]], flush=True)
        except Exception as e:
            print("ddg", tl, q, "ERR", repr(e)[:150], flush=True)
