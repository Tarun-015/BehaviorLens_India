"""Merge the raw Parquet files into one file per source, plus Excel-friendly samples.

    python scripts/combine_data.py

Writes to data/combined/:
  playstore.parquet, reddit.parquet   all kept rows, one file each (duplicates removed)
  monthly_counts.parquet              every finalised brand x source x stratum x month count
  playstore_sample.csv, reddit_sample.csv   2,000 random rows each, opens in Excel (UTF-8 BOM)
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "combined"
COLS = ("mention_id, source, native_id, brand_id, created_at, strftime(created_at, '%Y-%m') AS month, "
        "text, title, rating, like_count, reply_count, lang_hint, app_version, developer_reply, "
        "url, parent_id, query, sample_weight, author_hash, ingest_run_id, raw_json")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    for source in ("playstore", "reddit", "youtube"):
        src = DATA / "raw" / f"source={source}"
        if not any(src.rglob("*.parquet")):
            continue
        glob = (src / "**" / "*.parquet").as_posix()
        target = (OUT / f"{source}.parquet").as_posix()
        con.execute(f"""
            COPY (
                SELECT {COLS}
                FROM read_parquet('{glob}', hive_partitioning = false, union_by_name = true)
                QUALIFY row_number() OVER (PARTITION BY mention_id ORDER BY ingested_at DESC) = 1
                ORDER BY brand_id, created_at
            ) TO '{target}' (FORMAT parquet, COMPRESSION zstd)""")
        n = con.execute(f"SELECT count(*) FROM '{target}'").fetchone()[0]
        print(f"{source}: {n:,} rows -> {target}")

        sample = con.execute(f"""
            SELECT * EXCLUDE (raw_json) FROM '{target}' USING SAMPLE 2000 ROWS (reservoir, 42)
        """).fetchall()
        cols = [d[0] for d in con.description]
        import csv
        with open(OUT / f"{source}_sample.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(cols)
            w.writerows(sample)
        print(f"  sample: {len(sample):,} rows -> {OUT / f'{source}_sample.csv'}")

    agg = (DATA / "aggregates" / "**" / "*.parquet").as_posix()
    if any((DATA / "aggregates").rglob("*.parquet")):
        target = (OUT / "monthly_counts.parquet").as_posix()
        con.execute(f"""
            COPY (
                SELECT * FROM read_parquet('{agg}', hive_partitioning = false, union_by_name = true)
                QUALIFY row_number() OVER (PARTITION BY source, brand_id, stratum, month
                                           ORDER BY finalised_at DESC) = 1
                ORDER BY source, brand_id, stratum, month
            ) TO '{target}' (FORMAT parquet)""")
        n = con.execute(f"SELECT count(*) FROM '{target}'").fetchone()[0]
        print(f"monthly counts: {n:,} rows -> {target}")


if __name__ == "__main__":
    main()
