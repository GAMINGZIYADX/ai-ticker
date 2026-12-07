package com.gamingziyadx.aiticker.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import com.gamingziyadx.aiticker.R

val LcdBlue = Color(0xFF1B3BFF)
val LcdText = Color(0xFFEEF2FF)
val LcdDim = Color(0xFFAFC0FF)

/** VT323 (SIL OFL), bundled: headings and the brand. Headlines use the default font. */
val Vt323 = FontFamily(Font(R.font.vt323))

private val DarkScheme = darkColorScheme(
    primary = Color(0xFF8EA2FF),
    onPrimary = Color(0xFF00105C),
    primaryContainer = LcdBlue,
    onPrimaryContainer = LcdText,
    secondary = LcdDim,
    onSecondary = Color(0xFF101830),
    secondaryContainer = Color(0xFF26305A),
    onSecondaryContainer = LcdText,
    background = Color(0xFF0D1020),
    onBackground = Color(0xFFE3E6F3),
    surface = Color(0xFF0D1020),
    onSurface = Color(0xFFE3E6F3),
    surfaceVariant = Color(0xFF1C2238),
    onSurfaceVariant = Color(0xFFB4BAD3),
    surfaceContainer = Color(0xFF151A2E),
    surfaceContainerHigh = Color(0xFF1C2238),
    outline = Color(0xFF465074),
    outlineVariant = Color(0xFF2B3350),
)

@Composable
fun AiTickerTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = DarkScheme, content = content)
}

/** Black or white text, whichever reads better on [bg]. */
fun textOn(bg: Color): Color = if (bg.luminance() > 0.5f) Color(0xFF101010) else Color.White
