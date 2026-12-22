"""Image understanding: embeddings, on-target gate, topic fit, dedupe, themes."""
import hashlib
import os

import imagehash
import numpy as np
import pandas as pd
from PIL import Image
from sklearn.cluster import KMeans

import config


# ---------------------------------------------------------------------------
# Embedders
# ---------------------------------------------------------------------------
def _release_memory():
    import ctypes
    import gc
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)   # give freed memory back to the OS (Linux)
    except Exception:
        pass


class OnnxEmbedder:
    """Same SigLIP model, run with ONNX Runtime instead of PyTorch (no torch import).

    Low memory: the image half and the text half are loaded only while they are used
    and freed straight after, so the app never holds both (keep=True keeps them loaded).
    Text embeddings are cached, so the fixed prompts are only computed once per process.
    Measured in CI: fp32 ONNX matches the PyTorch model (cosine >= 0.999); the
    'quantized' files were too lossy (only 69% same zero-shot decisions)."""

    MEAN, STD, SIZE, CONTEXT = 0.5, 0.5, 224, 64

    def __init__(self, repo: str, variant: str = "", scale: float = 115.5, keep: bool = False,
                 batch: int = 8, threads: int | None = None):
        import string

        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer
        self.repo, self.sfx, self.keep, self.batch = repo, variant, keep, batch
        self.threads = threads or (os.cpu_count() or 2)
        self.paths = {k: hf_hub_download(repo, f"onnx/{k}_model{variant}.onnx") for k in ("vision", "text")}
        self.tok = Tokenizer.from_file(hf_hub_download(repo, "tokenizer.json"))
        pad = self.tok.token_to_id("</s>")
        self.tok.enable_padding(length=self.CONTEXT, pad_id=1 if pad is None else pad, pad_token="</s>")
        self.tok.enable_truncation(max_length=self.CONTEXT)
        self._punct = str.maketrans("", "", string.punctuation)
        self.scale = scale
        self._sess: dict = {}
        self._text_cache: dict[str, np.ndarray] = {}

    def _session(self, kind: str):
        if kind not in self._sess:
            import onnxruntime as ort
            so = ort.SessionOptions()
            so.enable_cpu_mem_arena = False
            so.enable_mem_pattern = False
            so.intra_op_num_threads = self.threads
            # Pre-packing copies every weight matrix into a second, faster layout: roughly
            # doubles memory. Optimisation level 'basic' avoids more copies at load time.
            if os.environ.get("TREND_RADAR_ORT_PREPACK", "0") != "1":
                so.add_session_config_entry("session.disable_prepacking", "1")
            so.graph_optimization_level = {
                "none": ort.GraphOptimizationLevel.ORT_DISABLE_ALL,
                "basic": ort.GraphOptimizationLevel.ORT_ENABLE_BASIC,
                "all": ort.GraphOptimizationLevel.ORT_ENABLE_ALL,
            }[os.environ.get("TREND_RADAR_ORT_OPT", "basic")]
            self._sess[kind] = ort.InferenceSession(self.paths[kind], so, providers=["CPUExecutionProvider"])
        return self._sess[kind]

    def _done(self, kind: str):
        if not self.keep and kind in self._sess:
            del self._sess[kind]
            _release_memory()

    @staticmethod
    def _out(sess, names):
        outs = [o.name for o in sess.get_outputs()]
        return next((n for n in names if n in outs), outs[-1])

    def _canon(self, text: str) -> str:     # open_clip's 'canonicalize' cleaning for SigLIP
        t = text.replace("_", " ").translate(self._punct).lower()
        return " ".join(t.split()).strip()

    def token_ids(self, texts):
        return np.array([e.ids for e in self.tok.encode_batch([self._canon(t) for t in texts])], dtype=np.int64)

    def _pixels(self, path):
        im = Image.open(path).convert("RGB").resize((self.SIZE, self.SIZE), Image.BICUBIC)
        x = (np.asarray(im, dtype=np.float32) / 255.0 - self.MEAN) / self.STD
        return x.transpose(2, 0, 1)

    def images(self, paths, batch=None, progress=None):
        batch = batch or self.batch
        out = []
        try:
            sess = self._session("vision")
            name_in, name_out = sess.get_inputs()[0].name, self._out(sess, ("image_embeds", "pooler_output"))
            for i in range(0, len(paths), batch):
                x = np.stack([self._pixels(p) for p in paths[i:i + batch]])
                out.append(self._norm(sess.run([name_out], {name_in: x})[0]))
                if progress:
                    progress(min(i + batch, len(paths)), len(paths))
        finally:
            self._done("vision")
        return np.concatenate(out) if out else np.zeros((0, 1))

    def texts(self, texts):
        todo = [t for t in dict.fromkeys(texts) if t not in self._text_cache]
        if todo:
            try:
                sess = self._session("text")
                ins = [i.name for i in sess.get_inputs()]
                name_out = self._out(sess, ("text_embeds", "pooler_output"))
                for i in range(0, len(todo), 32):
                    ids = self.token_ids(todo[i:i + 32])
                    feed = {n: (ids if "input_ids" in n else np.ones_like(ids)) for n in ins}
                    for t, v in zip(todo[i:i + 32], self._norm(sess.run([name_out], feed)[0])):
                        self._text_cache[t] = v
            finally:
                self._done("text")
        return np.stack([self._text_cache[t] for t in texts])

    @staticmethod
    def _norm(e):
        e = np.asarray(e, dtype=np.float32)
        return e / np.linalg.norm(e, axis=1, keepdims=True)


