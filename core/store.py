"""SQLite storage (WAL mode). One connection per thread; only the poll thread
inserts/prunes, the LCD thread only flips lcd_shown, the widget only flips seen.

Schema v2 (PRAGMA user_version = 2):
  items   one row per headline; id = sources.item_id() (SHA-1 of the canonical URL)
  feeds   per-feed state: when it was first seeded, last success/failure (feed health)
  pruned  ids deleted by retention, so a feed that still lists them can't re-add them
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import sources

log = logging.getLogger("ticker.store")

SCHEMA_VERSION = 2

# notified: 0 pending, 1 notified (or seeded), 2 skipped (folded into a summary), 3 never (feed notify = none)
# lcd_shown: 0 waiting to be shown as new, 1 shown (or seeded), 2 held until the startup catch-up page is queued
SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id           TEXT PRIMARY KEY,
    company      TEXT NOT NULL,
    title        TEXT NOT NULL,
    url          TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL,
    feed_url     TEXT NOT NULL,
    published_at TEXT NOT NULL,
    fetched_at   TEXT NOT NULL,
    seen         INTEGER NOT NULL DEFAULT 0,
    notified     INTEGER NOT NULL DEFAULT 0,
    lcd_shown    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at);
CREATE INDEX IF NOT EXISTS idx_items_feed ON items(feed_url);
CREATE TABLE IF NOT EXISTS feeds (
    url             TEXT PRIMARY KEY,
    company         TEXT NOT NULL,
    seeded_at       TEXT,
    last_success_at TEXT,
    last_failure_at TEXT,
    last_error      TEXT,
    last_count      INTEGER
);
CREATE TABLE IF NOT EXISTS pruned (
    id        TEXT PRIMARY KEY,
    pruned_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return sources.iso_utc(datetime.now(timezone.utc))


def days_ago_iso(days: float) -> str:
    return sources.iso_utc(datetime.now(timezone.utc) - timedelta(days=days))


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=30000")
    return db


# ------------------------------------------------------------------- setup
def init_db(path: Path, config: sources.Config, legacy_path: Path | None = None) -> None:
    """Create or upgrade the database. If it doesn't exist yet but a pre-Phase-2
    database does (core/news.db), copy that one in first (the old file is kept)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() and legacy_path and legacy_path.exists():
        src, dst = sqlite3.connect(legacy_path), sqlite3.connect(path)
        src.backup(dst)
        src.close()
        dst.close()
        log.info("copied existing database %s -> %s (the old file was left in place)", legacy_path, path)

    db = connect(path)
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        has_items = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'").fetchone()
        if version < SCHEMA_VERSION and has_items and _columns(db, "items") >= {"key", "pushed", "displayed"}:
            _migrate_legacy(db, config)
        db.executescript(SCHEMA)
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        db.commit()
        apply_news_filter(db, config)
    finally:
        db.close()


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


