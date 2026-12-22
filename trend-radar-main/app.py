"""Trend Radar - product & packaging design trend search.  Run:  streamlit run app.py

Layout: sidebar (keys, curator, freshness, sources, filters) · search box · live progress of
a running search · one view at a time (Gallery, Themes, Her picks, Library, …). Only the
chosen view is drawn, and results are cached, so clicks stay fast."""
import base64
import io
import os
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import analyze
import config
import jobs
import library
import pipeline
import query_board
import results
import storage
import ui
from sources import serpapi_images, suggest

load_dotenv(Path(__file__).parent / ".env")
st.set_page_config(page_title="Trend Radar", page_icon="🎁", layout="wide")


def secret(name: str, default: str = "") -> str:
    """Key from .env (local) or Streamlit Cloud 'Secrets' (cloud)."""
    if os.getenv(name):
        return os.getenv(name)
    try:
        return str(st.secrets.get(name, default))
    except Exception:
        return default


# ---------------------------------------------------------------- cached resources
@st.cache_resource(show_spinner="Loading the image model (first time takes a minute)…", max_entries=1)
def get_embedder(label: str):
    return analyze.load_embedder(label)


@st.cache_resource(show_spinner="Connecting to the library…")
def get_store(token: str, repo: str):
    """(store, problem). GitHub if a token is set, else this app's temporary disk."""
    local = storage.LocalStore(Path(__file__).parent / "data")
    if not token:
        return local, None
    try:
        return storage.GitHubStore(token, repo), None
    except Exception as e:  # bad token, no access...
        return local, str(e)


@st.cache_resource
def job_registry() -> dict:
    return {}


@st.cache_data(ttl=60, show_spinner=False)
def serpapi_quota(key: str) -> dict:
    """Live numbers from SerpApi's Account API (this call is free)."""
    return serpapi_images.account_info(key)


@st.cache_data(show_spinner=False, max_entries=4)
def cached_run(run_dir: str):
    return pipeline.load_run(Path(run_dir))


@st.cache_data(show_spinner="Preparing results…", max_entries=6)
def prepared(run_dir: str, settings: tuple, ratings_key: int, origins_key: int, _ratings, _origins):
    df, emb, _, meta = cached_run(run_dir)
    s = dict(settings)
    return results.prepare(df, emb, meta["topic"], s["mode"], s["model"], get_embedder(s["model"]),
                           _ratings, _origins, s["window"], s["show"], s["hide_twins"],
                           s["hide_rejected"], s["thr"], s["pct"], s["k"], s["objects"],
                           only_shots=s.get("only_shots", False))


@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=50)
def autocomplete_ideas(topic: str, extra: str) -> list[dict]:
    """Google Autocomplete suggestions for this topic (free; kept for 6 hours)."""
    try:
        return suggest.ideas(topic, config.extra_terms(extra), config.topic_year(topic))
    except Exception:
        return []


@st.cache_data(ttl=300, show_spinner=False)
def query_board_data(store_id: str, version: int, _store) -> dict:
    try:
        return _store.get_json(query_board.BOARD, query_board.empty())
    except Exception:
        return query_board.empty()


@st.cache_data(ttl=120, show_spinner=False)
def library_index(store_id: str, version: int, _store):
    return library.list_runs(_store)


store, store_problem = get_store(secret("GITHUB_TOKEN"), secret("GITHUB_REPO", config.CURATOR_REPO))
registry = job_registry()
if "ratings" not in st.session_state:
    try:
        st.session_state.ratings = store.load()
    except Exception as e:
        st.session_state.ratings, store_problem = {}, f"Couldn't read ratings: {e}"
ratings = st.session_state.ratings
M = config.MODES[config.DEFAULT_MODE]

# ---------------------------------------------------------------- sidebar
sb = st.sidebar
sb.header("🔑 Keys")
serpapi_key = sb.text_input("SerpApi key (Google Images)", secret("SERPAPI_KEY"), type="password")
if serpapi_key:
    try:
        q = serpapi_quota(serpapi_key)
        sb.metric("SerpApi searches left (live from your account)",
                  f"{q.get('total_searches_left', q.get('plan_searches_left'))} of {q.get('searches_per_month', '?')}",
                  delta=f"{q.get('this_month_usage', '?')} used this month", delta_color="off")
    except Exception as e:
        sb.error(f"Couldn't read your SerpApi account: {e}")
    if sb.button("↻ Refresh searches left"):
        serpapi_quota.clear()
        st.rerun()
