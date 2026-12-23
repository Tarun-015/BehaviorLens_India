"""Write the one file the Kaggle notebook needs: every text with its split and weak label.

Splits: train / test = exactly the split of train_baselines.py (same rows, same seed), so the
fine-tuned model is scored on the same test set as TF-IDF and MiniLM; human = the 600 rows of
labelling/sample_v1 (never trained on); play_other = Play reviews outside the training data
(1-3 words, duplicates); reddit = every Reddit post and comment.
Upload data/export/kaggle_behaviourlens.parquet to Kaggle as a PRIVATE dataset.

Run:  uv run python scripts/export_for_kaggle.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pandas as pd
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))
from behaviourlens.nlp.lang import tag_lang  # noqa: E402
from train_baselines import SEED, load  # noqa: E402


def main() -> None:
    used = load()
    strat = used.label + "|" + used.lang
    tr, te = train_test_split(used, test_size=0.2, random_state=SEED, stratify=strat)
    parts = [tr.assign(split="train"), te.assign(split="test")]
    comb = (ROOT / "data/combined").as_posix()
    allp = duckdb.sql(f"select mention_id, text, rating from '{comb}/playstore.parquet'").df()
    human = set(pd.read_csv(ROOT / "labelling/sample_v1_meta.csv").mention_id)
    rest = allp[~allp.mention_id.isin(set(used.mention_id))].copy()
    rest["split"] = rest.mention_id.map(lambda m: "human" if m in human else "play_other")
    rest["label"] = pd.cut(rest.rating, [0, 2, 3, 5], labels=["negative", "neutral", "positive"]).astype("string")
    red = duckdb.sql(f"""select mention_id, case when parent_id is null then coalesce(title,'') || '. ' || coalesce(text,'')
                         else coalesce(text,'') end as text from '{comb}/reddit.parquet'""").df()
    red["split"] = red.mention_id.map(lambda m: "human" if m in human else "reddit")
    df = pd.concat([p[["mention_id", "text", "label", "split"]] for p in parts] +
                   [rest[["mention_id", "text", "label", "split"]], red.assign(label=pd.NA)], ignore_index=True)
    df["lang"] = df.text.map(tag_lang)
    df["text"] = df.text.fillna("").str.slice(0, 2000)
    out = ROOT / "data/export"
    out.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / "kaggle_behaviourlens.parquet", index=False, compression="zstd")
    print(df.split.value_counts().to_dict(), "| file MB:",
          round((out / "kaggle_behaviourlens.parquet").stat().st_size / 1e6, 1))


if __name__ == "__main__":
    main()
