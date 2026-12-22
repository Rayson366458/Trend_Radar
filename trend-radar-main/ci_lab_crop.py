"""LAB: crop pictures to the product with OWL-ViT. Sheet: original with the box drawn | crop."""
import resource
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

import config
import crop
import freshness
import pipeline

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
topic, obj = (sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else "Christmas+bottle").split("+")
qs = config.expand_queries(topic, obj)[:3]
st = dict(use_free=True, use_free_news=True, use_rss=False, max_per_query=20, period="m", extra=obj,
          mode=config.DEFAULT_MODE)
cands, _, _ = pipeline.collect_free(topic, qs, config.topic_keywords(topic, obj), st, print)
rows, _ = pipeline._download(cands, Path("lab_img"), freshness.PageReader(), print)
paths = [r["path"] for r in rows][:40]
t = time.time()
boxes = crop.crop_all(paths, [obj], log=print)
dt = time.time() - t
print(f"cropped {len(boxes)} of {len(paths)} in {dt:.0f}s ({dt / max(len(paths), 1):.2f}s each); "
      f"peak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB", flush=True)
side, cols = 160, 4
sheet = Image.new("RGB", (cols * side * 2, ((len(paths) + cols - 1) // cols) * side), "white")
for i, p in enumerate(paths):
    im = Image.open(p).convert("RGB")
    b = boxes.get(p)
    a = im.copy()
    if b:
        x0, y0, x1, y1 = map(float, b.split(","))
        ImageDraw.Draw(a).rectangle([x0 * im.width, y0 * im.height, x1 * im.width, y1 * im.height],
                                    outline="red", width=max(3, im.width // 100))
    c = crop.apply(im, b)
    for j, x in enumerate((a, c)):
        x.thumbnail((side, side))
        sheet.paste(x, ((i % cols) * side * 2 + j * side, (i // cols) * side))
sheet.save(OUT / "crop_sheet.jpg", quality=85)
