package org.o3in.android

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** O3in's Python engine (o3in/android.py). Call from a background thread: these calls block. */
object Engine {
    private var bridge: PyObject? = null
    var version: String = ""
        private set

    @Synchronized
    fun get(context: Context): PyObject {
        bridge?.let { return it }
        if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
        val module = Python.getInstance().getModule("o3in.android")
        // Downloads in progress stay in the app's private cache until they are moved out.
        val work = File(context.cacheDir, "work").absolutePath
        version = module.callAttr("start", work, Muxer()).toString()
        // Sign-ins made earlier in O3in (they live in the app's private web storage).
        try { Signins.sync(module) } catch (_: Exception) {}
        bridge = module
        return module
    }

    fun links(context: Context, text: String): List<String> {
        val a = JSONArray(get(context).callAttr("links", text).toString())
        return (0 until a.length()).map { a.getString(it) }
    }

    fun analyse(context: Context, url: String) = JSONObject(get(context).callAttr("analyse", url).toString())

    fun add(context: Context, url: String, height: Int): Int = get(context).callAttr("add", url, height).toInt()

    fun jobs(context: Context): JSONArray = JSONArray(get(context).callAttr("jobs").toString())

    fun cancel(context: Context, id: Int) { get(context).callAttr("cancel", id) }

    fun forget(context: Context, id: Int) { get(context).callAttr("forget", id) }

    fun release(context: Context, folder: String) { get(context).callAttr("release", folder) }
}
