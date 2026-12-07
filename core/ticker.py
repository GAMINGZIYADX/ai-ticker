r"""AI news ticker: polls AI company/lab blogs, new Hugging Face model releases,
Hacker News and tech news sites, dedupes into SQLite, shows new headlines on an
Arduino 16x2 LCD and pushes them to ntfy.sh.

Usage (from the repo root):
    .venv\Scripts\python core\ticker.py              run forever
    .venv\Scripts\python core\ticker.py --test       send one sample line to the LCD + one ntfy push, then exit
    .venv\Scripts\python core\ticker.py --no-serial  run without the Arduino (ntfy only)
    .venv\Scripts\python core\ticker.py --once       poll feeds once (seed/push), then exit

The Arduino side is firmware/news_ticker/news_ticker.ino. The database is core/news.db.
Feeds, companies and keyword rules come from feeds.json at the repo root (see core/sources.py).
"""

import argparse
import logging
import re
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import requests
import serial
import serial.tools.list_ports

import sources

# ----------------------------------------------------------------- config
NORMAL = sources.NOTIFY_LEVELS["normal"]  # default ntfy priority

NTFY_URL = "https://ntfy.sh/"
NTFY_TOPIC = "ai-news-xxxxxxxx"
MAX_PUSH_PER_POLL = 8      # beyond this, one summary notification instead
POLL_SECONDS = 600         # 10 minutes
SERIAL_PORT = None         # None = auto-detect CH340 / Arduino; or e.g. "COM3"
BAUD = 9600
ROTATE_RECENT = 15         # when nothing is new, the LCD cycles the latest N headlines
MAX_LCD_CHARS = 150        # must match MAX_MSG in the sketch

DB_PATH = Path(__file__).with_name("news.db")   # overridable with --db
HTTP_HEADERS = sources.HTTP_HEADERS

log = logging.getLogger("ticker")


# ---------------------------------------------------------------- helpers
_CHAR_MAP = {
    "‘": "'", "’": "'", "‚": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "–": "-", "—": "-", "−": "-", "…": "...",
    " ": " ", "«": '"', "»": '"', "•": "*",
    "æ": "ae", "ß": "ss", "ø": "o", "œ": "oe",
}


def to_lcd_ascii(text: str) -> str:
    """Make text safe for the HD44780 ROM: printable ASCII 0x20-0x7E only."""
    text = "".join(_CHAR_MAP.get(c, c) for c in text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if 0x20 <= ord(c) <= 0x7E or c.isspace())
    return re.sub(r"\s+", " ", text).strip()


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------- database
ITEMS_DDL = """CREATE TABLE IF NOT EXISTS {table} (
    key TEXT PRIMARY KEY,                  -- sources.item_id(): SHA-1 of the canonical URL
    source TEXT NOT NULL,                  -- company name from feeds.json (or "HN")
    feed_url TEXT NOT NULL,
    title TEXT NOT NULL,
    link TEXT,
    published TEXT NOT NULL,
    seen_at TEXT NOT NULL,
    pushed INTEGER NOT NULL DEFAULT 0,     -- 0 pending, 1 pushed/seeded, 2 skipped, 3 never notify
    displayed INTEGER NOT NULL DEFAULT 0   -- 0 pending, 1 shown (or seeded)
)"""


def open_db() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute(ITEMS_DDL.format(table="items"))
    db.execute("CREATE INDEX IF NOT EXISTS idx_items_feed ON items(feed_url)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_items_pub ON items(published)")
    db.commit()
    return db


def migrate_db(db: sqlite3.Connection, config: sources.Config) -> None:
    """One-time upgrade of a database written before feeds.json existed:
    'LABEL|link' keys -> SHA-1 keys, 'hf:<org>' feed URLs -> https://huggingface.co/<org>,
    upper-case labels -> company names. Rows that now share a key collapse into the oldest."""
    if not db.execute("SELECT 1 FROM items WHERE key LIKE '%|%' LIMIT 1").fetchone():
        return
    company_by_url = {f.url: f.company for f in config.feeds}
    rows = db.execute("SELECT * FROM items ORDER BY seen_at").fetchall()
    kept = 0
    db.execute("BEGIN")
    try:
        db.execute("DROP TABLE IF EXISTS items_new")
        db.execute(ITEMS_DDL.format(table="items_new"))
        for r in rows:
            guid = r["key"].split("|", 1)[1] if "|" in r["key"] else r["key"]
            feed_url = r["feed_url"]
            if feed_url.startswith("hf:"):
                feed_url = "https://huggingface.co/" + feed_url[3:]
            company = company_by_url.get(feed_url, r["source"])
            cur = db.execute(
                "INSERT OR IGNORE INTO items_new(key, source, feed_url, title, link, published, seen_at, pushed, displayed)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (sources.item_id(r["link"], guid, r["title"]), company, feed_url, r["title"], r["link"],
                 r["published"], r["seen_at"], r["pushed"], r["displayed"]),
            )
            kept += cur.rowcount
        db.execute("DROP TABLE items")
        db.execute("ALTER TABLE items_new RENAME TO items")
        db.execute("CREATE INDEX IF NOT EXISTS idx_items_feed ON items(feed_url)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_items_pub ON items(published)")
        db.commit()
    except Exception:
        db.rollback()
        raise
    log.info("migrated %d items to SHA-1 keys (%d duplicates merged)", kept, len(rows) - kept)