class OfflineTestEmbedder:
    """Fake embedder for testing the app without downloading a model.
    Enabled only with TREND_RADAR_OFFLINE_TEST=1. Results are meaningless."""
    scale = 100.0

    def _vec(self, key: str):
        rng = np.random.default_rng(int(hashlib.md5(key.encode()).hexdigest()[:8], 16))
        v = rng.normal(size=64)
        return v / np.linalg.norm(v)

    def images(self, paths, batch=32, progress=None):
        vs = []
        for p in paths:
            arr = np.asarray(Image.open(p).convert("RGB").resize((8, 8)), dtype=float).ravel()[:64]
            v = arr - arr.mean() + 1e-6
            vs.append(v / np.linalg.norm(v))
        if progress:
            progress(len(paths), len(paths))
        return np.array(vs)

    def texts(self, texts):
        return np.array([self._vec(t) for t in texts])


def load_embedder(model_label: str):
    if os.environ.get("TREND_RADAR_OFFLINE_TEST") == "1":
        return OfflineTestEmbedder()
    m = config.MODELS[model_label]
    return OnnxEmbedder(m["repo"], variant=m.get("variant", ""), scale=m.get("scale", 115.5))


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def _softmax(x):
    x = x - x.max(axis=1, keepdims=True)
    e = np.exp(x)
    return e / e.sum(axis=1, keepdims=True)


def score(df: pd.DataFrame, emb: np.ndarray, embedder, keywords: list[str],
          mode: str = config.DEFAULT_MODE) -> pd.DataFrame:
    """Adds keep_score (0-1: is this the kind of image we want?), reject_reason,
    topic_score (relative fit to the topic), and one tag per vocabulary facet."""
    m = config.MODES[mode]
    df = df.copy()
    keep, reject = m["keep_prompts"], m["reject_prompts"]
    p = _softmax(embedder.scale * emb @ embedder.texts(keep + reject).T)
    df["keep_score"] = p[:, :len(keep)].sum(axis=1)
    df["reject_reason"] = [reject[i].replace("a photo of ", "")
                           for i in p[:, len(keep):].argmax(axis=1)]
    # topic fit = similarity to topic-themed prompts minus a plain, untheme'd baseline
    topic_prompts = [tpl.format(k=k) for k in keywords for tpl in m["topic_prompts"]]
    tt = embedder.texts(topic_prompts)
    base = embedder.texts([m["baseline"]])
    df["topic_score"] = (emb @ tt.T).max(axis=1) - (emb @ base.T)[:, 0]
    for facet, values in m["vocab"].items():
        tv = embedder.texts([m["facet_prompt"].format(v=v) for v in values])
        df[facet] = [values[i] for i in (emb @ tv.T).argmax(axis=1)]
    return df


