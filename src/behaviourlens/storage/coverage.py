"""Dataset coverage: brand x source x month counts from the aggregates layer.

A month is "covered" for a (source, brand) when any stratum (Play language, subreddit, ...) has
a finalised row for it, including zero-count rows. Gaps are months between a brand's first and
last covered month that no stratum has finalised yet.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from behaviourlens.registry import Brand
from behaviourlens.utils.timeline import months_between


def load_monthly(agg_dir: Path) -> pl.DataFrame:
    """One row per (source, brand_id, month): n_seen and n_kept summed over strata.

    Walks the tree in Python rather than giving Polars a `**` glob (unreliable on Windows)."""
    files = sorted(agg_dir.rglob("*.parquet"))
    cols = {"source": pl.Utf8, "brand_id": pl.Utf8, "month": pl.Utf8,
            "n_seen": pl.Int64, "n_kept": pl.Int64}
    if not files:
        return pl.DataFrame(schema=cols)
    df = pl.concat([pl.read_parquet(f) for f in files], how="vertical")
    latest = (df.sort("finalised_at")
                .unique(subset=["source", "brand_id", "stratum", "month"], keep="last"))
    return (latest.group_by("source", "brand_id", "month")
                  .agg(pl.col("n_seen").sum(), pl.col("n_kept").sum())
                  .sort("source", "brand_id", "month")
                  .select(list(cols)))


def summarise(monthly: pl.DataFrame) -> pl.DataFrame:
    """Per (source, brand): first/last month, months covered, gap months, totals."""
    rows = []
    for (source, brand_id), g in monthly.group_by("source", "brand_id", maintain_order=True):
        months = set(g["month"].to_list())
        first, last = min(months), max(months)
        gaps = [m for m in months_between(first, last) if m not in months]
        rows.append({"source": source, "brand_id": brand_id, "first": first, "last": last,
                     "months": len(months), "gaps": gaps,
                     "seen": int(g["n_seen"].sum()), "kept": int(g["n_kept"].sum())})
    return pl.DataFrame(rows, schema={
        "source": pl.Utf8, "brand_id": pl.Utf8, "first": pl.Utf8, "last": pl.Utf8,
        "months": pl.Int64, "gaps": pl.List(pl.Utf8), "seen": pl.Int64, "kept": pl.Int64})


def _gap_text(gaps: list[str]) -> str:
    if not gaps:
        return "none"
    return ", ".join(gaps[:6]) + (f" (+{len(gaps) - 6} more)" if len(gaps) > 6 else "")


def render_markdown(monthly: pl.DataFrame, brands: list[Brand]) -> str:
    """Markdown report: a summary per source, then a month x brand matrix of volume seen."""
    order = {b.brand_id: i for i, b in enumerate(brands)}
    category = {b.brand_id: b.category for b in brands}
    summary = summarise(monthly)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    out = [
        "# Dataset coverage", "",
        f"Generated {stamp} by `bl coverage --all --export`. Do not edit by hand.", "",
        "*Seen* is every item scanned in that month (the exact volume); *kept* is the sampled",
        "text stored in the raw layer. A month counts as covered when any stratum (Play language,",
        "subreddit) finalised it, including months with zero items. *Gaps* are months between",
        "the first and last covered month that are not finalised yet.",
        "The full brand x source x month table is in `coverage.csv` next to this file.", "",
    ]
    if monthly.is_empty():
        out.append("No aggregates yet.")
        return "\n".join(out) + "\n"

    for source in sorted(summary["source"].unique().to_list()):
        s = summary.filter(pl.col("source") == source).to_dicts()
        s.sort(key=lambda r: order.get(r["brand_id"], len(order)))
        have = {r["brand_id"] for r in s}
        missing = [b.brand_id for b in brands if b.brand_id not in have]
        out += [f"## {source}", "",
                "| brand | category | first | last | months | gaps | seen | kept |",
                "|---|---|---|---|--:|---|--:|--:|"]
        for r in s:
            out.append(f"| {r['brand_id']} | {category.get(r['brand_id'], '?')} | {r['first']} "
                       f"| {r['last']} | {r['months']} | {_gap_text(r['gaps'])} "
                       f"| {r['seen']:,} | {r['kept']:,} |")
        out.append("")
        if missing:
            out += [f"No data yet: {', '.join(missing)}.", ""]

        m = monthly.filter(pl.col("source") == source)
        cols = sorted(m["brand_id"].unique().to_list(),
                      key=lambda b: order.get(b, len(order)))
        seen = {(r["month"], r["brand_id"]): r["n_seen"] for r in m.iter_rows(named=True)}
        all_months = list(months_between(m["month"].min(), m["month"].max()))
        out += ["<details><summary>Items seen per month</summary>", "",
                "| month | " + " | ".join(cols) + " |",
                "|---|" + "--:|" * len(cols)]
        for month in reversed(all_months):
            cells = [f"{seen[(month, b)]:,}" if (month, b) in seen else "-" for b in cols]
            out.append(f"| {month} | " + " | ".join(cells) + " |")
        out += ["", "`-` = not finalised.", "", "</details>", ""]
    return "\n".join(out)


def export(agg_dir: Path, brands: list[Brand], md_path: Path) -> tuple[Path, Path]:
    """Write coverage.md and coverage.csv (same folder, same stem)."""
    monthly = load_monthly(agg_dir)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown(monthly, brands), encoding="utf-8")
    csv_path = md_path.with_suffix(".csv")
    monthly.write_csv(csv_path)
    return md_path, csv_path
