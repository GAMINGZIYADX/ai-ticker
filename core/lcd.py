"""Arduino Uno + 16x2 LCD over USB serial (optional).

Protocol (firmware/news_ticker/news_ticker.ino), 9600 baud, '\\n'-terminated:
  PC -> Uno  "M<text>"  show a message (page flip over both rows), "P" ping,
             "S<page_ms>,<page_per_char_ms>,<end_pause_ms>,<countdown_from>,<countdown_step_ms>" timing
  Uno -> PC  "READY" at boot, "OK" after M/S, "PONG" after P,
             "DONE" after the last page + pause + "Next in 3-2-1"
LCD Studio (see core/lcd_studio.py): "F<32 cells>" frame, "G<n><16 hex>" icon, "B0"/"B1"
backlight, each answered "OK"; they pause the news pages until the next "M".
"""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from pathlib import Path

import serial
import serial.tools.list_ports

from . import lcd_studio, store

log = logging.getLogger("ticker.lcd")


IDLE_TEXT = "AI News Ticker waiting for news"   # the firmware's own boot message


class OldFirmware(RuntimeError):
    """The Uno answers pings but not LCD Studio commands."""

# ---------------------------------------------------------------- text helpers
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


def lcd_text(company: str, title: str, new: bool) -> str:
    return f"{'*' if new else ''}{company.upper()}: {title}"


# ---------------------------------------------------------------------- serial
class Display:
    """Talks to the news_ticker sketch over serial."""

    def __init__(self, port: str | None, baud: int = 9600, max_chars: int = 150):
        self.port_name = port or None
        self.baud = baud
        self.max_chars = max_chars
        self.ser: serial.Serial | None = None
        self.port_in_use: str | None = None
        self.last_error = ""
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
            self.last_error = "no Uno (CH340) found on USB"
            return False
        try:
            self.ser = serial.Serial(port, self.baud, timeout=0.5)
        except (serial.SerialException, OSError) as e:
            self.last_error = f"cannot open {port}: {e}"
            self.ser = None
            return False
        # Opening the port resets the Uno (DTR); wait for its boot banner, else ping.
        if self.wait_for("READY", 6) or self.command("P", expect="PONG"):
            self.port_in_use = port
            return True
        self.last_error = f"no response from the Uno on {port} (is firmware/news_ticker flashed?)"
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
        return self.send(line.encode("ascii", "replace"), expect)

    def send(self, payload: bytes, expect: str = "OK") -> bool:
        """One raw command line (LCD Studio frames carry bytes outside ASCII)."""
        self.ser.write(payload + b"\n")
        return self.wait_for(expect, 3)

    def has_input(self) -> bool:
        return bool(self.ser.in_waiting)

    def show(self, message: str) -> bool:
        """Send one headline; the sketch word-wraps it over both rows, page by page."""
        return self.command("M" + clip(to_lcd_ascii(message), self.max_chars))

    def send_timing(self, lcd) -> bool:
        countdown = max(1, min(9, int(lcd.countdown_from)))
        return self.command(
            f"S{int(lcd.page_ms)},{int(lcd.page_per_char_ms)},{int(lcd.end_pause_ms)},"
            f"{countdown},{int(lcd.countdown_step_ms)}"
        )


