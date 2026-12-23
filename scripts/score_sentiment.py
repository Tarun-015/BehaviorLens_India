"""Phase 2, step 9a: score every Play review and Reddit post/comment with a sentiment model.

Default model: the character TF-IDF + logistic regression from train_baselines.py (best on
Roman Hinglish, and cheap enough to run on all 376k texts on a CPU). For Play reviews the
star-derived label is kept alongside, because stars are observed, not predicted.
Texts are scored in chunks so the character n-gram matrix never has to fit in memory at once.

Run:  uv run python scripts/score_sentiment.py [--model tfidf_char_lr]
Writes data/results/sentiment_scores.parquet
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CHUNK = 20_000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="tfidf_char_lr")
    args = ap.parse_args()
    t0 = time.time()
    model = joblib.load(ROOT / f"data/models/{args.model}.joblib")
    comb = (ROOT / "data/combined").as_posix()
    df = duckdb.sql(f"""
        select mention_id, 'play' as kind, text, rating from '{comb}/playstore.parquet'
        union all
        select mention_id, case when parent_id is null then 'reddit_post' else 'reddit_comment' end,
               case when parent_id is null then coalesce(title, '') || '. ' || coalesce(text, '') else coalesce(text, '') end,
               null
        from '{comb}/reddit.parquet'
    """).df()
    probs = np.zeros((len(df), len(model.classes_)), dtype=np.float32)
    for s in range(0, len(df), CHUNK):
        probs[s:s + CHUNK] = model.predict_proba(df.text.iloc[s:s + CHUNK].str.slice(0, 2000))
        print(f"  {min(s + CHUNK, len(df))}/{len(df)} ({time.time() - t0:.0f} s)", flush=True)
    cls = np.array(model.classes_)
    out = pd.DataFrame({"mention_id": df.mention_id, "kind": df.kind, "model": args.model})
    for i, c in enumerate(cls):
        out[f"p_{c}"] = probs[:, i]
    out["label"] = cls[probs.argmax(1)]
    r = pd.to_numeric(df.rating, errors="coerce")
    star = pd.Series(pd.NA, index=df.index, dtype="string")
    star[r <= 2] = "negative"
    star[r == 3] = "neutral"
    star[r >= 4] = "positive"
    out["star_label"] = star
    out.to_parquet(ROOT / "data/results/sentiment_scores.parquet", index=False, compression="zstd")
    print(out.groupby("kind").label.value_counts(normalize=True).round(3).unstack().to_string())
    pl = out[out.kind == "play"]
    print("play: model label agrees with stars on", f"{(pl.label == pl.star_label).mean():.1%}", "of all reviews (incl. 1-3 words)")
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
