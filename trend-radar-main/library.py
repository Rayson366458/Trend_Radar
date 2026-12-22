"""The run library: every search saved permanently, so results survive app restarts.

A run is saved as ONE zip (small pictures + results table + image fingerprints) plus an
entry in library/index.json with a summary, a tiny cover picture and the tag shares used
by the History view. Later extras (🔍 traces, Claude's brief) are saved as small separate
files next to the zip, so saving them doesn't re-upload the pictures.
"""
import base64
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

import config
import pipeline
from storage import thumb_bytes

INDEX = "library/index.json"
EXTRAS = ("origins.json", "brief.md")
LIB_SIDE = 384          # picture size kept in the library


def key_of(run_dir: Path) -> str:
    return f"{run_dir.parent.name}/{run_dir.name}"


def _summary(run_dir: Path) -> dict:
    df, _, _, meta = pipeline.load_run(run_dir)
    mode = meta.get("settings", {}).get("mode", config.DEFAULT_MODE)
    vocab = config.MODES.get(mode, config.MODES[config.DEFAULT_MODE])["vocab"]
    good = df[(df.get("keep_score", 1) >= 0.5) & (df.get("freshness", "unknown") != "old")]
    shares = {f: good[f].value_counts(normalize=True).round(3).head(8).to_dict()
              for f in vocab if f in good and len(good)}
    cover = None
    if len(good):
        best = good.sort_values("keep_score", ascending=False).iloc[0]["path"]
        cover = base64.b64encode(thumb_bytes(best, side=160, quality=70)).decode()
    fc = df["freshness"].value_counts().to_dict() if "freshness" in df else {}
    return {"key": key_of(run_dir), "topic": meta["topic"], "created": meta["created"],
            "queries": meta.get("queries", []), "n_images": int(len(df)),
            "n_fresh": int(fc.get("fresh", 0)), "n_unknown": int(fc.get("unknown", 0)),
            "n_old": int(fc.get("old", 0)), "facet_shares": shares, "cover": cover}


def build_zip(run_dir: Path) -> bytes:
    df, emb, blocked, meta = pipeline.load_run(run_dir)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:       # JPEGs don't compress further
        rel = []
        for p in df["path"]:
            name = f"images/{Path(p).name}"
            z.writestr(name, thumb_bytes(p, side=LIB_SIDE, quality=80) if Path(p).exists() else b"")
            rel.append(name)
        z.writestr("manifest.csv", df.assign(path=rel).to_csv(index=False))
        e = io.BytesIO()
        np.save(e, emb.astype(np.float16))
        z.writestr("embeddings.npy", e.getvalue())
        z.writestr("blocked.csv", blocked.to_csv(index=False))
        z.writestr("run.json", json.dumps(meta, indent=1, default=str))
    return buf.getvalue()


def save_run(store, run_dir: Path) -> dict:
    """Upload a finished run and add it to the index. Returns the index entry."""
    run_dir = Path(run_dir)
    entry = _summary(run_dir)
    data = build_zip(run_dir)
    entry["zip_mb"] = round(len(data) / 1e6, 2)
    store.put_file(f"library/{entry['key']}.zip", data, f"Library: {entry['topic']} {entry['created']}")

    def add(index):
        index = [e for e in index if e.get("key") != entry["key"]]
        return sorted(index + [entry], key=lambda e: e["created"], reverse=True)
    store.update_json(INDEX, add, [], f"Library index: {entry['key']}")
    for name in EXTRAS:
        save_extra(store, run_dir, name)
    return entry


def save_extra(store, run_dir: Path, name: str):
    p = Path(run_dir) / name
    if p.exists():
        store.put_file(f"library/{key_of(Path(run_dir))}/{name}", p.read_bytes(), f"Library: {name}")


def list_runs(store) -> list[dict]:
    """Saved runs, newest first. Without permanent storage: the runs on this app's disk."""
    if store.permanent:
        return store.get_json(INDEX, [])
    out = []
    for rd in pipeline.list_runs():
        try:
            out.append(_summary(rd))
        except Exception:
            continue
    return out


def delete_run(store, key: str):
    store.update_json(INDEX, lambda idx: [e for e in idx if e.get("key") != key], [],
                      f"Library: remove {key}")


def open_run(store, key: str) -> Path:
    """Local folder for a saved run, downloading it from the library if needed."""
    run_dir = pipeline.DATA / key
    if (run_dir / "run.json").exists():
        for name in EXTRAS:                       # extras may have been added elsewhere
            if not (run_dir / name).exists() and store.permanent:
                data = store.get_file(f"library/{key}/{name}")
                if data:
                    (run_dir / name).write_bytes(data)
        return run_dir
    data = store.get_file(f"library/{key}.zip")
    if not data:
        raise FileNotFoundError(f"Run {key} isn't in the library.")
    run_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(run_dir)
    m = pd.read_csv(run_dir / "manifest.csv")
    m["path"] = [str(run_dir / p) for p in m["path"]]
    m.to_csv(run_dir / "manifest.csv", index=False)
    emb = np.load(run_dir / "embeddings.npy").astype(np.float32)
    np.save(run_dir / "embeddings.npy", emb / np.linalg.norm(emb, axis=1, keepdims=True))
    for name in EXTRAS:
        extra = store.get_file(f"library/{key}/{name}")
        if extra:
            (run_dir / name).write_bytes(extra)
    return run_dir
