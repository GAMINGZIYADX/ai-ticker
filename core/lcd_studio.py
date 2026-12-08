"""LCD Studio: design what the 16x2 LCD shows: two rows of text, up to 8 custom
icons (5x8 dots, optionally animated) and an animation.

Pure Python (no Qt, no serial). A Design is rendered to a Frame for any point in
time, so the window's preview and the real LCD (fed by core.lcd.LcdWorker from the
same Player) always show the same thing, and every effect is unit-testable.

Text tokens: {heart} (an icon by name), {1}..{8} (icon by slot), {time}, {date},
live values (LIVE_TOKENS) and currencies ({USD>EUR}, {100USD>EUR}, {BTC>USD}).
"""

from __future__ import annotations

import json
import random
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

COLS, ROWS = 16, 2
SLOTS = 8               # the HD44780 has 8 programmable characters
GLYPH_BASE = 0x10       # icon i travels as byte 0x10+i; the firmware maps it to CGRAM i
SPACE, BLOCK = 0x20, 0xFF

# Unicode -> HD44780 ROM code (ROM A00, the usual one on blue 1602 modules).
# On that ROM '\' shows as a yen sign and '~' as a right arrow.
ROM_SYMBOLS = {   # (this file is UTF-8: Windows PowerShell 5.1's Get-Content would garble it)
    "¥": 0x5C,                    # yen
    "→": 0x7E, "←": 0x7F,    # right / left arrow
    "·": 0xA5, "•": 0xA5,    # middle dot, bullet
    "°": 0xDF,                    # degree
    "α": 0xE0, "ä": 0xE1, "β": 0xE2,          # alpha, a-umlaut, beta
    "µ": 0xE4, "μ": 0xE4,                          # micro
    "√": 0xE8, "ö": 0xEF, "∞": 0xF3,          # square root, o-umlaut, infinity
    "Ω": 0xF4, "ü": 0xF5, "Σ": 0xF6,          # Omega, u-umlaut, Sigma
    "π": 0xF7, "÷": 0xFD, "█": 0xFF,          # pi, division, full block
}
SYMBOL_PICKER = "°→←█·πΩµ∞√Σ÷¥"
_FALLBACK = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
             "…": "...", "\t": " "}

ENTER_EFFECTS = {   # how the text arrives
    "appear": "Appear",
    "type": "Typewriter",
    "decode": "Decode",
    "wipe": "Wipe",
    "center": "From the center",
    "slide": "Slide in",
}
THEN_EFFECTS = {    # what it does once it is there
    "stay": "Stay",
    "blink": "Blink",
    "flash": "Flash the backlight",
    "scroll": "Scroll long rows",
    "bounce": "Bounce",
}
MOVING = {"slide", "scroll", "bounce"}   # text that moves smears on slow LCDs
ALIGNS = ("left", "center", "right")
_DECODE_CHARS = b"ABCDEFGHJKLMNPQRSTUVWXYZ0123456789#$%&*+=?@"


def step_ms(speed: int, min_step_ms: int = 100) -> int:
    """Speed 1 (slow) .. 10 (fast) -> milliseconds per animation step, never under min_step_ms."""
    speed = min(10, max(1, int(speed)))
    return max(int(min_step_ms), round(1000 * 0.75 ** (speed - 1)))


# ---------------------------------------------------------------- icons
@dataclass
class Glyph:
    """A custom 5x8 character. `b` is an optional second drawing: the icon then
    alternates between `a` and `b` (a beating heart, a chomping Pac-Man...)."""
    name: str
    a: list[int]
    b: list[int] | None = None

    def rows(self, phase: int) -> list[int]:
        return self.b if (phase and self.b) else self.a

    def to_json(self) -> dict:
        return {"name": self.name, "a": list(self.a), "b": list(self.b) if self.b else None}

    @classmethod
    def from_json(cls, d: dict) -> "Glyph":
        return cls(clean_name(d.get("name", "")) or "icon", _rows(d.get("a")),
                   _rows(d["b"]) if d.get("b") else None)


def _rows(value) -> list[int]:
    rows = [int(v) & 0x1F for v in (value or [])][:8]
    return rows + [0] * (8 - len(rows))


def clean_name(name: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "", str(name).lower())[:12]


def _g(name: str, a: str, b: str | None = None) -> Glyph:
    return Glyph(name, list(bytes.fromhex(a)), list(bytes.fromhex(b)) if b else None)


