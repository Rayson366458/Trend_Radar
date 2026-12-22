"""Brand-led searches: festive editions are made by brands, so searching
"Hennessy Lunar New Year 2027 gift box" finds real designs where "Lunar New Year gift box"
finds flyers and shop listings.

Brands come from two places:
- a starter list per kind of product (below; edit freely), picked by the extra keyword;
- brands found in recent news titles ("Rémy Martin introduces its 2026 ...") and her 👍 picks.
Each brand then gets a score on the query board like any other search, so brands whose
searches keep finding nothing fade out and good ones are searched again."""
import re

# kind of product -> brands known for festive / limited-edition packaging (global + Singapore)
STARTER = {
    "spirits": ["Johnnie Walker", "Hennessy", "Rémy Martin", "Martell", "Glenfiddich", "The Macallan",
                "Jameson", "Absolut", "Chivas Regal", "Royal Salute", "Woodford Reserve", "Bombay Sapphire"],
    "champagne": ["Moët & Chandon", "Veuve Clicquot", "Dom Pérignon", "Ruinart", "Perrier-Jouët"],
    "perfume": ["Dior", "Chanel", "Guerlain", "Jo Malone", "Diptyque", "Byredo", "Le Labo", "Penhaligon's"],
    "beauty": ["Lancôme", "Estée Lauder", "Sulwhasoo", "Shiseido", "Charlotte Tilbury", "MAC Cosmetics",
               "L'Occitane", "Aesop", "Laneige"],
    "drinks": ["Coca-Cola", "S.Pellegrino", "Evian", "Starbucks"],
    "drinkware": ["Starbucks", "Stanley", "Owala", "Hydro Flask"],
    "chocolate": ["Lindt", "Godiva", "Ferrero Rocher", "Läderach", "Royce'", "Cadbury", "Toblerone",
                  "Neuhaus"],
    "tea": ["TWG Tea", "Fortnum & Mason", "Mariage Frères", "Harney & Sons", "Nespresso"],
    "biscuits": ["Royal Dansk", "Walkers Shortbread", "Kjeldsens", "Jules Destrooper", "Fortnum & Mason"],
    "candles": ["Diptyque", "Jo Malone", "Yankee Candle", "Bath & Body Works", "Byredo"],
    "luxury": ["Tiffany & Co.", "Louis Vuitton", "Gucci", "Harrods", "Pop Mart", "Lego"],
    "bath": ["Lush", "Aesop", "L'Occitane", "Sabon", "Rituals", "The Body Shop", "Molton Brown", "Jo Malone",
             "Diptyque", "Dr. Teal's"],
    "genz": ["Glossier", "Rhode", "Bubble Skincare", "Starface", "Sol de Janeiro", "Summer Fridays", "Fenty Beauty",
             "Drunk Elephant", "Laneige", "Rare Beauty"],
    "festive_asia": ["Bengawan Solo", "Goodwood Park Hotel", "Shangri-La", "Häagen-Dazs", "Peninsula Hong Kong",
                     "Fullerton Hotel"],
}
# extra keyword -> kinds of product
KINDS = {
    "bottle": ["spirits", "champagne", "perfume", "drinks", "drinkware"],
    "jar": ["candles", "beauty", "chocolate", "tea"],
    "candle": ["candles"],
    "tin": ["biscuits", "tea", "chocolate"],
    "can": ["drinks", "biscuits"],
    "gift box": ["chocolate", "beauty", "spirits", "tea", "luxury", "festive_asia"],
    "box": ["chocolate", "beauty", "tea", "luxury", "festive_asia"],
    "hamper": ["festive_asia", "tea", "biscuits"],
    "perfume": ["perfume"],
    "cup": ["drinkware"], "mug": ["drinkware"], "tumbler": ["drinkware"],
    "chocolate": ["chocolate"], "mooncake": ["festive_asia"], "lipstick": ["beauty"], "compact": ["beauty"],
    # topics (not just objects)
    "bath": ["bath", "beauty", "candles"], "body": ["bath", "beauty"], "personal care": ["bath", "beauty"],
    "skincare": ["beauty"], "skin care": ["beauty"], "beauty": ["beauty", "perfume"], "makeup": ["beauty"],
    "fragrance": ["perfume", "candles"], "gen z": ["genz", "beauty"], "hair": ["bath"],
}
DEFAULT_KINDS = ["spirits", "perfume", "chocolate", "beauty", "luxury"]


