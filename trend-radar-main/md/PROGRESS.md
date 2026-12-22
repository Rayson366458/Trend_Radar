# Trend Radar — Progress

Status on 25 Nov 2026: **working and deployed**. The latest automatic test of the whole app
passed on 24 Nov.

## Timeline

| Date | Milestone |
|---|---|
| 19 Nov | Idea: collect fashion photos by web scraping. Narrowed to "the latest design for a topic". First Streamlit app with SerpApi Google Images and an AI picture check, deployed on Streamlit Cloud from the private GitHub repo |
| 20 Nov | **Product design only** (clothing mode removed). Live SerpApi quota shown. Supplier, stock and marketplace sites excluded. Festivals point at their next occurrence. Charts, empty rooms and shop adverts rejected. Theme names come from shared tags |
| 24 Nov, part 1 | **Freshness**: publish dates, Google News launches, old-year and wrong-zodiac rules. **Curator ratings** 👍/👎/🕰 with taste learning, stored on GitHub |
| 24 Nov, memory and speed | PyTorch replaced by **ONNX Runtime** (SigLIP, fp16): peak memory down to about 1.3 GB. **Wayback Machine** first-seen dates |
| 24 Nov, origin | **🔍 Trace origin** with PicImageSearch (free reverse image search) and a same-design check |
| 24 Nov, part 2 | **Background searches** with live preview, permanent **Library**, gallery-first views, code clean-up |
| 24 Nov, free search | **Free Bing** search by default; SerpApi becomes an optional top-up. **Object filter** ("does it show a bottle?"). Search phrasings tuned with lab tests. Rating buttons switched to icons. Resale sites blocked. Warning when a Library save fails |
| 25 Nov, fix | **"Nothing new" bug fixed.** One empty or rate-limited Bing answer stopped all the remaining searches, and Bing News had been failing since a ddgs update. Now each search is retried once, skipped if it still fails, and the rest carry on. Bing News works again. Bing answers that ignore the search's own words, or `site:`, are caught. Every run keeps a search log (🧭 Searches) and warns when Bing answered fewer than half the searches. Optional Google rescue when Bing fails |
| 25 Nov, brands | **Brand-led searches**: 3 per run, e.g. "Lindt Christmas 2026 limited edition". Brands come from a starter list per kind of product (`brands.py`) and from brands named in recent launch titles; they are scored like other searches. **Design sites' own search** (The Dieline, Packaging News) added as a free, dated source. Picture checks: words in a picture (a flyer saying "Box") no longer count as the object; catalogue covers, giveaway flyers, dinner scenes and screenshots are rejected. Marketplaces blocked in every country (amazon.fr, ebay.co.uk, shopee.co.id…) |
| 25 Nov, picture quality | **Product shots only** (people, collages and screenshots hidden), **zoom-in crops** to the product (OWL-ViT, ONNX), **Google Trends rising searches** (1 SerpApi search per topic per week), plain "{t} {o}" searches, news limited to single launches, Google top-up scored separately |
| 26 Nov, curator's sources | **Design boards & shops** suggested by the curator. **Huaban** is read through its own search data, with Chinese keywords made automatically (bath gift set → 沐浴礼盒). **Pinterest** comes from two places: account and board RSS feeds (free) and Pinterest search through SerpApi (1 search, kept a week). **Curious Display and momoparty** are read from their public product lists. **Alibaba, Etsy and GTN9**, which block robots, are reached through Bing image search limited to the site, then Google if Bing finds under 5 (at most 3, each kept a week). A gallery **Source** filter and a per-source score table were added. Brand searches now follow the topic (bath → Lush, Aesop, Sabon…). Design-board pictures count as recent for a year |
| 24–25 Nov, self-tuning | **Google Autocomplete + KeyBERT** idea sources, **query board** (scores per phrasing, her votes, exploring new phrasings), Bing scouting before SerpApi, 7-day SerpApi copies, Bing fallback detection, 🧭 Searches view |

## Done

- [x] Product and packaging design search for any festival or object
- [x] Free search: Bing Images and Bing News, 11 design feeds, shop and resale sites dropped
- [x] SerpApi only for the best 1–5 searches; repeats within 7 days are free
- [x] Self-tuning search phrasings (query board), with Google Autocomplete and KeyBERT ideas
- [x] Freshness: page dates, Wayback Machine first-seen, old-year and zodiac rules, fresh shown first
- [x] AI checks: product design or not, shows the object or not, tags, de-duplication, themes
- [x] Curator ratings 👍 / 👎 / 🕰 with notes, taste learning, outdated copies hidden
- [x] 🔍 Trace origin (earliest appearance of the same design)
- [x] Background searches with live preview; permanent Library; 9 views
- [x] Memory about 1.3–1.5 GB (Streamlit limit 2.7 GB)
- [x] Automatic tests on GitHub Actions (whole-app smoke test, lab experiments, self-test)

## Latest test results

**Bath gift set with the curator's sources (26 Nov):**