anthropic_key = sb.text_input("Anthropic API key (optional, for brief)", secret("ANTHROPIC_API_KEY"),
                              type="password")

sb.header("⭐ Curator & library")
counts = pd.Series([r["verdict"] for r in ratings.values()]).value_counts().to_dict() if ratings else {}
sb.write(f"👍 {counts.get('good', 0)}  ·  👎 {counts.get('bad', 0)}  ·  🕰 {counts.get('outdated', 0)}")
if store.permanent:
    sb.caption(f"Ratings and every search are saved permanently: {store.describe()}")
else:
    sb.warning("Ratings and results are only kept until the app restarts. Add GITHUB_TOKEN to Secrets "
               "to keep them permanently (see README)." + (f"\n\nProblem: {store_problem}" if store_problem else ""))
if sb.button("↻ Reload her latest ratings"):
    st.session_state.ratings = store.load()
    st.rerun()

sb.header("🗓 Freshness")
show = sb.radio("Show", list(results.SHOW), index=1,
                help="✅ recent publish date · 🟡 no date found · ❌ older than the window, recycled, or "
                     "names an earlier year / the wrong zodiac year")
window = sb.slider("'Fresh' means published in the last … days", 30, 365, config.FRESH_WINDOW_DAYS, 15)
hide_twins = sb.checkbox("Hide look-alikes of designs she marked 🕰 outdated", value=True)
hide_rejected = sb.checkbox("Hide pictures she already rated 👎 / 🕰", value=True)
only_object = sb.checkbox("Only pictures that show the extra keyword (e.g. a bottle)", value=True,
                          help="When you searched with extra keywords, hide pictures whose main subject "
                               "isn't one of them.")
only_shots = sb.checkbox("Only product shots (hide people, collages, screenshots)", value=True,
                         help="Keep pictures that present the product, like a press or advert photo; hide "
                              "people wearing or using it, gift-guide collages and screenshots.")
crop_view = sb.checkbox("Zoom in on the product (crop)", value=True,
                        help="Show the part of the picture with the product, keeping a little of the setting. "
                             "Pictures where the product already fills the frame are shown whole.")
st.session_state.crop_view = crop_view
use_wayback = sb.checkbox("Look up 'first seen online' dates in the Wayback Machine (free)", value=True,
                          help="For new searches: pictures without a publish date get the date the Internet "
                               "Archive first saw their page. Adds up to ~1 minute.")

sb.header("📡 Sources (new searches)")
use_free = sb.checkbox("Bing images (free)", value=True)
use_free_news = sb.checkbox("Latest launches: Bing News (free)", value=True)
use_rss = sb.checkbox("Design & packaging magazine feeds (free)", value=True)
use_insp = sb.checkbox("Design boards & shops: Huaban, Pinterest, Curious Display, momoparty, "
                       "Alibaba / Etsy / GTN9 (free)", value=True,
                       help="Suggested by the curator. Sites that block robots (Alibaba, Etsy, GTN9, Pinterest "
                            "search) are reached through image search limited to that site.")
with sb.expander("Design boards & shops: settings"):
    from sources import inspiration as _insp
    huaban_zh = st.text_input("Chinese keywords for Huaban (comma separated; empty = automatic)", "",
                              help="Automatic: the topic and extra keyword translated, e.g. bath gift set → 沐浴礼盒")
    pin_feeds = st.text_area("Pinterest boards or accounts to follow (one link per line)",
                             "\n".join(pipeline.DEFAULT_PIN_FEEDS), height=90,
                             help="A board link like pinterest.com/name/board/ or an account like "
                                  "pinterest.com/name/ — free, read through Pinterest's own RSS feeds.")
    shops_txt = st.text_area("Shops with public product lists (one per line)", "\n".join(pipeline.DEFAULT_SHOPS),
                             height=70)
    sites_txt = st.text_input("Sites reached through image search", ", ".join(pipeline.DEFAULT_SITES))
