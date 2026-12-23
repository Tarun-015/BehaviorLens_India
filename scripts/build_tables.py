"""Phase 2, step 9b: brand x source x month x aspect tables.

For every brand, source (play / reddit), month and aspect:
  tag_share   weighted share of texts that mention the aspect
  neg_share   weighted share negative among texts that mention it (model sentiment)
  pos_share   same, positive
  neg_share_star (Play only): negative share from star ratings, which are observed
Each value has a cluster-robust 95% CI (Reddit clustered by thread) and its n; month = "all"
pools the analysis window (Play 2026-01..2026-11, Reddit all months). Cells with n < 30 are
flagged small_n; do not read them.

Fix applied here (data-v1 is not changed): Phase 1 tagged Reddit posts as Swiggy when the
only mention was "Swiggy Instamart". Those Swiggy rows, and the Swiggy rows of comments in
their threads that do not name Swiggy on their own, are dropped.

Run:  uv run python scripts/build_tables.py
Writes data/results/brand_aspect_month.parquet and .csv
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from behaviourlens.nlp.aspects import ASPECTS  # noqa: E402
from behaviourlens.nlp.stats import wprop  # noqa: E402

PLAY_WINDOW = ("2026-01", "2026-11")
SWIGGY_ALONE = re.compile(r"(?i)swiggy(?!\s*instamart)")


def load() -> pd.DataFrame:
    comb, res = (ROOT / "data/combined").as_posix(), (ROOT / "data/results").as_posix()
    df = duckdb.sql(f"""
        with base as (
            select mention_id, 'play' as source, brand_id, month, coalesce(sample_weight, 1.0) as w,
                   mention_id as cluster, null::varchar as text, false as is_post
            from '{comb}/playstore.parquet'
            union all
            select mention_id, 'reddit', brand_id, month, coalesce(sample_weight, 1.0),
                   regexp_extract(url, '/comments/([a-z0-9]+)/', 1),
                   coalesce(title, '') || '. ' || coalesce(text, ''), parent_id is null
            from '{comb}/reddit.parquet'
        )
        select b.*, a.category, a.lang, {", ".join(f"a.asp_{x}" for x in ASPECTS)},
               s.label, s.star_label
        from base b
        join '{res}/aspects.parquet' a using (mention_id)
        join '{res}/sentiment_scores.parquet' s using (mention_id)
    """).df()
    return df


def swiggy_fix(df: pd.DataFrame) -> pd.DataFrame:
    sw = (df.source == "reddit") & (df.brand_id == "swiggy")
    alone = df.text.fillna("").str.contains(SWIGGY_ALONE)
    bad_threads = set(df.loc[sw & df.is_post & ~alone, "cluster"])
    drop = sw & ~alone & df.cluster.isin(bad_threads)
    print(f"Swiggy fix: {int((drop & df.is_post).sum())} posts and {int((drop & ~df.is_post).sum())} comments "
          f"were tagged Swiggy only through 'Swiggy Instamart' and are dropped "
          f"({drop.sum() / sw.sum():.1%} of Swiggy's Reddit rows)")
    return df[~drop]


def main() -> None:
    t0 = time.time()
    df = swiggy_fix(load())
    df["neg"] = df.label == "negative"
    df["pos"] = df.label == "positive"
    df["neg_star"] = df.star_label == "negative"
    in_win = (df.source == "reddit") | df.month.between(*PLAY_WINDOW)
    pooled = df[in_win].assign(month="all")
    full = pd.concat([df, pooled], ignore_index=True)
    keys = ["brand_id", "category", "source", "month"]
    out = []
    for a in ("all",) + ASPECTS:
        if a != "all":
            t = wprop(full, keys, f"asp_{a}")
            out.append(t.assign(aspect=a, metric="tag_share"))
            base = full[full[f"asp_{a}"]]
        else:
            base = full
        for m, col in (("neg_share", "neg"), ("pos_share", "pos")):
            out.append(wprop(base, keys, col).assign(aspect=a, metric=m))
        pl = base[base.source == "play"]
        out.append(wprop(pl, keys, "neg_star").assign(aspect=a, metric="neg_share_star"))
    res = pd.concat(out, ignore_index=True)
    res["small_n"] = res.n < 30
    res = res.rename(columns={"p": "value"})[keys + ["aspect", "metric", "n", "n_clusters", "value",
                                                     "ci_low", "ci_high", "small_n"]]
    res["model"] = "tfidf_char_lr"
    o = ROOT / "data/results"
    res.to_parquet(o / "brand_aspect_month.parquet", index=False)
    res.round(4).to_csv(o / "brand_aspect_month.csv", index=False)
    print("rows:", len(res), "| small_n share:", round(res.small_n.mean(), 3))
    pd.set_option("display.width", 220)
    v = res[(res.month == "all") & (res.source == "play") & (res.metric == "tag_share")]
    print("Play, Jan-Nov 2026, share of reviews mentioning each aspect, by category (median over brands):")
    print(v.pivot_table(index="category", columns="aspect", values="value", aggfunc="median").round(3).to_string())
    m = res[(res.month == "all") & (res.aspect == "all") & (res.metric.isin(["neg_share", "neg_share_star"]))]
    print("negative share, model vs stars (Play) and model (Reddit):")
    print(m.pivot_table(index="brand_id", columns=["source", "metric"], values="value").round(3).to_string())
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
