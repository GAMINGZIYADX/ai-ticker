"""Live LCD Studio values: internet speed, the phone's battery, currencies (no network, no psutil).

    .venv\\Scripts\\python -m unittest core.test_live -v      (from the repo root)
"""

import json
import threading
import unittest
from collections import namedtuple

from core import live, make_testdata, settings as settings_mod

Counters = namedtuple("Counters", "bytes_sent bytes_recv")
PHONE_MESSAGE = (make_testdata.TESTDATA / "phone_battery.txt").read_text(encoding="utf-8").strip()
COINBASE_USD = json.loads((make_testdata.TESTDATA / "coinbase_rates.json").read_text(encoding="utf-8"))


def make(**kw):
    s = settings_mod.Section(settings_mod.DEFAULTS)
    data = live.LiveData(s, threading.Event(), **kw)
    data._started = {"net", "phone", "rates"}   # tests drive the sources by hand: no threads
    return data


class Formats(unittest.TestCase):
    def test_bps_is_always_five_cells(self):
        cases = {0: "   0k", 850e3: " 850k", 999.4e3: " 999k", 999.6e3: "1.00M", 9.994e6: "9.99M",
                 9.996e6: "10.0M", 12.34e6: "12.3M", 99.96e6: " 100M", 123.4e6: " 123M",
                 999.6e6: "1.00G", 2.5e9: "2.50G", 50e9: "9.99G"}
        for bps, text in cases.items():
            with self.subTest(bps=bps):
                self.assertEqual(live.format_bps(bps), text)
                self.assertEqual(len(text), 5)
        self.assertIsNone(live.format_bps(None))

    def test_amount_fits_six_cells(self):
        cases = {0.92026: "0.9203", 10.16716: "10.167", 160.7766: "160.78", 999.996: "1000.0",
                 47441.24: "47,441", 482342.7: "482343", 7627615.7: "7.63M", 15e9: "15.00G",
                 0.0012: "0.0012", 0.000021077: "2.1e-5", 0: "0", 1: "1.0000"}
        for value, text in cases.items():
            with self.subTest(value=value):
                self.assertEqual(live.format_amount(value), text)
        self.assertIsNone(live.format_amount(None))

    def test_phone_message(self):
        self.assertEqual(live.parse_phone(PHONE_MESSAGE), (76, True))   # what the Android app sends
        self.assertEqual(live.parse_phone('{"battery":5}'), (5, False))
        for bad in ("", "76", '{"battery":140}', '{"level":3}', "{broken"):
            self.assertIsNone(live.parse_phone(bad), bad)

    def test_ntfy_poll_lines(self):
        lines = ['{"id":"a1","time":100,"event":"open","topic":"t"}', "",
                 '{"id":"a2","time":110,"event":"message","topic":"t","message":"x"}', "garbage",
                 '{"id":"a3","time":120,"event":"keepalive","topic":"t"}']
        self.assertEqual([e["id"] for e in live.parse_ntfy_poll(lines)], ["a2"])


class Network(unittest.TestCase):
    def test_busiest_adapter_per_direction_not_the_sum(self):
        t = [0.0]
        snaps = [
            {"Wi-Fi": Counters(0, 0), "Tailscale": Counters(0, 0), "Loopback Pseudo-Interface 1": Counters(0, 0)},
            # 1 s later: VPN traffic shows on both adapters; loopback is huge but ignored
            {"Wi-Fi": Counters(130_000, 1_300_000), "Tailscale": Counters(125_000, 1_250_000),
             "Loopback Pseudo-Interface 1": Counters(9e9, 9e9)},
        ]
        data = make(counters=lambda: snaps.pop(0), monotonic=lambda: t[0])
        data.sample_net()
        self.assertIsNone(data.get("net_down"))            # one sample is not a rate yet
        t[0] = 1.0
        data.sample_net()
        self.assertEqual(data.net, (1_300_000 * 8, 130_000 * 8))
        self.assertEqual(data.get("net_down"), "10.4M")
        self.assertEqual(data.get("net_up"), "1.04M")

    def test_counter_reset_is_skipped(self):
        t = [0.0]
        snaps = [{"Ethernet": Counters(5000, 5000)}, {"Ethernet": Counters(10, 10)}]
        data = make(counters=lambda: snaps.pop(0), monotonic=lambda: t[0])
        data.sample_net()
        t[0] = 1.0
        data.sample_net()
        self.assertEqual(data.net, (0.0, 0.0))


