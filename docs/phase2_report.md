# Phase 2 report: Hinglish-aware sentiment, aspects and brand comparisons

> **Status: draft, 23 Dec 2026.** Every number below was computed by the scripts listed in
> [Reproduce](#reproduce) on the frozen `data-v1` dataset. Sections marked **⏳** wait for the
> 600 hand labels (`labelling/labels_v1.csv`, labelled by the author, not by a model). Until then,
> every model score here measures **agreement with star ratings**, not agreement with human judgement.

## 1. What Phase 2 asks

1. Do standard and multilingual sentiment models still work on the way Indians actually review
   apps: English, **Roman-script Hinglish** ("delivery bahut late aaya") and **Devanagari**?
2. What do customers of 25 Indian consumer apps complain about, by category, as **aspects**
   (refund, delivery time, wrong items, payment, support, fees, app bugs, KYC, service quality)?
3. When a Reddit post names two brands, which one comes out ahead?
4. Did the RBI action on Paytm Payments Bank (31 Jan 2024) change how Reddit talks about Paytm?

## 2. Data used

| Source | Rows | Notes |
|---|---|---|
| Play Store reviews | 124,746 | 25 apps; analysis window Jan–Nov 2026; weights `n_seen / n_kept` restore real monthly volume |
| …with 4+ words (model training/testing) | 52,568 | after removing 1,159 exact duplicate texts and the 250 Play rows held out for hand labelling |
| Reddit posts | 18,579 | city subreddits (mainly Delhi, Bangalore, Mumbai), 2020–2026 |
| Reddit comments | 233,360 | from sampled threads; analysed with thread-clustered standard errors |

**Data fix found in Phase 2:** the Phase 1 brand matcher tagged a post as Swiggy whenever it said
"Swiggy Instamart". 140 posts and 2,203 comments (6.3% of Swiggy's Reddit rows) were tagged Swiggy
only that way; the analysis tables drop them. The frozen raw data is unchanged.

Language is tagged by a rule (`src/behaviourlens/nlp/lang.py`): any Devanagari character → Devanagari;
else two or more common Hindi words in Latin script → Roman Hinglish; else English.

## 3. Sentiment: does "multilingual" mean "works on Hinglish"?

**Setup.** Weak labels from stars (1–2 negative, 3 neutral, 4–5 positive) on the 52,568 reviews;
80/20 split stratified by label × language; the same 10,514 test reviews for every model.
Macro-F1 over three classes, 95% CIs from 1,000 bootstrap resamples.

![Sentiment models by language](figures/fig1_language_gap.png)

*Figure 1. Macro-F1 against star labels on the test set, by language. Dashed: a model that always
says "positive".*

| Model | All | English (8,571) | Roman Hinglish (1,045) | Devanagari (898) |
|---|---|---|---|---|
| Always "positive" | 0.214 | 0.209 | 0.211 | 0.256 |
| VADER (English lexicon, no training) | 0.512 | 0.558 | 0.321 | 0.107 |
| Frozen multilingual MiniLM-L12 + LR | 0.616 | 0.640 | 0.481 | 0.548 |
| **Char 2–5-gram TF-IDF + LR** | 0.631 | 0.645 | **0.569** | 0.549 |
| TF-IDF + MiniLM combined (mean probabilities) | **0.647** | **0.662** | 0.567 | **0.593** |

Change vs char TF-IDF, scored on the same bootstrap resamples (95% CI):

| | All | English | Roman Hinglish | Devanagari |
|---|---|---|---|---|
| MiniLM | −0.015 (−0.025, −0.005) | −0.005 (−0.016, +0.005) | **−0.088 (−0.115, −0.059)** | −0.001 (−0.044, +0.040) |
| Combined | +0.016 (+0.009, +0.024) | +0.017 (+0.008, +0.024) | −0.002 (−0.025, +0.020) | +0.044 (+0.009, +0.080) |

**Findings**
- **An English lexicon fails on Indian reviews.** VADER scores 0.107 on Devanagari, below the
  always-"positive" baseline (0.256), and 0.321 on Roman Hinglish.
- **A general multilingual encoder is worse than character n-grams on Roman Hinglish** (−0.088).
  MiniLM learned Hindi from Devanagari text; romanised Hindi reaches it as broken English. Character
  n-grams do not care about script, so "bakwas" and "bekar" are learned directly from data.
- Combining the two adds +0.016 overall and +0.044 on Devanagari, and nothing on Roman Hinglish.
- **Neutral is not learned by any model** (F1 0.14 TF-IDF, 0.16 MiniLM, 0.17 combined): neutral is
  3.1% of reviews, and a 3-star review is usually a mixed complaint, not a neutral one. Separating
  negative from positive works far better: negative-vs-positive F1 0.888 (TF-IDF), 0.895 (combined).

**⏳ Against human labels.** Macro-F1 with 95% CI for every model on the 600 hand-labelled rows,
by language and by source (Play / Reddit posts / Reddit comments), and Cohen's kappa of the
author's 100-row blind re-label. Not yet available.

**⏳ Code-mixed model.** HingRoBERTa (L3Cube, pre-trained on Roman Hinglish) fine-tuned on the same
split on a Kaggle GPU (`kaggle/hingroberta_sentiment.ipynb`). Not yet run.

## 4. Aspects: what customers talk about

**Method.** A seed lexicon of English, Roman Hinglish and Devanagari terms for nine aspects
(`src/behaviourlens/nlp/aspects.py`), plus, per aspect, a logistic regression trained on word
1–2-grams **with every seed word masked out**, so it can only learn from context (out-of-fold,
3 folds). An aspect tag says what a text is about; praise or complaint comes from sentiment.

**Validity check without labels.** Complaint aspects should be much more frequent in angry reviews.

![Aspect tag rate in 1-2 vs 4-5 star reviews](figures/fig2_aspect_star_lift.png)

*Figure 2. Share of Play reviews (4+ words) carrying each aspect tag, 1–2 star vs 4–5 star.*

Order accuracy (34×), refund (12×), customer support (5.5×) and KYC (5.2×) behave like complaint
aspects. Price/fees (1.3×) and service quality (1.0×) are just as common in praise ("good
discounts", "great teachers"): for them only the polarity, not the tag, says anything about
satisfaction.

![Aspect mix by category](figures/fig3_aspect_by_category.png)

*Figure 3. Share of Play reviews mentioning each aspect, Jan–Nov 2026, median brand per category.*

- **Travel** apps stand out on customer support (22.3% of reviews) and refunds (7.0%).
- **Quick commerce** leads on delivery time (7.0%) and wrong or missing items (1.8%).
- **Fintech** reviews are about payments (6.5%); **edtech** reviews about the app itself (8.9%).
- **Mobility** reviews are the most about price and fares (8.6%).

**Limits seen so far**
- The masked-context classifier adds little: about 3,000 tags beyond the seeds across 376,685 texts,
  none for order accuracy or KYC; some additions are right ("lost my money, did not receive the
  product" → refund), some wrong ("order at night" → delivery time).
- Seed coverage is lower for Devanagari: 11.9% of Devanagari Play reviews get any aspect, vs 20.0%
  English and 24.4% Roman Hinglish, which suggests missing Hindi terms.

**⏳ Against human labels.** Precision and recall per aspect, seeds vs seeds + classifier; the
classifier is kept only if it raises recall without a clear loss of precision.

## 5. Brand vs brand on Reddit: most "comparisons" are not comparisons

**Method.** Each post naming two or more brands is split into clauses at sentence ends and contrast
words (but, whereas, lekin, jabki, vs). A clause belongs to the brands it names, otherwise to the
brand named last. Brand score = mean clause sentiment (p positive − p negative); an explicit
"X better/faster/cheaper than Y" or "X Y se better hai" adds ±1. A post is **contrastive** if each
brand has at least one clause of its own (or there is an explicit comparative), otherwise **joint**.

![Multi-brand Reddit posts](figures/fig4_comparison_posts.png)

*Figure 4. (a) Post types among 2,721 posts naming 2+ brands. (b) Who comes out ahead in contrastive
posts, four largest pairs; p from a two-sided binomial test against 50/50.*

- **82% of multi-brand posts are joint** (2,242 of 2,721): the brands only appear together
  ("Swiggy/Zomato both charge platform fees"). These are complaints about a category, not
  comparisons. Only 8 posts say "X is better than Y" outright.
- In contrastive posts, **no pair has a winner that survives a correction for four tests**:
  Swiggy 17 vs Zomato 26 (p = 0.22), Rapido 24 vs Uber 15 (p = 0.20), Instamart 6 vs Swiggy 17
  (p = 0.035, above the corrected 0.0125), Blinkit 3 vs Zepto 3.
- At aspect level the contrastive counts fall to 0–7 per cell, too few to report a winner per aspect.
  The aspect-level picture is therefore reported as **joint criticism**: in Swiggy + Zomato posts the
  most common joint topic is price/fees (201 posts), with both brands criticised at similar rates
  (Swiggy in 99 posts, Zomato in 87).
- The Instamart vs Swiggy pair also contains posts tagged Swiggy only through "Swiggy Instamart"
  (Section 2). Contrastive posts are not affected: they need a clause naming Swiggy on its own.

**⏳ Against human labels.** Accuracy of the per-brand label on the 200 hand-labelled comparison rows.

## 6. Brand sentiment: Play Store stars vs Reddit

![Negative share by brand](figures/fig5_brand_negativity.png)

*Figure 5. Play: share of 1–2 star reviews (observed), Jan–Nov 2026. Reddit: share the TF-IDF model
calls negative, all months. 95% CIs, Reddit clustered by thread.*

- On the Play Store the 25 brands spread widely: from 9.0% 1–2 star reviews (Paytm) to 66.0%
  (JioMart) and 65.6% (BYJU'S).
- On Reddit every brand sits between 0.40 and 0.59 negative, and 71% of Reddit **posts** are
  called negative. City subreddits are where people go to complain or ask for help, but a model
  trained on star ratings may also misread Reddit's longer questions and stories. **⏳** The
  Reddit rows in the hand labels will separate the two; until then, Reddit sentiment is reported
  only for within-brand change (Section 7), not for ranking brands.
- On Play, the model's labels agree with stars on 90.4% of all reviews (most of them seen in
  training). Its negative share is 0.4–7.0 points below the star-based share for 24 brands and
  0.3 points above for EaseMyTrip, so Play sentiment is reported from stars.

## 7. Event study: Paytm and the RBI order of 31 Jan 2024

**Design.** Reddit, six months before (Aug 2023–Jan 2024) vs six months after (Feb–Jul 2024),
Paytm vs PhonePe + Google Pay pooled. Volume from Phase 1's full monthly counts; shares weighted,
with thread-cluster bootstrap CIs (2,000 draws); about 145 Paytm threads per period.

![Paytm on Reddit around the RBI order](figures/fig6_paytm_rbi_event.png)

*Figure 6. Posts per month, share negative and share about payments.*

| Measure | Paytm before → after | Paytm change (95% CI) | vs PhonePe + GPay (95% CI) |
|---|---|---|---|
| Posts (6-month total) | 138 → 129 | ×0.94 (0.74, 1.19) | ×0.96 (0.68, 1.33) |
| Share negative | 0.515 → 0.489 | −0.03 (−0.12, +0.06) | −0.07 (−0.18, +0.05) |
| **Share about payments** | **0.100 → 0.220** | **+0.12 (+0.05, +0.19)** | **+0.09 (+0.00, +0.18)** |
| Share about KYC / account | 0.007 → 0.028 | +0.02 (+0.01, +0.04) | +0.01 (−0.01, +0.03) |
| Mentions of RBI / the bank / a ban | 0.032 → 0.088 | +0.06 (−0.02, +0.14) | +0.06 (−0.02, +0.15) |

**Reading.** The order changed **what** Reddit said about Paytm more than **how much** or **how
negatively**: payment talk roughly doubled (29% of Paytm texts in Feb 2024, 32% in May 2024), while volume
spiked for one month (37 posts vs about 23) and negativity showed no detectable change.

**What this does not show**
- Paytm's payment share was already rising before the order (0.08 in Aug–Oct 2023 to 0.18 in
  Jan 2024), so part of the jump continues that trend; the comparison against PhonePe + GPay
  (+0.09, interval touching zero) is suggestive, not proven.
- PhonePe and Google Pay are not an untouched control: Paytm users moved to them after the order.
- Three city subreddits and about 145 threads per period give little power: "no change in
  negativity" means none was detectable, not that there was none.

## 8. Limits

- Model scores so far are agreement with stars, not with people (**⏳** hand labels).
- The language tag is a rule, not a language-ID model; a few English reviews with "ho" or "se"
  twice are tagged Roman Hinglish.
- Sentiment models were trained on Play reviews and applied to Reddit without Reddit training data.
- Reddit covers city subreddits only, not r/india or finance subreddits.
- Monthly brand × aspect cells are mostly small: 64% of cells in `brand_aspect_month` have n < 30
  and are flagged `small_n`; monthly trends are only read for large brands or pooled categories.
- 3-star reviews make a poor "neutral" class.

## 9. What this report does not claim

- That any number describes all customers of a brand: reviewers and Reddit users are self-selected.
- That one brand is better than another.
- Causal effects of the RBI order beyond what Section 7 states.

## Reproduce

```powershell
uv add scikit-learn vaderSentiment joblib fastembed
uv run python scripts/train_baselines.py        # Section 3: VADER, char TF-IDF
uv run python scripts/train_embedding_clf.py    # Section 3: MiniLM, combined (model files in data/cache/minilm)
uv run python scripts/build_aspects.py          # Section 4
uv run python scripts/score_sentiment.py        # scores all 376,685 texts
uv run python scripts/build_tables.py           # brand x source x month x aspect table
uv run python scripts/compare_brands.py         # Section 5
uv run python scripts/event_paytm.py            # Section 7
uv run python scripts/make_report_figures.py    # all figures
```

Outputs: `data/results/` (metrics, `brand_aspect_month.parquet/.csv`, comparison and event tables),
`data/models/`, `docs/figures/`.
