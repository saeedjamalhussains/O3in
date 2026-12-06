package org.o3in.android

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.util.concurrent.Executors

/** The sites you can sign in to, each with Sign in or Sign out. */
class SigninActivity : Activity() {
    private val io = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private lateinit var list: LinearLayout

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(16), dp(16), dp(16)) }
        box.addView(TextView(this).apply {
            text = "Sign-ins"
            setTextAppearance(android.R.style.TextAppearance_DeviceDefault_Large); setTypeface(typeface, android.graphics.Typeface.BOLD)
        })
        box.addView(TextView(this).apply {
            text = "For stories, private accounts you follow and age-restricted videos. You sign in on the site's own page; " +
                "O3in never sees your password, and uses each sign-in only for its own site. Sign out deletes it."
            setTextAppearance(android.R.style.TextAppearance_DeviceDefault_Small); setPadding(0, dp(8), 0, dp(12))
        })
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(list)
        val root = ScrollView(this).apply { addView(box) }
        root.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(WindowInsets.Type.systemBars())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom); insets
        }
        setContentView(root)
    }

    override fun onResume() { super.onResume(); load() }

    private fun load() = io.execute {
        val sites = Signins.sites(this)
        main.post { show(sites) }
    }

    private fun show(sites: List<Signins.Site>) {
        list.removeAllViews()
        for (s in sites) {
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; minimumHeight = dp(56) }
            val words = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            words.addView(TextView(this).apply { text = s.name; setTextAppearance(android.R.style.TextAppearance_DeviceDefault_Medium) })
            words.addView(TextView(this).apply {
                text = if (s.signedIn) "Signed in" else "Not signed in"
                setTextAppearance(android.R.style.TextAppearance_DeviceDefault_Small)
            })
            row.addView(words, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            val btn = Button(this, null, 0, android.R.style.Widget_DeviceDefault_Button_Borderless_Colored)
            btn.text = if (s.signedIn) "Sign out" else "Sign in"
            btn.setOnClickListener { if (s.signedIn) confirmSignOut(s) else signIn(s) }
            row.addView(btn)
            list.addView(row)
        }
    }

    private fun signIn(s: Signins.Site) {
        startActivity(Intent(this, LoginActivity::class.java).putExtra(LoginActivity.SITE, s.id))
    }

    private fun confirmSignOut(s: Signins.Site) {
        val shared = if (s.id == "threads" || s.id == "instagram") " Threads and Instagram share one sign-in, so both are signed out." else ""
        AlertDialog.Builder(this)
            .setTitle("Sign out of ${s.name}?")
            .setMessage("O3in deletes this sign-in from the phone.$shared")
            .setPositiveButton("Sign out") { _, _ -> io.execute { Signins.signOut(this, s); load() } }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    override fun onDestroy() { io.shutdown(); super.onDestroy() }
}
