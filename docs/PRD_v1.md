# BehaviourLens — Product Requirements Document v1.1

| | |
|---|---|
| Status | Draft v1.1 (supersedes v1) |
| Date | 18 Dec 2026 |
| Owner | (you) |
| Scope of this version | Phase 1 (historical ingestion + raw layer) fully specified; Phases 2–3 at goal and exit-criteria level |

### Changes from v1
- 29 → **25 brands** (dropped EatSure, MobiKwik, Vedantu, AbhiBus; reasons in `config/brands.yaml`).
- **X removed** (pay-per-use cost, and only covers the recent past).
- **Timeline, not snapshot**: every source is collected month by month with a capped sample per month.
- **Reddit from archives** (Arctic Shift API and dump files) instead of the closed official API.
- **YouTube** reframed as *reviewer* videos (not brand channels), searched one window per year.

---

## 1. Problem

Indian consumer brands get feedback in many places: app-store reviews, community threads, comments
under independent "X vs Y" review videos. Each source is noisy, biased in its own way, and heavily
**code-mixed** (English, Hindi in Devanagari, romanised Hinglish such as "refund nhi aaya").

Two problems make naive collection useless for analysis:
1. **Volume imbalance over time.** A large app collects thousands of reviews a week. Collecting
   "everything recent" gives a dataset dominated by the last few weeks, with no history.
2. **Source imbalance.** Each source measures something different; pooling them hides that.

## 2. What BehaviourLens is

A pipeline and analysis layer that:
1. builds a **monthly timeline** of public consumer feedback about 25 brands in India, from
   legitimate, free sources;
2. keeps, for every brand × source stratum × month, **exact counts** of everything scanned and a
   **fixed-size uniform sample** of text with a re-weighting factor;
3. measures **aspect-level sentiment** with models evaluated on hand-labelled code-mixed data;
4. later answers questions in natural language from **computed statistics**, with cited examples.

It is a portfolio and research project, not a commercial product.

## 3. Goals and non-goals

**Goals**
- G1. Reliable, re-runnable, resumable timeline ingestion from Play Store, YouTube and Reddit archives.
- G2. Equal-size monthly samples + exact monthly volumes, so trends are comparable across months.
- G3. One canonical `Mention` schema across sources, with raw payload kept for replay.
- G4. Measured NLP: every number reported against a labelled test set, split by language mix and source.
- G5. Brand comparisons that report sample size and uncertainty and never pool sources blindly.
- G6. (Phase 3) Question answering grounded in aggregates, with faithfulness measured.

**Non-goals**
- Claims about *why* consumers choose one brand. Reviewers are self-selected; data shows what they say.
- Paid data sources (X API) or scraping against terms (Reddit HTML / `.json`).
- Real-time streaming. Monthly cadence is the unit of analysis.
- Identifying individual people. Authors are stored only as salted hashes.

## 4. Brands (25)

| Category | Brands |
|---|---|
| Food delivery | Zomato, Swiggy |
| Quick commerce | Blinkit, Zepto, Swiggy Instamart, BigBasket, JioMart |
| E-commerce | Amazon India, Flipkart, Meesho, Myntra, AJIO |
| Fintech | PhonePe, Paytm, Google Pay India, CRED |
| EdTech | Physics Wallah, Unacademy, BYJU'S |
| Mobility | Rapido, Ola, Uber India |
| Travel | MakeMyTrip, redBus, EaseMyTrip |

Focus categories for depth in Phase 2: **quick commerce** and **fintech**.

## 5. Sources and what each can realistically give

| Source | Route | Cost | History reachable | Measures | Known bias |
|---|---|---|---|---|---|
| Google Play reviews | `google-play-scraper` (unofficial) | Free | Limited by page budget: newest-first cursor, no date jump, throttling after a few hundred requests per IP. Months for big apps; years for small ones | Experience of people who rate the app | Self-selected, J-shaped stars; date = posted *or last edited* |
| YouTube comments | YouTube Data API v3 (official) | Free quota (10,000 units/day default) | From 2020 via per-year search windows | Reactions under independent reviewer / comparison videos | Video topic drives comments; comment may concern another brand |
| Reddit (API) | Arctic Shift API (free, unauthenticated, no uptime guarantee) | Free | 2005 → near-present | Long-form discussion, comparisons, threads | Urban, English-heavy; keyword search refused on very active subreddits |
| Reddit (dumps) | Per-subreddit `.zst` dumps (Pushshift + Arctic Shift, Academic Torrents) | Free (large downloads) | 2005 → dump release date | Same, at full scale, offline | Comments matched on own text only (no thread context) |

**Timeline policy.** Play Store gives deep history only for small apps; YouTube and Reddit carry
the long history for large brands. The analysis treats coverage per source × brand × month as data
(`bl coverage`), never assumes it.

## 6. Sampling design

For every (brand, stratum, month), where stratum = Play review language or `subreddit:posts|comments`:
- **MonthStats**: n_seen, n with empty text, developer replies, star histogram (Play).
- **Reservoir sample**: uniform sample of at most k texts (Play 300, dumps 400), seeded by
  (seed, brand, stratum, month) → reproducible.
- **sample_weight** = n_text_seen / n_kept on every kept row, for re-weighting to true volume.
- A month is **finalised** only when it is over and the scan has passed its first day; finalised
  months are never re-sampled (idempotent re-runs). Months with zero matches get zero-count rows.

Reddit API and YouTube use **caps per search window** instead (posts per subreddit × keyword ×
month; videos per query × year), which bounds each month's share in the same spirit.

## 7. Functional requirements — Phase 1

