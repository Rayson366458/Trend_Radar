"""LAB: which search phrasing finds the most recent, on-target pictures of an object
(e.g. Christmas + bottle)? Free engines (ddgs: DuckDuckGo / Bing images & news) do the
bulk; SerpApi is used for a small comparison only (LAB_SERPAPI_QUERIES, default 2)."""
import json
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

import analyze
import config
import freshness
from fetch import download_all
from sources.base import Candidate

OUT = Path("ci_out"); OUT.mkdir(exist_ok=True)
TOPIC = os.environ.get("LAB_TOPIC", "Christmas")
OBJ = os.environ.get("LAB_OBJECT", "bottle")
Y = config.topic_year(TOPIC)
CUR = config.CURATED
CANDIDATES = {
    "A curated: {t} {o} packaging design {y}": "{t} {o} packaging design {y} {cur}",
    "B {t} {o} packaging design {y}": "{t} {o} packaging design {y}",
    "C {t} limited edition {o} {y}": "{t} limited edition {o} {y}",
    "D {o} {t} edition {y}": "{o} {t} edition {y}",
    "E {t} {y} {o} label design": "{t} {y} {o} label design",
    "F {t} {o} design behance": "{t} {o} design site:behance.net",
    "G holiday {o} design {y}": "holiday {o} design {y}",
    "H {t} gift {o} {y}": "{t} gift {o} {y}",
    "I {t} {o} {y} launch": "{t} {o} {y} launch",
    "J {t} {o} dieline": "{t} {o} site:thedieline.com",
    "K {t} {y} {o} collaboration": "{t} {y} {o} collaboration",
    "L {t} special edition {o}": "{t} special edition {o}",
    "M festive {o} packaging {y}": "festive {o} packaging {y}",
    "N {t} {o} packaging world": "{t} {o} site:packagingoftheworld.com",
}
emb_model = analyze.load_embedder(list(config.MODELS)[0])
report = {"topic": TOPIC, "object": OBJ, "engines": {}, "templates": []}


def ddg_images(q, backend, timelimit):
    from ddgs import DDGS
    res = DDGS().images(q, region="sg-en", safesearch="moderate", timelimit=timelimit,
                        max_results=30, backend=backend)
    return [Candidate(source=f"ddgs:{backend}", query=q, image_url=r.get("image", ""),
                      thumb_url=r.get("thumbnail", ""), page_url=r.get("url", ""), title=r.get("title", ""),
                      extra={"site": r.get("source", "")}) for r in res if r.get("image")]


def evaluate(name, cands, folder):
    t = time.time()
    rows, blocked = download_all(cands[:30], Path("lab_q") / folder)
    if not rows:
        return {"name": name, "n_found": len(cands), "n_images": 0}
    rows = freshness.assess(rows, TOPIC, config.FRESH_WINDOW_DAYS, use_wayback=False)
    df = pd.DataFrame(rows).drop_duplicates("path").reset_index(drop=True)
    e = emb_model.images(df["path"].tolist())
    df = analyze.score(df, e, emb_model, config.topic_keywords(TOPIC, OBJ))
    df["obj"] = analyze.object_score(e, emb_model, OBJ) if OBJ else 1.0
    on = (df["keep_score"] >= 0.5) & (df["obj"] >= 0.5)
    good = on & (df["freshness"] != "old")
    return {"name": name, "n_found": len(cands), "n_images": len(df),
            "on_target": round(float(on.mean()), 2), "object_rate": round(float((df["obj"] >= 0.5).mean()), 2),
            "fresh": int((df["freshness"] == "fresh").sum()), "old": int((df["freshness"] == "old").sum()),
            "good": int(good.sum()), "good_fresh": int((on & (df["freshness"] == "fresh")).sum()),
            "paths_good": df.loc[good, "path"].tolist()[:8], "seconds": round(time.time() - t, 1),
            "emb_good": e[good.to_numpy()]}


