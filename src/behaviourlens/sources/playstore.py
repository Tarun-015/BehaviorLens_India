"""Google Play reviews as a sampled monthly timeline (via unofficial `google-play-scraper`).

Constraints that shape this design:
  * Play paginates newest-first with an opaque cursor; you cannot jump to a date.
  * One IP gets throttled after a few hundred requests, so each run has a page budget.
  * A review's date is when it was posted *or last edited*; edited reviews move forward in time.

So each run scans newest -> older and, per (language, month), keeps exact counts (MonthStats) and
a uniform sample of at most `per_month_sample` reviews (Reservoir). A month is written only when
the scan has passed its first day; the current month is never finalised.

Modes:
  forward  - start at the newest review, stop at the first month already finalised.
             Run monthly to extend the timeline.
  backfill - resume from the saved cursor where the last run's page budget ran out, and keep
             going back towards the start month. Run repeatedly until coverage reaches it.

Start month and page budget come from the brand (`playstore_start_month`, `playstore_max_pages`
in brands.yaml) when set, else from sources.yaml; `--max-pages` on the CLI beats both.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime

from behaviourlens.registry import Brand
from behaviourlens.schema import Mention, Source, hash_author, make_mention_id, to_utc
from behaviourlens.sources.base import IngestResult, SourceAdapter
from behaviourlens.storage.aggregates import MonthRow
from behaviourlens.utils.timeline import (
    MonthStats,
    Reservoir,
    current_month,
    month_of,
    months_between,
)

log = logging.getLogger(__name__)

_PII_FIELDS = ("userName", "userImage")


def review_time(review: dict) -> datetime:
    created = review["at"]
    # The library returns naive *local* time (datetime.fromtimestamp); make it aware first.
    if created.tzinfo is None:
        created = created.astimezone()
    return to_utc(created)


def map_review(
    review: dict, *, brand_id: str, package: str, lang: str, run_id: str,
    ingested_at: datetime, salt: str, sample_weight: float | None = None,
) -> Mention | None:
    text = (review.get("content") or "").strip()
    if not text:
        return None
    native_id = str(review["reviewId"])
    raw = {k: v for k, v in review.items() if k not in _PII_FIELDS}
    return Mention(
        mention_id=make_mention_id(Source.PLAYSTORE, native_id, brand_id),
        source=Source.PLAYSTORE,
        native_id=native_id,
        brand_id=brand_id,
        text=text,
        created_at=review_time(review),
        rating=review.get("score"),
        like_count=int(review.get("thumbsUpCount") or 0),
        author_hash=hash_author(review.get("userName"), salt),
        lang_hint=lang,
        url=f"https://play.google.com/store/apps/details?id={package}&reviewId={native_id}",
        app_version=review.get("reviewCreatedVersion") or review.get("appVersion"),
        developer_reply=review.get("replyContent"),
        query=f"playstore:{package}:{lang}",
        sample_weight=sample_weight,
        ingest_run_id=run_id,
        ingested_at=ingested_at,
        raw_json=json.dumps(raw, default=str, ensure_ascii=False),
    )


class PlayStoreAdapter(SourceAdapter):
    source = Source.PLAYSTORE

    def is_configured(self) -> tuple[bool, str]:
        try:
            import google_play_scraper  # noqa: F401
        except ImportError:
            return False, "google-play-scraper is not installed"
        return True, "no credentials needed"

    def ingest(self, brand: Brand, limit: int | None = None, *, mode: str = "forward",
               max_pages: int | None = None) -> IngestResult:
        if mode not in ("forward", "backfill"):
            raise ValueError("mode must be 'forward' or 'backfill'")
        result = IngestResult(source=self.source.value, brand_id=brand.brand_id)
        if not brand.playstore_package:
            result.notes.append("no Play Store package in registry")
            return result
        if not brand.playstore_verified:
            log.warning("%s: package %s not verified; run `bl verify-playstore`",
                        brand.brand_id, brand.playstore_package)
        pages = int(max_pages or brand.playstore_max_pages or self.config.get("max_pages", 150))
        for lang in self.config.get("langs", ["en"]):
            self._scan_lang(brand, lang, mode, pages, result)
            if result.halt:  # Ctrl+C: what was finished is saved; skip remaining languages
                break
        self._commit_cursors(brand.brand_id)
        return result

    # ---------------------------------------------------------------------------------
    def _token(self, token: str | None, lang: str, page_size: int):
        from google_play_scraper import Sort
        from google_play_scraper.features.reviews import _ContinuationToken

        country = self.config.get("country", "in")
        return _ContinuationToken(token, lang, country, Sort.NEWEST.value, page_size, None, None)

    def _scan_lang(self, brand: Brand, lang: str, mode: str, max_pages: int,
                   result: IngestResult) -> None:
        from google_play_scraper import Sort, reviews
        from google_play_scraper.exceptions import ReviewPageError

        pkg = brand.playstore_package
        country = self.config.get("country", "in")
        page_size = int(self.config.get("page_size", 200))
        pause = float(self.config.get("sleep_seconds", 2.0))
        k = int(self.config.get("per_month_sample", 300))
        start = brand.playstore_start_month or str(self.config.get("start_month", "2023-01"))
        seed = str(self.config.get("seed", "behaviourlens"))
        now_m = current_month()
        done = self.done_months(brand.brand_id, lang)
        resume_key = f"backfill_cursor:{lang}"

        token_obj = None
        if mode == "backfill":
            saved = self.state.get_cursor(self.source.value, brand.brand_id, resume_key)
            if saved:
                token_obj = self._token(json.loads(saved)["token"], lang, page_size)
                log.info("%s/%s: resuming backfill from saved cursor", brand.brand_id, lang)

        stats: dict[str, MonthStats] = {}
        samples: dict[str, Reservoir] = {}
        first_token: dict[str, str | None] = {}
        oldest = newest = None
        pages = 0
        progress_every = int(self.config.get("progress_every_pages", 10))
        # why the scan finished: start | done | exhausted | budget | interrupted | stopped
        ended = None

        try:
            while True:
                if pages >= max_pages:
                    ended = "budget"
                    break
                request_token = token_obj.token if token_obj else None
                try:
                    page, token_obj = reviews(pkg, lang=lang, country=country, sort=Sort.NEWEST,
                                              count=page_size, continuation_token=token_obj)
                except ReviewPageError as e:
                    page, token_obj, ended = e.reviews, e.continuation_token, "interrupted"
                except Exception as e:  # network block, parse change, stale cursor
                    if pages == 0 and request_token:
                        log.warning("%s/%s: saved cursor failed (%s); clearing it", brand.brand_id,
                                    lang, e)
                        self.stage_cursor(brand.brand_id, resume_key, "")
                    result.notes.append(f"{lang}: stopped on error after {pages} pages: {e}")
                    ended = "interrupted"
                    break
                pages += 1
                if progress_every and pages % progress_every == 0:
                    log.info("%s/%s: %d pages, %s reviews scanned, reached %s", brand.brand_id,
                             lang, pages, f"{sum(st.n_seen for st in stats.values()):,}",
                             oldest or "-")
                if not page:
                    ended = ended or "exhausted"
                    break

                for r in page:
                    at = review_time(r)
                    m = month_of(at)
                    if m < start:
                        ended = "start"
                        break
                    if m > now_m:
                        continue
                    if m in done:
                        if mode == "forward":
                            ended = "done"
                            break
                        continue
                    if m not in stats:
                        stats[m] = MonthStats()
                        samples[m] = Reservoir(k, seed, brand.brand_id, lang, m)
                        first_token[m] = request_token
                    text = (r.get("content") or "").strip()
                    stats[m].observe(text=text, rating=r.get("score"),
                                     has_reply=bool(r.get("replyContent")))
                    if text:
                        samples[m].offer(r)
                    oldest = m if oldest is None or m < oldest else oldest
                    newest = m if newest is None or m > newest else newest

                if ended:
                    break
                if token_obj is None or token_obj.token is None:
                    ended = "exhausted"
                    break
                time.sleep(pause)

        except KeyboardInterrupt:
            # Finish like a budget stop: save complete months + resume cursor, then halt.
            ended = "stopped"
            result.halt = True
            log.warning("%s/%s: stopped by user after %d pages; saving finished months",
                        brand.brand_id, lang, pages)

        oldest_complete = ended in ("start", "done", "exhausted")
        complete: list[str] = []
        if oldest and newest:
            lower = oldest
            for m in months_between(lower, newest):
                if m == now_m or m in done:
                    continue
                if m == oldest and not oldest_complete:
                    continue
                complete.append(m)  # months with no reviews get zero-count rows

        rows: list[tuple[MonthRow, list[Mention]]] = []
        for m in complete:
            st = stats.get(m, MonthStats())
            res = samples.get(m)
            kept = res.items if res else []
            weight = res.weight if res else None
            mentions = [mm for r in kept if (mm := map_review(
                r, brand_id=brand.brand_id, package=pkg, lang=lang, run_id=self.run_id,
                ingested_at=self.ingested_at, salt=self.salt, sample_weight=weight))]
            rows.append((MonthRow(stratum=lang, month=m, stats=st, n_kept=len(mentions)),
                         mentions))
        self.write_months(brand, lang, rows, result)

        if oldest_complete and ended != "done":
            self.stage_cursor(brand.brand_id, resume_key, "")  # reached the start: nothing left
        elif not oldest_complete and oldest and first_token.get(oldest):
            self.stage_cursor(brand.brand_id, resume_key,
                              json.dumps({"token": first_token[oldest], "month": oldest}))

        msg = (f"{lang}: {pages} pages, ended={ended}, finalised {len(complete)} month(s)"
               + (f", oldest partial month {oldest} discarded" if oldest and not oldest_complete
                  else ""))
        result.notes.append(msg)
        if ended in ("budget", "interrupted", "stopped"):
            result.stopped_reason = (result.stopped_reason or "") + f"[{lang}] {ended} "
        log.info("%s %s", brand.brand_id, msg)
