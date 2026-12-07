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
        "ntfy": "Phone push via ntfy.sh. Will default to off once the Android app handles notifications.",
        "lcd": "port empty = auto-detect the Uno (CH340). Page/countdown timings are sent to the Uno when it connects.",
        "catchup": "After startup, if at least min_items arrived while the PC was off, the LCD shows lcd_text once, then the newest lcd_max_items of them.",
    },
    "poll_minutes": 5,
    "retain_days": 60,
    "db_path": "",
    "log_dir": "",
    "fetch": {
        "workers": 8,
        "timeout_seconds": 20,
        "deadline_seconds": 45,
    },
    "ntfy": {
        "enabled": True,
        "server": "https://ntfy.sh/",
        "topic": "ai-news-xxxxxxxx",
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
    },
    "catchup": {
        "min_items": 2,
        "lcd_max_items": 30,
        "lcd_text": "{n} new while off",
        "ntfy_summary": True,
    },
}


class Section(dict):
    """dict with attribute access: settings.lcd.page_ms"""

    def __getattr__(self, name):
        try:
            value = self[name]
        except KeyError as e:
            raise AttributeError(name) from e
        return Section(value) if isinstance(value, dict) else value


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


def db_path(s: Section) -> Path:
    return Path(s.db_path) if s.db_path else APP_DIR / "news.db"


def log_dir(s: Section) -> Path:
    if s.log_dir:
        return Path(s.log_dir)
    return APP_DIR / "logs" if FROZEN else REPO_ROOT / "core" / "logs"
