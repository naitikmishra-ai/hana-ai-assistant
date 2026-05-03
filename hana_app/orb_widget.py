"""
orb_widget.py — Animated AI orb for HANA Desktop Assistant.

Renders a reactive, state-driven animated orb using QPainter.
States: idle (breathing pulse), listening (ripple rings), 
processing (orbital particles), speaking (waveform bars).

Supports configurable size for embedding in compact widgets.
"""

import math
import random

from PyQt6.QtWidgets import QWidget
from PyQt6.QtCore import Qt, QTimer, QPointF
from PyQt6.QtGui import (
    QPainter, QRadialGradient, QColor, QPen, QBrush
)

from hana_app.state_manager import AssistantState


class Particle:
    """Orbital particle for processing state."""
    __slots__ = ('angle', 'radius', 'speed', 'size', 'color', 'alpha', 'trail_len')

    def __init__(self, angle, radius, speed, size, color):
        self.angle = angle
        self.radius = radius
        self.speed = speed
        self.size = size
        self.color = color
        self.alpha = random.uniform(0.4, 1.0)
        self.trail_len = random.randint(3, 8)


class Ripple:
    """Expanding ring for listening state."""
    __slots__ = ('radius', 'max_radius', 'alpha', 'speed', 'thickness')

    def __init__(self, max_radius):
        self.radius = 0.0
        self.max_radius = max_radius
        self.alpha = 1.0
        self.speed = random.uniform(0.8, 1.5)
        self.thickness = random.uniform(1.5, 3.0)


