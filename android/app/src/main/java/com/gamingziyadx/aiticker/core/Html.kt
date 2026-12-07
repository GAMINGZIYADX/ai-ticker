package com.gamingziyadx.aiticker.core

/** HTML entity decoding in plain Kotlin (testable off-device; android.text.Html isn't). */
object Html {
    private val ENTITY = Regex("&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")

    private val NAMED = mapOf(
        "amp" to "&", "lt" to "<", "gt" to ">", "quot" to "\"", "apos" to "'", "nbsp" to " ",
        "lsquo" to "‘", "rsquo" to "’", "sbquo" to "‚", "ldquo" to "“", "rdquo" to "”",
        "bdquo" to "„", "ndash" to "–", "mdash" to "—", "hellip" to "…", "bull" to "•",
        "middot" to "·", "laquo" to "«", "raquo" to "»", "lsaquo" to "‹", "rsaquo" to "›",
        "prime" to "′", "Prime" to "″", "trade" to "™", "copy" to "©", "reg" to "®",
        "deg" to "°", "plusmn" to "±", "times" to "×", "divide" to "÷", "minus" to "−",
        "euro" to "€", "pound" to "£", "yen" to "¥", "cent" to "¢", "sect" to "§",
        "para" to "¶", "dagger" to "†", "Dagger" to "‡", "permil" to "‰", "rarr" to "→",
        "larr" to "←", "uarr" to "↑", "darr" to "↓", "harr" to "↔", "rArr" to "⇒",
        "le" to "≤", "ge" to "≥", "ne" to "≠", "asymp" to "≈", "infin" to "∞",
        "frac12" to "½", "frac14" to "¼", "frac34" to "¾", "sup2" to "²", "sup3" to "³",
        "iexcl" to "¡", "iquest" to "¿", "shy" to "­", "thinsp" to " ", "ensp" to " ",
        "emsp" to " ", "zwnj" to "‌", "zwj" to "‍",
        "Agrave" to "À", "Aacute" to "Á", "Acirc" to "Â", "Atilde" to "Ã", "Auml" to "Ä",
        "Aring" to "Å", "AElig" to "Æ", "Ccedil" to "Ç", "Egrave" to "È", "Eacute" to "É",
        "Ecirc" to "Ê", "Euml" to "Ë", "Igrave" to "Ì", "Iacute" to "Í", "Icirc" to "Î",
        "Iuml" to "Ï", "Ntilde" to "Ñ", "Ograve" to "Ò", "Oacute" to "Ó", "Ocirc" to "Ô",
        "Otilde" to "Õ", "Ouml" to "Ö", "Oslash" to "Ø", "Ugrave" to "Ù", "Uacute" to "Ú",
        "Ucirc" to "Û", "Uuml" to "Ü", "Yacute" to "Ý", "szlig" to "ß", "agrave" to "à",
        "aacute" to "á", "acirc" to "â", "atilde" to "ã", "auml" to "ä", "aring" to "å",
        "aelig" to "æ", "ccedil" to "ç", "egrave" to "è", "eacute" to "é", "ecirc" to "ê",
        "euml" to "ë", "igrave" to "ì", "iacute" to "í", "icirc" to "î", "iuml" to "ï",
        "ntilde" to "ñ", "ograve" to "ò", "oacute" to "ó", "ocirc" to "ô", "otilde" to "õ",
        "ouml" to "ö", "oslash" to "ø", "ugrave" to "ù", "uacute" to "ú", "ucirc" to "û",
        "uuml" to "ü", "yacute" to "ý", "yuml" to "ÿ", "OElig" to "Œ", "oelig" to "œ",
        "Scaron" to "Š", "scaron" to "š", "Yuml" to "Ÿ", "alpha" to "α", "beta" to "β",
        "gamma" to "γ", "delta" to "δ", "pi" to "π", "mu" to "μ", "lambda" to "λ",
    )

    fun decode(s: String): String {
        if ('&' !in s) return s
        return ENTITY.replace(s) { m ->
            val body = m.groupValues[1]
            when {
                body.startsWith("#x") || body.startsWith("#X") -> codePoint(body.substring(2).toIntOrNull(16)) ?: m.value
                body.startsWith("#") -> codePoint(body.substring(1).toIntOrNull()) ?: m.value
                else -> NAMED[body] ?: m.value
            }
        }
    }

    private fun codePoint(cp: Int?): String? =
        if (cp == null || cp <= 0 || cp > 0x10FFFF || cp in 0xD800..0xDFFF) null else String(Character.toChars(cp))
}
