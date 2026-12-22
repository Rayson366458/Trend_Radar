"""Learning from the curator's ratings.

  taste score   how likely she'd rate an image 👍 (-1 .. +1):
                - fewer than 5 👍 and 5 👎/🕰: similarity to her 👍 minus similarity to her 👎/🕰
                - after that: a small classifier trained on her ratings
  outdated twin an image that looks almost the same as one she marked 🕰
  already rated the same image (or a near copy) she has already judged
"""
import numpy as np

from storage import emb_from_text

MIN_PER_SIDE_TO_TRAIN = 5
OUTDATED_TWIN_SIM = 0.90
SAME_IMAGE_SIM = 0.97


class Taste:
    def __init__(self, ratings: dict, model: str):
        self.ids, self.verdicts, vecs = [], [], []
        for iid, r in ratings.items():
            if r.get("emb") and r.get("model") == model:
                self.ids.append(iid)
                self.verdicts.append(r["verdict"])
                vecs.append(emb_from_text(r["emb"]))
        self.E = np.array(vecs) if vecs else np.zeros((0, 1))
        v = np.array(self.verdicts)
        self.pos, self.neg, self.old = v == "good", np.isin(v, ["bad", "outdated"]), v == "outdated"
        self.clf = None
        if self.pos.sum() >= MIN_PER_SIDE_TO_TRAIN and self.neg.sum() >= MIN_PER_SIDE_TO_TRAIN:
            from sklearn.linear_model import LogisticRegression
            y = self.pos[self.pos | self.neg].astype(int)
            self.clf = LogisticRegression(C=2.0, class_weight="balanced", max_iter=500)
            self.clf.fit(self.E[self.pos | self.neg], y)

    @property
    def n(self):
        return len(self.ids)

    @property
    def mode(self) -> str:
        if self.clf is not None:
            return "learned"
        return "similarity" if self.n else "none"

    def needed_to_learn(self) -> tuple[int, int]:
        return (max(0, MIN_PER_SIDE_TO_TRAIN - int(self.pos.sum())),
                max(0, MIN_PER_SIDE_TO_TRAIN - int(self.neg.sum())))

    def score(self, emb: np.ndarray) -> np.ndarray:
        if self.n == 0 or len(emb) == 0:
            return np.zeros(len(emb))
        if self.clf is not None:
            return self.clf.predict_proba(emb)[:, 1] * 2 - 1
        sims = emb @ self.E.T
        sp = sims[:, self.pos].max(axis=1) if self.pos.any() else np.full(len(emb), 0.5)
        sn = sims[:, self.neg].max(axis=1) if self.neg.any() else np.full(len(emb), 0.5)
        return sp - sn

    def outdated_twin(self, emb: np.ndarray) -> np.ndarray:
        if not self.old.any() or len(emb) == 0:
            return np.zeros(len(emb), bool)
        return (emb @ self.E[self.old].T).max(axis=1) >= OUTDATED_TWIN_SIM

    def previous_verdict(self, emb: np.ndarray) -> list[str | None]:
        """Verdict she gave to the same picture (or a near copy) in an earlier run."""
        if self.n == 0 or len(emb) == 0:
            return [None] * len(emb)
        sims = emb @ self.E.T
        j = sims.argmax(axis=1)
        return [self.verdicts[k] if sims[i, k] >= SAME_IMAGE_SIM else None for i, k in enumerate(j)]
