"""Phase 2, step 6: multilingual sentence embeddings + logistic regression, star weak labels.

Same data, duplicate removal, 80/20 split and test set as scripts/train_baselines.py, so the
numbers are directly comparable. Embeddings: frozen paraphrase-multilingual-MiniLM-L12-v2
(Qdrant's quantised ONNX export, run with fastembed on CPU), cached in data/cache/.
If the machine cannot reach huggingface.co, download the model once into data/cache/minilm:
  uvx --from huggingface_hub hf download Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q --local-dir data/cache/minilm
Also scores an ensemble that averages the
TF-IDF and embedding class probabilities, and a paired bootstrap of (model - TF-IDF) per
language slice, which is the comparison the report rests on.

Run:  uv run python scripts/train_embedding_clf.py      (after train_baselines.py)
Writes data/results/sentiment_weak_metrics.csv, sentiment_weak_paired_diff.csv,
       data/models/minilm_lr.joblib
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from train_baselines import CLASSES, LANGS, N_BOOT, SEED, boot_ci, load, macro_f1  # noqa: E402

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
C_GRID = (0.25, 1.0, 4.0)
CACHE = ROOT / "data/cache"


def embed(df: pd.DataFrame) -> np.ndarray:
    f_emb, f_ids = CACHE / "emb_play_minilm.npy", CACHE / "emb_play_minilm_ids.txt"
    if f_emb.exists() and f_ids.exists() and f_ids.read_text().split("\n") == list(df.mention_id):
        print("embeddings: from cache")
        return np.load(f_emb)
    from fastembed import TextEmbedding
    local = CACHE / "minilm"   # files of Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q
    if (local / "model_optimized.onnx").exists():
        m = TextEmbedding(MODEL, specific_model_path=str(local))
    else:
        m = TextEmbedding(MODEL, cache_dir=str(CACHE / "fastembed"))
    t = time.time()
    E = np.array(list(m.embed(df.text.tolist(), batch_size=64)), dtype=np.float32)
    print(f"embedded {len(df)} texts in {time.time() - t:.0f} s")
    CACHE.mkdir(parents=True, exist_ok=True)
    np.save(f_emb, E)
    f_ids.write_text("\n".join(df.mention_id))
    return E


def binary_f1(y, p) -> float:
    """Negative-vs-positive macro-F1 on reviews whose star label is not neutral;
    a neutral prediction there counts as a miss."""
    keep = y != "neutral"
    return f1_score(y[keep], p[keep], labels=["negative", "positive"], average="macro", zero_division=0)


def main() -> None:
    t0 = time.time()
    df = load()
    E = embed(df)
    pos = np.arange(len(df))
    strat = df.label + "|" + df.lang
    tr_i, te_i = train_test_split(pos, test_size=0.2, random_state=SEED, stratify=strat)
    trn = df.iloc[tr_i]
    tr2_i, va_i = train_test_split(tr_i, test_size=0.125, random_state=SEED,
                                   stratify=trn.label + "|" + trn.lang)
    y = df.label.to_numpy()

    def lr(c):
        return LogisticRegression(C=c, class_weight="balanced", max_iter=3000)
    val = {c: macro_f1(y[va_i], lr(c).fit(E[tr2_i], y[tr2_i]).predict(E[va_i])) for c in C_GRID}
    best_c = max(val, key=val.get)
    print("validation macro-F1 by C:", {k: round(v, 4) for k, v in val.items()}, "-> C =", best_c)
    emb_lr = lr(best_c).fit(E[tr_i], y[tr_i])
    joblib.dump(emb_lr, ROOT / "data/models/minilm_lr.joblib")

    test = df.iloc[te_i]
    tfidf = joblib.load(ROOT / "data/models/tfidf_char_lr.joblib")
    p_tf = tfidf.predict_proba(test.text)
    p_em = emb_lr.predict_proba(E[te_i])
    assert list(tfidf.classes_) == list(emb_lr.classes_) == list(CLASSES)
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    sia = SentimentIntensityAnalyzer()
    comp = np.array([sia.polarity_scores(t)["compound"] for t in test.text])
    preds = {
        "majority_positive": np.full(len(test), "positive"),
        "vader": np.where(comp >= 0.05, "positive", np.where(comp <= -0.05, "negative", "neutral")),
        "tfidf_char_lr": CLASSES[p_tf.argmax(1)],
        "minilm_lr": CLASSES[p_em.argmax(1)],
        "ensemble_tfidf_minilm": CLASSES[(p_tf + p_em).argmax(1)],
    }

    yt = test.label.to_numpy()
    lang = test.lang.to_numpy()
    rng = np.random.default_rng(SEED)
    rows = []
    for name, p in preds.items():
        for sl in ("all",) + LANGS:
            m = np.ones(len(test), bool) if sl == "all" else lang == sl
            lo, hi = boot_ci(yt[m], p[m], rng)
            per = f1_score(yt[m], p[m], labels=CLASSES, average=None, zero_division=0)
            rows.append(dict(model=name, slice=sl, n=int(m.sum()),
                             macro_f1=round(macro_f1(yt[m], p[m]), 4), ci_low=round(lo, 4), ci_high=round(hi, 4),
                             binary_f1_neg_pos=round(binary_f1(yt[m], p[m]), 4),
                             f1_negative=round(per[0], 4), f1_neutral=round(per[1], 4), f1_positive=round(per[2], 4)))
    res = pd.DataFrame(rows)

    # paired bootstrap: same resampled reviews for both models
    diffs = []
    for name in ("minilm_lr", "ensemble_tfidf_minilm"):
        for sl in ("all",) + LANGS:
            m = np.ones(len(test), bool) if sl == "all" else lang == sl
            yy, a, b = yt[m], preds[name][m], preds["tfidf_char_lr"][m]
            d = []
            for _ in range(N_BOOT):
                i = rng.integers(0, len(yy), len(yy))
                d.append(macro_f1(yy[i], a[i]) - macro_f1(yy[i], b[i]))
            diffs.append(dict(model=name, vs="tfidf_char_lr", slice=sl, n=int(m.sum()),
                              diff_macro_f1=round(macro_f1(yy, a) - macro_f1(yy, b), 4),
                              ci_low=round(float(np.percentile(d, 2.5)), 4),
                              ci_high=round(float(np.percentile(d, 97.5)), 4)))
    dif = pd.DataFrame(diffs)

    out = ROOT / "data/results"
    res.to_csv(out / "sentiment_weak_metrics.csv", index=False)
    dif.to_csv(out / "sentiment_weak_paired_diff.csv", index=False)
    pd.set_option("display.width", 220)
    print(res.to_string(index=False))
    print(dif.to_string(index=False))
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
