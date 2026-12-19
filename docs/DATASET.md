# Dataset card: BehaviorLens India data-v1

Frozen 19 Dec 2026. Collection code: git tag `data-v1`.

## What it is
Public consumer feedback about 25 consumer brands in India, collected as a monthly timeline.
For every brand x source x stratum x month: exact counts of everything scanned
(`data/aggregates/`) and a uniform random sample of texts (`data/raw/`) with
`sample_weight = n_seen / n_kept`.

| Source | Texts kept | Scanned (counted) | Period |
|---|---|---|---|
| Google Play reviews | 124,746 | 1,925,005 | 2023-01 to 2026-11 (depth varies by brand) |
| Reddit posts naming a brand | 18,579 | 18,647 | 2020-01 to 2026-11 |
| Reddit comments (threads of those posts) | ~120,000 | not counted per brand | same |

Reddit subreddits: r/bangalore and r/mumbai complete (2020-01 to 2026-11), r/delhi to 2025-09,
a few early months of others. Not scanned: r/india, finance and exam subreddits.

## Per brand
Play English = months collected (start month), kept. Target start: 2026-01.

| Category | Brand | Play English | Play Hindi from (kept) | Reddit posts |
|---|---|---|---|---|
| food_delivery | zomato | 7 (2026-05), 2,100 | 2025-06 (1,179) | 2,572 |
| food_delivery | swiggy | 2 (2026-10), 600 | 2025-01 (753) | 2,626 |
| quick_commerce | blinkit | 3 (2026-09), 900 | 2025-01 (1,763) | 974 |
| quick_commerce | zepto | 8 (2026-04), 2,400 | 2023-01 (1,101) | 1,143 |
| quick_commerce | instamart | 8 (2026-04), 2,400 | 2025-01 (281) | 474 |
| quick_commerce | bigbasket | 9 (2026-03), 2,700 | 2025-01 (276) | 142 |
| quick_commerce | jiomart | 14 (2025-10), 4,200 | 2023-01 (548) | 62 |
| ecommerce | amazon_in | 18 (2025-06), 5,400 | 2025-06 (1,753) | 359 |
| ecommerce | flipkart | 2 (2026-10), 600 | 2025-06 (5,400) | 1,205 |
| ecommerce | meesho | 9 (2026-03), 2,700 | 2025-06 (5,400) | 111 |
| ecommerce | myntra | 10 (2026-02), 3,000 | 2025-01 (647) | 340 |
| ecommerce | ajio | 8 (2026-04), 2,400 | 2025-01 (174) | 114 |
| fintech | phonepe | 10 (2026-02), 3,000 | 2025-06 (5,400) | 527 |
| fintech | paytm | 3 (2026-09), 900 | 2025-06 (4,713) | 779 |
| fintech | gpay_in | 0 | 2025-06 (3,520) | 723 |
| fintech | cred | 25 (2024-11), 7,500 | 2023-01 (433) | 22 |
| edtech | pw | 6 (2026-06), 1,800 | 2025-01 (806) | 20 |
| edtech | unacademy | 39 (2023-09), 11,335 | 2023-01 (447) | 71 |
| edtech | byjus | 23 (2025-01), 1,888 | 2025-02 (9) | 73 |
| mobility | rapido | 19 (2025-05), 5,700 | 2025-01 (1,160) | 1,917 |
| mobility | ola | 16 (2025-08), 4,800 | 2025-01 (201) | 335 |
| mobility | uber_in | 11 (2026-01), 3,300 | 2025-01 (1,816) | 3,728 |
| travel | makemytrip | 18 (2025-06), 5,400 | 2023-01 (82) | 174 |
| travel | redbus | 6 (2026-06), 1,800 | 2025-01 (854) | 78 |
| travel | easemytrip | 47 (2023-01), 9,192 | 2023-01 (15) | 10 |

## Known limits (read before analysing)
- **Uneven English depth.** Play paginates newest-first only; big apps need 100-400 pages per
  month. All 24 brands with English data share only 2026-10 to 2026-11. Use per-brand windows
  for trends; compare brands only on shared months. gpay_in has no English Play data.
- **Self-selected reviewers.** Play skews to 1 and 5 stars; Reddit skews urban and English.
  Results describe what reviewers say, not all customers.
- **Sources measure different things.** Never pool Play and Reddit into one score.
- **Reddit is thin for fintech, edtech and travel** (CRED 22, PW 20, EaseMyTrip 10 posts):
  city subreddits rarely discuss them.
- **Play Hindi stream** is small and mislabelled (many English reviews); language is re-detected
  in Phase 2.
- **Edited Play reviews** carry their edit date.
- **Brand matching on Reddit** is keyword-based (phrases, exclusions); plain "Uber" may include
  off-topic posts. Relevance is measured in Phase 2.

## Privacy and terms
No usernames, avatars or raw author ids stored; authors are salted hashes. Reddit data from the
public Arctic Shift archive, research use only. Not redistributed: `data/` is not in git.