OBJECT_SET = {
    "C limited edition": "{t} limited edition {o} {y}",
    "E label design": "{t} {y} {o} label design",
    "L special edition": "{t} special edition {o} {y}",
    "G festive design": "festive {o} design {y} {t}",
    "I launch": "{t} {o} {y} launch",
    "K collaboration": "{t} {y} {o} collaboration",
    "F behance": "{t} {o} design site:behance.net",
    "N packaging world": "{t} {o} site:packagingoftheworld.com",
}
TOPIC_SET = {
    "T1 limited edition packaging": "{t} {y} limited edition packaging",
    "T2 packaging design": "{t} {y} packaging design",
    "T3 behance": "{t} packaging design site:behance.net",
    "T4 dieline": "{t} {y} site:thedieline.com",
    "T5 packaging world": "{t} site:packagingoftheworld.com",
    "T6 special edition": "{t} {y} special edition packaging",
    "T7 gift set": "{t} {y} gift set design",
    "T9 collection": "{t} {y} collection packaging",
    "T10 collaboration": "{t} {y} brand collaboration packaging",
    "T11 label design": "{t} {y} label design",
}
STUDIES = [("Lunar New Year", "gift box", OBJECT_SET), ("Christmas", "", TOPIC_SET)]
report["studies"] = []


def bing_images(q, timelimit):
    from ddgs import DDGS
    res = DDGS().images(q, region="sg-en", safesearch="moderate", timelimit=timelimit, max_results=30,
                        backend="bing")
    return [Candidate(source="bing", query=q, image_url=r.get("image", ""), thumb_url=r.get("thumbnail", ""),
                      page_url=r.get("url", ""), title=r.get("title", ""), extra={"site": r.get("source", "")})
            for r in res if r.get("image")]


for topic, obj, tset in STUDIES:
    TOPIC, OBJ = topic, obj
    Y = config.topic_year(topic)
    for tl in ("month", "year"):
        study = {"topic": topic, "object": obj, "timelimit": tl, "templates": []}
        goods = []
        for name, tpl in tset.items():
            q = " ".join(tpl.format(t=topic, o=obj, y=Y).split())
            try:
                res = evaluate(name, bing_images(q, tl), f"{len(report['studies'])}_{len(study['templates'])}")
            except Exception as ex:
                res = {"name": name, "error": repr(ex)[:200]}
            res["query"] = q
            if "emb_good" in res:
                goods.append((name, res.pop("emb_good")))
            study["templates"].append(res)
            print(topic, obj, tl, json.dumps({k: v for k, v in res.items() if k != "paths_good"}), flush=True)
            time.sleep(1.5)
        for name, eg in goods:
            others = [g for n, g in goods if n != name and len(g)]
            if len(eg) and others:
                o = np.concatenate(others)
                uniq = int(((eg @ o.T).max(axis=1) < 0.93).sum())
            else:
                uniq = len(eg)
            next(t for t in study["templates"] if t["name"] == name)["unique_good"] = uniq
        report["studies"].append(study)
report["templates"], report["serpapi"] = [t for s_ in report["studies"] for t in s_["templates"]], []

# 4. free news search
try:
    from ddgs import DDGS
    news = DDGS().news("Lunar New Year 2027 limited edition gift box", region="sg-en", timelimit="m",
                       max_results=25, backend="bing")
    report["news"] = {"n": len(news), "sample": [{k: n.get(k) for k in ("date", "title", "source", "image")} for n in news[:6]]}
except Exception as ex:
    report["news"] = {"error": repr(ex)[:300]}

# contact sheet of each template's good pictures
from PIL import Image, ImageDraw  # noqa: E402
rows = [dict(t, name=f"{st_['topic'][:5]} {st_['timelimit'][0]} {t['name']}") for st_ in report["studies"]
        for t in st_["templates"] if t.get("paths_good")]
side = 110
sheet = Image.new("RGB", (side * 9, (side + 4) * max(1, len(rows))), "white")
d = ImageDraw.Draw(sheet)
for i, t in enumerate(rows):
    d.text((2, i * (side + 4) + 4), (t["name"][:18] + f"\n good {t.get('good')} f{t.get('good_fresh')}\n on {t.get('on_target')}"), fill="black")
    for j, p in enumerate(t["paths_good"][:8]):
        im = Image.open(p).convert("RGB"); im.thumbnail((side, side))
        sheet.paste(im, ((j + 1) * side, i * (side + 4)))
sheet.save(OUT / "lab_queries.jpg", quality=85)
(OUT / "lab_queries.json").write_text(json.dumps(report, indent=1, default=str))
