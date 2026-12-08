"""LCD Studio: rendering, effects, wire encoding, and the LCD worker's studio mode
(against a fake Uno that speaks the firmware's protocol). No hardware needed.

    .venv\\Scripts\\python -m unittest core.test_lcd_studio -v      (from the repo root)
"""

import json
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from core import lcd, lcd_studio as st, settings as settings_mod

NOW = datetime(2026, 12, 8, 21, 5)


def design(**kw) -> st.Design:
    base = dict(name="t", row1="", row2="", align="left", enter="appear", then="stay", speed=5)
    base.update(kw)
    return st.Design(**base)


def text(frame: st.Frame, row: int) -> str:
    return frame.row(row).decode("latin-1")


class Cells(unittest.TestCase):
    def test_tokens_and_symbols(self):
        glyphs = st.default_glyphs()
        self.assertEqual(st.cells("I {heart} u", glyphs), [ord("I"), 32, 0x10, 32, ord("u")])
        self.assertEqual(st.cells("{3}{8}", glyphs), [0x12, 0x17])
        self.assertEqual(st.cells("{HEART}", glyphs), [0x10])            # names ignore case
        self.assertEqual(st.cells("{nope}", glyphs), [ord(c) for c in "{nope}"])
        self.assertEqual(st.cells("{9}", glyphs), [ord(c) for c in "{9}"])
        self.assertEqual(st.cells("25°C →", glyphs), [ord("2"), ord("5"), 0xDF, ord("C"), 32, 0x7E])
        self.assertEqual(st.cells("café ☃", glyphs), [ord(c) for c in "cafe "] + [ord("?")])
        self.assertEqual(st.cells("{time} {date}", glyphs, NOW), [ord(c) for c in "21:05 Tue 08 Dec"])

    def test_cell_count(self):
        self.assertEqual(st.cell_count("I love you {heart}", st.default_glyphs()), 14)


