package org.o3in.android

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import org.o3in.android.ui.App
import org.o3in.android.ui.MainViewModel
import org.o3in.android.ui.theme.O3inTheme

/** The app's one window: Download, Queue and Sign-ins, drawn with Jetpack Compose and Material 3. */
class MainActivity : ComponentActivity() {
    private val vm: MainViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent { O3inTheme { App(vm) } }
        if (!vm.updatesChecked) {
            vm.updatesChecked = true
            Updates.check(this) { version, url -> vm.onUpdate(version, url) }
        }
        if (savedInstanceState == null) handleShare(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShare(intent)
    }

    override fun onResume() {
        super.onResume()
        vm.onResume()
    }

    /** "Share → O3in" from another app. */
    private fun handleShare(intent: Intent?) {
        if (intent?.action == Intent.ACTION_SEND) {
            intent.getStringExtra(Intent.EXTRA_TEXT)?.let {
                vm.onLink(it)
                vm.navigation.switchTo(vm.download)
            }
        }
    }
}
