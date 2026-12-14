package org.o3in.android.ui.screens

import android.content.Intent
import android.content.res.Configuration
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import org.o3in.android.LoginActivity
import org.o3in.android.Signins
import org.o3in.android.ui.MainViewModel
import org.o3in.android.ui.nav.Screen
import org.o3in.android.ui.theme.O3inTheme

/** The sites you can sign in to, each with Sign in or Sign out. */
class SigninsScreen(private val vm: MainViewModel) : Screen {
    @Composable
    override fun Content() {
        val state by vm.state.collectAsState()
        val context = LocalContext.current
        SigninsBody(
            sites = state.sites,
            onSignIn = { context.startActivity(Intent(context, LoginActivity::class.java).putExtra(LoginActivity.SITE, it.id)) },
            onSignOut = vm::onSignOut,
        )
    }
}

@Composable
fun SigninsBody(sites: List<Signins.Site>?, onSignIn: (Signins.Site) -> Unit, onSignOut: (Signins.Site) -> Unit) {
    var leaving by remember { mutableStateOf<Signins.Site?>(null) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        ScreenTitle("Sign-ins")
        Text(
            "For stories, private accounts you follow and age-restricted videos. You sign in on the site's own page; " +
                "O3in never sees your password, and uses each sign-in only for its own site. Sign out deletes it.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(bottom = 16.dp),
        )
        if (sites == null) {
            Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(Modifier.semantics { contentDescription = "Loading sites" })
            }
        } else {
            sites.forEachIndexed { i, s ->
                if (i > 0) HorizontalDivider()
                ListItem(
                    headlineContent = { Text(s.name) },
                    supportingContent = { Text(if (s.signedIn) "Signed in" else "Not signed in") },
                    trailingContent = {
                        if (s.signedIn) {
                            OutlinedButton(onClick = { leaving = s },
                                modifier = Modifier.semantics { contentDescription = "Sign out of ${s.name}" }) { Text("Sign out") }
                        } else {
                            FilledTonalButton(onClick = { onSignIn(s) },
                                modifier = Modifier.semantics { contentDescription = "Sign in to ${s.name}" }) { Text("Sign in") }
                        }
                    },
                )
            }
        }
    }

    leaving?.let { s ->
        AlertDialog(
            onDismissRequest = { leaving = null },
            title = { Text("Sign out of ${s.name}?") },
            text = { Text("O3in deletes this sign-in from the phone.") },
            confirmButton = { TextButton(onClick = { leaving = null; onSignOut(s) }) { Text("Sign out") } },
            dismissButton = { TextButton(onClick = { leaving = null }) { Text("Cancel") } },
        )
    }
}

@Preview(name = "Light", showBackground = true)
@Preview(name = "Dark", showBackground = true, uiMode = Configuration.UI_MODE_NIGHT_YES)
@Composable
private fun SigninsPreview() = O3inTheme {
    Surface {
        SigninsBody(listOf(
            Signins.Site("instagram", "Instagram", "", emptyList(), true),
            Signins.Site("youtube", "YouTube", "", emptyList(), false),
            Signins.Site("x", "X", "", emptyList(), false),
        ), {}, {})
    }
}