### Play Store
- **FR-P1** `bl playstore --mode forward`: scan from newest; stop at the first finalised month.
- **FR-P2** `bl playstore --mode backfill`: resume from the saved cursor (start of the last partial
  month) and continue toward `start_month`.
- **FR-P3** Page budget per language per run (`max_pages`); when it runs out, the partial oldest
  month is discarded and a resume cursor saved.
- **FR-P4** A stale/invalid resume cursor is cleared, never retried forever.

### YouTube
- **FR-Y1** Search reviewer videos per query per window (default: yearly from 2020), N videos each.
- **FR-Y2** Read up to M top comments per video; skip videos with comments disabled.
- **FR-Y3** Track quota per Pacific-time day; stop cleanly on local cap or Google's `quotaExceeded`;
  finished windows are remembered so the next day continues.

### Reddit
- **FR-R1** `bl reddit-archive`: per subreddit × keyword × month, search posts, keep only real brand
  matches (word boundaries + exclusions), cap per window, read up to T comment threads.
- **FR-R2** When keyword search is refused for a subreddit, skip it with a note pointing to dumps.
- **FR-R3** `bl reddit-dump FILE...`: one streaming pass per file for all brands; per-month samples
  and counts; re-importing a file adds nothing.
- **FR-R4** Drop bot authors (AutoModerator) and `[deleted]`/`[removed]` text.

### Shared
- **FR-S1** Canonical `Mention` (§9); `mention_id` = hash(source, native_id, brand) so one item can
  count for two brands ("Zepto vs Blinkit").
- **FR-S2** Raw layer: Parquet, zstd, `data/raw/source=/brand=/month=<YYYY-MM of creation>/`, atomic writes.
- **FR-S3** Aggregates: `data/aggregates/source=/brand=/`, one row per finalised (stratum, month).
- **FR-S4** State in SQLite: seen ids, finalised months, resume cursors, finished windows, quota ledger.
  Cursors commit only after their data is written.
- **FR-S5** CLI: `brands`, `verify-playstore`, `playstore`, `youtube`, `reddit-archive`,
  `reddit-dump`, `stats`, `coverage`, `quota`. Network commands need `--brand` or `--category`.

## 8. Non-functional requirements

| Area | Requirement |
|---|---|
| Reliability | Retries with exponential backoff + jitter on network errors, 429 and 5xx; honours `Retry-After` and Arctic Shift's `X-RateLimit-Reset` |
| Re-runnability | Re-running any command on finished months writes 0 rows |
| Reproducibility | Seeded sampling; `uv` environment; offline test suite |
| Privacy | Authors only as salted hashes; names, avatars and raw author ids never stored |
| Politeness | Play ≥ 2 s between pages; Arctic Shift ≥ 1.5 s between calls; descriptive User-Agent |
| Scale | Dump import streams line by line (zstd window up to 2 GB), never loads a file into memory |

## 9. Data model

**Mention (raw layer)**: mention_id, source, native_id, brand_id, text, title, created_at (UTC),
rating, like_count, reply_count, author_hash, lang_hint, url, parent_id, app_version,
developer_reply, query, **sample_weight**, ingest_run_id, ingested_at, raw_json.

**Aggregate row**: source, brand_id, stratum, month, n_seen, n_kept, n_empty_text,
n_developer_replies, stars_1..5, mean_rating, run_id, finalised_at.

## 10. Phase 1 exit criteria

- All 25 Play packages verified (`bl verify-playstore`).
- Focus categories: Play timeline ≥ 12 finalised months per brand where reachable; YouTube windows
  2020–2026 done; Reddit months 2020-01 → last month done for the category subreddits.
- `bl coverage` table exported for every focus brand (this is the honest "what data do we have").
- Re-running every command writes 0 new rows for finished months.

## 11. Phases 2–3 (summary)

- **Silver/gold (dbt on DuckDB)**: dedup, language/script tags, brand-relevance score; gold metrics
  per brand × source × aspect × month with `n`, weights and bootstrap CIs.
- **NLP**: language/script ID; brand-relevance classifier (Ola vs "ola", Ola Electric, "street
  cred"); aspect taxonomy per category; models compared: VADER, char-n-gram TF-IDF + linear,
  fine-tuned MuRIL / XLM-R / IndicBERT; ≥ 1,500 labelled items with Cohen's κ.
- **Event studies** on dated events (app releases, RBI action on Paytm Payments Bank in 2024,
  Grofers → Blinkit rebrand).
- **GenAI**: text-to-SQL over approved gold views; retrieval only for quoted evidence; ≥ 50-question
  eval with faithfulness measured.

## 12. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Play throttles or blocks the IP | Small page budget, 2 s pauses, resumable backfill; accept shallow history for big apps |
| `google-play-scraper` breaks | Pinned ≥ 1.4; adapter isolated; tests use a fake stream |
| Arctic Shift outage or policy change | Dump route works offline; finished windows persist |
| Dump legality / deleted content | Research use only; no author identities stored; honour Arctic Shift removal requests |
| Edited Play reviews move in time | Documented; month = last edit date |
| Ambiguous brand names | Phrase keywords, exclusions, relevance classifier with measured precision |
| Uneven volume across brands | Per-month caps, weights, minimum-n rules, CIs |

## 13. Open questions

1. How deep can Play backfill go for Zomato/Amazon from your IP? Measure with one brand first.
2. Which subreddits to download as dumps (size vs value)? Suggested: bangalore, mumbai, delhi,
   hyderabad, pune, india, personalfinanceindia, JEENEETards.
3. Dagster or Airflow for Phase 2?
