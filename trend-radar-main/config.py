"""Trend Radar settings - product & packaging design trends.

Defines the searches, what to keep / throw away, the tag words used to name
themes, and the design-magazine feeds. Edit freely. (Kept as a MODES dict with a
single entry so another mode could be added later.)
"""
from datetime import date

YEAR = date.today().year

# Topic -> related words (used to match magazine articles and score topic fit).
TOPIC_SYNONYMS = {
    "christmas": ["christmas", "xmas", "holiday", "festive", "noel", "advent"],
    "valentine": ["valentine", "valentines", "valentine's", "romantic"],
    "lunar new year": ["lunar new year", "chinese new year", "cny", "spring festival"],
    "chinese new year": ["chinese new year", "lunar new year", "cny", "spring festival"],
    "mid-autumn": ["mid-autumn", "mooncake", "lantern festival"],
    "hari raya": ["hari raya", "raya", "eid", "lebaran", "ramadan"],
    "deepavali": ["deepavali", "diwali", "festival of lights"],
    "halloween": ["halloween", "spooky"],
    "new year": ["new year", "nye", "countdown"],
    "mother's day": ["mother's day", "mothers day"],
    "wedding": ["wedding", "bridal"],
}

# Usual month of each festival, so searches use its NEXT occurrence: in November,
# "Lunar New Year" means the one in early 2027, whose designs are being launched now.
FESTIVAL_MONTH = {"christmas": 12, "valentine": 2, "lunar new year": 2, "chinese new year": 2,
                  "mid-autumn": 9, "hari raya": 3, "deepavali": 11, "halloween": 10,
                  "new year": 1, "mother's day": 5, "easter": 4, "ramadan": 2}
# Chinese zodiac by Lunar New Year (Gregorian year in which it starts)
ZODIAC = {2026: "horse", 2027: "goat", 2028: "monkey", 2029: "rooster", 2030: "dog",
          2031: "pig", 2032: "rat", 2033: "ox", 2034: "tiger", 2035: "rabbit", 2036: "dragon"}


def _best_key(t: str, table: dict):
    """Longest festival name contained in the topic ('lunar new year' beats 'new year')."""
    hits = [k for k in table if k in t]
    return max(hits, key=len) if hits else None


def topic_year(topic: str) -> int:
    key = _best_key(topic.lower(), FESTIVAL_MONTH)
    month = FESTIVAL_MONTH[key] if key else None
    today = date.today()
    if month is None or month >= today.month:
        return today.year
    return today.year + 1


COLOURS = ["red", "burgundy", "green", "emerald", "gold", "silver", "metallic", "black",
           "white", "cream", "beige", "brown", "pink", "pastel", "navy", "blue",
           "purple", "orange", "yellow", "multicolour"]

