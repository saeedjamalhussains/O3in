package org.o3in.android

import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import java.nio.ByteBuffer

/**
 * Joins a video stream and its sound into one file with Android's own MediaMuxer, copying every
 * sample as it is (nothing is decoded or re-encoded). O3in's Python engine calls these two
 * methods by name (merge.MUXER); each returns null when done, or a sentence saying why not.
 */
class Muxer {

    fun merge(video: String, audio: String, out: String, container: String): String? {
        if (container != "mp4") return "Android can only join video and sound into MP4"
        return join(listOf(Source(video, "video/"), Source(audio, "audio/")), out, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
    }

    @Suppress("FunctionName") // the name Python calls
    fun extract_audio(src: String, out: String): String? {
        val format = when (out.substringAfterLast('.').lowercase()) {
            "m4a", "mp4", "aac" -> MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4
            "ogg", "opus" -> MediaMuxer.OutputFormat.MUXER_OUTPUT_OGG
            else -> return "Android can't write .${out.substringAfterLast('.')} files"
        }
        return join(listOf(Source(src, "audio/")), out, format)
    }

    private class Source(val path: String, val kind: String) {
        val extractor = MediaExtractor()
        var outTrack = -1
        var buffer: ByteBuffer = ByteBuffer.allocate(0)
        var done = false
    }

    private fun join(sources: List<Source>, out: String, format: Int): String? {
        var muxer: MediaMuxer? = null
        try {
            muxer = MediaMuxer(out, format)
            for (s in sources) {
                s.extractor.setDataSource(s.path)
                val track = (0 until s.extractor.trackCount).firstOrNull {
                    s.extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME)?.startsWith(s.kind) == true
                } ?: return "No ${s.kind.trimEnd('/')} track in ${s.path.substringAfterLast('/')}"
                s.extractor.selectTrack(track)
                val f = s.extractor.getTrackFormat(track)
                if (s.kind == "video/" && f.containsKey(MediaFormat.KEY_ROTATION)) {
                    muxer.setOrientationHint(f.getInteger(MediaFormat.KEY_ROTATION))
                }
                val size = if (f.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) f.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE) else 0
                s.buffer = ByteBuffer.allocateDirect(maxOf(size, 8 shl 20))
                s.outTrack = muxer.addTrack(f)
            }
            muxer.start()
            val info = MediaCodec.BufferInfo()
            // Write the samples in time order across both streams, so the file plays and seeks well.
            while (true) {
                val next = sources.filter { !it.done }.minByOrNull { it.extractor.sampleTime } ?: break
                val ex = next.extractor
                val n = ex.readSampleData(next.buffer, 0)
                if (n < 0) { next.done = true; continue }
                info.set(0, n, ex.sampleTime,
                    if (ex.sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0)
                muxer.writeSampleData(next.outTrack, next.buffer, info)
                if (!ex.advance()) next.done = true
            }
            muxer.stop()
            return null
        } catch (e: Exception) {
            return "Android couldn't join the streams: ${e.message ?: e.javaClass.simpleName}"
        } finally {
            try { muxer?.release() } catch (_: Exception) {}
            sources.forEach { try { it.extractor.release() } catch (_: Exception) {} }
        }
    }
}
