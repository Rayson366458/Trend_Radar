# Trend Radar — Outline

## 1. Purpose

Trend Radar is a web app for keeping up with the **latest product and packaging design**:
festival editions (Christmas, Lunar New Year, Valentine's Day, Mid-Autumn…) and objects
(bottle, jar, gift box, tin…).

You type a topic and, if you like, an object. The app searches the web, downloads the
pictures, works out how recent each design is, hides what is off-topic or old, groups the rest
into themes, and shows a gallery.

- **Owner:** David (davidd398), based in Singapore. Prices are in SGD.
- **Curator:** a trusted friend who isn't technical. She rates pictures 👍 / 👎 / 🕰 (outdated)
  and can add notes. The app learns from her ratings. There is no sign-in, by the owner's choice.
- **Hosting:** Streamlit Community Cloud, from a private GitHub repo. Nothing runs on the
  owner's computer.

## 2. How a search works

```
Topic + object ──► Plan ~10 searches ──► Free Bing scouting ──► Score every search
                         ▲                                          │
                         │                                          ▼
                 Query board (learns) ◄──── her ratings      Best 1-5 → Google (SerpApi, optional)
                         ▲                                          │
                         └──── KeyBERT phrases ◄── best titles ◄────┤
                                                                    ▼
             Download → dates → AI check → de-duplicate → themes → Gallery + Library
```

1. **Plan.** The query board picks about 10 search phrasings:
   - the best-scoring ones so far;
   - up to 3 new ones to try, from **Google Autocomplete** (what people actually type) and
     **KeyBERT** (key words taken from the titles of the best pictures and of her 👍 picks).

   Festival years point at the next occurrence. In November, "Lunar New Year" means 2027,
   the Year of the Goat.
2. **Scout for free.**
   - **Searches:** Bing Images (through the `ddgs` library), Bing News, and 11 design-news feeds.
   - **Filtering:** shop, resale and stock-photo sites are dropped.
   - **Throttling:** Bing sometimes answers a burst of searches with generic pictures. The app
     spots this, waits 15 s, tries once more, and never scores those searches.
3. **Score every search.** The score is the share of its pictures that are on target (they
   show the object, or pass the product-design check). Each picture is weighted by date:
   ✅ recent 1, 🟡 no date ½, ❌ old 0. The total is divided by at least 15 results, so a
   search with only a few results can't come out on top.
4. **Optional paid top-up.** Only the best 1–5 searches go to Google Images through SerpApi.
   - A Google search repeated within 7 days reuses a saved copy and costs nothing.
   - SerpApi also doesn't count its own 1-hour cache hits.
   - Google News is off by default.
5. **Check each picture.**
   - **Date:** from the page's meta, JSON-LD and `<time>` tags or the URL. When there is
     none, the Wayback Machine's first capture is used. Pages that name an old year or the
     wrong zodiac animal are marked outdated.
   - **AI check:** the SigLIP image model (run with ONNX, about 1.3 GB peak memory) tests
     whether the picture is product design and whether it shows the object. It also tags
     colours, materials, forms, styles and motifs.
   - **Duplicates:** removed by picture fingerprint and by AI similarity.
6. **Show.**
   - Pictures are grouped into themes named after their most typical tags.
   - The fresh ones come first.
   - Pictures she marked outdated, and close copies of them, are hidden.
   - After she has rated 5 👍 and 5 👎/🕰, the app sorts by her taste.
7. **Learn and keep.**
   - Each phrasing's score is saved to the query board. Her ratings move the phrasing that
     found the picture up or down. Phrasings that keep scoring about 0 are retired.
   - The run is saved to the permanent Library.

**🔍 Trace origin.** On any picture, this runs a free reverse image search (PicImageSearch:
Yandex, Bing, Google Lens). It keeps only matches that look like the same design (similarity
≥ 0.92) and reports the earliest date found.

## 3. Views

| View | Shows |
|---|---|
| 🖼 Gallery | The pictures from the search that is open, fresh first, with the rating buttons |
| 🎨 Themes | Picture groups with their tags |
| ⭐ Her picks | Her 👍 pictures from every search |
| 📚 Library | All saved searches; open any one again |
| 🚫 Hidden | Pictures hidden as old, off-topic, or not showing the object, with the reason |
| ⛔ Blocked | Sites that refused the download |
| 📝 Brief | A written summary of the search |
| 📈 History | Tag shares across saved searches over time |
| 🧭 Searches | This run's score for each search, every saved phrasing, and the average score per idea source (tuned list / Autocomplete / KeyBERT) |

Searches run in the background with a live preview. The first pictures appear after about
20 seconds.

## 4. Files

| File | Role |
|---|---|
| `app.py` | Page layout, sidebar, views |
| `ui.py` | Picture cards, rating bar (icon buttons), 🔍 trace, her picks |
| `jobs.py` | Background search thread with live preview |
| `pipeline.py` | Free scouting → per-search scores → Google top-up → download → dates → analysis → save |
| `query_board.py` | Search phrasing scores, planning, her votes |
| `keyphrases.py` | KeyBERT phrases from titles (KeyBERT copied into `vendor/keybert`, MIT licence) |
| `sources/` | `free_search` (Bing), `suggest` (Google Autocomplete), `serpapi_images`, `serpapi_news`, `rss_feeds` |
| `analyze.py` | SigLIP model, design check, object check, tags, de-duplication, themes |
| `freshness.py`, `wayback.py` | Publish dates and the Wayback Machine first-seen date |
| `origin.py` | 🔍 reverse image search and same-design check |
| `taste.py` | Learning her taste from ratings |
| `results.py` | Filtering and sorting what each view shows |
| `library.py`, `storage.py` | Library and ratings, stored on GitHub (or locally as a fallback) |
| `brief.py` | Written brief |
| `config.py` | Search phrasings, design-check prompts, feeds, settings |
| `ci_smoke.py`, `ci_lab_*.py`, `selftest.py` | Automatic tests and experiments |

## 5. Where data lives

Everything is on the repo's `user-data` branch. This needs `GITHUB_TOKEN` in Streamlit
Secrets; without it, data is lost whenever the app restarts.

- `curator/ratings.json`: her ratings. Each one remembers the search phrasing that found the picture.
- `query_board.json`: the search phrasing scores.
- `library/index.json`, plus one zip per run (pictures at 384 px, manifest, AI fingerprints;
  about 4 MB each).
- `serpapi_cache/`: Google results kept for 7 days.

## 6. Keys and services

| Item | Where | Needed? |
|---|---|---|
| `SERPAPI_KEY` | Streamlit Secrets and GitHub repo secret | Only for the paid top-up |
| `GITHUB_TOKEN` | Streamlit Secrets | Yes, for permanent ratings, Library and query board |
| `ANTHROPIC_API_KEY` | Streamlit Secrets | Optional (Claude brief) |

## 7. Costs (SGD, approximate)

- **Free:** Bing (ddgs), Google Autocomplete, KeyBERT with Model2Vec, Streamlit Community
  Cloud, GitHub Actions, Wayback Machine, PicImageSearch.
- **SerpApi:** the free tier is 250 searches a month, used only when the top-up is on, and at
  most the chosen 1–5 per run. If outgrown, SerpApi Starter costs US$25 ≈ S$32 a month.

## 8. Rules

- No CAPTCHA solving, no logins, no paywalls. When a site blocks the download, the app uses
  the search thumbnail.
- Reverse image search runs only on request and at low volume.
- Pictures are for private study and stay private.
- SerpApi Google Lens tracing is a backup only, because it uses quota.
