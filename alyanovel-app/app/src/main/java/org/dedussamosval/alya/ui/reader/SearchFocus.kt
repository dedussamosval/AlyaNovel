package org.dedussamosval.alya.ui.reader

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString

private val WORD = Regex("[\\p{L}\\p{N}_]+")

/** ё->е той же длины: позиции в тексте не сдвигаются (так же делает сервер). */
private fun foldYo(s: String) = s.replace('ё', 'е').replace('Ё', 'Е')

/** Те же правила, что в server/search.py: грубое отрезание окончаний. */
private fun stemWord(w: String): String {
    val n = w.length
    return if (n <= 3) w else if (n <= 5) w.substring(0, n - 1) else w.substring(0, n - 2)
}

/** Основы слов запроса — как их ищет сервер (слова от 2 букв, не больше 6). */
fun searchStems(query: String): List<String> =
    WORD.findAll(foldYo(query).lowercase()).map { it.value }
        .filter { it.length >= 2 }.map(::stemWord).take(6).toList()

/** Подсвечивает слова, начинающиеся с любой из основ (без учёта регистра и «ё»). */
fun highlightStems(text: String, stems: List<String>, color: Color): AnnotatedString {
    if (stems.isEmpty()) return AnnotatedString(text)
    val rx = Regex(
        "(?<![\\p{L}\\p{N}_])(?:" + stems.joinToString("|") { Regex.escape(it) } + ")[\\p{L}\\p{N}_]*",
        RegexOption.IGNORE_CASE,
    )
    val folded = foldYo(text)
    return buildAnnotatedString {
        append(text)
        rx.findAll(folded).forEach { addStyle(SpanStyle(background = color), it.range.first, it.range.last + 1) }
    }
}