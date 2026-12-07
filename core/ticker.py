r"""AI news ticker: polls AI company/lab blogs, new Hugging Face model releases,
Hacker News and tech news sites, dedupes into SQLite, shows new headlines on an
Arduino 16x2 LCD and pushes them to ntfy.sh.

Usage (from the repo root):
    .venv\Scripts\python core\ticker.py              run forever
    .venv\Scripts\python core\ticker.py --test       send one sample line to the LCD + one ntfy push, then exit
    .venv\Scripts\python core\ticker.py --no-serial  run without the Arduino (ntfy only)
    .venv\Scripts\python core\ticker.py --once       poll feeds once (seed/push), then exit

The Arduino side is firmware/news_ticker/news_ticker.ino. The database is core/news.db.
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
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

import feedparser
import requests
import serial
import serial.tools.list_ports

# ----------------------------------------------------------------- config
HN_MIN_POINTS = 150      # HN front-page stories with at least this many points
HN_LABS_MIN_POINTS = 40  # HN stories about the smaller labs below, from this many points
HN_LABS_QUERY = "Qwen OR DeepSeek OR Kimi OR GLM OR MiniMax OR Mistral OR Gemma OR Llama"

# Phone notification level per feed (ntfy priority):
NORMAL = 3      # regular notification
QUIET = 2       # shows in the notification list, no sound/vibration
LCD_ONLY = None # never pushed, only shown on the LCD

# (LCD label, feed URL, notification level). "hf:<org>" = new models that org
# publishes on Hugging Face (quantized/converted variants are skipped).
FEEDS = [
    # big AI / tech companies
    ("GOOGLE", "https://blog.google/technology/ai/rss/", NORMAL),
    ("DEEPMIND", "https://deepmind.google/blog/rss.xml", NORMAL),
    ("MICROSOFT", "https://blogs.microsoft.com/feed/", NORMAL),
    ("OPENAI", "https://openai.com/news/rss.xml", NORMAL),
    # Anthropic publishes no official RSS; this is a community-maintained mirror.
    ("ANTHROPIC", "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml", NORMAL),
    ("META", "https://about.fb.com/feed/", NORMAL),
    ("META", "https://engineering.fb.com/feed/", NORMAL),
    ("NVIDIA", "https://blogs.nvidia.com/feed/", NORMAL),
    # smaller AI labs and open-model releases
    ("MISTRAL", "https://mistral.ai/rss.xml", NORMAL),
    ("HUGGINGFACE", "https://huggingface.co/blog/feed.xml", NORMAL),
    ("OLLAMA", "https://ollama.com/blog/rss.xml", NORMAL),
    ("QWEN", "hf:Qwen", NORMAL),
    ("DEEPSEEK", "hf:deepseek-ai", NORMAL),
    ("KIMI", "hf:moonshotai", NORMAL),
    ("GLM", "hf:zai-org", NORMAL),
    ("MINIMAX", "hf:MiniMaxAI", NORMAL),
    ("MISTRAL", "hf:mistralai", NORMAL),
    ("LLAMA", "hf:meta-llama", NORMAL),
    # community, breaking news and big tech headlines
    ("HN", f"https://hnrss.org/frontpage?points={HN_MIN_POINTS}", NORMAL),
    ("HN", f"https://hnrss.org/newest?points={HN_LABS_MIN_POINTS}&q={quote_plus(HN_LABS_QUERY)}", NORMAL),
    ("TECHMEME", "https://www.techmeme.com/feed.xml", NORMAL),                         # ~15/day
    ("VERGE", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", NORMAL),
    ("SIMONW", "https://simonwillison.net/atom/everything/", QUIET),                  # ~3/day
    ("TECHCRUNCH", "https://techcrunch.com/category/artificial-intelligence/feed/", QUIET),  # ~7/day
    ("BLEEPING", "https://www.bleepingcomputer.com/feed/", QUIET),                    # security, ~10/day
    ("REGISTER", "https://www.theregister.com/headlines.atom", LCD_ONLY),             # ~25/day
]
FEED_LEVEL = {url: level for _, url, level in FEEDS}

# Hugging Face repos that are just re-packagings of a model already announced.
HF_VARIANT = re.compile(
    r"(?i)[-_.](fp8|fp4|nvfp4|mxfp8|mxfp4|bf16|fp16|int4|int8|gguf|awq|gptq|mlx|bnb|onnx"
    r"|w4a16|w8a8|4bit|8bit|hf|original)(?![a-z0-9])|-base$"
)

NTFY_URL = "https://ntfy.sh/"
NTFY_TOPIC = "ai-news-xxxxxxxx"
MAX_PUSH_PER_POLL = 8      # beyond this, one summary notification instead
POLL_SECONDS = 600         # 10 minutes
SERIAL_PORT = None         # None = auto-detect CH340 / Arduino; or e.g. "COM3"
BAUD = 9600
ROTATE_RECENT = 15         # when nothing is new, the LCD cycles the latest N headlines
MAX_LCD_CHARS = 150        # must match MAX_MSG in the sketch

DB_PATH = Path(__file__).with_name("news.db")
HTTP_HEADERS = {"User-Agent": "news-ticker/0.1"}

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


def normalize_link(url: str) -> str:
    """Stable dedupe key: lowercase host, no fragment, no tracking params, no trailing slash."""
    parts = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")])
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))


def entry_time(entry) -> str:
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    dt = datetime(*t[:6], tzinfo=timezone.utc) if t else datetime.now(timezone.utc)
    return dt.isoformat()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------- database
def open_db() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute(
        """CREATE TABLE IF NOT EXISTS items (
               key TEXT PRIMARY KEY,
               source TEXT NOT NULL,
               feed_url TEXT NOT NULL,
               title TEXT NOT NULL,
               link TEXT,
               published TEXT NOT NULL,
               seen_at TEXT NOT NULL,
               pushed INTEGER NOT NULL DEFAULT 0,     -- 0 pending, 1 pushed/seeded, 2 skipped, 3 LCD-only
               displayed INTEGER NOT NULL DEFAULT 0   -- 0 pending, 1 shown (or seeded)
           )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_items_feed ON items(feed_url)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_items_pub ON items(published)")
    db.commit()
    return db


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
    def __init__(self, use_ntfy: bool = True):
        self.use_ntfy = use_ntfy
        self.etags: dict[str, tuple[str | None, str | None]] = {}

    @staticmethod
    def fetch_hf_models(org: str) -> list[dict]:
        """Newest model repos of a Hugging Face org, shaped like feed entries."""
        r = requests.get(
            "https://huggingface.co/api/models",
            params={"author": org, "sort": "createdAt", "direction": -1, "limit": 20},
            headers=HTTP_HEADERS,
            timeout=30,
        )
        r.raise_for_status()
        entries = []
        for m in r.json():
            repo, created = m.get("id", ""), m.get("createdAt", "")
            name = repo.split("/", 1)[-1]
            if not name or HF_VARIANT.search(name):
                continue
            entries.append({
                "title": f"New model: {name}",
                "link": f"https://huggingface.co/{repo}",
                "id": repo,
                "published_parsed": time.strptime(created[:19], "%Y-%m-%dT%H:%M:%S") if created else None,
            })
        return entries

    def fetch(self, url: str):
        if url.startswith("hf:"):
            return self.fetch_hf_models(url[3:])
        headers = dict(HTTP_HEADERS)
        etag, modified = self.etags.get(url, (None, None))
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified
        r = requests.get(url, headers=headers, timeout=30)
        if r.status_code == 304:
            return []
        r.raise_for_status()
        self.etags[url] = (r.headers.get("ETag"), r.headers.get("Last-Modified"))
        return feedparser.parse(r.content).entries

    def poll_once(self, db: sqlite3.Connection) -> None:
        new_items = []
        for source, url, level in FEEDS:
            try:
                entries = self.fetch(url)
            except Exception as e:
                log.warning("%s: fetch failed (%s)", source, e)
                continue
            if not entries:
                continue

            # First time this feed is seen: record everything silently, push nothing.
            seeding = db.execute("SELECT 1 FROM items WHERE feed_url=? LIMIT 1", (url,)).fetchone() is None
            added = 0
            for e in entries:
                # Keep the original text (curly quotes etc.) for ntfy; Display.show() converts for the LCD.
                title = re.sub(r"\s+", " ", e.get("title", "")).strip()
                link = e.get("link") or ""
                if not title:
                    continue
                key = f"{source}|{normalize_link(link) if link else e.get('id') or title}"
                pushed = 1 if seeding else (3 if level is LCD_ONLY else 0)
                displayed = 1 if seeding else 0
                cur = db.execute(
                    "INSERT OR IGNORE INTO items(key, source, feed_url, title, link, published, seen_at, pushed, displayed)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (key, source, url, title, link, entry_time(e), now_iso(), pushed, displayed),
                )
                if cur.rowcount:
                    added += 1
                    if not seeding and pushed == 0:
                        new_items.append((key, source, title, link))
            db.commit()
            if seeding:
                log.info("%s: seeded %d existing items (no notifications)", source, added)
            elif added:
                log.info("%s: %d new", source, added)

        if new_items and self.use_ntfy:
            self.push(db)

    def push(self, db: sqlite3.Connection) -> None:
        pending = db.execute(
            "SELECT key, source, feed_url, title, link FROM items WHERE pushed=0 ORDER BY published"
        ).fetchall()
        to_send, overflow = pending[:MAX_PUSH_PER_POLL], pending[MAX_PUSH_PER_POLL:]
        for row in to_send:
            level = FEED_LEVEL.get(row["feed_url"], NORMAL)
            if level is LCD_ONLY:  # feed was switched to LCD-only after this item arrived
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
    return f"{'*' if new else ''}{source}: {title}"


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
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")

    if args.test:
        return run_test(not args.no_serial, args.port)

    poller = Poller(use_ntfy=not args.no_ntfy)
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
