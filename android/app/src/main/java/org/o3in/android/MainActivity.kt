package org.o3in.android

import android.Manifest
import android.app.Activity
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.TextWatcher
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.TextView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/** One screen: paste or share a link, pick a quality, download. Built from Android's own widgets. */
class MainActivity : Activity() {

    private val io = Executors.newCachedThreadPool()
    private val main = Handler(Looper.getMainLooper())
    private val pickFolder = 7

    private lateinit var link: EditText
    private lateinit var status: TextView
    private lateinit var reading: ProgressBar
    private lateinit var post: View
    private lateinit var thumb: ImageView
    private lateinit var title: TextView
    private lateinit var meta: TextView
    private lateinit var qualityLabel: TextView
    private lateinit var qualities: RadioGroup
    private lateinit var action: View
    private lateinit var folder: TextView
    private lateinit var download: Button
    private lateinit var queueLabel: TextView
    private lateinit var jobs: LinearLayout

    private var links: List<String> = emptyList()
    private var seq = 0
    private val rows = HashMap<Int, View>()
    private val onJobs: (List<JobView>) -> Unit = { render(it) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        // Android 15 draws apps under the status and navigation bars: keep the content clear of them.
        findViewById<View>(R.id.root).setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }
        link = findViewById(R.id.link); status = findViewById(R.id.status); reading = findViewById(R.id.reading)
        post = findViewById(R.id.post); thumb = findViewById(R.id.thumb); title = findViewById(R.id.title)
        meta = findViewById(R.id.meta); qualityLabel = findViewById(R.id.quality_label); qualities = findViewById(R.id.qualities)
        action = findViewById(R.id.action); folder = findViewById(R.id.folder); download = findViewById(R.id.download)
        queueLabel = findViewById(R.id.queue_label); jobs = findViewById(R.id.jobs)

