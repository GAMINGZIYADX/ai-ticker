"""Phone push via ntfy.sh (optional; settings.ntfy.enabled)."""

from __future__ import annotations

import logging

import requests

from . import sources

log = logging.getLogger("ticker.ntfy")


def push(ntfy, title: str, message: str, link: str | None = None, *, priority: int = 3,
         tags=("newspaper",)) -> bool:
    # JSON publishing keeps non-ASCII titles out of HTTP headers.
    body = {"topic": ntfy.topic, "title": title, "message": message, "tags": list(tags), "priority": priority}
    if link:
        body["click"] = link
    try:
        r = requests.post(ntfy.server, json=body, headers=sources.HTTP_HEADERS, timeout=15)
        r.raise_for_status()
        return True
    except requests.RequestException as e:
        log.warning("ntfy push failed: %s", e)
        return False
