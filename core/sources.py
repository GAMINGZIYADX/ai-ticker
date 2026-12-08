"""Feed configuration (feeds.json), fetching, keyword rules and dedupe keys.

Shared by the poller (ticker.py) and the feed checker (verify_feeds.py).
The Android app ports canonical_url() / item_id() and the keyword rules exactly.
"""

from __future__ import annotations

import calendar
import hashlib
import html.entities
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import requests

CONFIG_PATH = Path(__file__).resolve().parent.parent / "feeds.json"   # repo root
HTTP_HEADERS = {"User-Agent": "ai-ticker/0.2"}
TIMEOUT = 30

NOTIFY_LEVELS = {"normal": 3, "quiet": 2, "none": None}  # ntfy priority; None = never notify

HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"
HN_ITEM_URL = "https://news.ycombinator.com/item?id="

# Hugging Face repos that are just re-packagings of a model already announced.
HF_VARIANT = re.compile(
    r"(?i)[-_.](fp8|fp4|nvfp4|mxfp8|mxfp4|bf16|fp16|int4|int8|gguf|awq|gptq|mlx|bnb|onnx"
    r"|w4a16|w8a8|4bit|8bit|hf|original)(?![a-z0-9])|-base$"
)


# ------------------------------------------------------------------- timestamps
def iso_utc(dt: datetime) -> str:
    """Storage format for all timestamps: UTC, second precision, 'Z' suffix (sorts as text)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


# ------------------------------------------------------------------ dedupe key
def canonical_url(url: str) -> str:
    """Lowercase scheme + host; drop fragment, utm_* and ref params, and the trailing slash."""
    parts = urlsplit(url.strip())
    query = urlencode([
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not (k.lower().startswith("utm_") or k.lower() == "ref")
    ])
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))


def item_id(link: str | None, guid: str | None = None, title: str = "") -> str:
    """SHA-1 of the canonical URL; falls back to the GUID (or title) when there is no link."""
    basis = canonical_url(link) if link else f"guid:{guid or title}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()


# --------------------------------------------------------------- keyword rules
def keyword_pattern(word: str) -> re.Pattern:
    """Whole word; may be followed by a plural (s/es) or a glued version number
    (Qwen4, GPT4o). Case-sensitive if the keyword has a capital letter."""
    flags = 0 if any(c.isupper() for c in word) else re.IGNORECASE
    return re.compile(r"(?<![\w-])" + re.escape(word) + r"(?:s|es|\d\w*)?(?!\w)", flags)


def compile_keywords(words) -> list[re.Pattern]:
    return [keyword_pattern(w) for w in words if w.strip()]


def matches_any(title: str, patterns: list[re.Pattern]) -> bool:
    return any(p.search(title) for p in patterns)


# ---------------------------------------------------------------------- config
@dataclass(frozen=True)
class Company:
    name: str
    short: str
    color: str
    category: str
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class Feed:
    company: str
    url: str
    type: str            # rss | hf_models | hn_algolia
    notify: int | None   # ntfy priority, None = never notify
    news_filter: bool = False
    official: bool = True
    name: str = ""       # source label shown next to headlines (defaults to the URL's host)
    notify_ai_only: bool = False   # notify_filter "ai_keywords": only AI headlines notify


@dataclass
class Config:
    companies: dict[str, Company]
    feeds: list[Feed]
    hn: dict
    news_patterns: list[re.Pattern] = field(default_factory=list)
    company_patterns: list[tuple[str, list[re.Pattern]]] = field(default_factory=list)
    ai_patterns: list[re.Pattern] = field(default_factory=list)

    def feed(self, feed_url: str) -> Feed | None:
        return next((f for f in self.feeds if f.url == feed_url), None)

    def level_for(self, feed_url: str) -> int | None:
        f = self.feed(feed_url)
        return f.notify if f else NOTIFY_LEVELS["normal"]

    def should_notify(self, company: str, title: str, feed_url: str) -> bool:
        """Whether a new item may notify at all (it always shows in the feed / LCD).
        Same rule as the Android app (FeedsConfig.shouldNotify)."""
        f = self.feed(feed_url)
        if f is None:
            return True
        if f.notify is None:
            return False
        ai_headline = matches_any(title, self.ai_patterns)
        if f.type == "hn_algolia" and company == "HN" and not self.hn.get("notify_untagged", True) and not ai_headline:
            return False
        if f.notify_ai_only and not ai_headline:
            return False
        return True

    def tag_company(self, title: str) -> str | None:
        for name, patterns in self.company_patterns:
            if matches_any(title, patterns):
                return name
        return None


def load_config(path: Path = CONFIG_PATH) -> Config:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))

    companies = {
        name: Company(name, c["short"], c["color"], c.get("category", "company"), tuple(c.get("keywords", [])))
        for name, c in raw["companies"].items()
    }
    feeds = []
    for f in raw["feeds"]:
        if f["company"] not in companies:
            raise ValueError(f"feeds.json: feed {f['url']} uses unknown company {f['company']!r}")
        if f.get("notify", "normal") not in NOTIFY_LEVELS:
            raise ValueError(f"feeds.json: feed {f['url']} has invalid notify {f.get('notify')!r}")
        feeds.append(Feed(
            company=f["company"],
            url=f["url"],
            type=f.get("type", "rss"),
            notify=NOTIFY_LEVELS[f.get("notify", "normal")],
            news_filter=f.get("filter") == "news_keywords",
            official=f.get("official", True),
            name=f.get("name") or urlsplit(f["url"]).netloc.removeprefix("www."),
            notify_ai_only=f.get("notify_filter") == "ai_keywords",
        ))

    hn = raw.get("hackernews", {})
    if hn.get("enabled", False):
        feeds.append(Feed("HN", HN_SEARCH_URL, "hn_algolia", NOTIFY_LEVELS[hn.get("notify", "normal")],
                          name=hn.get("name", "Hacker News")))

    groups = raw.get("news_filter", {}).get("keywords", {})
    news_words = [w for group in groups.values() for w in group]
    company_patterns = [(c.name, compile_keywords(c.keywords)) for c in companies.values() if c.keywords]
    return Config(companies, feeds, hn, compile_keywords(news_words), company_patterns,
                  compile_keywords(groups.get("ai", [])))


# --------------------------------------------------------------------- fetching
@dataclass
class Entry:
    title: str
    link: str
    guid: str | None
    published: datetime | None
    company: str          # usually the feed's company; HN stories get a keyword tag or "HN"

    @property
    def id(self) -> str:
        return item_id(self.link, self.guid, self.title)


_TAG = re.compile(r"<[^>]+>")
_CLOSE_TAG = re.compile(r"</(\w+)>")
_ENTITY_HINT = re.compile(r"&#?\w+;")
_ENTITY = re.compile(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


def _entity(m: re.Match) -> str:
    body = m.group(1)
    try:
        if body[:2] in ("#x", "#X"):
            cp = int(body[2:], 16)
        elif body[0] == "#":
            cp = int(body[1:])
        else:
            return html.entities.html5.get(body + ";", m.group(0))
    except ValueError:
        return m.group(0)
    if cp <= 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
        return m.group(0)
    return chr(cp)


def _clean(title: str) -> str:
    """Collapse whitespace. Titles that still look like HTML (feeds that double-escape,
    e.g. 'Amazon&#8217;s', or put markup in titles) get tags stripped and entities
    decoded. Same rule as the Android port (FeedParser.cleanTitle)."""
    title = title or ""
    if _CLOSE_TAG.search(title) or _ENTITY_HINT.search(title):
        title = _ENTITY.sub(_entity, _TAG.sub("", title))
    return re.sub(r"\s+", " ", title).strip()


def _struct_to_dt(t) -> datetime | None:
    return datetime.fromtimestamp(calendar.timegm(t), timezone.utc) if t else None


class Fetcher:
    """Fetches one feed into Entry objects. Keeps ETag/Last-Modified per RSS URL."""

    def __init__(self, config: Config):
        self.config = config
        self._validators: dict[str, tuple[str | None, str | None]] = {}

    def fetch(self, feed: Feed) -> list[Entry]:
        if feed.type == "rss":
            entries = self._rss(feed)
        elif feed.type == "hf_models":
            entries = self._hf_models(feed)
        elif feed.type == "hn_algolia":
            entries = self._hn(feed)
        else:
            raise ValueError(f"unknown feed type {feed.type!r}")
        if feed.news_filter:
            entries = [e for e in entries if matches_any(e.title, self.config.news_patterns)]
        return entries

    def _rss(self, feed: Feed) -> list[Entry]:
        headers = dict(HTTP_HEADERS)
        etag, modified = self._validators.get(feed.url, (None, None))
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified
        r = requests.get(feed.url, headers=headers, timeout=TIMEOUT)
        if r.status_code == 304:
            return []
        r.raise_for_status()
        entries = parse_feed(r.content, feed.company)
        self._validators[feed.url] = (r.headers.get("ETag"), r.headers.get("Last-Modified"))
        return entries

    def _hf_models(self, feed: Feed) -> list[Entry]:
        r = requests.get("https://huggingface.co/api/models", params=hf_params(feed.url),
                         headers=HTTP_HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        return parse_hf_models(r.json(), feed.company)

    def _hn(self, feed: Feed) -> list[Entry]:
        r = requests.get(HN_SEARCH_URL, params=hn_params(self.config.hn, int(time.time())),
                         headers=HTTP_HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        return parse_hn(r.json(), self.config)


# -------------------------------------------------------------- parsing (pure)
# Kept separate from the HTTP calls so saved responses can be replayed in tests
# (testdata/fixtures, shared with the Android port).

def parse_feed(content: bytes, company: str) -> list[Entry]:
    parsed = feedparser.parse(content)
    if not parsed.version:
        raise ValueError("response is not RSS/Atom")
    out = []
    for e in parsed.entries:
        title = _clean(e.get("title", ""))
        if not title:
            continue
        out.append(Entry(
            title=title,
            link=e.get("link") or "",
            guid=e.get("id"),
            published=_struct_to_dt(e.get("published_parsed") or e.get("updated_parsed")),
            company=company,
        ))
    return out


def hf_params(feed_url: str) -> dict:
    org = urlsplit(feed_url).path.strip("/")
    return {"author": org, "sort": "createdAt", "direction": -1, "limit": 20}


def parse_hf_models(models: list, company: str) -> list[Entry]:
    out = []
    for m in models:
        repo, created = m.get("id", ""), m.get("createdAt", "")
        name = repo.split("/", 1)[-1]
        if not name or HF_VARIANT.search(name):
            continue
        out.append(Entry(
            title=f"New model: {name}",
            link=f"https://huggingface.co/{repo}",
            guid=repo,
            published=datetime.fromisoformat(created.replace("Z", "+00:00")) if created else None,
            company=company,
        ))
    return out


def hn_params(hn: dict, now: int) -> dict:
    min_points = int(hn.get("min_points", 150))
    kw_points = int(hn.get("keyword_min_points", min_points))
    since = now - int(hn.get("lookback_hours", 48)) * 3600
    return {
        "tags": "story",
        "numericFilters": f"points>={min(min_points, kw_points)},created_at_i>{since}",
        "hitsPerPage": 1000,
        "attributesToRetrieve": "title,url,points,created_at_i",   # ~5x smaller response
        "attributesToHighlight": "none",
    }


def parse_hn(data: dict, config: Config) -> list[Entry]:
    hn = config.hn
    min_points = int(hn.get("min_points", 150))
    kw_points = int(hn.get("keyword_min_points", min_points))
    tag = hn.get("tag_by_keywords", True)
    out = []
    for h in data.get("hits", []):
        title = _clean(h.get("title", ""))
        if not title:
            continue
        points = h.get("points") or 0
        company = config.tag_company(title) if tag else None
        if points < min_points and not (company and points >= kw_points):
            continue
        created = h.get("created_at_i")
        out.append(Entry(
            title=title,
            link=h.get("url") or f"{HN_ITEM_URL}{h['objectID']}",
            guid=f"hn:{h['objectID']}",
            published=datetime.fromtimestamp(created, timezone.utc) if created else None,
            company=company or "HN",
        ))
    return out
