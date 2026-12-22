"""LAB: which idea generator writes better searches - Google Autocomplete or KeyBERT?

For each test topic, three sets of searches run on free Bing and are scored exactly
like the app's query board (on-target share x date weight):
  baseline     - the tuned phrasings in config.py
  autocomplete - Google Autocomplete suggestions (sources/suggest.py)
  keybert      - KeyBERT phrases from the titles of the baseline's best pictures
Also counts "new finds": on-target pictures the baseline didn't already find.
No SerpApi searches are used."""
import json
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

import analyze
import config
import freshness
import keyphrases
import pipeline
import query_board
from fetch import download_all
from sources import free_search, suggest

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
import sys
free_search.MIN_GAP_S = 6.0      # slow and steady: bursts make Bing answer with generic pictures
TESTS = [t.split("+") for t in (sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else os.environ.get(
    "LAB_TESTS", "Christmas+bottle")).split("|")]
PER_Q = int(os.environ.get("LAB_PER_QUERY", "25"))
N_NEW = int(os.environ.get("LAB_N_NEW", "5"))
emb_model = analyze.load_embedder(list(config.MODELS)[0])
mode = config.MODES[config.DEFAULT_MODE]
shop = pipeline._shop_filter(mode)
report = {"tests": [], "started": time.strftime("%F %T")}


def bing(queries, topic, obj):
    """Same free search as the app (shop filter, Bing-fallback detection and retry)."""
    st = dict(use_free=True, use_free_news=False, use_rss=False, max_per_query=PER_Q, period="m", extra=obj,
              mode=config.DEFAULT_MODE)
    cands, _, found = pipeline.collect_free(topic, queries, config.topic_keywords(topic, obj), st,
                                            lambda m: print("  ", m, flush=True))
    return cands, found


def process(cands, topic, folder):
    rows, _ = download_all(cands, folder)
    rows = freshness.assess(rows, topic, config.FRESH_WINDOW_DAYS, freshness.PageReader(), use_wayback=False)
    df = pd.DataFrame(rows).drop_duplicates("path").reset_index(drop=True)
    if df.empty:
        return df, np.zeros((0, 1))
    emb = emb_model.images(df["path"].tolist())
    df = analyze.score(df, emb, emb_model, config.topic_keywords(topic, ""), config.DEFAULT_MODE)
    return df, emb


def sheet(df, path, n=40, side=120):
    from PIL import Image, ImageDraw
    df = df.head(n)
    if df.empty:
        return
    cols = 8
    im = Image.new("RGB", (side * cols, (side + 14) * ((len(df) + cols - 1) // cols)), "white")
    d = ImageDraw.Draw(im)
    for i, (_, r) in enumerate(df.iterrows()):
        x, y = (i % cols) * side, (i // cols) * (side + 14)
        p = Image.open(r["path"]).convert("RGB")
        p.thumbnail((side, side))
        im.paste(p, (x, y + 14))
        d.text((x + 2, y), f"{r['freshness'][:5]} {str(r['query'])[-18:]}", fill="blue")
    im.save(path, quality=85)


for topic, obj in TESTS:
    objects = [obj] if obj else []
    year = config.topic_year(topic)
    tag = pipeline.slug(f"{topic}-{obj}")
    print(f"\n=== {topic} + {obj or '(topic only)'}", flush=True)
    t0 = time.time()
    base_q = config.expand_queries(topic, obj)
    sugg = suggest.ideas(topic, objects, year, limit=N_NEW * 2)
    auto_q = [s["text"] if any(ch.isdigit() for ch in s["text"]) else f"{s['text']} {year}" for s in sugg][:N_NEW]
    print("autocomplete:", sugg, flush=True)

    sets = {"baseline": base_q, "autocomplete": auto_q}
    c_base, f_base = bing(base_q, topic, obj)
    df_b, e_b = process(c_base, topic, Path("lab_img") / tag / "base")
    on_b = pipeline.on_target(df_b, e_b, emb_model, objects)
    best = df_b.assign(on=on_b)
    best = best[best["on"] & (best["freshness"] != "old")].sort_values("keep_score", ascending=False)
    t_kb = time.time()
    phrases = keyphrases.extract(best["title"].dropna().astype(str).head(30).tolist(), topic, objects,
                                 top_n=N_NEW)
    kb_s = round(time.time() - t_kb, 1)
    kb_q = [query_board.fill(f"{{t}} {ph} {{o}} {{y}}" if objects else f"{{t}} {ph} {{y}}", topic, obj, year)
            for ph in phrases]
    print("keybert:", phrases, flush=True)
    sets["keybert"] = kb_q

    res = {"topic": topic, "object": obj, "autocomplete_raw": sugg, "keybert_phrases": phrases,
           "keybert_seconds": kb_s, "queries": sets, "by_set": {}, "per_query": {}}
    frames = {"baseline": (df_b, e_b, on_b, f_base)}
    for name in ("autocomplete", "keybert"):
        if not sets[name]:
            frames[name] = (pd.DataFrame(), np.zeros((0, 1)), np.zeros(0, bool), {})
            continue
        c, f = bing(sets[name], topic, obj)
        d, e = process(c, topic, Path("lab_img") / tag / name)
        frames[name] = (d, e, pipeline.on_target(d, e, emb_model, objects), f)

    base_on = e_b[on_b] if len(e_b) and on_b.any() else np.zeros((0, e_b.shape[1] if e_b.ndim == 2 else 1))
    base_urls = set(df_b["image_url"]) if len(df_b) else set()
    for name, (d, e, on, f) in frames.items():
        qual = query_board.quality(d.to_dict("records"), f, on) if len(d) else {}
        res["per_query"][name] = qual
        n_found = sum(f.values())
        new = 0
        if name != "baseline" and len(d):
            for i in np.where(on)[0]:
                if d.loc[i, "image_url"] in base_urls:
                    continue
                if len(base_on) and float((base_on @ e[i]).max()) > 0.93:
                    continue
                new += 1
        res["by_set"][name] = {
            "searches": len(f), "results": n_found, "downloaded": len(d),
            "on_target": int(on.sum()) if len(d) else 0,
            "on_target_share": round(float(on.mean()), 3) if len(d) else 0,
            "dated_recent": int((d["freshness"] == "fresh").sum()) if len(d) else 0,
            "old": int((d["freshness"] == "old").sum()) if len(d) else 0,
            "avg_search_score": round(float(np.mean([v["q"] for v in qual.values()])), 3) if qual else 0,
            "best_search": max(qual.items(), key=lambda kv: kv[1]["q"])[0] if qual else None,
            "new_on_target_vs_baseline": new if name != "baseline" else None,
        }
        if len(d):
            sheet(d[on].sort_values("keep_score", ascending=False), OUT / f"{tag}_{name}.jpg")
    res["seconds"] = round(time.time() - t0)
    report["tests"].append(res)
    print(json.dumps(res["by_set"], indent=1), flush=True)
    (OUT / "lab_keywords.json").write_text(json.dumps(report, indent=1, default=str))

report["finished"] = time.strftime("%F %T")
(OUT / "lab_keywords.json").write_text(json.dumps(report, indent=1, default=str))
