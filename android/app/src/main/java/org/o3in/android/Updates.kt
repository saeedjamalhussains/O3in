package org.o3in.android

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.view.View
import android.widget.TextView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Asks GitHub once, when the app opens, whether a newer O3in is out (nothing about you is sent).
 * If there is, a line offers it; tapping it downloads the new app, and Android installs it.
 */
object Updates {
    private const val LATEST = "https://api.github.com/repos/saeedjamalhussains/O3in/releases/latest"
    private const val APK = "O3in-Android.apk"

    fun check(activity: Activity, line: TextView) {
        val current = activity.packageManager.getPackageInfo(activity.packageName, 0).versionName ?: return
        Thread {
            val found = try {
                val release = (URL(LATEST).openConnection() as HttpURLConnection).run {
                    connectTimeout = 10_000; readTimeout = 10_000
                    setRequestProperty("Accept", "application/vnd.github+json")
                    inputStream.use { JSONObject(it.reader().readText()) }
                }
                val latest = release.getString("tag_name").removePrefix("v")
                val assets = release.getJSONArray("assets")
                val url = (0 until assets.length()).map { assets.getJSONObject(it) }
                    .firstOrNull { it.getString("name") == APK }?.getString("browser_download_url")
                if (url != null && newer(latest, current)) latest to url else null
            } catch (_: Exception) { null }
            if (found != null) activity.runOnUiThread {
                line.text = "O3in ${found.first} is available · Tap to update"
                line.visibility = View.VISIBLE
                line.setOnClickListener { activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(found.second))) }
            }
        }.start()
    }

    fun newer(latest: String, current: String): Boolean {
        val a = latest.split(".").map { it.toIntOrNull() ?: 0 }
        val b = current.split(".").map { it.toIntOrNull() ?: 0 }
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0 }; val y = b.getOrElse(i) { 0 }
            if (x != y) return x > y
        }
        return false
    }
}
