package com.gamingziyadx.aiticker.core

import org.json.JSONObject
import java.util.regex.Pattern

/** Port of core/sources.py keyword rules. */
object Keywords {
    // Python's Unicode \w and \d, spelled out: Android's ICU regex engine and the JVM
    // (used by unit tests) disagree on \w and on inline flags, explicit classes don't.
    private const val W = "[\\p{L}\\p{N}_]"
    private const val D = "\\p{Nd}"

    /** Whole word; may be followed by a plural (s/es) or a glued version number (Qwen4, GPT4o).
     *  Case-sensitive if the keyword has a capital letter. */
    fun pattern(word: String): Regex {
        val flags = if (word.none { it.isUpperCase() }) Pattern.CASE_INSENSITIVE or Pattern.UNICODE_CASE else 0
        val src = "(?<![\\p{L}\\p{N}_-])" + Pattern.quote(word) + "(?:s|es|$D$W*)?(?!$W)"
        return Pattern.compile(src, flags).toRegex()
    }

    fun compile(words: Iterable<String>): List<Regex> = words.filter { it.isNotBlank() }.map(::pattern)

    fun matchesAny(title: String, patterns: List<Regex>): Boolean = patterns.any { it.containsMatchIn(title) }

    /** Hugging Face repos that are just re-packagings of a model already announced. */
    val HF_VARIANT = Regex(
        "(?i)[-_.](fp8|fp4|nvfp4|mxfp8|mxfp4|bf16|fp16|int4|int8|gguf|awq|gptq|mlx|bnb|onnx" +
            "|w4a16|w8a8|4bit|8bit|hf|original)(?![a-z0-9])|-base$"
    )
}

/** ntfy-style notification level of a feed. */
enum class NotifyLevel { NORMAL, QUIET, NONE;
    companion object {
        fun of(s: String?) = when (s ?: "normal") {
            "normal" -> NORMAL
            "quiet" -> QUIET
            "none" -> NONE
            else -> throw IllegalArgumentException("invalid notify level $s")
        }
    }
}

data class Company(val name: String, val short: String, val color: Long, val category: String, val keywords: List<String>)

data class Feed(
    val company: String,
    val url: String,
    val type: String,          // rss | hf_models | hn_algolia
    val notify: NotifyLevel,
    val newsFilter: Boolean = false,
    val official: Boolean = true,
    val name: String = "",
    val notifyAiOnly: Boolean = false,   // notify_filter "ai_keywords": only AI headlines notify
)

data class HnSettings(
    val enabled: Boolean,
    val minPoints: Int,
    val keywordMinPoints: Int,
    val tagByKeywords: Boolean,
    val lookbackHours: Int,
    val notify: NotifyLevel,
    val name: String,
    val notifyUntagged: Boolean = true,  // false: plain HN stories (no company tag) notify only if about AI
)

/** feeds.json, the single source of truth shared with the PC app. */
class FeedsConfig(
    val companies: Map<String, Company>,
    val feeds: List<Feed>,
    val hn: HnSettings,
    newsKeywords: List<String>,
    aiKeywords: List<String> = emptyList(),
) {
    val newsPatterns: List<Regex> = Keywords.compile(newsKeywords)
    val aiPatterns: List<Regex> = Keywords.compile(aiKeywords)

    /** Whether a new item may notify at all (it always shows in the feed). Same rule as core/sources.py. */
    fun shouldNotify(company: String, title: String, feedUrl: String): Boolean {
        val feed = feed(feedUrl) ?: return true
        if (feed.notify == NotifyLevel.NONE) return false
        val aiHeadline = Keywords.matchesAny(title, aiPatterns)
        if (feed.type == "hn_algolia" && company == "HN" && !hn.notifyUntagged && !aiHeadline) return false
        if (feed.notifyAiOnly && !aiHeadline) return false
        return true
    }
    private val companyPatterns: List<Pair<String, List<Regex>>> =
        companies.values.filter { it.keywords.isNotEmpty() }.map { it.name to Keywords.compile(it.keywords) }

    fun tagCompany(title: String): String? =
        companyPatterns.firstOrNull { (_, patterns) -> Keywords.matchesAny(title, patterns) }?.first

    fun feed(url: String): Feed? = feeds.firstOrNull { it.url == url }

    companion object {
        const val HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"

        fun parse(json: String, hnOverride: (HnSettings) -> HnSettings = { it }): FeedsConfig {
            val root = JSONObject(json)
            val companiesJson = root.getJSONObject("companies")
            val companies = linkedMapOf<String, Company>()
            for (name in companiesJson.keys()) {
                val c = companiesJson.getJSONObject(name)
                val kw = c.optJSONArray("keywords")
                companies[name] = Company(
                    name = name,
                    short = c.getString("short"),
                    color = parseColor(c.getString("color")),
                    category = c.optString("category", "company"),
                    keywords = (0 until (kw?.length() ?: 0)).map { kw!!.getString(it) },
                )
            }
            val feeds = mutableListOf<Feed>()
            val feedsJson = root.getJSONArray("feeds")
            for (i in 0 until feedsJson.length()) {
                val f = feedsJson.getJSONObject(i)
                val company = f.getString("company")
                require(company in companies) { "feeds.json: feed ${f.getString("url")} uses unknown company $company" }
                val url = f.getString("url")
                feeds += Feed(
                    company = company,
                    url = url,
                    type = f.optString("type", "rss"),
                    notify = NotifyLevel.of(f.optString("notify", "normal")),
                    newsFilter = f.optString("filter") == "news_keywords",
                    official = f.optBoolean("official", true),
                    name = f.optString("name").ifEmpty { Urls.urlsplit(url).netloc.removePrefix("www.") },
                    notifyAiOnly = f.optString("notify_filter") == "ai_keywords",
                )
            }
            val h = root.optJSONObject("hackernews") ?: JSONObject()
            val minPoints = h.optInt("min_points", 150)
            val hn = hnOverride(HnSettings(
                enabled = h.optBoolean("enabled", false),
                minPoints = minPoints,
                keywordMinPoints = h.optInt("keyword_min_points", minPoints),
                tagByKeywords = h.optBoolean("tag_by_keywords", true),
                lookbackHours = h.optInt("lookback_hours", 48),
                notify = NotifyLevel.of(h.optString("notify", "normal")),
                name = h.optString("name", "Hacker News"),
                notifyUntagged = h.optBoolean("notify_untagged", true),
            ))
            if (hn.enabled) feeds += Feed("HN", HN_SEARCH_URL, "hn_algolia", hn.notify, name = hn.name)

            val words = mutableListOf<String>()
            val aiWords = mutableListOf<String>()
            root.optJSONObject("news_filter")?.optJSONObject("keywords")?.let { groups ->
                for (g in groups.keys()) {
                    val arr = groups.getJSONArray(g)
                    for (i in 0 until arr.length()) {
                        words += arr.getString(i)
                        if (g == "ai") aiWords += arr.getString(i)
                    }
                }
            }
            return FeedsConfig(companies, feeds, hn, words, aiWords)
        }

        private fun parseColor(hex: String): Long = 0xFF000000L or hex.removePrefix("#").toLong(16)
    }
}
