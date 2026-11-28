package org.dedussamosval.alya.ui.search

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.dedussamosval.alya.AppContainer
import org.dedussamosval.alya.data.KIND_RANOBE
import org.dedussamosval.alya.data.SearchHit
import org.dedussamosval.alya.data.userMessage
import org.dedussamosval.alya.data.Volume

data class SearchUi(
    val query: String = "", val hits: List<SearchHit> = emptyList(), val loading: Boolean = false,
    val next: Int = 0, val searched: Boolean = false, val error: String? = null,
    val volumes: List<Volume> = emptyList(),      // список для фильтра
    val selected: Set<Int> = emptySet(),          // выбранные номера томов; пусто = все
)

class SearchViewModel(private val c: AppContainer) : ViewModel() {
    private val _ui = MutableStateFlow(SearchUi(volumes = c.catalog.cached(KIND_RANOBE).orEmpty()))
    val ui: StateFlow<SearchUi> = _ui
    private var job: Job? = null

    init {   // после объявления _ui: порядок важен (как было с dateFormat в читалке)
        if (_ui.value.volumes.isEmpty()) viewModelScope.launch {
            runCatching { c.catalog.load(KIND_RANOBE) }.onSuccess { r -> _ui.update { it.copy(volumes = r.volumes) } }
        }
    }

    fun onQuery(q: String) {
        _ui.update { it.copy(query = q) }
        restart(400)                                  // пауза, пока печатают
    }

    fun setVolumes(v: Set<Int>) {
        _ui.update { it.copy(selected = v) }
        restart(0)                                    // смена фильтра — сразу
    }

    fun retry() = restart(0)

    private fun restart(delayMs: Long) {
        job?.cancel()
        val q = _ui.value.query.trim()
        if (q.length < 2) {
            _ui.update { it.copy(hits = emptyList(), next = 0, loading = false, searched = false, error = null) }
            return
        }
        job = viewModelScope.launch { if (delayMs > 0) delay(delayMs); run(q, 0) }
    }

    fun more() {
        val s = _ui.value
        if (s.next > 0 && !s.loading) job = viewModelScope.launch { run(s.query.trim(), s.next) }
    }

    private suspend fun run(q: String, offset: Int) {
        _ui.update { it.copy(loading = true, error = null) }
        try {
            val selected = _ui.value.selected
            val page = withContext(Dispatchers.IO) { c.api.search(q, offset, selected) }
            _ui.update {
                it.copy(hits = if (offset == 0) page.items else it.hits + page.items,
                    next = page.next, loading = false, searched = true)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            _ui.update { it.copy(loading = false, error = e.userMessage()) }
        }
    }

    /** Читалка уже умеет восстанавливать позицию: кладём туда найденный абзац и просто открываем главу. */
    suspend fun prepareOpen(hit: SearchHit) {
        if (c.catalog.findChapter(hit.chapterId) == null) runCatching { c.catalog.load(KIND_RANOBE) }
        c.settings.saveReaderPosition(hit.chapterId, hit.index, 0)
    }
}