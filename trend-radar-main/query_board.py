"""The query board: every search phrasing gets a running score, so the app tunes its own
keywords and only spends SerpApi on phrasings that proved good on free Bing.

A phrasing is stored as a pattern - the search with the topic, object and year swapped
for {t}, {o}, {y} - so "Christmas limited edition bottle 2026" teaches the app about
"{t} limited edition {o} {y}" for every festival and object.

Score of one search in one run (0-1): the share of its pictures that are on target
(show the object, or pass the product-design gate), weighted by date
(✅ recent 1, 🟡 no date 0.5, ❌ old 0). Her 👍 / 👎 / 🕰 on pictures a search found add or
subtract on top. Saved to `query_board.json` next to her ratings (GitHub when set)."""
import math
import re
from datetime import date

import numpy as np

import config

BOARD = "query_board.json"
PRIOR_Q = 0.25            # assumed score of a phrasing never tried
EXPLORE = 0.15            # bonus for little-tried phrasings (UCB)
MIN_RESULTS = 15         # scores are divided by at least this many results
FRESH_W = {"fresh": 1.0, "unknown": 0.5, "old": 0.0}
SOURCES = {"template": "tuned list", "autocomplete": "Google Autocomplete", "keybert": "KeyBERT",
           "brand": "brand list", "brand_news": "brand seen in news", "trending": "rising on Google Trends",
           "manual": "typed by you"}


def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def scope_of(topic: str, objects: list[str]) -> str:
    return (_slug(topic) + ("+" + "+".join(sorted(o.lower() for o in objects)) if objects else ""))


def pattern_of(query: str, topic: str, objects: list[str], year: int) -> str:
    p = " " + " ".join(query.lower().split()) + " "
    p = p.replace(f" {topic.strip().lower()} ", " {t} ")
    for o in sorted(objects, key=len, reverse=True):
        p = re.sub(rf"(?<= ){re.escape(o.lower())}(?= )", "{o}", p)
    p = re.sub(rf"(?<= ){year}(?= )", "{y}", p)
    return p.strip()


def fill(pattern: str, topic: str, obj: str, year: int) -> str:
    return " ".join(pattern.replace("{t}", topic.strip()).replace("{o}", obj or "")
                    .replace("{y}", str(year)).split())


def kind_of(pattern: str) -> str:
    return "object" if "{o}" in pattern else "topic"


# ------------------------------------------------------------------ the board itself
def empty() -> dict:
    return {"patterns": {}, "version": 1}


def key(scope: str, pattern: str) -> str:
    return f"{scope}|{pattern}"


def entries(board: dict, scope: str, kind: str) -> dict:
    """Patterns usable for this topic: global ones (tuned templates) + ones found for this scope."""
    out = {}
    for k, e in board.get("patterns", {}).items():
        sc, pat = k.split("|", 1)
        if kind_of(pat) == kind and sc in ("", scope):
            out[pat] = e
    return out


def her_votes(ratings: dict) -> dict:
    """pattern -> (likes, dislikes) from her ratings (entries remember the pattern that found them)."""
    votes = {}
    for r in ratings.values():
        p = r.get("pattern")
        if not p:
            continue
        lk, dk = votes.get(p, (0, 0))
        votes[p] = (lk + (r.get("verdict") == "good"), dk + (r.get("verdict") in ("bad", "outdated")))
    return votes


def value(e: dict, votes=(0, 0)) -> float:
    """Expected quality: average run score, nudged by her votes."""
    n = e.get("n", 0)
    q = (e.get("q", PRIOR_Q) * n + PRIOR_Q) / (n + 1)      # shrink towards the prior when untried
    lk, dk = votes
    return q + 0.15 * (lk - dk) / (lk + dk + 2)


def priority(e: dict, total_runs: int, votes=(0, 0)) -> float:
    return value(e, votes) + EXPLORE * math.sqrt(math.log(total_runs + 2) / (e.get("n", 0) + 1))


def retired(e: dict, votes=(0, 0)) -> bool:
    return e.get("n", 0) >= 3 and e.get("q", 0) < 0.05 and votes[0] == 0


