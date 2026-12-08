"""LCD Studio: design what the 16x2 LCD shows (text, custom icons, animation),
watch it on a dot-for-dot copy of the module, and send it to the Uno.

The window and the LCD worker share one lcd_studio.Player, so the preview and the
real LCD play the same frames. Designs are saved to %APPDATA%\\AITicker\\lcd_studio.json.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, QRegularExpression, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRegularExpressionValidator
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from core import lcd_studio as st, settings as settings_mod

from .common import app_icon
from .lcd_font import bitmap

# The module: a blue STN glass with white dots, black bezel, green PCB.
GLASS_TOP, GLASS_BOTTOM, GLASS_DARK = QColor("#3A57FF"), QColor("#2440E6"), QColor("#0E1642")
DOT_OFF, DOT_ON = QColor("#4361FF"), QColor("#EAF0FF")
DOT_OFF_DARK, DOT_ON_DARK = QColor("#131C4E"), QColor("#38468A")
BEZEL, PCB, PCB_EDGE = QColor("#17191E"), QColor("#1E6A44"), QColor("#2B8057")
GOLD, HOLE, SILK = QColor("#C9A54E"), QColor("#103B27"), QColor("#D9E7DD")

# Real blue LCDs need ~0.1-0.2 s to change a dot: the preview fades the same way,
# so it shows the smear that fast moving text gets on the real module.
RISE_S, FALL_S = 0.05, 0.10


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def cell_bitmap(code: int, frame: st.Frame) -> tuple[int, ...]:
    if st.GLYPH_BASE <= code < st.GLYPH_BASE + st.SLOTS:
        return frame.glyphs[code - st.GLYPH_BASE]
    return bitmap(code)


# --------------------------------------------------------------- the module
class LcdPreview(QWidget):
    """The 1602 module, drawn in 'units' of one dot pitch and scaled to the widget."""

    W, H = 125.0, 52.0            # PCB size in dot pitches
    GRID_X, GRID_Y = 15.0, 19.0   # first dot: PCB 7 + bezel 3 + glass 5 (top: 12 + 3 + 4)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(500, 208)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.level = [0.0] * (32 * 40)    # each dot's current brightness, 0..1
        self.target = [0.0] * (32 * 40)
        self.light = 1.0
        self.light_target = 1.0
        self.setAccessibleName("LCD preview")

    def sizeHint(self) -> QSize:
        return QSize(760, 316)

    def heightForWidth(self, w: int) -> int:
        return round(w * self.H / self.W)

    def show_frame(self, frame: st.Frame, dt: float) -> None:
        for cell in range(32):
            rows = cell_bitmap(frame.cells[cell], frame)
            base = cell * 40
            for dy in range(8):
                bits = rows[dy]
                for dx in range(5):
                    self.target[base + dy * 5 + dx] = 1.0 if bits & (0x10 >> dx) else 0.0
        self.light_target = 1.0 if frame.backlight else 0.0
        rise, fall = 1 - math.exp(-dt / RISE_S), 1 - math.exp(-dt / FALL_S)
        level, target = self.level, self.target
        for i in range(len(level)):
            diff = target[i] - level[i]
            if diff:
                level[i] = target[i] if abs(diff) < 0.02 else level[i] + diff * (rise if diff > 0 else fall)
        self.light += (self.light_target - self.light) * (1 - math.exp(-dt / RISE_S))
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        u = min(self.width() / self.W, self.height() / self.H)
        p.translate((self.width() - self.W * u) / 2, (self.height() - self.H * u) / 2)
        p.scale(u, u)
        p.setPen(Qt.NoPen)

        # PCB, mounting holes, the 16-pin header
        p.setBrush(PCB)
        p.drawRoundedRect(QRectF(0, 0, self.W, self.H), 1.6, 1.6)
        p.setPen(QPen(PCB_EDGE, 0.35))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.6, 0.6, self.W - 1.2, self.H - 1.2), 1.2, 1.2)
        p.setPen(Qt.NoPen)
        for x, y in ((3.6, 3.6), (self.W - 3.6, 3.6), (3.6, self.H - 3.6), (self.W - 3.6, self.H - 3.6)):
            p.setBrush(GOLD)
            p.drawEllipse(QPointF(x, y), 2.3, 2.3)
            p.setBrush(HOLE)
            p.drawEllipse(QPointF(x, y), 1.45, 1.45)
        for i in range(16):
            x = 11.0 + i * 2.5
            p.setBrush(GOLD)
            p.drawEllipse(QPointF(x, 6.2), 0.95, 0.95)
            p.setBrush(HOLE)
            p.drawEllipse(QPointF(x, 6.2), 0.45, 0.45)
        font = QFont(self.font())
        font.setPixelSize(2)   # in units after scale(), so it follows the size
        p.setFont(font)
        p.setPen(SILK)
        p.drawText(QRectF(6.6, 5.0, 3, 2.4), Qt.AlignCenter, "1")
        p.drawText(QRectF(11.0 + 15 * 2.5 + 1.4, 5.0, 4, 2.4), Qt.AlignCenter, "16")
        p.setPen(Qt.NoPen)

        # bezel and glass (dims with the backlight)
        p.setBrush(BEZEL)
        p.drawRoundedRect(QRectF(7, 12, self.W - 14, 31), 0.8, 0.8)
        glass = QRectF(10, 15, self.W - 20, 25)
        grad = QLinearGradient(glass.topLeft(), glass.bottomLeft())
        grad.setColorAt(0, _mix(GLASS_DARK, GLASS_TOP, self.light))
        grad.setColorAt(1, _mix(GLASS_DARK, GLASS_BOTTOM, self.light))
        p.setBrush(grad)
        p.drawRect(glass)

        # the dots
        p.setRenderHint(QPainter.Antialiasing, False)
        off = _mix(DOT_OFF_DARK, DOT_OFF, self.light)
        on = _mix(DOT_ON_DARK, DOT_ON, self.light)
        palette = [_mix(off, on, k / 15) for k in range(16)]
        level = self.level
        for cell in range(32):
            row, col = divmod(cell, 16)
            x0, y0 = self.GRID_X + col * 6, self.GRID_Y + row * 9
            base = cell * 40
            for dy in range(8):
                for dx in range(5):
                    p.fillRect(QRectF(x0 + dx + 0.08, y0 + dy + 0.08, 0.84, 0.84),
                               palette[round(level[base + dy * 5 + dx] * 15)])
        p.end()


# ------------------------------------------------------------------ icons
def paint_glyph(p: QPainter, rect: QRectF, rows, lit: QColor = DOT_ON, unlit: QColor = DOT_OFF) -> None:
    pitch = min(rect.width() / 5, rect.height() / 8)
    x0 = rect.x() + (rect.width() - pitch * 5) / 2
    y0 = rect.y() + (rect.height() - pitch * 8) / 2
    for dy in range(8):
        for dx in range(5):
            on = rows[dy] & (0x10 >> dx)
            p.fillRect(QRectF(x0 + dx * pitch + pitch * 0.08, y0 + dy * pitch + pitch * 0.08,
                              pitch * 0.84, pitch * 0.84), lit if on else unlit)


class GlyphChip(QAbstractButton):
    """One of the 8 icons: click inserts it, double-click redraws it."""

    edit_requested = Signal(int)

    def __init__(self, slot: int, parent=None):
        super().__init__(parent)
        self.slot = slot
        self.glyph: st.Glyph | None = None
        self.phase = 0
        self.setFocusPolicy(Qt.NoFocus)      # keep the cursor in the row being typed
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda _pos: self.edit_requested.emit(self.slot))

    def set_glyph(self, glyph: st.Glyph, phase: int) -> None:
        if glyph is not self.glyph or phase != self.phase:
            self.glyph, self.phase = glyph, phase
            self.setToolTip(f"Click to insert {{{glyph.name}}} into the text. Double-click to redraw it.")
            self.setAccessibleName(f"Icon {self.slot + 1}: {glyph.name}")
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(58, 70)

    def mouseDoubleClickEvent(self, _e) -> None:
        self.edit_requested.emit(self.slot)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        tile = QRectF(9, 3, self.width() - 18, 44)
        p.setPen(QPen(QColor("#9AA9FF"), 1.5) if self.underMouse() else Qt.NoPen)
        p.setBrush(GLASS_BOTTOM)
        p.drawRoundedRect(tile, 4, 4)
        p.setRenderHint(QPainter.Antialiasing, False)
        if self.glyph:
            paint_glyph(p, tile.adjusted(6, 4, -6, -4), self.glyph.rows(self.phase))
            p.setPen(self.palette().color(self.foregroundRole()))
            p.drawText(QRectF(0, 49, self.width(), 18), Qt.AlignCenter, self.glyph.name)
        p.end()

    def enterEvent(self, e) -> None:
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.update()
        super().leaveEvent(e)


class DotGrid(QWidget):
    """An editable 5x8 drawing: click a dot to flip it, drag to paint."""

    changed = Signal()

    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self.rows = list(rows)
        self._paint_value: bool | None = None
        self.setFixedSize(5 * 26 + 12, 8 * 26 + 12)
        self.setCursor(Qt.PointingHandCursor)

    def set_rows(self, rows) -> None:
        self.rows = list(rows)
        self.update()
        self.changed.emit()

    def _dot_at(self, pos) -> tuple[int, int] | None:
        x, y = int((pos.x() - 6) // 26), int((pos.y() - 6) // 26)
        return (x, y) if 0 <= x < 5 and 0 <= y < 8 else None

    def _set(self, dot, value: bool) -> None:
        x, y = dot
        bit = 0x10 >> x
        new = (self.rows[y] | bit) if value else (self.rows[y] & ~bit)
        if new != self.rows[y]:
            self.rows[y] = new
            self.update()
            self.changed.emit()

    def mousePressEvent(self, e) -> None:
        dot = self._dot_at(e.position())
        if dot and e.button() == Qt.LeftButton:
            x, y = dot
            self._paint_value = not (self.rows[y] & (0x10 >> x))
            self._set(dot, self._paint_value)

    def mouseMoveEvent(self, e) -> None:
        dot = self._dot_at(e.position())
        if dot and self._paint_value is not None:
            self._set(dot, self._paint_value)

    def mouseReleaseEvent(self, _e) -> None:
        self._paint_value = None

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(GLASS_BOTTOM if self.isEnabled() else QColor("#8892B8"))
        p.drawRoundedRect(QRectF(self.rect()), 6, 6)
        p.setRenderHint(QPainter.Antialiasing, False)
        paint_glyph(p, QRectF(6, 6, 5 * 26, 8 * 26), self.rows)
        p.end()


class GlyphDialog(QDialog):
    """Redraw one icon: name, drawing, and an optional second drawing to animate."""

    def __init__(self, glyph: st.Glyph, slot: int, taken: set[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Icon {slot + 1}")
        self.taken = taken
        self.name = QLineEdit(glyph.name)
        self.name.setValidator(QRegularExpressionValidator(QRegularExpression("[a-z0-9_-]{1,12}"), self))
        self.name.setPlaceholderText("heart")
        self.preset = QComboBox()
        self.preset.addItem("Start from a ready-made icon…")
        for g in st.PRESETS:
            self.preset.addItem(g.name + ("  (animated)" if g.b else ""), g.name)
        self.grid_a = DotGrid(glyph.a)
        self.grid_b = DotGrid(glyph.b or glyph.a)
        self.animate = QCheckBox("Animate: switch between two drawings")
        self.animate.setChecked(bool(glyph.b))
        self.grid_b.setEnabled(bool(glyph.b))
        self.error = QLabel()
        self.error.setStyleSheet("color: #B3261E;")

        clear_a = QPushButton("Clear")
        clear_a.clicked.connect(lambda: self.grid_a.set_rows([0] * 8))
        copy_b = QPushButton("Copy the first drawing")
        copy_b.clicked.connect(lambda: self.grid_b.set_rows(self.grid_a.rows))
        copy_b.setEnabled(bool(glyph.b))
        self.animate.toggled.connect(self.grid_b.setEnabled)
        self.animate.toggled.connect(copy_b.setEnabled)
        self.preset.activated.connect(self._load_preset)
        self.name.textEdited.connect(self._validate)

        form = QFormLayout()
        form.addRow("Name in the text", self.name)
        form.addRow("", self.preset)
        grids = QGridLayout()
        grids.addWidget(QLabel("Drawing"), 0, 0)
        grids.addWidget(self.grid_a, 1, 0)
        grids.addWidget(clear_a, 2, 0)
        grids.addWidget(self.animate, 0, 1)
        grids.addWidget(self.grid_b, 1, 1)
        grids.addWidget(copy_b, 2, 1)
        grids.setHorizontalSpacing(24)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(grids)
        layout.addWidget(self.error)
        layout.addWidget(self.buttons)
        self._validate()

    def _load_preset(self, index: int) -> None:
        name = self.preset.itemData(index)
        if not name:
            return
        g = st.PRESET_BY_NAME[name]
        self.grid_a.set_rows(g.a)
        self.grid_b.set_rows(g.b or g.a)
        self.animate.setChecked(bool(g.b))
        if name not in self.taken:
            self.name.setText(name)
        self._validate()

    def _validate(self, *_args) -> None:
        name = st.clean_name(self.name.text())
        problem = ("Give the icon a name." if not name else
                   f"{{{name}}} is live data. Pick another name." if name in st.RESERVED_NAMES else
                   f"Another icon is already called {name}." if name in self.taken else "")
        self.error.setText(problem)
        self.buttons.button(QDialogButtonBox.Save).setEnabled(not problem)

    def glyph(self) -> st.Glyph:
        return st.Glyph(st.clean_name(self.name.text()), list(self.grid_a.rows),
                        list(self.grid_b.rows) if self.animate.isChecked() else None)


CURRENCIES = ("USD", "EUR", "GBP", "MAD", "JPY", "CHF", "CAD", "AUD", "CNY", "INR", "AED", "SAR",
              "TRY", "BRL", "BTC", "ETH", "SOL")


def _amount_text(amount: float) -> str:
    return f"{amount:.8f}".rstrip("0").rstrip(".")


def _rate_text(value: float) -> str:
    if value >= 100:
        return f"{value:,.2f}"
    return f"{value:.4f}" if value >= 0.01 else f"{value:.6g}"


class CurrencyDialog(QDialog):
    """Pick a conversion (an amount of one currency in another) and see it live before inserting."""

    last = (1.0, "USD", "EUR")   # what the dialog opened with last time

    def __init__(self, live, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Currency converter")
        self.live = live
        amount, base, quote = CurrencyDialog.last
        self.typed = {base, quote}   # codes typed in full (Enter/Tab): half-typed ones are not looked up
        self.closed = False
        self.amount = QLineEdit(_amount_text(amount))
        self.amount.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{1,7}(\.\d{1,8})?"), self))
        self.base, self.quote = self._picker(base), self._picker(quote)
        swap = QToolButton(text="⇄")
        swap.setToolTip("Swap the two currencies")
        swap.clicked.connect(self._swap)
        self.result = QLabel()
        font = self.result.font()
        font.setPointSizeF(font.pointSizeF() * 1.5)
        self.result.setFont(font)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: gray;")

        pair = QHBoxLayout()
        pair.addWidget(self.base, 1)
        pair.addWidget(swap)
        pair.addWidget(self.quote, 1)
        form = QFormLayout()
        form.addRow("Amount", self.amount)
        form.addRow("From / to", pair)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.insert_button = self.buttons.addButton("Insert", QDialogButtonBox.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.result)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        self.setMinimumWidth(380)

        self.amount.textEdited.connect(self._refresh)
        for picker in (self.base, self.quote):
            picker.currentTextChanged.connect(self._refresh)
        self.timer = QTimer(self, interval=500, timeout=self._refresh)
        self.timer.start()
        self._refresh()

    def _picker(self, code: str) -> QComboBox:
        box = QComboBox()
        box.setEditable(True)
        box.setInsertPolicy(QComboBox.NoInsert)
        box.addItems(CURRENCIES)
        box.lineEdit().setValidator(QRegularExpressionValidator(QRegularExpression("[A-Za-z][A-Za-z0-9]{1,5}"), box))
        box.setCurrentText(code)
        box.setToolTip("A currency or coin code, like USD, EUR, MAD or BTC (type any other, then Tab)")
        box.lineEdit().editingFinished.connect(lambda: self._typed(box.currentText()))
        return box

    def _typed(self, code: str) -> None:
        self.typed.add(code.upper())
        self._refresh()

    def _finished(self, code: str) -> bool:
        return code in CURRENCIES or code in self.typed

    def _swap(self) -> None:
        base, quote = self.base.currentText(), self.quote.currentText()
        self.base.setCurrentText(quote)
        self.quote.setCurrentText(base)

    def choice(self) -> tuple[float, str, str] | None:
        try:
            amount = float(self.amount.text())
        except ValueError:
            return None
        fx = st.parse_fx(st.fx_key(amount, self.base.currentText(), self.quote.currentText()))
        return fx if fx and amount > 0 else None

    def text(self) -> str:
        """What goes in the row: 1USD={USD>EUR}EUR shows as 1USD=0.9203EUR."""
        amount, base, quote = self.choice()
        return f"{_amount_text(amount)}{base}={{{st.fx_key(amount, base, quote)}}}{quote}"

    def _refresh(self, *_args) -> None:
        if self.closed:   # a picker losing focus as the dialog goes away
            return
        choice = self.choice()
        self.insert_button.setEnabled(choice is not None)
        if choice is None:
            self.result.setText("Type an amount and two currency codes.")
            self.note.setText("")
            return
        amount, base, quote = choice
        if not (self._finished(base) and self._finished(quote)):
            self.result.setText(f"{_amount_text(amount)} {base} = … {quote}")
            self.note.setText("Finish the currency code, then press Tab.")
            return
        value = self.live.convert(amount, base, quote)
        if value is None:
            self.result.setText(f"{_amount_text(amount)} {base} = … {quote}")
            known = self.live.fx.get(base)
            self.note.setText(f"There is no rate for {quote}: check the code." if known and quote not in known[0]
                              else self.live.rates_problem(base) or "Getting the rate…")
        else:
            self.result.setText(f"{_amount_text(amount)} {base} = {_rate_text(value)} {quote}")
            self.note.setText(f"Inserts {self.text()}, {st.cell_count(self.text(), [])} cells on the LCD. "
                              f"{self.live.rates_status(base)} Rates from Coinbase.")

    def done(self, result: int) -> None:
        self.closed = True
        self.timer.stop()
        choice = self.choice()
        if result and choice:
            CurrencyDialog.last = choice
        super().done(result)


# ----------------------------------------------------------------- window
class StudioWindow(QWidget):
    def __init__(self, settings, engine):
        super().__init__(None, Qt.Window)
        self.s = settings
        self.engine = engine
        self.setWindowTitle("LCD Studio")
        self.setWindowIcon(app_icon())
        self.path = settings_mod.studio_path()
        self.designs = st.load_designs(self.path)
        wanted = st.current_name(self.path)
        self.current = next((d for d in self.designs if d.name == wanted), self.designs[0])
        self.player = st.Player(self.current.copy(), int(settings.lcd.get("studio_min_step_ms", 100)),
                                data=engine.live.get)
        self._loading = False
        self._last_row: QLineEdit | None = None
        self._last_tick = time.monotonic()

        self._build()
        self._fill_design_combo()
        self._load_current()
        QApplication.instance().focusChanged.connect(self._focus_changed)

        self.tick = QTimer(self, interval=33, timeout=self._tick)
        self.restart_later = QTimer(self, singleShot=True, interval=350, timeout=self.player.restart)
        self.save_later = QTimer(self, singleShot=True, interval=800, timeout=self._save)
        self.resize(900, 760)

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        self.design_combo = QComboBox()
        self.design_combo.setMinimumWidth(220)
        self.design_combo.activated.connect(self._switch_design)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Design"))
        bar.addWidget(self.design_combo)
        for label, slot in (("New", self._new), ("Duplicate", self._duplicate),
                            ("Rename", self._rename), ("Delete", self._delete)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            bar.addWidget(button)
        bar.addStretch(1)

        self.preview = LcdPreview()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.show_button = QPushButton("Show on LCD")
        self.show_button.setDefault(True)
        self.show_button.clicked.connect(self._show_on_lcd)
        self.news_button = QPushButton("Back to news")
        self.news_button.clicked.connect(self._back_to_news)
        live = QHBoxLayout()
        live.addWidget(self.status, 1)
        live.addWidget(self.show_button)
        live.addWidget(self.news_button)

        # --- text
        self.rows: list[QLineEdit] = []
        self.counts: list[QLabel] = []
        text_form = QGridLayout()
        for i in range(2):
            edit = QLineEdit()
            edit.setPlaceholderText(("Top row", "Bottom row")[i])
            edit.setFont(QFont("Consolas", 11))
            edit.textChanged.connect(self._edited)
            count = QLabel()
            count.setMinimumWidth(48)
            self.rows.append(edit)
            self.counts.append(count)
            text_form.addWidget(QLabel(f"Row {i + 1}"), i, 0)
            text_form.addWidget(edit, i, 1)
            text_form.addWidget(count, i, 2)
        self._last_row = self.rows[0]

        self.align_group = QButtonGroup(self)
        align_row = QHBoxLayout()
        align_row.setSpacing(0)
        for i, name in enumerate(st.ALIGNS):
            button = QPushButton(name.capitalize(), checkable=True)
            button.setFocusPolicy(Qt.NoFocus)
            self.align_group.addButton(button, i)
            align_row.addWidget(button)
        align_row.addStretch(1)
        self.align_group.idClicked.connect(self._edited)
        text_form.addWidget(QLabel("Align"), 2, 0)
        text_form.addLayout(align_row, 2, 1, 1, 2)

        symbols = QHBoxLayout()
        symbols.setSpacing(2)
        for ch in st.SYMBOL_PICKER:
            button = QToolButton(text=ch)
            button.setFocusPolicy(Qt.NoFocus)
            button.setAutoRaise(True)
            button.setToolTip(f"Insert {ch} (built into the LCD)")
            button.clicked.connect(lambda _checked=False, c=ch: self._insert(c))
            symbols.addWidget(button)
        symbols.addStretch(1)
        text_form.addWidget(QLabel("Symbols"), 3, 0)
        text_form.addLayout(symbols, 3, 1, 1, 2)

        self.chips: list[GlyphChip] = []
        chips = QHBoxLayout()
        chips.setSpacing(0)
        for i in range(st.SLOTS):
            chip = GlyphChip(i)
            chip.clicked.connect(lambda _checked=False, s=i: self._insert("{" + self.current.glyphs[s].name + "}"))
            chip.edit_requested.connect(self._edit_glyph)
            self.chips.append(chip)
            chips.addWidget(chip)
        chips.addStretch(1)
        text_form.addWidget(QLabel("Icons"), 4, 0, Qt.AlignTop)
        text_form.addLayout(chips, 4, 1, 1, 2)

        live_row = QHBoxLayout()
        live_row.setSpacing(4)
        self.live_buttons: dict[str, QPushButton] = {}
        for label, token, icon, tip in (
                ("Time", "time", None, "The PC's clock, 21:05"),
                ("Date", "date", None, "Today, Tue 08 Dec"),
                ("Phone battery", "phone_bat", "battery", "Your phone's battery: 76%, or a lightning bolt "
                                                          "and +76% while it charges"),
                ("Download", "net_down", "down", "What the PC downloads right now, in bits per second"),
                ("Upload", "net_up", "up", "What the PC uploads right now, in bits per second")):
            button = QPushButton(label)
            button.setFocusPolicy(Qt.NoFocus)
            with_icon = f" with the {icon} icon in front" if icon else ""
            button.setToolTip(f"Insert {{{token}}}{with_icon}. {tip}")
            button.clicked.connect(lambda _checked=False, t=token, i=icon: self._insert_live(t, i))
            self.live_buttons[token] = button
            live_row.addWidget(button)
        bitcoin = QPushButton("Bitcoin")
        bitcoin.setFocusPolicy(Qt.NoFocus)
        bitcoin.setToolTip("Insert the bitcoin price in dollars with the bitcoin icon: {btc} ${BTC>USD}. "
                           "Currency… gives it in other currencies.")
        bitcoin.clicked.connect(self._insert_bitcoin)
        currency = QPushButton("Currency…")
        currency.setFocusPolicy(Qt.NoFocus)
        currency.clicked.connect(self._insert_currency)
        self.live_buttons["btc"], self.live_buttons["fx"] = bitcoin, currency
        live_row.addWidget(bitcoin)
        live_row.addWidget(currency)
        live_row.addStretch(1)
        text_form.addWidget(QLabel("Live data"), 5, 0)
        text_form.addLayout(live_row, 5, 1, 1, 2)
        tokens = QLabel("Click an icon to insert it, double-click to redraw it. Speeds: 12.3M means "
                        "12.3 Mbps. The phone sends its battery about every 15 minutes. Prices and "
                        "exchange rates refresh every 30 seconds.")
        tokens.setWordWrap(True)
        tokens.setStyleSheet("color: gray;")
        text_form.addWidget(tokens, 6, 1, 1, 2)
        text_form.setColumnStretch(1, 1)
        text_box = QGroupBox("Text")
        text_box.setLayout(text_form)

        # --- animation
        self.enter = QComboBox()
        for key, label in st.ENTER_EFFECTS.items():
            self.enter.addItem(label, key)
        self.then = QComboBox()
        for key, label in st.THEN_EFFECTS.items():
            self.then.addItem(label, key)
        self.speed = QSlider(Qt.Horizontal, minimum=1, maximum=10, pageStep=1)
        self.speed.setTickPosition(QSlider.TicksBelow)
        self.step_label = QLabel()
        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("Slow"))
        speed_row.addWidget(self.speed, 1)
        speed_row.addWidget(QLabel("Fast"))
        self.replay = QSpinBox(minimum=0, maximum=600, suffix=" s")
        self.replay.setSpecialValueText("Never")
        self.icon_speed = QDoubleSpinBox(minimum=0.2, maximum=5.0, singleStep=0.1, decimals=1, suffix=" s")
        self.moving_hint = QLabel("Moving text smears on this LCD. Slow speeds read best.")
        self.moving_hint.setWordWrap(True)
        self.moving_hint.setStyleSheet("color: #9A5B00;")
        for widget, signal in ((self.enter, "currentIndexChanged"), (self.then, "currentIndexChanged"),
                               (self.speed, "valueChanged"), (self.replay, "valueChanged"),
                               (self.icon_speed, "valueChanged")):
            getattr(widget, signal).connect(self._edited)

        anim_form = QFormLayout()
        anim_form.addRow("Appear with", self.enter)
        anim_form.addRow("Then", self.then)
        anim_form.addRow("Speed", speed_row)
        anim_form.addRow("", self.step_label)
        anim_form.addRow("Replay the entrance every", self.replay)
        anim_form.addRow("Animated icons switch every", self.icon_speed)
        anim_form.addRow(self.moving_hint)
        anim_box = QGroupBox("Animation")
        anim_box.setLayout(anim_form)

        editors = QHBoxLayout()
        editors.addWidget(text_box, 3)
        editors.addWidget(anim_box, 2)

        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.preview, 1)
        layout.addLayout(live)
        layout.addSpacing(6)
        layout.addLayout(editors)

    # ----------------------------------------------------------- designs
    def _fill_design_combo(self) -> None:
        self.design_combo.blockSignals(True)
        self.design_combo.clear()
        for d in self.designs:
            self.design_combo.addItem(d.name)
        self.design_combo.setCurrentIndex(self.designs.index(self.current))
        self.design_combo.blockSignals(False)

    def _load_current(self) -> None:
        """Put the current design into the editors."""
        d = self.current
        self._loading = True
        self.rows[0].setText(d.row1)
        self.rows[1].setText(d.row2)
        self.align_group.button(st.ALIGNS.index(d.align)).setChecked(True)
        self.enter.setCurrentIndex(self.enter.findData(d.enter))
        self.then.setCurrentIndex(self.then.findData(d.then))
        self.speed.setValue(d.speed)
        self.replay.setValue(round(d.replay_s))
        self.icon_speed.setValue(d.glyph_ms / 1000)
        self._loading = False
        self._apply()
        self.player.restart()

    def _edited(self, *_args) -> None:
        if self._loading:
            return
        d = self.current
        d.row1, d.row2 = self.rows[0].text(), self.rows[1].text()
        d.align = st.ALIGNS[max(0, self.align_group.checkedId())]
        d.enter, d.then = self.enter.currentData(), self.then.currentData()
        d.speed = self.speed.value()
        d.replay_s = float(self.replay.value())
        d.glyph_ms = round(self.icon_speed.value() * 1000)
        self._apply()
        self.restart_later.start()   # replay from the start once the typing stops
        self.save_later.start()

    def _apply(self) -> None:
        """Hand a snapshot to the player (the LCD worker reads it from another thread)."""
        d = self.current
        self.player.design = d.copy()
        for i, edit in enumerate(self.rows):
            n = st.cell_count(edit.text(), d.glyphs)
            over = n > st.COLS and d.then != "scroll"
            self.counts[i].setText(f"{n}/{st.COLS}")
            self.counts[i].setStyleSheet("color: #B3261E;" if over else "color: gray;")
            self.counts[i].setToolTip("Only the first 16 fit. Choose Then: Scroll long rows to show the rest."
                                      if over else "")
        step = st.step_ms(d.speed, self.player.min_step_ms)
        self.step_label.setText(f"{step / 1000:.2f} s per step")
        self.moving_hint.setVisible(d.enter in st.MOVING or d.then in st.MOVING)

    def _switch_design(self, index: int) -> None:
        self.current = self.designs[index]
        self._load_current()
        self._save()

    def _unique(self, name: str) -> str:
        names = {d.name for d in self.designs}
        candidate, n = name, 2
        while candidate in names:
            candidate, n = f"{name} {n}", n + 1
        return candidate

    def _ask_name(self, title: str, value: str) -> str | None:
        name, ok = QInputDialog.getText(self, title, "Name", text=value)
        name = name.strip()
        return name if ok and name else None

    def _add(self, design: st.Design) -> None:
        self.designs.append(design)
        self.current = design
        self._fill_design_combo()
        self._load_current()
        self._save()

    def _new(self) -> None:
        name = self._ask_name("New design", self._unique("My design"))
        if name:
            self._add(st.Design(self._unique(name), "Hello", "", align="center"))

    def _duplicate(self) -> None:
        copy = self.current.copy()
        copy.name = self._unique(self.current.name)
        self._add(copy)

    def _rename(self) -> None:
        name = self._ask_name("Rename design", self.current.name)
        if name and name != self.current.name:
            self.current.name = self._unique(name)
            self._fill_design_combo()
            self._save()

    def _delete(self) -> None:
        answer = QMessageBox.question(self, "Delete design", f"Delete the design “{self.current.name}”?")
        if answer != QMessageBox.Yes:
            return
        index = self.designs.index(self.current)
        self.designs.remove(self.current)
        if not self.designs:
            self.designs = st.default_designs()
        self.current = self.designs[min(index, len(self.designs) - 1)]
        self._fill_design_combo()
        self._load_current()
        self._save()

    def _save(self) -> None:
        try:
            st.save_designs(self.path, self.designs, self.current.name)
        except OSError as e:
            self.status.setText(f"Could not save the designs: {e}")

    # -------------------------------------------------------------- icons
    def _focus_changed(self, _old, new) -> None:
        if new in self.rows:
            self._last_row = new

    def _insert(self, text: str) -> None:
        edit = self._last_row or self.rows[0]
        edit.insert(text)
        edit.setFocus()

    def _insert_live(self, token: str, icon: str | None) -> None:
        """A live value, labelled with its icon (added to the design's icons if it lacks it)."""
        if icon and st.ensure_icon(self.current, icon) is not None:
            self._insert("{" + icon + "}{" + token + "}")
        else:
            self._insert("{" + token + "}")

    def _insert_bitcoin(self) -> None:
        price = "${BTC>USD}"
        self._insert("{btc} " + price if st.ensure_icon(self.current, "btc") is not None else "BTC" + price)

    def _insert_currency(self) -> None:
        """The converter: an amount of one currency in another, as 1USD={USD>EUR}EUR."""
        dialog = CurrencyDialog(self.engine.live, self)
        if dialog.exec() and dialog.choice():
            self._insert(dialog.text())
        dialog.deleteLater()

    def _edit_glyph(self, slot: int) -> None:
        glyph = self.current.glyphs[slot]
        taken = {g.name for i, g in enumerate(self.current.glyphs) if i != slot}
        dialog = GlyphDialog(glyph, slot, taken, self)
        if not dialog.exec():
            return
        new = dialog.glyph()
        if new.name != glyph.name:   # keep the text pointing at this icon
            for edit in self.rows:
                edit.setText(edit.text().replace("{" + glyph.name + "}", "{" + new.name + "}"))
        self.current.glyphs[slot] = new
        self._edited()

    # ---------------------------------------------------------------- LCD
    def _worker(self):
        return self.engine.lcd_worker

    def is_live(self) -> bool:
        worker = self._worker()
        return worker is not None and worker.studio is self.player

    def _show_on_lcd(self) -> None:
        worker = self.engine.studio_worker()
        worker.studio_error = ""
        self.player.restart()
        worker.studio = self.player
        self._update_status()

    def _back_to_news(self) -> None:
        worker = self._worker()
        if worker is not None and worker.studio is self.player:
            worker.studio = None
        self._update_status()

    def _update_status(self) -> None:
        worker = self._worker()
        live = self.is_live()
        port = worker.display.port_in_use if worker else None
        if worker and worker.studio_error == "old_firmware":
            text = "The Uno has old firmware. Upload firmware/news_ticker to use the LCD Studio."
        elif worker and worker.studio_error == "render":
            text = "This design could not be drawn on the LCD. The log has the details."
        elif live and worker.state == "connected":
            text = f"On the LCD now ({port}). Edits show up there as you make them."
        elif live:
            text = "Waiting for the Uno. This shows on the LCD as soon as it is plugged in."
        elif worker is None:
            text = "Preview only. Headlines on the LCD are off in Settings; Show on LCD still works."
        elif worker.state in ("missing", "lost"):
            text = "Uno not found. Plug it in to show this on the LCD."
        elif not worker.news:
            text = "Preview only. Press Show on LCD to send it to the LCD."
        else:
            text = "Preview. The LCD is showing the news."
        if self.status.text() != text:
            self.status.setText(text)
        self.news_button.setEnabled(live)
        self.show_button.setText("Restart on LCD" if live else "Show on LCD")

    # -------------------------------------------------------------- timing
    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last_tick = min(0.2, now - self._last_tick), now
        frame = self.player.frame()
        self.preview.show_frame(frame, dt)
        phase = int(self.player.elapsed_ms() // max(200, self.current.glyph_ms)) % 2
        for chip, glyph in zip(self.chips, self.current.glyphs):
            chip.set_glyph(glyph, phase)
        self._update_status()
        phone = f"Insert {{phone_bat}}. {self.engine.live.phone_status()}"
        if self.live_buttons["phone_bat"].toolTip() != phone:
            self.live_buttons["phone_bat"].setToolTip(phone)
        rates = ("Convert an amount from one currency to another, live: 1USD=0.9203EUR. "
                 "Bitcoin and other coins work too. " + self.engine.live.rates_status())
        if self.live_buttons["fx"].toolTip() != rates:
            self.live_buttons["fx"].setToolTip(rates)

    def showEvent(self, e) -> None:
        self._last_tick = time.monotonic()
        self.tick.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self.tick.stop()   # the LCD keeps playing: the worker asks the player for frames itself
        super().hideEvent(e)

    def closeEvent(self, e) -> None:
        if self.save_later.isActive():
            self.save_later.stop()
            self._save()
        e.ignore()
        self.hide()
