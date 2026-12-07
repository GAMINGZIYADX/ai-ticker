"""Fetch every source in feeds.json and report whether it is alive and fresh.

    .venv\\Scripts\\python -m core.verify_feeds           check all feeds (run from the repo root)
    .venv\\Scripts\\python -m core.verify_feeds --titles  also print the newest titles

Exit code 1 if any feed is DEAD (error, not RSS/Atom, or no items).
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

from core import sources

STALE_DAYS = 60
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def check(fetcher: sources.Fetcher, feed: sources.Feed):
    started = time.monotonic()
    try:
        # fetch without the keyword filter to report how much the filter keeps
        unfiltered = sources.Feed(feed.company, feed.url, feed.type, feed.notify, False, feed.official, feed.name)
        entries = fetcher.fetch(unfiltered)
        kept = [e for e in entries if sources.matches_any(e.title, fetcher.config.news_patterns)] if feed.news_filter else entries
        return feed, entries, kept, None, time.monotonic() - started
    except (requests.RequestException, ValueError) as e:
        return feed, [], [], f"{type(e).__name__}: {e}"[:120], time.monotonic() - started


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--titles", action="store_true")
    args = ap.parse_args()

    config = sources.load_config()
    problems = 0
    for name, c in config.companies.items():
        if not HEX.match(c.color):
            print(f"CONFIG  company {name}: bad color {c.color!r}")
            problems += 1

    fetcher = sources.Fetcher(config)
    now = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda f: check(fetcher, f), config.feeds))

    print(f"{'STATUS':7} {'COMPANY':16} {'TYPE':10} {'ITEMS':>5} {'7D':>4} {'30D':>4} {'NEWEST':10} {'NOTIFY':6}  URL")
    dead = stale = 0
    for feed, entries, kept, err, secs in results:
        dates = [e.published for e in kept if e.published]
        newest = max(dates) if dates else None
        d7 = sum(1 for d in dates if (now - d).days < 7)
        d30 = sum(1 for d in dates if (now - d).days < 30)
        if err or not entries:
            status = "DEAD"
            dead += 1
        elif newest and (now - newest).days > STALE_DAYS:
            status = "STALE"
            stale += 1
        else:
            status = "OK"
        notify = {3: "normal", 2: "quiet", None: "none"}[feed.notify]
        count = f"{len(kept)}/{len(entries)}" if feed.news_filter else str(len(entries))
        flags = ("  [unofficial]" if not feed.official else "") + ("  [keyword filter]" if feed.news_filter else "")
        print(f"{status:7} {feed.company:16} {feed.type:10} {count:>5} {d7:>4} {d30:>4} "
              f"{newest.date().isoformat() if newest else '-':10} {notify:6}  {feed.url}{flags}")
        if err:
            print(f"        {err}")
        if args.titles:
            for e in kept[:3]:
                print(f"          {e.company}: {e.title[:90]}")

    print(f"\n{len(results)} sources: {len(results) - dead - stale} OK, {stale} stale (>{STALE_DAYS} days), {dead} dead; "
          f"{problems} config problems")
    return 1 if dead or problems else 0


if __name__ == "__main__":
    sys.exit(main())