n_searches = sb.slider("Free Bing searches per run", 6, 14, 10,
                       help="Best-scoring phrasings first, plus up to 3 new ones to try "
                            "(Google Autocomplete / KeyBERT). See the 🧭 Searches view.")
n_brands = sb.slider("…of which brand searches", 0, 5, 3,
                     help="Searches like “Hennessy Christmas 2026 bottle”: brands seen in recent launch news first, "
                          "then a starter list for the kind of product (edit in brands.py). Brands whose searches "
                          "find nothing fade out.")
use_keybert = sb.checkbox("Learn new phrasings from the best titles (KeyBERT)", value=True)
with sb.expander("Paid top-up: Google via SerpApi (uses your quota)"):
    use_google = st.checkbox("Also search Google Images for the best searches", value=False,
                             disabled=not serpapi_key,
                             help="All searches first run on free Bing and get a score. Only the top ones "
                                  "go to Google. The same Google search within a week reuses our saved copy "
                                  "and costs nothing.")
    google_max = st.slider("How many of the best searches", 1, 5, 2, disabled=not serpapi_key)
    use_news = st.checkbox("Also search Google News (2 searches)", value=False, disabled=not serpapi_key)
    use_trends = st.checkbox("Add rising searches from Google Trends (1 search per topic, kept a week)",
                             value=True, disabled=not serpapi_key,
                             help="What people suddenly search for (e.g. “owala christmas bottle +160%”) — an early "
                                  "sign of what is becoming popular. Up to 2 rising searches are added to the run.")
    use_pin_search = st.checkbox("Pinterest search (1 search per topic, kept a week)", value=True,
                                 disabled=not serpapi_key)
    sites_google = st.checkbox("If Bing finds little on Alibaba / Etsy / GTN9 / Pinterest, ask Google "
                               "(at most 3 searches, kept a week)", value=True, disabled=not serpapi_key)
    rescue_google = st.checkbox("If free Bing fails, let Google answer instead", value=True,
                                disabled=not serpapi_key,
                                help="Only when Bing answers fewer than half the searches (it sometimes limits "
                                     "busy servers). Uses at most the number above.")
period_label = sb.selectbox("How recent", list(serpapi_images.PERIODS), index=1,
                            help="Design-site searches (site:…) always look at the past year.")
gl = "sg"
max_per_query = sb.slider("Max images per search", 10, 60, 30, 5)
with sb.expander("Feeds"):
    rss_days = st.slider("Articles from the last N days", 7, 180, 60)
    feeds = st.text_area("RSS feed URLs (one per line)", "\n".join(M["feeds"]), height=180)

sb.header("🎯 Filters")
thr = sb.slider("Strictness (keep only on-target images)", 0.0, 0.95, 0.5, 0.05)
pct = sb.slider("Keep top % by topic match", 20, 100, config.DEFAULT_TOPIC_KEEP_PCT, 5)
k = sb.slider("Number of themes (0 = auto)", 0, 15, 0)
claude_model = sb.text_input("Claude model", config.DEFAULT_CLAUDE_MODEL)
model_label = list(config.MODELS)[0]

# ---------------------------------------------------------------- search box
st.title("🎁 Trend Radar — product design")
st.caption("Type a festival, season or object. The app searches design showcases, new launches and "
           "design magazines, keeps recent product & packaging design, and groups it into themes. "
           "Rate pictures 👍 / 👎 / 🕰 and it learns; 🔍 shows when a design first appeared.")
c1, c2 = st.columns([2, 3])
topic = c1.text_input("Topic", "Christmas", key="topic")
extra_kw = c2.text_input("Extra keywords (optional, comma separated) — added to the searches", "",
                         placeholder="e.g. bottle, gift box, jar, candle", key="extra_kw")
keywords = config.topic_keywords(topic, extra_kw)
news_q = config.expand_news_queries(topic, extra_kw)
board_ver = st.session_state.get("lib_version", 0)
board = query_board_data(store.describe(), board_ver, store)
planned = query_board.plan(topic, extra_kw, board, ratings, autocomplete_ideas(topic, extra_kw), n=n_searches,
                           n_new=2, n_brands=n_brands)
