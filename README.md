# BehaviourLens

Consumer-voice analytics for 25 brands in India, as a **monthly timeline**: Play Store reviews,
YouTube reviewer-video comments, and Reddit history, with code-mixed (Hinglish) NLP to follow.
See [docs/PRD_v1.md](docs/PRD_v1.md) and [docs/data_sources.md](docs/data_sources.md).

**Status:** Phase 1 (historical ingestion + raw layer) built. Phases 2–3 are folders with plans.

## The core idea: equal samples per month, exact counts for everything

A big app gets thousands of reviews a week. Taking "all recent reviews" gives a dataset that is
mostly last month. Instead, for every brand × stratum × month:

- **counts** of everything scanned (volume, star mix) are kept exactly, in `data/aggregates/`;
- a **uniform random sample** of at most k texts is kept, in `data/raw/`;
- each kept row has `sample_weight = n_seen / n_kept` to re-weight back to true volume.

Months are finalised once over and fully scanned, never re-sampled, and zero-volume months are
recorded as zeros.

## Layout

```
Behaviour_lens/
├── config/
│   ├── brands.yaml            # 25 brands: Play packages, keywords, exclusions, subreddits
│   └── sources.yaml           # per-source caps, windows, start months
├── docs/
│   ├── PRD_v1.md
│   └── data_sources.md        # how to get each source, quota math, dump downloads
├── src/behaviourlens/
│   ├── cli.py                 # `bl` command
│   ├── settings.py  schema.py  registry.py
│   ├── sources/
│   │   ├── base.py            # adapter contract, month finalisation, cursor commits
│   │   ├── playstore.py       # sampled timeline scanner (forward / backfill)
│   │   ├── youtube.py         # reviewer videos, one search window per year
│   │   ├── reddit_archive.py  # Arctic Shift API: posts + threads, month by month
│   │   ├── reddit_dump.py     # offline .zst dump import
│   │   └── reddit_common.py   # Reddit JSON mapping
│   ├── storage/
│   │   ├── raw_writer.py      # Parquet by source/brand/month, atomic, dedup
│   │   ├── aggregates.py      # monthly count rows
│   │   └── state.py           # SQLite: seen ids, cursors, finished months, quota ledger
│   ├── utils/
│   │   ├── timeline.py        # months, Reservoir sampling, MonthStats
│   │   ├── matching.py        # brand keyword matching with word boundaries + exclusions
│   │   ├── http.py            # retries, backoff, rate limiting
│   │   └── budget.py          # quota caps
│   ├── nlp/                   # Phase 2
│   └── genai/                 # Phase 3
├── transform/  orchestration/  labelling/  notebooks/   # Phase 2 plans
├── tests/                     # offline; no network needed
├── dumps/                     # (git-ignored) downloaded Reddit .zst files
└── data/                      # (git-ignored) raw/, aggregates/, state/
```

## Setup (Windows PowerShell)

```powershell
cd D:\Behaviour_lens
pip install uv
uv venv
.venv\Scripts\activate
uv pip install -e ".[dev]"
copy .env.example .env     # set AUTHOR_HASH_SALT; add YOUTUBE_API_KEY
pytest -q                  # offline, should pass
```

## Run

```powershell
bl brands -c quick_commerce
bl verify-playstore

bl playstore -c quick_commerce                    # newest months
bl playstore -c quick_commerce --mode backfill    # go further back (repeat on later days)
bl youtube -c quick_commerce                      # uses free daily quota; resumes next day
bl reddit-archive -c quick_commerce               # Arctic Shift API, month by month
bl reddit-dump dumps\bangalore_comments.zst       # offline dump import, all brands

bl stats                                          # rows per source/brand, first/last month
bl coverage --source playstore --brand zepto      # seen vs kept per month
bl quota                                          # YouTube units used today
```

## Design decisions

- **Timeline over snapshot:** capped uniform sample per month + exact monthly counts + weights.
- **Resumable everywhere:** Play backfill cursor, finished YouTube windows, finished Reddit
  windows and months; cursors commit only after their data is written.
- **Free, defensible sources only:** no X (paid), no scraping against terms.
- **One item, many brands:** a "Zepto vs Blinkit" post gets a row for each brand.
- **No personal data:** usernames, avatars and raw author ids are dropped; authors are salted hashes.