        findViewById<Button>(R.id.paste).setOnClickListener {
            val clip = getSystemService(ClipboardManager::class.java).primaryClip
            val text = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
            if (text.isNotBlank()) link.setText(text) else say("Nothing to paste. Copy a link first.")
        }
        link.addTextChangedListener(object : TextWatcher {
            private val later = Runnable { look(link.text.toString()) }
            override fun afterTextChanged(s: Editable?) { main.removeCallbacks(later); main.postDelayed(later, 400) }
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
        })
        findViewById<Button>(R.id.change).setOnClickListener {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), pickFolder)
        }
        findViewById<Button>(R.id.change).setOnLongClickListener {
            Saver.setFolder(this, null); showFolder(); true // long press: back to Downloads/O3in
        }
        download.setOnClickListener { start() }
        findViewById<Button>(R.id.signins).setOnClickListener { startActivity(Intent(this, SigninActivity::class.java)) }
        showFolder()

        // Start Python while the person reads the screen, so the first link opens quickly.
        io.execute {
            Engine.get(this)
            main.post { findViewById<TextView>(R.id.version).text = "O3in ${Engine.version}" }
        }
        Updates.check(this, findViewById(R.id.update))
        handleShare(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShare(intent)
    }

    /** "Share → O3in" from another app. */
    private fun handleShare(intent: Intent?) {
        if (intent?.action == Intent.ACTION_SEND) {
            intent.getStringExtra(Intent.EXTRA_TEXT)?.let { link.setText(it) }
        }
    }

    override fun onResume() {
        super.onResume()
        DownloadService.listeners += onJobs
        render(DownloadService.jobs)
    }

    override fun onPause() {
        DownloadService.listeners -= onJobs
        super.onPause()
    }

    // ------------------------------------------------------------------ the link

    private fun look(text: String) {
        val mine = ++seq
        post.visibility = View.GONE; action.visibility = View.GONE; download.visibility = View.GONE
        if (text.isBlank()) { say(null); return }
        reading.visibility = View.VISIBLE; say(getString(R.string.looking))
        io.execute {
            val found = Engine.links(this, text)
            if (found.isEmpty()) {
                main.post { if (mine == seq) { reading.visibility = View.GONE; say("That doesn't look like a link.") } }
                return@execute
            }
            if (found.size > 1) {
                main.post { if (mine == seq) showMany(found) }
                return@execute
            }
            val info = Engine.analyse(this, found[0])
            main.post { if (mine == seq) showPost(found, info) }
        }
    }

    private fun showMany(found: List<String>) {
        links = found
        reading.visibility = View.GONE; say(null)
        post.visibility = View.VISIBLE; thumb.visibility = View.GONE
        title.text = "${found.size} links"
        meta.text = "Each one is saved at the best quality."
        qualityLabel.visibility = View.GONE; qualities.removeAllViews()
        showAction("Download ${found.size}")
    }

    private fun showPost(found: List<String>, info: JSONObject) {
        reading.visibility = View.GONE
        if (info.has("error")) { say(info.getString("error")); return }
        links = found
        say(null)
        post.visibility = View.VISIBLE
        title.text = info.optString("title")
        val parts = mutableListOf(info.optString("platform"))
        info.optString("uploader").takeIf { it.isNotEmpty() && it != "null" }?.let { parts += it }
        if (!info.isNull("duration")) parts += clock(info.getDouble("duration"))
        val items = info.optInt("items", 1)
        if (items > 1) parts += "$items items"
        meta.text = parts.joinToString(" · ")

        val q = info.optJSONArray("qualities")
        qualities.removeAllViews()
        if (q == null || q.length() == 0) {
            qualityLabel.visibility = View.GONE
        } else {
            qualityLabel.visibility = View.VISIBLE
            for (i in 0 until q.length()) {
                val o = q.getJSONObject(i)
                qualities.addView(RadioButton(this).apply {
                    id = View.generateViewId()
                    tag = o.getInt("height")
                    text = o.getString("label") + (if (o.isNull("bytes")) "" else " · about ${size(o.getDouble("bytes"))}")
                    isChecked = i == 0
                })
            }
        }
        showAction(if (info.optInt("videos") == 0 && info.optInt("images") > 0) "Download photos" else getString(R.string.download))
        val pics = info.optJSONArray("thumbnails")
        loadThumb((0 until (pics?.length() ?: 0)).map { pics!!.getString(it) }.filter { it.startsWith("https://") })
    }

    private fun showAction(label: String) {
        action.visibility = View.VISIBLE
        download.visibility = View.VISIBLE
        download.text = label
        download.isEnabled = true
    }

    private fun start() {
        if (links.isEmpty()) return
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1) // progress in the notification
        }
        val chosen = qualities.findViewById<RadioButton>(qualities.checkedRadioButtonId)
        DownloadService.add(this, links, (chosen?.tag as? Int) ?: 0)
        link.text.clear()
        say("Added. You can leave the app; the download keeps going.")
    }

    private fun loadThumb(urls: List<String>) {
        thumb.visibility = View.GONE
        if (urls.isEmpty()) return
        val mine = seq
        io.execute {
            val bmp = urls.firstNotNullOfOrNull { url ->
                try {
                    (URL(url).openConnection() as HttpURLConnection).run {
                        connectTimeout = 10_000; readTimeout = 10_000
                        inputStream.use { BitmapFactory.decodeStream(it) }
                    }
                } catch (_: Exception) { null }
            }
            main.post { if (bmp != null && mine == seq) { thumb.setImageBitmap(bmp); thumb.visibility = View.VISIBLE } }
        }
    }

    // ------------------------------------------------------------------ downloads

    private fun render(list: List<JobView>) {
        queueLabel.visibility = if (list.isEmpty()) View.GONE else View.VISIBLE
        val ids = list.map { it.id }.toSet()
        rows.keys.filter { it !in ids }.forEach { jobs.removeView(rows.remove(it)) }
        list.forEachIndexed { i, j ->
            val row = rows.getOrPut(j.id) {
                layoutInflater.inflate(R.layout.item_job, jobs, false).also { jobs.addView(it, i.coerceAtMost(jobs.childCount)) }
            }
            row.findViewById<TextView>(R.id.job_title).text = j.title
            row.findViewById<TextView>(R.id.job_status).text = statusText(j)
            val bar = row.findViewById<ProgressBar>(R.id.job_bar)
            val moving = j.status == "analysing" || (j.status == "downloading" && j.percent == null)
            bar.visibility = if (j.status == "downloading" || j.status == "analysing") View.VISIBLE else View.GONE
            if (bar.isIndeterminate != moving) bar.isIndeterminate = moving // changing it restarts the animation
            if (!moving) bar.setProgress(((j.percent ?: 0.0) * 10).toInt(), true)
            val btn = row.findViewById<Button>(R.id.job_action)
            when (j.status) {
                "queued" -> { btn.text = "Cancel"; btn.visibility = View.VISIBLE
                    btn.setOnClickListener { io.execute { Engine.cancel(this, j.id) } } }
                "failed", "cancelled" -> { btn.text = "Remove"; btn.visibility = View.VISIBLE
                    btn.setOnClickListener { io.execute { Engine.forget(this, j.id) }; jobs.removeView(rows.remove(j.id)) } }
                else -> btn.visibility = View.GONE
            }
        }
    }

    private fun statusText(j: JobView): String = when (j.status) {
        "queued" -> "Waiting"
        "analysing" -> "Reading the post"
        "downloading" -> listOfNotNull("Downloading", j.percent?.let { "${it.toInt()}%" },
            j.speed?.let { size(it) + "/s" }, j.eta?.let { left(it) }).joinToString(" · ")
        "done" -> if (j.savedTo == null) "Saving…" else if (j.savedTo.startsWith("not saved")) "Couldn't save: ${j.savedTo.removePrefix("not saved: ")}" else "Saved to ${j.savedTo}"
        "failed" -> "Failed · ${j.error ?: "unknown error"}"
        "cancelled" -> "Cancelled"
        else -> j.status
    }

    // ------------------------------------------------------------------ folder

    @Deprecated("Activity result API without AndroidX")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val tree: Uri = data?.data ?: return
        if (requestCode == pickFolder && resultCode == RESULT_OK) {
            contentResolver.takePersistableUriPermission(tree,
                Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            Saver.setFolder(this, tree)
            showFolder()
        }
    }

    private fun showFolder() { folder.text = "${getString(R.string.save_to)} ${Saver.folderName(this)}" }

    // ------------------------------------------------------------------ words

    private fun say(text: String?) {
        status.text = text.orEmpty()
        status.visibility = if (text.isNullOrEmpty()) View.GONE else View.VISIBLE
    }

    private fun size(bytes: Double): String = when {
        bytes >= 1e9 -> "%.1f GB".format(bytes / 1e9)
        bytes >= 1e6 -> "%.0f MB".format(bytes / 1e6)
        else -> "%.0f KB".format(bytes / 1e3)
    }

    private fun clock(seconds: Double): String {
        val s = seconds.toInt()
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
    }

    private fun left(s: Double): String = when {
        s >= 3600 -> "${(s / 3600).toInt()} h ${(s % 3600 / 60).toInt()} min left"
        s >= 60 -> "${(s / 60).toInt()} min left"
        else -> "${maxOf(1, s.toInt())} s left"
    }
}
