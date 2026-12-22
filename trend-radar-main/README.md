# Trend Radar — product & packaging design trends

Type a festival, season or object (Christmas, Lunar New Year, jar…) and optionally a product
(bottle, gift box…). Trend Radar finds **recent** product & packaging design, throws away
off-target and outdated pictures, groups the rest into visual themes, and learns from a
curator's ratings. Every search is saved to a permanent library.

## Using it

1. Type a topic → **🔍 Run search**. It runs in the background (2-4 minutes); you can click
   around or close the page. The first pictures appear while it works, and the result opens
   in the **🖼 Gallery** when it's done.
2. Under each picture: 👍 good to learn from · 👎 not useful · 🕰 outdated · 📝 note ·
   🔍 when did this design first appear.
3. Views (only the chosen one is drawn, so the page stays fast):
   | View | What |
   |---|---|
   | 🖼 Gallery | all results, newest design first (or her taste), filter by theme, ZIP download |
   | 🎨 Themes | the visual themes, 5 pictures each, "See all →" |
   | ⭐ Her picks | everything the curator rated, with notes |
   | 📚 Library | every saved search — open any of them again |
   | 🚫 Hidden | what's not shown and why |
   | ⛔ Blocked | sites that refused access |
   | 📝 Brief | optional trend write-up by Claude |
   | 📈 History | which colours, materials, forms and styles are rising across saved searches |

## How results stay current and on target

- **Searches tune themselves** (🧭 Searches view). Each run plans ~10 searches: the
  best-scoring phrasings so far, plus up to 3 new ones to try from
  **Google Autocomplete** (free; what people actually type, `sources/suggest.py`) and
  **KeyBERT** (MIT; key words from the titles of the best pictures and her 👍 picks,
  `keyphrases.py`, vendored in `vendor/keybert`, runs on a 30 MB Model2Vec model).
  Every search runs first on **free Bing** and gets a score: share of its pictures on target
  (show the object / are product design) × date (✅ 1, 🟡 ½, ❌ 0). Her 👍 / 👎 / 🕰 on pictures
  a search found push it up or down. Scores are kept per phrasing ("{t} limited edition {o} {y}")
  in `query_board.json` next to her ratings, so they carry over to other festivals and objects;
  phrasings that keep scoring ~0 retire.
- **SerpApi only for winners**: with the paid top-up on, only the best 1-5 searches of the run
  (by their Bing score) go to Google. A Google search repeated within 7 days reuses our saved
  copy (`serpapi_cache/` on the data branch) and costs nothing; SerpApi also doesn't count its
  own 1-hour cache hits. Bing News + 11 design feeds are always free.
  Festivals use their next occurrence (in November, "Lunar New Year" = 2027, Year of the Goat).
- **Object filter**: with an extra keyword such as *bottle*, the image model checks each picture
  actually shows a bottle (against boxes, tins, jars, food, people, rooms…) and hides the rest.
- **Freshness**: real publish dates read from each source page; titles naming an earlier year or
  the wrong zodiac year are dropped; ✅ dated recent · 🟡 no date · ❌ outdated (window: 120 days).
- **Wayback Machine** (free): undated pictures get the date the Internet Archive first saw the page.
- **🔍 origin trace** (free, on demand, 20-40 s): reverse image search through
  [PicImageSearch](https://github.com/kitUIN/PicImageSearch) (Yandex and Bing answer from cloud
  servers). Each match is compared with the picture by the image model; only the same design
  (similarity ≥ 0.92) dates it. Designs online longer than the window are hidden as recycled.
- **On-target gate and themes**: the SigLIP image model rejects people, food, rooms, posters,
  clip art, charts…; k-means groups the rest; names come from tags common in each group.
- **Her taste**: sorted by similarity to her ratings; after 5 👍 and 5 👎/🕰 a small filter trains
  itself; look-alikes of 🕰 pictures and pictures she already rejected are hidden.

## Storage

With `GITHUB_TOKEN` in Streamlit Secrets, everything is kept on the `user-data` branch of this repo:

```
curator/ratings.json, curator/thumbs/   her ratings
library/index.json                       one entry per search (summary, cover, tag shares)
library/<topic>/<time>.zip               the search: pictures (384 px), results, fingerprints
library/<topic>/<time>/origins.json      🔍 traces (and brief.md)
```

Token: GitHub → Settings → Developer settings → Personal access tokens → Fine-grained →
Repository access: only `trend-radar` → Permissions: **Contents: Read and write**. Then in
Streamlit: Settings → Secrets → `GITHUB_TOKEN = "github_pat_..."`.
Without a token everything works but is lost when the app restarts.

## Keys (Streamlit → Settings → Secrets)

| Key | Needed? | Cost |
|---|---|---|
| `SERPAPI_KEY` | optional (paid top-up) | free 250 searches/month |
| `GITHUB_TOKEN` | to keep ratings and the library | free |
| `ANTHROPIC_API_KEY` | optional, for the brief | pay per use |

## Code

```
app.py          page layout: sidebar, search box, live progress, views
ui.py           picture cards, rating buttons, 🔍 traces, picks board
jobs.py         searches in a background thread with live preview
pipeline.py     search → download → dates → analyse → save a run
results.py      what a run shows under the current settings (cached)
library.py      save / list / reopen runs in permanent storage
storage.py      GitHub (permanent) or local storage
freshness.py    publish dates, year/zodiac rules, Wayback dates
wayback.py      Internet Archive first-capture lookups
origin.py       free reverse image search + same-design check
analyze.py      SigLIP via ONNX Runtime, gate, dedupe, themes
taste.py        learning from her ratings
config.py       ← EDIT ME: searches, festivals, prompts, tag words, feeds
sources/        free Bing images/news, Google Autocomplete, Google Images + News (SerpApi), feeds
query_board.py  search phrasing scores, planning, her votes
keyphrases.py   KeyBERT phrases from the best titles (vendor/keybert)
```

Image model: SigLIP (`Xenova/siglip-base-patch16-224`, fp16 ONNX files) with ONNX Runtime — no
PyTorch. Whole app ≈ 1.3 GB peak on GitHub's servers (Streamlit's free limit is 2.7 GB).

## Tests (GitHub Actions)

- `smoke-test.yml` (push to main, or run by hand with topics like `Christmas|Lunar New Year`):
  real searches, then uses the app like a person — Run search, wait for the background job,
  check the library save, wipe the local copy and reopen it from the library, every view,
  ratings round-trip, a 🔍 trace. Report and picture sheets go to the `ci-reports` branch.
  Ratings/library writes go to a throwaway `ci-curator-test` branch.
- `lab.yml`: manual experiments (e.g. `ci_lab_trace.py`), results on the `ci-lab` branch.
- `selftest.py`: offline check of the plumbing (no internet, fake model).

Rules: no CAPTCHA solving, no logins or paywalls; blocked sites fall back to search thumbnails.
Keep downloaded pictures private — they belong to their creators.
