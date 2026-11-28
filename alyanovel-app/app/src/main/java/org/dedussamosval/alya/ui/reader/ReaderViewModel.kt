package org.dedussamosval.alya.ui.reader

import android.graphics.BitmapFactory
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.dedussamosval.alya.AppContainer
import org.dedussamosval.alya.data.Bookmark
import org.dedussamosval.alya.data.Chapter
import org.dedussamosval.alya.data.Keys
import org.dedussamosval.alya.data.ReaderPosition
import org.dedussamosval.alya.data.isRetryable
import org.dedussamosval.alya.data.userMessage
import org.dedussamosval.alya.formats.ChapterFiles
import org.dedussamosval.alya.formats.FormatException
import org.dedussamosval.alya.formats.Manifest
import org.dedussamosval.alya.formats.parseImageLine
import java.io.File
import java.io.IOException
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.UUID

sealed interface ReaderItem {
    data class Paragraph(val text: String) : ReaderItem

    /** aspect = ширина / высота: заранее известен, поэтому список не «прыгает», пока картинка грузится. */
    data class Picture(val file: File, val aspect: Float, val caption: String) : ReaderItem

    data class Missing(val caption: String) : ReaderItem
    /** Шапка главы: номер главы, название, дата публикации **/
    data class Header(val label: String, val title: String, val date: String?) : ReaderItem
}

sealed interface ReaderState {
    data class Loading(val progress: Float? = null) : ReaderState
    data class Error(val message: String, val retryable: Boolean = false) : ReaderState

    /** [done] = false, пока дочитываются остальные части текста — начало главы уже можно читать. */
    data class Ready(val items: List<ReaderItem>, val isManga: Boolean, val done: Boolean,
                     val total: Int? = null) : ReaderState      // total — число страниц из манифеста
}

class ReaderViewModel(private val c: AppContainer, private val chapterId: Int) : ViewModel() {

    private val _state = MutableStateFlow<ReaderState>(ReaderState.Loading())
    val state: StateFlow<ReaderState> = _state

    private val dateFormat = DateTimeFormatter
        .ofPattern("d MMMM yyyy, HH:mm", Locale.forLanguageTag("ru"))
        .withZone(ZoneId.systemDefault())   // перевод в часовой пояс телефона

    val chapter: Chapter? = c.catalog.findChapter(chapterId)
    val neighbors: Pair<Chapter?, Chapter?> = chapter?.let { c.catalog.neighbors(it) } ?: (null to null)

    val bookmarks: StateFlow<List<Bookmark>> =
        c.bookmarks.forChapter(chapterId).stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    private var deleteOnClose = false


    init {
        load()
    }

    private fun headerOf(ch: Chapter) = ReaderItem.Header(
        label = ch.label,
        title = ch.title,
        date = if (ch.created > 0) dateFormat.format(Instant.ofEpochSecond(ch.created)) else null,
    )