# Presets offered by the icon editor. Each row is 5 bits, leftmost dot = 0x10.
PRESETS: list[Glyph] = [
    _g("heart", "000A1F1F0E040000", "00000A0E04000000"),   # beats
    _g("smile", "000A0A00110E0000", "00021A00110E0000"),    # winks
    _g("sad", "000A0A000E110000"),
    _g("note", "0203020E1E0C0000", "000203020E1E0C00"),    # bounces
    _g("star", "04041F0E0A110000", "0000040E04000000"),    # twinkles
    _g("pacman", "0E1F1C181C1F0E00", "0E1F1F1F1F1F0E00"),  # chomps
    _g("ghost", "0E1F151F1F1F1500", "0E1F151F1F1F0A00"),   # wiggles
    _g("bell", "040E0E0E1F000400", "040E0E0E1F000200"),    # rings
    _g("check", "0001031614080000"),
    _g("cross", "001B0E040E1B0000"),
    _g("up", "040E150404040400"),
    _g("down", "04040404150E0400"),
    _g("drop", "04040E0E1F1F0E00"),
    _g("sun", "00150E1B0E150000", "000A0E1F0E0A0000"),
    _g("moon", "03060C0C0C060300"),
    _g("battery", "0E1B11111F1F1F00", "0E1B1F1F1F1F1F00"),
    _g("lock", "0E11111F1B1B1F00"),
    _g("wifi", "000E11040A000400", "0000000400000400"),
    _g("bar1", "1010101010101010"),
    _g("bar2", "1818181818181818"),
    _g("bar3", "1C1C1C1C1C1C1C1C"),
    _g("bar4", "1E1E1E1E1E1E1E1E"),
    _g("bolt", "03060C1F060C1800"),   # lightning: {phone_bat} uses it while the phone charges
    _g("btc", "0A1E090E09091E0A"),    # the bitcoin sign
]
PRESET_BY_NAME = {g.name: g for g in PRESETS}
DEFAULT_SLOTS = ("heart", "smile", "note", "star", "pacman", "ghost", "bell", "check")


def default_glyphs() -> list[Glyph]:
    return [Glyph.from_json(PRESET_BY_NAME[n].to_json()) for n in DEFAULT_SLOTS]


# ---------------------------------------------------------------- design
@dataclass
class Design:
    name: str = "Untitled"
    row1: str = ""
    row2: str = ""
    align: str = "left"          # left | center | right (rows longer than 16 stay left)
    enter: str = "type"          # ENTER_EFFECTS
    then: str = "stay"           # THEN_EFFECTS
    speed: int = 5               # 1 (slow) .. 10 (fast)
    replay_s: float = 0          # replay the entrance every N s after it finished (0 = once)
    glyph_ms: int = 500          # animated icons switch drawing this often
    glyphs: list[Glyph] = field(default_factory=default_glyphs)

    def to_json(self) -> dict:
        return {"name": self.name, "row1": self.row1, "row2": self.row2, "align": self.align,
                "enter": self.enter, "then": self.then, "speed": self.speed, "replay_s": self.replay_s,
                "glyph_ms": self.glyph_ms, "glyphs": [g.to_json() for g in self.glyphs]}

    @classmethod
    def from_json(cls, d: dict) -> "Design":
        glyphs = [Glyph.from_json(g) for g in (d.get("glyphs") or [])][:SLOTS]
        glyphs += default_glyphs()[len(glyphs):]
        return cls(
            name=str(d.get("name") or "Untitled"),
            row1=str(d.get("row1", "")), row2=str(d.get("row2", "")),
            align=d.get("align") if d.get("align") in ALIGNS else "left",
            enter=d.get("enter") if d.get("enter") in ENTER_EFFECTS else "appear",
            then=d.get("then") if d.get("then") in THEN_EFFECTS else "stay",
            speed=min(10, max(1, int(d.get("speed", 5)))),
            replay_s=max(0.0, float(d.get("replay_s", 0))),
            glyph_ms=max(200, int(d.get("glyph_ms", 500))),
            glyphs=glyphs,
        )

    def copy(self) -> "Design":
        return Design.from_json(self.to_json())


# ------------------------------------------------------------ text -> cells
TOKEN = re.compile(r"\{([A-Za-z0-9_.>-]{1,20})\}")


