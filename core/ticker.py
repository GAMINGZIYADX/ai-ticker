r"""AI news ticker (command line). Run from the repo root:

    .venv\Scripts\python -m core              run forever (poll + LCD + ntfy)
    .venv\Scripts\python -m core --test       one sample line to the LCD + one ntfy push, then exit
    .venv\Scripts\python -m core --once       poll all feeds once, then exit
    .venv\Scripts\python -m core --no-serial  run without the Arduino
    .venv\Scripts\python -m core --no-ntfy    run without phone pushes

Settings: %APPDATA%\AITicker\config.json (created on first run).
Database: %APPDATA%\AITicker\news.db. Logs: core\logs\ticker.log.
Feeds: feeds.json at the repo root. Firmware: firmware\news_ticker.
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import engine, lcd, notify, settings as settings_mod, sources, store

log = logging.getLogger("ticker")


def setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    file_handler = RotatingFileHandler(log_dir / "ticker.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(fmt)
    handlers: list[logging.Handler] = [file_handler]
    if sys.stdout is not None:  # a windowed exe has no console
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
        handlers.append(console)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers[:] = handlers
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def run_test(s, use_serial: bool, use_ntfy: bool) -> int:
    ok = True
    sample = "NVIDIA’s “ticker” test — café résumé… if this pages cleanly, serial works"
    if use_serial:
        d = lcd.Display(s.lcd.port, s.lcd.baud, s.lcd.max_chars)
        if d.connect() and d.send_timing(s.lcd) and d.show(f"TEST {datetime.now():%H:%M:%S}: {sample}"):
            log.info("LCD test sent and acknowledged on %s: %r", d.port_in_use, lcd.to_lcd_ascii(sample))
        else:
            log.error("LCD test failed: %s", d.last_error or "the Uno did not acknowledge")
            ok = False
        d.close()
    if use_ntfy:
        if notify.push(s.ntfy, "TEST", "News ticker test push: if you see this, ntfy works",
                       tags=("white_check_mark",)):
            log.info("ntfy test push sent to topic %s", s.ntfy.topic)
        else:
            ok = False
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m core", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", action="store_true", help="send one LCD line and one ntfy push, then exit")
    ap.add_argument("--once", action="store_true", help="poll all feeds once, then exit")
    ap.add_argument("--no-serial", action="store_true", help="don't use the Arduino")
    ap.add_argument("--no-ntfy", action="store_true", help="don't push to ntfy")
    ap.add_argument("--port", help="serial port, e.g. COM3 (default: config, else auto-detect)")
    ap.add_argument("--db", type=Path, help="database file (default: %%APPDATA%%\\AITicker\\news.db)")
    ap.add_argument("--settings", type=Path, help="settings file (default: %%APPDATA%%\\AITicker\\config.json)")
    args = ap.parse_args()

    s = settings_mod.load(args.settings)
    setup_logging(settings_mod.log_dir(s))
    if args.port:
        s["lcd"]["port"] = args.port
    use_ntfy = s.ntfy.enabled and not args.no_ntfy
    use_lcd = s.lcd.enabled and not args.no_serial

    if args.test:
        return run_test(s, use_lcd, use_ntfy)

    config = sources.load_config(settings_mod.feeds_path(s))
    eng = engine.Engine(s, config, db_path=args.db, use_ntfy=use_ntfy, use_lcd=use_lcd)

    if args.once:
        db = store.connect(eng.db_path)
        eng.poll_once(db)
        db.close()
        return 0

    try:
        eng.start()
    except engine.AlreadyRunning as e:
        log.error("%s", e)
        return 1
    try:
        threading.Event().wait()  # until Ctrl+C
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        eng.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