# ------------------------------------------------------------------ worker
class MessageSlot:
    """One pending special message for the LCD (the startup catch-up page)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._text: str | None = None

    def put(self, text: str) -> None:
        with self._lock:
            self._text = text

    def take(self) -> str | None:
        with self._lock:
            text, self._text = self._text, None
            return text


class _Shown:
    """What the LCD Studio last put on the LCD (None = unknown, send it)."""

    def __init__(self):
        self.cells: bytes | None = None
        self.glyphs: list = [None] * lcd_studio.SLOTS
        self.backlight: bool | None = None


class LcdWorker:
    """Keeps the Uno fed with headlines. The Uno is optional: when it is missing
    or unplugged, this keeps retrying quietly and never stops the app.

    Setting `studio` to an lcd_studio.Player (from any thread) hands the LCD to the
    LCD Studio: its frames are streamed until `studio` is set back to None."""

    def __init__(self, lcd_settings, db_path: Path, stop: threading.Event, slot: MessageSlot,
                 is_muted=lambda company: False, news: bool = True):
        self.s = lcd_settings
        self.db_path = db_path
        self.stop = stop
        self.slot = slot
        self.is_muted = is_muted
        self.news = news                  # False: only the LCD Studio uses the LCD
        self.display = Display(self.s.port, self.s.baud, self.s.max_chars)
        self._reconfigure = threading.Event()
        self._rotate_idx = 0
        self._state = ""  # last logged connection state
        self.studio: lcd_studio.Player | None = None
        self.studio_error = ""

    @property
    def state(self) -> str:
        """'' (starting), 'connected', 'missing' or 'lost'."""
        return self._state

    def _set_state(self, state: str, message: str, level=logging.INFO) -> None:
        if state != self._state:
            log.log(level, message)
            self._state = state

    def request_reconfigure(self) -> None:
        """Resend the timing settings (after they were changed in the app)."""
        self._reconfigure.set()

    def _configure(self) -> None:
        if not self.display.send_timing(self.s):
            log.warning("the Uno did not accept timing settings; it keeps its built-in timing "
                        "(upload firmware/news_ticker to apply config.json lcd timings)")

    def _next_message(self, db) -> tuple[str | None, str | None]:
        if not self.news:
            return None, None
        text = self.slot.take()
        if text:
            return text, None
        row = store.next_lcd_item(db)
        while row and self.is_muted(row["company"]):
            store.mark_lcd_shown(db, row["id"])
            row = store.next_lcd_item(db)
        if row:
            return lcd_text(row["company"], row["title"], True), row["id"]
        recent = [r for r in store.recent(db, int(self.s.rotate_recent) * 3) if not self.is_muted(r["company"])]
        recent = recent[: int(self.s.rotate_recent)]
        if not recent:
            return None, None
        row = recent[self._rotate_idx % len(recent)]
        self._rotate_idx += 1
        return lcd_text(row["company"], row["title"], False), None

    def run(self) -> None:
        db = store.connect(self.db_path)
        retry = float(self.s.retry_seconds)
        while not self.stop.is_set():
            if not self.display.ser:
                if not self.display.connect():
                    self._set_state("missing", f"LCD unavailable ({self.display.last_error}); "
                                               f"retrying every {retry:.0f} s")
                    self.stop.wait(retry)
                    continue
                self._set_state("connected", f"LCD connected on {self.display.port_in_use}")
                self._configure()
            try:
                self._feed(db)
            except (serial.SerialException, OSError) as e:
                self._set_state("lost", f"LCD connection lost ({e}); retrying every {retry:.0f} s", logging.WARNING)
                self.display.close()
                self.stop.wait(3)
            except Exception:
                log.exception("LCD loop error; reconnecting")
                self.display.close()
                self.stop.wait(retry)
        self.display.close()
        db.close()

    def _feed(self, db) -> None:
        need_next = True
        leaving_studio = False
        last_rx = time.monotonic()
        watchdog = float(self.s.watchdog_seconds)
        while not self.stop.is_set():
            if self._reconfigure.is_set():
                self._reconfigure.clear()
                self._configure()
                need_next = True  # a DONE may have been swallowed while waiting for OK
            if self.studio is not None:
                self._run_studio()
                need_next = leaving_studio = True  # the next "M" ends studio mode on the Uno
                last_rx = time.monotonic()
                continue
            if need_next:
                text, item_id = self._next_message(db)
                if not text and leaving_studio:   # no headline to show: still free the LCD
                    text = IDLE_TEXT
                leaving_studio = False
                if text:
                    if not self.display.show(text):
                        raise serial.SerialException("no OK from the Uno")
                    if item_id:
                        store.mark_lcd_shown(db, item_id)
                need_next = False
                last_rx = time.monotonic()
            line = self.display.readline()
            if line:
                last_rx = time.monotonic()
            if line == "DONE":
                need_next = True
            elif line == "READY":  # board reset underneath us: it lost its timing settings
                self._configure()
                need_next = True
            elif time.monotonic() - last_rx > watchdog:
                # Nothing for too long: a pulled cable doesn't always raise an error.
                if not self.display.command("P", expect="PONG"):
                    raise serial.SerialException("the Uno stopped answering")
                last_rx = time.monotonic()
                need_next = True

    # ------------------------------------------------------------ LCD Studio
    def _run_studio(self) -> None:
        """Stream the LCD Studio's frames until it hands the LCD back (studio = None).
        Only what changed is sent: icons first, then the cells, then the backlight."""
        log.info("LCD Studio has the LCD")
        shown = _Shown()
        last_ok = time.monotonic()
        watchdog = float(self.s.watchdog_seconds)
        while not self.stop.is_set():
            player = self.studio
            if player is None:
                log.info("LCD Studio handed the LCD back")
                return
            try:
                frame = player.frame()
            except Exception:
                log.exception("LCD Studio could not render its design")
                self.studio_error, self.studio = "render", None
                return
            try:
                if self._send_frame(frame, shown):
                    last_ok = time.monotonic()
            except OldFirmware:
                log.warning("the Uno does not know the LCD Studio commands: upload firmware/news_ticker")
                self.studio_error, self.studio = "old_firmware", None
                return
            if self.display.has_input():
                if self.display.readline() == "READY":  # board reset: it forgot the icons and frame
                    self._configure()
                    shown = _Shown()
            elif time.monotonic() - last_ok > watchdog:
                if not self.display.command("P", expect="PONG"):
                    raise serial.SerialException("the Uno stopped answering")
                last_ok = time.monotonic()
            self.stop.wait(0.03)

    def _send_frame(self, frame: lcd_studio.Frame, shown: _Shown) -> bool:
        sent = False
        for i, rows in enumerate(frame.glyphs):
            if shown.glyphs[i] != rows:
                self._studio_send(lcd_studio.glyph_payload(i, rows))
                shown.glyphs[i] = rows
                sent = True
        if shown.cells != frame.cells:
            self._studio_send(lcd_studio.frame_payload(frame))
            shown.cells = frame.cells
            sent = True
        if shown.backlight != frame.backlight:
            self._studio_send(lcd_studio.backlight_payload(frame.backlight))
            shown.backlight = frame.backlight
            sent = True
        return sent

    def _studio_send(self, payload: bytes) -> None:
        if self.display.send(payload):
            return
        if self.display.command("P", expect="PONG"):
            raise OldFirmware("no OK for an LCD Studio command")
        raise serial.SerialException("no OK from the Uno")
