package org.dedussamosval.alya

import android.content.Intent
import android.graphics.Color as AndroidColor
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableStateOf
import android.graphics.BitmapFactory
import androidx.compose.animation.core.Animatable
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.hypot
import org.dedussamosval.alya.data.Prefs
import org.dedussamosval.alya.data.TOS_VERSION
import org.dedussamosval.alya.ui.AppRoot
import org.dedussamosval.alya.ui.onboarding.OnboardingScreen
import org.dedussamosval.alya.ui.theme.AlyaNovelTheme
import org.dedussamosval.alya.data.EXTRA_CHAPTER_ID

class MainActivity : ComponentActivity() {

    // Системный сплэш держится, пока не прочитаны настройки
    @Volatile private var ready = false

    // Глава из уведомления
    private var pendingChapterId by mutableStateOf<Int?>(null)

    private fun handleIntent(intent: Intent?) {
        val id = intent?.getIntExtra(EXTRA_CHAPTER_ID, -1) ?: -1
        if (id > 0) {
            pendingChapterId = id
            intent?.removeExtra(EXTRA_CHAPTER_ID) // чтобы при повороте экрана не открывалось повторно
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIntent(intent)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        val splash = installSplashScreen()          // строго до super.onCreate
        super.onCreate(savedInstanceState)
        handleIntent(intent)

        splash.setKeepOnScreenCondition { !ready }
        // Страховка: системный сплэш не висит дольше 5 с, даже если диск не ответил
        lifecycleScope.launch { delay(5000); ready = true }

        // Полноэкранную картинку показываем только при холодном старте (не при повороте экрана)
        val coldStart = savedInstanceState == null

        val settings = (application as App).container.settings
        setContent {
            // null — настройки ещё читаются с диска; пока так, ничего не рисуем (иначе у принявших условия
            // на долю секунды мелькнул бы экран первого запуска)
            val prefs: Prefs? by settings.flow.collectAsState(initial = null)
            val scope = rememberCoroutineScope()
            val systemDark = isSystemInDarkTheme()
            var showSplash by rememberSaveable { mutableStateOf(coldStart) }

            if (prefs != null) SideEffect { ready = true }
            // Настройки прочитаны → картинка держится ещё 1.5 с и растворяется

            val dark = when (prefs?.theme) {
                "dark" -> true
                "light" -> false
                else -> systemDark
            }
            // Иконки в статус-баре/навигации подстраиваются под выбранную тему, а не только под системную
            DisposableEffect(dark) {
                enableEdgeToEdge(
                    statusBarStyle = SystemBarStyle.auto(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT) { dark },
                    navigationBarStyle = SystemBarStyle.auto(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT) { dark },
                )
                onDispose { }
            }
            AlyaNovelTheme(darkTheme = dark) {
                Box(Modifier.fillMaxSize()) {
                    Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                        val p = prefs
                        when {
                            p == null -> Unit
                            // Условия не приняты (или вышла новая редакция) — экран первого запуска
                            p.tosAccepted != TOS_VERSION -> OnboardingScreen(
                                onAccept = { notify -> scope.launch { settings.acceptTos(TOS_VERSION, notify) } },
                            ) // Иначе запускаем главное меню
                            else -> AppRoot(
                                pendingChapterId = pendingChapterId,
                                onPendingHandled = { pendingChapterId = null }
                            )
                        }
                    }
                    AnimatedVisibility(visible = showSplash, exit = fadeOut(tween(500))) {
                        FullScreenSplash(
                            settingsReady = prefs != null,
                            onFinished = { showSplash = false },
                        )
                    }
                }
            }
        }
    }
}

private val SplashBase = Color(0xFF14141C)
@Composable
private fun FullScreenSplash(settingsReady: Boolean, onFinished: () -> Unit) {
    val ctx = LocalContext.current
    var bg by remember { mutableStateOf<ImageBitmap?>(null) }
    var bgDone by remember { mutableStateOf(false) }
    var animDone by remember { mutableStateOf(false) }
    val bgAlpha = remember { Animatable(0f) }

    // 1. Декодируем bg_m.webp вне главного потока
    LaunchedEffect(Unit) {
        bg = withContext(Dispatchers.IO) {
            runCatching {
                BitmapFactory.decodeResource(ctx.resources, R.drawable.bg_m)?.asImageBitmap()
            }.getOrNull()
        }
        bgDone = true
    }

    // 2. Фон загружен → пауза → проявление → выдержка
    LaunchedEffect(bgDone) {
        if (!bgDone) return@LaunchedEffect
        if (bg != null) {
            delay(400)
            bgAlpha.animateTo(1f, tween(1600))
        }
        delay(800)
        animDone = true
    }

    // Страховка
    LaunchedEffect(Unit) { delay(6000); animDone = true; bgDone = true }

    // 3. Анимация закончена и настройки прочитаны → уходим
    LaunchedEffect(animDone, settingsReady) {
        if (animDone && settingsReady) onFinished()
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(SplashBase)
            .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {},
        contentAlignment = Alignment.Center,
    ) {
        bg?.let { bmp ->
            Image(
                bitmap = bmp,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize().graphicsLayer { alpha = bgAlpha.value },
            )
            // затемнение + виньетка
            Box(
                Modifier
                    .fillMaxSize()
                    .graphicsLayer { alpha = bgAlpha.value }
                    .background(Color(0x9E080910))
                    .drawBehind {
                        val r = hypot(size.width, size.height) / 2f
                        drawRect(
                            Brush.radialGradient(
                                0.25f to Color.Transparent,
                                1f to Color(0xCC000000),
                                center = center,
                                radius = r,
                            )
                        )
                    }
            )
        }

        Image(
            painter = painterResource(R.drawable.splash),
            contentDescription = null,
            contentScale = ContentScale.Fit,
            modifier = Modifier
                .fillMaxWidth(0.8f)
                .widthIn(max = 520.dp),
        )
    }
}