# ------------------------------------------------------------------ planning a search
def brand_pattern(brand: str, has_object: bool) -> str:
    b = " ".join(brand.replace("{", "").replace("}", "").split())
    return f"{b} {{t}} {{y}} {{o}}" if has_object else f"{b} {{t}} {{y}} limited edition"


def brand_pool(board: dict, topic: str, objects: list[str]) -> list[tuple[str, str]]:
    """(brand, source): brands seen in recent news for this topic first, then the starter list."""
    import brands
    seen = board.get("brands", {}).get(scope_of(topic, objects), [])
    pool = [(b, "brand_news") for b in seen] + [(b, "brand") for b in brands.starter(objects, topic)]
    out, keys = [], set()
    for b, src in pool:
        if b.lower() not in keys:
            keys.add(b.lower())
            out.append((b, src))
    return out


def plan(topic: str, extra: str, board: dict, ratings: dict, suggestions: list[dict],
         n: int = 10, n_new: int = 3, n_brands: int = 0) -> list[dict]:
    """Which searches to run on free Bing: the best-scoring known phrasings, plus a few
    new ones (Google Autocomplete / KeyBERT) to try. Returns
    [{"query", "pattern", "source", "value", "new"}], best first."""
    objects = config.extra_terms(extra)
    year = config.topic_year(topic)
    scope = scope_of(topic, objects)
    kind = "object" if objects else "topic"
    votes = her_votes(ratings)
    known = entries(board, scope, kind)
    tpl_key = "object_templates" if objects else "templates"
    for i, tpl in enumerate(config.MODES[config.DEFAULT_MODE][tpl_key]):
        known.setdefault(tpl, {"source": "template", "n": 0, "q": PRIOR_Q - 0.01 * i})
    total = sum(e.get("n", 0) for e in known.values())
    ranked = sorted(((pat, e) for pat, e in known.items() if not retired(e, votes.get(pat, (0, 0)))),
                    key=lambda pe: -priority(pe[1], total, votes.get(pe[0], (0, 0))))

    # new phrasings: untried KeyBERT ones on the board, then fresh Autocomplete suggestions
    new = [(pat, e["source"]) for pat, e in ranked if e.get("n", 0) == 0 and e.get("source") == "keybert"][:1]
    for s in suggestions:
        pat = pattern_of(s["text"] if re.search(r"\b20\d\d\b", s["text"]) else f"{s['text']} {year}",
                         topic, objects, year)
        if "{t}" in pat and pat not in known and all(pat != p for p, _ in new):
            new.append((pat, "autocomplete"))
        if len(new) >= n_new:
            break
    # brand searches: best-scoring brands, then untried ones (news-found first)
    brand_picks = []
    if n_brands:
        cands = []
        for i, (b, src) in enumerate(brand_pool(board, topic, objects)):
            pat = brand_pattern(b, bool(objects))
            e = known.get(pat) or {"source": src, "n": 0, "q": PRIOR_Q}
            if retired(e, votes.get(pat, (0, 0))):
                continue
            cands.append((priority(e, total, votes.get(pat, (0, 0))) - 0.001 * i, pat, src))
        brand_picks = [(pat, src) for _, pat, src in sorted(cands, reverse=True)[:n_brands]]
    picks = [(pat, e.get("source", "template")) for pat, e in ranked
             if not (e.get("source") == "keybert" and e.get("n", 0) == 0)
             and e.get("source") not in ("brand", "brand_news")][: max(n - len(new) - len(brand_picks), 1)]
    picks += brand_picks + new
    out = []
    for i, (pat, src) in enumerate(picks):
        obj = objects[i % len(objects)] if objects else ""
        e = known.get(pat, {"n": 0})
        out.append({"query": fill(pat, topic, obj, year), "pattern": pat, "source": src,
                    "value": round(value(e, votes.get(pat, (0, 0))), 3),
                    "new": e.get("n", 0) == 0 and src != "template"})
    return out


def plan_for(queries: list[str], planned: list[dict], topic: str, extra: str) -> list[dict]:
    """Planned rows for the searches actually run (she may have edited the list)."""
    by_q = {p["query"].lower(): p for p in planned}
    objects, year = config.extra_terms(extra), config.topic_year(topic)
    return [by_q.get(q.lower()) or {"query": q, "pattern": pattern_of(q, topic, objects, year),
                                    "source": "manual", "value": PRIOR_Q, "new": True}
            for q in queries]