def apply_news_filter(db: sqlite3.Connection, config: sources.Config) -> None:
    """Drop stored items of keyword-filtered feeds whose titles no longer match
    news_filter.keywords (so editing the list in feeds.json also cleans old items)."""
    removed = 0
    for feed in config.feeds:
        if not feed.news_filter:
            continue
        rows = db.execute("SELECT key, title FROM items WHERE feed_url=?", (feed.url,)).fetchall()
        drop = [(r["key"],) for r in rows if not sources.matches_any(r["title"], config.news_patterns)]
        db.executemany("DELETE FROM items WHERE key=?", drop)
        removed += len(drop)
    db.commit()
    if removed:
        log.info("removed %d stored news-site items that don't match the keyword list", removed)


# ------------------------------------------------------------------- ntfy
def ntfy_push(source: str, title: str, link: str | None, tags=("newspaper",), priority: int = NORMAL) -> bool:
    # JSON publishing keeps non-ASCII titles out of HTTP headers.
    body = {"topic": NTFY_TOPIC, "title": source, "message": title, "tags": list(tags), "priority": priority}
    if link:
        body["click"] = link
    try:
        r = requests.post(NTFY_URL, json=body, headers=HTTP_HEADERS, timeout=15)
        r.raise_for_status()
        return True
    except requests.RequestException as e:
        log.warning("ntfy push failed: %s", e)
        return False


# ----------------------------------------------------------------- poller
class Poller:
    def __init__(self, config: sources.Config, use_ntfy: bool = True):
        self.config = config
        self.use_ntfy = use_ntfy
        self.fetcher = sources.Fetcher(config)

    def poll_once(self, db: sqlite3.Connection) -> None:
        new_items = 0
        for feed in self.config.feeds:
            try:
                entries = self.fetcher.fetch(feed)
            except Exception as e:
                log.warning("%s: fetch failed for %s (%s)", feed.company, feed.url, e)
                continue
            if not entries:
                continue

            # First time this feed is seen: record everything silently, push nothing.
            seeding = db.execute("SELECT 1 FROM items WHERE feed_url=? LIMIT 1", (feed.url,)).fetchone() is None
            added = 0
            for e in entries:
                # Titles keep their original text (curly quotes etc.) for ntfy; Display.show() converts for the LCD.
                pushed = 1 if seeding else (3 if feed.notify is None else 0)
                displayed = 1 if seeding else 0
                published = (e.published or datetime.now(timezone.utc)).isoformat()
                cur = db.execute(
                    "INSERT OR IGNORE INTO items(key, source, feed_url, title, link, published, seen_at, pushed, displayed)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (e.id, e.company, feed.url, e.title, e.link, published, now_iso(), pushed, displayed),
                )
                if cur.rowcount:
                    added += 1
                    new_items += 0 if seeding else 1
            db.commit()
            if seeding:
                log.info("%s: seeded %d existing items from %s (no notifications)", feed.company, added, feed.url)
            elif added:
                log.info("%s: %d new", feed.company, added)

        if new_items and self.use_ntfy:
            self.push(db)

    def push(self, db: sqlite3.Connection) -> None:
        pending = db.execute(
            "SELECT key, source, feed_url, title, link FROM items WHERE pushed=0 ORDER BY published"
        ).fetchall()
        to_send, overflow = pending[:MAX_PUSH_PER_POLL], pending[MAX_PUSH_PER_POLL:]
        for row in to_send:
            level = self.config.level_for(row["feed_url"])
            if level is None:  # feed was switched to notify "none" after this item arrived
                db.execute("UPDATE items SET pushed=3 WHERE key=?", (row["key"],))
                db.commit()
                continue
            if ntfy_push(row["source"], row["title"], row["link"], priority=level):
                db.execute("UPDATE items SET pushed=1 WHERE key=?", (row["key"],))
                db.commit()
                log.info("pushed  %s: %s", row["source"], row["title"])
            time.sleep(1)  # stay well inside ntfy.sh rate limits
        if overflow:
            if ntfy_push("AI NEWS", f"+{len(overflow)} more headlines on the ticker", None, tags=("stack",)):
                db.executemany("UPDATE items SET pushed=2 WHERE key=?", [(r["key"],) for r in overflow])
                db.commit()

    def run_forever(self, stop: threading.Event) -> None:
        db = open_db()
        while not stop.is_set():
            try:
                self.poll_once(db)
            except Exception:
                log.exception("poll cycle failed")
            stop.wait(POLL_SECONDS)


