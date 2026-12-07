"""Offline tests for the keyword rules and dedupe keys (no network).

    .venv\\Scripts\\python -m unittest discover -s core -t . -v     (from the repo root)

The Android port must pass the same cases.
"""

import unittest

from core import sources


class KeywordRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = sources.load_config()

    def test_news_filter(self):
        cases = {
            "Trump said the deal is off": False,        # 'AI' must not match inside 'said'
            "OpenAI ships a thing": False,              # ...or inside 'OpenAI'
            "AI-powered search arrives": True,
            "New open models from Mistral": True,       # plural
            "Rust 2.0 released": True,
            "Iron rust in old pipes": False,            # 'Rust' is case-sensitive
            "TSMC chips shortage": True,                # lowercase keyword: any case, plural
            "Chipmaker earnings": False,                # whole words only
            "Major Azure outage hits Europe": True,
            "Data breaches up 20%": True,               # 'es' plural
            "NVIDIA earnings beat": True,
            "Qwen4 tops the leaderboard": True,         # glued version number
            "Kindle gets new fonts": False,
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(sources.matches_any(title, self.config.news_patterns), expected)

    def test_hn_company_tags(self):
        cases = {
            "Claude 5 is out": "Anthropic",
            "Qwen4 runs on a phone": "Qwen",
            "Show HN: my GPT4o wrapper": "OpenAI",
            "metaprogramming in Rust": None,            # 'Meta' is case-sensitive
            "Thank You HN: Six Years of Mathematics": None,
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(self.config.tag_company(title), expected)


class DedupeKey(unittest.TestCase):
    def test_canonical_url(self):
        self.assertEqual(
            sources.canonical_url("HTTPS://Example.COM/a/b/?utm_source=x&ref=hn&id=3#top"),
            "https://example.com/a/b?id=3",
        )

    def test_same_article_same_id(self):
        self.assertEqual(
            sources.item_id("https://example.com/a/b?id=3"),
            sources.item_id("https://EXAMPLE.com/a/b/?id=3&utm_medium=rss#x"),
        )

    def test_known_sha1(self):
        # Fixed value so the Kotlin port can check it produces the same id.
        self.assertEqual(sources.item_id("https://example.com/a/b?id=3"), "72b24e6fac431d11fd1261c11b2cb8d9d17f4f2a")

    def test_guid_fallback(self):
        self.assertEqual(sources.item_id("", "tag:abc"), sources.item_id(None, "tag:abc"))
        self.assertNotEqual(sources.item_id("", "tag:abc"), sources.item_id("", "tag:xyz"))


if __name__ == "__main__":
    unittest.main()
