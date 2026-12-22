"""Turn a saved run into what the page shows: freshness under the current window,
her taste, what's hidden and why, the on-target gate and the themes. Pure function of
its inputs, so the app caches it and only recomputes when a setting or rating changes."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

import analyze
import freshness
from taste import Taste

SHOW = {"Fresh only": ["fresh"], "Fresh + date unknown": ["fresh", "unknown"],
        "Everything (incl. outdated)": ["fresh", "unknown", "old"]}
FRESH_ORDER = {"fresh": 0, "unknown": 1, "old": 2}


@dataclass
class View:
    shown: pd.DataFrame          # pictures to show, with 'theme', 'taste', 'freshness'...
    themes: list
    hidden: pd.DataFrame         # everything else, with 'why'
    n_old_hidden: int
    n_off_object: int
    taste_mode: str
    needed_to_learn: tuple


def prepare(df: pd.DataFrame, emb: np.ndarray, topic: str, mode: str, model: str, embedder,
            ratings: dict, origins: dict, window: int, show: str, hide_twins: bool,
            hide_rejected: bool, thr: float, pct: int, k: int, objects: tuple = (),
            object_min: float = 0.5, only_shots: bool = False) -> View:
    df = df.copy()
    df["row_id"] = np.arange(len(df))
    if "freshness" not in df:
        df["freshness"], df["fresh_date"], df["fresh_why"] = "unknown", None, "run made before date checks"
    df["freshness"] = freshness.recheck(df, topic, window)
    # 🔍 traces: a design online for longer than the window is recycled
    today = pd.Timestamp.today()
    for i, pth in enumerate(df["path"]):
        o = origins.get(Path(pth).stem)
        if o and o.get("earliest") and (today - pd.Timestamp(o["earliest"])).days > window:
            df.loc[i, "freshness"] = "old"
            df.loc[i, "fresh_why"] = f"same design online since {o['earliest']} (🔍 trace)"
    taste = Taste(ratings, model)
    df["taste"] = taste.score(emb)
    df["prev"] = taste.previous_verdict(emb)
    twin = taste.outdated_twin(emb)

    why = pd.Series("", index=df.index)
    old_mask = ~df["freshness"].isin(SHOW[show])
    why[old_mask] = "outdated: " + df.loc[old_mask, "fresh_why"].astype(str)
    # extra keywords like "bottle": the picture must actually show one
    off_object = pd.Series(False, index=df.index)
    if objects:
        best = np.max([analyze.object_score(emb, embedder, o) for o in objects], axis=0)
        df["object_score"] = best
        off_object = pd.Series(best < object_min, index=df.index)
        why[(why == "") & off_object] = f"doesn't show a {' / '.join(objects)}"
    df["shot_score"] = analyze.shot_score(emb, embedder)
    if only_shots:
        why[(why == "") & (df["shot_score"] < 0.5)] = "not a product shot (people, collage or screenshot)"
    if hide_twins:
        why[(why == "") & twin] = "looks like a design she marked 🕰 outdated"
    if hide_rejected:
        why[(why == "") & df["prev"].isin(["bad", "outdated"])] = "she already rated it 👎/🕰"
    vis = (why == "").to_numpy()
    shown, tlist, gate_rej = analyze.apply_filters(df[vis].reset_index(drop=True), emb[vis], embedder,
                                                   thr, pct, k or None, mode)
    shown["_fresh"] = shown["freshness"].map(FRESH_ORDER)
    hidden = df[~vis].copy()
    hidden["why"] = why[~vis]
    return View(shown=shown, themes=tlist, hidden=pd.concat([gate_rej, hidden], ignore_index=True),
                n_old_hidden=int(old_mask.sum()), n_off_object=int(off_object.sum()), taste_mode=taste.mode,
                needed_to_learn=taste.needed_to_learn())
