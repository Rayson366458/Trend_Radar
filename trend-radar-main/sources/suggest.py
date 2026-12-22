"""Search-box suggestions (Google Autocomplete, Bing as a fallback): what people really
type about a topic. Free, no key, no SerpApi. Used to propose new search phrasings, which
the query board then tries on free Bing and keeps only if they find good pictures."""
import re

import requests

GOOGLE = "https://suggestqueries.google.com/complete/search"
BING = "https://api.bing.com/osjson.aspx"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0"}

# suggestions about making, buying cheap or printing things - not design news
SKIP = re.compile(r"\b(diy|craft|crafts|printable|printables|free|svg|png|clipart|template|templates|how|"
                  r"near me|recipe|recipes|cricut|decorat\w*|ideas?|tutorial|drawing|draw|colou?ring|"
                  r"cheap|wholesale|bulk|amazon|walmart|target|kmart|dollar|shopee|lazada|etsy|ebay|"
                  r"song|lyrics|game|meme|movie|svg|vector|coloring|kids|toddler|opener|holder|lamp|"
                  r"whatsapp|gbwhatsapp|apk|download|mod|app|recorder|instrument|calendar|date|dates|"
                  r"packages|package holidays?|inclusive|travel|hotel|hotels|cruise|flights?|deals?|uk|ireland|usa)\b")
GOOD = re.compile(r"\b(design|designs|edition|limited|collection|packaging|label|labels|launch|collab\w*|"
                  r"gift set|luxury|special|new|\d{4})\b")


SHORT_OK = set("""wine gin rum oak gold red blue pink mini cola beer tea soda milk tin jar can box cup mug
art new set kit cap lid ink foil pet eco oil spa rose snow star tree bell deer toy lux mint jade silk wood
glass gift cake food lamb goat duck fish lion bear cat dog fox owl rice sake soju pack bag tube hamper
coke pepsi dior coach gucci lego moet ikea muji""".split())


def _odd(word: str, known: list[str]) -> bool:
    """Typos and cut-off words from autocomplete ("bottleber", "anyd")."""
    if not word.isalpha():
        return not re.fullmatch(r"20\d\d", word)
    if any(k in word and k != word for k in known if len(k) > 3):
        return True
    return len(word) <= 4 and word not in SHORT_OK


def _get(url, params, timeout=8):
    r = requests.get(url, params=params, headers=UA, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    return [s for s in data[1] if isinstance(s, str)] if isinstance(data, list) and len(data) > 1 else []


def suggest(seed: str, gl: str = "sg", hl: str = "en") -> tuple[list[str], str]:
    """Suggestions for one seed, and which engine answered."""
    try:
        got = _get(GOOGLE, {"client": "firefox", "q": seed, "gl": gl, "hl": hl})
        if got:
            return got, "google"
    except Exception:
        pass
    try:
        return _get(BING, {"query": seed, "market": "en-SG"}), "bing"
    except Exception:
        return [], ""


def seeds(topic: str, objects: list[str], year: int) -> list[str]:
    t = topic.strip().lower()
    if objects:
        out = []
        for o in objects[:3]:
            out += [f"{t} {o}", f"{t} {year} {o}", f"{t} {o} design", f"{t} limited edition {o}",
                    f"{t} {o} packaging"]
        return out
    return [f"{t} packaging", f"{t} {year} packaging", f"{t} limited edition", f"{t} gift set",
            f"{t} {year} collection", f"{t} design {year}"]


def ideas(topic: str, objects: list[str], year: int, limit: int = 12) -> list[dict]:
    """Ranked, filtered suggestions: [{"text", "engine", "seed"}]. Must mention the topic and,
    with extra keywords, one of the objects."""
    t_words = [w for w in re.findall(r"[a-z0-9']+", topic.lower()) if len(w) > 2]
    objs = [o.lower() for o in objects]
    seen, out = set(), []
    for seed in seeds(topic, objects, year):
        got, engine = suggest(seed)
        for s in got:
            s = " ".join(s.lower().split())
            if s in seen or s == seed:
                continue
            seen.add(s)
            if t_words and not any(w in s for w in t_words):
                continue
            if objs and not any(o in s for o in objs):
                continue
            if SKIP.search(s):
                continue
            known = t_words + [w for o in objs for w in o.split()]
            novel = [w for w in s.split() if w not in seed.split() and w not in known]
            if any(_odd(w, known) for w in novel):
                continue
            years = [int(y) for y in re.findall(r"\b(20\d\d)\b", s)]
            if any(y < year for y in years):       # "christmas 2024 ..." is old news
                continue
            out.append({"text": s, "engine": engine, "seed": seed, "good": bool(GOOD.search(s))})
    out.sort(key=lambda d: not d["good"])
    return out[:limit]
