# BehaviorLens India

A data pipeline that builds a **monthly timeline of consumer feedback** for 25 Indian consumer
brands (Zomato, Swiggy, Zepto, Blinkit, PhonePe, Paytm, Flipkart, Ola, ...) from Google Play
reviews and Reddit, as groundwork for Hinglish-aware aspect sentiment analysis.

**Status:** Phase 1 (data collection) done: ~184k rows. Phase 2 (NLP) next.

## How it works
- Each source has an adapter that fetches items and maps them to one `Mention` schema.
- For every brand x source x month: exact counts are saved in `data/aggregates/`, plus a
  fixed-size random sample of text in `data/raw/` with a `sample_weight` to scale back up.
- Storage is Parquet files queried with DuckDB; SQLite only tracks progress (finished months,
  resume points), so every command can be stopped and re-run safely.

## Layout
```
config/      brands.yaml (25 brands: Play package, keywords, start month), sources.yaml
src/behaviourlens/
  cli.py     the `bl` command
  sources/   playstore, reddit_scan, reddit_dump, reddit_common, youtube, base
  storage/   raw_writer (Parquet), aggregates, state (SQLite), coverage report
  utils/     timeline (monthly sampling), matching (brand keywords), http, budget
scripts/     run_phase1.ps1 (runs every source, logs to logs/)
tests/       offline tests (pytest)
docs/        PRD.md, data_sources.md, coverage.md (generated)
```

## Setup (Windows)
```powershell
pip install uv
uv venv; .venv\Scripts\activate
uv pip install -e ".[dev]"
copy .env.example .env       # set AUTHOR_HASH_SALT
pytest -q
```

## Run
```powershell
bl playstore -c quick_commerce                 # or: --mode backfill
bl reddit-scan
bl stats                                       # rows per source/brand
bl coverage --all --export docs\coverage.md    # month-by-month coverage
```
See `docs/data_sources.md` for details and limits.