# ---------------------------------------------------------------------------
# "Does the picture actually show the requested object?" (e.g. extra keyword "bottle")
# ---------------------------------------------------------------------------
OBJECT_ALTERNATIVES = ["box", "gift box", "jar", "tin can", "bag", "tube", "candle", "pouch",
                       "cup or mug", "jewellery", "watch", "clothing", "shoes", "toy", "food or dessert",
                       "cosmetics compact", "bottle", "glass", "card or paper print", "room interior",
                       "person", "christmas tree", "poster or text", "chocolate"]


def object_score(emb: np.ndarray, embedder, obj: str) -> np.ndarray:
    """Probability (0-1) that each picture's main subject is `obj`, against other products."""
    if len(emb) == 0:
        return np.zeros(0)
    o = obj.strip().lower()
    alts = [a for a in OBJECT_ALTERNATIVES if o not in a and a not in o]
    mine = [f"a photo of a {o}", f"a product photo of a {o}", f"a {o} with a designed label or packaging"]
    # the model also reads text: a flyer saying "Box" must not count as a box
    sinks = [f"a poster or flyer with the word {o} written on it", f"a brand logo containing the word {o}",
             "a magazine or catalogue cover", "an advertisement with people in it",
             "people at a festive dinner table", "a website screenshot"]
    texts = mine + [f"a photo of a {a}" for a in alts] + sinks
    p = _softmax(embedder.scale * emb @ embedder.texts(texts).T)
    return p[:, :len(mine)].sum(axis=1)


# "Promotion-like" pictures - the product presented, as in a press release or advert - versus
# pictures of people using or wearing it, collages and screenshots (hard to study a design from).
SHOT_GOOD = ["a professional studio product photo", "an official press photo of a product",
             "an advertising key visual with the product in focus", "a styled product photo with festive props",
             "a close-up photo of product packaging", "a product and its gift box on a table"]
SHOT_BAD = ["a photo of a person wearing clothes", "a photo of people at a party", "a lifestyle photo of people",
            "a person holding a product next to their face", "a man presenting products on television",
            "a collage of many different products", "a gift guide with many products",
            "a screenshot of a phone, app or website", "a photo of a smartphone or gadget",
            "a crowd of people in a shop", "a photo of food on a table"]


def shot_score(emb: np.ndarray, embedder) -> np.ndarray:
    """Probability (0-1) that each picture presents the product itself (studio / press / advert)."""
    if len(emb) == 0:
        return np.zeros(0)
    p = _softmax(embedder.scale * emb @ embedder.texts(SHOT_GOOD + SHOT_BAD).T)
    return p[:, :len(SHOT_GOOD)].sum(axis=1)


def dedupe(df: pd.DataFrame, emb: np.ndarray, phash_dist: int = 8, cos_thr: float = 0.93):
    """Drops exact/near duplicates. Returns (df, emb) filtered."""
    keep, hashes = [], []
    for i, path in enumerate(df["path"]):
        try:
            h = imagehash.phash(Image.open(path))
        except Exception:
            continue
        if any(h - prev <= phash_dist for prev in hashes):
            continue
        if keep and (emb[keep] @ emb[i]).max() > cos_thr:
            continue
        hashes.append(h)
        keep.append(i)
    return df.iloc[keep].reset_index(drop=True), emb[keep]


# ---------------------------------------------------------------------------
# Themes
# ---------------------------------------------------------------------------
def auto_k(n: int) -> int:
    return int(np.clip(round(np.sqrt(n / 3)), 2, 12)) if n >= 6 else 1


