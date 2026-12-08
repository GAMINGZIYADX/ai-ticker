"""Live values for the LCD Studio's tokens: the PC's internet usage, the phone's battery
and currency exchange rates (bitcoin included).

Each source starts the first time one of its tokens is shown and then runs in a
background thread until the app stops; get() only reads memory, so the LCD and
the preview can call it 30 times a second.

  net_down / net_up    current download / upload rate of the PC, bits per second
                       (the busiest network adapter per direction, so a VPN's
                       virtual adapter and the real one are not counted twice)
  phone_bat / phone_chg  the phone's battery, published by the Android app to the
                       ntfy topic settings.phone.ntfy_topic and polled from here
  USD>EUR, 100USD>EUR, BTC>USD   a conversion (lcd_studio.parse_fx), from the rates at
                       settings.rates.url (Coinbase: 664 currencies and coins, no key),
                       fetched for each currency being shown every rates.poll_seconds
"""

from __future__ import annotations

import json
import logging
import threading
import time

import requests

from . import sources
from .lcd_studio import FX_CELLS, parse_fx

log = logging.getLogger("ticker.live")

NET_KEYS = ("net_down", "net_up")
PHONE_KEYS = ("phone_bat", "phone_chg")
BOLT = "⚡"   # = lcd_studio.BOLT


def format_bps(bps: float | None) -> str | None:
    """Bits per second in 5 cells: '  850k', '9.99M', '12.3M', ' 123M', '1.23G'."""
    if bps is None or bps < 0:
        return None
    k = bps / 1e3
    if round(k) < 1000:
        return f"{k:4.0f}k"
    m = bps / 1e6
    if round(m, 2) < 10:
        return f"{m:4.2f}M"
    if round(m, 1) < 100:
        return f"{m:4.1f}M"
    if round(m) < 1000:
        return f"{m:4.0f}M"
    return f"{min(bps / 1e9, 9.99):4.2f}G"


def format_amount(value: float | None, cells: int = FX_CELLS) -> str | None:
    """A price or exchange rate in at most 6 cells, as precise as fits:
    '0.9203', '10.167', '47,441', '482343', '7.63M', '2.1e-5'."""
    if value is None or value != value or value < 0:
        return None
    if value == 0:
        return "0"
    if value < 0.001:
        mantissa, exp = f"{value:.1e}".split("e")
        return f"{mantissa}e{int(exp)}"
    if value < 1000:
        for decimals in range(cells - len(str(int(value))) - 1, -1, -1):
            text = f"{value:.{decimals}f}"
            if len(text) <= cells:
                return text
    for text in (f"{value:,.0f}", f"{value:.0f}"):
        if len(text) <= cells:
            return text
    for scale, suffix in ((1e3, "k"), (1e6, "M"), (1e9, "G"), (1e12, "T")):
        x = value / scale
        for decimals in (2, 1, 0):
            text = f"{x:.{decimals}f}{suffix}"
            if len(text) <= cells and round(x, decimals) < 1000:
                return text
    return "huge"


def parse_rates(answer) -> dict[str, float]:
    """Coinbase's {"data": {"currency": "USD", "rates": {"EUR": "0.92", ...}}}
    (testdata/coinbase_rates.json), or a plain {"rates": {"EUR": 0.92}} -> {"EUR": 0.92, ...}."""
    if not isinstance(answer, dict):
        return {}
    body = answer["data"] if isinstance(answer.get("data"), dict) else answer
    rates = body.get("rates")
    out: dict[str, float] = {}
    for code, rate in (rates.items() if isinstance(rates, dict) else ()):
        try:
            value = float(rate)
        except (TypeError, ValueError):
            continue
        if value > 0:
            out[str(code).upper()] = value
    return out


def parse_phone(message: str) -> tuple[int, bool] | None:
    """The Android app's message: {"battery":76,"charging":true} (testdata/phone_battery.txt)."""
    try:
        d = json.loads(message)
        level = int(d["battery"])
        charging = bool(d.get("charging", False))
    except (ValueError, TypeError, KeyError):
        return None
    return (level, charging) if 0 <= level <= 100 else None


def parse_ntfy_poll(lines) -> list[dict]:
    """ntfy's /json?poll=1 answer (one JSON event per line) -> its message events, oldest first."""
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == "message":
            out.append(event)
    return out


def _psutil_counters():
    import psutil  # lazy: only needed when a speed token is shown
    return psutil.net_io_counters(pernic=True)