class Phone(unittest.TestCase):
    def ntfy(self, *messages):
        """ntfy's poll answer: an open event, then one line per (server time, message)."""
        lines = ['{"id":"o","time":1,"event":"open","topic":"t"}']
        lines += [json.dumps({"id": f"m{i}", "time": at, "event": "message", "topic": "t", "message": m})
                  for i, (at, m) in enumerate(messages)]
        return lines

    def test_newest_report_wins_and_goes_stale(self):
        now = [10_000.0]
        sinces = []
        answers = [self.ntfy((9_000, '{"battery":40,"charging":false}'), (9_500, PHONE_MESSAGE)), []]

        def fetch(since):
            sinces.append(since)
            return answers.pop(0)

        data = make(fetch=fetch, clock=lambda: now[0])
        self.assertIsNone(data.get("phone_bat"))
        data.poll_phone()
        self.assertEqual((data.get("phone_bat"), data.get("phone_chg")), (live.BOLT + "+76%", "chg"))
        self.assertIn("76% charging, reported 8 min ago", data.phone_status())
        data.poll_phone()
        self.assertEqual(sinces, ["12h", "m1"])             # the next poll asks only for newer ones
        data.phone = (40, False, 9_500)                     # same report time, not charging
        self.assertEqual((data.get("phone_bat"), data.get("phone_chg")), ("40%", "   "))
        now[0] = 9_500 + 361 * 60                            # past stale_minutes (360)
        self.assertIsNone(data.get("phone_bat"))

    def test_bad_messages_are_ignored(self):
        data = make(fetch=lambda since: self.ntfy((50, "hello"), (60, '{"battery":"x"}')), clock=lambda: 100.0)
        data.poll_phone()
        self.assertIsNone(data.phone)

    def test_unknown_keys(self):
        self.assertIsNone(make().get("weather"))


class Currency(unittest.TestCase):
    def test_coinbase_answer(self):
        rates = live.parse_rates(COINBASE_USD)              # testdata: a real answer, trimmed
        self.assertEqual(rates["EUR"], 0.9202645347126423)
        self.assertEqual(rates["BTC"], 0.000021077320887)
        self.assertEqual(live.parse_rates({"result": "success", "rates": {"EUR": 0.92}}), {"EUR": 0.92})
        self.assertEqual(live.parse_rates({"errors": [{"id": "not_found"}]}), {})

    def test_each_currency_shown_is_fetched_then_refreshed_every_30_seconds(self):
        t, wall, asked = [0.0], [5_000.0], []
        tables = {"USD": live.parse_rates(COINBASE_USD), "BTC": {"USD": 47441.24, "EUR": 43686.0}}

        def fetch(base):
            asked.append(base)
            return tables[base]

        data = make(rates_fetch=fetch, monotonic=lambda: t[0], clock=lambda: wall[0])
        self.assertIsNone(data.get("USD>EUR"))              # shown, not fetched yet
        data.poll_rates()
        self.assertEqual(asked, ["USD"])
        self.assertEqual(data.get("USD>EUR"), "0.9203")
        self.assertEqual(data.get("100USD>MAD"), "1,017")
        self.assertEqual(data.get("USD>USD"), "1.0000")
        self.assertIsNone(data.get("USD>XYZ"))               # a code Coinbase doesn't know
        self.assertIsNone(data.get("BTC>USD"))
        t[0] = 1.0
        data.poll_rates()
        self.assertEqual(asked, ["USD", "BTC"])              # a new currency: fetched right away
        self.assertEqual(data.get("BTC>USD"), "47,441")
        self.assertEqual(data.convert(0.5, "btc", "eur"), 21843.0)
        t[0] = 15.0
        data.poll_rates()
        self.assertEqual(len(asked), 2)                      # not again before poll_seconds (30)
        t[0] = 31.0
        data.poll_rates()
        self.assertEqual(sorted(asked[2:]), ["BTC", "USD"])
        wall[0] += 31 * 60                                   # no fresh rates for stale_minutes (30)
        self.assertIsNone(data.get("USD>EUR"))
        t[0] = 31.0 + 6 * 60                                 # nothing showed them for idle_minutes (5)
        data.poll_rates()
        self.assertEqual(len(asked), 4)

    def test_fetch_error_is_reported(self):
        def fetch(base):
            raise OSError("offline")

        data = make(rates_fetch=fetch)
        data.get("USD>EUR")
        data.poll_rates()
        self.assertIsNone(data.get("USD>EUR"))
        self.assertIn("offline", data.rates_status())
        self.assertIn("offline", data.rates_problem("usd"))

    def test_unknown_code_is_reported_for_that_currency_only(self):
        data = make(rates_fetch=lambda base: {} if base == "XY" else {"EUR": 0.92})   # Coinbase: 400
        data.get("XY>EUR"), data.get("USD>EUR")
        data.poll_rates()
        self.assertIn("check the code", data.rates_problem("XY"))
        self.assertEqual(data.rates_problem("USD"), "")
        self.assertEqual(data.get("USD>EUR"), "0.9200")
        self.assertEqual(data.rates_status("usd"), "Exchange rates updated 0 min ago.")   # not XY's problem
        self.assertIn("check the code", data.rates_status("XY"))


if __name__ == "__main__":
    unittest.main()