def starter(objects: list[str], topic: str = "") -> list[str]:
    kinds = []
    t = topic.lower()
    for k, v in KINDS.items():              # the topic itself can say the kind ("Bath gift set")
        if re.search(rf"\b{re.escape(k)}\b", t):
            kinds += v
    for o in objects:
        o = o.lower()
        hit = KINDS.get(o) or next((v for k, v in KINDS.items() if k in o or o in k), None)
        kinds += hit or []
    lists = [STARTER[k] for k in dict.fromkeys(kinds or DEFAULT_KINDS)]
    out = []                       # take turns between kinds: spirits, perfume, chocolate, ...
    for i in range(max(map(len, lists))):
        out += [lst[i] for lst in lists if i < len(lst)]
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------ finding brands in titles
VERBS = (r"unveils?|launch(?:es)?|introduces?|reveals?|debuts?|releases?|announces?|presents?|drops?|"
         r"celebrates?|rolls out|teams up|partners|collaborates|marks|welcomes|rings in|returns|brings")
NAME = r"[A-Z][\w&'’.\-]*(?:\s+(?:&\s+)?[A-Z][\w&'’.\-]*){0,3}"
STOP = set("""The A An New This These Our Your Holiday Holidays Christmas Xmas Festive Lunar Chinese Year Valentine
Valentines Mid Autumn Hari Raya Easter Halloween Limited Edition Special Gift Gifts Best Top How Why What When
Here Meet Shop Get Exclusive Celebrate Discover Introducing Global Travel Retail Duty Free Singapore Asia World
Collection Packaging Design Designs Launch Brand Brands Luxury Beauty Spirits Wine Whisky Whiskey Review News
Week Daily Season Seasonal Winter Summer Spring Autumn November December January February Mr Mrs Most
Gorgeous Beautiful Stunning Ultimate Perfect Festive Sweet Merry Happy Limited-Edition Special-Edition
Gift-Set Gift-Box Things Ideas Guide Trends Trend Year's Advent Calendar Calendars Countdown""".split())


def _clean(name: str) -> str:
    words = name.replace("’", "'").split()
    while words and words[0] in STOP:
        words = words[1:]
    while words and words[-1] in STOP:
        words = words[:-1]
    name = " ".join(words).strip(" -'.")
    return re.sub(r"'s$", "", name)


def discover(titles: list[str], topic: str = "", objects: list[str] = (), limit: int = 8) -> list[str]:
    """Brand names from news-style titles: "<Brand> unveils/launches/introduces ...",
    "<Brand>'s holiday/Christmas/limited ...", "... by <Brand>"."""
    skip = {w.lower() for w in re.findall(r"\w+", topic + " " + " ".join(objects))}
    found = []
    for t in titles:
        t = str(t)
        for pat in (rf"({NAME})\s+(?i:{VERBS})\b",
                    rf"({NAME})['’]s\s+(?i:new\s+)?(?i:holiday|christmas|festive|lunar|limited|special|year of|\d{{4}})",
                    rf"({NAME})\s*(?:[|:–]\s*)?(?:20\d\d\s+)(?i:holiday|christmas|festive|lunar|limited|"
                    rf"special|gift|collection|edition)",
                    rf"\b(?:by|from|x|X)\s+({NAME})", rf"({NAME})\s+[xX×]\s+[A-Z]"):
            for m in re.findall(pat, t):
                name = _clean(m)
                if len(name) < 3 or not re.search(r"[A-Za-z]{3}", name):
                    continue
                if all(w.lower() in skip or w in STOP for w in name.split()):
                    continue
                if len(name.split()) > 3:
                    continue
                found.append(name)
    counts = {}
    for n in found:
        counts[n.lower()] = counts.get(n.lower(), (n, 0))[0], counts.get(n.lower(), (n, 0))[1] + 1
    ranked = [n for n, _ in sorted(counts.values(), key=lambda x: -x[1])]
    ranked = [n for n in ranked if not any(n != m and n.lower() in m.lower() for m in ranked)]
    return ranked[:limit]
