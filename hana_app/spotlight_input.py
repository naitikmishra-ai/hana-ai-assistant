"""
spotlight_input.py — Spotlight/Raycast-style text input popup.

Activated by Ctrl+K. A frameless, centered, dark glassmorphic pill
with a text input field. Press Enter to submit, Escape to dismiss.
Floats above ALL applications using native macOS Cocoa window levels.
"""

import platform
import ctypes
import ctypes.util

from PyQt6.QtWidgets import QWidget, QLineEdit, QLabel, QHBoxLayout, QApplication
from PyQt6.QtCore import Qt, pyqtSignal, QPropertyAnimation, QEasingCurve, QRectF, QTimer
from PyQt6.QtGui import QPainter, QColor, QPainterPath, QBrush, QPen

from hana_app.styles import Colors, Fonts, SPOTLIGHT_INPUT_QSS, rgba


def _make_overlay(widget):
    """Use native Cocoa API (via ctypes) to float above ALL apps on macOS."""
    if platform.system() != "Darwin":
        return
    try:
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        objc.objc_msgSend.restype = ctypes.c_void_p
        objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        def sel(name):
            objc.sel_registerName.restype = ctypes.c_void_p
            return objc.sel_registerName(name.encode())

        def msg(obj, selector, *args):
            objc.objc_msgSend.restype = ctypes.c_void_p
            if args:
                objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + \
                    [type(a) for a in args]
            else:
                objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            return objc.objc_msgSend(obj, sel(selector), *args)

        view_ptr = int(widget.winId())
        ns_window = msg(view_ptr, "window")
        if ns_window:
            # NSStatusWindowLevel = 25
            msg(ns_window, "setLevel:", ctypes.c_long(25))
            # CanJoinAllSpaces | Stationary
            msg(ns_window, "setCollectionBehavior:", ctypes.c_ulong((1 << 0) | (1 << 4)))
    except Exception:
        pass


class SpotlightInput(QWidget):
    """
    macOS Spotlight-style text input popup.

    - Frameless, transparent, always on top of ALL windows
    - Centered horizontally, ~1/3 from top of screen
    - 600×56 rounded pill
    - "✦" prefix, text input, subtle border glow
    - Enter submits, Escape cancels

    Signals:
        text_submitted(str) — emitted when user presses Enter
    """

    text_submitted = pyqtSignal(str)

    WIDTH = 600
    HEIGHT = 56
    CORNER_RADIUS = 16

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFixedSize(self.WIDTH + 16, self.HEIGHT + 16)

        self._setup_ui()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 8, 20, 8)
        layout.setSpacing(10)

        # ✦ prefix icon
        icon = QLabel("✦")
        icon.setFixedSize(24, 24)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet(f"""
            QLabel {{
                color: {Colors.TEXT_MUTED.name()};
                font-size: 16px;
                background: transparent;
            }}
        """)
        layout.addWidget(icon)

        # Text input
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask Hana anything...")
        self._input.setStyleSheet(SPOTLIGHT_INPUT_QSS)
        self._input.setFont(Fonts.primary(18))
        self._input.returnPressed.connect(self._on_submit)
        layout.addWidget(self._input, 1)

        # Shortcut hint
        hint = QLabel("ESC")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet(f"""
            QLabel {{
                color: {rgba(Colors.TEXT_MUTED)};
                font-size: 10px;
                background: {rgba(QColor(255, 255, 255, 10))};
                border-radius: 4px;
                padding: 2px 6px;
            }}
        """)
        hint.setFixedHeight(20)
        layout.addWidget(hint)

    def paintEvent(self, event):
        """Draw the minimal pill background."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(8, 8, self.width() - 16, self.height() - 16)

        # Soft shadow
        for i in range(4):
            shadow_color = QColor(0, 0, 0, int(25 - i * 5))
            shadow_rect = rect.adjusted(-i * 1.5, -i, i * 1.5, i * 1.5)
            sp = QPainterPath()
            sp.addRoundedRect(shadow_rect, self.CORNER_RADIUS + i, self.CORNER_RADIUS + i)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(shadow_color))
            painter.drawPath(sp)

        # Background — dark frosted glass
        path = QPainterPath()
        path.addRoundedRect(rect, self.CORNER_RADIUS, self.CORNER_RADIUS)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(20, 20, 24, 240)))
        painter.drawPath(path)

        # Single thin border — white at very low opacity
        painter.setPen(QPen(QColor(255, 255, 255, 18), 0.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        painter.end()

    def activate(self):
        """Show the spotlight input, centered on screen."""
        if self.isVisible():
            # Already showing — just refocus
            self._input.setFocus()
            return

        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.center().x() - (self.width() // 2)
            y = int(geo.top() + geo.height() * 0.3)
            self.move(x, y)

        self._input.clear()
        self.setWindowOpacity(0)
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

        # Apply native overlay after show
        QTimer.singleShot(50, lambda: _make_overlay(self))

        # Fade in
        self._anim = QPropertyAnimation(self, b"windowOpacity")
        self._anim.setDuration(150)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

    def dismiss(self):
        """Hide the spotlight input with fade."""
        if not self.isVisible():
            return
        self._anim = QPropertyAnimation(self, b"windowOpacity")
        self._anim.setDuration(120)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._anim.finished.connect(self._on_dismissed)
        self._anim.start()

    def _on_dismissed(self):
        """Called when fade-out completes. Hides only the spotlight widget."""
        self.hide()

    def _on_submit(self):
        """Handle Enter key."""
        text = self._input.text().strip()
        if text:
            self.text_submitted.emit(text)
            self.dismiss()

    def keyPressEvent(self, event):
        """Handle Escape key."""
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)
