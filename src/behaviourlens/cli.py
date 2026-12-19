"""Command line: `bl --help`."""

from __future__ import annotations

import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from behaviourlens.registry import Brand, Registry
from behaviourlens.settings import get_settings
from behaviourlens.sources.base import IngestResult, SourceAdapter, new_run_id
from behaviourlens.sources.playstore import PlayStoreAdapter
from behaviourlens.sources.reddit_dump import RedditDumpImporter
from behaviourlens.sources.reddit_scan import RedditScanAdapter
from behaviourlens.sources.youtube import YouTubeAdapter
from behaviourlens.storage import RawWriter, StateStore

app = typer.Typer(no_args_is_help=True, help="BehaviourLens data tools.")
console = Console()

BRAND_OPT = typer.Option(None, "--brand", "-b", help="brand_id; repeatable")
CATEGORY_OPT = typer.Option(None, "--category", "-c")


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format="%(message)s",
                        handlers=[RichHandler(console=console, show_path=False)])
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _registry() -> Registry:
    return Registry.load(get_settings().brands_file)


def _select(brand: list[str] | None, category: str | None, required: bool = True) -> list[Brand]:
    if required and not brand and not category:
        raise typer.BadParameter("give --brand and/or --category (avoids accidental full runs)")
    return _registry().select(brand_ids=brand or None, category=category)


def _adapter(cls: type[SourceAdapter]) -> tuple[SourceAdapter, StateStore]:
    settings = get_settings()
    state = StateStore(settings.state_db)
    adapter = cls(settings, state, RawWriter(settings.raw_dir, state), new_run_id())
    ok, why = adapter.is_configured()
    if not ok:
        state.close()
        console.print(f"[red]{adapter.source.value} not configured:[/] {why}")
        raise typer.Exit(1)
    console.print(f"run [bold]{adapter.run_id}[/] source={adapter.source.value}")
    return adapter, state


def _report(results: list[IngestResult], hide_empty: bool = False) -> None:
    t = Table("brand", "written", "duplicates", "months finalised", "notes")
    shown = [r for r in results if r.written or not hide_empty]
    for r in shown:
        notes = "; ".join(r.notes + ([r.stopped_reason] if r.stopped_reason else []))
        t.add_row(r.brand_id, str(r.written), str(r.duplicates), str(len(r.months_finalised)),
                  notes)
    console.print(t)
    if hidden := len(results) - len(shown):
        console.print(f"{hidden} other brand(s): no matches (zero-count months recorded)")


@app.command()
def brands(category: str | None = CATEGORY_OPT) -> None:
    """List brands in the registry."""
    t = Table("brand_id", "name", "category", "parent", "play package", "verified")
    for b in _registry().select(category=category):
        t.add_row(b.brand_id, b.name, b.category, b.parent_company or "",
                  b.playstore_package or "-", "yes" if b.playstore_verified else "no")
    console.print(t)


@app.command("verify-playstore")
def verify_playstore(category: str | None = CATEGORY_OPT) -> None:
    """Check each brand's Play package exists and print its listed title."""
    from google_play_scraper import app as play_app
    from google_play_scraper.exceptions import NotFoundError

    t = Table("brand_id", "package", "listed title", "developer", "reviews", "status")
    for b in _registry().select(category=category):
        if not b.playstore_package:
            t.add_row(b.brand_id, "-", "", "", "", "[yellow]no package[/]")
            continue
        try:
            info = play_app(b.playstore_package, lang="en", country="in")
            t.add_row(b.brand_id, b.playstore_package, info.get("title", ""),
                      info.get("developer", ""), str(info.get("reviews", "")), "[green]ok[/]")
        except NotFoundError:
            t.add_row(b.brand_id, b.playstore_package, "", "", "", "[red]NOT FOUND[/]")
    console.print(t)
    console.print("Set `playstore_verified: true` in config/brands.yaml for rows that look right.")


@app.command()
def playstore(
    brand: list[str] = BRAND_OPT,
    category: str | None = CATEGORY_OPT,
    mode: str = typer.Option("forward", help="forward: newest months | backfill: go further back"),
    max_pages: int | None = typer.Option(None, help="page budget per language (default config)"),
) -> None:
    """Sampled monthly timeline of Play Store reviews."""
    adapter, state = _adapter(PlayStoreAdapter)
    results = []
    try:
        for b in _select(brand, category):
            r = adapter.ingest(b, mode=mode, max_pages=max_pages)
            results.append(r)
            if r.halt:
                console.print("[yellow]stopped: finished months and the resume point are saved; "
                              "re-run with --mode backfill to continue[/]")
                break
    finally:
        _report(results)
        state.close()


def _stream(cls, brand, category, limit) -> None:
    adapter, state = _adapter(cls)
    results = []
    try:
        for b in _select(brand, category):
            r = adapter.ingest(b, limit)
            results.append(r)
            if r.halt:
                console.print("[yellow]quota spent: stopping; re-run later to continue[/]")
                break
    finally:
        _report(results)
        state.close()


