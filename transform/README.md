# transform/ (Phase 2): dbt on DuckDB

Planned models:
- `staging/stg_mentions`: read `data/raw/**/*.parquet`, dedup on `mention_id` (latest `ingested_at` wins), cast types.
- `staging/stg_month_counts`: read `data/aggregates/**/*.parquet`, keep the latest `finalised_at` per (source, brand, stratum, month).
- `silver/mentions_clean`: text normalisation, language/script tag, brand-relevance score.
- `gold/aspect_sentiment_monthly`: brand x source x aspect x month, weighted by `sample_weight`, with `n` and bootstrap CI.
- `gold/coverage`: which (brand, source, month) cells have data, and how much: the denominator for every comparison.

Tests: unique + not_null on `mention_id`, accepted_values on `source`, `n_kept <= n_seen`, volume anomaly per brand.
Set up with `pip install dbt-duckdb` and `dbt init` here when Phase 1 exit criteria are met.
