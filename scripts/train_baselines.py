"""Phase 2, step 5: sentiment baselines trained on star-derived weak labels.

Weak label for a Play Store review with >= 4 words: 1-2 stars negative, 3 neutral, 4-5 positive.
Models: majority class, VADER (no training), character 2-5-gram TF-IDF + logistic regression.
The 600 rows in labelling/sample_v1_meta.csv are excluded so they stay an untouched test set.
Exact duplicate texts are dropped before the split so a test review never appears in training.

Scores here measure agreement with star ratings, not with human judgement of the text;
the human-label evaluation comes once labelling/labels_v1.csv exists.

Run:  uv run python scripts/train_baselines.py
Writes data/results/baselines_weak_metrics.csv, baselines_weak_confusion.csv,
       data/models/tfidf_char_lr.joblib
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from behaviourlens.nlp.lang import LANGS, tag_lang  # noqa: E402

SEED = 42
CLASSES = np.array(["negative", "neutral", "positive"])
C_GRID = (0.5, 2.0, 8.0)
N_BOOT = 1000


def load() -> pd.DataFrame:
    df = duckdb.sql(f"""
        select mention_id, brand_id, text, rating
        from '{(ROOT / "data/combined/playstore.parquet").as_posix()}'
        where rating is not null and length(string_split(trim(text), ' ')) >= 4
    """).df()
    df["label"] = np.select([df.rating <= 2, df.rating == 3], ["negative", "neutral"], "positive")
    df["lang"] = df.text.map(tag_lang)
    held = set(pd.read_csv(ROOT / "labelling/sample_v1_meta.csv").mention_id)
    n0 = len(df)
    df = df[~df.mention_id.isin(held)]
    df["norm"] = df.text.str.lower().str.replace(r"\s+", " ", regex=True).str.strip()
    n1 = len(df)
    df = df.drop_duplicates("norm")
    print(f"rows: {n0} with >=4 words; {n0 - n1} held out for human labels; "
          f"{n1 - len(df)} exact-duplicate texts dropped; {len(df)} used")
    return df.reset_index(drop=True)


def macro_f1(y, p) -> float:
    return f1_score(y, p, labels=CLASSES, average="macro", zero_division=0)


def boot_ci(y, p, rng) -> tuple[float, float]:
    yi = np.searchsorted(CLASSES, y)
    pi = np.searchsorted(CLASSES, p)
    n, k = len(yi), len(CLASSES)
    idx = rng.integers(0, n, size=(N_BOOT, n))
    cm = np.zeros((N_BOOT, k, k))
    for a in range(k):
        for b in range(k):
            cm[:, a, b] = ((yi[idx] == a) & (pi[idx] == b)).sum(1)
    tp = np.diagonal(cm, axis1=1, axis2=2)
    prec = np.divide(tp, cm.sum(1), out=np.zeros_like(tp), where=cm.sum(1) > 0)
    rec = np.divide(tp, cm.sum(2), out=np.zeros_like(tp), where=cm.sum(2) > 0)
    f1 = np.divide(2 * prec * rec, prec + rec, out=np.zeros_like(tp), where=(prec + rec) > 0)
    m = f1.mean(1)
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def vader_predict(texts) -> np.ndarray:
    sia = SentimentIntensityAnalyzer()
    c = np.array([sia.polarity_scores(t)["compound"] for t in texts])
    return np.where(c >= 0.05, "positive", np.where(c <= -0.05, "negative", "neutral"))


def tfidf_lr(c: float):
    return make_pipeline(
        TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=3,
                        sublinear_tf=True, max_features=400_000),
        LogisticRegression(C=c, class_weight="balanced", max_iter=3000),
    )


def main() -> None:
    t0 = time.time()
    df = load()
    strat = df.label + "|" + df.lang
    train, test = train_test_split(df, test_size=0.2, random_state=SEED, stratify=strat)
    tr, val = train_test_split(train, test_size=0.125, random_state=SEED,
                               stratify=train.label + "|" + train.lang)
    print("label share (all used):", df.label.value_counts(normalize=True).round(3).to_dict())
    print("test rows by lang:", test.lang.value_counts().to_dict())

    val_scores = {}
    for c in C_GRID:
        m = tfidf_lr(c).fit(tr.text, tr.label)
        val_scores[c] = macro_f1(val.label, m.predict(val.text))
    best_c = max(val_scores, key=val_scores.get)
    print("validation macro-F1 by C:", {k: round(v, 4) for k, v in val_scores.items()}, "-> C =", best_c)
    model = tfidf_lr(best_c).fit(train.text, train.label)

    preds = {
        "majority_positive": np.full(len(test), "positive"),
        "vader": vader_predict(test.text),
        "tfidf_char_lr": model.predict(test.text),
    }
    rng = np.random.default_rng(SEED)
    rows, conf = [], []
    for name, p in preds.items():
        for sl in ("all",) + LANGS:
            mask = np.ones(len(test), bool) if sl == "all" else (test.lang == sl).to_numpy()
            y, q = test.label.to_numpy()[mask], p[mask]
            lo, hi = boot_ci(y, q, rng)
            per = f1_score(y, q, labels=CLASSES, average=None, zero_division=0)
            rows.append(dict(model=name, slice=sl, n=int(mask.sum()), macro_f1=round(macro_f1(y, q), 4),
                             ci_low=round(lo, 4), ci_high=round(hi, 4),
                             f1_negative=round(per[0], 4), f1_neutral=round(per[1], 4),
                             f1_positive=round(per[2], 4)))
        cm = confusion_matrix(test.label, p, labels=CLASSES)
        conf.append(pd.DataFrame(cm, index=[f"{name}:true_{c}" for c in CLASSES],
                                 columns=[f"pred_{c}" for c in CLASSES]))
    res = pd.DataFrame(rows)
    out = ROOT / "data/results"
    out.mkdir(parents=True, exist_ok=True)
    res.to_csv(out / "baselines_weak_metrics.csv", index=False)
    pd.concat(conf).to_csv(out / "baselines_weak_confusion.csv")
    (ROOT / "data/models").mkdir(parents=True, exist_ok=True)
    joblib.dump(model, ROOT / "data/models/tfidf_char_lr.joblib")

    pd.set_option("display.width", 200)
    print(res.to_string(index=False))
    print(pd.concat(conf).to_string())
    vec, lr = model.named_steps.values()
    feats = np.array(vec.get_feature_names_out())
    for i, c in enumerate(lr.classes_):
        top = feats[np.argsort(lr.coef_[i])[-15:][::-1]]
        print(f"top char n-grams for {c}:", [repr(f) for f in top])
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
