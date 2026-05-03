"""
styles.py — Design system for HANA Desktop Assistant.

Color palette, typography, and QSS stylesheets for
spotlight input, compact widget, and system tray menu.
"""

from PyQt6.QtGui import QColor, QFont


# ── Color Palette ───────────────────────────────────────────────────────

class Colors:
    # Monochrome (Idle)
    GRAPHITE_500 = QColor("#64748B")
    GRAPHITE_400 = QColor("#94A3B8")
    GRAPHITE_300 = QColor("#CBD5E1")

    # Emerald (Listening)
    EMERALD_500 = QColor("#10B981")
    EMERALD_400 = QColor("#34D399")

    # Amber (Processing)
    AMBER_500 = QColor("#F59E0B")
    AMBER_400 = QColor("#FBBF24")

    # Coral (Speaking)
    CORAL_500 = QColor("#F43F5E")
    CORAL_400 = QColor("#FB7185")

    # Surfaces (minimal frosted glass)
    SURFACE_DARK = QColor(15, 15, 20, 235)
    SURFACE_DARKER = QColor(10, 10, 15, 245)
    SURFACE_GLASS = QColor(30, 30, 35, 180)

    # Text
    TEXT_PRIMARY = QColor("#F8FAFC")
    TEXT_SECONDARY = QColor("#94A3B8")
    TEXT_MUTED = QColor("#64748B")

    # Borders
    BORDER_SUBTLE = QColor(255, 255, 255, 12)
    BORDER_GLOW = QColor(255, 255, 255, 50)


def rgba(color: QColor) -> str:
    """Convert QColor to rgba() CSS string."""
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha() / 255:.2f})"


class Fonts:
    @staticmethod
    def primary(size: int = 13, bold: bool = False) -> QFont:
        font = QFont("SF Pro Text", size)
        font.setFamilies(["SF Pro Text", "Helvetica Neue", "Kohinoor Devanagari", "sans-serif"])
        if bold:
            font.setWeight(QFont.Weight.DemiBold)
        return font

    @staticmethod
    def mono(size: int = 12) -> QFont:
        font = QFont("SF Mono", size)
        if not font.exactMatch():
            font = QFont("Menlo", size)
        return font


# ── Spotlight Input QSS ─────────────────────────────────────────────────

SPOTLIGHT_INPUT_QSS = f"""
QLineEdit {{
    background: transparent;
    color: {Colors.TEXT_PRIMARY.name()};
    border: none;
    padding: 0px 8px;
    font-size: 18px;
    font-family: "SF Pro Text", "Helvetica Neue", "Kohinoor Devanagari", sans-serif;
    selection-background-color: {rgba(Colors.GRAPHITE_500)};
}}
QLineEdit::placeholder {{
    color: {rgba(Colors.TEXT_MUTED)};
}}
"""

# ── Compact Widget QSS ──────────────────────────────────────────────────

COMPACT_STATUS_QSS = f"""
QLabel {{
    color: {Colors.TEXT_SECONDARY.name()};
    font-size: 11px;
    font-weight: 600;
    font-family: "SF Pro Text", "Helvetica Neue", "Kohinoor Devanagari", sans-serif;
    background: transparent;
}}
"""

COMPACT_TEXT_QSS = f"""
QLabel {{
    color: {Colors.TEXT_PRIMARY.name()};
    font-size: 13px;
    font-family: "SF Pro Text", "Helvetica Neue", "Kohinoor Devanagari", sans-serif;
    background: transparent;
}}
"""

# ── System Tray Menu QSS ────────────────────────────────────────────────

TRAY_MENU_QSS = """
QMenu {
    background-color: rgba(15, 15, 20, 245);
    color: rgb(248, 250, 252);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    padding: 6px;
    font-size: 13px;
    font-family: "SF Pro Text", "Helvetica Neue", "Kohinoor Devanagari", sans-serif;
}
QMenu::item {
    padding: 8px 24px 8px 16px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: rgba(255, 255, 255, 0.1);
    color: white;
}
QMenu::separator {
    height: 1px;
    background: rgba(255, 255, 255, 0.08);
    margin: 4px 8px;
}
"""
