"""Generate testdata/vectors.json: expected outputs computed by this (reference)
Python implementation, checked by both core/test_sources.py and the Android
unit tests, so the two ports can't drift apart.

    .venv\\Scripts\\python -m core.make_testdata            rebuild vectors from saved fixtures
    .venv\\Scripts\\python -m core.make_testdata --refresh  also re-download the fixtures
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import requests

from core import sources

TESTDATA = Path(__file__).resolve().parent.parent / "testdata"
FIXTURES = TESTDATA / "fixtures"

# Fixed inputs (independent of the live feeds.json, so editing it never breaks tests).
KEYWORDS = ["AI", "model", "LLM", "GPT", "Gemini", "Claude", "Llama", "Qwen", "DeepSeek", "Mistral",
            "open-source model", "GitHub", "VS Code", "Windows", "Linux", "Android", "Python", "Rust",
            "Copilot", "Nvidia", "NVIDIA", "GPU", "chip", "data center", "outage", "breach"]
COMPANIES = {
    "OpenAI": ["OpenAI", "ChatGPT", "GPT", "Sora", "Codex", "Sam Altman"],
    "Google": ["Google", "Gemini", "DeepMind", "Gemma", "Alphabet"],
    "Anthropic": ["Anthropic", "Claude"],
    "Meta": ["Meta", "Llama", "Facebook", "Instagram", "WhatsApp", "Zuckerberg"],
    "Nvidia": ["Nvidia", "NVIDIA", "CUDA", "GeForce", "Jensen Huang"],
    "Qwen": ["Qwen", "Alibaba"],
    "GLM": ["GLM", "Zhipu", "Z.ai"],
    "HN": [],
}
HN_SETTINGS = {"enabled": True, "min_points": 150, "keyword_min_points": 40, "tag_by_keywords": True}

URLS = [
    "https://example.com/a/b?id=3",
    "HTTPS://Example.COM/a/b/?utm_source=x&ref=hn&id=3#top",
    "https://EXAMPLE.com/a/b/?id=3&utm_medium=rss#x",
    "https://example.com/",
    "https://example.com",
    "https://example.com/search?q=hello+world&lang=en",
    "https://example.com/search?q=hello%20world",
    "https://example.com/p?x=a~b*c&y=%7E",
    "https://example.com/p?empty=&flag&ref=",
    "https://example.com/p?REF=1&Utm_Campaign=y&keep=1",
    "https://example.com/caf%C3%A9/?q=caf%C3%A9&r=%E2%9C%93",
    "https://example.com/p?a=1&a=2&b=%2F%3F%26",
    "https://user:pw@Example.com:8080/Path/To/?x=1",
    "https://example.com/p#only-fragment",
    "https://example.com/p?bad=%zz&ok=1",
    "http://news.ycombinator.com/item?id=46201234",
    "https://example.com/p?x=a b",
]
TITLES = [
    "Trump said the deal is off", "OpenAI ships a thing", "AI-powered search arrives", "New open models from Mistral",
    "Rust 2.0 released", "Iron rust in old pipes", "TSMC chips shortage", "Chipmaker earnings",
    "Major Azure outage hits Europe", "Data breaches up 20%", "NVIDIA earnings beat", "Qwen4 tops the leaderboard",
    "Kindle gets new fonts", "Claude 5 is out", "Show HN: my GPT4o wrapper", "metaprogramming in Rust",
    "Meta-analysis of sleep", "Z.ai releases GLM-5", "Thank You HN: Six Years of Mathematics",
    "Café owners adopt AI", "Été AI", "LLMs and GPUs", "The AI's new rules", "OpenAI's GPT-5.1 launch",
    "Windows 12 preview", "windows and doors", "VS Code 2.0", "an open-source model wins", "Data center boom",
    # match two companies: the first one in feeds.json order must win
    "Anthropic and OpenAI sign a joint statement", "Nvidia GPUs train Meta's Llama 5", "Gemini beats Qwen4",
    # titles that still look like HTML after XML decoding
    "Q&amp;A: building with Claude", "Amazon&#8217;s new chip", "Sues over <span class=\"b\">REDACTED</span> report",
]
HF_NAMES = ["Qwen4-35B-A3B", "Qwen4-35B-A3B-FP8", "GLM-5.3-BF16", "MiniMax-M3-MXFP8", "Llama-4-Scout-Original",
            "Qwen3-ASR-0.6B-hf", "Kimi-K3-Base", "Basely-7B", "model-GGUF", "model-gguf-q4", "Qwen2.5-7B-Instruct-AWQ",
            "fp8-research", "DeepSeek-V4.1-Flash-1017", "Mistral-7B-Instruct-v0.3", "Phi-4-mlx", "chat-4bit"]

FIXTURE_SOURCES = {
    "rss_techmeme.xml": "https://www.techmeme.com/feed.xml",
    "atom_verge.xml": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
    "rss_anthropic.xml": "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml",
    "atom_apple.xml": "https://www.apple.com/newsroom/rss-feed.rss",
}


def test_config() -> sources.Config:
    companies = {n: sources.Company(n, n[:4].upper(), "#000000", "company", tuple(k)) for n, k in COMPANIES.items()}
    patterns = [(n, sources.compile_keywords(k)) for n, k in COMPANIES.items() if k]
    return sources.Config(companies, [], HN_SETTINGS, sources.compile_keywords(KEYWORDS), patterns)


def refresh_fixtures() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for name, url in FIXTURE_SOURCES.items():
        (FIXTURES / name).write_bytes(requests.get(url, headers=sources.HTTP_HEADERS, timeout=30).content)
    hf = requests.get("https://huggingface.co/api/models", params=sources.hf_params("https://huggingface.co/Qwen"),
                      headers=sources.HTTP_HEADERS, timeout=30).json()
    (FIXTURES / "hf_qwen.json").write_text(json.dumps(hf, indent=1), encoding="utf-8")
    hn = requests.get(sources.HN_SEARCH_URL, params=sources.hn_params(HN_SETTINGS, int(time.time())),
                      headers=sources.HTTP_HEADERS, timeout=30).json()
    (FIXTURES / "hn_algolia.json").write_text(json.dumps(hn, indent=1), encoding="utf-8")


def entries_json(entries: list[sources.Entry]) -> list[dict]:
    return [{"title": e.title, "link": e.link, "guid": e.guid, "company": e.company,
             "published": sources.iso_utc(e.published) if e.published else None, "id": e.id} for e in entries]


def build() -> dict:
    config = test_config()
    patterns = config.news_patterns
    fixtures = {}
    for name in sorted(p.name for p in FIXTURES.iterdir()):
        data = (FIXTURES / name).read_bytes()
        if name.startswith(("rss_", "atom_")):
            fixtures[name] = entries_json(sources.parse_feed(data, "Fixture"))
        elif name.startswith("hf_"):
            fixtures[name] = entries_json(sources.parse_hf_models(json.loads(data), "Qwen"))
        elif name.startswith("hn_"):
            fixtures[name] = entries_json(sources.parse_hn(json.loads(data), config))
    return {
        "_readme": "Generated by core/make_testdata.py from the Python implementation. Do not edit by hand.",
        "keywords": KEYWORDS,
        "companies": [{"name": n, "keywords": k} for n, k in COMPANIES.items()],   # ordered: first match wins
        "clean_title": [{"raw": t, "clean": sources._clean(t)} for t in TITLES],
        "hackernews": HN_SETTINGS,
        "canonical_url": [{"url": u, "canonical": sources.canonical_url(u), "id": sources.item_id(u)} for u in URLS],
        "guid_ids": [{"link": "", "guid": g, "title": t, "id": sources.item_id("", g, t)}
                     for g, t in [("tag:abc", ""), (None, "Only a title"), ("hn:123", "x")]],
        "news_filter": [{"title": t, "match": sources.matches_any(t, patterns)} for t in TITLES],
        "hn_tags": [{"title": t, "company": config.tag_company(t)} for t in TITLES],
        "hf_variant": [{"name": n, "variant": bool(sources.HF_VARIANT.search(n))} for n in HF_NAMES],
        "fixtures": fixtures,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-download the fixture responses")
    args = ap.parse_args()
    if args.refresh or not FIXTURES.exists():
        refresh_fixtures()
    out = build()
    (TESTDATA / "vectors.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    counts = {k: len(v) for k, v in out["fixtures"].items()}
    print(f"wrote {TESTDATA / 'vectors.json'}: {len(out['canonical_url'])} urls, {len(TITLES)} titles, fixtures {counts}")


if __name__ == "__main__":
    main()