def _char_codes(text: str) -> list[int]:
    out: list[int] = []
    for c in text:
        if c in ROM_SYMBOLS:
            out.append(ROM_SYMBOLS[c])
        elif 0x20 <= ord(c) <= 0x7E:
            out.append(ord(c))
        else:
            ascii_ = "".join(ch for ch in unicodedata.normalize("NFKD", _FALLBACK.get(c, c))
                             if 0x20 <= ord(ch) <= 0x7E)
            out.extend(ord(ch) for ch in ascii_) if ascii_ else out.append(ord("?"))
    return out


# Live values (core/live.py), each a fixed width so the layout never jumps:
# token -> (cells, widest value, text shown while unknown, alignment).
# In a value, BOLT is the lightning-bolt icon (see bolt_slot).
BOLT = "⚡"
LIVE_TOKENS = {
    "phone_bat": (6, BOLT + "+100%", "--%", "left"),    # 76%, or bolt+76% while charging
    "phone_chg": (3, "chg", "", "left"),                # older designs: "chg" while charging
    "net_down": (5, "12.3M", "   --", "left"),          # PC download rate, bits per second
    "net_up": (5, "12.3M", "   --", "left"),            # PC upload rate
}
RESERVED_NAMES = {"time", "date", *LIVE_TOKENS}   # icons can't take these names

# Currencies (core/live.py, rates from Coinbase): {USD>EUR} is one dollar in euros,
# {100USD>EUR} a hundred, {BTC>USD} the bitcoin price. Codes as Coinbase spells them.
FX = re.compile(r"(\d{1,7}(?:\.\d{1,8})?)?([A-Za-z][A-Za-z0-9]{1,5})>([A-Za-z][A-Za-z0-9]{1,5})")
FX_CELLS = 6           # 0.9203, 10.167, 47,441, 7.63M
FX_UNKNOWN = "--"


def parse_fx(key: str) -> tuple[float, str, str] | None:
    """'100usd>eur' -> (100.0, 'USD', 'EUR'); None if it is not a currency token."""
    m = FX.fullmatch(key)
    if not m:
        return None
    return float(m.group(1) or 1), m.group(2).upper(), m.group(3).upper()


def fx_key(amount: float, base: str, quote: str) -> str:
    """The token text for a conversion: (1, 'USD', 'EUR') -> 'USD>EUR', (100, ...) -> '100USD>EUR'."""
    amount_text = "" if amount == 1 else f"{amount:.8f}".rstrip("0").rstrip(".")
    return f"{amount_text}{base.upper()}>{quote.upper()}"


def _sample_data(key: str) -> str | None:
    if parse_fx(key):
        return "47,441"
    return LIVE_TOKENS[key][1] if key in LIVE_TOKENS else None


def cells(text: str, glyphs: list[Glyph], now: datetime | None = None, data=None,
          bolt: int | None = None) -> list[int]:
    """One row of text -> LCD cell codes (glyph i = GLYPH_BASE + i). Unknown {tokens} stay literal.
    `data(key)` gives the live tokens' text (None = unknown); `bolt` is the icon slot drawn
    as a lightning bolt (None: a value's bolt is left out)."""
    out: list[int] = []
    pos = 0
    for m in TOKEN.finditer(text):
        out += _char_codes(text[pos:m.start()])
        out += _token(m.group(1), glyphs, now, data, bolt) or _char_codes(m.group(0))
        pos = m.end()
    return out + _char_codes(text[pos:])


def _token(name: str, glyphs: list[Glyph], now: datetime | None, data, bolt: int | None) -> list[int] | None:
    key = name.lower()
    if key.isdigit() and 1 <= int(key) <= SLOTS:
        return [GLYPH_BASE + int(key) - 1]
    if key in ("time", "date"):
        now = now or datetime.now()
        return _char_codes(now.strftime("%H:%M" if key == "time" else "%a %d %b"))
    if key in LIVE_TOKENS:
        width, _widest, unknown, align = LIVE_TOKENS[key]
        value = (data(key) if data else None) or unknown
        codes: list[int] = []
        for i, part in enumerate(value.split(BOLT)):
            if i and bolt is not None:
                codes.append(GLYPH_BASE + bolt)
            codes += _char_codes(part)
        codes = codes[-width:] if align == "right" else codes[:width]
        pad = [SPACE] * (width - len(codes))
        return pad + codes if align == "right" else codes + pad
    fx = parse_fx(key)
    if fx:
        value = (data(fx_key(*fx)) if data else None) or FX_UNKNOWN
        return _char_codes(value[:FX_CELLS].ljust(FX_CELLS))
    for i, g in enumerate(glyphs[:SLOTS]):
        if g.name == key:
            return [GLYPH_BASE + i]
    return None


