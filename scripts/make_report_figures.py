"""Draw the Phase 2 report figures from the result files (no model is re-run here).

Reads data/results/*.csv|parquet written by the Phase 2 scripts; writes docs/figures/*.png and
prints the numbers each figure shows, so the report quotes what the figures plot.

Run:  uv run python scripts/make_report_figures.py
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import binomtest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RES, FIG = ROOT / "data/results", ROOT / "docs/figures"
BLUE, GREY, RED, ORANGE, GREEN = "#1f5fa8", "#8a8a8a", "#c0392b", "#d98c1f", "#2e8b57"
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False})
LANG_NAMES = {"english": "English", "roman_hinglish": "Roman Hinglish", "devanagari": "Devanagari"}


def save(fig, name: str) -> None:
    fig.savefig(FIG / name, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("wrote", name)


def fig_language_gap() -> None:
    m = pd.read_csv(RES / "sentiment_weak_metrics.csv")
    models = [("vader", "VADER (no training)", GREY), ("minilm_lr", "Multilingual MiniLM + LR", ORANGE),
              ("tfidf_char_lr", "Char 2-5-gram TF-IDF + LR", BLUE), ("ensemble_tfidf_minilm", "TF-IDF + MiniLM combined", GREEN)]
    slices = list(LANG_NAMES)
    print(m[m.slice.isin(slices)].pivot(index="model", columns="slice", values="macro_f1").round(3).to_string())
    # Shows: Sentiment macro-F1 by language: point plot, language across, macro-F1 up, four models.
    #        Char TF-IDF scores 0.645 English, 0.569 Roman Hinglish, 0.549 Devanagari; MiniLM 0.481 on Roman Hinglish.
    # Methods:
    # 1. Play Store reviews with 4+ words, labelled from stars (1-2 negative, 3 neutral, 4-5 positive).
    # 2. Exact duplicate texts and the 600 human-labelling rows removed; 80/20 split stratified by label and language.
    # 3. Language from a rule: Devanagari script, else 2+ common Hindi words in Latin script, else English.
    # 4. Macro-F1 over the three classes on the 10,514 test reviews; bars are bootstrap 95% CIs (1,000 resamples).
    # 5. Dashed marks: a model that always says "positive".
    fig, ax = plt.subplots(figsize=(7, 3.8))
    off = np.linspace(-0.27, 0.27, len(models))
    for (key, lab, col), dx in zip(models, off):
        d = m[m.model == key].set_index("slice").loc[slices]
        x = np.arange(len(slices)) + dx
        ax.errorbar(x, d.macro_f1, yerr=[d.macro_f1 - d.ci_low, d.ci_high - d.macro_f1], fmt="o", color=col,
                    capsize=2, ms=5, label=lab)
    maj = m[m.model == "majority_positive"].set_index("slice").loc[slices]
    for i, v in enumerate(maj.macro_f1):
        ax.hlines(v, i - 0.38, i + 0.38, colors=GREY, linestyles="dashed", lw=1)
    ax.text(-0.38, maj.macro_f1.iloc[0] - 0.035, "always 'positive'", fontsize=7, color=GREY)
    ax.set_xticks(range(len(slices)), [f"{LANG_NAMES[s]}\n(n = {int(maj.loc[s, 'n']):,})" for s in slices])
    ax.set_ylabel("Macro-F1 vs star labels (3 classes)")
    ax.set_ylim(0, 0.8)
    ax.legend(frameon=False, fontsize=8, loc="upper right", ncol=2)
    ax.set_title("Sentiment models by language: test set of Play Store reviews", fontsize=10)
    save(fig, "fig1_language_gap.png")


def fig_aspect_lift() -> None:
    lift = pd.read_csv(RES / "aspect_star_lift.csv")
    lift = lift[lift.tag == "asp"].sort_values("ratio")
    print(lift.round(4).to_string(index=False))
    # Shows: Aspect tags in angry vs happy reviews: dumbbell plot, share of reviews across, one row per aspect.
    #        Refund appears in 11.4% of 1-2 star vs 0.9% of 4-5 star reviews (12x); service quality about equal.
    # Methods:
    # 1. Play Store reviews with 4+ words, all brands and months.
    # 2. Aspect tag = a multilingual seed word, or a classifier trained with the seed words masked out.
    # 3. Share of 1-2 star and of 4-5 star reviews carrying each tag; ratio printed at right.
    fig, ax = plt.subplots(figsize=(7, 3.6))
    y = np.arange(len(lift))
    ax.hlines(y, lift.rate_4_5_star * 100, lift.rate_1_2_star * 100, color="#cccccc", lw=2)
    ax.plot(lift.rate_4_5_star * 100, y, "o", color=BLUE, label="4-5 star reviews")
    ax.plot(lift.rate_1_2_star * 100, y, "o", color=RED, label="1-2 star reviews")
    ax.set_yticks(y, lift.aspect.str.replace("_", " "))
    xmax = lift.rate_1_2_star.max() * 100
    for yi, r in zip(y, lift.ratio):
        ax.text(xmax * 1.08, yi, f"{r:.1f}x", va="center", fontsize=8, color="#444444")
    ax.set_xlim(0, xmax * 1.2)
    ax.set_xlabel("% of reviews tagged with the aspect")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.45, -0.16), ncol=2, fontsize=8)
    ax.set_title("Do aspect tags track complaints? Tag rate in 1-2 vs 4-5 star reviews", fontsize=10)
    save(fig, "fig2_aspect_star_lift.png")


def fig_aspect_by_category() -> None:
    t = pd.read_parquet(RES / "brand_aspect_month.parquet")
    v = t[(t.month == "all") & (t.source == "play") & (t.metric == "tag_share") & (t.aspect != "all")]
    h = v.pivot_table(index="category", columns="aspect", values="value", aggfunc="median") * 100
    order = ["refund", "delivery_time", "order_accuracy", "payment", "customer_support", "price_fees",
             "app_tech", "account_kyc", "service_quality"]
    h = h[order]
    print(h.round(1).to_string())
    # Shows: Aspect mix by category: heatmap, aspect across, category down, % of Play reviews (median brand).
    #        Travel 22.3% customer support; quick commerce 7.0% delivery time; fintech 6.5% payment; edtech 8.9% app.
    # Methods:
    # 1. All Play Store reviews, Jan-Nov 2026, weighted by n_seen / n_kept so each month counts by its real volume.
    # 2. Per brand: weighted share of reviews tagged with each aspect.
    # 3. Cell = median of those brand shares within the category (3-5 brands per category).
    fig, ax = plt.subplots(figsize=(8, 3.6))
    im = ax.imshow(h.values, cmap="Blues", aspect="auto", vmin=0)
    ax.set_xticks(range(len(order)), [a.replace("_", "\n") for a in order], fontsize=8)
    ax.set_yticks(range(len(h)), [c.replace("_", " ") for c in h.index])
    for i in range(h.shape[0]):
        for j in range(h.shape[1]):
            val = h.values[i, j]
            ax.text(j, i, f"{val:.1f}", ha="center", va="center", fontsize=7.5,
                    color="white" if val > h.values.max() * 0.6 else "#222222")
    ax.spines[["left", "bottom"]].set_visible(False)
    fig.colorbar(im, ax=ax, label="% of reviews", shrink=0.8)
    ax.set_title("What each category's Play Store reviews talk about (Jan-Nov 2026)", fontsize=10)
    save(fig, "fig3_aspect_by_category.png")


def fig_comparisons() -> None:
    s = pd.read_parquet(RES / "comparison_brand_scores.parquet")
    posts = s.drop_duplicates("post_id")
    n_joint = int((posts.post_type == "joint").sum())
    n_con = int((posts.post_type == "contrastive").sum())
    n_expl = int(s[s.comparative != 0].post_id.nunique())
    print(f"posts: joint {n_joint}, contrastive {n_con}, with explicit comparative {n_expl}")
    pt = pd.read_csv(RES / "comparison_pairs.csv")
    top = pt[pt.aspect == "overall"].sort_values("n_posts", ascending=False).head(4).copy()
    top["decided"] = top.a_ahead + top.b_ahead
    top["p_value"] = [binomtest(int(a), int(d)).pvalue if d else np.nan for a, d in zip(top.a_ahead, top.decided)]
    print(top[["pair", "n_posts", "n_contrastive", "a_ahead", "b_ahead", "decided", "p_value"]].round(3).to_string(index=False))
    # Shows: Multi-brand Reddit posts: (a) bar chart of post types; (b) stacked bars, who comes out ahead in
    #        contrastive posts for the four largest pairs. 2,242 of 2,721 posts are joint; the smallest p is 0.035
    #        (Instamart vs Swiggy), above the corrected 0.0125.
    # Methods:
    # 1. Reddit posts naming two or more of the 25 brands (title + body).
    # 2. Clauses split at sentence ends and contrast words; a clause belongs to the brands it names, else to the last named.
    # 3. Joint = no brand has a clause of its own; contrastive = each brand does, or an explicit "X better than Y".
    # 4. Brand score = mean clause (p positive - p negative) from the char TF-IDF model, +/-1 for explicit comparatives.
    # 5. "Ahead" = score higher by more than 0.2; p-values: two-sided binomial test of ahead counts against 50/50,
    #    judged against 0.05 / 4 for the four pairs shown.
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.4), gridspec_kw={"width_ratios": [1, 1.8]})
    ax[0].bar(["Joint\n(brands only\ntogether)", "Contrastive\n(each brand\nhas own clause)"], [n_joint, n_con],
              color=[GREY, BLUE])
    for i, v in enumerate([n_joint, n_con]):
        ax[0].text(i, v + 30, f"{v:,}", ha="center", fontsize=8)
    ax[0].set_ylabel("Reddit posts naming 2+ brands")
    ax[0].set_title(f"(a) Most multi-brand posts are not comparisons\n({n_expl} posts say 'X better than Y')", fontsize=9)
    names = {"swiggy": "Swiggy", "zomato": "Zomato", "rapido": "Rapido", "uber_in": "Uber", "instamart": "Instamart",
             "blinkit": "Blinkit", "zepto": "Zepto"}
    y = np.arange(len(top))
    nd = top.n_contrastive - top.decided
    ax[1].barh(y, top.a_ahead, color=BLUE)
    ax[1].barh(y, top.b_ahead, left=top.a_ahead, color=ORANGE)
    ax[1].barh(y, nd, left=top.decided, color="#dddddd")
    for yi, r in zip(y, top.itertuples()):
        ax[1].text(r.n_contrastive + 1, yi, f"{names.get(r.a, r.a)} {r.a_ahead} vs {names.get(r.b, r.b)} {r.b_ahead}"
                   f"  (p = {r.p_value:.2f})", va="center", fontsize=8)
    ax[1].set_yticks(y, [f"{names.get(a, a)} vs {names.get(b, b)}" for a, b in zip(top.a, top.b)])
    ax[1].invert_yaxis()
    ax[1].set_xlim(0, top.n_contrastive.max() * 2.1)
    ax[1].set_xlabel("Contrastive posts")
    from matplotlib.patches import Patch
    ax[1].legend(handles=[Patch(color=BLUE, label="first brand ahead"), Patch(color=ORANGE, label="second brand ahead"),
                          Patch(color="#dddddd", label="no clear winner")], frameon=False, fontsize=7.5, loc="lower right")
    ax[1].set_title("(b) Head-to-head in contrastive posts: no pair passes\nBonferroni-corrected p < 0.0125 (4 tests)", fontsize=9)
    save(fig, "fig4_comparison_posts.png")


def fig_paytm() -> None:
    mo = pd.read_csv(RES / "event_paytm_monthly.csv")
    # Shows: Paytm on Reddit, Aug 2023-Jul 2024: three line plots (posts per month, share negative, share about
    #        payments), Paytm vs PhonePe+Google Pay. Volume and negativity show no clear change after the RBI order;
    #        Paytm's payment share rises from 0.100 before to 0.220 after.
    # Methods:
    # 1. Reddit posts and comments naming Paytm, PhonePe or Google Pay, Aug 2023 - Jul 2024
    #    (city subreddits Delhi, Bangalore, Mumbai).
    # 2. Top: posts per month from Phase 1's full monthly counts (not the sample).
    # 3. Middle: share of posts+comments the char TF-IDF sentiment model calls negative.
    # 4. Bottom: share tagged with the payment aspect (seed words + classifier).
    # 5. Bands: 95% CIs clustered by Reddit thread; PhonePe and Google Pay pooled as comparison.
    # 6. Dashed line: RBI order on Paytm Payments Bank, 31 Jan 2024.
    fig, ax = plt.subplots(3, 1, figsize=(8, 8.2), sharex=True)
    months = sorted(mo.month.unique())
    xi = {m: i for i, m in enumerate(months)}
    ev = xi["2024-01"] + 0.5
    for s_, col, lab in (("paytm", BLUE, "Paytm"), ("phonepe+gpay", GREY, "PhonePe + Google Pay")):
        m = mo[mo.series == s_].sort_values("month")
        x = m.month.map(xi)
        ax[0].plot(x, m.posts, marker="o", color=col, label=lab)
        ax[1].plot(x, m.p, marker="o", color=col)
        ax[1].fill_between(x, m.ci_low, m.ci_high, color=col, alpha=0.18, linewidth=0)
        ax[2].plot(x, m.pay_p, marker="o", color=col)
        ax[2].fill_between(x, m.pay_ci_low, m.pay_ci_high, color=col, alpha=0.18, linewidth=0)
    for a_ in ax:
        a_.axvline(ev, ls="--", color=RED, lw=1)
    ax[0].text(ev + 0.15, 0.04, "RBI order on Paytm Payments Bank\n31 Jan 2024", transform=ax[0].get_xaxis_transform(),
               color=RED, fontsize=8, va="bottom")
    ax[0].set_ylabel("Reddit posts per month")
    ax[0].set_ylim(0, None)
    ax[0].legend(frameon=False, loc="lower left")
    ax[1].set_ylabel("Share negative\n(sentiment model)")
    ax[1].set_ylim(0, 1)
    ax[2].set_ylabel("Share about payments\n(aspect tag)")
    ax[2].set_ylim(0, None)
    ax[2].set_xticks(range(len(months)), [pd.Timestamp(m + "-01").strftime("%b %y") for m in months], rotation=45)
    fig.suptitle("Paytm on Reddit before and after the RBI action (city subreddits)", fontsize=10)
    fig.tight_layout()
    save(fig, "fig6_paytm_rbi_event.png")


def fig_brand_negativity() -> None:
    t = pd.read_parquet(RES / "brand_aspect_month.parquet")
    a = t[(t.month == "all") & (t.aspect == "all")]
    play = a[(a.source == "play") & (a.metric == "neg_share_star")].set_index("brand_id")
    red = a[(a.source == "reddit") & (a.metric == "neg_share")].set_index("brand_id")
    order = play.value.sort_values().index
    print(pd.DataFrame({"play_star_neg": play.value, "reddit_model_neg": red.value,
                        "reddit_n": red.n}).loc[order].round(3).to_string())
    # Shows: Negative share by brand: dot plot, share across, 25 brands down, Play (stars) vs Reddit (model).
    #        Play ranges from 0.091 (Paytm) to 0.660 (JioMart); Reddit stays between about 0.40 and 0.59 for every brand.
    # Methods:
    # 1. Play: share of reviews with 1-2 stars, Jan-Nov 2026, weighted by n_seen / n_kept.
    # 2. Reddit: share of posts+comments the char TF-IDF model calls negative, all months; Swiggy rows tagged only
    #    through "Swiggy Instamart" removed.
    # 3. Bars: 95% CIs, Reddit clustered by thread.
    fig, ax = plt.subplots(figsize=(7, 6.4))
    y = np.arange(len(order))
    for d, col, lab in ((play, BLUE, "Play Store: 1-2 star share (observed)"),
                        (red, ORANGE, "Reddit: negative share (model)")):
        d = d.reindex(order)
        ax.errorbar(d.value, y, xerr=[d.value - d.ci_low, d.ci_high - d.value], fmt="o", color=col, ms=4,
                    capsize=0, lw=1, label=lab)
    ax.set_yticks(y, order)
    ax.set_xlim(0, 1)
    ax.set_xlabel("Share negative")
    ax.legend(frameon=False, loc="lower right", fontsize=8)
    ax.set_title("Negative share by brand: Play Store stars vs Reddit (model)", fontsize=10)
    save(fig, "fig5_brand_negativity.png")


def main() -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 200)
    fig_language_gap()
    fig_aspect_lift()
    fig_aspect_by_category()
    fig_comparisons()
    fig_paytm()
    fig_brand_negativity()


if __name__ == "__main__":
    main()
