"""Offline tests for storage, retention and the polling engine (fake fetcher, temp DB).

    .venv\\Scripts\\python -m unittest discover -s core -t . -v     (from the repo root)
"""

import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core import engine, settings as settings_mod, sources, store

NOW = datetime.now(timezone.utc)


def entry(n: int, days_old: float, company: str = "OpenAI") -> sources.Entry:
    return sources.Entry(f"Headline {n}", f"https://example.com/{company}/{n}", None,
                         NOW - timedelta(days=days_old), company)


def make_settings(**overrides) -> settings_mod.Section:
    return settings_mod.Section(settings_mod._merge(settings_mod.DEFAULTS, overrides))


FEED_A = sources.Feed("OpenAI", "https://a.example/feed", "rss", 3, name="Feed A")
FEED_B = sources.Feed("Google", "https://b.example/feed", "rss", 3, name="Feed B")
FEED_NEWS = sources.Feed("Techmeme", "https://n.example/feed", "rss", None, name="News")
CONFIG = sources.Config(companies={}, feeds=[FEED_A, FEED_B, FEED_NEWS], hn={})


class FakeFetcher:
    def __init__(self, data: dict):
        self.data = data  # url -> list[Entry] | Exception | ("sleep", seconds)

    def fetch(self, feed):
        value = self.data.get(feed.url, [])
        if isinstance(value, Exception):
            raise value
        if isinstance(value, tuple):
            time.sleep(value[1])
            return []
        return list(value)


class TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "news.db"

    def tearDown(self):
        self.tmp.cleanup()

    def engine(self, data: dict, **settings) -> engine.Engine:
        eng = engine.Engine(make_settings(**settings), CONFIG, db_path=self.path, use_ntfy=False, use_lcd=False)
        eng.fetcher = FakeFetcher(data)
        return eng

    def poll(self, eng) -> int:
        db = store.connect(self.path)
        try:
            return eng.poll_once(db)
        finally:
            db.close()

    def rows(self, sql: str, *args):
        db = sqlite3.connect(self.path)
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()


