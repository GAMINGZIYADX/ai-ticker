"""Shared helpers for the desktop app: assets, fonts, company badges, times."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon

from core import sources

if getattr(sys, "frozen", False):
    ASSETS = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "desktop" / "assets"
else:
    ASSETS = Path(__file__).resolve().parent / "assets"

_pixel_family: str | None = None


def pixel_font(px: int) -> QFont:
    """VT323 (SIL OFL, bundled) at a pixel size."""
    global _pixel_family
    if _pixel_family is None:
        font_id = QFontDatabase.addApplicationFont(str(ASSETS / "VT323-Regular.ttf"))
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        _pixel_family = families[0] if families else "Consolas"
    font = QFont(_pixel_family)
    font.setPixelSize(px)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


def app_icon() -> QIcon:
    icon = QIcon()
    for name in ("icon.ico", "icon.png"):
        if (ASSETS / name).exists():
            icon.addFile(str(ASSETS / name))
    return icon


class Companies:
    """Display info for a company name from feeds.json (short label + color)."""

    def __init__(self, config: sources.Config):
        self.config = config

    def short(self, company: str) -> str:
        c = self.config.companies.get(company)
        return c.short if c else company[:5].upper()

    def color(self, company: str) -> QColor:
        c = self.config.companies.get(company)
        return QColor(c.color) if c else QColor("#CCCCCC")

    def names(self) -> list[str]:
        return sorted(self.config.companies, key=str.lower)


def text_on(color: QColor) -> QColor:
    """Black or white, whichever reads better on `color`."""
    lum = 0.2126 * color.redF() + 0.7152 * color.greenF() + 0.0722 * color.blueF()
    return QColor("#101010") if lum > 0.55 else QColor("#FFFFFF")


def relative_time(iso: str) -> str:
    try:
        then = sources.parse_iso(iso)
    except (ValueError, TypeError):
        return ""
    seconds = (datetime.now(timezone.utc) - then).total_seconds()
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


def split_pages(text: str, fits) -> list[str]:
    """Greedy word wrap into one-line pages; `fits(s)` says whether s fits the line.
    A single word that is too long on its own is cut by characters."""
    pages: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if fits(candidate):
            line = candidate
            continue
        if line:
            pages.append(line)
        while not fits(word) and len(word) > 1:
            cut = len(word)
            while cut > 1 and not fits(word[:cut]):
                cut -= 1
            pages.append(word[:cut])
            word = word[cut:]
        line = word
    if line:
        pages.append(line)
    return pages or [""]
