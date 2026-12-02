package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val DayColors = lightColorScheme(
    primary = Color(0xFF435B2B),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFDFEACC),
    onPrimaryContainer = Color(0xFF253A13),
    secondary = Color(0xFF70551A),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFF5E5B7),
    onSecondaryContainer = Color(0xFF463207),
    background = Color(0xFFF9F8F2),
    onBackground = Color(0xFF20251D),
    surface = Color(0xFFF9F8F2),
    onSurface = Color(0xFF20251D),
    surfaceVariant = Color(0xFFECEEE4),
    onSurfaceVariant = Color(0xFF454C40),
    outline = Color(0xFF71796A),
    error = Color(0xFF9E3328),
    onError = Color.White,
)

private val NightColors = darkColorScheme(
    primary = Color(0xFFB7D598),
    onPrimary = Color(0xFF233A11),
    primaryContainer = Color(0xFF354C23),
    onPrimaryContainer = Color(0xFFDFEACC),
    secondary = Color(0xFFE1C477),
    onSecondary = Color(0xFF3D2E05),
    secondaryContainer = Color(0xFF554318),
    onSecondaryContainer = Color(0xFFF5E5B7),
    background = Color(0xFF171C15),
    onBackground = Color(0xFFE3E7DC),
    surface = Color(0xFF171C15),
    onSurface = Color(0xFFE3E7DC),
    surfaceVariant = Color(0xFF30372B),
    onSurfaceVariant = Color(0xFFC4CCBA),
    outline = Color(0xFF909A84),
    error = Color(0xFFFFB4A9),
    onError = Color(0xFF5F140D),
)

@Composable
fun BeeholderTheme(darkTheme: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (darkTheme) NightColors else DayColors, content = content)
}