class Render(unittest.TestCase):
    def test_appear_and_align(self):
        f = st.render(design(row1="Hi {heart}", row2="there", align="center"), 0, now=NOW)
        self.assertEqual(f.row(0), b"      Hi \x10      ")
        self.assertEqual(text(f, 1), "     there      ")
        self.assertEqual(len(f.cells), 32)
        f = st.render(design(row1="abc", align="right"), 0)
        self.assertEqual(text(f, 0), " " * 13 + "abc")

    def test_typewriter(self):
        d = design(row1="abc", row2="de", enter="type", speed=5)   # 316 ms per step
        step = st.step_ms(5)
        self.assertEqual(step, 316)
        f = st.render(d, 0)
        self.assertEqual(f.row(0), b"\xff" + b" " * 15)           # cursor only
        f = st.render(d, step * 2 + 1)
        self.assertEqual(f.row(0), b"ab\xff" + b" " * 13)
        f = st.render(d, step * 4 + 1)
        self.assertEqual(text(f, 0), "abc" + " " * 13)
        self.assertEqual(f.row(1), b"d\xff" + b" " * 14)
        done = st.render(d, step * 5)
        self.assertEqual(done.cells, st.render(design(row1="abc", row2="de"), 0).cells)

    def test_replay(self):
        d = design(row1="abc", enter="type", speed=5, replay_s=2)
        cycle = 3 * 316 + 2000
        self.assertEqual(st.render(d, cycle + 10).cells, st.render(d, 10).cells)
        self.assertEqual(text(st.render(d, cycle - 10), 0)[:3], "abc")

    def test_decode_is_deterministic_and_settles(self):
        d = design(row1="HELLO", enter="decode")
        self.assertEqual(st.render(d, 120), st.render(d, 120))
        self.assertNotEqual(text(st.render(d, 0), 0)[:5], "HELLO")
        end = st.enter_ms("decode", [list(b"HELLO" + b" " * 11), [32] * 16], st.step_ms(5))
        self.assertEqual(text(st.render(d, end), 0), "HELLO" + " " * 11)

    def test_reveals_end_on_the_final_text(self):
        for effect in ("wipe", "center", "slide", "type", "decode"):
            with self.subTest(effect=effect):
                d = design(row1="  Hello {heart}", row2="World", enter=effect)
                final = st.render(design(row1="  Hello {heart}", row2="World"), 0).cells
                self.assertEqual(st.render(d, 60_000).cells, final)
                self.assertNotEqual(st.render(d, 1).cells, final)

    def test_wipe_and_slide_midway(self):
        step = st.step_ms(5)
        f = st.render(design(row1="abcdef", enter="wipe"), step * 2 + 1)
        self.assertEqual(text(f, 0), "abc" + " " * 13)
        f = st.render(design(row1="abcdef", enter="slide"), 0)
        self.assertEqual(text(f, 0), " " * 15 + "a")          # first letter already visible
        f = st.render(design(row1="abcdef", enter="slide"), step * 3 + 1)
        self.assertEqual(text(f, 0), " " * 12 + "abcd")

    def test_blink_and_flash(self):
        step = st.step_ms(5)
        d = design(row1="hey", then="blink")
        self.assertEqual(text(st.render(d, 0), 0)[:3], "hey")
        self.assertEqual(text(st.render(d, 2 * step + 1), 0), " " * 16)
        d = design(row1="hey", then="flash")
        self.assertTrue(st.render(d, 0).backlight)
        off = st.render(d, 2 * step + 1)
        self.assertFalse(off.backlight)
        self.assertEqual(text(off, 0)[:3], "hey")              # the text stays

    def test_scroll_moves_long_rows_only(self):
        step = st.step_ms(5)
        d = design(row1="0123456789ABCDEFGHIJ", row2="short", then="scroll")
        self.assertEqual(text(st.render(d, 0), 0), "0123456789ABCDEF")
        f = st.render(d, 4 * step + 2 * step + 1)               # after the pause, 3 steps
        self.assertEqual(text(f, 0), "3456789ABCDEFGHI")
        self.assertEqual(text(f, 1), "short" + " " * 11)

    def test_bounce_stays_on_screen_and_returns(self):
        step = st.step_ms(5)
        d = design(row1="abcd", align="center", then="bounce")   # 6 free cells each side
        seen = set()
        for k in range(30):
            row = text(st.render(d, k * step + 1), 0)
            self.assertIn("abcd", row)
            seen.add(row.index("abcd"))
        self.assertEqual(seen, set(range(13)))
        self.assertEqual(st.render(d, 24 * step + 1).cells, st.render(d, 1).cells)   # period 2 * 12 steps

    def test_animated_icons(self):
        d = design(row1="{heart}", glyph_ms=500)
        heart = st.PRESET_BY_NAME["heart"]
        self.assertEqual(st.render(d, 0).glyphs[0], tuple(heart.a))
        self.assertEqual(st.render(d, 600).glyphs[0], tuple(heart.b))
        self.assertEqual(st.render(d, 600).glyphs[7], tuple(st.PRESET_BY_NAME["check"].a))  # no b: still
        # icons not in the text stay still, so they cost no serial traffic
        self.assertEqual(st.render(d, 600).glyphs[1], tuple(st.PRESET_BY_NAME["smile"].a))

    def test_speed_floor(self):
        self.assertEqual(st.step_ms(10, min_step_ms=150), 150)
        self.assertEqual(st.step_ms(1), 1000)
        self.assertEqual(st.step_ms(99), st.step_ms(10))

    def test_every_frame_is_a_safe_command(self):
        """No line ending or NUL inside a frame, whatever the text and effect."""
        rows = ("\\~{heart}{8} ¥°█π\ttab\n", "0123456789ABCDEFGHIJKLM {time}")
        for enter in st.ENTER_EFFECTS:
            for then in st.THEN_EFFECTS:
                d = design(row1=rows[0], row2=rows[1], enter=enter, then=then, speed=10, replay_s=1)
                for t in range(0, 30_000, 97):
                    payload = st.frame_payload(st.render(d, t, now=NOW))
                    self.assertEqual(len(payload), 33)
                    self.assertFalse(set(payload) & {0x00, 0x0A, 0x0D}, (enter, then, t))
        for g in st.PRESETS:
            payload = st.glyph_payload(7, g.a)
            self.assertEqual(len(payload), 18)
            self.assertLess(len(payload), 63)

    def test_json_round_trip_and_cleanup(self):
        d = st.default_designs()[1]
        self.assertEqual(st.Design.from_json(d.to_json()), d)
        bad = st.Design.from_json({"name": "x", "enter": "explode", "speed": 40,
                                   "glyphs": [{"name": "Big Heart!", "a": [255, 1], "b": None}]})
        self.assertEqual((bad.enter, bad.speed), ("appear", 10))
        self.assertEqual(bad.glyphs[0].name, "bigheart")
        self.assertEqual(bad.glyphs[0].a, [31, 1, 0, 0, 0, 0, 0, 0])
        self.assertEqual(len(bad.glyphs), 8)

    def test_live_tokens_keep_a_fixed_width(self):
        values = {"phone_chg": "chg", "net_down": "12.3M"}
        d = design(row1="P{phone_chg}|", row2="{net_down}|{net_up}|")
        f = st.render(d, 0, data=values.get)
        self.assertEqual(text(f, 0), "Pchg|" + " " * 11)
        self.assertEqual(text(f, 1), "12.3M|   --|" + " " * 4)      # net_up unknown: placeholder
        f = st.render(d, 0)                                         # no data at all
        self.assertEqual(text(f, 0), "P   |" + " " * 11)

    def test_battery_with_charging_bolt(self):
        """{phone_bat}: '76%' normally, bolt + '+76%' while charging, in 6 cells."""
        d = design(row1="P{phone_bat}|")                 # no icon named bolt, no icon in the text
        charging = st.render(d, 0, data={"phone_bat": st.BOLT + "+76%"}.get)
        self.assertEqual(charging.row(0)[:8], b"P\x17+76% |")             # bolt borrows the free slot 8
        self.assertEqual(charging.glyphs[7], tuple(st.PRESET_BY_NAME["bolt"].a))
        self.assertEqual(text(st.render(d, 0, data={"phone_bat": "76%"}.get), 0)[:8], "P76%   |")
        self.assertEqual(text(st.render(d, 0, data={"phone_bat": "100%"}.get), 0)[:8], "P100%  |")
        self.assertEqual(text(st.render(d, 0), 0)[:8], "P--%   |")       # unknown
        full = design(row1="{1}{2}{3}{4}{5}{6}{7}{8}{phone_bat}")          # every slot in use: '+' only
        self.assertEqual(st.render(full, 0, data={"phone_bat": st.BOLT + "+76%"}.get).row(0)[8:14], b"+76%  ")
        own = design(row1="{phone_bat}")
        own.glyphs[2] = st.Glyph("bolt", [1] * 8)                          # the user's own bolt drawing
        f = st.render(own, 0, data={"phone_bat": st.BOLT + "+5%"}.get)
        self.assertEqual(f.row(0)[:6], b"\x12+5%  ")
        self.assertEqual(f.glyphs[2], (1,) * 8)

    def test_currency_tokens(self):
        """{USD>EUR}: 1 dollar in euros, {100usd>eur}: 100 dollars; 6 cells, '--' while unknown."""
        asked = []

        def data(key):
            asked.append(key)
            return {"USD>EUR": "0.9203", "100USD>EUR": "92.026"}.get(key)

        f = st.render(design(row1="1USD={USD>EUR}EUR", row2="{100usd>eur}|{BTC>USD}|"), 0, data=data)
        self.assertEqual(text(f, 0), "1USD=0.9203EUR  ")
        self.assertEqual(text(f, 1), "92.026|--    |  ")
        self.assertEqual(set(asked), {"USD>EUR", "100USD>EUR", "BTC>USD"})
        self.assertEqual(st.parse_fx("0.5btc>usd"), (0.5, "BTC", "USD"))
        self.assertEqual(st.cell_count("{0.5BTC>USD}", st.default_glyphs()), 6)
        self.assertEqual(text(st.render(design(row1="{U>EUR}"), 0), 0).strip(), "{U>EUR}")   # not a currency

    def test_ensure_icon_takes_an_unused_slot(self):
        d = design(row1="{heart} {phone_bat}", row2="{8}")            # slots 1 and 8 are in the text
        self.assertEqual(st.ensure_icon(d, "battery"), 6)             # the last free one
        self.assertEqual((d.glyphs[6].name, d.glyphs[6].b), ("battery", None))   # still, not blinking
        self.assertEqual(st.ensure_icon(d, "battery"), 6)             # already there: unchanged
        self.assertEqual(st.ensure_icon(d, "down"), 5)
        full = design(row1="{1}{2}{3}{4}{5}{6}{7}{8}")
        self.assertIsNone(st.ensure_icon(full, "up"))

    def test_counter_uses_the_widest_values(self):
        glyphs = st.default_glyphs()
        self.assertEqual(st.cell_count("{phone_bat} {phone_chg}", glyphs), 10)
        self.assertEqual(st.cell_count("{net_down}{net_up}", glyphs), 10)

    def test_builtins_fit(self):
        for d in st.default_designs():
            for row in (d.row1, d.row2):
                with self.subTest(design=d.name, row=row):
                    self.assertLessEqual(st.cell_count(row, d.glyphs), st.COLS)
                    self.assertNotIn(ord("{"), st.cells(row, d.glyphs, NOW, st._sample_data))
        self.assertFalse({g.name for g in st.PRESETS} & set(st.LIVE_TOKENS))   # no icon/token clash

    def test_new_builtins_reach_saved_files_once(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "lcd_studio.json"
            # a file from the first version: the user deleted "Chomp", has no "builtins_seen"
            old = [d.to_json() for d in st.default_designs() if d.name in ("Hello", "Love note")]
            path.write_text(json.dumps({"current": "Hello", "designs": old}), encoding="utf-8")
            names = [d.name for d in st.load_designs(path)]
            self.assertEqual(names, ["Hello", "Love note", "Phone & PC", "Money"])   # Chomp stays deleted
            st.save_designs(path, [d for d in st.load_designs(path) if d.name != "Phone & PC"])
            self.assertEqual([d.name for d in st.load_designs(path)], ["Hello", "Love note", "Money"])

    def test_money_design(self):
        money = next(d for d in st.default_designs() if d.name == "Money")
        f = st.render(money, 10_000, data={"BTC>USD": "47,441", "USD>EUR": "0.9203"}.get)
        btc = st.GLYPH_BASE + [g.name for g in money.glyphs].index("btc")
        self.assertIn(bytes([btc]) + b" $47,441", f.row(0))
        self.assertIn(b"1USD=0.9203EUR", f.row(1))
        mine = design(row1="{heart}")
        self.assertEqual(mine.glyphs[st.ensure_icon(mine, "btc")].a, st.PRESET_BY_NAME["btc"].a)

    def test_saved_phone_design_drops_the_old_chg(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "lcd_studio.json"
            old = design(name="Phone & PC", row1="{battery} Phone {phone_bat} {phone_chg}", row2="x")
            st.save_designs(path, [old])
            self.assertEqual(st.load_designs(path)[0].row1, "{battery} Phone {phone_bat}")

    def test_storage(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "lcd_studio.json"
            self.assertEqual([d.name for d in st.load_designs(path)][:2], ["Hello", "Love note"])
            st.save_designs(path, [design(name="mine", row1="x")], current="mine")
            self.assertEqual([d.name for d in st.load_designs(path)], ["mine"])
            self.assertEqual(st.current_name(path), "mine")
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(st.load_designs(path)[0].name, "Hello")


# ------------------------------------------------------------- worker + fake Uno
class FakeUno:
    """Speaks firmware/news_ticker's protocol. old=True: firmware without the LCD Studio."""

    def __init__(self, old: bool = False):
        self.old = old
        self.out = b""
        self.log: list[bytes] = []
        self.cells = b" " * 32
        self.glyphs: dict[int, bytes] = {}
        self.backlight = True
        self.lock = threading.Lock()

    @property
    def in_waiting(self) -> int:
        return len(self.out)

    def write(self, data: bytes) -> None:
        for line in data.split(b"\n")[:-1]:
            with self.lock:
                self.log.append(line)
            reply = self._handle(line)
            if reply:
                self.reply(reply)

    def reply(self, line: str) -> None:
        with self.lock:
            self.out += line.encode() + b"\r\n"

    def _handle(self, line: bytes) -> str | None:
        cmd, arg = line[:1], line[1:]
        if cmd == b"P":
            return "PONG"
        if cmd in (b"M", b"S"):
            return "OK"
        if self.old:
            return None
        if cmd == b"F":
            self.cells = arg.ljust(32)[:32]
        elif cmd == b"G":
            self.glyphs[arg[0] - 0x30] = bytes.fromhex(arg[1:].decode())
        elif cmd == b"B":
            self.backlight = arg == b"1"
        else:
            return None
        return "OK"

    def readline(self) -> bytes:
        with self.lock:
            if b"\n" not in self.out:
                time.sleep(0.005)
                return b""
            line, self.out = self.out.split(b"\n", 1)
            return line + b"\n"

    def close(self) -> None:
        pass

    def commands(self) -> list[bytes]:
        with self.lock:
            return [c[:1] for c in self.log]


class StudioWorker(unittest.TestCase):
    def setUp(self):
        s = settings_mod.Section(settings_mod.DEFAULTS["lcd"])
        self.worker = lcd.LcdWorker(s, Path("unused.db"), threading.Event(), lcd.MessageSlot())
        self.uno = FakeUno()
        self.worker.display.ser = self.uno
        self.clock = [100.0]
        self.player = st.Player(design(row1="Hi {heart}", enter="appear"), clock=lambda: self.clock[0])

    def run_studio(self, seconds: float):
        thread = threading.Thread(target=self.worker._run_studio, daemon=True)
        thread.start()
        time.sleep(seconds)
        return thread

    def stop(self, thread):
        self.worker.studio = None
        thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_streams_icons_then_frame_then_only_changes(self):
        self.worker.studio = self.player
        thread = self.run_studio(0.2)
        self.assertEqual(self.uno.commands(), [b"G"] * 8 + [b"F", b"B"])
        self.assertEqual(self.uno.cells[:16], b"Hi \x10            ")
        self.assertEqual(self.uno.glyphs[0], bytes(st.PRESET_BY_NAME["heart"].a))

        self.clock[0] += 0.6                       # the heart switches drawing: one G, nothing else
        time.sleep(0.2)
        new = self.uno.commands()[10:]
        self.assertEqual(new, [b"G"])
        self.assertEqual(self.uno.glyphs[0], bytes(st.PRESET_BY_NAME["heart"].b))

        self.player.design = design(row1="Bye")    # live edit
        time.sleep(0.2)
        self.assertEqual(self.uno.cells[:3], b"Bye")
        self.stop(thread)

    def test_board_reset_resends_everything(self):
        self.worker.studio = self.player
        thread = self.run_studio(0.2)
        before = len(self.uno.commands())
        self.uno.reply("READY")
        time.sleep(0.3)
        self.assertEqual(self.uno.commands()[before:], [b"S"] + [b"G"] * 8 + [b"F", b"B"])
        self.stop(thread)

    def test_back_to_news_frees_the_lcd_even_without_headlines(self):
        self.worker.news = False                   # nothing to show afterwards
        self.worker.studio = self.player
        thread = threading.Thread(target=self.worker._feed, args=(None,), daemon=True)
        thread.start()
        time.sleep(0.2)
        self.worker.studio = None
        time.sleep(0.3)
        self.worker.stop.set()
        thread.join(2)
        self.assertEqual(self.uno.log[-1], b"M" + lcd.IDLE_TEXT.encode())

    def test_old_firmware_hands_the_lcd_back(self):
        self.uno.old = True
        self.worker.studio = self.player
        thread = threading.Thread(target=self.worker._run_studio, daemon=True)
        thread.start()
        thread.join(6)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(self.worker.studio)
        self.assertEqual(self.worker.studio_error, "old_firmware")


if __name__ == "__main__":
    unittest.main()
