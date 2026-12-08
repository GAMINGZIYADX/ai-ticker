package com.gamingziyadx.aiticker.core

import org.json.JSONArray
import org.json.JSONObject
import org.xmlpull.v1.XmlPullParser
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException

data class Entry(
    val title: String,
    val link: String,
    val guid: String?,
    val published: Instant?,
    val company: String,
    val image: String? = null,   // article photo, Android only (not part of the PC parity checks)
) {
    val id: String get() = Urls.itemId(link, guid, title)
}

/** Storage format for all timestamps: UTC, second precision, 'Z' (same as core/sources.py iso_utc). */
object Iso {
    private val FMT = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'").withZone(ZoneOffset.UTC)
    fun format(t: Instant): String = FMT.format(t)
    fun parse(s: String): Instant = OffsetDateTime.parse(s.replace("Z", "+00:00")).toInstant()
}

/** Parses RSS 2.0 / RSS 1.0 (RDF) / Atom with any XmlPullParser (Android's in the app, kxml2 in tests). */
object FeedParser {
    private const val ATOM = "http://www.w3.org/2005/Atom"
    private const val DC = "http://purl.org/dc/elements/1.1/"
    private const val RSS1 = "http://purl.org/rss/1.0/"
    private const val MEDIA = "http://search.yahoo.com/mrss/"
    private const val CONTENT = "http://purl.org/rss/1.0/modules/content/"
    private val IMG = Regex("<img\\b[^>]*?\\bsrc\\s*=\\s*[\"']([^\"']+)[\"'][^>]*>", RegexOption.IGNORE_CASE)
    private val TINY = Regex("\\b(?:width|height)\\s*=\\s*[\"']?1[\"'\\s/>]", RegexOption.IGNORE_CASE)

    private class Raw {
        var image: String? = null       // media:content / media:thumbnail / image enclosure
        var htmlImage: String? = null   // first <img> in description / content
        var title: String? = null
        var titleType = "text"
        var link: String? = null
        var altLink: String? = null
        var guid: String? = null
        var guidIsPermaLink = true
        var published: String? = null
        var updated: String? = null
    }

    fun parse(parser: XmlPullParser, company: String): List<Entry> {
        parser.setFeature(XmlPullParser.FEATURE_PROCESS_NAMESPACES, true)
        var event = parser.next()
        while (event != XmlPullParser.START_TAG && event != XmlPullParser.END_DOCUMENT) event = parser.next()
        if (event == XmlPullParser.END_DOCUMENT) throw IllegalArgumentException("response is not RSS/Atom")
        val root = parser.name
        if (root != "rss" && root != "feed" && root != "RDF") throw IllegalArgumentException("response is not RSS/Atom ($root)")

        val out = mutableListOf<Entry>()
        while (true) {
            event = parser.next()
            if (event == XmlPullParser.END_DOCUMENT) break
            if (event != XmlPullParser.START_TAG) continue
            if (parser.name == "item" || (parser.name == "entry" && parser.namespace == ATOM)) {
                val raw = readItem(parser)
                toEntry(raw, company)?.let(out::add)
            }
        }
        return out
    }

    private fun isCore(ns: String) = ns.isEmpty() || ns == ATOM || ns == RSS1

    private fun readItem(parser: XmlPullParser): Raw {
        val raw = Raw()
        val depth = parser.depth
        while (true) {
            val event = parser.next()
            if (event == XmlPullParser.END_DOCUMENT) break
            if (event == XmlPullParser.END_TAG && parser.depth == depth) break
            // media:content / media:thumbnail can sit inside media:group, so accept them at any depth
            if (event == XmlPullParser.START_TAG && parser.namespace == MEDIA &&
                (parser.name == "content" || parser.name == "thumbnail")) {
                val url = parser.getAttributeValue(null, "url")
                val type = parser.getAttributeValue(null, "type").orEmpty()
                val medium = parser.getAttributeValue(null, "medium").orEmpty()
                val looksImage = parser.name == "thumbnail" || medium == "image" || type.startsWith("image/") ||
                    (medium.isEmpty() && type.isEmpty() && url?.substringBefore('?')?.lowercase()
                        ?.let { u -> listOf(".jpg", ".jpeg", ".png", ".webp", ".gif").any { u.endsWith(it) } } == true)
                if (raw.image == null && url != null && url.startsWith("http") && looksImage) raw.image = url
                continue
            }
            if (event != XmlPullParser.START_TAG || parser.depth != depth + 1) continue
            val name = parser.name
            val ns = parser.namespace ?: ""
            when {
                name == "group" && ns == MEDIA -> Unit   // read its children (handled above)
                name == "enclosure" && isCore(ns) -> {
                    val url = parser.getAttributeValue(null, "url")
                    if (raw.image == null && url != null && parser.getAttributeValue(null, "type").orEmpty().startsWith("image/")) {
                        raw.image = url
                    }
                    skip(parser)
                }
                (name == "description" && isCore(ns)) || (name == "encoded" && ns == CONTENT) ||
                    ((name == "content" || name == "summary") && ns == ATOM) -> {
                    val html = readText(parser)
                    if (raw.htmlImage == null) raw.htmlImage = firstImage(html)
                }
                name == "title" && isCore(ns) -> {
                    raw.titleType = parser.getAttributeValue(null, "type") ?: "text"
                    raw.title = readText(parser)
                }
                name == "link" && ns == ATOM -> {
                    val href = parser.getAttributeValue(null, "href")
                    val rel = parser.getAttributeValue(null, "rel") ?: "alternate"
                    if (rel == "enclosure" && href != null && raw.image == null &&
                        parser.getAttributeValue(null, "type").orEmpty().startsWith("image/")) raw.image = href
                    if (href != null && rel == "alternate" && raw.link == null) raw.link = href
                    else if (href != null && raw.altLink == null) raw.altLink = href
                    skip(parser)
                }
                name == "link" && isCore(ns) -> raw.link = readText(parser).trim()
                name == "guid" && isCore(ns) -> {
                    raw.guidIsPermaLink = parser.getAttributeValue(null, "isPermaLink")?.lowercase() != "false"
                    raw.guid = readText(parser).trim()
                }
                name == "id" && ns == ATOM -> raw.guid = readText(parser).trim()
                (name == "pubDate" && isCore(ns)) || (name == "published" && ns == ATOM) ->
                    raw.published = readText(parser).trim()
                (name == "updated" && ns == ATOM) || (name == "date" && ns == DC) ->
                    raw.updated = raw.updated ?: readText(parser).trim()
                else -> skip(parser)
            }
        }
        return raw
    }

