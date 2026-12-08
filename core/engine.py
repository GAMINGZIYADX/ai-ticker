"""The ticker engine: one polling loop (feeds fetched in parallel) plus the
optional LCD worker. Used by the CLI (core/ticker.py) and the desktop app."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from . import instance, lcd, live, notify, settings as settings_mod, sources, store

log = logging.getLogger("ticker.engine")

LEGACY_DB = settings_mod.REPO_ROOT / "core" / "news.db"   # where Phases 0-1 kept the database


class AlreadyRunning(RuntimeError):
    pass


class Engine:
    def __init__(self, settings, config: sources.Config, *, db_path: Path | None = None,
                 use_ntfy: bool | None = None, use_lcd: bool | None = None):
        self.s = settings
        self.config = config
        self.db_path = Path(db_path) if db_path else settings_mod.db_path(settings)
        self.use_ntfy = settings.ntfy.enabled if use_ntfy is None else use_ntfy
        if self.use_ntfy and not settings.ntfy.topic:
            log.warning("ntfy is on but ntfy.topic is empty in config.json: no phone pushes")
            self.use_ntfy = False
        self.use_lcd = settings.lcd.enabled if use_lcd is None else use_lcd
        self.fetcher = sources.Fetcher(config)
        self.stop_event = threading.Event()
        self.lcd_slot = lcd.MessageSlot()
        self.live = live.LiveData(settings, self.stop_event)   # LCD Studio tokens; sources start on first use
        self._threads: list[threading.Thread] = []
        self.lcd_worker: lcd.LcdWorker | None = None
        self._first_poll = True
        self._lock = instance.InstanceLock(settings_mod.APP_DIR / "ticker.lock")
        self.poll_requested = threading.Event()
        store.init_db(self.db_path, config, legacy_path=LEGACY_DB if db_path is None else None)

    def is_muted(self, company: str) -> bool:
        return company in (self.s.get("muted_companies") or [])

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if not self._lock.acquire():
            raise AlreadyRunning("AI Ticker is already running (close the other window or terminal first)")
        self._threads = [threading.Thread(target=self._poll_loop, name="poller", daemon=True)]
        if self.use_lcd:
            self.lcd_worker = lcd.LcdWorker(self.s.lcd, self.db_path, self.stop_event, self.lcd_slot, self.is_muted)
            self._threads.append(threading.Thread(target=self.lcd_worker.run, name="lcd", daemon=True))
        for t in self._threads:
            t.start()
        log.info("started: %d sources, every %s min, database %s, ntfy %s, LCD %s",
                 len(self.config.feeds), self.s.poll_minutes, self.db_path,
                 "on" if self.use_ntfy else "off", "on" if self.use_lcd else "off")

    def stop(self, timeout: float = 5) -> None:
        self.stop_event.set()
        self.poll_requested.set()
        for t in self._threads:
            t.join(timeout)
        self._lock.release()

    def studio_worker(self) -> lcd.LcdWorker:
        """The LCD worker for the LCD Studio. When the LCD is off in the settings, one is
        started now that drives the LCD for the studio only (no headlines)."""
        if self.lcd_worker is None:
            self.lcd_worker = lcd.LcdWorker(self.s.lcd, self.db_path, self.stop_event, self.lcd_slot,
                                            self.is_muted, news=False)
            thread = threading.Thread(target=self.lcd_worker.run, name="lcd", daemon=True)
            self._threads.append(thread)
            thread.start()
        return self.lcd_worker

    def request_poll(self) -> None:
        """Poll now instead of waiting for the next interval."""
        self.poll_requested.set()

    def _poll_loop(self) -> None:
        db = store.connect(self.db_path)
        try:
            while not self.stop_event.is_set():
                try:
                    self.poll_once(db)
                except Exception:
                    log.exception("poll cycle failed")
                self.poll_requested.wait(float(self.s.poll_minutes) * 60)
                self.poll_requested.clear()
        finally:
            db.close()

    # ---------------------------------------------------------------- poll
    def _fetch_all(self) -> dict[sources.Feed, tuple[list[sources.Entry] | None, str | None]]:
        """Fetch every feed in parallel. One slow or broken feed never holds up or breaks the others."""
        results: dict = {}
        pool = ThreadPoolExecutor(max_workers=int(self.s.fetch.workers), thread_name_prefix="fetch")
        futures = {pool.submit(self.fetcher.fetch, feed): feed for feed in self.config.feeds}
        done, not_done = wait(futures, timeout=float(self.s.fetch.deadline_seconds))
        for fut in done:
            feed = futures[fut]
            try:
                results[feed] = (fut.result(), None)
            except Exception as e:
                results[feed] = (None, f"{type(e).__name__}: {e}")
        for fut in not_done:
            results[futures[fut]] = (None, f"no answer within {self.s.fetch.deadline_seconds} s")
        pool.shutdown(wait=False, cancel_futures=True)  # stragglers finish in the background
        return results

    def poll_once(self, db) -> int:
        first, self._first_poll = self._first_poll, False
        cutoff = store.days_ago_iso(float(self.s.retain_days))
        started = time.monotonic()
        results = self._fetch_all()

        new_total = failed = 0
        for feed in self.config.feeds:  # all DB writes happen here, on this one thread
            entries, error = results[feed]
            if error:
                log.warning("%s: %s failed: %s", feed.company, feed.url, error)
                store.record_feed(db, feed, error)
                failed += 1
                continue
            seeding = not store.is_seeded(db, feed.url)
            new = store.insert_entries(db, feed, entries, seeding=seeding, cutoff=cutoff, hold_lcd=first)
            store.record_feed(db, feed, None, len(entries), seeded=seeding)
            db.commit()
            if seeding:
                log.info("%s: first fetch of %s, stored without notifying", feed.company, feed.url)
            elif new:
                log.info("%s: %d new", feed.company, new)
            new_total += new

        pruned = store.prune(db, float(self.s.retain_days))
        if pruned:
            log.info("pruned %d items older than %s days", pruned, self.s.retain_days)
        log.info("poll done: %d sources, %d new, %d failed (%.1f s)",
                 len(self.config.feeds), new_total, failed, time.monotonic() - started)

        catchup = first and new_total >= int(self.s.catchup.min_items)
        if first:
            # Items found by the first poll were held back from the LCD until now, so the
            # catch-up page is queued before any of them can be shown.
            if catchup:
                self.lcd_slot.put(self.s.catchup.lcd_text.format(n=new_total))
                queued = store.release_held(db, keep_newest=int(self.s.catchup.lcd_max_items))
                log.info("startup catch-up: %d new while off (LCD will cycle the newest %d)", new_total, queued)
            else:
                store.release_held(db)

        if self.use_ntfy:
            self._notify(db, summary=catchup and self.s.catchup.ntfy_summary, new_total=new_total)
        return new_total

    # -------------------------------------------------------------- notify
    def _notify(self, db, *, summary: bool, new_total: int) -> None:
        ntfy = self.s.ntfy
        pending = store.pending_notifications(db)
        if not pending:
            return
        silent = [r["id"] for r in pending if self.config.level_for(r["feed_url"]) is None]
        if silent:  # feed was switched to notify "none" after these arrived
            store.set_notified(db, silent, 3)
        # muted, plain HN stories, non-AI newsroom posts: stored and shown, never pushed
        muted = [r["id"] for r in pending if r["id"] not in silent and (
            self.is_muted(r["company"]) or not self.config.should_notify(r["company"], r["title"], r["feed_url"]))]
        if muted:
            store.set_notified(db, muted, 2)
        skip = set(silent) | set(muted)
        pending = [r for r in pending if r["id"] not in skip]
        if not pending:
            return

        if summary:
            companies = sorted({r["company"] for r in pending})
            text = f"{', '.join(companies[:5])}{'...' if len(companies) > 5 else ''}"
            if notify.push(ntfy, f"{len(pending)} new while off", text, priority=3, tags=("stack",)):
                store.set_notified(db, [r["id"] for r in pending], 2)
            return

        limit = int(ntfy.max_per_poll)
        for r in pending[:limit]:
            level = self.config.level_for(r["feed_url"])
            if notify.push(ntfy, r["company"], r["title"], r["url"] or None, priority=level):
                store.set_notified(db, [r["id"]], 1)
                log.info("notified %s: %s", r["company"], r["title"])
            self.stop_event.wait(1)  # stay well inside ntfy.sh rate limits
        overflow = pending[limit:]
        if overflow and notify.push(ntfy, "AI NEWS", f"+{len(overflow)} more headlines on the ticker",
                                    priority=2, tags=("stack",)):
            store.set_notified(db, [r["id"] for r in overflow], 2)
