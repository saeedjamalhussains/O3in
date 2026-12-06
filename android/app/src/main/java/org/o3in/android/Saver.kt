package org.o3in.android

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.webkit.MimeTypeMap
import java.io.File

/**
 * Moves a finished download out of the app's private folder to where the person wants it:
 * Downloads/O3in by default, or a folder they picked. The only setting O3in keeps is that folder.
 */
object Saver {
    private const val PREFS = "settings"
    private const val FOLDER = "folder"

    fun folder(context: Context): Uri? =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(FOLDER, null)?.let(Uri::parse)

    fun setFolder(context: Context, tree: Uri?) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().apply {
            if (tree == null) remove(FOLDER) else putString(FOLDER, tree.toString())
        }.apply()
    }

    /** "Downloads/O3in", or the picked folder's name as the Files app shows it. */
    fun folderName(context: Context): String {
        val tree = folder(context) ?: return context.getString(R.string.downloads_folder)
        val id = DocumentsContract.getTreeDocumentId(tree)
        return id.substringAfter(':').ifEmpty { id.substringBefore(':') }.let { if (it == "primary") "Phone storage" else it }
    }

    /** Copies the file and deletes the private copy. Returns where it went, or throws. */
    fun save(context: Context, file: File): Uri {
        val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase())
            ?: "application/octet-stream"
        val tree = folder(context)
        val target = if (tree != null) intoTree(context, tree, file.name, mime) else intoDownloads(context, file.name, mime)
        context.contentResolver.openOutputStream(target)!!.use { out -> file.inputStream().use { it.copyTo(out, 1 shl 20) } }
        if (tree == null) {
            context.contentResolver.update(target, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
        }
        file.delete()
        return target
    }

    private fun intoDownloads(context: Context, name: String, mime: String): Uri {
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, name)
            put(MediaStore.Downloads.MIME_TYPE, mime)
            put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/O3in")
            put(MediaStore.Downloads.IS_PENDING, 1) // hidden from other apps until it is complete
        }
        return context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
            ?: error("Android wouldn't create the file in Downloads")
    }

    private fun intoTree(context: Context, tree: Uri, name: String, mime: String): Uri {
        val parent = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
        return DocumentsContract.createDocument(context.contentResolver, parent, mime, name)
            ?: error("Android wouldn't create the file in the chosen folder")
    }
}
