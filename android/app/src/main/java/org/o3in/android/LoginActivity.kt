package org.o3in.android

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.Bitmap
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast

/**
 * The site's own sign-in page. You type your password into the site, never into O3in.
 * When you tap Done, O3in takes this site's cookies from the page and nothing else.
 */
class LoginActivity : Activity() {
    companion object { const val SITE = "site" }

    private lateinit var web: WebView
    private var site: Signins.Site? = null

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val id = intent.getStringExtra(SITE)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(dp(16), dp(4), dp(4), dp(4))
        }
        val title = TextView(this).apply { text = "Sign in"; setTextAppearance(android.R.style.TextAppearance_DeviceDefault_Medium) }
        bar.addView(title, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        val done = Button(this, null, 0, android.R.style.Widget_DeviceDefault_Button_Borderless_Colored).apply { text = "Done"; isEnabled = false }
        bar.addView(done)
        root.addView(bar)
        val loading = ProgressBar(this, null, 0, android.R.style.Widget_DeviceDefault_ProgressBar_Horizontal).apply { max = 100 }
        root.addView(loading, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(4)))

        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        // Sites refuse sign-in from pages that call themselves an "in-app web view"; this one is the phone's browser engine.
        web.settings.userAgentString = web.settings.userAgentString.replace("; wv", "").replace(Regex("Version/\\S+ "), "")
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true)
        web.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView, p: Int) { loading.progress = p; loading.visibility = if (p < 100) View.VISIBLE else View.INVISIBLE }
        }
        web.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) { loading.visibility = View.VISIBLE }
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
                if (s == null) { finish(); return@runOnUiThread }
                site = s
                title.text = "Sign in to ${s.name}"
                done.isEnabled = true
                web.loadUrl(s.home)
            }
        }.start()

        done.setOnClickListener {
            val s = site ?: return@setOnClickListener
            done.isEnabled = false
            Thread {
                val error = Signins.finish(this, s)
                runOnUiThread {
                    if (error == null) {
                        Toast.makeText(this, "Signed in to ${s.name}", Toast.LENGTH_SHORT).show(); finish()
                    } else {
                        Toast.makeText(this, "$error Finish signing in on the page, then tap Done.", Toast.LENGTH_LONG).show()
                        done.isEnabled = true
                    }
                }
            }.start()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() { if (web.canGoBack()) web.goBack() else super.onBackPressed() }

    override fun onDestroy() {
        web.stopLoading(); web.destroy()
        super.onDestroy()
    }
}
