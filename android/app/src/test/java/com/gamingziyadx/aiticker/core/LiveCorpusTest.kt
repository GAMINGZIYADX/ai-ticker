package com.gamingziyadx.aiticker.core

import org.json.JSONArray
import org.junit.Assert.fail
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.kxml2.io.KXmlParser
import java.io.File

/**
 * Optional: parse a saved copy of *every* live feed and compare with the Python parser.
 * Skipped unless run with  gradlew testDebugUnitTest -PliveCorpus=<dir>  where <dir> holds
 * NN.xml bodies + index.json (Python results), made by a one-off script.
 */
class LiveCorpusTest {
    @Test
    fun everyLiveFeedParsesLikePython() {
        val dirName = System.getProperty("livecorpus.dir").orEmpty()
        assumeTrue("no live corpus given", dirName.isNotEmpty())
        val dir = File(dirName)
        val index = JSONArray(File(dir, "index.json").readText())
        val problems = mutableListOf<String>()
        var entriesChecked = 0
        for (i in 0 until index.length()) {
            val feed = index.getJSONObject(i)
            val url = feed.getString("url")
            val expected = feed.getJSONArray("entries")
            val actual = try {
                FeedParser.parse(KXmlParser().apply { setInput(File(dir, feed.getString("file")).inputStream(), null) },
                    feed.getString("company"))
            } catch (e: Exception) {
                problems += "$url: Kotlin parser failed: $e"
                continue
            }
            val photos = actual.count { it.image != null }
            println("  photos: $photos/${actual.size}  $url")
            if (actual.size != expected.length()) {
                problems += "$url: ${actual.size} entries, Python ${expected.length()}"
                continue
            }
            for (j in 0 until expected.length()) {
                val e = expected.getJSONObject(j)
                val a = actual[j]
                val pub = if (e.isNull("published")) null else e.getString("published")
                val guid = if (e.isNull("guid")) null else e.getString("guid")
                val diffs = listOfNotNull(
                    "title".takeIf { e.getString("title") != a.title },
                    "link".takeIf { e.getString("link") != a.link },
                    "guid".takeIf { guid != a.guid },
                    "published".takeIf { pub != a.published?.let(Iso::format) },
                    "id".takeIf { e.getString("id") != a.id },
                )
                if (diffs.isNotEmpty()) {
                    problems += "$url [$j] differs in $diffs: python=${e.getString("title").take(60)}|$pub " +
                        "kotlin=${a.title.take(60)}|${a.published?.let(Iso::format)}"
                    break
                }
                entriesChecked++
            }
        }
        println("live corpus: ${index.length()} feeds, $entriesChecked entries identical, ${problems.size} feeds differ")
        if (problems.isNotEmpty()) fail(problems.joinToString("\n"))
    }
}
