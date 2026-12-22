"""Offline self-test: no internet, no model download. Checks the plumbing works.
Run:  python selftest.py      (results are meaningless - fake embeddings)"""
import os
import random
import tempfile
from pathlib import Path

os.environ["TREND_RADAR_OFFLINE_TEST"] = "1"

from PIL import Image, ImageDraw  # noqa: E402

import analyze  # noqa: E402
import pipeline  # noqa: E402
from sources import Candidate  # noqa: E402

tmp = Path(tempfile.mkdtemp())
cands = []
random.seed(1)
for i in range(40):
    col = random.choice([(180, 20, 30), (20, 110, 50), (210, 180, 60), (20, 20, 20)])
    im = Image.new("RGB", (400, 600), (240, 240, 240))
    d = ImageDraw.Draw(im)
    for _ in range(6):
        x, y = random.randint(0, 350), random.randint(0, 550)
        d.ellipse([x, y, x + random.randint(30, 200), y + random.randint(30, 200)],
                  fill=tuple(random.randint(0, 255) for _ in range(3)))
    d.rectangle([random.randint(50, 150), 100, random.randint(200, 350), 520], fill=col)
    p = tmp / f"img{i}.jpg"
    im.save(p)
    cands.append(Candidate(source="google_images", query="test", image_url=f"file://{p}",
                           page_url=f"https://example.com/{i}", title=f"test {i}"))
cands.append(Candidate(source="google_images", query="test", image_url="file:///nope.jpg",
                       thumb_url="file:///nope2.jpg"))  # exercises the fallback path

s = dict(use_google=False, use_free=False, use_free_news=False, use_rss=False, extra_candidates=cands, mode="Product design", 
         model="SigLIP (general, best for products)")
emb = analyze.load_embedder("x")
rd = pipeline.run("Selftest Christmas", ["q1"], ["christmas"], s, emb)
df, e, blocked, meta = pipeline.load_run(rd)
_, themes = analyze.themes(df, e, emb)
print(f"OK: {len(df)} images kept after dedupe, {len(themes)} themes, {len(blocked)} blocked entries")
print("First theme:", themes[0]["name"], themes[0]["size"])