n_new = sum(p["new"] and p["source"] != "template" for p in planned)
with st.expander(f"Searches that will run ({len(planned)} image, {n_new} new to try · {len(news_q)} news) "
                 "— picked by score; edit if you like"):
    qtext = st.text_area("Image searches, one per line", "\n".join(p["query"] for p in planned),
                         key=f"q_{topic}|{extra_kw}|{n_searches}|{n_brands}|{board_ver}", height=220)
    st.caption(" · ".join(f"{'🆕 ' if p['new'] else ''}{p['query']} — "
                          f"{query_board.SOURCES.get(p['source'], p['source'])}"
                          + ("" if p["new"] else f", score {p['value']:.2f}") for p in planned))
    st.write("News searches:", " · ".join(news_q))
queries = [x.strip() for x in qtext.splitlines() if x.strip()]
cost = (min(len(queries), google_max) * use_google + len(news_q) * use_news + int(bool(serpapi_key) and use_trends)
        + (int(use_pin_search) + 3 * int(sites_google)) * int(bool(serpapi_key) and use_insp))
b1, b2 = st.columns([1, 3])
busy = jobs.running(registry)
if b1.button("🔍 Run search", type="primary", width="stretch", disabled=bool(busy)):
    settings = dict(use_free=use_free, use_free_news=use_free_news, google_max=google_max,
                    use_google=use_google, use_news=use_news, use_rss=use_rss,
                    serpapi_key=serpapi_key, period=serpapi_images.PERIODS[period_label],
                    gl=gl, pages=1, max_per_query=max_per_query, rss_days=rss_days, extra=extra_kw,
                    fresh_days=window, news_days=60, use_wayback=use_wayback,
                    feeds=[f.strip() for f in feeds.splitlines() if f.strip()], model=model_label,
                    mode=config.DEFAULT_MODE, use_keybert=use_keybert, rescue_google=rescue_google,
                    use_trends=use_trends and bool(serpapi_key), crop=True,
                    use_inspiration=use_insp, huaban_zh=huaban_zh,
                    pinterest_feeds=[pipeline.pin_feed_url(u) for u in pin_feeds.splitlines() if u.strip()],
                    shops=[u.strip() for u in shops_txt.splitlines() if u.strip()],
                    sites=[d.strip() for d in sites_txt.split(",") if d.strip()],
                    use_pinterest_search=use_pin_search and bool(serpapi_key),
                    sites_google=sites_google and bool(serpapi_key), sites_google_max=3,
                    liked_titles=[r.get("title", "") for r in ratings.values()
                                  if r.get("verdict") == "good" and r.get("title")
                                  and str(r.get("topic", "")).lower() == topic.lower()][:30])
    job = jobs.start(registry, topic, queries, keywords, settings, get_embedder(model_label), store,
                     plan=planned)
    st.session_state.job_id = job.id
    busy = [job]
b2.caption(f"⏳ A search for “{busy[0].topic}” is running — progress below." if busy else
           (f"Uses **at most {cost}** SerpApi searches — only on the searches that score best on free Bing "
            "first; repeats within a week are free" if cost else "**Free** — uses no SerpApi searches")
           + " · takes 2-4 minutes · keeps running if you click around or close the page; the result "
           "opens here and is saved to the 📚 Library.")


@st.fragment(run_every=2)
def job_panel():
    job = registry.get(st.session_state.get("job_id"))
    if job is None:
        others = jobs.running(registry)
        if others and st.button(f"Follow the running search for “{others[0].topic}”"):
            st.session_state.job_id = others[0].id
            st.rerun()
        return
    if job.status == "running":
        st.progress(min(1.0, job.done / max(job.total, 1)),
                    text=f"“{job.topic}”: {job.stage} {job.done}/{job.total} · {job.minutes:.1f} min")
        if job.log:
            st.caption(job.log[-1][:200])
        if job.preview:
            st.caption("First finds — still checking dates and analysing:")
            ui.preview(job.preview)
    elif job.status == "done" and st.session_state.get("opened_job") != job.id:
        st.session_state.opened_job = job.id
        if (job.saved or "").startswith("not saved"):
            st.session_state.save_problem = f"This search is shown but wasn't saved to the 📚 Library ({job.saved})."
        st.session_state.run_dir = job.run_dir
        st.session_state.goto_view = "🖼 Gallery"      # applied before the selector on the full rerun
        st.session_state.lib_version = st.session_state.get("lib_version", 0) + 1
        st.rerun()
    elif job.status == "error":
        st.error(f"The search for “{job.topic}” stopped: {job.error}")
        with st.expander("Details"):
            st.code("\n".join(job.log[-15:]))


