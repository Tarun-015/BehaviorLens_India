# orchestration/ (Phase 2): Dagster

One asset per (source, category) ingestion, daily partitions, then dbt assets downstream.
The CLI in `src/behaviourlens/cli.py` stays usable on its own; Dagster calls the same adapters.
