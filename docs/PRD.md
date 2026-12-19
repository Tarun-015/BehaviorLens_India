# BehaviorLens India: product brief

**Goal.** Build a monthly timeline of what Indian consumers say about 25 brands (food delivery,
quick commerce, e-commerce, fintech, edtech, mobility, travel), then use NLP to measure which
aspects (delivery, refunds, payment failures, pricing, app stability) drive complaints and praise,
and how that changes over time.

**Why a timeline.** Big apps get 20k+ reviews a month. Collecting "everything recent" gives a
dataset that is mostly last month. So every brand x source x month keeps exact counts plus a
fixed-size random text sample with a weight (`n_seen / n_kept`).

**Sources (all free).**
- Google Play reviews (`google-play-scraper`): newest-first, page budget per run.
- Reddit via the Arctic Shift API: whole-subreddit scan, brand matching done locally.
- Reddit dump files (optional, offline): same matching and sampling.
- YouTube comments on reviewer videos (YouTube Data API, free quota): optional.

**Not doing.** Paid APIs (X), scraping against site terms, storing usernames (salted hashes only),
claims about *why* people choose a brand (reviewers are self-selected).

**Phases.**
1. Collection (done): ~184k rows, 25 brands, 2020-2026 depending on source.
2. Cleaning + NLP: language/script tagging (Hinglish), brand relevance, aspect sentiment,
   evaluated on a hand-labelled set.
3. Question answering over the computed tables, answers cited to real reviews.

**Known limits.** Play Store pagination cannot jump to a date, so very large apps have a shorter
English timeline. Reddit skews urban and English. Edited Play reviews carry their edit date.