# ---------------------------------------------------------------- display
class Display:
    """Talks to the news_ticker sketch over serial; reconnects on failure."""

    def __init__(self, port: str | None):
        self.port_name = port
        self.ser: serial.Serial | None = None
        self._buf = b""

    @staticmethod
    def find_port() -> str | None:
        for p in serial.tools.list_ports.comports():
            if p.vid in (0x1A86, 0x2341, 0x2A03):  # CH340, Arduino LLC, Arduino SRL
                return p.device
        return None

    def connect(self) -> bool:
        port = self.port_name or self.find_port()
        if not port:
            return False
        try:
            self.ser = serial.Serial(port, BAUD, timeout=0.5)
        except serial.SerialException as e:
            log.warning("cannot open %s: %s", port, e)
            self.ser = None
            return False
        # Opening the port resets the Uno (DTR); wait for its boot banner, else ping.
        if self.wait_for("READY", 6) or self.command("P", expect="PONG"):
            log.info("LCD connected on %s", port)
            return True
        log.warning("no response from Arduino on %s (is news_ticker.ino flashed?)", port)
        self.close()
        return False

    def close(self) -> None:
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self._buf = b""

    def readline(self) -> str | None:
        """Return one complete line, or None if none arrived within the timeout."""
        self._buf += self.ser.readline()
        if not self._buf.endswith(b"\n"):
            return None  # partial line: keep it for the next call
        line, self._buf = self._buf, b""
        return line.decode("ascii", "replace").strip()

    def wait_for(self, token: str, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.readline() == token:
                return True
        return False

    def command(self, line: str, expect: str = "OK") -> bool:
        self.ser.write((line + "\n").encode("ascii", "replace"))
        return self.wait_for(expect, 3)

    def show(self, message: str) -> bool:
        """Send one headline; the sketch word-wraps it over both rows, page by page."""
        return self.command("M" + clip(to_lcd_ascii(message), MAX_LCD_CHARS))


def lcd_text(source: str, title: str, new: bool) -> str:
    return f"{'*' if new else ''}{source.upper()}: {title}"


def run_display(display: Display, stop: threading.Event) -> None:
    db = open_db()
    rotate_idx = 0
    while not stop.is_set():
        if not display.ser and not display.connect():
            stop.wait(10)
            continue
        try:
            # Show something immediately after (re)connecting, then advance on each DONE.
            need_next = True
            while not stop.is_set():
                if need_next:
                    row = db.execute(
                        "SELECT key, source, title, published FROM items WHERE displayed=0 ORDER BY published LIMIT 1"
                    ).fetchone()
                    if row:
                        is_new = True
                    else:
                        recent = db.execute(
                            "SELECT key, source, title, published FROM items ORDER BY published DESC LIMIT ?",
                            (ROTATE_RECENT,),
                        ).fetchall()
                        row = recent[rotate_idx % len(recent)] if recent else None
                        rotate_idx += 1
                        is_new = False
                    if row:
                        if not display.show(lcd_text(row["source"], row["title"], is_new)):
                            raise serial.SerialException("no OK from Arduino")
                        if is_new:
                            db.execute("UPDATE items SET displayed=1 WHERE key=?", (row["key"],))
                            db.commit()
                    need_next = False
                line = display.readline()
                if line == "DONE":
                    need_next = True
                elif line == "READY":  # board reset underneath us
                    need_next = True
        except (serial.SerialException, OSError) as e:
            log.warning("serial lost (%s); reconnecting", e)
            display.close()
            stop.wait(3)


# ------------------------------------------------------------------- main
def run_test(use_serial: bool, port: str | None) -> int:
    ok = True
    sample = "NVIDIA’s “ticker” test — café résumé… if this scrolls cleanly, serial works"
    if use_serial:
        d = Display(port)
        if d.connect() and d.show(f"TEST {datetime.now():%H:%M:%S}: {sample}"):
            log.info("LCD test sent and acknowledged: %r", to_lcd_ascii(sample))
        else:
            log.error("LCD test failed")
            ok = False
        d.close()
    if ntfy_push("TEST", "News ticker test push: if you see this, ntfy works", None, tags=("white_check_mark",)):
        log.info("ntfy test push sent to topic %s", NTFY_TOPIC)
    else:
        ok = False
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", action="store_true", help="send one LCD line and one ntfy push, then exit")
    ap.add_argument("--once", action="store_true", help="poll all feeds once, then exit")
    ap.add_argument("--no-serial", action="store_true", help="don't use the Arduino")
    ap.add_argument("--no-ntfy", action="store_true", help="don't push to ntfy")
    ap.add_argument("--port", default=SERIAL_PORT, help="serial port, e.g. COM3 (default: auto-detect)")
    ap.add_argument("--db", type=Path, default=None, help="database file (default: core/news.db)")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")

    if args.test:
        return run_test(not args.no_serial, args.port)

    global DB_PATH
    if args.db:
        DB_PATH = args.db
    config = sources.load_config()
    db = open_db()
    migrate_db(db, config)
    apply_news_filter(db, config)
    db.close()

    poller = Poller(config, use_ntfy=not args.no_ntfy)
    if args.once:
        poller.poll_once(open_db())
        return 0

    stop = threading.Event()
    t = threading.Thread(target=poller.run_forever, args=(stop,), daemon=True, name="poller")
    t.start()
    try:
        if args.no_serial:
            while True:
                time.sleep(1)
        else:
            run_display(Display(args.port), stop)
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
