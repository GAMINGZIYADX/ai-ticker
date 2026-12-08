"""The always-on-top LCD-style ticker widget."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFontMetrics, QGuiApplication, QPainter,
                           QPainterPath, QPen)
from PySide6.QtWidgets import QMenu, QWidget

from core import settings as settings_mod, store

from .common import Companies, pixel_font, relative_time, split_pages, text_on

PAD_X = 14


def mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


class TickerWidget(QWidget):
    unread_changed = Signal(int)
    paused_changed = Signal(bool)
    history_requested = Signal()
    studio_requested = Signal()
    settings_requested = Signal()
    quit_requested = Signal()

    def __init__(self, settings, companies: Companies, db_path):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.s = settings
        self.companies = companies
        self.db = store.connect(db_path)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("AI Ticker")
        self.setCursor(Qt.PointingHandCursor)

        self.items: list = []
        self.index = 0
        self.pages: list[str] = [""]
        self.page = 0
        self.paused = False
        self.unread = 0
        self._known: set[str] | None = None
        self._press: QPoint | None = None
        self._press_window: QPoint | None = None
        self._dragged = False
        self._wheel = 0
        self._flash = 0.0

        self.page_timer = QTimer(self, timeout=self._advance)
        self.refresh_timer = QTimer(self, timeout=self.refresh)
        self.clock_timer = QTimer(self, timeout=self.update, interval=20_000)
        self.flash_anim = QVariantAnimation(self, startValue=1.0, endValue=0.0)
        self.flash_anim.valueChanged.connect(self._on_flash)

        self.apply_settings()
        self._restore_position()
        self.refresh()
        self.clock_timer.start()

    # ------------------------------------------------------------ settings
    @property
    def d(self):
        return self.s.desktop

    def apply_settings(self) -> None:
        self.setFixedSize(int(self.d.width), int(self.d.height))
        self.setWindowOpacity(float(self.d.opacity))
        self.font1, self.font2 = pixel_font(int(self.d.line1_px)), pixel_font(int(self.d.line2_px))
        self.refresh_timer.start(int(float(self.d.refresh_seconds) * 1000))
        self.flash_anim.setDuration(int(self.d.flash_ms))
        self._paginate()
        self._restart_page_timer()
        self.update()

    def muted(self) -> list[str]:
        return list(self.s.get("muted_companies") or [])

    # --------------------------------------------------------------- data
    @property
    def current(self):
        return self.items[self.index] if self.items else None

    def refresh(self) -> None:
        """Reload the newest headlines; flash and jump when a brand-new one shows up."""
        current_id = self.current["id"] if self.current else None
        self.items = store.latest(self.db, int(self.d.cycle_items), self.muted())
        ids = [r["id"] for r in self.items]
        new = [] if self._known is None else [r for r in self.items if r["id"] not in self._known and not r["seen"]]
        self._known = (self._known or set()) | set(ids)

        if new and not self.paused:
            self.index = ids.index(new[0]["id"])     # newest of the new ones
            self._show_item()
        elif current_id in ids:
            self.index = ids.index(current_id)
        else:
            self.index = 0
            self._show_item()
        if new:
            self.flash_anim.stop()
            self.flash_anim.start()

        unread = store.unread_count(self.db, self.muted())
        if unread != self.unread:
            self.unread = unread
            self.unread_changed.emit(unread)
        self.update()

    # ---------------------------------------------------------- cycling
    def _paginate(self) -> None:
        item = self.current
        if not item:
            self.pages, self.page = ["waiting for news..."], 0
            return
        width = self.width() - 2 * PAD_X
        fm = QFontMetrics(self.font2)
        self.pages = split_pages(item["title"], lambda s: fm.horizontalAdvance(s) <= width)
        self.page = 0

    def _restart_page_timer(self) -> None:
        if self.paused:
            self.page_timer.stop()
        else:
            self.page_timer.start(int(float(self.d.page_hold_seconds) * 1000))

    def _show_item(self) -> None:
        self._paginate()
        self._restart_page_timer()
        self.update()

    def _advance(self) -> None:
        if self.page + 1 < len(self.pages):
            self.page += 1
            self.update()
        else:
            self.next_item()

    def next_item(self) -> None:
        if self.items:
            self.index = (self.index + 1) % len(self.items)
        self._show_item()

    def previous_item(self) -> None:
        if self.items:
            self.index = (self.index - 1) % len(self.items)
        self._show_item()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self._restart_page_timer()
        self.paused_changed.emit(paused)
        self.update()

    def open_current(self) -> None:
        item = self.current
        if not item:
            return
        if item["url"]:
            QDesktopServices.openUrl(QUrl(item["url"]))
        store.mark_seen(self.db, item["id"])
        self.refresh()

    # ------------------------------------------------------------ paint
    def _on_flash(self, value) -> None:
        self._flash = float(value)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        radius = float(self.d.corner_radius)
        path.addRoundedRect(rect, radius, radius)
        bg = mix(QColor(self.d.background), QColor(self.d.flash_color), self._flash)
        p.fillPath(path, bg)

        # faint LCD scanlines
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(QColor(0, 0, 0, 22), 1))
        for y in range(2, self.height(), 3):
            p.drawLine(0, y, self.width(), y)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawPath(path)

        text, dim = QColor(self.d.text_color), QColor(self.d.dim_color)
        h1 = int(self.d.line1_px)
        top1 = 8
        item = self.current

        # line 1: [SHORT] · 4m ago ............ 12 unread
        p.setFont(self.font1)
        fm1 = QFontMetrics(self.font1)
        x = PAD_X
        if item:
            short = self.companies.short(item["company"])
            color = self.companies.color(item["company"])
            badge_w = fm1.horizontalAdvance(short) + 10
            badge = QRectF(x, top1 + 1, badge_w, h1 - 2)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(badge, 4, 4)
            p.setPen(text_on(color))
            p.drawText(badge, Qt.AlignCenter, short)
            x += badge_w + 8
            p.setPen(dim)
            when = relative_time(item["published_at"])
            info = f"· {when}" + (f"   {self.page + 1}/{len(self.pages)}" if len(self.pages) > 1 else "")
            p.drawText(QRectF(x, top1, self.width(), h1), Qt.AlignLeft | Qt.AlignVCenter, info)
        else:
            p.setPen(dim)
            p.drawText(QRectF(x, top1, self.width(), h1), Qt.AlignLeft | Qt.AlignVCenter, "AI TICKER")

        right = "PAUSED   " if self.paused else ""
        right += f"{self.unread} unread" if self.unread else "all read"
        p.setPen(text if self.unread else dim)
        p.drawText(QRectF(0, top1, self.width() - PAD_X, h1), Qt.AlignRight | Qt.AlignVCenter, right)

        # line 2: headline page
        p.setFont(self.font2)
        p.setPen(text)
        top2 = top1 + h1 + 2
        line2 = self.pages[self.page] if self.pages else ""
        p.drawText(QRectF(PAD_X, top2, self.width() - 2 * PAD_X, self.height() - top2 - 4),
                   Qt.AlignLeft | Qt.AlignVCenter, line2)
        if item and not item["seen"]:  # unread dot
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.d.text_color))
            p.drawEllipse(QRectF(5, top2 + (self.height() - top2) / 2 - 4, 5, 5))
        p.end()

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._press_window = self.pos()
            self._dragged = False

    def mouseMoveEvent(self, e) -> None:
        if self._press is None:
            return
        delta = e.globalPosition().toPoint() - self._press
        if not self._dragged and delta.manhattanLength() > 4:
            self._dragged = True
            self.setCursor(Qt.ClosedHandCursor)
        if self._dragged:
            self.move(self._press_window + delta)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.LeftButton or self._press is None:
            return
        if self._dragged:
            self._snap_and_save()
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.open_current()
        self._press = None

    def wheelEvent(self, e) -> None:
        self._wheel += e.angleDelta().y()
        while abs(self._wheel) >= 120:
            if self._wheel > 0:
                self.previous_item()
                self._wheel -= 120
            else:
                self.next_item()
                self._wheel += 120

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        menu.addAction("Resume" if self.paused else "Pause", lambda: self.set_paused(not self.paused))
        menu.addAction("Next", self.next_item)
        menu.addAction("Previous", self.previous_item)
        menu.addSeparator()
        mute_menu = menu.addMenu("Mute company")
        muted = set(self.muted())
        for name in self.companies.names():
            action = QAction(name, mute_menu, checkable=True, checked=name in muted)
            action.toggled.connect(lambda on, n=name: self.set_muted(n, on))
            mute_menu.addAction(action)
        menu.addSeparator()
        menu.addAction("History…", self.history_requested.emit)
        menu.addAction("LCD Studio…", self.studio_requested.emit)
        menu.addAction("Settings…", self.settings_requested.emit)
        menu.addSeparator()
        menu.addAction("Quit", self.quit_requested.emit)
        menu.exec(e.globalPos())

    def set_muted(self, company: str, on: bool) -> None:
        muted = self.muted()
        if on and company not in muted:
            muted.append(company)
        elif not on and company in muted:
            muted.remove(company)
        self.s["muted_companies"] = sorted(muted)
        settings_mod.save(self.s)
        self.refresh()

    # ---------------------------------------------------------- position
    def _snap_and_save(self) -> None:
        screen = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        snap = int(self.d.snap_px)
        x, y, w, h = self.x(), self.y(), self.width(), self.height()
        if abs(x - geo.left()) <= snap:
            x = geo.left()
        elif abs(geo.right() + 1 - (x + w)) <= snap:
            x = geo.right() + 1 - w
        if abs(y - geo.top()) <= snap:
            y = geo.top()
        elif abs(geo.bottom() + 1 - (y + h)) <= snap:
            y = geo.bottom() + 1 - h
        self.move(x, y)
        self.d["position"] = {"x": x, "y": y, "screen": screen.name()}
        settings_mod.save(self.s)

    def _restore_position(self) -> None:
        pos = self.d.position
        screens = {sc.name(): sc for sc in QGuiApplication.screens()}
        screen = screens.get(pos.get("screen")) if pos else None
        if screen and pos.get("x") is not None:
            geo = screen.availableGeometry()
            x = min(max(int(pos["x"]), geo.left()), geo.right() + 1 - self.width())
            y = min(max(int(pos["y"]), geo.top()), geo.bottom() + 1 - self.height())
            self.move(x, y)
            return
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.right() + 1 - self.width() - 16, geo.top() + 16)

    def closeEvent(self, e) -> None:
        self.db.close()
        super().closeEvent(e)
