package org.o3in.android.ui.screens

import android.content.res.Configuration
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import org.o3in.android.ui.JobAction
import org.o3in.android.ui.JobRow
import org.o3in.android.ui.MainViewModel
import org.o3in.android.ui.nav.Screen
import org.o3in.android.ui.theme.O3inTheme

/** Downloads in progress, waiting, or that need attention. Finished ones leave on their own. */
class QueueScreen(private val vm: MainViewModel) : Screen {
    @Composable
    override fun Content() {
        val state by vm.state.collectAsState()
        QueueBody(state.jobs, onCancel = vm::onCancel, onRemove = vm::onRemove)
    }
}

@Composable
fun QueueBody(jobs: List<JobRow>, onCancel: (Int) -> Unit, onRemove: (Int) -> Unit) {
    if (jobs.isEmpty()) {
        Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
            ScreenTitle("Queue")
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.padding(32.dp)) {
                    Icon(Icons.AutoMirrored.Filled.List, contentDescription = null, modifier = Modifier.size(48.dp),
                        tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("Nothing in the queue", style = MaterialTheme.typography.titleMedium)
                    Text("Downloads you start appear here. They keep going when you leave the app.",
                        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center)
                }
            }
        }
        return
    }
    LazyColumn(
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        modifier = Modifier.fillMaxSize(),
    ) {
        item { ScreenTitle("Queue") }
        items(jobs, key = { it.id }) { job -> JobCard(job, onCancel, onRemove, Modifier.animateItem()) }
    }
}

@Composable
private fun JobCard(job: JobRow, onCancel: (Int) -> Unit, onRemove: (Int) -> Unit, modifier: Modifier = Modifier) {
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(start = 16.dp, end = 8.dp, top = 16.dp, bottom = if (job.action == null) 16.dp else 4.dp)) {
            Text(job.title, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(end = 8.dp))
            Text(job.status, style = MaterialTheme.typography.bodyMedium,
                color = if (job.failed) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp, end = 8.dp))
            if (job.showBar) {
                val bar = Modifier.fillMaxWidth().padding(top = 12.dp, end = 8.dp).semantics { contentDescription = job.status }
                val p = job.progress
                if (p == null) LinearProgressIndicator(bar) else LinearProgressIndicator(progress = { p }, modifier = bar)
            }
            job.action?.let { action ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                    when (action) {
                        JobAction.Cancel -> TextButton(onClick = { onCancel(job.id) }) { Text("Cancel") }
                        JobAction.Remove -> TextButton(onClick = { onRemove(job.id) }) { Text("Remove") }
                    }
                }
            }
        }
    }
}

@Preview(name = "Light", showBackground = true)
@Preview(name = "Dark", showBackground = true, uiMode = Configuration.UI_MODE_NIGHT_YES)
@Composable
private fun QueuePreview() = O3inTheme {
    Surface {
        QueueBody(listOf(
            JobRow(1, "A walk through the old town at dusk", "Downloading · 42% · 3 MB/s · 1 min left", true, 0.42f, null),
            JobRow(2, "Mountain timelapse", "Waiting", false, null, JobAction.Cancel),
            JobRow(3, "Private story", "Failed · Sign in to see this post", false, null, JobAction.Remove, failed = true),
        ), {}, {})
    }
}

@Preview(name = "Empty", showBackground = true)
@Composable
private fun QueueEmptyPreview() = O3inTheme { Surface { QueueBody(emptyList(), {}, {}) } }
