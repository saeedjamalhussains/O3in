package org.o3in.android

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import org.json.JSONObject
import java.io.File
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors

/** One download as the screen shows it. */
data class JobView(
    val id: Int, val title: String, val status: String, val percent: Double?,
    val speed: Double?, val eta: Double?, val error: String?, val savedTo: String?,
)

/**
 * Runs the downloads, so they keep going when the app is in the background, and shows their
 * progress in a notification. Finished files are moved to the chosen folder straight away.
 * Nothing is written down: the list lives in memory and empties itself as downloads finish.
 */
class DownloadService : Service() {

    companion object {
        private const val CHANNEL = "downloads"
        private const val ONGOING = 1
        private const val FINISHED = 2
        private const val EXTRA_URLS = "urls"
        private const val EXTRA_HEIGHT = "height"

        @Volatile var jobs: List<JobView> = emptyList()
            private set
        val listeners = CopyOnWriteArrayList<(List<JobView>) -> Unit>()

        fun add(context: Context, urls: List<String>, height: Int) {
            context.startForegroundService(Intent(context, DownloadService::class.java)
                .putStringArrayListExtra(EXTRA_URLS, ArrayList(urls)).putExtra(EXTRA_HEIGHT, height))
        }
    }

    private val worker = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private val savedTo = HashMap<Int, String>()   // job id -> where it went (in memory only)
    private var polling = false
    private var savedCount = 0
    private var idleSince = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        channel()
        startForeground(ONGOING, progressNotification("Starting…", null), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        val urls = intent?.getStringArrayListExtra(EXTRA_URLS).orEmpty()
        val height = intent?.getIntExtra(EXTRA_HEIGHT, 0) ?: 0
        worker.execute {
            urls.forEach { Engine.add(this, it, height) }
            idleSince = 0L
            if (!polling) { polling = true; poll() }
        }
        return START_NOT_STICKY // if Android stops O3in, it doesn't come back on its own
    }

    private fun poll() {
        val list = try { Engine.jobs(this) } catch (e: Exception) { null }
        if (list != null) {
            val views = (0 until list.length()).map { view(list.getJSONObject(it)) }
            jobs = views
            main.post { listeners.forEach { it(views) } }
            notifyProgress(views)
            val active = views.any { it.status == "queued" || it.status == "analysing" || it.status == "downloading" || (it.status == "done" && it.savedTo == null) }
            if (!active) {
                if (idleSince == 0L) idleSince = System.currentTimeMillis()
                if (System.currentTimeMillis() - idleSince > 12_000 && views.none { it.status == "done" }) {
                    finish(); return
                }
            } else idleSince = 0L
        }
        main.postDelayed({ worker.execute { poll() } }, 700)
    }

    private fun view(j: JSONObject): JobView {
        val id = j.getInt("id")
        if (j.getString("status") == "done" && id !in savedTo) moveOut(id, j)
        fun num(k: String) = if (j.isNull(k)) null else j.getDouble(k)
        return JobView(id, j.optString("title").takeIf { it.isNotEmpty() && it != "null" } ?: j.getString("url"),
            j.getString("status"), num("percent"), num("speed"), num("eta"),
            if (j.isNull("error")) null else j.getString("error"), savedTo[id])
    }

    /** Move the finished files out of the private folder, then drop what's left of it. */
    private fun moveOut(id: Int, j: JSONObject) {
        val files = j.getJSONArray("files")
        val result = try {
            for (i in 0 until files.length()) Saver.save(this, File(files.getString(i)))
            savedCount += 1
            Saver.folderName(this)
        } catch (e: Exception) {
            "not saved: ${e.message}"
        }
        if (!j.isNull("folder")) Engine.release(this, j.getString("folder"))
        savedTo[id] = result
    }

    private fun notifyProgress(views: List<JobView>) {
        val running = views.filter { it.status == "downloading" || it.status == "analysing" || it.status == "queued" }
        if (running.isEmpty()) return
        val first = running.first()
        val title = if (running.size > 1) "Downloading ${running.size}" else "Downloading"
        getSystemService(NotificationManager::class.java)
            .notify(ONGOING, progressNotification("$title · ${first.title}", first.percent))
    }

    private fun finish() {
        polling = false
        stopForeground(STOP_FOREGROUND_REMOVE)
        if (savedCount > 0) {
            val text = if (savedCount == 1) "Saved to ${Saver.folderName(this)}" else "$savedCount downloads saved to ${Saver.folderName(this)}"
            getSystemService(NotificationManager::class.java).notify(FINISHED,
                base().setContentTitle(text).setSmallIcon(android.R.drawable.stat_sys_download_done).setAutoCancel(true).build())
        }
        savedCount = 0
        savedTo.clear()
        stopSelf()
    }

    private fun progressNotification(text: String, percent: Double?): Notification =
        base().setContentTitle(text).setSmallIcon(android.R.drawable.stat_sys_download).setOngoing(true)
            .setOnlyAlertOnce(true)
            .setProgress(1000, ((percent ?: 0.0) * 10).toInt(), percent == null)
            .build()

    private fun base(): Notification.Builder = Notification.Builder(this, CHANNEL)
        .setContentIntent(PendingIntent.getActivity(this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE))

    private fun channel() {
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, getString(R.string.channel_name), NotificationManager.IMPORTANCE_LOW))
    }

    override fun onDestroy() {
        worker.shutdownNow()
        super.onDestroy()
    }
}