def themes(df: pd.DataFrame, emb: np.ndarray, embedder, k: int | None = None,
           mode: str = config.DEFAULT_MODE):
    """Clusters images into visual themes and names them from the vocabulary.
    Returns (df with 'theme' column, list of theme dicts sorted by size)."""
    n = len(df)
    if n == 0:
        return df.assign(theme=[]), []
    k = min(k or auto_k(n), n)
    labels = np.zeros(n, int) if k == 1 else KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(emb)
    df = df.copy()
    df["theme"] = labels
    global_centroid = emb.mean(axis=0)
    global_centroid /= np.linalg.norm(global_centroid)
    out = []
    for c in range(k):
        idx = np.where(labels == c)[0]
        if len(idx) == 0:
            continue
        centroid = emb[idx].mean(axis=0)
        centroid /= np.linalg.norm(centroid)
        # theme name = most common tag per facet among its images
        m = config.MODES[mode]
        facets, shares = {}, {}
        for f in m["vocab"]:
            if f in df:
                vc = df.iloc[idx][f].value_counts(normalize=True)
                facets[f], shares[f] = vc.index[0], round(float(vc.iloc[0]), 2)
        # Name the theme by what sets it apart from the other themes: for each facet, the
        # value whose similarity to this theme's centre most exceeds its similarity to the
        # centre of all images.
        # Only values actually common in this theme are eligible (colour tags are the
        # least reliable, so they need a clear majority).
        distinct = {}
        sub_tags = df.iloc[idx]
        for f in m["name_facets"]:
            vals = m["vocab"][f]
            share = sub_tags[f].value_counts(normalize=True)
            min_share = 0.4 if f == "colour" else 0.25
            ok = [i for i, v in enumerate(vals) if share.get(v, 0) >= min_share]
            if not ok:
                continue
            tv = embedder.texts([m["facet_prompt"].format(v=vals[i]) for i in ok])
            lift = tv @ centroid - tv @ global_centroid
            j = int(lift.argmax())
            distinct[f] = (vals[ok[j]], float(lift[j]))
        ranked = sorted((v for v in distinct.items() if v[1][0] not in ("solid", "no motif")),
                        key=lambda kv: -kv[1][1])
        keep = {f for f, _ in ranked[:3]}
        name_parts = [distinct[f][0] for f in m["name_facets"] if f in keep]
        if k == 1 or not name_parts:   # one theme: nothing to contrast with, use the most common tags
            name_parts = [facets[f] for f in m["name_facets"] if f in facets][:3]
        dist = emb[idx] @ centroid
        reps = idx[dist.argsort()[::-1][:6]]
        sub = df.iloc[idx]
        out.append({
            "theme": int(c),
            "name": " · ".join(dict.fromkeys(name_parts)).title(),
            "facets": facets,
            "facet_shares": shares,
            "size": int(len(idx)),
            "share": round(len(idx) / n, 3),
            "sources": sub["source"].str.split(":").str[0].value_counts().to_dict(),
            "sites": sub["site"].value_counts().head(5).to_dict(),
            "avg_topic_score": round(float(sub["topic_score"].mean()), 4),
            "rep_paths": df.iloc[reps]["path"].tolist(),
        })
    out.sort(key=lambda t: (-t["size"], -t["avg_topic_score"]))
    return df, out


def apply_filters(df: pd.DataFrame, emb: np.ndarray, embedder, thr: float, pct: int,
                  k: int | None = None, mode: str = config.DEFAULT_MODE):
    """Keep images with keep_score >= thr, then the top pct % by topic fit.
    Returns (kept df with 'theme', theme list, rejected df with 'why')."""
    kept_mask = df["keep_score"] >= thr
    if kept_mask.any():
        cut = df.loc[kept_mask, "topic_score"].quantile(1 - pct / 100)
        kept_mask &= df["topic_score"] >= cut
    kept = df[kept_mask]
    kdf, tlist = themes(kept.reset_index(drop=True), emb[kept.index.to_numpy()], embedder,
                        k or None, mode)
    rejected = df[~kept_mask].copy()
    rejected["why"] = [f"off-target (looks like {r})" if s < thr else "weak match to topic"
                       for s, r in zip(rejected["keep_score"], rejected["reject_reason"])]
    return kdf, tlist, rejected
