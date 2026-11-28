package org.dedussamosval.alya.data

import org.dedussamosval.alya.formats.FormatException
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import javax.net.ssl.SSLException

// Порядок веток важен: почти всё здесь наследует IOException.
fun Throwable.userMessage(): String = when (this) {
    is UnauthorizedException -> "Сессия устарела — войдите заново"
    is WifiOnlyException -> "Включён режим «только по Wi-Fi». Подключитесь к Wi-Fi или отключите режим в настройках."
    is ApiException -> when {
        code == 400 -> message ?: "Некорректный запрос"
        code == 404 -> "Не найдено на сервере — возможно, это удалили. Обновите список."
        code == 408 || code == 429 -> "Слишком много запросов — подождите немного и повторите"
        code in 400..499 -> message ?: "Ошибка запроса ($code)"
        code in 500..599 -> "Сервер временно недоступен (ошибка $code). Попробуйте позже."
        else -> message ?: "Ошибка сервера"
    }
    is SocketTimeoutException -> "Сервер слишком долго отвечает. Проверьте интернет и повторите."
    is UnknownHostException, is ConnectException -> "Нет соединения с сервером"
    is SSLException -> "Не удалось установить защищённое соединение"
    is FormatException -> message ?: "Файл повреждён"
    is IOException -> "Ошибка сети. Проверьте подключение."
    else -> "Что-то пошло не так"
}

// Есть ли смысл показывать "Повторить": сеть и 5xx — да; 400/404/формат/авторизация — нет.
fun Throwable.isRetryable(): Boolean = when (this) {
    is UnauthorizedException, is WifiOnlyException, is FormatException -> false
    is ApiException -> code >= 500 || code == 408 || code == 429
    is IOException -> true
    else -> false
}