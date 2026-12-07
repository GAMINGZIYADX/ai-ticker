package com.gamingziyadx.aiticker

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.CenterAlignedTopAppBar
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.LifecycleStartEffect
import com.gamingziyadx.aiticker.ui.AiTickerTheme
import com.gamingziyadx.aiticker.ui.FeedHealthScreen
import com.gamingziyadx.aiticker.ui.FeedScreen
import com.gamingziyadx.aiticker.ui.MainViewModel
import com.gamingziyadx.aiticker.ui.SettingsScreen
import com.gamingziyadx.aiticker.ui.StarredScreen
import com.gamingziyadx.aiticker.ui.Vt323

private enum class Tab(val label: String, val icon: ImageVector) {
    Feed("Feed", Icons.Filled.Home),
    Starred("Starred", Icons.Filled.Star),
    Settings("Settings", Icons.Filled.Settings),
}

object BuildConfigInfo {
    fun versionName(context: Context): String =
        context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: ""
}

class MainActivity : ComponentActivity() {
    private val vm: MainViewModel by viewModels()

    @OptIn(ExperimentalMaterial3Api::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            AiTickerTheme {
                var tab by rememberSaveable { mutableStateOf(Tab.Feed) }
                var feedHealth by rememberSaveable { mutableStateOf(false) }
                BackHandler(enabled = feedHealth) { feedHealth = false }
                BackHandler(enabled = !feedHealth && tab != Tab.Feed) { tab = Tab.Feed }

                // Sync whenever the app comes to the foreground.
                LifecycleStartEffect(Unit) {
                    vm.refresh()
                    onStopOrDispose { }
                }

                Scaffold(
                    topBar = {
                        CenterAlignedTopAppBar(
                            title = {
                                Text(if (feedHealth) "FEED HEALTH" else "AI TICKER", fontFamily = Vt323, fontSize = 30.sp,
                                    color = MaterialTheme.colorScheme.primary)
                            },
                            navigationIcon = {
                                if (feedHealth) IconButton(onClick = { feedHealth = false }) {
                                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                                }
                            },
                            colors = TopAppBarDefaults.topAppBarColors(
                                containerColor = MaterialTheme.colorScheme.background),
                        )
                    },
                    bottomBar = {
                        if (!feedHealth) NavigationBar {
                            Tab.entries.forEach { t ->
                                NavigationBarItem(
                                    selected = tab == t,
                                    onClick = { tab = t },
                                    icon = { Icon(t.icon, contentDescription = t.label) },
                                    label = { Text(t.label) },
                                )
                            }
                        }
                    },
                ) { padding ->
                    Box(Modifier.padding(padding)) {
                        when {
                            feedHealth -> FeedHealthScreen(vm)
                            tab == Tab.Feed -> FeedScreen(vm)
                            tab == Tab.Starred -> StarredScreen(vm)
                            else -> SettingsScreen(vm, onFeedHealth = { feedHealth = true })
                        }
                    }
                }
            }
        }
    }
}