class LiveData:
    def __init__(self, settings, stop: threading.Event, *, counters=None, fetch=None,
                 rates_fetch=None, clock=time.time, monotonic=time.monotonic):
        self.s = settings
        self.stop = stop
        self._counters = counters or _psutil_counters
        self._fetch = fetch or self._ntfy_fetch
        self._clock = clock
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._started: set[str] = set()
        self.net: tuple[float, float] | None = None          # (down, up) bits per second
        self._net_prev: tuple[float, dict] | None = None
        self._rates: list[tuple[float, float]] = []
        self.phone: tuple[int, bool, float] | None = None     # (level, charging, server time)
        self._phone_since = "12h"                            # ntfy keeps messages ~12 h
        self.phone_error = ""
        self._rates_fetch = rates_fetch or self._http_rates
        self.fx: dict[str, tuple[dict[str, float], float]] = {}   # base -> (rates, wall time)
        self._fx_shown: dict[str, float] = {}                    # base -> last asked (monotonic)
        self._fx_tried: dict[str, float] = {}
        self._fx_errors: dict[str, str] = {}                     # base -> why it has no rates

    @property
    def phone_settings(self):
        return self.s.get("phone") or {}

    @property
    def rates_settings(self):
        return self.s.get("rates") or {}

    # ------------------------------------------------------------ reading
    def get(self, key: str) -> str | None:
        """The token's text, or None while unknown (the renderer shows a placeholder)."""
        if key in NET_KEYS:
            self._ensure("net")
            net = self.net
            return format_bps(net[0] if key == "net_down" else net[1]) if net else None
        if key in PHONE_KEYS:
            self._ensure("phone")
            phone = self.fresh_phone()
            if phone is None:
                return None
            level, charging = phone
            if key == "phone_bat":   # the LCD Studio draws BOLT as a lightning-bolt icon
                return f"{BOLT}+{level}%" if charging else f"{level}%"
            return "chg" if charging else "   "
        fx = parse_fx(key)
        if fx:
            value = self.convert(*fx)
            return format_amount(value) if value is not None else None
        return None

    def convert(self, amount: float, base: str, quote: str) -> float | None:
        """`amount` of `base` in `quote` (codes like USD, EUR, BTC), or None while unknown.
        Asking is what keeps `base` being fetched."""
        base, quote = base.upper(), quote.upper()
        self._ensure("rates")
        self._fx_shown[base] = self._monotonic()
        if base == quote:
            return float(amount)
        known = self.fx.get(base)
        if known is None:
            return None
        rates, at = known
        if self._clock() - at > float(self.rates_settings.get("stale_minutes", 30)) * 60:
            return None
        rate = rates.get(quote)
        return amount * rate if rate is not None else None

    def rates_problem(self, base: str) -> str:
        """Why `base` has no rates ("" if it has, or they are on their way)."""
        return self._fx_errors.get(base.upper(), "")

    def rates_status(self, base: str | None = None) -> str:
        """For a tooltip: how old the rates of `base` are or why it has none (no `base`:
        the newest rates, or the problem of a currency on screen)."""
        fx = dict(self.fx)   # a snapshot: the rates thread adds currencies
        if base:
            base = base.upper()
            bases, known = [base], [fx[base]] if base in fx else []
        else:
            recent = self._monotonic() - float(self.rates_settings.get("poll_seconds", 30))
            bases = [b for b, shown in sorted(dict(self._fx_shown).items()) if shown >= recent]
            known = list(fx.values())
        for b in bases:
            if self.rates_problem(b):
                return self.rates_problem(b)
        if not known:
            return "No exchange rates yet."
        minutes = max(0, int((self._clock() - max(at for _, at in known)) // 60))
        return f"Exchange rates updated {minutes} min ago."

    def fresh_phone(self) -> tuple[int, bool] | None:
        phone = self.phone
        if phone is None:
            return None
        stale = float(self.phone_settings.get("stale_minutes", 360)) * 60
        return phone[:2] if self._clock() - phone[2] <= stale else None

    def phone_status(self) -> str:
        """For a tooltip: what the PC last heard from the phone."""
        if self.phone is None:
            return self.phone_error or "No battery report from the phone yet."
        level, charging, at = self.phone
        minutes = max(0, int((self._clock() - at) // 60))
        return f"Phone: {level}%{' charging' if charging else ''}, reported {minutes} min ago."

    def _ensure(self, source: str) -> None:
        if source in self._started:
            return
        with self._lock:
            if source in self._started:
                return
            self._started.add(source)
        target = {"net": self._net_loop, "phone": self._phone_loop, "rates": self._rates_loop}[source]
        threading.Thread(target=target, name=f"live-{source}", daemon=True).start()

    # ---------------------------------------------------------- PC network
    def sample_net(self) -> None:
        """One measurement: rates since the previous sample, busiest adapter per direction."""
        now = self._monotonic()
        counters = {name: c for name, c in self._counters().items() if "loopback" not in name.lower()}
        prev = self._net_prev
        self._net_prev = (now, counters)
        if prev is None or now <= prev[0]:
            return
        dt = now - prev[0]
        down = up = 0.0
        for name, c in counters.items():
            old = prev[1].get(name)
            if old is None or c.bytes_recv < old.bytes_recv or c.bytes_sent < old.bytes_sent:
                continue   # new adapter or counter reset
            down = max(down, (c.bytes_recv - old.bytes_recv) * 8 / dt)
            up = max(up, (c.bytes_sent - old.bytes_sent) * 8 / dt)
        self._rates = (self._rates + [(down, up)])[-2:]       # smooth over 2 s
        self.net = (sum(r[0] for r in self._rates) / len(self._rates),
                    sum(r[1] for r in self._rates) / len(self._rates))

    def _net_loop(self) -> None:
        try:
            while True:
                self.sample_net()
                if self.stop.wait(1.0):
                    return
        except ImportError:
            log.warning("psutil is missing: internet speed tokens stay empty (pip install psutil)")
        except Exception:
            log.exception("internet speed measurement stopped")

    # -------------------------------------------------------- phone battery
    def _ntfy_fetch(self, since: str) -> list[str]:
        server = (self.s.get("ntfy") or {}).get("server", "https://ntfy.sh/").rstrip("/")
        topic = self.phone_settings.get("ntfy_topic", "")
        r = requests.get(f"{server}/{topic}/json", params={"poll": "1", "since": since},
                         headers=sources.HTTP_HEADERS, timeout=15)
        r.raise_for_status()
        return r.text.splitlines()

    def poll_phone(self) -> None:
        events = parse_ntfy_poll(self._fetch(self._phone_since))
        for event in events:
            parsed = parse_phone(str(event.get("message", "")))
            if parsed:
                at = float(event.get("time") or self._clock())
                if self.phone is None or at >= self.phone[2]:
                    self.phone = (parsed[0], parsed[1], at)
            if event.get("id"):
                self._phone_since = str(event["id"])
        self.phone_error = ""

    def _phone_loop(self) -> None:
        if not self.phone_settings.get("ntfy_topic"):
            self.phone_error = "No phone topic in config.json (phone.ntfy_topic)."
            return
        while True:
            try:
                self.poll_phone()
            except Exception as e:
                if not self.phone_error:
                    log.warning("phone battery: cannot reach ntfy (%s); retrying", e)
                self.phone_error = f"Cannot reach ntfy: {e}"
            if self.stop.wait(float(self.phone_settings.get("poll_seconds", 30))):
                return

    # ------------------------------------------------------------ currencies
    def _http_rates(self, base: str) -> dict[str, float]:
        url = self.rates_settings.get("url") or "https://api.coinbase.com/v2/exchange-rates?currency={base}"
        r = requests.get(url.format(base=base), headers=sources.HTTP_HEADERS, timeout=15)
        if r.status_code in (400, 404):   # Coinbase: "base currency not recognized"
            return {}
        r.raise_for_status()
        return parse_rates(r.json())

    def poll_rates(self) -> None:
        """Fetch the rates of each currency shown lately whose last try is poll_seconds old."""
        now = self._monotonic()
        poll = float(self.rates_settings.get("poll_seconds", 30))
        idle = float(self.rates_settings.get("idle_minutes", 5)) * 60
        for base, shown in sorted(dict(self._fx_shown).items()):
            tried = self._fx_tried.get(base)
            if now - shown > idle or (tried is not None and now - tried < poll):
                continue
            self._fx_tried[base] = now
            try:
                rates = self._rates_fetch(base)
            except Exception as e:
                if base not in self._fx_errors:
                    log.warning("exchange rates: cannot fetch %s (%s); retrying", base, e)
                self._fx_errors[base] = f"Cannot get exchange rates for {base}: {e}"
                continue
            if rates:
                self.fx[base] = (rates, self._clock())
                self._fx_errors.pop(base, None)
            else:
                self._fx_errors[base] = f"There are no exchange rates for {base}: check the code."

    def _rates_loop(self) -> None:
        while True:
            try:
                self.poll_rates()
            except Exception:
                log.exception("exchange rates")
            if self.stop.wait(1.0):
                return
