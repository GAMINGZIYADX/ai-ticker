"""Offline tests for keyword rules, dedupe keys and parsers (no network).

    .venv\\Scripts\\python -m unittest discover -s core -t . -v     (from the repo root)

Expected values come from testdata/vectors.json (see core/make_testdata.py); the
Android unit tests check the Kotlin port against the same file.
"""

import json
import unittest

from core import make_testdata, sources

VECTORS = json.loads((make_testdata.TESTDATA / "vectors.json").read_text(encoding="utf-8"))


class SharedVectors(unittest.TestCase):
    """The Python implementation still produces what vectors.json records."""

    @classmethod
    def setUpClass(cls):
        cls.config = make_testdata.test_config()

    def test_canonical_url_and_id(self):
        for case in VECTORS["canonical_url"]:
            with self.subTest(url=case["url"]):
                self.assertEqual(sources.canonical_url(case["url"]), case["canonical"])
                self.assertEqual(sources.item_id(case["url"]), case["id"])

    def test_guid_fallback(self):
        for case in VECTORS["guid_ids"]:
            self.assertEqual(sources.item_id(case["link"], case["guid"], case["title"]), case["id"])

    def test_news_filter(self):
        for case in VECTORS["news_filter"]:
            with self.subTest(title=case["title"]):
                self.assertEqual(sources.matches_any(case["title"], self.config.news_patterns), case["match"])

    def test_hn_tags(self):
        for case in VECTORS["hn_tags"]:
            with self.subTest(title=case["title"]):
                self.assertEqual(self.config.tag_company(case["title"]), case["company"])

    def test_clean_title(self):
        for case in VECTORS["clean_title"]:
            self.assertEqual(sources._clean(case["raw"]), case["clean"], case["raw"])

    def test_hf_variants(self):
        for case in VECTORS["hf_variant"]:
            self.assertEqual(bool(sources.HF_VARIANT.search(case["name"])), case["variant"], case["name"])

    def test_fixtures_parse_the_same(self):
        self.assertEqual(make_testdata.build()["fixtures"], VECTORS["fixtures"])


class KnownValues(unittest.TestCase):
    """Hand-checked anchors, so a wrong regeneration of vectors.json is noticed."""

    def test_known_sha1(self):
        self.assertEqual(sources.item_id("https://example.com/a/b?id=3"), "72b24e6fac431d11fd1261c11b2cb8d9d17f4f2a")

    def test_canonical_url(self):
        self.assertEqual(sources.canonical_url("HTTPS://Example.COM/a/b/?utm_source=x&ref=hn&id=3#top"),
                         "https://example.com/a/b?id=3")

    def test_word_rules(self):
        config = make_testdata.test_config()
        self.assertFalse(sources.matches_any("Trump said the deal is off", config.news_patterns))
        self.assertTrue(sources.matches_any("Qwen4 tops the leaderboard", config.news_patterns))
        self.assertEqual(config.tag_company("Claude 5 is out"), "Anthropic")


class LiveConfig(unittest.TestCase):
    def test_notify_rules_on_real_notifications(self):
        """testdata/notify_cases.json: the 22 notifications a phone got overnight on 2026-12-08
        (all of them notified under the old rules). Only the AI ones may notify now."""
        config = sources.load_config()
        cases = json.loads((make_testdata.TESTDATA / "notify_cases.json").read_text(encoding="utf-8"))
        for c in cases:
            with self.subTest(title=c["title"]):
                self.assertEqual(config.should_notify(c["company"], c["title"], c["feed_url"]), c["notify"])
        self.assertEqual(sum(c["notify"] for c in cases), 8)

    def test_feeds_json_loads(self):
        config = sources.load_config()
        self.assertGreater(len(config.feeds), 10)
        for feed in config.feeds:
            self.assertIn(feed.company, config.companies)


if __name__ == "__main__":
    unittest.main()
