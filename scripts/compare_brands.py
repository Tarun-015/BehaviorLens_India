"""Phase 2, step 7: brand-level sentiment inside Reddit posts that name two or more brands.

A post like "Zepto delivered in 8 minutes but Blinkit's support never replied" is neither
positive nor negative: it is good for one brand and bad for the other. Steps:
1. Split each multi-brand post (title + body) into clauses: sentence ends, new lines, and
   contrast words (but, whereas, however, lekin, jabki, compared to, vs).
2. Find which of the post's brands each clause names (loose aliases, e.g. "ola", "gpay").
   A clause naming no brand belongs to the brand named last (Reddit writers often name a
   brand once and then describe it).
3. Score each clause with the sentiment model (p_positive - p_negative), and give each brand
   the mean over its clauses. Explicit comparatives ("A is better/faster/cheaper than B",
   "A B se better hai") add +1 to the winner and -1 to the loser.
4. Brand label: score > 0.2 positive, < -0.2 negative, else neutral (thresholds: my pick).
5. Post type: "contrastive" if each brand has a clause naming it alone (or there is an explicit
   comparative), else "joint" (brands only appear together: a complaint about the category).
6. Brand-pair x aspect table for posts naming exactly that pair: who comes out ahead (counted
   in contrastive posts only) and how often each is criticised (all posts).

The sentiment model was trained on Play Store star labels, so this is a transfer to a new
domain; its accuracy on these rows is measured on the 200 human-labelled comparison rows.

Run:  uv run python scripts/compare_brands.py [--model tfidf_char_lr]
Writes data/results/comparison_brand_scores.parquet, comparison_pairs.csv
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from itertools import combinations
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from behaviourlens.nlp.aspects import ASPECTS, PATTERNS  # noqa: E402

ALIASES = {
    "zomato": r"zomato", "swiggy": r"swiggy(?!\s*instamart)", "blinkit": r"blinkit|grofers",
    "zepto": r"zepto", "instamart": r"instamart", "bigbasket": r"big\s?basket|\bbb\s?now",
    "jiomart": r"jio\s?mart", "amazon_in": r"amazon", "flipkart": r"flipkart", "meesho": r"meesho",
    "myntra": r"myntra", "ajio": r"ajio", "phonepe": r"phone\s?pe", "paytm": r"paytm",
    "gpay_in": r"google\s?pay|g\s?pay", "cred": r"cred", "pw": r"physics\s?wallah|\bpw",
    "unacademy": r"unacademy", "byjus": r"byju'?s?", "rapido": r"rapido", "ola": r"\bola",
    "uber_in": r"uber", "makemytrip": r"make\s?my\s?trip|\bmmt", "redbus": r"red\s?bus",
    "easemytrip": r"ease\s?my\s?trip|\bemt",
}
ALIAS_RE = {b: re.compile(rf"(?i)(?:{p})(?![a-z])") for b, p in ALIASES.items()}
SPLIT = re.compile(r"(?<=[.!?])\s+|\n+|;|\s(?:but|whereas|however|while|lekin|jabki|compared to|vs\.?|versus)\s",
                   re.I)
BETTER = r"better|faster|cheaper|quicker|more reliable|nicer|superior"
WORSE = r"worse|slower|costlier|more expensive|less reliable|pricier"
THRESH = 0.2


def comparatives(text: str, brands: list[str]) -> dict[str, float]:
    bonus = {b: 0.0 for b in brands}
    for a, b in combinations(brands, 2):
        for x, y in ((a, b), (b, a)):
            px, py = ALIASES[x], ALIASES[y]
            if re.search(rf"(?i)(?:{px})\W+(?:\w+\W+){{0,4}}?(?:{BETTER})\s+than\s+(?:\w+\W+){{0,2}}?(?:{py})", text) or \
               re.search(rf"(?i)(?:{px})\W+(?:\w+\W+){{0,2}}?(?:{py})\s+se\s+(?:much\s+|bahut\s+|zyada\s+)?"
                         rf"(?:better|accha|acha|achha|sasta|fast|badhiya)", text):
                bonus[x] += 1.0
                bonus[y] -= 1.0
            if re.search(rf"(?i)(?:{px})\W+(?:\w+\W+){{0,4}}?(?:{WORSE})\s+than\s+(?:\w+\W+){{0,2}}?(?:{py})", text):
                bonus[x] -= 1.0
                bonus[y] += 1.0
    return bonus


def is_contrastive(text: str, brands: list[str]) -> bool:
    """True when every brand has at least one clause naming it alone. In most multi-brand
    posts the brands only ever appear together ("Swiggy/Zomato both charge platform fees"):
    those are joint complaints about a category, not comparisons."""
    own = {b: 0 for b in brands}
    for c in SPLIT.split(text):
        named = [b for b in brands if ALIAS_RE[b].search(c or "")]
        if len(named) == 1:
            own[named[0]] += 1
    return all(v > 0 for v in own.values())


def clauses_by_brand(text: str, brands: list[str]) -> dict[str, list[str]]:
    out = {b: [] for b in brands}
    last: list[str] = []
    for c in SPLIT.split(text):
        c = (c or "").strip()
        if len(c) < 3:
            continue
        named = [b for b in brands if ALIAS_RE[b].search(c)]
        owners = named or last
        for b in owners:
            out[b].append(c)
        if named:
            last = named
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="tfidf_char_lr")
    args = ap.parse_args()
    t0 = time.time()
    model = joblib.load(ROOT / f"data/models/{args.model}.joblib")
    cls = list(model.classes_)
    i_neg, i_pos = cls.index("negative"), cls.index("positive")

    posts = duckdb.sql(f"""
        select coalesce(native_id, url) as post_id, list(brand_id order by brand_id) as brands,
               list(mention_id order by brand_id) as mention_ids,
               any_value(coalesce(title, '') || '. ' || coalesce(text, '')) as text,
               any_value(month) as month
        from '{(ROOT / "data/combined/reddit.parquet").as_posix()}'
        where parent_id is null
        group by 1 having count(distinct brand_id) >= 2
    """).df()
    print("multi-brand posts:", len(posts))

    rows = []
    for r in posts.itertuples(index=False):
        brands = list(r.brands)
        cl = clauses_by_brand(r.text, brands)
        bonus = comparatives(r.text, brands)
        contrast = is_contrastive(r.text, brands) or any(v != 0 for v in bonus.values())
        for b, mid in zip(brands, r.mention_ids):
            rows.append(dict(post_id=r.post_id, mention_id=mid, brand_id=b, month=r.month,
                             n_brands=len(brands), others=",".join(x for x in brands if x != b),
                             clauses=cl[b], comparative=bonus[b],
                             post_type="contrastive" if contrast else "joint"))
    df = pd.DataFrame(rows)
    flat = [(i, c) for i, cs in enumerate(df.clauses) for c in cs]
    probs = model.predict_proba([c for _, c in flat]) if flat else np.zeros((0, len(cls)))
    s = probs[:, i_pos] - probs[:, i_neg]
    owner = np.array([i for i, _ in flat])
    df["n_clauses"] = np.bincount(owner, minlength=len(df))
    sums = np.bincount(owner, weights=s, minlength=len(df))
    df["text_score"] = np.where(df.n_clauses > 0, sums / np.maximum(df.n_clauses, 1), np.nan)
    df["score"] = df.text_score.fillna(0) + df.comparative
    df.loc[(df.n_clauses == 0) & (df.comparative == 0), "score"] = np.nan
    df["label"] = np.select([df.score > THRESH, df.score < -THRESH], ["positive", "negative"], "neutral")
    df.loc[df.score.isna(), "label"] = "not_located"
    # per-aspect brand score: mean clause score over that brand's clauses that carry the aspect
    clause_scores = pd.Series(s).groupby(owner).apply(list).reindex(range(len(df)))
    for a in ASPECTS:
        vals = []
        for cs, sc in zip(df.clauses, clause_scores):
            hit = [v for c, v in zip(cs, sc if isinstance(sc, list) else []) if PATTERNS[a].search(c)]
            vals.append(float(np.mean(hit)) if hit else np.nan)
        df[f"score_{a}"] = vals
    df["model"] = args.model
    out = ROOT / "data/results"
    df.drop(columns="clauses").to_parquet(out / "comparison_brand_scores.parquet", index=False)

    # pair table: posts naming exactly two brands. "ahead" is counted only in contrastive
    # posts; "criticised" in all posts, split by post type.
    two = df[df.n_brands == 2]
    pairs = []
    for pid, g in two.groupby("post_id"):
        g = g.sort_values("brand_id")
        a, b = g.iloc[0], g.iloc[1]
        for asp, col in [("overall", "score")] + [(x, f"score_{x}") for x in ASPECTS]:
            sa, sb = a[col], b[col]
            if pd.isna(sa) and pd.isna(sb):
                continue
            con = a.post_type == "contrastive"
            pairs.append(dict(pair=f"{a.brand_id} vs {b.brand_id}", aspect=asp, a=a.brand_id, b=b.brand_id,
                              contrastive=int(con),
                              a_ahead=int(con and pd.notna(sa) and pd.notna(sb) and sa - sb > THRESH),
                              b_ahead=int(con and pd.notna(sa) and pd.notna(sb) and sb - sa > THRESH),
                              a_criticised=int(pd.notna(sa) and sa < -THRESH),
                              b_criticised=int(pd.notna(sb) and sb < -THRESH)))
    pt = pd.DataFrame(pairs).groupby(["pair", "aspect", "a", "b"], as_index=False).agg(
        n_posts=("a_ahead", "size"), n_contrastive=("contrastive", "sum"), a_ahead=("a_ahead", "sum"), b_ahead=("b_ahead", "sum"),
        a_criticised=("a_criticised", "sum"), b_criticised=("b_criticised", "sum"))
    pt = pt.sort_values(["n_posts"], ascending=False)
    pt.to_csv(out / "comparison_pairs.csv", index=False)

    pd.set_option("display.width", 220)
    print("brand rows:", len(df), "| label share:", df.label.value_counts(normalize=True).round(3).to_dict())
    print("rows with an explicit comparative:", int((df.comparative != 0).sum()))
    pt_posts = df.drop_duplicates("post_id")
    print("posts by type:", pt_posts.post_type.value_counts().to_dict())
    top = pt[pt.aspect == "overall"].head(10)
    print(top.to_string(index=False))
    for p in top.pair.head(3):
        print(pt[(pt.pair == p) & (pt.aspect != "overall")].head(6).to_string(index=False))
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