    private fun toEntry(raw: Raw, company: String): Entry? {
        val title = cleanTitle(raw.title ?: "", raw.titleType)
        if (title.isEmpty()) return null
        var link = raw.link?.takeIf { it.isNotEmpty() }
        if (link == null && raw.guid != null && raw.guidIsPermaLink && raw.guid!!.startsWith("http")) link = raw.guid
        if (link == null) link = raw.altLink
        return Entry(
            title = title,
            link = link ?: "",
            guid = raw.guid?.takeIf { it.isNotEmpty() },
            published = Dates.parse(raw.published) ?: Dates.parse(raw.updated),
            company = company,
            image = (raw.image ?: raw.htmlImage)?.let { Html.decode(it.trim()) },
        )
    }

    /** First real <img> in an HTML snippet (skips 1x1 tracking pixels). */
    fun firstImage(html: String): String? {
        if ("<img" !in html && "<IMG" !in html) return null
        return IMG.findAll(html)
            .filterNot { TINY.containsMatchIn(it.value) }
            .map { it.groupValues[1] }
            .firstOrNull { it.startsWith("http") }
    }

    /** Text content of the current element, including the text of nested elements (xhtml titles). */
    private fun readText(parser: XmlPullParser): String {
        val sb = StringBuilder()
        val depth = parser.depth
        while (true) {
            val event = parser.next()
            if (event == XmlPullParser.END_DOCUMENT) break
            if (event == XmlPullParser.END_TAG && parser.depth == depth) break
            if (event == XmlPullParser.TEXT || event == XmlPullParser.CDSECT || event == XmlPullParser.ENTITY_REF) {
                sb.append(parser.text ?: "")
            }
        }
        return sb.toString()
    }

    private fun skip(parser: XmlPullParser) {
        var level = 1
        while (level > 0) {
            when (parser.next()) {
                XmlPullParser.START_TAG -> level++
                XmlPullParser.END_TAG -> level--
                XmlPullParser.END_DOCUMENT -> return
            }
        }
    }

    /** Titles: whitespace collapsed; titles that still look like HTML (double-escaped entities,
     *  markup) get tags stripped and entities decoded. Same rule as core/sources.py _clean(). */
    @Suppress("UNUSED_PARAMETER")
    fun cleanTitle(text: String, type: String = "text"): String {
        var t = text
        if (looksLikeHtml(t)) {
            t = Html.decode(t.replace(TAG, ""))
        }
        return t.replace(WS, " ").trim()
    }

    private val TAG = Regex("<[^>]+>")
    private val WS = Regex("[\\s\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\u001c-\\u001f\\u0085]+")
    private val CLOSE_TAG = Regex("</(\\w+)>")
    private val ENTITY = Regex("&#?\\w+;")

    private fun looksLikeHtml(s: String) = CLOSE_TAG.containsMatchIn(s) || ENTITY.containsMatchIn(s)
}

