package org.o3in.android.ui

import android.app.Application
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import org.o3in.android.DownloadService
import org.o3in.android.Engine
import org.o3in.android.JobView
import org.o3in.android.Saver
import org.o3in.android.Signins
import org.o3in.android.ui.nav.Navigation
import org.o3in.android.ui.screens.DownloadScreen
import org.o3in.android.ui.screens.QueueScreen
import org.o3in.android.ui.screens.SigninsScreen
import java.net.HttpURLConnection
import java.net.URL

/**
 * The app's state and what each tap does. The engine calls block, so they run on a background
 * thread; the screens only read [state] and call the on… functions.
 */
class MainViewModel(app: Application) : AndroidViewModel(app) {
    private val context get() = getApplication<Application>()

    private val _state = MutableStateFlow(UiState(folder = Saver.folderName(app)))
    val state: StateFlow<UiState> = _state.asStateFlow()

    // The three places, and the back stack between them.
    val download = DownloadScreen(this)
    val queue = QueueScreen(this)
    val signins = SigninsScreen(this)
    val navigation = Navigation().apply { navigate(download) }

    /** Set once the update check has been asked for, so turning the phone doesn't ask again. */
    var updatesChecked = false

    private var looking: Job? = null
    private val onJobs: (List<JobView>) -> Unit = { list -> _state.update { it.copy(jobs = list.map(Words::row)) } }

    init {
        DownloadService.listeners += onJobs
        onJobs(DownloadService.jobs)
        // Start Python while the person reads the screen, so the first link opens quickly.
        viewModelScope.launch {
            val version = withContext(Dispatchers.IO) { Engine.get(context); Engine.version }
            _state.update { it.copy(version = version) }
            loadSites()
        }
    }

    override fun onCleared() {
        DownloadService.listeners -= onJobs
    }

    // ------------------------------------------------------------------ the link

    /** The link field changed: read it once typing stops for a moment. */
    fun onLink(text: String) {
        _state.update { it.copy(link = text) }
        looking?.cancel()
        looking = viewModelScope.launch {
            delay(400)
            look(text)
        }
    }

    /** Paste from the clipboard. [text] is null when it holds nothing. */
    fun onPaste(text: String?) {
        if (text.isNullOrBlank()) _state.update { it.copy(note = Note("Nothing to paste. Copy a link first.", error = false)) }
        else onLink(text.trim())
    }

    fun onQuality(height: Int) = _state.update { it.copy(quality = height) }

    fun onDownload() {
        val post = _state.value.post ?: return
        looking?.cancel()
        DownloadService.add(context, post.links, _state.value.quality)
        _state.update {
            it.copy(link = "", post = null, reading = false,
                note = Note("Added. You can leave the app; the download keeps going.", error = false))
        }
    }

    private suspend fun look(text: String) {
        _state.update { it.copy(post = null, note = null, reading = text.isNotBlank()) }
        if (text.isBlank()) return
        try {
            val found = withContext(Dispatchers.IO) { Engine.links(context, text) }
            when {
                found.isEmpty() -> _state.update { it.copy(reading = false, note = Note("That doesn't look like a link.", error = true)) }
                found.size > 1 -> _state.update {
                    it.copy(reading = false, quality = 0, post = Post(found, "${found.size} links",
                        "Each one is saved at the best quality.", action = "Download ${found.size}"))
                }
                else -> {
                    val info = withContext(Dispatchers.IO) { Engine.analyse(context, found[0]) }
                    showPost(found, info)
                }
            }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            _state.update { it.copy(reading = false, note = Note(e.message ?: "Something went wrong.", error = true)) }
        }
    }

    private suspend fun showPost(found: List<String>, info: JSONObject) {
        if (info.has("error")) {
            _state.update { it.copy(reading = false, note = Note(info.getString("error"), error = true)) }
            return
        }
        val parts = mutableListOf(info.optString("platform"))
        info.optString("uploader").takeIf { it.isNotEmpty() && it != "null" }?.let { parts += it }
        if (!info.isNull("duration")) parts += Words.clock(info.getDouble("duration"))
        val items = info.optInt("items", 1)
        if (items > 1) parts += "$items items"

        val q = info.optJSONArray("qualities")
        val qualities = (0 until (q?.length() ?: 0)).map { q!!.getJSONObject(it) }.map { o ->
            Quality(o.getInt("height"), o.getString("label"),
                if (o.isNull("bytes")) null else "about ${Words.size(o.getDouble("bytes"))}")
        }
        val action = if (info.optInt("videos") == 0 && info.optInt("images") > 0) "Download photos" else "Download"
        val post = Post(found, info.optString("title"), parts.filter { it.isNotEmpty() }.joinToString(" · "), qualities, action)
        _state.update { it.copy(reading = false, note = null, post = post, quality = qualities.firstOrNull()?.height ?: 0) }

        val pics = info.optJSONArray("thumbnails")
        val urls = (0 until (pics?.length() ?: 0)).map { pics!!.getString(it) }.filter { it.startsWith("https://") }
        val bmp = withContext(Dispatchers.IO) { loadThumb(urls) } ?: return
        _state.update { s -> if (s.post?.links == found) s.copy(post = s.post.copy(thumb = bmp)) else s }
    }

    private fun loadThumb(urls: List<String>): Bitmap? = urls.firstNotNullOfOrNull { url ->
        try {
            (URL(url).openConnection() as HttpURLConnection).run {
                connectTimeout = 10_000; readTimeout = 10_000
                inputStream.use { BitmapFactory.decodeStream(it) }
            }
        } catch (_: Exception) { null }
    }

    // ------------------------------------------------------------------ downloads

    fun onCancel(id: Int) {
        viewModelScope.launch(Dispatchers.IO) { Engine.cancel(context, id) }
    }

    fun onRemove(id: Int) {
        _state.update { s -> s.copy(jobs = s.jobs.filter { it.id != id }) }
        viewModelScope.launch(Dispatchers.IO) { Engine.forget(context, id) }
    }

    // ------------------------------------------------------------------ folder

    /** A folder picked with the system's picker, or null to go back to Downloads/O3in. */
    fun onPickFolder(tree: Uri?) {
        if (tree != null) {
            context.contentResolver.takePersistableUriPermission(tree,
                Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        }
        Saver.setFolder(context, tree)
        _state.update { it.copy(folder = Saver.folderName(context)) }
    }

    // ------------------------------------------------------------------ sign-ins and updates

    /** The app came back to the front, maybe from a sign-in page. */
    fun onResume() {
        if (Engine.version.isNotEmpty()) viewModelScope.launch { loadSites() }
    }

    fun onSignOut(site: Signins.Site) {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { Signins.signOut(context, site) }
            loadSites()
        }
    }

    private suspend fun loadSites() {
        val sites = withContext(Dispatchers.IO) { runCatching { Signins.sites(context) }.getOrDefault(emptyList()) }
        _state.update { it.copy(sites = sites) }
    }

    fun onUpdate(version: String, url: String) = _state.update { it.copy(update = Update(version, url)) }
}
