package org.o3in.android

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.os.Bundle
import android.util.Log
import android.view.WindowInsets
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.LinearLayout
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets as ComposeInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.o3in.android.ui.theme.O3inTheme

/**
 * The site's own sign-in page. You type your password into the site, never into O3in.
 * When you tap Done, O3in takes this site's cookies from the page and nothing else.
 */
class LoginActivity : ComponentActivity() {
    companion object { const val SITE = "site" }

    private lateinit var web: WebView
    private var site: Signins.Site? = null

    // What the top bar shows.
    private var barTitle by mutableStateOf("Sign in")
    private var canFinish by mutableStateOf(false)
    private var loaded by mutableIntStateOf(0)

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        val id = intent.getStringExtra(SITE)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(ComposeView(this).apply { setContent { O3inTheme { TopBar() } } })

        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        // Sites refuse sign-in from pages that call themselves an "in-app web view"; this one is the phone's browser engine.
        web.settings.userAgentString = web.settings.userAgentString.replace("; wv", "").replace(Regex("Version/\\S+ "), "")
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true)
        web.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView, p: Int) { loaded = p }
        }
        web.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) { if (loaded >= 100) loaded = 0 }
            // "Open app" and store links leave the web: stay on the sign-in page instead.
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                request.url.scheme !in setOf("http", "https")
        }
        root.addView(web, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        root.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom); insets
        }
        setContentView(root)

        Thread {
            val s = Signins.sites(this).firstOrNull { it.id == id }
            runOnUiThread {
                if (s == null) { close("unknown site"); return@runOnUiThread }
                site = s
                barTitle = "Sign in to ${s.name}"
                canFinish = true
                web.loadUrl(s.home)
            }
        }.start()

        onBackPressedDispatcher.addCallback(this) { if (web.canGoBack()) web.goBack() else close("back") }
    }

    /** Leaves the sign-in page, and notes why in the log (never anything about the sign-in itself). */
    private fun close(why: String) {
        Log.i("O3in", "Sign-in page closed: $why")
        finish()
    }

    private fun done() {
        val s = site ?: return
        canFinish = false
        Thread {
            val error = Signins.finish(this, s)
            runOnUiThread {
                if (error == null) {
                    Toast.makeText(this, "Signed in to ${s.name}", Toast.LENGTH_SHORT).show(); close("signed in")
                } else {
                    Toast.makeText(this, "$error Finish signing in on the page, then tap Done.", Toast.LENGTH_LONG).show()
                    canFinish = true
                }
            }
        }.start()
    }

    /** Close on the left, the site's name, Done on the right, and the page's loading line under it. */
    @OptIn(ExperimentalMaterial3Api::class)
    @androidx.compose.runtime.Composable
    private fun TopBar() {
        Box {
            TopAppBar(
                title = { Text(barTitle, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                navigationIcon = { IconButton(onClick = { close("close button") }) { Icon(Icons.Filled.Close, contentDescription = "Close") } },
                actions = { TextButton(onClick = ::done, enabled = canFinish) { Text("Done") } },
                windowInsets = ComposeInsets(0.dp), // the window's padding already keeps it clear of the status bar
            )
            if (loaded < 100) {
                LinearProgressIndicator(progress = { loaded / 100f },
                    modifier = Modifier.fillMaxWidth().height(2.dp).align(androidx.compose.ui.Alignment.BottomCenter))
            }
        }
    }

    override fun onDestroy() {
        Log.i("O3in", "Sign-in page destroyed (finishing=$isFinishing, recreating=$isChangingConfigurations)")
        web.stopLoading(); web.destroy()
        super.onDestroy()
    }
}