    private fun load() {
        val ch = chapter
        if (ch == null) {
            _state.value = ReaderState.Error("Глава не найдена — вернитесь и обновите список")
            return
        }
        viewModelScope.launch {
            try {
                val prefs = c.settings.flow.first()
                deleteOnClose = !prefs.saveOffline && !c.chapters.isDownloaded(ch)
                val file = if (ch.fmt == "mpx" && !c.chapters.isDownloaded(ch)) streamManga(ch)
                            else c.chapters.ensure(ch) { p -> _state.value = ReaderState.Loading(p) }
                c.settings.markRead(ch.id)
                withContext(Dispatchers.IO) {
                    if (ch.fmt == "mtx") loadText(ch, file) else loadPages(ch, file)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                android.util.Log.e("Reader", "load failed", e)
                _state.value = ReaderState.Error(e.userMessage(), e.isRetryable())
            }
        }
    }

    fun retry() {
        _state.value = ReaderState.Loading()
        load()
    }

    /** Ранобэ: первая часть текста показывается сразу, остальные дорисовываются по мере чтения. */
    private fun loadText(ch: Chapter, file: File) {
        val manifest = ChapterFiles.readManifest(file)
        val parts = ChapterFiles.mtxPartNames(manifest)
        val items = ArrayList<ReaderItem>()
        items += headerOf(ch)
        val picturesDir = c.files.pagesDirFor(ch)
        parts.forEachIndexed { index, name ->
            items += textItems(file, manifest, ChapterFiles.readText(file, name), picturesDir)
            _state.value = ReaderState.Ready(items.toList(), isManga = false, done = index == parts.lastIndex)
        }
    }

    private fun textItems(file: File, manifest: Manifest, text: String, dir: File): List<ReaderItem> {
        val out = ArrayList<ReaderItem>()
        for (raw in text.split('\n')) {
            val line = raw.trim()
            if (line.isEmpty()) continue
            val image = parseImageLine(line)
            if (image == null) {
                out += ReaderItem.Paragraph(line)
                continue
            }
            out += try {
                val f = ChapterFiles.extractMtxImage(file, manifest, image.number, dir)
                ReaderItem.Picture(f, aspectOf(f), image.caption)
            } catch (e: FormatException) {
                ReaderItem.Missing(image.caption) // битая иллюстрация не ломает всю главу
            }
        }
        return out
    }

    /** Манга: страницы идут сплошной лентой сверху вниз. */
    private fun loadPages(ch: Chapter, file: File) {
        val manifest = ChapterFiles.readManifest(file)
        val pages = ChapterFiles.extractMpxPages(file, manifest, c.files.pagesDirFor(ch))
        val items = listOf<ReaderItem>(headerOf(ch)) + pages.map{ ReaderItem.Picture(it, aspectOf(it), "") }
        _state.value = ReaderState.Ready(items, isManga = true, done = true)
    }

    /** Манга: грузим архив и параллельно читаем манифест и первую страницу */
    private suspend fun streamManga(ch: Chapter): File {
        val items = ArrayList<ReaderItem>().apply { add(headerOf(ch)) }
        var total: Int? = null
        var manifestSeen = false
        return c.chapters.ensureStreaming(
            ch, c.files.pagesDirFor(ch),
            onManifest = { total = it.pages.size; manifestSeen = true },
            onPage = { f ->
                if (manifestSeen) {     // страница раньше манифеста — не показываем, подхватит итоговый loadPages
                    items += ReaderItem.Picture(f, aspectOf(f), "")
                    _state.value = ReaderState.Ready(items.toList(), isManga = true, done = false, total = total)
                }
            },
            onProgress = { p -> if (items.size == 1) _state.value = ReaderState.Loading(p) },
        )
    }

    private fun aspectOf(f: File): Float {
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(f.path, o)
        return if (o.outWidth > 0 && o.outHeight > 0) o.outWidth.toFloat() / o.outHeight else 0.75f
    }

    fun toggleBookmark(index: Int) {
        val s = _state.value as? ReaderState.Ready ?: return
        val item = s.items.getOrNull(index) ?: return
        val existing = bookmarks.value.firstOrNull { it.itemIndex == index }
        val preview = when (item) {
            is ReaderItem.Paragraph -> item.text.take(80)
            is ReaderItem.Header -> item.label
            is ReaderItem.Picture -> item.caption.ifBlank { if (s.isManga) "Страница $index" else "Иллюстрация" }
            is ReaderItem.Missing -> item.caption.ifBlank { "Иллюстрация" }
        }
        viewModelScope.launch(Dispatchers.IO) {
            if (existing != null) c.bookmarks.remove(existing.id)
            else c.bookmarks.add(Bookmark(UUID.randomUUID().toString(), chapterId, index, preview, System.currentTimeMillis()))
        }
    }

    fun removeBookmark(b: Bookmark) {
        viewModelScope.launch(Dispatchers.IO) { c.bookmarks.remove(b.id) }
    }

    suspend fun awaitItem(index: Int) {
        _state.first { it is ReaderState.Ready && (index < it.items.size || it.done) }
    }

    suspend fun getReaderPosition(): ReaderPosition? = c.settings.getReaderPosition(chapterId)

    fun saveReaderPosition(index: Int, offset: Int) {
        viewModelScope.launch {
            c.settings.saveReaderPosition(chapterId, index, offset)
        }
    }

    fun clearReaderPosition() {
        viewModelScope.launch {
            c.settings.clearReaderPosition(chapterId)
        }
    }

    // ───── оформление текста (общие настройки: те же, что в «Настройки → Оформление») ─────
    fun setFontSize(v: Int) {
        viewModelScope.launch { c.settings.set(Keys.FONT_SIZE, v) }
    }

    fun setFontFamily(v: String) {
        viewModelScope.launch { c.settings.set(Keys.FONT_FAMILY, v) }
    }

    fun setMangaMode(v: String) {
        viewModelScope.launch { c.settings.set(Keys.MANGA_MODE, v) }
    }

    fun setLineSpacing(v: Int) {
        viewModelScope.launch { c.settings.set(Keys.LINE_SPACING, v) }
    }

    fun setFastScrollbar(v: Boolean) {
        viewModelScope.launch { c.settings.set(Keys.FAST_SCROLLBAR, v) }
    }

    override fun onCleared() {
        // Режим «не сохранять прочитанное»: если глава скачана только ради чтения — удаляем её при выходе
        if (deleteOnClose) chapter?.let { c.chapters.delete(it) }
    }
}