def _migrate_legacy(db: sqlite3.Connection, config: sources.Config) -> None:
    """items(key, source, feed_url, title, link, published, seen_at, pushed, displayed) -> schema v2.
    Handles both the original 'LABEL|link' keys and the Phase 1 SHA-1 keys."""
    company_by_url = {f.url: f.company for f in config.feeds}
    name_by_url = {f.url: f.name for f in config.feeds}
    rows = db.execute("SELECT * FROM items ORDER BY seen_at").fetchall()
    now = now_iso()

    def to_iso(text: str) -> str:
        try:
            return sources.iso_utc(sources.parse_iso(text))
        except (ValueError, TypeError):
            return now

    def source_name(feed_url: str) -> str:
        if feed_url in name_by_url:
            return name_by_url[feed_url]
        if "hnrss.org" in feed_url or "algolia" in feed_url:
            return "Hacker News"
        return urlsplit(feed_url).netloc.removeprefix("www.") or feed_url

    db.execute("BEGIN")
    try:
        db.execute("ALTER TABLE items RENAME TO items_legacy")
        db.execute("DROP INDEX IF EXISTS idx_items_feed")
        db.execute("DROP INDEX IF EXISTS idx_items_pub")
        for stmt in SCHEMA.split(";"):  # not executescript(): that would commit mid-transaction
            if stmt.strip():
                db.execute(stmt)
        kept = 0
        feeds_seen: dict[str, str] = {}
        for r in rows:
            key = r["key"]
            item_id = sources.item_id(r["link"], key.split("|", 1)[1], r["title"]) if "|" in key else key
            feed_url = r["feed_url"]
            if feed_url.startswith("hf:"):
                feed_url = "https://huggingface.co/" + feed_url[3:]
            company = company_by_url.get(feed_url, r["source"])
            cur = db.execute(
                "INSERT OR IGNORE INTO items(id, company, title, url, source, feed_url, published_at, fetched_at,"
                " seen, notified, lcd_shown) VALUES (?,?,?,?,?,?,?,?,1,?,?)",
                (item_id, company, r["title"], r["link"] or "", source_name(feed_url), feed_url,
                 to_iso(r["published"]), to_iso(r["seen_at"]), r["pushed"], r["displayed"]),
            )
            kept += cur.rowcount
            feeds_seen.setdefault(feed_url, company)
        # every feed that already had rows counts as seeded: it must never be re-seeded
        db.executemany(
            "INSERT OR IGNORE INTO feeds(url, company, seeded_at) VALUES (?,?,?)",
            [(url, company, now) for url, company in feeds_seen.items()],
        )
        db.execute("DROP TABLE items_legacy")
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        db.commit()
    except Exception:
        db.rollback()
        raise
    log.info("migrated %d items to schema v2 (%d duplicates merged, %d feeds marked seeded)",
             kept, len(rows) - kept, len(feeds_seen))


# ------------------------------------------------------------------- feeds
def is_seeded(db: sqlite3.Connection, url: str) -> bool:
    row = db.execute("SELECT seeded_at FROM feeds WHERE url=?", (url,)).fetchone()
    return bool(row and row["seeded_at"])


def record_feed(db: sqlite3.Connection, feed: sources.Feed, error: str | None, count: int = 0,
                seeded: bool = False) -> None:
    now = now_iso()
    db.execute("INSERT OR IGNORE INTO feeds(url, company) VALUES (?,?)", (feed.url, feed.company))
    if error:
        db.execute("UPDATE feeds SET last_failure_at=?, last_error=? WHERE url=?", (now, error[:300], feed.url))
    else:
        db.execute("UPDATE feeds SET last_success_at=?, last_count=? WHERE url=?", (now, count, feed.url))
    if seeded:
        db.execute("UPDATE feeds SET seeded_at=? WHERE url=? AND seeded_at IS NULL", (now, feed.url))


# ------------------------------------------------------------------- items
def insert_entries(db: sqlite3.Connection, feed: sources.Feed, entries: list[sources.Entry], *,
                   seeding: bool, cutoff: str, hold_lcd: bool = False) -> int:
    """Store entries; returns how many were new (always 0 when seeding).
    Entries older than `cutoff` (retention) or pruned before are never stored."""
    now = now_iso()
    if seeding:
        notified, lcd, seen = 1, 1, 1
    else:
        notified, lcd, seen = (3 if feed.notify is None else 0), (2 if hold_lcd else 0), 0
    new = 0
    for e in entries:
        published = sources.iso_utc(e.published) if e.published else now
        if published < cutoff:
            continue
        item_id = e.id
        if db.execute("SELECT 1 FROM pruned WHERE id=?", (item_id,)).fetchone():
            continue
        cur = db.execute(
            "INSERT OR IGNORE INTO items(id, company, title, url, source, feed_url, published_at, fetched_at,"
            " seen, notified, lcd_shown) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (item_id, e.company, e.title, e.link or "", feed.name, feed.url, published, now, seen, notified, lcd),
        )
        new += cur.rowcount
    return 0 if seeding else new


def prune(db: sqlite3.Connection, retain_days: float) -> int:
    cutoff, now = days_ago_iso(retain_days), now_iso()
    db.execute("INSERT OR IGNORE INTO pruned(id, pruned_at) SELECT id, ? FROM items WHERE published_at < ?",
               (now, cutoff))
    n = db.execute("DELETE FROM items WHERE published_at < ?", (cutoff,)).rowcount
    db.execute("DELETE FROM pruned WHERE pruned_at < ?", (days_ago_iso(365),))
    db.commit()
    return n


