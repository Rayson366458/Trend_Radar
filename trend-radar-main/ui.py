"""Picture cards, rating buttons, 🔍 traces and the picks board.

Everything a card needs (store, run, embeddings…) lives in st.session_state["ctx"], set
by app.py on each full run, so the rating buttons can redraw on their own (fragments)
without redrawing the whole page."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

import library
import origin
import storage

BADGE = {"fresh": "✅", "unknown": "🟡", "old": "❌"}
# Material icons render the same on every computer (emoji were cut off in narrow columns)
ICONS = {"good": ":material/thumb_up:", "bad": ":material/thumb_down:", "outdated": ":material/history:",
         "note": ":material/edit_note:", "trace": ":material/travel_explore:"}


def ctx() -> dict:
    return st.session_state.setdefault("ctx", {})


# ---------------------------------------------------------------- traces (🔍)
def origins() -> dict:
    c = ctx()
    rd = c.get("run_dir")
    if st.session_state.get("origins_for") != rd:
        f = Path(rd) / "origins.json" if rd else None
        st.session_state.origins = json.loads(f.read_text()) if f and f.exists() else {}
        st.session_state.origins_for = rd
    return st.session_state.origins


def run_trace(iid: str, row: dict):
    c = ctx()
    with st.spinner("Searching the web for earlier copies of this design (20-40 s)…"):
        res = origin.trace(image_url=row.get("image_url"), file_path=row.get("path"),
                           embedder=c["get_embedder"](), read_pages=10, compare=30)
    keep = {k: res[k] for k in ("earliest", "n_same_design", "n_matches", "engines", "checked")}
    keep["matches"] = [{k: m.get(k) for k in ("engine", "url", "site", "title", "date", "date_how",
                                              "similarity", "same_design")}
                       for m in res["matches"] if m.get("same_design")][:12]
    o = origins()
    o[iid] = keep
    rd = Path(c["run_dir"])
    (rd / "origins.json").write_text(json.dumps(o, indent=1, default=str))
    if c["store"].permanent:
        try:
            library.save_extra(c["store"], rd, "origins.json")
        except Exception as e:
            st.toast(f"Trace shown but not saved to the library: {e}")


def origin_line(iid: str):
    o = origins().get(iid)
    if not o:
        return
    if o.get("earliest"):
        m0 = next((m for m in o["matches"] if m.get("date") == o["earliest"]), {})
        age = (pd.Timestamp.today() - pd.Timestamp(o["earliest"])).days
        icon = "❌ recycled" if age > ctx().get("window", 120) else "✅ new"
        st.caption(f"🔍 {icon}: same design online since **{o['earliest']}** "
                   f"([{m0.get('site') or 'source'}]({m0.get('url')}), "
                   f"{int((m0.get('similarity') or 0) * 100)}% alike)")
    else:
        ok = [e for e, i in o["engines"].items() if i.get("status") == "ok"]
        st.caption(f"🔍 No earlier copies of this design found (engines that answered: "
                   f"{', '.join(ok) or 'none'}).")
    if o.get("matches"):
        with st.popover("Where else"):
            for m in o["matches"]:
                st.markdown(f"- {m.get('date') or 'no date'} · [{m.get('site') or 'link'}]({m.get('url')}) · "
                            f"{int((m.get('similarity') or 0) * 100)}% alike")


# ---------------------------------------------------------------- ratings
def save_rating(iid: str, verdict: str | None, note: str, row: dict):
    c = ctx()
    emb = c.get("emb")
    vec = emb[int(row["row_id"])] if emb is not None and row.get("row_id") is not None else None
    entry = None if verdict is None else storage.make_entry(
        verdict, note, row, vec, c.get("model", ""), c.get("topic") or row.get("topic", ""))
    path = row.get("path")
    thumb = storage.thumb_bytes(path) if verdict and path and Path(path).exists() else None
    try:
        st.session_state.ratings = c["store"].put(iid, entry, thumb)
        st.toast("Saved ✓" if verdict else "Rating removed")
    except Exception as e:
        st.toast(f"⚠️ Couldn't save: {e}")


def _refresh_card():
    """Redraw just this card (fast); falls back to a full redraw outside a fragment rerun."""
    try:
        st.rerun(scope="fragment")
    except StreamlitAPIException:
        st.rerun()


@st.fragment
def rating_bar(iid: str, row: dict, key: str):
    cur = st.session_state.get("ratings", {}).get(iid, {})
    v = cur.get("verdict")
    cols = st.columns(5, gap="small")
    for col, verdict in zip(cols, ["good", "bad", "outdated"]):
        if col.button("", icon=ICONS[verdict], key=f"{key}_{verdict}_{iid}",
                      type="primary" if v == verdict else "secondary",
                      help=storage.VERDICTS[verdict] + (" (click again to undo)" if v == verdict else ""),
                      width="stretch"):
            save_rating(iid, None if v == verdict else verdict, cur.get("note", ""), row)
            _refresh_card()
    with cols[3].popover("", icon=ICONS["note"], help="Add a note: why is this good to learn from, or not?",
                         width="stretch"):
        note = st.text_area("Her note", cur.get("note", ""), key=f"{key}_note_{iid}",
                            placeholder="e.g. lovely use of embossed foil; or: this style peaked in 2022")
        if st.button("Save note", key=f"{key}_savenote_{iid}"):
            save_rating(iid, v or "good", note, row)
            _refresh_card()
    if cols[4].button("", icon=ICONS["trace"], key=f"{key}_trace_{iid}", width="stretch",
                      help="When did this design first appear online? Free reverse image search "
                           "(Yandex, Bing). Takes 20-40 seconds."):
        run_trace(iid, row)
        _refresh_card()
    if cur.get("note"):
        st.caption(f"📝 {cur['note']}")
    origin_line(iid)


# ---------------------------------------------------------------- grids
def caption(r) -> str:
    link = r.get("page_url") or r.get("image_url")
    label = str(r.get("site") or r.get("source") or "source")[:24]
    f = r.get("freshness") or "unknown"
    when = r.get("fresh_date") if isinstance(r.get("fresh_date"), str) else None
    since = "online since " if r.get("date_source") == "wayback" else ""
    text = f"{BADGE.get(f, '🟡')} {since}{when or ('date unknown' if f != 'old' else 'old')} · [{label}]({link})"
    prev = r.get("prev")
    if isinstance(prev, str):
        text += f" · she rated {storage.VERDICTS[prev][:2]} before"
    return text


def picture(r):
    """The picture, zoomed in on the product when a crop box was found (and zoom is on)."""
    box = r.get("crop_box")
    if st.session_state.get("crop_view", True) and isinstance(box, str) and box:
        try:
            from PIL import Image

            import crop
            return crop.apply(Image.open(r["path"]).convert("RGB"), box)
        except Exception:
            pass
    return r["path"]


def grid(rows: pd.DataFrame, key: str, cols: int = 5, rate: bool = True):
    rows = rows.reset_index(drop=True)
    for start in range(0, len(rows), cols):
        cs = st.columns(cols)
        for c, (_, r) in zip(cs, rows.iloc[start:start + cols].iterrows()):
            with c:
                if r.get("path") and Path(r["path"]).exists():
                    st.image(picture(r), width="stretch")
                st.caption(caption(r), help=str(r.get("fresh_why", "") or ""))
                if rate:
                    rating_bar(Path(r["path"]).stem, r.to_dict(), key)


def paged(rows: pd.DataFrame, key: str, per_page: int = 30):
    n_pages = max(1, -(-len(rows) // per_page))
    page = 1
    if n_pages > 1:
        page = st.number_input(f"Page (of {n_pages})", 1, n_pages, 1, key=f"page_{key}")
    grid(rows.iloc[(page - 1) * per_page: page * per_page], f"{key}{page}")


def preview(rows: list[dict]):
    """Pictures found so far by a running search (no buttons yet)."""
    df = pd.DataFrame(rows)
    df = df[df["path"].map(lambda p: bool(p) and Path(p).exists())] if len(df) else df
    for start in range(0, min(len(df), 12), 6):
        cs = st.columns(6)
        for c, (_, r) in zip(cs, df.iloc[start:start + 6].iterrows()):
            with c:
                st.image(picture(r), width="stretch")
                st.caption(caption(r))


def picks_board():
    ratings = st.session_state.get("ratings", {})
    store = ctx()["store"]
    st.caption("Everything she has rated, newest first. Saved in the library, so it stays after the "
               "app restarts (when GITHUB_TOKEN is set).")
    if not ratings:
        st.info("No ratings yet. Under each picture: 👍 good to learn from · 👎 not useful · 🕰 outdated · "
                "📝 note · 🔍 when did it first appear.")
        return
    verdict = st.segmented_control("Show", list(storage.VERDICTS), default="good",
                                   format_func=lambda v: storage.VERDICTS[v], key="picks_filter")
    items = sorted(((i, r) for i, r in ratings.items() if r["verdict"] == (verdict or "good")),
                   key=lambda x: x[1].get("rated_at", ""), reverse=True)
    st.caption(f"{len(items)} pictures")
    for start in range(0, len(items), 5):
        cs = st.columns(5)
        for c, (iid, r) in zip(cs, items[start:start + 5]):
            with c:
                try:
                    img = store.thumb(iid)
                except Exception:
                    img = None
                if img:
                    st.image(img, width="stretch")
                st.caption(f"[{r.get('site') or 'source'}]({r.get('page_url') or r.get('image_url')}) · "
                           f"{r.get('topic', '')} · {str(r.get('published') or 'date unknown')[:10]}")
                if r.get("note"):
                    st.markdown(f"📝 _{r['note']}_")
                if st.button("Undo", key=f"undo_{iid}"):
                    save_rating(iid, None, "", {})
                    st.rerun()