# ------------------------------------------------------------------ scoring a run
def quality(rows: list[dict], found: dict, on_target: np.ndarray) -> dict:
    """Per search: {"found", "kept", "on", "fresh", "q"}. `rows` are downloaded pictures
    (before de-duplication), `found` = results each search returned, `on_target` aligned with rows."""
    out = {q: {"found": n, "kept": 0, "on": 0, "fresh": 0, "score": 0.0} for q, n in found.items()}
    for r, on in zip(rows, on_target):
        d = out.get(r.get("query"))
        if d is None:
            continue
        d["kept"] += 1
        d["on"] += int(on)
        d["fresh"] += int(r.get("freshness") == "fresh")
        d["score"] += float(on) * FRESH_W.get(r.get("freshness"), 0.5)
    for d in out.values():   # a search with only a handful of results can't score high
        d["q"] = round(d.pop("score") / max(d["found"], d["kept"], MIN_RESULTS), 3)
    return out


def record(board: dict, plan_rows: list[dict], q_by_query: dict, topic: str, extra: str,
           engine: str = "bing") -> dict:
    """Add one run's scores to the board (running average, recent runs count a bit more)."""
    board = board or empty()
    pats = board.setdefault("patterns", {})
    scope = scope_of(topic, config.extra_terms(extra))
    for p in plan_rows:
        d = q_by_query.get(p["query"])
        if not d or d["found"] == 0:
            continue
        k = key("" if p["source"] == "template" else scope, p["pattern"])
        e = pats.setdefault(k, {"source": p["source"], "n": 0, "q": 0.0})
        e["n"] += 1
        w = max(1 / e["n"], 0.3)               # running mean, then an exponential average
        e["q"] = round((1 - w) * e.get("q", 0) + w * d["q"], 4)
        e["last"] = date.today().isoformat()
        e["example"] = p["query"]
        e.setdefault("by_engine", {})[engine] = d["q"]
    return board


def add_brands(board: dict, names: list[str], topic: str, extra: str) -> list[str]:
    """Brands found in this run's recent titles, kept per topic (newest first, at most 25)."""
    scope = scope_of(topic, config.extra_terms(extra))
    lst = board.setdefault("brands", {}).setdefault(scope, [])
    new = [b for b in names if b.lower() not in {x.lower() for x in lst}]
    board["brands"][scope] = (new + lst)[:25]
    return new


def add_phrases(board: dict, phrases: list[str], topic: str, extra: str) -> list[str]:
    """KeyBERT phrases -> untried patterns for this topic. Returns the new patterns."""
    board = board if board is not None else empty()
    objects = config.extra_terms(extra)
    scope = scope_of(topic, objects)
    added = []
    for ph in phrases:
        pat = f"{{t}} {ph} {{o}} {{y}}" if objects else f"{{t}} {ph} {{y}}"
        k = key(scope, pat)
        if k not in board["patterns"]:
            board["patterns"][k] = {"source": "keybert", "n": 0, "q": PRIOR_Q, "phrase": ph}
            added.append(pat)
    return added


def table(board: dict, ratings: dict) -> list[dict]:
    votes = her_votes(ratings)
    out = []
    for k, e in board.get("patterns", {}).items():
        sc, pat = k.split("|", 1)
        lk, dk = votes.get(pat, (0, 0))
        out.append({"Search phrasing": pat, "Found by": SOURCES.get(e.get("source"), e.get("source")),
                    "For": sc or "all topics", "Runs": e.get("n", 0), "Score": e.get("q"),
                    "👍": lk, "👎/🕰": dk, "Example": e.get("example", ""), "Last run": e.get("last", "")})
    return sorted(out, key=lambda r: (-(r["Runs"] > 0), -(r["Score"] or 0)))


def by_source(board: dict) -> dict:
    """Average score of tried phrasings per source - which idea generator works better."""
    agg = {}
    for e in board.get("patterns", {}).values():
        if e.get("n", 0) > 0:
            agg.setdefault(SOURCES.get(e.get("source"), e.get("source")), []).append(e["q"])
    return {s: {"phrasings": len(v), "avg_score": round(float(np.mean(v)), 3)} for s, v in agg.items()}