def apply_news_filter(db: sqlite3.Connection, config: sources.Config) -> int:
    """Drop stored items of keyword-filtered feeds whose titles don't match news_filter.keywords
    (so editing the keyword list also cleans items saved earlier)."""
    removed = 0
    for feed in config.feeds:
        if feed.news_filter:
            rows = db.execute("SELECT id, title FROM items WHERE feed_url=?", (feed.url,)).fetchall()
            drop = [(r["id"],) for r in rows if not sources.matches_any(r["title"], config.news_patterns)]
            db.executemany("DELETE FROM items WHERE id=?", drop)
            removed += len(drop)
    db.commit()
    if removed:
        log.info("removed %d stored news-site items that don't match the keyword list", removed)
    return removed


# ----------------------------------------------------------- notifications
def pending_notifications(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT id, company, title, url, feed_url FROM items WHERE notified=0 ORDER BY published_at"
    ).fetchall()


def set_notified(db: sqlite3.Connection, ids: list[str], value: int) -> None:
    db.executemany("UPDATE items SET notified=? WHERE id=?", [(value, i) for i in ids])
    db.commit()


# --------------------------------------------------------------------- LCD
def release_held(db: sqlite3.Connection, keep_newest: int | None = None) -> int:
    """Make items held during the startup poll visible to the LCD. With keep_newest,
    only that many of the newest are queued; older ones count as shown."""
    held = db.execute("SELECT id FROM items WHERE lcd_shown=2 ORDER BY published_at DESC").fetchall()
    ids = [r["id"] for r in held]
    queue, skip = (ids, []) if keep_newest is None else (ids[:keep_newest], ids[keep_newest:])
    db.executemany("UPDATE items SET lcd_shown=0 WHERE id=?", [(i,) for i in queue])
    db.executemany("UPDATE items SET lcd_shown=1 WHERE id=?", [(i,) for i in skip])
    db.commit()
    return len(queue)


def next_lcd_item(db: sqlite3.Connection) -> sqlite3.Row | None:
    return db.execute(
        "SELECT id, company, title FROM items WHERE lcd_shown=0 ORDER BY published_at DESC LIMIT 1"
    ).fetchone()


def mark_lcd_shown(db: sqlite3.Connection, item_id: str) -> None:
    db.execute("UPDATE items SET lcd_shown=1 WHERE id=?", (item_id,))
    db.commit()


def _not_muted(muted) -> tuple[str, list]:
    muted = list(muted or [])
    if not muted:
        return "", []
    return f" AND company NOT IN ({','.join('?' * len(muted))})", muted


def latest(db: sqlite3.Connection, limit: int, muted=()) -> list[sqlite3.Row]:
    """Newest headlines for the widget / history (muted companies left out)."""
    where, args = _not_muted(muted)
    return db.execute(
        "SELECT id, company, title, url, source, published_at, fetched_at, seen FROM items"
        f" WHERE 1=1{where} ORDER BY published_at DESC LIMIT ?",
        (*args, limit),
    ).fetchall()


def unread_count(db: sqlite3.Connection, muted=()) -> int:
    where, args = _not_muted(muted)
    return db.execute(f"SELECT COUNT(*) FROM items WHERE seen=0{where}", args).fetchone()[0]


def mark_seen(db: sqlite3.Connection, item_id: str) -> None:
    db.execute("UPDATE items SET seen=1 WHERE id=?", (item_id,))
    db.commit()


def mark_all_seen(db: sqlite3.Connection) -> None:
    db.execute("UPDATE items SET seen=1 WHERE seen=0")
    db.commit()


def companies_present(db: sqlite3.Connection) -> list[str]:
    return [r[0] for r in db.execute("SELECT company FROM items GROUP BY company ORDER BY COUNT(*) DESC")]


def recent(db: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT id, company, title, url, source, published_at, seen FROM items ORDER BY published_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
