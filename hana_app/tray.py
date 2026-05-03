"""
tray.py — System tray (menu bar) icon for HANA Desktop Assistant.

Provides a menu bar icon with options:
- Start/Stop Listening
- Mute/Unmute Voice (text-only mode)
- Skip Current Task
- Text Input (Ctrl+K)
- Quit
"""

import os

from PyQt6.QtWidgets import QSystemTrayIcon, QMenu
from PyQt6.QtGui import QIcon, QAction, QPixmap, QPainter, QColor, QLinearGradient, QFont
from PyQt6.QtCore import Qt, pyqtSignal, QObject

from hana_app.styles import TRAY_MENU_QSS


ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
TRAY_ICON_PATH = os.path.join(ASSETS_DIR, "tray_icon.png")


def _create_fallback_icon() -> QIcon:
    """Create a programmatic tray icon if the PNG asset is missing."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    gradient = QLinearGradient(0, 0, 64, 64)
    gradient.setColorAt(0.0, QColor(60, 60, 70))
    gradient.setColorAt(1.0, QColor(30, 30, 35))

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)

    painter.setPen(QColor(255, 255, 255))
    font = QFont("SF Pro Text", 30)
    font.setWeight(QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "H")

    painter.end()
    return QIcon(pixmap)


class SystemTray(QObject):
    """
    System tray icon with context menu.
    
    Signals:
        open_spotlight    — user clicked "Text Input" or single-clicked tray icon
        toggle_listening  — user toggled Start/Stop Listening (emits bool)
        quit_app          — user clicked Quit
    """

    open_spotlight = pyqtSignal()
    toggle_listening = pyqtSignal(bool)
    toggle_speech = pyqtSignal(bool)   # True = speech on, False = muted
    skip_task = pyqtSignal()
    quit_app = pyqtSignal()

    def __init__(self, bridge, parent=None):
        super().__init__(parent)
        self._bridge = bridge
        self._is_listening = True
        self._speech_enabled = True

        self._tray = QSystemTrayIcon()

        # Load icon
        if os.path.exists(TRAY_ICON_PATH):
            icon = QIcon(TRAY_ICON_PATH)
        else:
            icon = _create_fallback_icon()

        self._tray.setIcon(icon)
        self._tray.setToolTip("HANA — AI Desktop Assistant")

        # Context menu
        menu = QMenu()
        menu.setStyleSheet(TRAY_MENU_QSS)

        # Listen toggle
        self._listen_action = QAction("🔴  Stop Listening", menu)
        self._listen_action.triggered.connect(self._on_toggle_listen)
        menu.addAction(self._listen_action)

        # Speech toggle (mute/unmute voice output)
        self._speech_action = QAction("🔇  Mute Voice", menu)
        self._speech_action.triggered.connect(self._on_toggle_speech)
        menu.addAction(self._speech_action)

        menu.addSeparator()

        # Skip current task
        self._skip_action = QAction("⏭  Skip Task", menu)
        self._skip_action.triggered.connect(lambda: self.skip_task.emit())
        menu.addAction(self._skip_action)

        # Text input
        text_action = QAction("⌨  Text Input  (⌃K)", menu)
        text_action.triggered.connect(lambda: self.open_spotlight.emit())
        menu.addAction(text_action)

        menu.addSeparator()

        # Quit
        quit_action = QAction("⏻  Quit HANA", menu)
        quit_action.triggered.connect(lambda: self.quit_app.emit())
        menu.addAction(quit_action)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.show()

        # Update listen label when state changes
        bridge.state_changed.connect(self._on_state_changed)

    def _on_activated(self, reason):
        """Handle single-click."""
        # Spotlight (text input) now strictly handled by Ctrl+K per design requirement
        pass

    def _on_toggle_listen(self):
        """Toggle listening on/off."""
        self._is_listening = not self._is_listening
        self._update_listen_label()
        self.toggle_listening.emit(self._is_listening)

    def _update_listen_label(self):
        if self._is_listening:
            self._listen_action.setText("🔴  Stop Listening")
        else:
            self._listen_action.setText("🎤  Start Listening")

    def _on_toggle_speech(self):
        """Toggle speech output on/off (text-only mode)."""
        self._speech_enabled = not self._speech_enabled
        if self._speech_enabled:
            self._speech_action.setText("🔇  Mute Voice")
        else:
            self._speech_action.setText("🔊  Unmute Voice")
        self.toggle_speech.emit(self._speech_enabled)

    def _on_state_changed(self, state: str, text: str):
        """Update tooltip based on state."""
        self._tray.setToolTip(f"HANA — {text}")

    def hide(self):
        self._tray.hide()
