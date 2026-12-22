"""Real end-to-end check, run by GitHub Actions on every code change.

GitHub's servers have open internet, unlike Claude's build workspace, so this
tests the real model download, magazine feeds and (if the SERPAPI_KEY secret
is set) a small Google search. Results go to ci_out/ and are published to the
`ci-reports` branch so Claude can read them.

Searches with free Bing by default; uses at most SMOKE_GOOGLE_QUERIES SerpApi
searches per run (default 0 = none).
"""
import json
import os
import platform
import resource
import sys
import time
import traceback
from pathlib import Path

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
report = {"ok": False, "steps": [], "python": sys.version.split()[0], "platform": platform.platform()}
t0 = time.time()


def step(name, **info):
    info = {"step": name, "t": round(time.time() - t0, 1),
            "peak_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024), **info}
    report["steps"].append(info)
    print(json.dumps(info), flush=True)


def contact_sheet(tlist, kdf, path, per_theme=6, side=160):
    from PIL import Image, ImageDraw
    rows = tlist[:8]
    if not rows:
        return
    sheet = Image.new("RGB", (side * per_theme, (side + 22) * len(rows)), "white")
    d = ImageDraw.Draw(sheet)
    for r, t in enumerate(rows):
        y = r * (side + 22)
        d.text((4, y + 4), f"{r + 1}. {t['name']} ({t['size']})"[:110], fill="black")
        for c, p in enumerate(t["rep_paths"][:per_theme]):
            im = Image.open(p).convert("RGB")
            im.thumbnail((side, side))
            sheet.paste(im, (c * side, y + 22))
    sheet.save(path, quality=85)


def kept_sheet(kdf, path, n=48, side=120):
    from PIL import Image, ImageDraw
    k = kdf.sample(min(n, len(kdf)), random_state=0) if len(kdf) > n else kdf
    if k.empty:
        return
    cols = 8
    sheet = Image.new("RGB", (side * cols, (side + 14) * ((len(k) + cols - 1) // cols)), "white")
    d = ImageDraw.Draw(sheet)
    for i, (_, r) in enumerate(k.iterrows()):
        x, y = (i % cols) * side, (i // cols) * (side + 14)
        im = Image.open(r["path"]).convert("RGB")
        im.thumbnail((side, side))
        sheet.paste(im, (x, y + 14))
        tag = "C" if r.get("scope") == "curated" else "F" if r.get("scope") == "feed" else "W"
        fr = {"fresh": "NEW", "unknown": "?", "old": "OLD"}.get(r.get("freshness"), "?")
        when = str(r.get("fresh_date"))[:7] if isinstance(r.get("fresh_date"), str) else ""
        d.text((x + 2, y), f"{tag} {fr} {when} {str(r.get('site', ''))[:10]}", fill="blue")
    sheet.save(path, quality=85)


def rejected_sheet(rej, path, n=40, side=120):
    from PIL import Image, ImageDraw
    rej = rej.head(n)
    if rej.empty:
        return
    cols = 8
    sheet = Image.new("RGB", (side * cols, (side + 14) * ((len(rej) + cols - 1) // cols)), "white")
    d = ImageDraw.Draw(sheet)
    for i, (_, r) in enumerate(rej.iterrows()):
        x, y = (i % cols) * side, (i // cols) * (side + 14)
        im = Image.open(r["path"]).convert("RGB")
        im.thumbnail((side, side))
        sheet.paste(im, (x, y + 14))
        d.text((x + 2, y), str(r["why"]).replace("off-target (looks like ", "")[:22], fill="red")
    sheet.save(path, quality=85)


try:
    import importlib.metadata as md
    report["versions"] = {p: md.version(p) for p in
                          ("onnxruntime", "tokenizers", "huggingface_hub", "streamlit", "numpy", "pandas")}
    step("imports")

    import numpy as np

    import analyze
    import config
    import pipeline
    from sources import rss_feeds

    from sources import serpapi_images

    topics = [t.strip() for t in os.environ.get("SMOKE_TOPICS", "Christmas").split("|") if t.strip()]
    extra = os.environ.get("SMOKE_EXTRA", "")
    mode = config.DEFAULT_MODE
    M = config.MODES[mode]
    model_label = os.environ.get("SMOKE_MODEL") or M["model"]
    report.update(topics=topics, extra=extra, model=model_label,
                  cpu_count=os.cpu_count())

    key = os.environ.get("SERPAPI_KEY", "")
    if key:   # the same live call the app's sidebar makes (free, no search used)
        acct = serpapi_images.account_info(key)
        report["serpapi_account_before"] = {k: v for k, v in acct.items()
                                            if k not in ("api_key", "account_email", "account_id")}

    emb = analyze.load_embedder(model_label)
    step("model_loaded", model=model_label)

    feeds = {}
    for f in M["feeds"]:
        c, probs = rss_feeds.fetch([f], config.topic_keywords(topics[0], extra), days=60, log=lambda *_: None)
        feeds[f] = {"matching_images": len(c), "problem": probs[0]["reason"] if probs else None}
    report["feeds"] = feeds
    step("feeds_checked", working=sum(1 for v in feeds.values() if not v["problem"]))

    nq = int(os.environ.get("SMOKE_GOOGLE_QUERIES", "0"))
    thr, pct = float(os.environ.get("SMOKE_THR", "0.5")), config.DEFAULT_TOPIC_KEEP_PCT
    report["per_topic"] = {}
    first_rd = None
    for topic in topics:
        keywords = config.topic_keywords(topic, extra)
        queries = config.expand_queries(topic, extra, mode)
        use_news = bool(key) and nq > 0 and os.environ.get("SMOKE_NEWS", "0") == "1"
        s = dict(use_free=True, use_free_news=True, use_google=bool(key) and nq > 0, google_max=nq,
                 use_trends=bool(key) and nq > 0,
                 use_inspiration=os.environ.get("SMOKE_INSPIRATION", "1") == "1",
                 pinterest_feeds=pipeline.DEFAULT_PIN_FEEDS, use_pinterest_search=bool(key) and nq > 0,
                 sites_google=bool(key) and nq > 0, sites_google_max=3,
                 use_news=use_news, use_rss=True,
                 serpapi_key=key, period="m", gl="sg", pages=1, max_per_query=30,
                 rss_days=60, extra=extra, fresh_days=config.FRESH_WINDOW_DAYS, news_days=60,
                 feeds=[f for f, v in feeds.items() if not v["problem"]], model=model_label, mode=mode)
        bing_log = []

        def plog(m):
            print(m, flush=True)
            if m.startswith(("Bing", "Search score", "Google", "KeyBERT", "(KeyBERT", "Brands", "Design-site",
                             "Huaban", "Shop", "Pinterest", "Source")):
                bing_log.append(m)
        import query_board
        import storage as _st
        smoke_store = (_st.GitHubStore(os.environ["GITHUB_TOKEN"], config.CURATOR_REPO)
                       if os.environ.get("GITHUB_TOKEN") else None)
        from sources import suggest
        t_s = time.time()
        sugg = suggest.ideas(topic, config.extra_terms(extra), config.topic_year(topic))
        planned = query_board.plan(topic, extra, query_board.empty(), {}, sugg, n=10, n_new=2, n_brands=3)
        queries = [p["query"] for p in planned]
        report.setdefault("planning", {})[topic] = {"autocomplete": sugg, "seconds": round(time.time() - t_s, 1),
                                                    "plan": planned}
        rd = pipeline.run(topic, queries, keywords, s, emb, log=plog, store=smoke_store, plan=planned)
        first_rd = first_rd or rd
        df, e, blocked, meta = pipeline.load_run(rd)
        sl = pipeline.slug(topic)
        objs = config.extra_terms(extra)
        obj_info = {}
        if objs:   # the app's "only pictures that show the extra keyword" filter
            best = np.max([analyze.object_score(e, emb, o) for o in objs], axis=0)
            df["object_score"] = best
            on = best >= 0.5
            off = df[~on].copy()
            off["why"] = [f"no {objs[0]} {v:.2f}" for v in best[~on]]
            rejected_sheet(off, OUT / f"off_object_{sl}.jpg")
            obj_info = {"objects": objs, "shows_object": int(on.sum()), "doesnt": int((~on).sum()),
                        "share_on_object": round(float(on.mean()), 3),
                        "by_query_on_object": df.assign(on=on).groupby("query")["on"].agg(["sum", "count"])
                        .astype(int).to_dict("index") if "query" in df else {}}
            df, e = df[on].reset_index(drop=True), e[on]
        vis = (df["freshness"] != "old").to_numpy()          # app default: fresh + date unknown
        kdf, tlist, rej = analyze.apply_filters(df[vis].reset_index(drop=True), e[vis], emb, thr, pct, None, mode)
        old = df[~vis].copy()
        old["why"] = old["fresh_why"]
        rejected_sheet(old, OUT / f"outdated_{sl}.jpg")
        sl = pipeline.slug(topic)
        contact_sheet(tlist, kdf, OUT / f"themes_{sl}.jpg")
        rejected_sheet(rej, OUT / f"filtered_{sl}.jpg")
        kept_sheet(kdf, OUT / f"kept_{sl}.jpg")
        report["per_topic"][topic] = {
            "queries": queries, "searches_used": meta.get("serpapi_searches"),
            "serpapi_reused": meta.get("serpapi_reused"), "google_queries": meta.get("google_queries"),
            "google_scores": meta.get("google_scores"), "trends": meta.get("trends"),
            "by_origin": meta.get("by_origin"),
            "crop_boxes": int((df.get("crop_box", "") != "").sum()) if "crop_box" in df else None,
            "query_scores": meta.get("query_scores"), "keybert_phrases": meta.get("keybert_phrases"),
            "board_note": meta.get("board_note"),
            "bing_log": bing_log, "object_gate": obj_info,
            "fresh_on_object": df["freshness"].value_counts().to_dict(),
            "counts": {"downloaded_after_dedupe": len(df), "kept": len(kdf), "filtered_out": len(rej),
                       "blocked_or_failed": len(blocked), "themes": len(tlist)},
            "by_source": df["source"].value_counts().to_dict(),
            "freshness_all": df["freshness"].value_counts().to_dict(),
            "date_source": df["date_source"].value_counts().to_dict() if "date_source" in df else {},
            "wayback_status": df["wayback"].fillna("").str.replace(r" \d{4}-\d\d-\d\d", "", regex=True)
            .value_counts().to_dict() if "wayback" in df else {},
            "wayback_examples": df[df.get("date_source") == "wayback"][["title", "site", "fresh_date", "freshness"]]
            .head(10).to_dict("records") if "date_source" in df else [],
            "freshness_kept": kdf["freshness"].value_counts().to_dict() if len(kdf) else {},
            "freshness_by_scope": df.groupby(["scope", "freshness"]).size().unstack(fill_value=0).to_dict("index")
            if "scope" in df else {},
            "date_how": df["fresh_why"].str.extract(r"\((?:\d+ days ago, )?([^)]*)\)")[0].value_counts().head(12).to_dict(),
            "old_examples": old[["title", "site", "fresh_why"]].head(12).to_dict("records"),
            "news_examples": df[df["source"] == "news"][["title", "site", "fresh_date", "freshness"]]
            .head(10).to_dict("records") if "source" in df else [],
            "kept_by_scope": kdf["scope"].value_counts().to_dict() if "scope" in kdf else {},
            "all_by_scope": df["scope"].value_counts().to_dict() if "scope" in df else {},
            "top_sites": df["site"].value_counts().head(12).to_dict(),
            "keep_score_quantiles": df["keep_score"].quantile([.1, .25, .5, .75, .9]).round(3).to_dict(),
            "themes": [{k: t[k] for k in ("name", "size", "sources", "facet_shares")} for t in tlist],
            "reject_reasons": rej["why"].value_counts().to_dict(),
            "blocked_sites": (blocked.groupby(["site", "reason"]).size().sort_values(ascending=False)
                              .head(10).reset_index(name="n").to_dict("records") if not blocked.empty else []),
        }
        df.drop(columns=["path"]).to_csv(OUT / f"manifest_{sl}.csv", index=False)
        step("topic_done", topic=topic)
    rd = first_rd
    if key:
        acct = serpapi_images.account_info(key)
        report["serpapi_account_after"] = {k: v for k, v in acct.items()
                                           if k not in ("api_key", "account_email", "account_id")}

    # ---- Use the app like she would: type a topic, press Run, wait, look, rate, trace.
    import shutil

    import library
    import storage
    from streamlit.testing.v1 import AppTest
    errs = []

    def check(where):
        new = [f"{where}: {e.value}" for e in at.exception]
        errs.extend(new)
        return not new

    def state(key):
        try:
            return at.session_state[key]
        except (KeyError, AttributeError):
            return None

    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    check("start")
    at.text_input(key="topic").input(topics[0]).run()
    if extra:
        at.text_input(key="extra_kw").input(extra).run()
    for cb in at.checkbox:     # CI must not spend quota on the Google rescue
        if cb.label.startswith("If free Bing fails"):
            cb.uncheck().run()
    # 3 free searches keep the app check quick (the full set ran above)
    [x for x in at.text_area if x.label.startswith("Image searches")][0].input(
        "\n".join(config.expand_queries(topics[0], extra, mode)[:3])).run()
    t_job = time.time()
    [x for x in at.button if x.label == "🔍 Run search"][0].click().run()
    check("run clicked")
    first_preview = None
    while time.time() - t_job < 900 and not state("run_dir"):
        time.sleep(3)
        at.run()
        if first_preview is None and any("First finds" in c.value for c in at.caption):
            first_preview = round(time.time() - t_job, 1)
    check("after job")
    app_rd = state("run_dir")
    report["app_warnings"] = [w.value for w in at.warning]
    report["app_job"] = {"seconds": round(time.time() - t_job, 1), "first_preview_s": first_preview,
                         "run_dir": app_rd, "view": state("view"),
                         "metrics": {m.label: m.value for m in at.metric}}
    if not app_rd:
        errs.append("the search started from the app never finished")
    gh_token = os.environ.get("GITHUB_TOKEN", "")
    if app_rd and gh_token:
        gstore = storage.GitHubStore(gh_token, config.CURATOR_REPO)
        idx = gstore.get_json(library.INDEX, [])
        key = library.key_of(Path(app_rd))
        entry = next((e for e in idx if e.get("key") == key), None)
        report["library"] = {"entries": len(idx), "saved": bool(entry),
                             "zip_mb": entry.get("zip_mb") if entry else None}
        if not entry:
            errs.append("run was not saved to the library")
        # wipe the local copy (like an app restart) and reopen it from the Library view
        shutil.rmtree(app_rd, ignore_errors=True)
        at.session_state["run_dir"] = None
        at.session_state["view"] = "📚 Library"
        at.run()
        t_open = time.time()
        opens = [x for x in at.button if x.label == "Open"]
        if opens:
            opens[0].click().run()
        check("reopen from library")
        report["library"]["reopen_s"] = round(time.time() - t_open, 1)
        report["library"]["reopened_metrics"] = {m.label: m.value for m in at.metric}
        if not (Path(app_rd) / "run.json").exists():
            errs.append("reopening from the library didn't restore the run")
    # every view must draw
    for v in ["🎨 Themes", "⭐ Her picks", "🚫 Hidden", "⛔ Blocked", "📝 Brief", "📈 History", "🧭 Searches",
              "🖼 Gallery"]:
        at.session_state["view"] = v
        at.run()
        check(f"view {v}")
    # rate two pictures and check they reach GitHub
    if not errs and gh_token:
        [x for x in at.button if "_good_" in str(x.key)][0].click().run()
        [x for x in at.button if "_outdated_" in str(x.key)][1].click().run()
        check("ratings")
        saved = storage.GitHubStore(gh_token, config.CURATOR_REPO).load()
        report["github_ratings_roundtrip"] = {"saved": {k: v["verdict"] for k, v in saved.items()},
                                              "patterns": [v.get("pattern") for v in saved.values()],
                                              "has_embeddings": all(v.get("emb") for v in saved.values())}
        if sorted(v["verdict"] for v in saved.values()) != ["good", "outdated"]:
            errs.append(f"GitHub ratings round-trip failed: {report['github_ratings_roundtrip']}")
    # 🔍 trace one picture
    if not errs:
        t_tr = time.time()
        btns = [x for x in at.button if "_trace_" in str(x.key)]
        if btns:
            btns[2 if len(btns) > 2 else 0].click().run()
        check("trace")
        report["trace_ui"] = {"seconds": round(time.time() - t_tr, 1),
                              "captions": [c.value for c in at.caption if c.value.startswith("🔍")][:3]}
        if gh_token and app_rd:
            o = storage.GitHubStore(gh_token, config.CURATOR_REPO).get_file(
                f"library/{library.key_of(Path(app_rd))}/origins.json")
            report["trace_ui"]["saved_to_library"] = bool(o)
    if gh_token:
        board = storage.GitHubStore(gh_token, config.CURATOR_REPO).get_json("query_board.json", {})
        import query_board as _qb
        report["query_board"] = {"by_source": _qb.by_source(board), "top": _qb.table(board, {})[:15],
                                 "n_patterns": len(board.get("patterns", {}))}
    report["app_ui"] = {"exceptions": errs, "metrics": {m.label: m.value for m in at.metric}}
    step("app_ui_checked", exceptions=len(errs))
    if errs:
        raise RuntimeError("App UI raised: " + " | ".join(errs)[:1500])
    report["ok"] = True
except Exception:
    report["error"] = traceback.format_exc()
    print(report["error"], flush=True)
finally:
    report["seconds"] = round(time.time() - t0, 1)
    report["peak_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    (OUT / "report.json").write_text(json.dumps(report, indent=2, default=str))
    sys.exit(0 if report["ok"] else 1)
