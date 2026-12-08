"""Settings dialog: the common knobs. Everything else is in config.json (button opens it)."""

from __future__ import annotations

import os

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)

from core import settings as settings_mod

from . import autostart
from .common import app_icon


def _spin(lo: int, hi: int, value, suffix: str = "") -> QSpinBox:
    box = QSpinBox(minimum=lo, maximum=hi, suffix=suffix)
    box.setValue(int(value))
    return box


class SettingsDialog(QDialog):
    def __init__(self, settings, engine, parent=None):
        super().__init__(parent)
        self.s = settings
        self.engine = engine
        self.setWindowTitle("AI Ticker — Settings")
        self.setWindowIcon(app_icon())
        d, lcd = settings.desktop, settings.lcd

        self.autostart = QCheckBox("Start AI Ticker with Windows")
        self.autostart.setChecked(bool(d.start_with_windows))
        self.poll = _spin(1, 240, settings.poll_minutes, " min")

        self.hold = QDoubleSpinBox(minimum=1, maximum=30, singleStep=0.5, suffix=" s")
        self.hold.setValue(float(d.page_hold_seconds))
        self.cycle = _spin(1, 100, d.cycle_items, " headlines")
        self.opacity = _spin(30, 100, round(float(d.opacity) * 100), " %")

        self.lcd_on = QCheckBox("Send headlines to the Uno LCD (needs a restart)")
        self.lcd_on.setChecked(bool(lcd.enabled))
        self.lcd_page = _spin(500, 20000, lcd.page_ms, " ms")
        topic = settings.ntfy.topic
        self.ntfy_on = QCheckBox(f"Push to ntfy topic '{topic}'" if topic else
                                 "Push to ntfy (first set ntfy.topic in config.json)")
        self.ntfy_on.setChecked(bool(settings.ntfy.enabled and topic))
        self.ntfy_on.setEnabled(bool(topic))

        general = QFormLayout()
        general.addRow(self.autostart)
        general.addRow("Check feeds every", self.poll)
        widget = QFormLayout()
        widget.addRow("Show each headline page for", self.hold)
        widget.addRow("Cycle through the newest", self.cycle)
        widget.addRow("Opacity", self.opacity)
        outputs = QFormLayout()
        outputs.addRow(self.lcd_on)
        outputs.addRow("LCD page time", self.lcd_page)
        outputs.addRow(self.ntfy_on)

        open_config = QPushButton("Open config.json…")
        open_config.clicked.connect(lambda: os.startfile(settings_mod.CONFIG_FILE))
        open_logs = QPushButton("Open logs folder")
        open_logs.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(settings_mod.log_dir(settings)))))
        extra = QHBoxLayout()
        extra.addWidget(open_config)
        extra.addWidget(open_logs)
        extra.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        for title, form in (("General", general), ("Widget", widget), ("Outputs", outputs)):
            box = QGroupBox(title)
            box.setLayout(form)
            layout.addWidget(box)
        note = QLabel("More options (colors, sizes, catch-up, retention, feeds) are in config.json.")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        layout.addWidget(note)
        layout.addLayout(extra)
        layout.addWidget(buttons)

    def accept(self) -> None:
        s, d = self.s, self.s.desktop
        if self.autostart.isChecked() != bool(d.start_with_windows) or self.autostart.isChecked() != autostart.is_enabled():
            autostart.set_enabled(self.autostart.isChecked())
        d["start_with_windows"] = self.autostart.isChecked()
        s["poll_minutes"] = self.poll.value()
        d["page_hold_seconds"] = self.hold.value()
        d["cycle_items"] = self.cycle.value()
        d["opacity"] = self.opacity.value() / 100
        s.lcd["enabled"] = self.lcd_on.isChecked()
        s.lcd["page_ms"] = self.lcd_page.value()
        s.ntfy["enabled"] = self.ntfy_on.isChecked()
        settings_mod.save(s)
        self.engine.use_ntfy = self.ntfy_on.isChecked()
        if self.engine.lcd_worker:
            self.engine.lcd_worker.request_reconfigure()
        super().accept()