def cell_count(text: str, glyphs: list[Glyph]) -> int:
    """Cells the row needs, counting live values at their widest."""
    return len(cells(text, glyphs, datetime(2026, 1, 1, 12, 0), _sample_data))


def _slots_in_text(design: "Design") -> set[int]:
    """Icon slots the design's text uses by {name} or {number}."""
    out = set()
    names = [g.name for g in design.glyphs[:SLOTS]]
    for m in TOKEN.finditer(design.row1 + "\n" + design.row2):
        key = m.group(1).lower()
        if key.isdigit() and 1 <= int(key) <= SLOTS:
            out.add(int(key) - 1)
        elif key in names and key not in LIVE_TOKENS and key not in ("time", "date"):
            out.add(names.index(key))
    return out


def bolt_slot(design: "Design") -> int | None:
    """The icon slot that draws the lightning bolt for {phone_bat}: the icon named "bolt",
    else the last slot the text doesn't use (borrowed only on the LCD), else None."""
    if not TOKEN_PHONE_BAT.search(design.row1 + "\n" + design.row2):
        return None
    names = [g.name for g in design.glyphs[:SLOTS]]
    if "bolt" in names:
        return names.index("bolt")
    free = [i for i in range(SLOTS) if i not in _slots_in_text(design)]
    return free[-1] if free else None


TOKEN_PHONE_BAT = re.compile(r"\{phone_bat\}", re.IGNORECASE)


LIVE_ICONS = ("battery", "down", "up", "bolt", "btc")   # labels of live values: never given away


def ensure_icon(design: "Design", name: str) -> int | None:
    """Make sure the design has the ready-made icon `name` (as a still drawing): returns its
    slot, putting it in the last slot the text doesn't use if needed. None if all are in use."""
    names = [g.name for g in design.glyphs[:SLOTS]]
    if name in names:
        return names.index(name)
    used = _slots_in_text(design)
    free = [i for i in range(SLOTS) if i not in used and names[i] not in LIVE_ICONS]
    if not free:
        return None
    design.glyphs[free[-1]] = Glyph(name, list(PRESET_BY_NAME[name].a))
    return free[-1]


