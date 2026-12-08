"""AI Ticker desktop app: core engine in background threads + widget + tray icon.

    .venv\\Scripts\\pythonw -m desktop      (from the repo root; no console window)
"""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from core import engine as engine_mod, settings as settings_mod, sources
from core.ticker import setup_logging

from . import autostart
from .common import Companies, app_icon
from .history import HistoryWindow
from .settings_dialog import SettingsDialog
from .studio import StudioWindow
from .widget import TickerWidget

log = logging.getLogger("ticker.desktop")


class TickerApp:
    def __init__(self, app: QApplication, settings, config: sources.Config, engine: engine_mod.Engine):
        self.app = app
        self.s = settings
        self.engine = engine
        self.companies = Companies(config)
        self.widget = TickerWidget(settings, self.companies, engine.db_path)
        self.history = HistoryWindow(settings, self.companies, engine.db_path)
        self.studio: StudioWindow | None = None   # created the first time it is opened
        self.tray = QSystemTrayIcon(app_icon())

        menu = QMenu()
        self.toggle_action = menu.addAction("Hide widget", self.toggle_widget)
        self.pause_action = menu.addAction("Pause", lambda: self.widget.set_paused(not self.widget.paused))
        menu.addAction("Check feeds now", engine.request_poll)
        menu.addSeparator()
        menu.addAction("History…", self.show_history)
        menu.addAction("LCD Studio…", self.show_studio)
        menu.addAction("Settings…", self.show_settings)
        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.setToolTip("AI Ticker")
        self.tray.show()

        self.widget.unread_changed.connect(self._unread_changed)
        self.widget.paused_changed.connect(lambda p: self.pause_action.setText("Resume" if p else "Pause"))
        self.widget.history_requested.connect(self.show_history)
        self.widget.studio_requested.connect(self.show_studio)
        self.widget.settings_requested.connect(self.show_settings)
        self.widget.quit_requested.connect(self.quit)
        self.history.changed.connect(self.widget.refresh)
        self._unread_changed(self.widget.unread)

        if self.s.desktop.visible:
            self.widget.show()
        self._sync_toggle_text()

    def _unread_changed(self, n: int) -> None:
        self.tray.setToolTip(f"AI Ticker — {n} unread" if n else "AI Ticker — all read")

    def _tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.toggle_widget()

    def _sync_toggle_text(self) -> None:
        self.toggle_action.setText("Hide widget" if self.widget.isVisible() else "Show widget")

    def toggle_widget(self) -> None:
        visible = not self.widget.isVisible()
        self.widget.setVisible(visible)
        self.s.desktop["visible"] = visible
        settings_mod.save(self.s)
        self._sync_toggle_text()

    def show_history(self) -> None:
        self.history.show()
        self.history.raise_()
        self.history.activateWindow()

    def show_studio(self) -> None:
        if self.studio is None:
            self.studio = StudioWindow(self.s, self.engine)
        self.studio.show()
        self.studio.raise_()
        self.studio.activateWindow()

    def show_settings(self) -> None:
        dialog = SettingsDialog(self.s, self.engine)
        if dialog.exec():
            self.widget.apply_settings()

    def quit(self) -> None:
        self.tray.hide()
        self.app.quit()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("AI Ticker")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())

    settings = settings_mod.load()
    setup_logging(settings_mod.log_dir(settings))
    sys.excepthook = lambda *exc: log.critical("unhandled error", exc_info=exc)

    try:
        config = sources.load_config(settings_mod.feeds_path(settings))
        engine = engine_mod.Engine(settings, config)
        engine.start()
    except engine_mod.AlreadyRunning:
        QMessageBox.information(None, "AI Ticker", "AI Ticker is already running (look for its tray icon).")
        return 0
    except Exception as e:
        log.exception("startup failed")
        QMessageBox.critical(None, "AI Ticker", f"AI Ticker could not start:\n\n{e}")
        return 1

    autostart.sync(bool(settings.desktop.start_with_windows))
    ticker_app = TickerApp(app, settings, config, engine)
    app.aboutToQuit.connect(engine.stop)
    log.info("desktop app ready")
    code = app.exec()
    del ticker_app
    return code
