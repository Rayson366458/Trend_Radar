"""Permanent storage for the curator's ratings and the run library.

GitHubStore  - files on the `user-data` branch of your private repo, through the GitHub
               API with GITHUB_TOKEN (Streamlit Secrets). Survives app restarts.
LocalStore   - fallback without a token: files under data/ on the app's disk, which
               Streamlit Cloud wipes on restart.

Layout (same for both):
  curator/ratings.json          {"ratings": {image_id: {...}}}
  curator/thumbs/<id>.jpg       small picture of each rated image
  library/index.json            one entry per saved run
  library/<topic>/<time>.zip    a whole run (pictures, results, embeddings)
  library/<topic>/<time>/...    small extras saved later (origins.json, brief.md)
"""
import base64
import io
import json
import os
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import requests
from PIL import Image

RATINGS = "curator/ratings.json"
VERDICTS = {"good": "👍 Good to learn from", "bad": "👎 Not useful", "outdated": "🕰 Outdated"}


class StoreError(Exception):
    pass


def emb_to_text(v: np.ndarray) -> str:
    return base64.b64encode(np.asarray(v, dtype=np.float16).tobytes()).decode()


def emb_from_text(s: str) -> np.ndarray:
    v = np.frombuffer(base64.b64decode(s), dtype=np.float16).astype(np.float32)
    return v / (np.linalg.norm(v) or 1)


def thumb_bytes(path: str, side: int = 360, quality: int = 82) -> bytes:
    im = Image.open(path).convert("RGB")
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


class BaseStore:
    permanent = False

    # -- implemented by subclasses
    def get_file(self, path: str) -> bytes | None:
        raise NotImplementedError

    def _write(self, path: str, data: bytes, message: str) -> bool:
        """False = someone else changed the file meanwhile (re-read and retry)."""
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError

    # -- shared
    def put_file(self, path: str, data: bytes, message: str = "update"):
        for _ in range(3):
            if self._write(path, data, message):
                return
            self.get_file(path)            # refresh the version we're replacing
        raise StoreError(f"Couldn't save {path}")

    def get_json(self, path: str, default):
        data = self.get_file(path)
        return json.loads(data) if data else default

    def update_json(self, path: str, change, default, message: str):
        """Read-modify-write with retries, so two saves at once don't lose each other."""
        for attempt in range(4):
            obj = change(self.get_json(path, default))
            if self._write(path, json.dumps(obj, indent=1, default=str).encode(), message):
                return obj
            time.sleep(0.5 * (attempt + 1))
        raise StoreError(f"Couldn't save {path} (busy).")

    # -- curator ratings
    def load(self) -> dict:
        return self.get_json(RATINGS, {}).get("ratings", {})

    def put(self, image_id: str, entry: dict | None, thumb: bytes | None = None) -> dict:
        def change(obj):
            r = obj.setdefault("ratings", {})
            if entry is None:
                r.pop(image_id, None)
            else:
                r[image_id] = entry
            return obj
        verb = "clear" if entry is None else entry.get("verdict", "?")
        obj = self.update_json(RATINGS, change, {"ratings": {}}, f"Rating: {verb} {image_id}")
        if thumb:
            tp = f"curator/thumbs/{image_id}.jpg"
            if self.get_file(tp) is None:
                self.put_file(tp, thumb, f"Thumbnail {image_id}")
        return obj["ratings"]

    def thumb(self, image_id: str) -> bytes | None:
        return self.get_file(f"curator/thumbs/{image_id}.jpg")


class LocalStore(BaseStore):
    permanent = False

    def __init__(self, root: Path):
        self.root = root

    def describe(self):
        return "this app's temporary disk (lost when the app restarts)"

    def get_file(self, path: str) -> bytes | None:
        p = self.root / path
        return p.read_bytes() if p.exists() else None

    def _write(self, path: str, data: bytes, message: str) -> bool:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return True