job_panel()
if st.session_state.get("save_problem"):
    st.warning(st.session_state.save_problem)

# ---------------------------------------------------------------- which run is open
run_dir = st.session_state.get("run_dir")
if run_dir and not (Path(run_dir) / "run.json").exists():
    try:   # the app restarted: fetch it back from the library
        run_dir = str(library.open_run(store, library.key_of(Path(run_dir))))
    except Exception:
        st.warning("That run's files are gone (the app restarted). Open it again from the 📚 Library.")
        run_dir = None
view_obj = meta = blocked = None
if run_dir:
    df, emb, blocked, meta = cached_run(run_dir)
    run_model = meta.get("settings", {}).get("model", model_label)
    run_mode = meta.get("settings", {}).get("mode", "")
    if run_mode not in config.MODES or run_model not in config.MODELS:
        st.warning("This run was made with an older version of the app. Please run the search again.")
        run_dir = None
    else:
        st.session_state.ctx = {"store": store, "run_dir": run_dir, "emb": emb, "model": run_model,
                                "topic": meta["topic"], "window": window,
                                "get_embedder": lambda m=run_model: get_embedder(m)}
        origins = ui.origins()
        objects = tuple(config.extra_terms(meta.get("settings", {}).get("extra", ""))) if only_object else ()
        s_key = tuple(sorted(dict(mode=run_mode, model=run_model, window=window, show=show,
                                  hide_twins=hide_twins, hide_rejected=hide_rejected, thr=thr, pct=pct,
                                  k=k, objects=objects, only_shots=only_shots).items()))
        r_key = hash(tuple(sorted((i, r.get("verdict")) for i, r in ratings.items())))
        o_key = hash(tuple(sorted((i, str(o.get("earliest"))) for i, o in origins.items())))
        view_obj = prepared(run_dir, s_key, r_key, o_key, ratings, origins)
if not run_dir:
    st.session_state.ctx = {"store": store, "run_dir": None, "emb": None, "model": model_label,
                            "topic": "", "window": window, "get_embedder": lambda: get_embedder(model_label)}

def go(view: str, **state):
    """Button callback: switch view (callbacks run before the view selector is drawn)."""
    def cb():
        st.session_state.view = view
        for key, value in state.items():
            st.session_state[key] = value
    return cb


def open_saved(key: str):
    def cb():
        try:
            st.session_state.run_dir = str(library.open_run(store, key))
            st.session_state.view = "🖼 Gallery"
            st.session_state.pop("open_error", None)
        except Exception as ex:
            st.session_state.open_error = f"Couldn't open it: {ex}"
    return cb


# ---------------------------------------------------------------- views (only the chosen one is drawn)
# Always the same list (changing the options would make Streamlit forget the selection)
views = ["🖼 Gallery", "🎨 Themes", "⭐ Her picks", "📚 Library", "🚫 Hidden", "⛔ Blocked", "📝 Brief",
         "📈 History", "🧭 Searches"]
NEEDS_RUN = {"🖼 Gallery", "🎨 Themes", "🚫 Hidden", "⛔ Blocked", "📝 Brief"}
if st.session_state.get("goto_view") in views:
    st.session_state.view = st.session_state.pop("goto_view")
if st.session_state.get("view") not in views:
    st.session_state.view = "🖼 Gallery" if view_obj else "📚 Library"
