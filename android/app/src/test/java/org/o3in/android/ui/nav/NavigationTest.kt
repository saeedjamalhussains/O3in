package org.o3in.android.ui.nav

import androidx.compose.runtime.Composable
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class NavigationTest {
    private class Place(val name: String) : Screen {
        @Composable
        override fun Content() {}
        override fun toString() = name
    }

    private val a = Place("A")
    private val b = Place("B")
    private val c = Place("C")

    @Test
    fun startsEmpty() {
        val nav = Navigation()
        assertNull(nav.current)
        assertFalse(nav.canGoBack)
    }

    @Test
    fun pushOnEmptyBecomesCurrent() {
        val nav = Navigation()
        nav.navigate(a)
        assertSame(a, nav.current)
        assertEquals(listOf(a), nav.backstack)
    }

    @Test
    fun backWithOneScreenLeavesTheApp() {
        val nav = Navigation().apply { navigate(a) }
        assertFalse(nav.canGoBack)
        assertFalse(nav.back()) // false: the caller lets the system take the app out of the foreground
        assertEquals(listOf(a), nav.backstack)
    }

    @Test
    fun backOnEmptyDoesNothing() {
        val nav = Navigation()
        assertFalse(nav.back())
        assertNull(nav.current)
    }

    @Test
    fun pushThenBackLeavesItUnchanged() {
        val nav = Navigation().apply { navigate(a); navigate(b) }
        val before = nav.backstack.toList()
        nav.navigate(c)
        assertSame(c, nav.current)
        assertTrue(nav.back())
        assertEquals(before, nav.backstack)
        assertSame(b, nav.current)
    }

    @Test
    fun pushingTheSameScreenTwiceThenBackLeavesItUnchanged() {
        val nav = Navigation().apply { navigate(a); navigate(b) }
        nav.navigate(b)
        assertTrue(nav.back())
        assertEquals(listOf(a, b), nav.backstack)
    }

    @Test
    fun switchToKeepsTheFirstScreenUnderneath() {
        val nav = Navigation().apply { navigate(a) }
        nav.switchTo(b)
        assertEquals(listOf(a, b), nav.backstack)
        nav.switchTo(c)
        assertEquals(listOf(a, c), nav.backstack)
        assertTrue(nav.back())
        assertSame(a, nav.current)
        assertFalse(nav.back())
    }

    @Test
    fun switchToTheFirstScreenClearsTheRest() {
        val nav = Navigation().apply { navigate(a); navigate(b); navigate(c) }
        nav.switchTo(a)
        assertEquals(listOf(a), nav.backstack)
    }

    @Test
    fun switchToOnEmptyBecomesCurrent() {
        val nav = Navigation()
        nav.switchTo(b)
        assertEquals(listOf(b), nav.backstack)
    }
}
