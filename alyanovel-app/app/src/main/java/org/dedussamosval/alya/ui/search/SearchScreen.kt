package org.dedussamosval.alya.ui.search

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.FilterList
import androidx.compose.material.icons.rounded.Clear
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.dedussamosval.alya.data.SearchHit
import org.dedussamosval.alya.data.Volume
import org.dedussamosval.alya.ui.appViewModel
import org.dedussamosval.alya.ui.components.EmptyState

private fun snippetText(s: String, color: Color): AnnotatedString = buildAnnotatedString {
    var open = -1
    for (ch in s) when (ch) {
        '\u0001' -> open = length
        '\u0002' -> { if (open >= 0) addStyle(SpanStyle(background = color), open, length); open = -1 }
        else -> append(ch)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SearchScreen(onBack: () -> Unit, onOpenHit: (SearchHit, String) -> Unit) {
    val vm = appViewModel { SearchViewModel(it) }
    val ui by vm.ui.collectAsState()
    val scope = rememberCoroutineScope()
    val hl = MaterialTheme.colorScheme.primary.copy(alpha = 0.3f)
    var showFilter by rememberSaveable { mutableStateOf(false) }

    Column(Modifier.fillMaxSize().statusBarsPadding().imePadding()) {
        Row(
            Modifier.fillMaxWidth().padding(start = 4.dp, end = 4.dp, top = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "Назад")
            }
            OutlinedTextField(
                value = ui.query,
                onValueChange = vm::onQuery,
                singleLine = true,
                placeholder = { Text("Поиск по всем томам ранобэ") },
                trailingIcon = {
                    if (ui.query.isNotEmpty()) {
                        IconButton(onClick = { vm.onQuery("") }) {
                            Icon(Icons.Rounded.Clear, contentDescription = "Очистить")
                        }
                    }
                },
                modifier = Modifier.weight(1f),
            )
            IconButton(onClick = { showFilter = true }, enabled = ui.volumes.isNotEmpty()) {
                BadgedBox(badge = { if (ui.selected.isNotEmpty()) Badge { Text(ui.selected.size.toString()) } }) {
                    Icon(Icons.Rounded.FilterList, contentDescription = "Фильтр по томам")
                }
            }
        }
        if (ui.selected.isNotEmpty()) {
            Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "Тома: " + ui.selected.sorted().joinToString(", "),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f),
                )
                TextButton(onClick = { vm.setVolumes(emptySet()) }) { Text("Сбросить") }
            }
        }
        Spacer(Modifier.height(8.dp))
        when {
            ui.error != null && ui.hits.isEmpty() ->
                EmptyState(title = "Поиск недоступен", subtitle = ui.error,
                    actionLabel = "Повторить", onAction = { vm.retry() })
            ui.searched && ui.hits.isEmpty() && !ui.loading ->
                EmptyState(
                    title = "Ничего не найдено",
                    subtitle = if (ui.selected.isNotEmpty()) "Попробуйте другое слово или сбросьте фильтр по томам"
                    else "Попробуйте другое слово",
                )
            else -> LazyColumn(contentPadding = PaddingValues(bottom = 24.dp)) {
                items(ui.hits, key = { it.chapterId.toLong() * 1_000_000 + it.index }) { h ->
                    Column(
                        Modifier.fillMaxWidth()
                            .clickable { scope.launch { vm.prepareOpen(h); onOpenHit(h, ui.query.trim()) } }
                            .padding(horizontal = 16.dp, vertical = 10.dp),
                    ) {
                        Text("Том ${h.volume} · ${h.label}" + if (h.title.isNotBlank()) " · ${h.title}" else "",
                            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                        Text(snippetText(h.snippet, hl), style = MaterialTheme.typography.bodyMedium)
                    }
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                }
                if (ui.next > 0) item(key = "more") {
                    LaunchedEffect(ui.next) { vm.more() }                 // догрузка при доскролле
                    Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(Modifier.size(24.dp))
                    }
                }
            }
        }
    }
    if (showFilter) {
        VolumeFilterSheet(ui.volumes, ui.selected, onChange = vm::setVolumes, onDismiss = { showFilter = false })
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun VolumeFilterSheet(
    volumes: List<Volume>, selected: Set<Int>,
    onChange: (Set<Int>) -> Unit, onDismiss: () -> Unit,
) {
    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
            Text("Искать в томах", style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(horizontal = 24.dp, vertical = 8.dp))
            CheckRow("Все тома", selected.isEmpty()) { onChange(emptySet()) }
            volumes.sortedBy { it.number }.forEach { v ->
                CheckRow(
                    label = "Том ${v.number}" + if (v.title.isNotBlank()) " · ${v.title}" else "",
                    checked = v.number in selected,
                ) {
                    val next = if (v.number in selected) selected - v.number else selected + v.number
                    onChange(if (next.size == volumes.size) emptySet() else next)   // выбраны все = без фильтра
                }
            }
        }
    }
}

@Composable
private fun CheckRow(label: String, checked: Boolean, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp)
            .toggleable(value = checked, role = Role.Checkbox, onValueChange = { onClick() })
            .padding(horizontal = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(checked = checked, onCheckedChange = null)           // нажатие обрабатывает вся строка
        Text(label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(start = 12.dp))
    }
}