@app.command()
def youtube(brand: list[str] = BRAND_OPT, category: str | None = CATEGORY_OPT,
            limit: int | None = typer.Option(None, "--limit", "-n")) -> None:
    """Comments on reviewer videos, one search window per year."""
    _stream(YouTubeAdapter, brand, category, limit)


@app.command("reddit-scan")
def reddit_scan(
    sub: list[str] = typer.Option(None, "--sub", "-s",
                                  help="subreddit; repeatable (default: config scan_subreddits)"),
    brand: list[str] = BRAND_OPT,
    category: str | None = CATEGORY_OPT,
) -> None:
    """Scan whole subreddits month by month via Arctic Shift; match all brands locally."""
    adapter, state = _adapter(RedditScanAdapter)
    subs = sub or adapter.config.get("scan_subreddits", ["india"])
    results = {}
    try:
        results = adapter.scan(_select(brand, category, required=False), subs)
    except KeyboardInterrupt:
        console.print("[yellow]stopped: every finished month is saved; re-run to continue[/]")
    finally:
        _report(list(results.values()), hide_empty=True)
        state.close()


@app.command("reddit-dump")
def reddit_dump(
    files: list[Path] = typer.Argument(..., exists=True, dir_okay=False,
                                       help=".zst / .jsonl dump files"),
    brand: list[str] = BRAND_OPT,
    category: str | None = CATEGORY_OPT,
) -> None:
    """Import downloaded Reddit dump files (all brands unless filtered)."""
    adapter, state = _adapter(RedditDumpImporter)
    results = {}
    try:
        results = adapter.import_files(_select(brand, category, required=False), files)
    finally:
        _report(list(results.values()), hide_empty=True)
        state.close()


@app.command()
def stats() -> None:
    """Rows per source and brand in the raw layer."""
    import duckdb

    raw = get_settings().raw_dir
    if not any(raw.rglob("*.parquet")):
        console.print("raw layer is empty")
        return
    rows = duckdb.sql(f"""
        SELECT source, brand_id, COUNT(*) AS n, COUNT(DISTINCT native_id) AS items,
               strftime(MIN(created_at), '%Y-%m') AS first,
               strftime(MAX(created_at), '%Y-%m') AS last
        FROM read_parquet('{(raw / "**" / "*.parquet").as_posix()}', hive_partitioning = false)
        GROUP BY ALL ORDER BY source, n DESC
    """).fetchall()
    t = Table("source", "brand", "rows", "distinct items", "first month", "last month")
    for r in rows:
        t.add_row(*(str(x) for x in r))
    console.print(t)


@app.command()
def coverage(
    source: str = typer.Option("playstore"),
    brand: str | None = typer.Option(None, "--brand", "-b"),
    all_: bool = typer.Option(False, "--all", help="every source and brand, summarised"),
    export: Path | None = typer.Option(None, help="with --all: write this .md plus a .csv"),
) -> None:
    """Month-by-month volume scanned vs sample kept (from aggregates)."""
    import duckdb

    if all_:
        _coverage_all(export)
        return
    if export:
        raise typer.BadParameter("--export needs --all")
    if not brand:
        raise typer.BadParameter("give --brand, or --all for every brand")
    agg = get_settings().aggregates_dir / f"source={source}" / f"brand={brand}"
    if not any(agg.glob("*.parquet")):
        console.print("no aggregates yet for that source/brand")
        return
    rows = duckdb.sql(f"""
        SELECT month, stratum, n_seen, n_kept, round(mean_rating, 2)
        FROM read_parquet('{(agg / "*.parquet").as_posix()}', hive_partitioning = false)
        QUALIFY row_number() OVER (PARTITION BY stratum, month ORDER BY finalised_at DESC) = 1
        ORDER BY month, stratum
    """).fetchall()
    t = Table("month", "stratum", "seen", "kept", "mean rating")
    for r in rows:
        t.add_row(*("" if x is None else str(x) for x in r))
    console.print(t)


def _coverage_all(export: Path | None) -> None:
    from behaviourlens.storage.coverage import export as export_coverage
    from behaviourlens.storage.coverage import load_monthly, summarise

    settings = get_settings()
    brands = _registry().select()
    if export:
        md, csv = export_coverage(settings.aggregates_dir, brands, export)
        console.print(f"wrote {md} and {csv}")
    summary = summarise(load_monthly(settings.aggregates_dir))
    if summary.is_empty():
        console.print("no aggregates yet")
        return
    t = Table("source", "brand", "first", "last", "months", "gap months", "seen", "kept")
    for r in summary.iter_rows(named=True):
        t.add_row(r["source"], r["brand_id"], r["first"], r["last"], str(r["months"]),
                  str(len(r["gaps"])), f"{r['seen']:,}", f"{r['kept']:,}")
    console.print(t)


@app.command()
def quota() -> None:
    """YouTube quota units used today (Pacific-time day)."""
    from behaviourlens.sources.youtube import _pacific_midnight

    s = get_settings()
    state = StateStore(s.state_db)
    used, _ = state.spend_since("youtube", _pacific_midnight())
    state.close()
    console.print(f"YouTube today: {used} units "
                  f"(cap {s.source_config('youtube').get('daily_quota_units')})")


if __name__ == "__main__":
    app()