def _place(row: list[int], align: str) -> list[int]:
    """Pad a row to 16 cells. Longer rows are kept whole (the Scroll effect uses them)."""
    free = COLS - len(row)
    if free <= 0:
        return row
    left = {"left": 0, "center": free // 2, "right": free}.get(align, 0)
    return [SPACE] * left + row + [SPACE] * (free - left)


# ---------------------------------------------------------------- render
@dataclass(frozen=True)
class Frame:
    cells: bytes                          # 32 cell codes: row 0 then row 1
    glyphs: tuple[tuple[int, ...], ...]   # the 8 icons' current drawings
    backlight: bool = True

    def row(self, r: int) -> bytes:
        return self.cells[r * COLS:(r + 1) * COLS]


def _view(rows: list[list[int]]) -> list[list[int]]:
    return [r[:COLS] for r in rows]


def _blank() -> list[list[int]]:
    return [[SPACE] * COLS for _ in range(ROWS)]


def _text_positions(view: list[list[int]]) -> list[tuple[int, int]]:
    """(row, col) from each row's first to last non-space cell, row by row: what gets typed."""
    out = []
    for r, row in enumerate(view):
        used = [c for c, code in enumerate(row) if code != SPACE]
        if used:
            out += [(r, c) for c in range(used[0], used[-1] + 1)]
    return out


def _used_cols(view: list[list[int]]) -> list[int]:
    return sorted({c for row in view for c, code in enumerate(row) if code != SPACE})


def enter_ms(effect: str, view: list[list[int]], step: int) -> int:
    if effect == "type":
        return len(_text_positions(view)) * step
    if effect == "decode":
        n = sum(1 for r, c in _text_positions(view) if view[r][c] != SPACE)
        return (n + 4) * _churn(step) if n else 0
    cols = _used_cols(view)
    if not cols:
        return 0
    if effect == "wipe":
        return (cols[-1] + 1) * step
    if effect == "center":
        return max(_center_reach(c) for c in cols) * step
    if effect == "slide":
        return (COLS - cols[0]) * step
    return 0


def _churn(step: int) -> int:
    return max(60, step // 2)


def _center_reach(col: int) -> int:
    """Steps until the center reveal uncovers `col` (cols 7 and 8 come first)."""
    return 8 - col if col < 8 else col - 7


def _enter_frame(effect: str, view: list[list[int]], t: float, step: int) -> list[list[int]]:
    out = _blank()
    k = int(t // step)
    if effect == "type":
        order = _text_positions(view)
        for r, c in order[:k]:
            out[r][c] = view[r][c]
        if k < len(order):
            r, c = order[k]
            out[r][c] = BLOCK                       # the cursor
    elif effect == "decode":
        churn = _churn(step)
        f = int(t // churn)
        order = [(r, c) for r, c in _text_positions(view) if view[r][c] != SPACE]
        for i, (r, c) in enumerate(order):
            if f >= i + 4:
                out[r][c] = view[r][c]
            else:
                out[r][c] = random.Random(f * 4099 + i).choice(_DECODE_CHARS)
    elif effect == "wipe":
        for r in range(ROWS):
            for c in range(min(COLS, k + 1)):
                out[r][c] = view[r][c]
    elif effect == "center":
        for r in range(ROWS):
            for c in range(COLS):
                if _center_reach(c) <= k + 1:
                    out[r][c] = view[r][c]
    elif effect == "slide":
        first = (_used_cols(view) or [0])[0]
        offset = max(0, COLS - 1 - first - k)
        for r in range(ROWS):
            for c in range(COLS):
                if 0 <= c - offset < COLS:
                    out[r][c] = view[r][c - offset]
    else:
        return view
    return out


def _then_frame(effect: str, rows: list[list[int]], t: float, step: int) -> tuple[list[list[int]], bool]:
    view = _view(rows)
    if effect == "blink":
        return (_blank() if int(t // (2 * step)) % 2 else view), True
    if effect == "flash":
        return view, not int(t // (2 * step)) % 2
    if effect == "scroll":
        out = []
        pause = 4 * step                            # read the start before it moves
        for row in rows:
            if len(row) <= COLS:
                out.append(row[:COLS])
                continue
            loop = row + [SPACE] * 4
            cycle = pause + len(loop) * step
            tc = t % cycle
            shift = 0 if tc < pause else (int((tc - pause) // step) + 1) % len(loop)
            out.append([loop[(shift + i) % len(loop)] for i in range(COLS)])
        return out, True
    if effect == "bounce":
        cols = _used_cols(view)
        if not cols:
            return view, True
        lead, trail = cols[0], COLS - 1 - cols[-1]
        width = lead + trail
        if width == 0:
            return view, True
        s = (int(t // step) + lead) % (2 * width)
        offset = (s if s <= width else 2 * width - s) - lead
        out = _blank()
        for r in range(ROWS):
            for c in range(COLS):
                if 0 <= c - offset < COLS:
                    out[r][c] = view[r][c - offset]
        return out, True
    return view, True


def render(design: Design, t_ms: float, *, now: datetime | None = None, min_step_ms: int = 100,
           data=None) -> Frame:
    """The frame `t_ms` milliseconds after the design started playing. `data(key)` gives
    the live tokens (core.live.LiveData.get); without it they show as unknown."""
    step = step_ms(design.speed, min_step_ms)
    bolt = bolt_slot(design)
    rows = [_place(cells(text, design.glyphs, now, data, bolt), design.align) for text in (design.row1, design.row2)]
    view = _view(rows)
    entrance = enter_ms(design.enter, view, step)
    t = max(0.0, t_ms)
    if design.replay_s > 0:
        t %= entrance + design.replay_s * 1000
    if t < entrance:
        screen, light = _enter_frame(design.enter, view, t, step), True
    else:
        screen, light = _then_frame(design.then, rows, t - entrance, step)
    # Only icons used in the text animate: each change is one more command to the Uno.
    used = {code - GLYPH_BASE for row in rows for code in row if GLYPH_BASE <= code < GLYPH_BASE + SLOTS}
    phase = int(max(0.0, t_ms) // max(200, design.glyph_ms)) % 2
    glyphs = [tuple(g.rows(phase if i in used else 0)) for i, g in enumerate(design.glyphs[:SLOTS])]
    if bolt is not None and design.glyphs[bolt].name != "bolt":   # a borrowed slot: draw the bolt
        glyphs[bolt] = tuple(PRESET_BY_NAME["bolt"].a)
    return Frame(bytes(screen[0] + screen[1]), tuple(glyphs), light)


# ---------------------------------------------------------------- wire
def frame_payload(frame: Frame) -> bytes:
    """'F' + 32 cells. Cell codes are 0x10-0x17 or 0x20-0xFF, so never a line ending."""
    cells_ = bytes(c if (GLYPH_BASE <= c < GLYPH_BASE + SLOTS or c >= SPACE) else SPACE for c in frame.cells)
    return b"F" + cells_.ljust(COLS * ROWS, b" ")[:COLS * ROWS]


def glyph_payload(slot: int, rows) -> bytes:
    return b"G" + str(slot).encode() + "".join(f"{r & 0x1F:02X}" for r in rows).encode()


def backlight_payload(on: bool) -> bytes:
    return b"B1" if on else b"B0"


class Player:
    """A design being played. The preview and the LCD worker both ask it for the
    frame of 'now', so they stay in step. Swap `design` for a copy to change it."""

    def __init__(self, design: Design, min_step_ms: int = 100, clock=time.monotonic, data=None):
        self.design = design
        self.min_step_ms = min_step_ms
        self.data = data          # live tokens: key -> text or None
        self._clock = clock
        self.started = clock()

    def restart(self) -> None:
        self.started = self._clock()

    def elapsed_ms(self) -> float:
        return (self._clock() - self.started) * 1000

    def frame(self) -> Frame:
        return render(self.design, self.elapsed_ms(), min_step_ms=self.min_step_ms, data=self.data)


# ---------------------------------------------------------------- storage
def default_designs() -> list[Design]:
    return [
        Design("Hello", "Hello {smile}", "LCD Studio {heart}", align="center", enter="type",
               then="stay", speed=5, replay_s=10),
        Design("Love note", "I love you", "{heart}  {heart}  {heart}", align="center",
               enter="decode", then="stay", speed=5, replay_s=15),
        Design("Chomp", "{pacman} . . . {ghost}", "", align="left", enter="appear", then="bounce", speed=4),
        Design("Clock", "{time}", "{date}", align="center", enter="appear", then="stay", speed=5),
        Design("Alert", "{bell} Heads up {bell}", "Check the news", align="center", enter="wipe",
               then="flash", speed=4),
        Design("Phone & PC", "{battery} Phone {phone_bat}", "{down}{net_down}  {up}{net_up}",
               align="center", enter="appear", then="stay", speed=5,
               glyphs=[Glyph("battery", list(PRESET_BY_NAME["battery"].a)),   # still: the bolt says charging
                       *_preset_glyphs("bolt", "down", "up", "smile", "note", "star", "check")]),
        Design("Money", "{btc} ${BTC>USD}", "1USD={USD>EUR}EUR", align="center", enter="decode",
               then="stay", speed=6,
               glyphs=_preset_glyphs("btc", "up", "down", "heart", "smile", "note", "star", "check")),
    ]


def _preset_glyphs(*names: str) -> list[Glyph]:
    return [Glyph.from_json(PRESET_BY_NAME[n].to_json()) for n in names]


# Built-ins of the first version, which saved files without "builtins_seen".
_FIRST_BUILTINS = ["Hello", "Love note", "Chomp", "Clock", "Alert"]


def load_designs(path: Path) -> list[Design]:
    """Saved designs, plus any built-in added since the file was saved (one you deleted
    stays deleted: the file remembers which built-ins it has already offered)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        designs = [Design.from_json(d) for d in data.get("designs", [])]
        seen = set(data.get("builtins_seen", _FIRST_BUILTINS))
    except FileNotFoundError:
        return default_designs()
    except (ValueError, OSError, AttributeError, TypeError):
        return default_designs()
    if not designs:
        return default_designs()
    for d in designs:   # {phone_bat} shows the charging bolt itself now: drop the old "chg" after it
        d.row1, d.row2 = (r.replace("{phone_bat} {phone_chg}", "{phone_bat}") for r in (d.row1, d.row2))
    names = {d.name for d in designs}
    designs += [d for d in default_designs() if d.name not in seen and d.name not in names]
    return designs


def save_designs(path: Path, designs: list[Design], current: str = "") -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    body = {"current": current, "builtins_seen": [d.name for d in default_designs()],
            "designs": [d.to_json() for d in designs]}
    tmp.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def current_name(path: Path) -> str:
    try:
        return str(json.loads(Path(path).read_text(encoding="utf-8")).get("current", ""))
    except (ValueError, OSError, AttributeError):
        return ""
