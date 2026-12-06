package org.o3in.android

import android.content.Context
import android.webkit.CookieManager
import com.chaquo.python.PyObject
import org.json.JSONArray
import org.json.JSONObject

/**
 * Sign-ins are made on each site's own page inside O3in (see LoginActivity), so O3in never sees
 * a password. The site's cookies stay in the app's private web storage. O3in hands only that
 * site's cookies to the engine, and Sign out deletes them.
 */
object Signins {
    class Site(val id: String, val name: String, val home: String, val domains: List<String>, val signedIn: Boolean)

    fun sites(context: Context): List<Site> {
        val a = JSONArray(Engine.get(context).callAttr("platforms").toString())
        return (0 until a.length()).map { a.getJSONObject(it) }.map { o ->
            val d = o.getJSONArray("domains")
            Site(o.getString("id"), o.getString("name"), o.getString("home"),
                (0 until d.length()).map { d.getString(it) }, o.getBoolean("signed_in"))
        }
    }

    private fun hosts(domain: String) = listOf(domain, "www.$domain", "m.$domain")

    /** {domain: "name=value; ..."} with the cookies the web view holds for these domains. */
    fun cookies(domains: List<String>): JSONObject {
        val cm = CookieManager.getInstance()
        val out = JSONObject()
        for (d in domains) {
            val seen = LinkedHashMap<String, String>()
            for (h in hosts(d)) {
                cm.getCookie("https://$h")?.split(";")?.forEach { part ->
                    val p = part.trim(); val i = p.indexOf('=')
                    if (i > 0) seen.putIfAbsent(p.substring(0, i), p.substring(i + 1))
                }
            }
            if (seen.isNotEmpty()) out.put(d, seen.entries.joinToString("; ") { "${it.key}=${it.value}" })
        }
        return out
    }

    /** Tells the engine which sites you're signed in to (at start, and after a sign-out). */
    fun sync(bridge: PyObject) {
        val all = JSONArray(bridge.callAttr("platforms").toString())
        for (i in 0 until all.length()) {
            val o = all.getJSONObject(i)
            val d = o.getJSONArray("domains")
            val c = cookies((0 until d.length()).map { d.getString(it) })
            bridge.callAttr("set_signin", o.getString("id"), if (c.length() > 0) c.toString() else null)
        }
    }

    /** "ok", or what went wrong. */
    fun finish(context: Context, site: Site): String? {
        CookieManager.getInstance().flush()
        val r = JSONObject(Engine.get(context).callAttr("set_signin", site.id, cookies(site.domains).toString()).toString())
        return if (r.optBoolean("ok")) null else r.optString("error", "The sign-in didn't work.")
    }

    fun signOut(context: Context, site: Site) {
        val cm = CookieManager.getInstance()
        for (d in site.domains) for (h in hosts(d)) {
            val names = cm.getCookie("https://$h")?.split(";")?.mapNotNull { it.trim().substringBefore("=").ifEmpty { null } }.orEmpty()
            for (n in names) {
                cm.setCookie("https://$h", "$n=; Max-Age=0; Path=/; Domain=.$d")
                cm.setCookie("https://$h", "$n=; Max-Age=0; Path=/")
            }
        }
        cm.flush()
        sync(Engine.get(context)) // sites that share these cookies (Threads and Instagram) follow along
    }
}
