package org.dedussamosval.alya.data

import android.content.Context
import kotlin.coroutines.coroutineContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.job
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FilterInputStream
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import java.util.zip.ZipInputStream
import java.util.zip.ZipException
import org.dedussamosval.alya.formats.ChapterFiles
import org.dedussamosval.alya.formats.FormatException
import org.dedussamosval.alya.formats.Manifest

class WifiOnlyException : IOException("Включён режим «только по Wi-Fi»")

data class CatalogResult(val volumes: List<Volume>, val offline: Boolean)

class CatalogRepository(private val api: Api, private val files: FileStore) {

    private val memory = ConcurrentHashMap<String, List<Volume>>()

    /** Онлайн — берём с сервера и кэшируем на диск; нет сети — отдаём последний сохранённый список. */
    suspend fun load(kind: String): CatalogResult = withContext(Dispatchers.IO) {
        try {
            val json = api.volumesJson(kind)
            val volumes = parseVolumes(kind, json)
            memory[kind] = volumes
            runCatching { files.catalogFile(kind).writeText(json) }
            files.pruneStale(volumes.flatMap { it.chapters }, kind)
            CatalogResult(volumes, offline = false)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            val cached = cached(kind) ?: throw e
            CatalogResult(cached, offline = true)
        }
    }

    /** Последний известный список (память → диск) или null. */
    fun cached(kind: String): List<Volume>? {
        memory[kind]?.let { return it }
        val f = files.catalogFile(kind)
        if (!f.exists()) return null
        return runCatching { parseVolumes(kind, f.readText()) }.getOrNull()?.also { memory[kind] = it }
    }

    fun findChapter(id: Int): Chapter? =
        listOf(KIND_MANGA, KIND_RANOBE).firstNotNullOfOrNull { kind ->
            cached(kind)?.firstNotNullOfOrNull { v -> v.chapters.firstOrNull { it.id == id } }
        }

    suspend fun ensureChapter(id: Int): Chapter? {
        findChapter(id)?.let { return it }
        for (kind in listOf(KIND_MANGA, KIND_RANOBE)) {
            val result = runCatching { load(kind) }.getOrNull() ?: continue
            if (result.offline) continue   // сети нет, load вернул тот же старый кэш
            result.volumes.flatMap { it.chapters }.firstOrNull { it.id == id }?.let { return it }
        }
        return null
    }

    /** Соседние главы того же раздела по порядку «том → глава». */
    fun neighbors(ch: Chapter): Pair<Chapter?, Chapter?> {
        val ordered = cached(ch.kind).orEmpty()
            .flatMap { it.chapters }
            .sortedWith(compareBy({ it.volumeNumber }, { typeRank(it.type) }, { it.number }))
        val i = ordered.indexOfFirst { it.id == ch.id }
        if (i < 0) return null to null
        return ordered.getOrNull(i - 1) to ordered.getOrNull(i + 1)
    }
}

class ChapterRepository(
    private val context: Context,
    private val api: Api,
    private val files: FileStore,
    private val settings: SettingsStore,
) {
    private val locks = ConcurrentHashMap<Int, Mutex>()

    fun isDownloaded(ch: Chapter) = files.isDownloaded(ch)

    fun file(ch: Chapter): File = files.chapterFile(ch)

    /** Возвращает локальный файл главы, при необходимости скачивая его. Параллельные вызовы для одной главы не дублируют загрузку. */
    suspend fun ensure(ch: Chapter, onProgress: (Float) -> Unit = {}): File = withContext(Dispatchers.IO) {
        val dest = files.chapterFile(ch)
        if (dest.exists()) return@withContext dest
        locks.getOrPut(ch.id) { Mutex() }.withLock {
            if (dest.exists()) return@withLock dest
            if (settings.flow.first().wifiOnly && !Net.isUnmetered(context)) throw WifiOnlyException()
            val tmp = File(dest.path + ".part")
            try {
                api.downloadChapter(ch.id, tmp, onProgress)
                if (!tmp.renameTo(dest)) throw IOException("Не удалось сохранить файл главы")
            } finally {
                if (tmp.exists()) tmp.delete()
            }
            dest
        }
    }

    suspend fun ensureStreaming(
        ch: Chapter,
        pagesDir: File,
        onManifest: (Manifest) -> Unit,
        onPage: (File) -> Unit,
        onProgress: (Float) -> Unit,
    ): File = withContext(Dispatchers.IO) {
        val dest = files.chapterFile(ch)
        if (dest.exists()) return@withContext dest
        locks.getOrPut(ch.id) { Mutex() }.withLock {
            if (dest.exists()) return@withLock dest
            if (settings.flow.first().wifiOnly && !Net.isUnmetered(context)) throw WifiOnlyException()
            val tmp = File(dest.path + ".part")
            val call = api.chapterCall(ch.id)
            // блокирующее чтение OkHttp само не прервётся при отмене корутины — отменяем вызов явно
            val handle = coroutineContext.job.invokeOnCompletion { if (it != null) call.cancel() }
            try {
                call.execute().use { r ->
                    if (!r.isSuccessful) throw api.failure(r)
                    val body = r.body ?: throw ApiException("Пустой ответ сервера")
                    val total = body.contentLength()
                    var done = 0L
                    tmp.outputStream().buffered().use { out ->
                        val tee = object : FilterInputStream(body.byteStream()) {
                            override fun read(): Int = super.read().also { if (it >= 0) { out.write(it); done++ } }
                            override fun read(b: ByteArray, off: Int, len: Int): Int =
                                super.read(b, off, len).also {
                                    if (it > 0) {
                                        out.write(b, off, it); done += it
                                        if (total > 0) onProgress(done.toFloat() / total)
                                    }
                                }
                        }
                        try {
                            val zin = ZipInputStream(tee)
                            pagesDir.mkdirs()
                            while (true) {
                                val e = zin.nextEntry ?: break
                                ensureActive()
                                if (e.isDirectory) continue
                                if (e.name == "manifest.json") {
                                    onManifest(ChapterFiles.parseManifest(zin.readBytes().toString(Charsets.UTF_8)))
                                } else if (e.name.startsWith("pages/")) {
                                    val name = File(e.name).name              // так же, как в extractEntry
                                    val part = File(pagesDir, "$name.part")
                                    part.outputStream().use { zin.copyTo(it) }
                                    val dst = File(pagesDir, name)
                                    if (part.renameTo(dst)) onPage(dst)
                                }
                            }
                            val sink = ByteArray(64 * 1024)
                            while (tee.read(sink) >= 0) { }   // дочитать central directory: файл на диске должен быть целым
                        } catch (e: ZipException) {
                            throw FormatException("Повреждённый файл: ${e.message}")
                        }
                    }
                }
                if (!tmp.renameTo(dest)) throw IOException("Не удалось сохранить файл главы")
            } finally {
                handle.dispose()
                if (tmp.exists()) tmp.delete()
                if (!dest.exists()) {   // загрузка не завершилась: убираем недописанные страницы
                    pagesDir.listFiles { f -> f.name.endsWith(".part") }?.forEach { it.delete() }
                }
            }
            dest
        }
    }

    fun delete(ch: Chapter) {
        files.chapterFile(ch).delete()
        files.pagesDirFor(ch).deleteRecursively()
    }
}
