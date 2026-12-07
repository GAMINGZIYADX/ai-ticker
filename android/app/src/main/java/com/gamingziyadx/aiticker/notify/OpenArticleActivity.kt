package com.gamingziyadx.aiticker.notify

import android.app.Activity
import android.os.Bundle
import com.gamingziyadx.aiticker.AiTickerApp
import com.gamingziyadx.aiticker.ui.openArticle
import kotlinx.coroutines.launch

/** Invisible: marks the item read and opens it in a Custom Tab (notification tap target). */
class OpenArticleActivity : Activity() {
    companion object {
        const val EXTRA_ID = "id"
        const val EXTRA_URL = "url"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val id = intent.getStringExtra(EXTRA_ID)
        val url = intent.getStringExtra(EXTRA_URL)
        val app = application as AiTickerApp
        if (id != null) app.scope.launch { app.db.items().markRead(id) }
        if (!url.isNullOrEmpty()) openArticle(this, url)
        finish()
    }
}
