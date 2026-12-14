package org.o3in.android.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.Crossfade
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import org.o3in.android.ui.nav.Screen
import org.o3in.android.ui.theme.AppIcons

/** The three places — Download, Queue, Sign-ins — behind a bottom bar. */
@Composable
fun App(vm: MainViewModel) {
    val state by vm.state.collectAsState()
    val nav = vm.navigation
    // Back returns to Download from the other places; from Download the app leaves.
    BackHandler(enabled = nav.canGoBack) { nav.back() }

    val places = listOf(
        Place(vm.download, "Download", AppIcons.Download, 0),
        Place(vm.queue, "Queue", Icons.AutoMirrored.Filled.List, Words.active(state.jobs)),
        Place(vm.signins, "Sign-ins", Icons.Filled.AccountCircle, 0),
    )
    Scaffold(
        bottomBar = {
            NavigationBar {
                for (p in places) {
                    NavigationBarItem(
                        selected = nav.current == p.screen,
                        onClick = { nav.switchTo(p.screen) },
                        icon = {
                            BadgedBox(badge = {
                                if (p.count > 0) Badge(Modifier.semantics {
                                    contentDescription = if (p.count == 1) "1 download" else "${p.count} downloads"
                                }) { Text("${p.count}") }
                            }) { Icon(p.icon, contentDescription = null) }
                        },
                        label = { Text(p.label) },
                    )
                }
            }
        },
    ) { padding ->
        Box(Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding)) {
            Crossfade(targetState = nav.current, label = "place") { screen -> screen?.Content() }
        }
    }
}

private class Place(val screen: Screen, val label: String, val icon: ImageVector, val count: Int)
