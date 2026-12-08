package com.gamingziyadx.aiticker.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.gamingziyadx.aiticker.R

// Editorial "broadcast news" look: white pages, black headlines, one strong red accent.
val NewsRed = Color(0xFFD50F25)
val Ink = Color(0xFF111111)
val InkMuted = Color(0xFF5E6168)
val Rule = Color(0xFFE4E4E4)
val Paper = Color(0xFFFFFFFF)
val PaperAlt = Color(0xFFF4F4F5)

// The hardware LCD, kept for the "LATEST" ticker strip.
val LcdBlue = Color(0xFF1B3BFF)
val LcdText = Color(0xFFEEF2FF)
val LcdDim = Color(0xFFAFC0FF)

/** VT323 (SIL OFL), bundled: only the LCD ticker strip uses it. */
val Vt323 = FontFamily(Font(R.font.vt323))

private val NewsScheme = lightColorScheme(
    primary = NewsRed,
    onPrimary = Color.White,
    primaryContainer = Color(0xFFFFE3E6),
    onPrimaryContainer = Color(0xFF5C0010),
    secondary = Ink,
    onSecondary = Color.White,
    secondaryContainer = PaperAlt,
    onSecondaryContainer = Ink,
    background = Paper,
    onBackground = Ink,
    surface = Paper,
    onSurface = Ink,
    surfaceVariant = PaperAlt,
    onSurfaceVariant = InkMuted,
    surfaceContainer = Paper,
    surfaceContainerHigh = PaperAlt,
    surfaceContainerLow = Paper,
    outline = Color(0xFFBDBDBD),
    outlineVariant = Rule,
)

private val NewsType = Typography(
    headlineSmall = TextStyle(fontWeight = FontWeight.ExtraBold, fontSize = 25.sp, lineHeight = 30.sp, letterSpacing = (-0.3).sp),
    titleMedium = TextStyle(fontWeight = FontWeight.Bold, fontSize = 17.sp, lineHeight = 22.sp, letterSpacing = (-0.1).sp),
    labelSmall = TextStyle(fontWeight = FontWeight.Bold, fontSize = 11.sp, lineHeight = 14.sp, letterSpacing = 0.8.sp),
    bodySmall = TextStyle(fontWeight = FontWeight.Normal, fontSize = 12.sp, lineHeight = 16.sp),
)

@Composable
fun AiTickerTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = NewsScheme, typography = NewsType, content = content)
}

/** Black or white text, whichever reads better on [bg]. */
fun textOn(bg: Color): Color = if (bg.luminance() > 0.5f) Color(0xFF101010) else Color.White

/** A company's brand color, darkened when it would be too pale as text on white. */
fun labelColor(brand: Color): Color = if (brand.luminance() > 0.45f) lerp(brand, Ink, 0.55f) else brand