class GitHubStore(BaseStore):
    permanent = True
    API = "https://api.github.com"

    def __init__(self, token: str, repo: str, branch: str = ""):
        self.repo = repo
        self.branch = branch or os.environ.get("TREND_RADAR_RATINGS_BRANCH") or "user-data"
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}",
                               "Accept": "application/vnd.github+json",
                               "X-GitHub-Api-Version": "2022-11-28"})
        self._sha: dict[str, str] = {}
        self._cache: dict[str, bytes] = {}       # immutable files (thumbnails, run zips)
        self._ensure_branch()

    def describe(self):
        return f"GitHub · {self.repo} · branch '{self.branch}' (permanent)"

    def _ensure_branch(self):
        r = self.s.get(f"{self.API}/repos/{self.repo}/branches/{self.branch}", timeout=20)
        if r.status_code == 200:
            return
        if r.status_code in (401, 403):
            raise StoreError(f"GitHub refused the token ({r.status_code}). It needs 'Contents: Read and "
                             f"write' access to {self.repo}.")
        if r.status_code != 404:
            raise StoreError(f"GitHub error {r.status_code}: {r.text[:200]}")
        repo = self.s.get(f"{self.API}/repos/{self.repo}", timeout=20)
        if repo.status_code != 200:
            raise StoreError(f"Can't see repo {self.repo} with this token ({repo.status_code}).")
        base = repo.json()["default_branch"]
        sha = self.s.get(f"{self.API}/repos/{self.repo}/git/ref/heads/{base}", timeout=20).json()["object"]["sha"]
        c = self.s.post(f"{self.API}/repos/{self.repo}/git/refs", timeout=20,
                        json={"ref": f"refs/heads/{self.branch}", "sha": sha})
        if c.status_code not in (201, 422):      # 422 = created meanwhile
            raise StoreError(f"Couldn't create branch '{self.branch}': {c.status_code} {c.text[:200]}")

    @staticmethod
    def _immutable(path: str) -> bool:
        return path.endswith((".jpg", ".zip"))

    def get_file(self, path: str) -> bytes | None:
        if path in self._cache:
            return self._cache[path]
        r = self.s.get(f"{self.API}/repos/{self.repo}/contents/{path}", params={"ref": self.branch},
                       timeout=30)
        if r.status_code == 404:
            self._sha.pop(path, None)
            return None
        if r.status_code != 200:
            raise StoreError(f"GitHub read failed ({r.status_code}) for {path}")
        j = r.json()
        self._sha[path] = j["sha"]
        if j.get("content"):
            data = base64.b64decode(j["content"])
        else:                                     # files over 1 MB
            raw = self.s.get(f"{self.API}/repos/{self.repo}/contents/{path}", params={"ref": self.branch},
                             headers={"Accept": "application/vnd.github.raw+json"}, timeout=120)
            raw.raise_for_status()
            data = raw.content
        if self._immutable(path):
            self._cache[path] = data
        return data

    def _write(self, path: str, data: bytes, message: str) -> bool:
        body = {"message": message, "content": base64.b64encode(data).decode(), "branch": self.branch}
        if path in self._sha:
            body["sha"] = self._sha[path]
        r = self.s.put(f"{self.API}/repos/{self.repo}/contents/{path}", json=body, timeout=120)
        if r.status_code in (200, 201):
            self._sha[path] = r.json()["content"]["sha"]
            if self._immutable(path):
                self._cache[path] = data
            return True
        if r.status_code in (409, 422):           # stale version: re-read and retry
            self._sha.pop(path, None)
            return False
        raise StoreError(f"GitHub write failed ({r.status_code}): {r.text[:200]}")


def _clean(v):
    if v is None or (isinstance(v, float) and v != v):     # NaN
        return None
    return str(v)


def make_entry(verdict: str, note: str, row: dict, emb: np.ndarray | None, model: str, topic: str) -> dict:
    row = {k: _clean(v) for k, v in row.items() if k in
           ("title", "page_url", "image_url", "site", "fresh_date", "published", "query", "pattern")}
    return {
        "verdict": verdict, "note": note.strip(),
        "title": str(row.get("title") or "")[:200], "page_url": row.get("page_url") or "",
        "image_url": row.get("image_url") or "", "site": str(row.get("site") or ""),
        "topic": topic, "published": row.get("fresh_date") or row.get("published"),
        "rated_at": datetime.now().isoformat(timespec="seconds"),
        "model": model, "emb": emb_to_text(emb) if emb is not None else None,
        "query": str(row.get("query") or ""), "pattern": str(row.get("pattern") or ""),
    }