/** Feed date formats: RFC 822 (RSS) and ISO 8601 (Atom, dc:date). Unparseable -> null. */
object Dates {
    private val RFC822 = Regex(
        "^(?:[A-Za-z]{2,9},?\\s*)?(\\d{1,2})\\s+([A-Za-z]{3})[A-Za-z]*\\.?\\s+(\\d{2,4})\\s+" +
            "(\\d{1,2}):(\\d{2})(?::(\\d{2}))?(?:\\.\\d+)?\\s*([A-Za-z]+|[+-]\\d{2}:?\\d{2})?\\s*$"
    )
    private val MONTHS = listOf("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
    private val ZONES = mapOf(
        "UT" to 0, "UTC" to 0, "GMT" to 0, "Z" to 0,
        "EST" to -5, "EDT" to -4, "CST" to -6, "CDT" to -5, "MST" to -7, "MDT" to -6, "PST" to -8, "PDT" to -7,
    )

    fun parse(text: String?): Instant? {
        val s = text?.trim().orEmpty()
        if (s.isEmpty()) return null
        return rfc822(s) ?: iso8601(s)
    }

    private fun rfc822(s: String): Instant? {
        val m = RFC822.matchEntire(s) ?: return null
        val (day, mon, yearS, hh, mm, ss, zone) = m.destructured
        val month = MONTHS.indexOf(mon.lowercase()) + 1
        if (month == 0) return null
        var year = yearS.toInt()
        if (yearS.length == 2) year += if (year > 90) 1900 else 2000
        val offsetSeconds = when {
            zone.isEmpty() -> 0
            zone[0] == '+' || zone[0] == '-' -> {
                val digits = zone.substring(1).replace(":", "")
                val sign = if (zone[0] == '-') -1 else 1
                sign * (digits.substring(0, 2).toInt() * 3600 + digits.substring(2, 4).toInt() * 60)
            }
            else -> (ZONES[zone.uppercase()] ?: 0) * 3600
        }
        return try {
            LocalDateTime.of(year, month, day.toInt(), hh.toInt(), mm.toInt(), ss.ifEmpty { "0" }.toInt())
                .toInstant(ZoneOffset.ofTotalSeconds(offsetSeconds))
        } catch (e: Exception) {
            null
        }
    }

    private fun iso8601(s: String): Instant? {
        val t = s.replace(' ', 'T')
        return try {
            OffsetDateTime.parse(t.replace(Regex("Z$"), "+00:00")).toInstant()
        } catch (e: DateTimeParseException) {
            try {
                LocalDateTime.parse(t).toInstant(ZoneOffset.UTC)
            } catch (e: DateTimeParseException) {
                try {
                    LocalDate.parse(t.take(10)).atStartOfDay().toInstant(ZoneOffset.UTC)
                } catch (e: DateTimeParseException) {
                    null
                }
            }
        }
    }
}

/** Hugging Face model list and Hacker News (Algolia) JSON. */
object ApiParsers {
    const val HN_ITEM_URL = "https://news.ycombinator.com/item?id="

    fun hfUrl(feedUrl: String): String {
        val org = Urls.urlsplit(feedUrl).path.trim('/')
        return "https://huggingface.co/api/models?author=${Urls.quotePlus(org)}&sort=createdAt&direction=-1&limit=20"
    }

    fun parseHfModels(models: JSONArray, company: String): List<Entry> {
        val out = mutableListOf<Entry>()
        for (i in 0 until models.length()) {
            val m = models.getJSONObject(i)
            val repo = m.optString("id")
            val created = m.optString("createdAt")
            val name = repo.substringAfter('/', repo)
            if (name.isEmpty() || Keywords.HF_VARIANT.containsMatchIn(name)) continue
            out += Entry(
                title = "New model: $name",
                link = "https://huggingface.co/$repo",
                guid = repo,
                published = created.takeIf { it.isNotEmpty() }?.let { Iso.parse(it) },
                company = company,
                image = "https://cdn-thumbnails.huggingface.co/social-thumbnails/models/$repo.png",
            )
        }
        return out
    }

    fun hnUrl(hn: HnSettings, nowEpochSeconds: Long): String {
        val since = nowEpochSeconds - hn.lookbackHours * 3600L
        val filters = "points>=${minOf(hn.minPoints, hn.keywordMinPoints)},created_at_i>$since"
        return FeedsConfig.HN_SEARCH_URL + "?tags=story&numericFilters=" + Urls.quotePlus(filters) +
            "&hitsPerPage=1000&attributesToRetrieve=" + Urls.quotePlus("title,url,points,created_at_i") +
            "&attributesToHighlight=none"
    }

    fun parseHn(data: JSONObject, config: FeedsConfig): List<Entry> {
        val hn = config.hn
        val hits = data.optJSONArray("hits") ?: return emptyList()
        val out = mutableListOf<Entry>()
        for (i in 0 until hits.length()) {
            val h = hits.getJSONObject(i)
            val title = FeedParser.cleanTitle(h.optString("title"), "plain")
            if (title.isEmpty()) continue
            val points = h.optInt("points", 0)
            val company = if (hn.tagByKeywords) config.tagCompany(title) else null
            if (points < hn.minPoints && !(company != null && points >= hn.keywordMinPoints)) continue
            val created = if (h.has("created_at_i") && !h.isNull("created_at_i")) h.getLong("created_at_i") else null
            val url = h.optString("url").takeIf { it.isNotEmpty() && !h.isNull("url") }
            out += Entry(
                title = title,
                link = url ?: (HN_ITEM_URL + h.getString("objectID")),
                guid = "hn:" + h.getString("objectID"),
                published = created?.let { Instant.ofEpochSecond(it) },
                company = company ?: "HN",
            )
        }
        return out
    }
}
