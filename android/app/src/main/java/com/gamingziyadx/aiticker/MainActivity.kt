package com.gamingziyadx.aiticker

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.gamingziyadx.aiticker.ui.Ink
import com.gamingziyadx.aiticker.ui.InkMuted
import com.gamingziyadx.aiticker.ui.NewsRed
import com.gamingziyadx.aiticker.ui.Rule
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
        enableEdgeToEdge(   // white app: dark status/navigation bar icons
            statusBarStyle = SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
        )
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
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Box(Modifier.size(14.dp).background(NewsRed))
                                    Spacer(Modifier.width(8.dp))
                                    Text(if (feedHealth) "FEED HEALTH" else "AI TICKER", fontWeight = FontWeight.Black,
                                        fontSize = 22.sp, letterSpacing = 1.sp, color = Ink)
                                }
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
                        if (!feedHealth) Column {
                            HorizontalDivider(color = Rule)
                            NavigationBar(containerColor = MaterialTheme.colorScheme.background) {
                                Tab.entries.forEach { t ->
                                    NavigationBarItem(
                                        selected = tab == t,
                                        onClick = { tab = t },
                                        icon = { Icon(t.icon, contentDescription = t.label) },
                                        label = { Text(t.label, fontWeight = FontWeight.SemiBold) },
                                        colors = NavigationBarItemDefaults.colors(
                                            selectedIconColor = NewsRed, selectedTextColor = Ink,
                                            indicatorColor = MaterialTheme.colorScheme.primaryContainer,
                                            unselectedIconColor = InkMuted, unselectedTextColor = InkMuted),
                                    )
                                }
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