class OrbWidget(QWidget):
    """
    Animated orb widget — the visual centerpiece of HANA.
    
    Renders at 60fps with smooth transitions between states.
    
    Args:
        state_manager: Optional StateManager to auto-connect signals.
        parent: Parent widget.
        size: Widget size in pixels (default 200).
        radius: Base orb radius in pixels (default 55).
    """

    def __init__(self, state_manager=None, parent=None, size=200, radius=55):
        super().__init__(parent)

        self.BASE_RADIUS = radius
        self.WIDGET_SIZE = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        # Animation state
        self._time = 0.0
        self._state = AssistantState.IDLE
        self._target_scale = 1.0
        self._current_scale = 1.0
        self._target_glow = 0.3
        self._current_glow = 0.3
        self._color_phase = 0.0

        # Particles (processing state)
        self._particles = []
        self._init_particles()

        # Ripples (listening state)
        self._ripples = []
        self._last_ripple_time = 0.0

        # Waveform data (speaking state)
        self._wave_bars = [0.0] * 24
        self._wave_targets = [0.0] * 24

        # Transition tracking
        self._transition_progress = 1.0
        self._prev_state = AssistantState.IDLE

        # Connect state manager if provided
        if state_manager is not None:
            state_manager.state_changed.connect(self._on_state_changed)

        # Animation timer — 60fps
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def set_state(self, new_state: str):
        """Public method to set state directly (used without StateManager)."""
        self._on_state_changed(new_state)

    def _init_particles(self):
        """Create orbital particles for processing animation."""
        colors = [
            QColor(245, 158, 11),   # Amber 500
            QColor(251, 191, 36),   # Amber 400
            QColor(252, 211, 77),   # Amber 300
            QColor(253, 230, 138),  # Light amber
            QColor(255, 251, 235),  # Whiteish Amber
        ]
        self._particles = []
        for i in range(18):
            p = Particle(
                angle=random.uniform(0, 2 * math.pi),
                radius=random.uniform(self.BASE_RADIUS * 0.9, self.BASE_RADIUS * 1.55),
                speed=random.uniform(0.3, 1.2) * (1 if random.random() > 0.3 else -1),
                size=random.uniform(1.5, self.BASE_RADIUS * 0.08),
                color=random.choice(colors),
            )
            self._particles.append(p)

    def _on_state_changed(self, new_state: str):
        """Handle state transitions with smooth animation."""
        self._prev_state = self._state
        self._state = new_state
        self._transition_progress = 0.0

        if new_state == AssistantState.IDLE:
            self._target_scale = 1.0
            self._target_glow = 0.3
        elif new_state == AssistantState.LISTENING:
            self._target_scale = 1.08
            self._target_glow = 0.6
            self._ripples.clear()
        elif new_state == AssistantState.PROCESSING:
            self._target_scale = 0.95
            self._target_glow = 0.5
            self._init_particles()
        elif new_state == AssistantState.SPEAKING:
            self._target_scale = 1.05
            self._target_glow = 0.7
            self._wave_targets = [random.uniform(0.2, 0.8) for _ in range(24)]
        elif new_state == AssistantState.LOADING:
            self._target_scale = 0.9
            self._target_glow = 0.4

    def _tick(self):
        """Animation frame update."""
        dt = 0.016
        self._time += dt

        lerp = 0.08
        self._current_scale += (self._target_scale - self._current_scale) * lerp
        self._current_glow += (self._target_glow - self._current_glow) * lerp
        self._color_phase += dt * 0.5

        if self._transition_progress < 1.0:
            self._transition_progress = min(1.0, self._transition_progress + dt * 2.5)

        if self._state in (AssistantState.IDLE, AssistantState.LOADING):
            breath = math.sin(self._time * 1.2) * 0.03
            self._target_scale = 1.0 + breath

        elif self._state == AssistantState.LISTENING:
            pulse = math.sin(self._time * 2.5) * 0.04
            self._target_scale = 1.08 + pulse

            if self._time - self._last_ripple_time > 0.6:
                self._ripples.append(Ripple(self.WIDGET_SIZE * 0.48))
                self._last_ripple_time = self._time
                if len(self._ripples) > 5:
                    self._ripples.pop(0)

            for ripple in self._ripples:
                ripple.radius += ripple.speed * 1.2
                ripple.alpha = max(0, 1.0 - ripple.radius / ripple.max_radius)

            self._ripples = [r for r in self._ripples if r.alpha > 0.02]

        elif self._state == AssistantState.PROCESSING:
            for p in self._particles:
                p.angle += p.speed * dt * 2.0
                p.alpha = 0.5 + 0.5 * math.sin(self._time * 3 + p.angle)

            spin = math.sin(self._time * 1.8) * 0.03
            self._target_scale = 0.95 + spin

        elif self._state == AssistantState.SPEAKING:
            if random.random() < 0.3:
                idx = random.randint(0, len(self._wave_targets) - 1)
                self._wave_targets[idx] = random.uniform(0.15, 0.85)

            for i in range(len(self._wave_bars)):
                self._wave_bars[i] += (self._wave_targets[i] - self._wave_bars[i]) * 0.15

            pulse = math.sin(self._time * 3) * 0.04
            self._target_scale = 1.05 + pulse

        self.update()

    def paintEvent(self, event):
        """Render the orb and all effects."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cx = self.width() / 2
        cy = self.height() / 2
        radius = self.BASE_RADIUS * self._current_scale

        self._draw_glow(painter, cx, cy, radius)

        if self._state == AssistantState.LISTENING:
            self._draw_ripples(painter, cx, cy)
        if self._state == AssistantState.PROCESSING:
            self._draw_particles(painter, cx, cy)
        if self._state == AssistantState.SPEAKING:
            self._draw_waveform(painter, cx, cy, radius)

        self._draw_orb(painter, cx, cy, radius)
        self._draw_highlight(painter, cx, cy, radius)

        painter.end()

    def _get_state_colors(self):
        """Get primary/secondary colors for current state with color cycling."""
        t = self._color_phase
        if self._state in (AssistantState.IDLE, AssistantState.LOADING):
            mix = (math.sin(t) + 1) / 2
            r = int(148 + (203 - 148) * mix) # Graphite 400 to Graphite 300
            g = int(163 + (213 - 163) * mix)
            b = int(184 + (225 - 184) * mix)
            return QColor(r, g, b), QColor(248, 250, 252)
        elif self._state == AssistantState.LISTENING:
            mix = (math.sin(t * 1.5) + 1) / 2
            r = int(16 + (52 - 16) * mix)   # Emerald 500 to Emerald 400
            g = int(185 + (211 - 185) * mix)
            b = int(129 + (153 - 129) * mix)
            return QColor(r, g, b), QColor(110, 231, 183)
        elif self._state == AssistantState.PROCESSING:
            mix = (math.sin(t * 2) + 1) / 2
            r = int(245 + (251 - 245) * mix) # Amber 500 to Amber 400
            g = int(158 + (191 - 158) * mix)
            b = int(11 + (36 - 11) * mix)
            return QColor(r, g, b), QColor(252, 211, 77)
        elif self._state == AssistantState.SPEAKING:
            mix = (math.sin(t * 2) + 1) / 2
            r = int(244 + (251 - 244) * mix) # Coral 500 to Coral 400
            g = int(63 + (113 - 63) * mix)
            b = int(94 + (133 - 94) * mix)
            return QColor(r, g, b), QColor(253, 164, 175)
        return QColor(148, 163, 184), QColor(248, 250, 252)

    def _draw_glow(self, painter, cx, cy, radius):
        """Draw the outer glow aura."""
        primary, secondary = self._get_state_colors()

        glow_radius = radius * 2.2
        glow_gradient = QRadialGradient(cx, cy, glow_radius)

        c1 = QColor(primary)
        c1.setAlphaF(self._current_glow * 0.4)
        c2 = QColor(secondary)
        c2.setAlphaF(self._current_glow * 0.15)
        c3 = QColor(primary)
        c3.setAlphaF(0.0)

        glow_gradient.setColorAt(0.0, c1)
        glow_gradient.setColorAt(0.4, c2)
        glow_gradient.setColorAt(1.0, c3)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow_gradient))
        painter.drawEllipse(QPointF(cx, cy), glow_radius, glow_radius)

    def _draw_orb(self, painter, cx, cy, radius):
        """Draw the main orb with gradient fill."""
        primary, secondary = self._get_state_colors()

        orb_gradient = QRadialGradient(cx - radius * 0.2, cy - radius * 0.3, radius * 1.3)
        c_center = QColor(primary)
        c_center.setAlphaF(0.95)
        c_mid = QColor(secondary)
        c_mid.setAlphaF(0.7)
        c_edge = QColor(10, 10, 25)
        c_edge.setAlphaF(0.9)

        orb_gradient.setColorAt(0.0, c_center)
        orb_gradient.setColorAt(0.5, c_mid)
        orb_gradient.setColorAt(1.0, c_edge)

        border_color = QColor(primary)
        border_color.setAlphaF(0.5)
        painter.setPen(QPen(border_color, 1.5))
        painter.setBrush(QBrush(orb_gradient))
        painter.drawEllipse(QPointF(cx, cy), radius, radius)

    def _draw_highlight(self, painter, cx, cy, radius):
        """Draw specular highlight on top of orb."""
        highlight = QRadialGradient(
            cx - radius * 0.15, cy - radius * 0.35, radius * 0.6
        )
        highlight.setColorAt(0.0, QColor(255, 255, 255, 70))
        highlight.setColorAt(0.5, QColor(255, 255, 255, 15))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(highlight))
        painter.drawEllipse(
            QPointF(cx - radius * 0.15, cy - radius * 0.25),
            radius * 0.5, radius * 0.4
        )

    def _draw_ripples(self, painter, cx, cy):
        """Draw expanding ripple rings for listening state."""
        for ripple in self._ripples:
            color = QColor(16, 185, 129) # Emerald 500
            color.setAlphaF(ripple.alpha * 0.5)
            pen = QPen(color, ripple.thickness)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), ripple.radius, ripple.radius)

    def _draw_particles(self, painter, cx, cy):
        """Draw orbital particles for processing state."""
        for p in self._particles:
            px = cx + math.cos(p.angle) * p.radius
            py = cy + math.sin(p.angle) * p.radius

            glow = QRadialGradient(px, py, p.size * 3)
            c1 = QColor(p.color)
            c1.setAlphaF(p.alpha * 0.6)
            c2 = QColor(p.color)
            c2.setAlphaF(0.0)
            glow.setColorAt(0.0, c1)
            glow.setColorAt(1.0, c2)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(glow))
            painter.drawEllipse(QPointF(px, py), p.size * 3, p.size * 3)

            core_color = QColor(p.color)
            core_color.setAlphaF(p.alpha)
            painter.setBrush(QBrush(core_color))
            painter.drawEllipse(QPointF(px, py), p.size, p.size)

            for t in range(1, p.trail_len):
                trail_angle = p.angle - p.speed * 0.016 * t * 2
                tx = cx + math.cos(trail_angle) * p.radius
                ty = cy + math.sin(trail_angle) * p.radius
                trail_alpha = p.alpha * (1 - t / p.trail_len) * 0.3
                tc = QColor(p.color)
                tc.setAlphaF(max(0, trail_alpha))
                painter.setBrush(QBrush(tc))
                trail_size = p.size * (1 - t / p.trail_len * 0.5)
                painter.drawEllipse(QPointF(tx, ty), trail_size, trail_size)

    def _draw_waveform(self, painter, cx, cy, radius):
        """Draw audio-reactive waveform bars around the orb."""
        num_bars = len(self._wave_bars)
        bar_width = max(2.0, self.BASE_RADIUS * 0.05)
        max_bar_height = self.BASE_RADIUS * 0.55

        for i, amplitude in enumerate(self._wave_bars):
            angle = (2 * math.pi * i / num_bars) - math.pi / 2
            inner_r = radius + self.BASE_RADIUS * 0.15
            bar_height = amplitude * max_bar_height
            outer_r = inner_r + bar_height

            x1 = cx + math.cos(angle) * inner_r
            y1 = cy + math.sin(angle) * inner_r
            x2 = cx + math.cos(angle) * outer_r
            y2 = cy + math.sin(angle) * outer_r

            mix = i / num_bars
            r = int(244 * (1 - mix) + 251 * mix) # Coral 500 to Coral 400
            g = int(63 * (1 - mix) + 113 * mix)
            b = int(94 * (1 - mix) + 133 * mix)
            color = QColor(r, g, b)
            color.setAlphaF(0.6 + amplitude * 0.3)

            pen = QPen(color, bar_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