MODES = {
    # ------------------------------------------------------------------ PRODUCT
    "Product design": {
        # Tuned on 25 Nov 2026 with free Bing searches (ci_lab_queries.py): each phrasing scored
        # on how many pictures were on-target design, showed the object, and were recent.
        # Topic only (e.g. "Christmas"), best first - the first ones are also used for the
        # optional Google top-up:
        "templates": [
            "{t} {y} gift set design",                 # most fresh designs (14-15 per search)
            "{t} {y} limited edition packaging",
            "{t} {y} packaging design",
            "{t} {y} special edition packaging",
            "{t} {y} new launch packaging",
            "{t} packaging design site:behance.net",   # design showcase (often older work)
            "{t} {y} site:thedieline.com",
        ],
        # Topic + object (extra keyword, e.g. "bottle"). "packaging design" and "gift" phrasings
        # found mostly other things (20-37% bottles); these found 50-90%:
        "object_templates": [
            "{t} limited edition {o} {y}",
            "{t} {y} {o} collaboration",
            "{t} {o} {y} launch",
            "festive {o} design {y} {t}",
            "{t} special edition {o} {y}",
            "{t} {y} {o} label design",
            "{t} {o} design site:behance.net",
            "{t} {o}",                                 # plain, like typing it into Google: clear product shots
            "{t} {o} design",
        ],
        # Google reads at most 32 words per search, so this list is kept short.
        "negative_terms": ("-clipart -template -mockup -printable -recipe "
                           "-site:amazon.com -site:amazon.in -site:shein.com -site:temu.com "
                           "-site:lazada.sg -site:shopee.sg -site:aliexpress.com -site:alibaba.com "
                           "-site:made-in-china.com -site:etsy.com -site:ebay.com -site:walmart.com "
                           "-site:redbubble.com -site:tiktok.com -site:freepik.com -site:shutterstock.com "
                           "-site:poshmark.com -site:mercari.com -site:depop.com -site:carousell.sg -site:carousell.ph -site:carousell.com.my -site:carousell.com"),
        "keep_prompts": [
            "a professional product photo",
            "a photo of product packaging design",
            "a photo of a bottle with a designed label",
            "a photo of a designed gift box",
            "a photo of a jar or tin with festive packaging",
            "a limited edition product on a shelf",
            "a photo of cosmetics or perfume packaging",
            "a photo of a designed household object",
        ],
        "reject_prompts": [
            "a photo of a person wearing clothes",
            "a t-shirt or piece of clothing",
            "a photo of food or a dish on a plate",
            "a photo of a decorated living room interior",
            "a photo of a building, restaurant or architecture",
            "a photo of a car or vehicle",
            "a screenshot, poster or text graphic",
            "a cartoon, clip art or vector illustration",
            "a photo of a landscape or city",
            "a photo of a pet or animal",
            "a logo",
            "a flat packaging template or dieline drawing",
            "an online shop advert with product specification text",
            "a photo of a family celebrating at home",
            "a chart, graph or infographic",
            "a photo of an empty room or office",
            "a magazine or catalogue cover",
            "a promotional flyer or giveaway advertisement",
            "people at a festive dinner table",
            "a website or app screenshot",
        ],
        "baseline": "a photo of plain everyday product packaging",
        "topic_prompts": ["{k} themed packaging design", "{k} limited edition product"],
        "facet_prompt": "a photo of {v} product packaging",
        "vocab": {
            "colour": COLOURS,
            "material": ["clear glass", "frosted glass", "gold foil", "metallic tin", "kraft paper",
                         "matte paper", "embossed paper", "velvet", "wood", "ceramic",
                         "plastic", "fabric wrap"],
            "form": ["bottle", "jar", "gift box", "tin can", "bag", "tube", "candle",
                     "advent calendar", "pouch", "ornament", "set of small boxes", "cup or mug"],
            "style": ["minimalist", "illustrated", "retro vintage", "luxury", "playful cartoon",
                      "nordic scandinavian", "art deco", "maximalist", "hand-drawn",
                      "bold typographic", "traditional asian"],
            "motif": ["snowflakes", "stars", "reindeer", "santa claus", "pine forest",
                      "ribbons and bows", "geometric pattern", "flowers", "animals",
                      "dragon or zodiac", "lanterns", "no motif"],
        },
        "name_facets": ["colour", "material", "style", "form"],
        # All checked working from GitHub's servers on 20 Nov 2026 (ci_models.py probe).
        "feeds": [
            "https://thedieline.com/feed/",
            "https://packagingoftheworld.com/feed",
            "https://bpando.org/feed/",
            "https://www.behance.net/feeds/projects?field=packaging",
            "https://www.dezeen.com/design/feed/",
            "https://www.designboom.com/feed/",
            "https://mindsparklemag.com/feed/",
            "https://design-milk.com/feed/",
            "https://www.yankodesign.com/feed/",
            "https://www.creativeboom.com/feed/",
            "https://www.wallpaper.com/feeds.xml",
        ],
        "model": "SigLIP (general, best for products)",
        "brief_role": "product and packaging design trend analyst",
        "subject": "product and packaging design",
    },
}
DEFAULT_MODE = "Product design"

# Sites where designers, agencies and award schemes publish packaging/product work.
CURATED_SITES = ["behance.net", "thedieline.com", "packagingoftheworld.com", "worldbranddesign.com",
                 "pentawards.com", "bpando.org", "dezeen.com", "designboom.com"]
CURATED = "(" + " OR ".join(f"site:{d}" for d in CURATED_SITES) + ")"

# Image model. SigLIP (google/siglip-base-patch16-224) run with ONNX Runtime from the
# Hugging Face repo of ONNX exports below - no PyTorch needed. Measured in CI (24 Nov 2026):
# fp16 files, weight pre-packing off, basic optimisation -> ~0.97 GB peak (PyTorch: ~2.3 GB),
# same embeddings as the PyTorch model (cosine >= 0.999), so earlier ratings stay valid.
MODELS = {
    "SigLIP (general, best for products)": {"backend": "onnx", "repo": "Xenova/siglip-base-patch16-224",
                                            "variant": "_fp16", "scale": 115.5},
}

DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5"

# Where the curator's ratings are saved permanently (branch 'user-data'), via GITHUB_TOKEN.
CURATOR_REPO = "davidd398/trend-radar"

USER_AGENT = "Mozilla/5.0 (compatible; TrendRadar/0.2; personal design research)"
PER_DOMAIN_DELAY_S = 1.0   # be polite: >= 1 s between requests to the same website
CDN_DELAY_S = 0.25         # image delivery networks (Behance, Google thumbnails) are built for volume
CDN_HINTS = ("cdn", "gstatic.com", "googleusercontent.com", "behance.net", "cloudfront.net",
             "wp.com", "squarespace", "shopify", "akamaized", "imgix", "fbcdn")
MAX_IMAGE_SIDE = 512       # stored pictures (the model looks at 224 px; the app shows ~250 px)
FRESH_WINDOW_DAYS = 120        # "fresh" = published within this many days
DEFAULT_TOPIC_KEEP_PCT = 100   # searches are already on-topic; lower in the app to tighten
THEME_TAG_MIN_SHARE = 0.35     # a tag only names a theme if >= 35% of its images share it

# Sites whose full-size images always refuse downloads (login walls): go straight
# to the search engine's thumbnail instead of trying.
THUMBNAIL_ONLY_DOMAINS = ("instagram.com", "fbsbx.com", "facebook.com", "tiktok.com",
                          "threads.net", "x.com", "twitter.com", "xiaohongshu.com")


def extra_terms(extra: str) -> list[str]:
    return [w.strip() for w in extra.split(",") if w.strip()]


def topic_keywords(topic: str, extra: str = "") -> list[str]:
    t = topic.strip().lower()
    words = []
    key = _best_key(t, TOPIC_SYNONYMS) or next((k for k in TOPIC_SYNONYMS if t and t in k), None)
    if key:
        words += TOPIC_SYNONYMS[key]
    words.append(t)
    if any(k in t for k in ("lunar new year", "chinese new year", "cny")):
        animal = ZODIAC.get(topic_year(topic))
        if animal:
            words += [f"year of the {animal}", animal]
    words += [w.lower() for w in extra_terms(extra)]
    return list(dict.fromkeys(w for w in words if w))


# Google News searches (dated launch announcements). 1 SerpApi search each.
NEWS_TEMPLATES = ["{t} {y} limited edition packaging", "{t} {y} packaging design launch"]
NEWS_OBJECT_TEMPLATES = ["{t} {y} limited edition {o}", "{t} {y} {o} launch"]


def expand_news_queries(topic: str, extra: str = "") -> list[str]:
    extras = extra_terms(extra)
    y = topic_year(topic)
    if not extras:
        return [" ".join(tpl.format(t=topic.strip(), y=y).split()) for tpl in NEWS_TEMPLATES]
    return [" ".join(tpl.format(t=topic.strip(), o=extras[i % len(extras)], y=y).split())
            for i, tpl in enumerate(NEWS_OBJECT_TEMPLATES)]


def expand_queries(topic: str, extra: str = "", mode: str = DEFAULT_MODE) -> list[str]:
    """Topic (+ object) -> searches. With extra keywords the object phrasings are used,
    each search taking one of the objects in turn, so the number of searches stays the same."""
    extras = extra_terms(extra)
    y = topic_year(topic)
    if not extras:
        return [" ".join(tpl.format(t=topic.strip(), y=y).split()) for tpl in MODES[mode]["templates"]]
    return [" ".join(tpl.format(t=topic.strip(), o=extras[i % len(extras)], y=y).split())
            for i, tpl in enumerate(MODES[mode]["object_templates"])]


# Design / packaging news sites whose own search has a feed (checked 25 Nov 2026 from the cloud):
# brands' real launches, dated, no search engine in between. {q} = topic (+ object).
SITE_SEARCH_FEEDS = [
    "https://thedieline.com/?s={q}&feed=rss2",
    "https://www.packagingnews.co.uk/?s={q}&feed=rss2",
]
