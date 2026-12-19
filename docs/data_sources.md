# Data sources: how to collect

## Google Play (no setup)
```powershell
bl verify-playstore                                 # check package ids
bl playstore -c quick_commerce                      # newest months
bl playstore -b blinkit --mode backfill             # continue further back from the saved point
bl coverage --brand blinkit
```
One page = 200 reviews. The page budget is 150 per run, or `playstore_max_pages` per brand in
`config/brands.yaml`. Each brand stops at its `playstore_start_month`. Ctrl+C keeps finished months.

## Reddit via Arctic Shift (no setup)
```powershell
bl reddit-scan                                      # all subreddits in config/sources.yaml
bl reddit-scan -s bangalore -s mumbai               # just these
```
Reads every post month by month and matches all brands locally (keyword search is refused on
busy subreddits). Busy-server errors (HTTP 422 "Timeout") are retried; each finished month is
saved, so a stopped run resumes where it left off. Expect hours per large subreddit.

## Reddit dump files (optional)
Per-subreddit `.zst` dumps (Pushshift + Arctic Shift archives) are shared on Academic Torrents.
Download only the subreddits you need into `dumps\`, then:
```powershell
bl reddit-dump dumps\india_submissions.zst dumps\india_comments.zst
```
Research use only. No usernames are stored.

## YouTube (optional, free API key)
Google Cloud Console -> enable "YouTube Data API v3" -> create an API key -> add
`YOUTUBE_API_KEY=...` to `.env`. Then `bl youtube -c quick_commerce`. About 770 quota units per
brand; the free 10,000/day covers ~12 brands a day and the run resumes the next day.

## Not used
X / Twitter API (paid), the official Reddit API (new access closed Oct 2026), scraping
reddit.com or x.com pages (against their terms).
