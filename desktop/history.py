"""History window: the last N headlines with company filter chips."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QHeaderView, QLabel, QLayout, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from core import store

from .common import Companies, app_icon, pixel_font, relative_time, text_on

DOT = "●"


class FlowLayout(QLayout):
    """Lays widgets out left to right and wraps to a new row when full (for the chips)."""

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._layout(QRect(0, 0, width, 0), dry_run=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._layout(rect, dry_run=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _layout(self, rect: QRect, dry_run: bool) -> int:
        x, y, row_h, gap = rect.x(), rect.y(), 0, self.spacing()
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and row_h > 0:
                x, y, row_h = rect.x(), y + row_h + gap, 0
            if not dry_run:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + gap
            row_h = max(row_h, hint.height())
        return y + row_h - rect.y()


class HistoryWindow(QWidget):
    changed = Signal()  # something was marked read

    def __init__(self, settings, companies: Companies, db_path):
        super().__init__()
        self.s = settings
        self.companies = companies
        self.db = store.connect(db_path)
        self.filter: str | None = None
        self.setWindowTitle("AI Ticker — History")
        self.setWindowIcon(app_icon())
        self.resize(860, 600)

        title = QLabel("AI TICKER  ·  HISTORY")
        title.setFont(pixel_font(28))
        title.setStyleSheet(f"color: {settings.desktop.background};")

        self.chip_bar = QWidget()
        self.chip_layout = FlowLayout(self.chip_bar)
        self.chip_group = QButtonGroup(self, exclusive=True)
        chips = self.chip_bar

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", "Company", "Headline", "Source", "Published"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.resizeSection(0, 24)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.tree.itemActivated.connect(self._open)   # double-click or Enter

        hint = QLabel("Double-click a headline to open it in your browser. ● = unread")
        hint.setStyleSheet("color: gray;")

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(chips)
        layout.addWidget(self.tree, 1)
        layout.addWidget(hint)

        self.timer = QTimer(self, timeout=self.reload, interval=15_000)

    # ----------------------------------------------------------- chips
    def _chip(self, label: str, company: str | None) -> QPushButton:
        button = QPushButton(label, checkable=True)
        button.setCursor(Qt.PointingHandCursor)
        color = self.companies.color(company) if company else QColor(self.s.desktop.background)
        fg = text_on(color).name()
        button.setStyleSheet(
            f"QPushButton {{ border: 2px solid {color.name()}; border-radius: 14px; padding: 4px 12px; }}"
            f"QPushButton:checked {{ background: {color.name()}; color: {fg}; }}"
        )
        button.toggled.connect(lambda on, c=company: on and self._set_filter(c))
        self.chip_group.addButton(button)
        self.chip_layout.addWidget(button)
        return button

    def _build_chips(self, companies: list[str]) -> None:
        for button in self.chip_group.buttons():
            self.chip_group.removeButton(button)
            button.deleteLater()
        while self.chip_layout.count():
            self.chip_layout.takeAt(0)
        all_button = self._chip("All", None)
        for name in companies:
            button = self._chip(name, name)
            if name == self.filter:
                button.setChecked(True)
        if self.filter is None or self.filter not in companies:
            self.filter = None
            all_button.setChecked(True)

    def _set_filter(self, company: str | None) -> None:
        if company != self.filter:
            self.filter = company
            self._fill()

    # ------------------------------------------------------------ data
    def reload(self) -> None:
        self.rows = store.latest(self.db, int(self.s.desktop.history_items))
        present = []
        for r in self.rows:
            if r["company"] not in present:
                present.append(r["company"])
        self._build_chips(sorted(present, key=str.lower))
        self._fill()

    def _fill(self) -> None:
        self.tree.clear()
        for r in self.rows:
            if self.filter and r["company"] != self.filter:
                continue
            item = QTreeWidgetItem(["" if r["seen"] else DOT, self.companies.short(r["company"]), r["title"],
                                    r["source"], relative_time(r["published_at"])])
            item.setData(0, Qt.UserRole, (r["id"], r["url"]))
            item.setForeground(0, QBrush(QColor(self.s.desktop.background)))
            item.setForeground(1, QBrush(self.companies.color(r["company"]).darker(130)))
            item.setToolTip(2, r["title"])
            self.tree.addTopLevelItem(item)

    def _open(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        item_id, url = item.data(0, Qt.UserRole)
        if url:
            QDesktopServices.openUrl(QUrl(url))
        store.mark_seen(self.db, item_id)
        item.setText(0, "")
        self.changed.emit()

    # ---------------------------------------------------------- window
    def showEvent(self, e) -> None:
        self.reload()
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self.timer.stop()
        super().hideEvent(e)
