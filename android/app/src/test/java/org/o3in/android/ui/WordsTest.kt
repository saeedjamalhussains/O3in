package org.o3in.android.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.o3in.android.JobView

class WordsTest {
    private fun job(status: String, percent: Double? = null, speed: Double? = null, eta: Double? = null,
                    error: String? = null, savedTo: String? = null) =
        JobView(1, "Title", status, percent, speed, eta, error, savedTo)

    @Test
    fun sizes() {
        assertEquals("1.5 GB", Words.size(1.5e9))
        assertEquals("24 MB", Words.size(24e6))
        assertEquals("900 KB", Words.size(9e5))
    }

    @Test
    fun clocks() {
        assertEquals("0:05", Words.clock(5.0))
        assertEquals("12:04", Words.clock(724.0))
        assertEquals("1:02:03", Words.clock(3723.0))
    }

    @Test
    fun timeLeft() {
        assertEquals("1 s left", Words.left(0.2))
        assertEquals("2 min left", Words.left(150.0))
        assertEquals("1 h 5 min left", Words.left(3900.0))
    }

    @Test
    fun statusWords() {
        assertEquals("Waiting", Words.status(job("queued")))
        assertEquals("Downloading · 42% · 3 MB/s · 1 min left", Words.status(job("downloading", 42.5, 3e6, 70.0)))
        assertEquals("Saving…", Words.status(job("done")))
        assertEquals("Saved to Downloads/O3in", Words.status(job("done", savedTo = "Downloads/O3in")))
        assertEquals("Couldn't save: disk full", Words.status(job("done", savedTo = "not saved: disk full")))
        assertEquals("Failed · unknown error", Words.status(job("failed")))
    }

    @Test
    fun rows() {
        val waiting = Words.row(job("queued"))
        assertEquals(JobAction.Cancel, waiting.action)
        assertFalse(waiting.showBar)

        val reading = Words.row(job("analysing"))
        assertTrue(reading.showBar)
        assertNull(reading.progress) // a moving bar

        val going = Words.row(job("downloading", 50.0))
        assertEquals(0.5f, going.progress!!, 0.001f)
        assertNull(going.action)

        val failed = Words.row(job("failed", error = "nope"))
        assertEquals(JobAction.Remove, failed.action)
        assertTrue(failed.failed)

        assertEquals(3, Words.active(listOf(waiting, reading, going, failed)))
    }
}