| Source | Pictures | Product shots | Dated recent |
|---|---|---|---|
| Huaban | 93 | 89 | 12 (30 with the 1-year rule) |
| Etsy (via Google) | 30 | 29 | 0 (no dates) |
| Pinterest search (SerpApi) | 20 | 20 | 0 (no dates) |
| Curious Display / momoparty | 11 / 12 | 10 / 9 | all |
| Alibaba (via Bing) | 9 | 6 | 0 |
| Pinterest account feeds | 5 | 3 | 0 |

- GTN9 through Google found nothing.
- A search in the app now takes about 6–7 minutes.
- A new topic uses about 3–5 SerpApi searches, which are then reused for a week.

**Christmas + bottle, Google top-up 1 search + Google Trends 1 search (25 Nov):**
- Trends rising: Jellycat, Bink, Yeti and Owala bottles. The rising bottle searches are added automatically.
- Google on "Johnnie Walker Christmas 2026 bottle" scored 0.50 (25 of 29 new pictures on target), against 0.43 on Bing.
- Zoom-in crops were found for 59 of 81 pictures, taking about 70 s.
- The first preview now appears after about 1.7 min (it waits for the checks) instead of about 20 s.

**Christmas with brand searches (25 Nov, free only):** brand searches scored among the best:
"Lindt Christmas 2026 limited edition" 0.62, "Johnnie Walker…" 0.50, "Dior…" 0.33. The best
tuned phrasing was "Christmas 2026 limited edition packaging" at 0.84. 189 pictures, 147 kept; the
app showed 75, with 53 dated recent. The Dieline and Packaging News searches added 10 pictures.

**Christmas + gift box:** the "BundlBox" flyer and similar text-only matches are now hidden;
what's kept is mostly real brand gift boxes (Lancôme, Lindt, Godiva…).

**Christmas + bottle after the 25 Nov fix (free only, 0 SerpApi):** all 10 Bing searches
and both Bing News searches answered. 90 pictures, 55% bottles; 26 dated recent (Nov 2026
launches such as Woodford Reserve, Killowen, Glen Moray). The app search finished in about 2.5 min.

**Whole app, Christmas, free only (24 Nov):** passed, with no errors in any view.
- 10 Bing searches.
- 170 pictures after removing duplicates; 125 kept; 6 themes.
- The app search showed first pictures after about 19 s and finished in about 2–2.5 min.
- Library save and reopen, ratings (saved with their phrasing), 🔍 trace and the 🧭 view all worked.
- Peak memory 1.55 GB.
- Bing fallback was detected once, retried, and skipped as intended.

**Christmas + bottle, before and after the object filter and shop blocking:**
- Before: about 41% of pictures showed a bottle, with many resale listings.
- After: almost every picture shown is a bottle, with no resale listings.

**Google Autocomplete vs KeyBERT (lab, free Bing, average score per search):**

| Topic | Tuned list | Autocomplete (new finds) | KeyBERT (new finds) |
|---|---|---|---|
| Christmas + bottle | 0.19 | **0.23** (+30) | 0.17 (+13) |
| Lunar New Year + gift box | 0.09 | 0.13 (+15) | **0.14** (+10) |
| Christmas (topic only) | **0.49** | 0.37 (+34) | 0.31 (+39) |

- **Autocomplete** is slightly better when an object is given; it surfaces real launches such
  as "Woodford Reserve Christmas bottle". It also suggests some junk, such as Pokémon
  merchandise boxes.
- **KeyBERT** finds the best single new phrasings: "Christmas presents" 0.74,
  "Christmas chocolate" 0.60, "Hennessy gift box" 0.30.
- Both are kept as explorers; the query board decides which phrasings stay.

**Top phrasings so far (24 Nov):**
- Topic only: "{t} {y} gift set design" (0.73–0.79) and "{t} {y} limited edition packaging" (0.64–0.68).
- Topic + object: "{t} {y} {o} collaboration" (0.35) and "{t} limited edition {o} {y}" (0.29).

**SerpApi quota:** 175 of 250 left for November (tests used 5).

## Open items

- [ ] **Owner:** add `GITHUB_TOKEN` to Streamlit Secrets. Without it, ratings, Library and
      query board are lost when the app restarts.
- [ ] Bing via `ddgs` is unreliable: at some hours it returns the same generic pictures for every search. The app detects this, stops retrying, and (if allowed) lets Google answer, brand searches first. DuckDuckGo is unreachable from cloud servers.
- [ ] Brand names found in titles still include some noise (journalists' names, words like "Wendy"); they score low and drop out.
- [ ] Behance results score well but rarely have dates.
- [ ] Autocomplete sometimes suggests merchandise or brand-specific searches. They score low
      and drop out over time, but use free search time.
- [ ] Re-check object-search phrasings after more runs (sample sizes are still small).

## Next ideas

- Auto-trace her 👍 picks for first-seen dates
- Estimate dates for Behance projects
- Weekly scheduled searches for chosen topics
- Claude-written trend brief (needs `ANTHROPIC_API_KEY`)
- KeyBERT on her 👍 notes as well as titles
