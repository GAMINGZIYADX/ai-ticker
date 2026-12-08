"""App settings: every tweakable number lives in %APPDATA%\\AITicker\\config.json.

The file is created with the defaults below on first run. Later runs add any new
keys without touching values you changed. A broken file is reported and the
defaults are used instead (the file itself is left alone so you can fix it).
"""

from __future__ import annotations

import copy
import json
import logging
import os
import sys
from pathlib import Path

log = logging.getLogger("ticker.settings")

APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "AITicker"
CONFIG_FILE = APP_DIR / "config.json"
FROZEN = getattr(sys, "frozen", False)  # running as a PyInstaller exe
REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict = {
    "_help": {
        "poll_minutes": "How often all feeds are checked.",
        "retain_days": "Items published longer ago than this are deleted, and never stored in the first place.",
        "db_path / log_dir": "Empty = default (%APPDATA%\\AITicker\\news.db, core\\logs when run from source).",
        "fetch": "workers = feeds fetched in parallel; timeout_seconds = per HTTP request; deadline_seconds = hard limit per feed.",
        "ntfy": "Optional phone push via ntfy.sh (the Android app notifies by itself, so this is off by default). "
                "topic: pick a long random name; anyone who knows it can read and post to it.",
        "lcd": "port empty = auto-detect the Uno (CH340). Page/countdown timings are sent to the Uno when it connects. "
               "studio_min_step_ms = fastest LCD Studio animation step (blue LCDs smear when text moves faster).",
        "phone": "LCD Studio {phone_bat}/{phone_chg}: the Android app publishes its battery to ntfy_topic "
                 "(on the ntfy server above, independent of ntfy.enabled); polled every poll_seconds; "
                 "older than stale_minutes shows as --%. Use another random name than ntfy.topic, and put "
                 "the same one in android/local.properties as aiticker.phoneTopic.",
        "rates": "LCD Studio currencies ({USD>EUR}, {BTC>USD}): rates from url ({base} = the currency converted from), "
                 "fetched every poll_seconds for each currency on screen, stopped after idle_minutes off screen; "
                 "older than stale_minutes shows as --.",
        "catchup": "After startup, if at least min_items arrived while the PC was off, the LCD shows lcd_text once, then the newest lcd_max_items of them.",
        "muted_companies": "Companies hidden from the widget and the LCD and never pushed (right-click the widget > Mute company).",
        "feeds_path": "Empty = feeds.json from the repo (or the copy bundled in AI Ticker.exe).",
        "desktop": "Widget size/colors/fonts, page_hold_seconds per headline page, cycle_items = how many recent headlines it cycles. position is saved when you drag it.",
    },
    "poll_minutes": 5,
    "retain_days": 60,
    "db_path": "",
    "log_dir": "",
    "feeds_path": "",
    "muted_companies": [],
    "fetch": {
        "workers": 8,
        "timeout_seconds": 20,
        "deadline_seconds": 45,
    },
    "ntfy": {
        "enabled": False,
        "server": "https://ntfy.sh/",
        "topic": "",   # your own random name: the topic is the password
        "max_per_poll": 8,
    },
    "lcd": {
        "enabled": True,
        "port": "",
        "baud": 9600,
        "retry_seconds": 30,
        "watchdog_seconds": 90,
        "rotate_recent": 15,
        "max_chars": 150,
        "page_ms": 3500,
        "page_per_char_ms": 0,
        "end_pause_ms": 2000,
        "countdown_from": 3,
        "countdown_step_ms": 1000,
        "studio_min_step_ms": 100,
    },
    "phone": {
        "ntfy_topic": "",   # = aiticker.phoneTopic in android/local.properties (empty: no phone battery)
        "poll_seconds": 30,
        "stale_minutes": 360,
    },
    "rates": {
        "url": "https://api.coinbase.com/v2/exchange-rates?currency={base}",   # free, no key
        "poll_seconds": 30,
        "idle_minutes": 5,
        "stale_minutes": 30,
    },
    "catchup": {
        "min_items": 2,
        "lcd_max_items": 30,
        "lcd_text": "{n} new while off",
        "ntfy_summary": True,
    },
    "desktop": {
        "start_with_windows": True,
        "width": 560,
        "height": 76,
        "corner_radius": 12,
        "background": "#1B3BFF",
        "text_color": "#EEF2FF",
        "dim_color": "#AFC0FF",
        "flash_color": "#5C7BFF",
        "line1_px": 22,
        "line2_px": 30,
        "page_hold_seconds": 4,
        "cycle_items": 15,
        "flash_ms": 1200,
        "snap_px": 24,
        "opacity": 1.0,
        "history_items": 200,
        "refresh_seconds": 3,
        "visible": True,
        "position": {"x": None, "y": None, "screen": ""},
    },
}


class Section(dict):
    """dict with attribute access: settings.lcd.page_ms. Nested sections are shared
    objects, so settings.desktop["opacity"] = 0.9 changes the real settings."""

    def __init__(self, data=(), **kw):
        super().__init__(data, **kw)
        for key, value in self.items():
            if isinstance(value, dict) and not isinstance(value, Section):
                self[key] = Section(value)

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as e:
            raise AttributeError(name) from e


def _merge(defaults: dict, user: dict) -> dict:
    out = copy.deepcopy(defaults)
    for key, value in user.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: Path | None = None) -> Section:
    path = Path(path) if path else CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    user: dict = {}
    if path.exists():
        try:
            user = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(user, dict):
                raise ValueError("top level must be a JSON object")
        except (ValueError, OSError) as e:
            log.error("config file %s is invalid (%s); using defaults until it is fixed", path, e)
            return Section(copy.deepcopy(DEFAULTS))

    merged = _merge(DEFAULTS, user)
    merged["_help"] = DEFAULTS["_help"]
    if merged != user:  # first run, or new keys added in a newer version
        path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
        log.info("wrote settings to %s", path)
    return Section(merged)


def save(s: Section, path: Path | None = None) -> None:
    """Write the settings back (used by the desktop app when you change something)."""
    path = Path(path) if path else CONFIG_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(s), indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def feeds_path(s: Section) -> Path:
    if s.feeds_path:
        return Path(s.feeds_path)
    if FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "feeds.json"
    return REPO_ROOT / "feeds.json"


def db_path(s: Section) -> Path:
    return Path(s.db_path) if s.db_path else APP_DIR / "news.db"


def studio_path() -> Path:
    """Saved LCD Studio designs."""
    return APP_DIR / "lcd_studio.json"


def log_dir(s: Section) -> Path:
    if s.log_dir:
        return Path(s.log_dir)
    return APP_DIR / "logs" if FROZEN else REPO_ROOT / "core" / "logs"