st.divider()
if view_obj:
    shown = view_obj.shown
    m = st.columns(5)
    m[0].metric("Showing", len(shown))
    m[1].metric("✅ Fresh (dated)", int((shown["freshness"] == "fresh").sum()) if len(shown) else 0)
    m[2].metric("❌ Outdated hidden", view_obj.n_old_hidden if "old" not in results.SHOW[show] else 0)
    m[3].metric("Themes", len(view_obj.themes))
    m[4].metric("Her taste", {"learned": "learned ✓", "similarity": "learning…",
                              "none": "no ratings"}[view_obj.taste_mode])
    st.caption(f"**“{meta['topic']}”** · searched {meta['created'][:16].replace('T', ' ')} · "
               + ("saved in the 📚 Library" if store.permanent else "⚠️ not saved permanently (no GITHUB_TOKEN)"))
    tr = (meta.get("trends") or {}).get("rising") or []
    if tr:
        st.caption("📈 Rising on Google: " + " · ".join(f"{x['query']} ({x['growth']})" for x in tr[:6]))
    fh = meta.get("free_health") or {}
    if fh.get("planned") and fh.get("answered", 0) < max(3, fh["planned"] // 2):
        st.warning(f"Free Bing answered only {fh['answered']} of {fh['planned']} searches this time, so this "
                   "result is thin." + (" Google answered some of them instead." if meta.get("google_rescue") else
                                        " Bing sometimes limits busy servers — try again in a few minutes, or "
                                        "switch on “If free Bing fails, let Google answer instead”.")
                   + " Details: 🧭 Searches → Search log.")
view = st.segmented_control("View", views, key="view", label_visibility="collapsed") or "📚 Library"
if view in NEEDS_RUN and not view_obj:
    st.info("No search is open. Open one from the 📚 Library, or type a topic above and press 🔍 Run search.")
    view = None

if view == "🖼 Gallery":
    v = view_obj
    names = ["All themes"] + [f"{i}. {t['name']}" for i, t in enumerate(v.themes, 1)]
    if st.session_state.get("gallery_theme") not in names:
        st.session_state.gallery_theme = "All themes"
    g1, g2, g3 = st.columns([2, 2, 1])
    pick = g1.selectbox("Theme", names, key="gallery_theme")
    sort_opts = ["newest design first", "her taste", "topic match"]
    sort = g2.radio("Sort by", sort_opts, horizontal=True, index=1 if v.taste_mode == "learned" else 0)
    rows = v.shown
    if pick != "All themes":
        rows = rows[rows["theme"] == v.themes[names.index(pick) - 1]["theme"]]
    if sort == "newest design first":
        rows = rows.sort_values(["_fresh", "fresh_date"], ascending=[True, False], na_position="last")
    else:
        rows = rows.sort_values("taste" if sort == "her taste" else "topic_score", ascending=False)
    if g3.button("⬇️ ZIP of these"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for _, r in rows.iterrows():
                z.write(r["path"], Path(r["path"]).name)
            z.writestr("results.csv", rows.drop(columns=["path"]).to_csv(index=False))
        g3.download_button("Download", buf.getvalue(), mime="application/zip",
                           file_name=f"trend-radar-{pipeline.slug(meta['topic'])}.zip")
    if rows.empty:
        st.info("Nothing to show. Try 'Fresh + date unknown', a longer freshness window, or lower Strictness.")
    ui.paged(rows.reset_index(drop=True), f"gal{names.index(pick)}{sort[:3]}")

elif view == "🎨 Themes":
    v = view_obj
    if not v.themes:
        st.info("Nothing left to show. Try 'Fresh + date unknown' or a longer freshness window.")
    for i, t in enumerate(v.themes, 1):
        members = v.shown[v.shown["theme"] == t["theme"]].sort_values(["_fresh", "taste"], ascending=[True, False])
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"### {i}. {t['name']}")
        c1.caption(f"{t['size']} pictures ({int((members['freshness'] == 'fresh').sum())} ✅ dated fresh) · "
                   f"sources: {', '.join(f'{s} {n}' for s, n in t['sources'].items())}")
        c2.button("See all →", key=f"all_{i}", on_click=go("🖼 Gallery", gallery_theme=f"{i}. {t['name']}"))
        ui.grid(members.head(5), f"th{i}")
        st.divider()

elif view == "⭐ Her picks":
    ui.picks_board()

elif view == "📚 Library":
    try:
        entries = library_index(store.describe(), st.session_state.get("lib_version", 0), store)
    except Exception as e:
        entries = []
        st.error(f"Couldn't read the library: {e}")
    l1, l2 = st.columns([3, 1])
    l1.caption(("Every search, saved permanently — " + store.describe()) if store.permanent else
               "Searches on this app's temporary disk (add GITHUB_TOKEN to keep them permanently).")
    if l2.button("↻ Refresh library"):
        st.session_state.lib_version = st.session_state.get("lib_version", 0) + 1
        st.rerun()
    if st.session_state.get("open_error"):
        st.error(st.session_state.pop("open_error"))
    topics = sorted({e["topic"] for e in entries})
    tsel = st.selectbox("Topic", ["All topics"] + topics) if len(topics) > 1 else "All topics"
    lib_rows = [e for e in entries if tsel == "All topics" or e["topic"] == tsel]
    if not lib_rows:
        st.info("No saved searches yet. Type a topic above and press 🔍 Run search.")
    for start in range(0, len(lib_rows), 4):
        cs = st.columns(4)
        for c, e in zip(cs, lib_rows[start:start + 4]):
            with c, st.container(border=True):
                if e.get("cover"):
                    st.image(base64.b64decode(e["cover"]), width="stretch")
                st.markdown(f"**{e['topic']}**  \n{e['created'][:16].replace('T', ' ')}")
                st.caption(f"{e['n_images']} pictures · ✅ {e['n_fresh']} · 🟡 {e['n_unknown']} · ❌ {e['n_old']}")
                st.button("Open", key=f"open_{e['key']}", type="primary", width="stretch",
                          on_click=open_saved(e["key"]))
                with st.popover("Remove"):
                    st.caption("Removes it from the library list (the files stay in GitHub history).")
                    if st.button("Yes, remove", key=f"rm_{e['key']}"):
                        library.delete_run(store, e["key"])
                        st.session_state.lib_version = st.session_state.get("lib_version", 0) + 1
                        st.rerun()

elif view == "🚫 Hidden":
    v = view_obj
    st.caption("What isn't shown and why. Change the sidebar options and this updates.")
    groups = v.hidden["why"].value_counts()
    if groups.empty:
        st.success("Nothing hidden.")
    else:
        why = st.selectbox("Reason", list(groups.index), format_func=lambda w: f"{w[:100]} — {groups[w]}")
        ui.grid(v.hidden[v.hidden["why"] == why].head(30), f"hid{abs(hash(why)) % 10**6}")

elif view == "⛔ Blocked":
    if blocked.empty:
        st.success("No sites blocked this run.")
    else:
        st.caption("Sites that refused automated access. The app used the search engine's thumbnail "
                   "where it could. It does not try to get past these checks.")
        st.dataframe(blocked.groupby(["site", "reason"]).size().reset_index(name="count")
                     .sort_values("count", ascending=False), width="stretch", hide_index=True)

elif view == "📝 Brief":
    brief_path = Path(run_dir) / "brief.md"
    if brief_path.exists():
        st.markdown(brief_path.read_text())
    if not anthropic_key:
        st.info("Add an Anthropic API key in the sidebar to have Claude write a trend brief from the "
                "theme pictures. Or download a ZIP in the Gallery and drop it into a Claude chat.")
    elif st.button("✍️ Write brief with Claude" if not brief_path.exists() else "Rewrite brief"):
        import brief
        with st.spinner("Claude is looking at the themes…"):
            try:
                brief_path.write_text(brief.write_brief(meta["topic"], view_obj.themes, anthropic_key,
                                                        claude_model, mode=config.DEFAULT_MODE))
                if store.permanent:
                    library.save_extra(store, Path(run_dir), "brief.md")
                st.rerun()
            except Exception as e:
                st.error(f"Brief failed: {e}")

elif view == "📈 History":
    try:
        entries = library_index(store.describe(), st.session_state.get("lib_version", 0), store)
    except Exception:
        entries = []
    topics = sorted({e["topic"] for e in entries})
    if not topics:
        st.info("Run searches over several weeks to see which colours, materials, forms and styles are rising.")
    else:
        default = topics.index(meta["topic"]) if meta and meta["topic"] in topics else 0
        tsel = st.selectbox("Topic", topics, index=default)
        runs = sorted([e for e in entries if e["topic"] == tsel], key=lambda e: e["created"])
        facet = st.selectbox("Track", list(M["vocab"]))
        recs = [{"run": e["created"][:10], "value": val, "share": s}
                for e in runs for val, s in e.get("facet_shares", {}).get(facet, {}).items()]
        if len(runs) < 2 or not recs:
            st.info(f"{len(runs)} saved search for “{tsel}”. Run it again on another day to see changes.")
        else:
            h = pd.DataFrame(recs).groupby(["run", "value"])["share"].mean().unstack(fill_value=0)
            st.line_chart(h[h.mean().sort_values(ascending=False).head(8).index])
            rising = (h.iloc[-1] - h.iloc[0]).sort_values(ascending=False).head(5)
            st.write("Rising since the first search:",
                     ", ".join(f"{val} (+{x:.0%})" for val, x in rising.items() if x > 0) or "nothing yet")
elif view == "🧭 Searches":
    st.subheader("How the app picks its searches")
    st.caption("Every search first runs on free Bing and gets a score: the share of its pictures that are on "
               "target (show the object / are product design), counting ✅ recent as 1, 🟡 no date as ½, "
               "❌ old as 0. Her 👍 / 👎 / 🕰 on pictures a search found move it up or down. Each run uses the "
               "best phrasings and tries up to 3 new ones from **Google Autocomplete** (what people type) and "
               "**KeyBERT** (key words from the best pictures' titles). Only the top searches go to Google.")
    if meta and meta.get("query_scores"):
        st.markdown(f"**This search (“{meta['topic']}”)**")
        src = {p["query"]: query_board.SOURCES.get(p["source"], p["source"]) for p in meta.get("plan", [])}
        st.dataframe(pd.DataFrame([{"Search": q, "Found by": src.get(q, ""), "Score": d["q"], "Results": d["found"],
                                    "On target": d["on"], "Dated recent": d["fresh"],
                                    "Sent to Google": "✓" if q in meta.get("google_queries", []) else "",
                                    "Google score (new pictures only)": (meta.get("google_scores") or {})
                                    .get(q, {}).get("q", "")}
                                   for q, d in sorted(meta["query_scores"].items(), key=lambda kv: -kv[1]["q"])]),
                     hide_index=True, width="stretch")
        st.caption(f"SerpApi searches used: {meta.get('serpapi_searches', 0)} · reused from saved copies: "
                   f"{meta.get('serpapi_reused', 0)}"
                   + (f" · KeyBERT found: {', '.join(meta['keybert_phrases'])}" if meta.get("keybert_phrases") else "")
                   + (f" · brands in recent titles: {', '.join(meta['brands_found'])}" if meta.get("brands_found") else ""))
    tr = (meta or {}).get("trends") or {}
    if tr.get("rising"):
        st.markdown("**Rising on Google (last 3 months, worldwide)** — what people suddenly search for")
        st.dataframe(pd.DataFrame([{"Search": x["query"], "Growth": x["growth"]} for x in tr["rising"][:15]]),
                     hide_index=True, width="stretch")
    if meta and meta.get("log"):
        with st.expander("Search log (what happened during this search)"):
            st.code("\n".join(meta["log"]), language=None)
    tab = query_board.table(board, ratings)
    if not tab:
        st.info("No scores yet — they appear after the first search.")
    else:
        agg = query_board.by_source(board)
        if agg:
            cols = st.columns(len(agg))
            for c, (name, a) in zip(cols, sorted(agg.items())):
                c.metric(f"{name}: average score", f"{a['avg_score']:.2f}", f"{a['phrasings']} phrasings tried",
                         delta_color="off")
        st.markdown("**All phrasings** — best first ({t} = topic, {o} = extra keyword, {y} = year)")
        st.dataframe(pd.DataFrame(tab), hide_index=True, width="stretch")
