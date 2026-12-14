package org.o3in.android.ui

import org.o3in.android.JobView

/** The words and numbers the screens show. Plain functions, so they can be tested on their own. */
object Words {
    fun size(bytes: Double): String = when {
        bytes >= 1e9 -> "%.1f GB".format(bytes / 1e9)
        bytes >= 1e6 -> "%.0f MB".format(bytes / 1e6)
        else -> "%.0f KB".format(bytes / 1e3)
    }

    fun clock(seconds: Double): String {
        val s = seconds.toInt()
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
    }

    fun left(s: Double): String = when {
        s >= 3600 -> "${(s / 3600).toInt()} h ${(s % 3600 / 60).toInt()} min left"
        s >= 60 -> "${(s / 60).toInt()} min left"
        else -> "${maxOf(1, s.toInt())} s left"
    }

    fun status(j: JobView): String = when (j.status) {
        "queued" -> "Waiting"
        "analysing" -> "Reading the post"
        "downloading" -> listOfNotNull("Downloading", j.percent?.let { "${it.toInt()}%" },
            j.speed?.let { size(it) + "/s" }, j.eta?.let { left(it) }).joinToString(" · ")
        "done" -> when {
            j.savedTo == null -> "Saving…"
            j.savedTo.startsWith("not saved") -> "Couldn't save: ${j.savedTo.removePrefix("not saved: ")}"
            else -> "Saved to ${j.savedTo}"
        }
        "failed" -> "Failed · ${j.error ?: "unknown error"}"
        "cancelled" -> "Cancelled"
        else -> j.status
    }

    /** One download as a row in the Queue. */
    fun row(j: JobView): JobRow {
        val working = j.status == "downloading" || j.status == "analysing"
        val moving = j.status == "analysing" || (j.status == "downloading" && j.percent == null)
        return JobRow(
            id = j.id,
            title = j.title,
            status = status(j),
            showBar = working,
            progress = if (working && !moving) ((j.percent ?: 0.0) / 100.0).toFloat().coerceIn(0f, 1f) else null,
            action = when (j.status) {
                "queued" -> JobAction.Cancel
                "failed", "cancelled" -> JobAction.Remove
                else -> null
            },
            failed = j.status == "failed",
        )
    }

    /** Downloads still to finish: the number on the Queue tab. */
    fun active(jobs: List<JobRow>): Int = jobs.count { it.action == JobAction.Cancel || it.showBar }
}
