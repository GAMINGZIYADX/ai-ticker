package com.gamingziyadx.aiticker.core

import java.io.ByteArrayOutputStream
import java.security.MessageDigest

/**
 * Exact port of core/sources.py canonical_url() / item_id(), including the
 * behavior of Python's urlsplit, parse_qsl(keep_blank_values=True), unquote
 * and urlencode/quote_plus. Checked against testdata/vectors.json.
 */
object Urls {
    private const val SCHEME_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-."
    private const val ALWAYS_SAFE = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-~"
    private val HEX = "0123456789ABCDEF".toCharArray()

    data class Split(val scheme: String, val netloc: String, val path: String, val query: String, val fragment: String)

    /** urllib.parse.urlsplit */
    fun urlsplit(input: String): Split {
        var url = input.filterNot { it == '\t' || it == '\r' || it == '\n' }.trimStart { it <= ' ' }
        var scheme = ""
        val colon = url.indexOf(':')
        if (colon > 0 && url[0].isAsciiLetter() && url.substring(0, colon).all { it in SCHEME_CHARS }) {
            scheme = url.substring(0, colon).lowercase()
            url = url.substring(colon + 1)
        }
        var netloc = ""
        if (url.startsWith("//")) {
            var end = url.length
            for (c in charArrayOf('/', '?', '#')) {
                val i = url.indexOf(c, 2)
                if (i >= 0 && i < end) end = i
            }
            netloc = url.substring(2, end)
            url = url.substring(end)
        }
        var fragment = ""
        val hash = url.indexOf('#')
        if (hash >= 0) {
            fragment = url.substring(hash + 1)
            url = url.substring(0, hash)
        }
        var query = ""
        val q = url.indexOf('?')
        if (q >= 0) {
            query = url.substring(q + 1)
            url = url.substring(0, q)
        }
        return Split(scheme, netloc, url, query, fragment)
    }

    /** urllib.parse.urlunsplit (for the URLs we produce: with a netloc) */
    fun urlunsplit(s: Split): String {
        var url = s.path
        if (s.netloc.isNotEmpty()) {
            if (url.isNotEmpty() && !url.startsWith("/")) url = "/$url"
            url = "//" + s.netloc + url
        } else if (url.startsWith("//")) {
            url = "//$url"
        }
        if (s.scheme.isNotEmpty()) url = s.scheme + ":" + url
        if (s.query.isNotEmpty()) url = url + "?" + s.query
        if (s.fragment.isNotEmpty()) url = url + "#" + s.fragment
        return url
    }

    /** urllib.parse.parse_qsl(qs, keep_blank_values=True) */
    fun parseQsl(qs: String): List<Pair<String, String>> {
        val out = mutableListOf<Pair<String, String>>()
        for (part in qs.split('&')) {
            if (part.isEmpty()) continue
            val eq = part.indexOf('=')
            val (k, v) = if (eq >= 0) part.substring(0, eq) to part.substring(eq + 1) else part to ""
            out += unquote(k.replace('+', ' ')) to unquote(v.replace('+', ' '))
        }
        return out
    }

    /** urllib.parse.unquote (utf-8, errors='replace') */
    fun unquote(s: String): String {
        if ('%' !in s) return s
        val sb = StringBuilder()
        var i = 0
        while (i < s.length) {
            if (s[i].code < 0x80) {
                var j = i
                while (j < s.length && s[j].code < 0x80) j++
                sb.append(unquoteAsciiRun(s.substring(i, j)))
                i = j
            } else {
                sb.append(s[i])
                i++
            }
        }
        return sb.toString()
    }

    private fun unquoteAsciiRun(run: String): String {
        val bytes = ByteArrayOutputStream()
        var k = 0
        while (k < run.length) {
            val c = run[k]
            if (c == '%' && k + 2 < run.length && isHex(run[k + 1]) && isHex(run[k + 2])) {
                bytes.write(run.substring(k + 1, k + 3).toInt(16))
                k += 3
            } else {
                bytes.write(c.code)
                k++
            }
        }
        return String(bytes.toByteArray(), Charsets.UTF_8)
    }

    private fun isHex(c: Char) = c in '0'..'9' || c in 'a'..'f' || c in 'A'..'F'
    private fun Char.isAsciiLetter() = this in 'a'..'z' || this in 'A'..'Z'

    /** urllib.parse.quote(s, safe) */
    fun quote(s: String, safe: String = "/"): String {
        val sb = StringBuilder()
        for (b in s.toByteArray(Charsets.UTF_8)) {
            val c = (b.toInt() and 0xFF)
            if (c < 0x80 && (c.toChar() in ALWAYS_SAFE || c.toChar() in safe)) {
                sb.append(c.toChar())
            } else {
                sb.append('%').append(HEX[c shr 4]).append(HEX[c and 0xF])
            }
        }
        return sb.toString()
    }

    /** urllib.parse.quote_plus(s, safe='') */
    fun quotePlus(s: String): String =
        if (' ' in s) quote(s, " ").replace(' ', '+') else quote(s, "")

    /** urllib.parse.urlencode(pairs) */
    fun urlencode(pairs: List<Pair<String, String>>): String =
        pairs.joinToString("&") { (k, v) -> quotePlus(k) + "=" + quotePlus(v) }

    /** Lowercase scheme + host; drop fragment, utm_* and ref params, and the trailing slash. */
    fun canonicalUrl(url: String): String {
        val parts = urlsplit(url.trim())
        val query = urlencode(parseQsl(parts.query).filterNot { (k, _) ->
            val key = k.lowercase()
            key.startsWith("utm_") || key == "ref"
        })
        val path = parts.path.trimEnd('/')
        return urlunsplit(Split(parts.scheme.lowercase(), parts.netloc.lowercase(), path, query, ""))
    }

    /** SHA-1 of the canonical URL; falls back to the GUID (or title) when there is no link. */
    fun itemId(link: String?, guid: String? = null, title: String = ""): String {
        val basis = if (!link.isNullOrEmpty()) canonicalUrl(link) else "guid:" + (guid?.takeIf { it.isNotEmpty() } ?: title)
        val digest = MessageDigest.getInstance("SHA-1").digest(basis.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }
}
