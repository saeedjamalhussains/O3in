package org.o3in.android.ui.nav

import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateListOf

/** A place in the app. Each one draws itself. */
interface Screen {
    @Composable
    fun Content()
}

/**
 * A back stack of screens, after the Navigation chapter of the Ivy Apps Android guidebook (MIT):
 * - pushing onto an empty stack makes that screen the current one;
 * - going back with one screen left does nothing here, so the app leaves the foreground;
 * - pushing a screen and then going back leaves the stack as it was.
 *
 * The stack is Compose state, so the UI redraws when it changes.
 */
class Navigation {
    private val stack = mutableStateListOf<Screen>()

    val backstack: List<Screen> get() = stack
    val current: Screen? get() = stack.lastOrNull()

    /** True when going back stays in the app. */
    val canGoBack: Boolean get() = stack.size > 1

    fun navigate(screen: Screen) {
        stack.add(screen)
    }

    /** Goes back one screen. False when there is nothing to go back to: the app should leave. */
    fun back(): Boolean {
        if (stack.size <= 1) return false
        stack.removeAt(stack.lastIndex)
        return true
    }

    /**
     * For the bottom bar: show a top-level place. The first screen stays at the bottom of the
     * stack, so Back from another place returns there before the app leaves.
     */
    fun switchTo(screen: Screen) {
        if (stack.isEmpty()) { stack.add(screen); return }
        val root = stack.first()
        if (stack.size == (if (screen == root) 1 else 2) && stack.last() == screen) return
        stack.clear()
        stack.add(root)
        if (screen != root) stack.add(screen)
    }
}
