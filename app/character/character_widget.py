import math

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, QElapsedTimer
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QRadialGradient, QFont
from PySide6.QtWidgets import QWidget

from app.character.states import NovaState, STATE_COLORS


def _alpha(color, a):
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(a))))
    return c


class CharacterWidget(QWidget):
    """ويدجت يرسم الشخصية بالكود ويحرّكها 60 مرة في الثانية."""

    RING_SPEED = {
        NovaState.IDLE: 20,
        NovaState.LISTENING: 40,
        NovaState.THINKING: 180,
        NovaState.EXECUTING: 300,
        NovaState.SPEAKING: 60,
        NovaState.ERROR: 0,
        NovaState.SLEEPING: 5,
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._state = NovaState.IDLE
        self._t = 0.0
        self._state_time = 0.0
        self._angle = 0.0
        self._clock = QElapsedTimer()
        self._clock.start()
        self._last_ms = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_low_performance_mode(self, enabled: bool) -> None:
        """Reduce repaint work while keeping the character responsive."""
        interval = 33 if bool(enabled) else 16
        if self._timer.interval() != interval:
            was_active = self._timer.isActive()
            self._timer.setInterval(interval)
            if was_active and not self._timer.isActive():
                self._timer.start()

    # ---------- واجهة عامة ----------
    def set_state(self, state: NovaState) -> None:
        if state != self._state:
            self._state = state
            self._state_time = 0.0

    def state(self) -> NovaState:
        return self._state

    # ---------- الحركة ----------
    def _tick(self):
        now = self._clock.elapsed()
        dt = min((now - self._last_ms) / 1000.0, 0.1)
        self._last_ms = now
        self._t += dt
        self._state_time += dt
        self._angle = (self._angle + self.RING_SPEED[self._state] * dt) % 360
        self.update()

    # ---------- إيقاف المؤقت عند الإخفاء (لا عمل في الخلفية بلا داعٍ) ----------
    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        self._last_ms = self._clock.elapsed()        # لا قفزة زمنية بعد الغياب
        if not self._timer.isActive():
            self._timer.start()
        super().showEvent(event)

    # ---------- الرسم ----------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        try:
            self._draw(p)
        finally:
            p.end()

    def _draw(self, p: QPainter):
        w, h = self.width(), self.height()
        base = float(min(w, h))
        t = self._t
        state = self._state
        color = QColor(STATE_COLORS[state])
        dim = 0.45 if state == NovaState.SLEEPING else 1.0

        cx, cy = w / 2.0, h / 2.0
        if state != NovaState.ERROR:
            cy += math.sin(t * 1.2) * base * 0.012

        if state == NovaState.IDLE:
            scale = 1 + 0.03 * math.sin(t * 1.6)
        elif state == NovaState.LISTENING:
            scale = 1 + 0.05 * math.sin(t * 6)
        elif state == NovaState.SPEAKING:
            scale = 1 + 0.025 * math.sin(t * 11)
        elif state == NovaState.SLEEPING:
            scale = 1 + 0.015 * math.sin(t * 0.8)
        else:
            scale = 1.0

        if state == NovaState.ERROR:
            amp = max(0.0, 1.0 - self._state_time / 1.2)
            cx += math.sin(t * 55) * base * 0.025 * amp

        R = base * 0.26 * scale

        # --- الهالة ---
        glow = QRadialGradient(QPointF(cx, cy), R * 1.85)
        glow.setColorAt(0.0, _alpha(color, 110 * dim))
        glow.setColorAt(0.55, _alpha(color, 45 * dim))
        glow.setColorAt(1.0, _alpha(color, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), R * 1.85, R * 1.85)

        # --- موجات الاستماع ---
        if state == NovaState.LISTENING:
            p.setBrush(Qt.NoBrush)
            for i in range(3):
                phase = ((t * 0.9) + i / 3.0) % 1.0
                r = R * (1.1 + 0.65 * phase)
                p.setPen(QPen(_alpha(color, 170 * (1 - phase)), max(2.0, base * 0.008)))
                p.drawEllipse(QPointF(cx, cy), r, r)

        # --- الحلقات الدوارة ---
        ring_w = max(2.0, base * 0.010)

        def arc(radius, start, span, alpha):
            pen = QPen(_alpha(color, alpha), ring_w)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
            p.drawArc(rect, int(start * 16), int(span * 16))

        a = self._angle
        if state in (NovaState.THINKING, NovaState.EXECUTING):
            arc(R * 1.18, a, 90, 230)
            arc(R * 1.18, a + 180, 90, 230)
            arc(R * 1.32, -a * 1.3, 60, 170)
            arc(R * 1.32, -a * 1.3 + 180, 60, 170)
        elif state == NovaState.ERROR:
            arc(R * 1.18, 0, 360, 200)
        else:
            arc(R * 1.18, a, 70, 140 * dim)
            arc(R * 1.18, a + 180, 70, 140 * dim)

        # --- الرأس ---
        head = QRadialGradient(QPointF(cx - R * 0.3, cy - R * 0.4), R * 1.5)
        head.setColorAt(0.0, QColor(34, 52, 92))
        head.setColorAt(1.0, QColor(6, 10, 24))
        p.setBrush(QBrush(head))
        p.setPen(QPen(_alpha(color, 230 * dim), max(2.0, base * 0.012)))
        p.drawEllipse(QPointF(cx, cy), R, R)

        p.setPen(Qt.NoPen)
        p.setBrush(_alpha(QColor(255, 255, 255), 38))
        p.drawEllipse(QRectF(cx - R * 0.62, cy - R * 0.85, R * 0.7, R * 0.38))

        # --- العيون ---
        eye_y = cy - R * 0.12
        eye_dx = R * 0.38
        ew, eh = R * 0.20, R * 0.32
        look = 0.0
        blink = 1.0

        if state in (NovaState.IDLE, NovaState.LISTENING, NovaState.SPEAKING):
            if (t % 4.0) > 3.88:
                blink = 0.12
        if state == NovaState.LISTENING:
            eh *= 1.15
        elif state == NovaState.THINKING:
            look = math.sin(t * 2.2) * R * 0.10
            eh *= 0.8
        elif state == NovaState.EXECUTING:
            eh *= 0.55
            ew *= 1.2
        elif state == NovaState.SLEEPING:
            blink = 0.08

        eye_col = _alpha(color, 255 * dim)
        for sx in (-1, 1):
            ex = cx + sx * eye_dx + look
            if state == NovaState.ERROR:
                s = ew * 0.8
                pen = QPen(eye_col, max(2.0, base * 0.016))
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(ex - s, eye_y - s), QPointF(ex + s, eye_y + s))
                p.drawLine(QPointF(ex - s, eye_y + s), QPointF(ex + s, eye_y - s))
            else:
                h_eff = max(eh * blink, base * 0.012)
                p.setPen(Qt.NoPen)
                p.setBrush(_alpha(color, 60 * dim))
                g = base * 0.012
                p.drawRoundedRect(
                    QRectF(ex - ew / 2 - g, eye_y - h_eff / 2 - g, ew + 2 * g, h_eff + 2 * g),
                    ew / 2, ew / 2,
                )
                p.setBrush(eye_col)
                p.drawRoundedRect(
                    QRectF(ex - ew / 2, eye_y - h_eff / 2, ew, h_eff),
                    ew / 2, min(ew / 2, h_eff / 2),
                )

        # --- الفم ---
        mouth_y = cy + R * 0.42
        mouth_pen = QPen(_alpha(color, 255 * dim), max(2.0, base * 0.012))
        mouth_pen.setCapStyle(Qt.RoundCap)

        if state == NovaState.SPEAKING:
            n = 7
            bw = R * 0.07
            gap = R * 0.045
            x0 = cx - (n * bw + (n - 1) * gap) / 2
            p.setPen(Qt.NoPen)
            p.setBrush(eye_col)
            for i in range(n):
                amp = abs(math.sin(t * 9.0 + i * 0.8)) * (
                    0.55 + 0.45 * math.sin(t * 2.7 + i * 1.3) ** 2
                )
                bh = R * 0.05 + R * 0.24 * amp
                p.drawRoundedRect(
                    QRectF(x0 + i * (bw + gap), mouth_y - bh / 2, bw, bh), bw / 2, bw / 2
                )
        elif state == NovaState.THINKING:
            p.setPen(Qt.NoPen)
            for i in range(3):
                al = 80 + 175 * max(0.0, math.sin(t * 5 - i * 0.9))
                p.setBrush(_alpha(color, al))
                p.drawEllipse(QPointF(cx + (i - 1) * R * 0.18, mouth_y), R * 0.05, R * 0.05)
        elif state == NovaState.EXECUTING:
            p.setPen(mouth_pen)
            p.drawLine(QPointF(cx - R * 0.18, mouth_y), QPointF(cx + R * 0.18, mouth_y))
        elif state == NovaState.ERROR:
            p.setPen(mouth_pen)
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(cx - R * 0.2, mouth_y, R * 0.4, R * 0.22), 30 * 16, 120 * 16)
        elif state == NovaState.SLEEPING:
            p.setPen(mouth_pen)
            p.drawLine(QPointF(cx - R * 0.08, mouth_y), QPointF(cx + R * 0.08, mouth_y))
        else:
            p.setPen(mouth_pen)
            p.setBrush(Qt.NoBrush)
            p.drawArc(
                QRectF(cx - R * 0.22, mouth_y - R * 0.12, R * 0.44, R * 0.24),
                200 * 16, 140 * 16,
            )

        # --- حرف Z أثناء النوم ---
        if state == NovaState.SLEEPING:
            font = QFont("Segoe UI")
            for i in range(2):
                ph = ((t * 0.35) + i * 0.5) % 1.0
                font.setPixelSize(max(8, int(base * (0.07 + 0.05 * ph))))
                p.setFont(font)
                p.setPen(_alpha(color, 200 * (1 - ph)))
                p.drawText(QPointF(cx + R * 0.7 + ph * R * 0.3, cy - R * 0.6 - ph * R * 0.7), "Z")
