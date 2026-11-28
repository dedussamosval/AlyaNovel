package org.dedussamosval.alya.ui

import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Notifications
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import org.dedussamosval.alya.ui.home.HomeScreen
import org.dedussamosval.alya.App
import org.dedussamosval.alya.ui.notices.NoticesScreen
import org.dedussamosval.alya.ui.reader.ReaderScreen
import org.dedussamosval.alya.ui.search.SearchScreen
import org.dedussamosval.alya.ui.settings.SettingsScreen

private const val READER = "reader/{id}?at={at}&q={q}"

@Composable
fun AppRoot(pendingChapterId: Int? = null, onPendingHandled: () -> Unit = {}) {
    val nav = rememberNavController()
    val context = LocalContext.current
    val catalog = (context.applicationContext as App).container.catalog

    LaunchedEffect(pendingChapterId) {
        val id = pendingChapterId ?: return@LaunchedEffect
        val chapter = catalog.ensureChapter(id)
        if (chapter != null) {
            nav.navigate("reader/$id") { popUpTo(READER) { inclusive = true } }
        } else {
            Toast.makeText(context, "Не удалось найти главу. Проверьте подключение", Toast.LENGTH_SHORT).show()
        }
        onPendingHandled()
    }

    NavHost(navController = nav, startDestination = "tabs") {
        composable("tabs") {
            MainTabs(
                onOpenChapter = { id -> nav.navigate("reader/$id") },
                onOpenAccount = { nav.navigate("account") },
                onOpenSearch = { nav.navigate("search") },
            )
        }
        composable(
            route = READER,
            arguments = listOf(
                navArgument("id") { type = NavType.IntType },
                navArgument("at") { type = NavType.IntType; defaultValue = -1 },
                navArgument("q") { type = NavType.StringType; defaultValue = "" },
            ),
        ) { entry ->
            val id = entry.arguments?.getInt("id") ?: 0
            ReaderScreen(
                chapterId = id,
                focusIndex = entry.arguments?.getInt("at") ?: -1,
                focusQuery = entry.arguments?.getString("q").orEmpty(),
                onBack = { nav.popBackStack() },
                // «Следующая/предыдущая глава» заменяют текущий экран читалки, а не наслаиваются
                onOpenChapter = { other ->
                    nav.navigate("reader/$other") { popUpTo(READER) { inclusive = true } }
                },
            )
        }
        composable("search") {
            SearchScreen(
                onBack = { nav.popBackStack() },
                onOpenHit = { hit, query ->
                    nav.navigate("reader/${hit.chapterId}?at=${hit.index}&q=${Uri.encode(query)}")
                },
            )
        }
    }
    NoticePrompt()
}

private data class Tab(val label: String, val icon: ImageVector)

private val tabs = listOf(
    Tab("Главная", Icons.Rounded.Home),
    Tab("Уведомления", Icons.Rounded.Notifications),
    Tab("Настройки", Icons.Rounded.Settings),
)

@Composable
private fun MainTabs(
    onOpenChapter: (Int) -> Unit,
    onOpenAccount: () -> Unit,
    onOpenSearch: () -> Unit,
) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val snackbar = remember { SnackbarHostState() }
    val homeListState = rememberLazyListState() // чтобы позиция списка не терялась при смене вкладки


    val noticeStore = (LocalContext.current.applicationContext as App).container.notices
    val notices by noticeStore.state.collectAsState()

    // Когда открыта клавиатура, нижнюю панель прячем — поле ввода чата остаётся над клавиатурой
    val imeVisible = WindowInsets.ime.getBottom(LocalDensity.current) > 0

    Scaffold(
        modifier = Modifier.imePadding(),
        snackbarHost = { SnackbarHost(snackbar) },
        bottomBar = {
            if (!imeVisible) {
                NavigationBar {
                    tabs.forEachIndexed { index, item ->
                        NavigationBarItem(
                            selected = tab == index,
                            onClick = { tab = index },
                            icon = {
                                val badge = when (index) { 1 -> notices.unread.size; else -> 0 }
                                if (badge > 0) {
                                    BadgedBox(badge = { Badge { Text(badge.coerceAtMost(99).toString()) } }) {
                                        Icon(item.icon, contentDescription = item.label)
                                    }
                                } else {
                                    Icon(item.icon, contentDescription = item.label)
                                }
                            },
                            label = { Text(item.label) },
                        )
                    }
                }
            }
        },
    ) { padding ->
        Box(Modifier.padding(padding).consumeWindowInsets(padding)) {
            when (tab) {
                0 -> HomeScreen(
                    listState = homeListState,
                    onOpenChapter = onOpenChapter,
                    onOpenSearch = onOpenSearch,
                    snackbar = snackbar,
                )
                1 -> NoticesScreen()
                else -> SettingsScreen(snackbar = snackbar)
            }
        }
    }
}
