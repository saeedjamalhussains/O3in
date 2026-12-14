package org.o3in.android.ui

import android.graphics.Bitmap
import org.o3in.android.Signins

/** Everything the screens show. One value, replaced as a whole when anything changes. */
data class UiState(
    val link: String = "",
    val reading: Boolean = false,
    val note: Note? = null,
    val post: Post? = null,
    val quality: Int = 0,
    val folder: String = "",
    val jobs: List<JobRow> = emptyList(),
    val update: Update? = null,
    val version: String = "",
    /** Null while the list is loading. */
    val sites: List<Signins.Site>? = null,
)

/** A line under the link: an error, or a word about what just happened. */
data class Note(val text: String, val error: Boolean)

/** What the link points to. */
data class Post(
    val links: List<String>,
    val title: String,
    val meta: String,
    val qualities: List<Quality> = emptyList(),
    val action: String = "Download",
    val thumb: Bitmap? = null,
)

/** One choice of quality: [height] in pixels, [size] like "about 24 MB" when known. */
data class Quality(val height: Int, val label: String, val size: String?)

data class Update(val version: String, val url: String)

enum class JobAction { Cancel, Remove }

data class JobRow(
    val id: Int,
    val title: String,
    val status: String,
    val showBar: Boolean,
    /** 0..1, or null for a bar that keeps moving because the size isn't known yet. */
    val progress: Float?,
    val action: JobAction?,
    val failed: Boolean = false,
)
