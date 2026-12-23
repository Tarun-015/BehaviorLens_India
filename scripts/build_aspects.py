"""Phase 2, step 6b: aspect tags for every Play review and Reddit post/comment.

1. Seed tags: the multilingual patterns in behaviourlens.nlp.aspects (kw_<aspect>).
2. Classifier tags: for each aspect a logistic regression on word 1-2-gram TF-IDF of the text
   *with all seed words removed*, trained to predict the seed tag. It can only succeed by
   learning the context around the seeds, so it can find the aspect where no seed word
   appears ("money not returned"). Out-of-fold: each row is scored by a model that never saw
   it (3 folds; each fold trains on a random 80k of the other rows). p_<aspect> is that score.
3. Final tag asp_<aspect> = seed hit or p >= 0.5.

Nothing here is evaluated against truth: the seed set is circular by construction. Precision
and recall of kw_ and asp_ come from labelling/labels_v1.csv (step 8). What is checked here is
construct validity: complaint aspects should be far more common in 1-2 star than 4-5 star
reviews.

Run:  uv run python scripts/build_aspects.py
Writes data/results/aspects.parquet, aspect_shares_by_category.csv, aspect_star_lift.csv
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from behaviourlens.nlp.aspects import ANY_ASPECT, ASPECTS, PATTERNS  # noqa: E402
from behaviourlens.nlp.lang import tag_lang  # noqa: E402

SEED = 42
FOLDS = 3
TRAIN_PER_FOLD = 80_000
THRESH = 0.5


def categories() -> dict[str, str]:
    import yaml
    cfg = yaml.safe_load((ROOT / "config/brands.yaml").read_text(encoding="utf-8"))
    return {b["brand_id"]: b["category"] for b in cfg["brands"]}


def load() -> pd.DataFrame:
    comb = (ROOT / "data/combined").as_posix()
    df = duckdb.sql(f"""
        select mention_id, 'play' as kind, brand_id, month, text, rating, sample_weight
        from '{comb}/playstore.parquet'
        union all
        select mention_id, case when parent_id is null then 'reddit_post' else 'reddit_comment' end,
               brand_id, month,
               case when parent_id is null then coalesce(title, '') || '. ' || coalesce(text, '') else text end,
               null, sample_weight
        from '{comb}/reddit.parquet'
    """).df()
    df["text"] = df.text.fillna("")
    df["category"] = df.brand_id.map(categories())
    df["lang"] = df.text.map(tag_lang)
    return df


def main() -> None:
    t0 = time.time()
    df = load()
    print("rows:", df.kind.value_counts().to_dict(), f"({time.time() - t0:.0f} s)")
    for a in ASPECTS:
        df[f"kw_{a}"] = df.text.str.contains(PATTERNS[a])
    masked = df.text.str.replace(ANY_ASPECT, " ", regex=True)
    print(f"seed tags done ({time.time() - t0:.0f} s)")

    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=5, max_df=0.5, max_features=300_000,
                          sublinear_tf=True, token_pattern=r"(?u)\b\w+\b")
    X = vec.fit_transform(masked)
    print("tf-idf:", X.shape, f"({time.time() - t0:.0f} s)")
    rng = np.random.default_rng(SEED)
    fold = rng.integers(0, FOLDS, len(df))
    for a in ASPECTS:
        y = df[f"kw_{a}"].to_numpy()
        p = np.zeros(len(df), dtype=np.float32)
        for f in range(FOLDS):
            tr = np.flatnonzero(fold != f)
            tr = rng.choice(tr, min(TRAIN_PER_FOLD, len(tr)), replace=False)
            m = LogisticRegression(C=1.0, max_iter=2000).fit(X[tr], y[tr])
            te = fold == f
            p[te] = m.predict_proba(X[te])[:, 1]
        df[f"p_{a}"] = p
        df[f"asp_{a}"] = y | (p >= THRESH)
        print(f"{a:17s} seed {y.mean():.3%}  final {df[f'asp_{a}'].mean():.3%}  "
              f"added by classifier {(~y & (p >= THRESH)).sum():6d}  ({time.time() - t0:.0f} s)")

    out = ROOT / "data/results"
    keep = ["mention_id", "kind", "brand_id", "category", "lang", "month", "rating", "sample_weight"]
    df[keep + [f"{k}_{a}" for a in ASPECTS for k in ("kw", "p", "asp")]].to_parquet(
        out / "aspects.parquet", index=False, compression="zstd")

    # weighted share of texts tagged with each aspect, by category and source
    rows = []
    for (c, k), g in df.groupby(["category", "kind"]):
        w = g.sample_weight.fillna(1.0).to_numpy()
        r = {"category": c, "kind": k, "n": len(g)}
        for a in ASPECTS:
            r[f"kw_{a}"] = round(float(np.average(g[f"kw_{a}"], weights=w)), 4)
            r[f"asp_{a}"] = round(float(np.average(g[f"asp_{a}"], weights=w)), 4)
        rows.append(r)
    shares = pd.DataFrame(rows)
    shares.to_csv(out / "aspect_shares_by_category.csv", index=False)

    # construct validity: tag rate in 1-2 star vs 4-5 star Play reviews (>= 4 words)
    pl = df[(df.kind == "play") & (df.text.str.split().str.len() >= 4)]
    neg, pos = pl[pl.rating <= 2], pl[pl.rating >= 4]
    lift = []
    for a in ASPECTS:
        for k in ("kw", "asp"):
            rn, rp = neg[f"{k}_{a}"].mean(), pos[f"{k}_{a}"].mean()
            lift.append(dict(aspect=a, tag=k, rate_1_2_star=round(rn, 4), rate_4_5_star=round(rp, 4),
                             ratio=round(rn / rp, 2) if rp > 0 else None))
    lift = pd.DataFrame(lift)
    lift.to_csv(out / "aspect_star_lift.csv", index=False)

    pd.set_option("display.width", 220)
    print(lift.to_string(index=False))
    print("tagged with >=1 aspect (final), by kind x lang:")
    df["any"] = df[[f"asp_{a}" for a in ASPECTS]].any(axis=1)
    df["any_kw"] = df[[f"kw_{a}" for a in ASPECTS]].any(axis=1)
    print(df.groupby(["kind", "lang"])[["any_kw", "any"]].mean().round(3).to_string())
    print("classifier-only examples (for a quick look):")
    for a in ASPECTS:
        ex = df[(~df[f"kw_{a}"]) & (df[f"p_{a}"] >= THRESH) & (df.text.str.len().between(20, 160))]
        for t in ex.sample(min(3, len(ex)), random_state=SEED).text:
            print(f"  [{a}] {t[:140]!r}")
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
