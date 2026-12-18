# Getting the data

## 1. Google Play (no setup)

```powershell
bl verify-playstore                                  # check package ids first
bl playstore -b zepto --max-pages 20                 # small trial: does your IP get blocked?
bl coverage --brand zepto                            # see which months were finalised
bl playstore -c quick_commerce                       # forward: newest months
bl playstore -c quick_commerce --mode backfill       # go further back; repeat until start_month
```

How far back you get depends on the app's volume and how many requests Google allows your IP.
A page = 200 reviews; 150 pages ≈ 30,000 reviews per language per run. For a brand with ~5k
reviews/week that's about 6 weeks per run. Run backfill on several days rather than raising
`max_pages` a lot in one go.

## 2. YouTube (free API key)

1. Google Cloud Console → create a project → "APIs & Services" → enable **YouTube Data API v3**.
2. Credentials → Create credentials → API key. Restrict it to the YouTube Data API.
3. Put it in `.env` as `YOUTUBE_API_KEY=...`.

Quota math with defaults (1 query per brand, yearly windows 2020–2026 = 7 windows, 5 videos per
window, ≤ 200 comments per video = 2 pages): per brand ≈ 7 × 100 + 35 × 2 = **770 units**.
25 brands ≈ 19,000 units → about **2 days** of the free 10,000-unit quota. Runs stop cleanly when
the quota is spent and continue the next day.

```powershell
bl youtube -c quick_commerce
bl quota
```

## 3. Reddit via the Arctic Shift API (no setup)

```powershell
bl reddit-archive -b zepto -n 2000      # trial
bl reddit-archive -c quick_commerce
```

Searches each category subreddit × first 3 brand keywords × month from `start_month`. Very active
subreddits (likely r/india) may refuse keyword search; the run skips them with a note. Use dumps
for those.

The service is one person's project, free and without guarantees. Keep the default pace.

## 4. Reddit dump files (large, offline, complete)

Per-subreddit dumps (one `<subreddit>_submissions.zst` and one `<subreddit>_comments.zst` each)
are published on **Academic Torrents** (packaged by u/Watchful1 from the Pushshift and Arctic Shift
archives). Arctic Shift's site also has a download tool for single smaller subreddits.

1. Download only the subreddits you need with a torrent client that lets you pick files
   (e.g. qBittorrent → uncheck everything → tick the files you want).
2. Put them in `D:\Behaviour_lens\dumps\` (git-ignored).
3. Import:

```powershell
bl reddit-dump dumps\bangalore_submissions.zst dumps\bangalore_comments.zst
bl reddit-dump dumps\personalfinanceindia_comments.zst -c fintech
```

Files are streamed line by line; a multi-GB file takes a while but uses little memory.
Re-importing a file is safe: finished months are skipped.

**Use responsibly:** research use only; the dumps contain content people may later have deleted.
We store no usernames (only salted hashes) and should honour removal requests.

## 5. What was dropped and why

| Source | Why not |
|---|---|
| X / Twitter API | Pay-per-use, and recent search covers only the last ~7 days |
| Official Reddit API | New access requests closed 31 Oct 2026 |
| Scraping reddit.com / x.com pages | Against their terms |
