"""KeyBERT keyphrases: the words that describe the best pictures (and the ones she 👍),
turned into new search phrasings for next time.

KeyBERT (MIT, vendored in vendor/keybert) runs on a small Model2Vec model (~30 MB, numpy
only, no PyTorch), loaded on first use."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "vendor"))

MODEL = "minishlab/potion-base-8M"
_kb = None

JUNK = set("""buy shop sale sales price prices review reviews best new png jpg jpeg image images photo photos
stock com www amp ltd inc official store online free shipping order delivery pack set pcs piece pieces size
year years day days week month edition limited special launch launches launched release released announces
announced introduces unveils unveiled collection collections design designs designed packaging package box
bottle bottles christmas xmas holiday holidays festive season seasonal gift gifts gifting lunar chinese new
valentine valentines mid autumn festival hari raya deepavali diwali eid easter halloween sg singapore uk usa
youtube tiktok instagram facebook pinterest behance dieline project projects article news
video videos logo logos branding brand brands illustration illustrations vector vectors graphic graphics
mockup mockups template templates portfolio case study studio agency adobe stock""".split())


def _model():
    global _kb
    if _kb is None:
        from keybert import KeyBERT
        from model2vec import StaticModel
        _kb = KeyBERT(StaticModel.from_pretrained(MODEL))
    return _kb


def _clean(t: str) -> str:
    t = re.sub(r"https?://\S+|[|•–—:_/\\()\[\]\"“”]+", " ", str(t))
    return " ".join(t.split())


def extract(titles: list[str], topic: str, objects: list[str], top_n: int = 6, kb=None) -> list[str]:
    """Phrases (1-2 words) that best describe the titles as a whole, without the topic,
    the object, years, shop words or brand-site noise."""
    titles = [_clean(t) for t in titles if isinstance(t, str) and len(t) > 8]
    if len(titles) < 3:
        return []
    from sklearn.feature_extraction.text import CountVectorizer
    skip = JUNK | set(re.findall(r"[a-z]+", topic.lower())) | {w for o in objects for w in o.lower().split()}
    vec = CountVectorizer(ngram_range=(1, 2), stop_words="english", min_df=2,
                          token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]{2,}\b")
    try:
        vec.fit(titles)
    except ValueError:          # nothing appears twice
        return []
    doc = ". ".join(titles)
    cands = [c for c in vec.get_feature_names_out() if not any(w in skip for w in c.split())]
    if not cands:
        return []
    kws = (kb or _model()).extract_keywords(doc, candidates=cands, top_n=top_n * 4, use_mmr=True,
                                            diversity=0.5)
    out = []
    for phrase, _score in kws:
        words = phrase.lower().split()
        if any(w in skip for w in words):
            continue
        if any(set(words) <= set(p.split()) or set(p.split()) <= set(words) for p in out):
            continue
        out.append(phrase.lower())
        if len(out) >= top_n:
            break
    return out