class Retention(TempDB):
    def test_old_items_are_never_stored_and_pruned_items_never_return(self):
        data = {FEED_A.url: [entry(1, 1), entry(2, 30), entry(3, 400)]}
        self.poll(self.engine(data))                       # first poll: seeding
        self.assertEqual(self.rows("SELECT COUNT(*) FROM items")[0][0], 2)   # the 400-day-old one was skipped

        # shrink retention so item 2 (30 days) gets pruned, then poll again with the same feed
        eng = self.engine(data, retain_days=10)
        self.assertEqual(self.poll(eng), 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM items")[0][0], 1)
        self.assertEqual(self.poll(eng), 0)                # poll -> prune -> poll again: nothing comes back
        self.assertEqual(self.rows("SELECT COUNT(*) FROM items")[0][0], 1)

    def test_pruned_undated_item_does_not_come_back(self):
        undated = sources.Entry("No date", "https://example.com/nodate", None, None, "OpenAI")
        self.poll(self.engine({FEED_A.url: [undated]}))
        db = store.connect(self.path)
        db.execute("UPDATE items SET published_at='2000-01-01T00:00:00Z'")
        db.commit()
        store.prune(db, 60)
        db.close()
        self.assertEqual(self.poll(self.engine({FEED_A.url: [undated]})), 0)  # tombstone blocks it

    def test_feed_with_only_old_items_still_catches_its_next_release(self):
        self.poll(self.engine({FEED_A.url: [entry(1, 300)]}))   # seeded, but nothing recent to store
        self.assertEqual(self.rows("SELECT COUNT(*) FROM items")[0][0], 0)
        new = self.poll(self.engine({FEED_A.url: [entry(1, 300), entry(2, 0)]}))
        self.assertEqual(new, 1)                                # not swallowed by a second "seed"
        self.assertEqual(self.rows("SELECT notified, seen FROM items")[0], (0, 0))


class Polling(TempDB):
    def test_one_broken_or_hanging_feed_does_not_block_the_others(self):
        self.poll(self.engine({FEED_A.url: [], FEED_B.url: []}))  # seed
        data = {FEED_A.url: RuntimeError("boom"), FEED_B.url: [entry(1, 0, "Google")],
                FEED_NEWS.url: ("sleep", 3)}
        started = time.monotonic()
        new = self.poll(self.engine(data, fetch={"workers": 4, "timeout_seconds": 1, "deadline_seconds": 1}))
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertEqual(new, 1)
        errors = dict(self.rows("SELECT url, last_error FROM feeds WHERE last_error IS NOT NULL"))
        self.assertIn("boom", errors[FEED_A.url])
        self.assertIn("no answer", errors[FEED_NEWS.url])

    def test_notify_none_feeds_are_never_pending(self):
        self.poll(self.engine({FEED_NEWS.url: []}))
        self.poll(self.engine({FEED_NEWS.url: [entry(1, 0, "Techmeme")]}))
        self.assertEqual(self.rows("SELECT notified FROM items")[0][0], 3)


class CatchUp(TempDB):
    def test_startup_catchup_page_then_newest_items(self):
        self.poll(self.engine({FEED_A.url: [entry(0, 2)]}))       # earlier run: seeded
        data = {FEED_A.url: [entry(0, 2), entry(1, 0.3), entry(2, 0.2), entry(3, 0.1)]}
        eng = self.engine(data, catchup={"min_items": 2, "lcd_max_items": 2})
        self.assertEqual(self.poll(eng), 3)                        # "PC was off" -> 3 new
        self.assertEqual(eng.lcd_slot.take(), "3 new while off")
        queued = [r[0] for r in self.rows("SELECT title FROM items WHERE lcd_shown=0 ORDER BY published_at DESC")]
        self.assertEqual(queued, ["Headline 3", "Headline 2"])     # newest 2 only
        self.assertEqual(self.rows("SELECT COUNT(*) FROM items WHERE lcd_shown=2")[0][0], 0)

        # later polls of the same run: new items go straight to the LCD queue, no catch-up page
        data[FEED_A.url].append(entry(4, 0))
        self.assertEqual(self.poll(eng), 1)
        self.assertIsNone(eng.lcd_slot.take())

    def test_no_catchup_page_below_threshold(self):
        self.poll(self.engine({FEED_A.url: []}))
        eng = self.engine({FEED_A.url: [entry(1, 0)]}, catchup={"min_items": 2})
        self.assertEqual(self.poll(eng), 1)
        self.assertIsNone(eng.lcd_slot.take())
        self.assertEqual(self.rows("SELECT lcd_shown FROM items")[0][0], 0)


class LegacyMigration(TempDB):
    def test_pre_phase2_database_is_upgraded(self):
        db = sqlite3.connect(self.path)
        db.execute("""CREATE TABLE items (key TEXT PRIMARY KEY, source TEXT NOT NULL, feed_url TEXT NOT NULL,
                      title TEXT NOT NULL, link TEXT, published TEXT NOT NULL, seen_at TEXT NOT NULL,
                      pushed INTEGER NOT NULL DEFAULT 0, displayed INTEGER NOT NULL DEFAULT 0)""")
        rows = [
            ("OPENAI|https://a.example/post/", "OPENAI", FEED_A.url, "Old-style key", "https://a.example/post/",
             "2026-12-01T10:00:00+00:00", "2026-12-01T10:05:00.123456+00:00", 1, 1),
            (sources.item_id("https://a.example/post"), "OpenAI", FEED_A.url, "Same article, Phase 1 key",
             "https://a.example/post", "2026-12-01T10:00:00+00:00", "2026-12-02T10:00:00+00:00", 1, 1),
            (sources.item_id("https://hf.example/m"), "Qwen", "hf:Qwen", "New model: m", "https://hf.example/m",
             "2026-12-03T00:00:00+00:00", "2026-12-03T00:00:00+00:00", 1, 1),
        ]
        db.executemany("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?)", rows)
        db.commit()
        db.close()

        store.init_db(self.path, CONFIG)
        self.assertEqual(self.rows("PRAGMA user_version")[0][0], store.SCHEMA_VERSION)
        items = self.rows("SELECT id, company, source, feed_url, published_at, seen FROM items ORDER BY feed_url")
        self.assertEqual(len(items), 2)                            # the two keys of one article merged
        self.assertEqual(items[0][0], sources.item_id("https://a.example/post"))
        self.assertEqual(items[0][1:], ("OpenAI", "Feed A", FEED_A.url, "2026-12-01T10:00:00Z", 1))
        self.assertEqual(items[1][3], "https://huggingface.co/Qwen")
        seeded = {r[0] for r in self.rows("SELECT url FROM feeds WHERE seeded_at IS NOT NULL")}
        self.assertEqual(seeded, {FEED_A.url, "https://huggingface.co/Qwen"})


if __name__ == "__main__":
    unittest.main()
