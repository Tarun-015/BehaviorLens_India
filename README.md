# BehaviorLens India

**What Indian consumers say about the apps they use every day, measured month by month.**

BehaviorLens India collects public feedback about 25 consumer brands in India (Zomato, Swiggy,
Zepto, Blinkit, PhonePe, Paytm, Flipkart, Ola, Uber and more) from Google Play reviews and Reddit,
and turns it into a monthly timeline that can be analysed with NLP: which aspects (delivery,
refunds, payment failures, pricing, app stability) drive complaints and praise, how that changes
over time, and how it differs between competing brands.

| Phase | Status |
|---|---|
| 1. Data collection | Done: dataset `data-v1`, 19 Dec 2026 |
| 2. NLP and aspect sentiment | Next |
| 3. Question answering over the results | Planned |

## Why this project matters

- **Indian feedback is code-mixed.** Reviews like "refund nhi aaya, delivery boy ne cancel kar
  diya" mix English, Hindi and Roman-script Hindi. Off-the-shelf English sentiment tools misread
  much of it. This project measures that gap on real data instead of assuming it away.
- **Volume hides the timeline.** A large app gets 20,000+ reviews a month, so "collect everything
  recent" produces a dataset that is mostly last month. Collecting a fixed-size random sample per
  brand per month, while counting everything exactly, keeps every month comparable.
- **Aspects matter more than one score.** "Zomato is 62% positive" helps no one. "Refund
  complaints at one brand doubled after an app release" is something a product or support team
  can act on.
- **Honest data engineering.** Free and legitimate sources only, no personal data stored, every
  run resumable, and the dataset's gaps documented rather than hidden ([docs/DATASET.md](docs/DATASET.md)).

Who could use results like these: customer-experience and product teams (complaint trends,
release impact), competitive and market analysts (brand-by-brand comparison), and NLP
researchers (how much sentiment tools lose on Hinglish).

## Phase 1: Data collection (done)

| Source | Texts kept | Counted | Period |
|---|---|---|---|
| Google Play reviews | 124,746 | 1.93 million scanned | 2023-01 to 2026-11, depth varies by brand |
| Reddit posts naming a brand | 18,579 | | 2020-01 to 2026-11 |
| Reddit comments in those threads | ~120,000 | | same |

25 brands in 7 categories: food delivery, quick commerce, e-commerce, fintech, edtech, mobility,
travel. Per-brand coverage and known limits: [docs/DATASET.md](docs/DATASET.md).

**How it works**
1. **Fetch:** one adapter per source maps every item to the same `Mention` schema.
   - Google Play via `google-play-scraper`: newest-first pages, a page budget per run, resume point.
   - Reddit via the Arctic Shift archive API: whole subreddits month by month, brand names matched
     locally (keyword search is refused on busy subreddits).
2. **Sample:** for every brand x source x month, exact counts go to `data/aggregates/` and a
   uniform random sample of texts (reservoir sampling, fixed seed) goes to `data/raw/`, each with
   `sample_weight = seen / kept`.
3. **Store:** Parquet files partitioned by source, brand and month, queried with DuckDB. SQLite
   records finished months and resume points, so any command can be stopped and re-run without
   duplicates or lost work.

Problems this design had to solve in practice: Play Store cannot jump to a date, Arctic Shift
times out under load (HTTP 422), the official Reddit API closed to new users, X/Twitter is paid,
and the network dropped mid-run. Each is handled in code and covered by tests.

**Stack:** Python 3.12, httpx + tenacity, Pydantic, Polars, Parquet, DuckDB, SQLite, Typer,
pytest, PowerShell for the run script.

## Phase 2: NLP and aspect sentiment (next)

Goal: measured answers to "what do reviewers complain about or praise, per brand, per month".

1. **Clean and tag:** merge and deduplicate, tag each text as English, Devanagari Hindi or Roman
   Hinglish, flag very short reviews, check brand relevance (e.g. "Ola cab" vs Ola Electric).
2. **Label:** ~1,500 texts labelled by hand with aspects (delivery, refund, payment, price, app,
   support, quality) and sentiment per aspect; 20% labelled twice to measure agreement.
3. **Model and compare:** baselines (VADER, character n-gram TF-IDF + logistic regression) against
   transformers trained on Indian languages (MuRIL, XLM-R). Scores reported separately for English
   and Hinglish.
4. **Analyse:** brand x aspect x month tables weighted by `sample_weight`, with sample sizes and
   confidence intervals, plus before/after studies around dated events (app releases, the 2024
   RBI action on Paytm Payments Bank).

**Stack:** DuckDB SQL, scikit-learn, Hugging Face Transformers (MuRIL, XLM-R), Label Studio,
BERTopic for exploring themes, MLflow for experiment tracking, free Kaggle/Colab GPUs.

**Output:** a labelled set, a model comparison table, the brand x aspect x month tables, and a
short findings report.

## Phase 3: Question answering over the results (planned)

Ask "Why are refund complaints rising for this brand?" and get an answer computed from the
Phase 2 tables, with real reviews quoted as evidence.

1. The question becomes a SQL query over a few approved result tables. Numbers come from SQL,
   not from a language model.
2. Semantic search (embeddings in pgvector) finds 3-5 real reviews that support the number.
3. A language model writes a short answer from that number and those quotes only, with citations.
4. A set of ~50 test questions with known answers checks that numbers match SQL and every claim
   traces to a quote.

**Stack:** PostgreSQL + pgvector, multilingual embeddings (BGE-M3 or multilingual-e5), an LLM via
API or Ollama, FastAPI, Streamlit, Docker Compose.

## What this project does not claim

Reviewers choose to write reviews, so they are not a random sample of customers (Play skews to
1 and 5 stars; Reddit skews urban and English). Results describe what reviewers say and when it
changed, not why people choose a brand or how satisfied all customers are. Play Store and Reddit
measure different people and are never pooled into one score.

## Repository layout

```
config/      brands.yaml (25 brands), sources.yaml (per-source settings)
src/behaviourlens/
  cli.py     the `bl` command
  sources/   playstore, reddit_scan, reddit_dump, reddit_common, youtube, base
  storage/   raw_writer, aggregates, state, coverage
  utils/     timeline (monthly sampling), matching (brand keywords), http, budget
scripts/     run_phase1.ps1 (collection), combine_data.py (one file per source)
tests/       offline tests (pytest)
docs/        PRD.md, DATASET.md, data_sources.md, coverage.md
```
`data/` and `logs/` are not in git.

## Setup and use (Windows)

```powershell
pip install uv
uv venv; .venv\Scripts\activate
uv pip install -e ".[dev]"
copy .env.example .env          # set AUTHOR_HASH_SALT
pytest -q

bl playstore -c quick_commerce  # collect (see docs/data_sources.md)
bl reddit-scan
bl stats                        # rows per source and brand
bl coverage --brand zepto       # month by month: seen vs kept
python scripts\combine_data.py  # data/combined/: one Parquet per source + Excel samples
```

Collection details and limits: [docs/data_sources.md](docs/data_sources.md).
