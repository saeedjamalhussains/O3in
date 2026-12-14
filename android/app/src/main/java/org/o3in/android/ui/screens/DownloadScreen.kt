package org.o3in.android.ui.screens

import android.Manifest
import android.content.pm.PackageManager
import android.content.res.Configuration
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import org.o3in.android.ui.MainViewModel
import org.o3in.android.ui.Note
import org.o3in.android.ui.Post
import org.o3in.android.ui.Quality
import org.o3in.android.ui.UiState
import org.o3in.android.ui.Update
import org.o3in.android.ui.nav.Screen
import org.o3in.android.ui.theme.AppIcons
import org.o3in.android.ui.theme.O3inTheme

/** Paste or share a link, pick a quality, download. One main action: Download. */
class DownloadScreen(private val vm: MainViewModel) : Screen {
    @Composable
    override fun Content() {
        val state by vm.state.collectAsState()
        val context = LocalContext.current
        val clipboard = LocalClipboardManager.current
        val pickFolder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { tree ->
            if (tree != null) vm.onPickFolder(tree)
        }
        // Progress shows in a notification; ask once, and download either way.
        val askNotify = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
        DownloadBody(
            state = state,
            onLink = vm::onLink,
            onPaste = { vm.onPaste(clipboard.getText()?.text) },
            onQuality = vm::onQuality,
            onPickFolder = { pickFolder.launch(null) },
            onResetFolder = { vm.onPickFolder(null) },
            onDownload = {
                if (context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                    askNotify.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
                vm.onDownload()
            },
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun DownloadBody(
    state: UiState,
    onLink: (String) -> Unit,
    onPaste: () -> Unit,
    onQuality: (Int) -> Unit,
    onPickFolder: () -> Unit,
    onResetFolder: () -> Unit,
    onDownload: () -> Unit,
) {
    val focus = LocalFocusManager.current
    Column(
        Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
    ) {
        ScreenTitle("Download")
        state.update?.let { UpdateBanner(it) }

        OutlinedTextField(
            value = state.link,
            onValueChange = onLink,
            label = { Text("Link") },
            placeholder = { Text("Paste a link") },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { focus.clearFocus() }),
            trailingIcon = {
                if (state.link.isEmpty()) {
                    TextButton(onClick = onPaste, modifier = Modifier.padding(end = 4.dp)) { Text("Paste") }
                } else {
                    IconButton(onClick = { onLink("") }) { Icon(Icons.Filled.Close, contentDescription = "Clear link") }
                }
            },
            modifier = Modifier.fillMaxWidth(),
        )

        if (state.reading) {
            LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 12.dp))
            Text("Reading the link…", style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 8.dp))
        }
        state.note?.let { note ->
            Text(
                note.text,
                style = MaterialTheme.typography.bodyMedium,
                color = if (note.error) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 8.dp).semantics { liveRegion = LiveRegionMode.Polite },
            )
        }

        val post = state.post
        if (post == null) {
            if (!state.reading && state.link.isEmpty() && state.note == null) {
                Text(
                    "Share a post to O3in from any app, or paste its link here.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 12.dp),
                )
            }
        } else {
            Spacer(Modifier.height(16.dp))
            PostCard(post)

            if (post.qualities.isNotEmpty()) {
                SectionTitle("Quality")
                Column(Modifier.selectableGroup()) {
                    for (q in post.qualities) QualityRow(q, selected = q.height == state.quality) { onQuality(q.height) }
                }
            }

            SectionTitle("Save to")
            ListItem(
                headlineContent = { Text(state.folder) },
                leadingContent = { Icon(AppIcons.Folder, contentDescription = null) },
                trailingContent = { Text("Change", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge) },
                colors = ListItemDefaults.colors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                modifier = Modifier
                    .clip(MaterialTheme.shapes.medium)
                    // Tap to choose a folder; long press goes back to Downloads/O3in.
                    .combinedClickable(
                        onClickLabel = "Choose a folder",
                        onLongClickLabel = "Save to Downloads/O3in",
                        onLongClick = onResetFolder,
                        onClick = onPickFolder,
                    ),
            )

            Button(
                onClick = onDownload,
                modifier = Modifier.fillMaxWidth().padding(top = 24.dp).heightIn(min = 56.dp),
            ) {
                Icon(AppIcons.Download, contentDescription = null)
                Spacer(Modifier.width(8.dp))
                Text(post.action, style = MaterialTheme.typography.titleMedium)
            }
        }

        if (state.version.isNotEmpty()) {
            Text(
                "O3in ${state.version}",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.align(Alignment.CenterHorizontally).padding(vertical = 24.dp),
            )
        }
    }
}

@Composable
private fun UpdateBanner(update: Update) {
    val uri = LocalUriHandler.current
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
        modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp),
    ) {
        Row(Modifier.padding(start = 16.dp, end = 8.dp, top = 4.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("O3in ${update.version} is available", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
            TextButton(onClick = { uri.openUri(update.url) }) { Text("Update") }
        }
    }
}

@Composable
private fun PostCard(post: Post) {
    OutlinedCard(Modifier.fillMaxWidth()) {
        post.thumb?.let { bmp ->
            val image = remember(bmp) { bmp.asImageBitmap() }
            Image(image, contentDescription = null, contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f))
        }
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(post.title, style = MaterialTheme.typography.titleMedium, maxLines = 3, overflow = TextOverflow.Ellipsis)
            if (post.meta.isNotEmpty()) {
                Text(post.meta, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@Composable
private fun QualityRow(q: Quality, selected: Boolean, onSelect: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 56.dp)
            .clip(MaterialTheme.shapes.small)
            .selectable(selected = selected, onClick = onSelect, role = Role.RadioButton)
            .padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = selected, onClick = null)
        Text(q.label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(start = 16.dp).weight(1f))
        q.size?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

// ---------------------------------------------------------------------- previews

private val sample = UiState(
    link = "https://www.youtube.com/watch?v=example",
    folder = "Downloads/O3in",
    version = "1.4.0",
    update = Update("1.4.1", "https://example.com"),
    post = Post(listOf("https://www.youtube.com/watch?v=example"), "A walk through the old town at dusk",
        "YouTube · Someone · 12:04", listOf(Quality(1080, "1080p", "about 240 MB"), Quality(720, "720p", "about 120 MB"),
            Quality(0, "Sound only", "about 9 MB"))),
    quality = 1080,
)

@Preview(name = "Light", showBackground = true)
@Preview(name = "Dark", showBackground = true, uiMode = Configuration.UI_MODE_NIGHT_YES)
@Composable
private fun DownloadPreview() = O3inTheme {
    Surface { DownloadBody(sample, {}, {}, {}, {}, {}, {}) }
}

@Preview(name = "Empty", showBackground = true)
@Composable
private fun DownloadEmptyPreview() = O3inTheme {
    Surface { DownloadBody(UiState(note = Note("That doesn't look like a link.", true)), {}, {}, {}, {}, {}, {}) }
}
