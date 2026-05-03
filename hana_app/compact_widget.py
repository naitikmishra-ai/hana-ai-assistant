"""
compact_widget.py — Siri-like compact floating panel.

Clean vertical layout with status indicator dot + text.
Dynamically sizes to fit content exactly — no gaps.
Floats above ALL applications using native macOS Cocoa window levels.
"""

import platform
import ctypes
import ctypes.util

from PyQt6.QtWidgets import QWidget, QLabel, QHBoxLayout, QVBoxLayout, QApplication
from PyQt6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QRectF
from PyQt6.QtGui import QPainter, QColor, QPainterPath, QBrush, QPen, QFontMetrics

from hana_app.styles import Colors, Fonts, COMPACT_TEXT_QSS
from hana_app.state_manager import AssistantState


def _make_overlay(widget):
    """Use native Cocoa API to float above ALL apps on macOS."""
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
            msg(ns_window, "setLevel:", ctypes.c_long(25))
            msg(ns_window, "setCollectionBehavior:", ctypes.c_ulong((1 << 0) | (1 << 4)))
    except Exception:
        pass


class CompactWidget(QWidget):
    """
    Minimal floating notification panel — like Siri on macOS.

    - Vertical layout: status row + response text
    - Dynamically sizes to fit content exactly
    - No unnecessary gaps
    - Top-right of screen
    """

    WIDTH = 380
    MIN_HEIGHT = 48
    MAX_HEIGHT = 600
    CORNER_RADIUS = 14
    AUTO_HIDE_MS = 10000

    # State colors for the indicator dot
    STATE_COLORS = {
        "idle":       "#6B7280",
        "listening":  "#34D399",
        "processing": "#FBBF24",
        "speaking":   "#FB7185",
        "loading":    "#6B7280",
    }

    def __init__(self, bridge, parent=None):
        super().__init__(parent)
        self._bridge = bridge
        self._current_state = "idle"
        self._is_showing = False
        self._native_set = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(self.WIDTH)
        self.setFixedHeight(self.MIN_HEIGHT)

        self._setup_ui()
        self._position()

        # Auto-hide timer
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._auto_hide)

        # Connect bridge signals
        bridge.state_changed.connect(self._on_state_changed)
        bridge.user_text_signal.connect(self._on_user_text)
        bridge.response_signal.connect(self._on_response)
        if hasattr(bridge, 'stream_signal'):
            bridge.stream_signal.connect(self._on_stream)

    def _setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 10, 16, 10)
        main_layout.setSpacing(6)

        # ── Status row: dot + label ──
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        status_row.setContentsMargins(0, 0, 0, 0)

        self._dot = QLabel("●")
        self._dot.setFixedSize(16, 16)
        self._dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._dot.setStyleSheet(f"color: {self.STATE_COLORS['idle']}; font-size: 8px; background: transparent;")
        status_row.addWidget(self._dot)

        self._status_label = QLabel("Ready")
        self._status_label.setFont(Fonts.primary(11, bold=True))
        self._status_label.setStyleSheet(f"""
            color: {Colors.TEXT_MUTED.name()};
            font-size: 11px;
            font-weight: 600;
            background: transparent;
        """)
        status_row.addWidget(self._status_label)
        status_row.addStretch(1)

        main_layout.addLayout(status_row)

        # ── Content text ──
        self._content_label = QLabel("")
        self._content_label.setFont(Fonts.primary(12))
        self._content_label.setWordWrap(True)
        self._content_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._content_label.setStyleSheet(f"""
            color: {Colors.TEXT_PRIMARY.name()};
            font-size: 12px;
            background: transparent;
            line-height: 1.4;
        """)
        self._content_label.hide()  # Hidden until there's content
        main_layout.addWidget(self._content_label)

    def _position(self):
        """Position at top-right of screen, below menu bar."""
        if hasattr(self, '_drag_pos'):
            return  # Prevent snapping back to corner if user dragged it
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.right() - self.width() - 16
            y = geo.top() + 16
            self.move(int(x), int(y))

    def _apply_native_overlay(self):
        """Apply native macOS overlay level after widget is shown."""
        if not self._native_set:
            _make_overlay(self)
            self._native_set = True

    def paintEvent(self, event):
        """Draw clean dark glass background."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(0, 0, self.width(), self.height())

        # Soft shadow
        for i in range(3):
            alpha = int(15 - i * 4)
            if alpha <= 0:
                break
            shadow_rect = rect.adjusted(-i, -i, i, i)
            sp = QPainterPath()
            sp.addRoundedRect(shadow_rect, self.CORNER_RADIUS + i, self.CORNER_RADIUS + i)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(0, 0, 0, alpha)))
            painter.drawPath(sp)

        # Background
        path = QPainterPath()
        path.addRoundedRect(rect, self.CORNER_RADIUS, self.CORNER_RADIUS)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(28, 28, 30, 235)))
        painter.drawPath(path)

        # Thin border
        painter.setPen(QPen(QColor(255, 255, 255, 15), 0.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        painter.end()

    # ── State handling ──

    def _on_state_changed(self, state: str, status_text: str):
        """Handle state transitions."""
        self._current_state = state

        # Update dot color
        color = self.STATE_COLORS.get(state, self.STATE_COLORS["idle"])
        self._dot.setStyleSheet(f"color: {color}; font-size: 8px; background: transparent;")

        # Update status label
        self._status_label.setStyleSheet(f"""
            color: {color};
            font-size: 11px;
            font-weight: 600;
            background: transparent;
        """)
        self._status_label.setText(status_text)

        # Show/hide logic
        if state in ("listening", "processing", "speaking"):
            self._hide_timer.stop()
            if not self._is_showing:
                self._show_animated()
        elif state == "idle":
            # Only auto-hide if the user hasn't manually pinned it by dragging
            if not hasattr(self, '_drag_pos'):
                self._hide_timer.start(self.AUTO_HIDE_MS)

        self.update()

    def _on_user_text(self, text: str):
        """Show user's query."""
        truncated = text[:500] + "..." if len(text) > 500 else text
        self._content_label.setText(f'"{truncated}"')
        self._content_label.show()
        self._fit_to_content()

    def _on_response(self, text: str):
        """Show Hana's response."""
        truncated = text[:1500] + "..." if len(text) > 1500 else text
        self._content_label.setText(truncated)
        self._content_label.show()
        self._fit_to_content()

    def _on_stream(self, text: str):
        """Show live streaming backend activity."""
        truncated = text[-1500:]
        if len(text) > 1500:
            truncated = "..." + truncated
        self._content_label.setText(truncated)
        self._content_label.show()
        self._fit_to_content()

    def _fit_to_content(self):
        """Calculate exact height needed and resize — no gaps."""
        content = self._content_label.text()
        if not content:
            self._content_label.hide()
            self.setFixedHeight(self.MIN_HEIGHT)
            self._position()
            return

        # Available width for text
        text_width = self.WIDTH - 32  # 16px margin each side

        # Measure text height with word wrapping
        fm = QFontMetrics(self._content_label.font())
        text_rect = fm.boundingRect(
            0, 0, text_width, 10000,
            int(Qt.TextFlag.TextWordWrap), content
        )

        # Total: top_pad(10) + status_row(16) + spacing(6) + text + bottom_pad(10)
        needed = 10 + 16 + 6 + text_rect.height() + 10
        height = max(self.MIN_HEIGHT, min(int(needed), self.MAX_HEIGHT))

        self.setFixedHeight(height)
        self._position()

    # ── Show/hide animations ──

    def _show_animated(self):
        """Fade in."""
        self._is_showing = True
        self._position()
        self.setWindowOpacity(0)
        self.show()
        self.raise_()

        QTimer.singleShot(50, self._apply_native_overlay)

        self._show_anim = QPropertyAnimation(self, b"windowOpacity")
        self._show_anim.setDuration(200)
        self._show_anim.setStartValue(0.0)
        self._show_anim.setEndValue(1.0)
        self._show_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._show_anim.start()

    def _auto_hide(self):
        """Fade out after idle timeout."""
        if self._current_state != "idle":
            return
        self._hide_anim = QPropertyAnimation(self, b"windowOpacity")
        self._hide_anim.setDuration(300)
        self._hide_anim.setStartValue(1.0)
        self._hide_anim.setEndValue(0.0)
        self._hide_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._hide_anim.finished.connect(self._on_hidden)
        self._hide_anim.start()

    def _on_hidden(self):
        """Called when fade-out completes."""
        self.hide()
        self._is_showing = False
        self._content_label.setText("")
        self._content_label.hide()
        self.setFixedHeight(self.MIN_HEIGHT)

    # ── Mouse dragging ──

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if hasattr(self, '_drag_pos') and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            # If user drags the window manually, prevent it from auto-hiding
            # so they can keep it open while things happen in the background.
            self._hide_timer.stop()
