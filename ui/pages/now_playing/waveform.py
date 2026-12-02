import random
import time
from math import sin

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from ui import theme

N = 240  # resolution of the stored profile; it is resampled to the bars that fit


def _profile(seed: int) -> list[float]:
    """A stable, stylised waveform per track (same track -> same shape). It is not decoded from the audio."""
    rng = random.Random(seed)
    raw, cur = [], 0.5
    for _ in range(N):
        cur = min(1.0, max(0.12, cur + (rng.random() - 0.5) * 0.5))
        raw.append(cur)
    out = []
    for i in range(N):
        smooth = (raw[max(0, i - 1)] + 2 * raw[i] + raw[min(N - 1, i + 1)]) / 4
        edge = 0.35 + 0.65 * min(1.0, min(i, N - 1 - i) / 14)  # softer at the start and end
        out.append(max(0.1, smooth * edge))
    return out


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


TOP = 24      # fancy mode: room above the bars for the time bubble
ALIVE = 7     # fancy mode: this many bars on each side of the playhead dance while the music plays


class WaveformSeek(QWidget):
    """Seek bar drawn as a waveform. `fancy` (the Player page): the bars around the playhead dance while the music
    plays, the playhead glows and a bubble shows the time under the mouse."""
    seekRequested = Signal(float)

    def __init__(self, height: int = 56, fancy: bool = False, parent=None):
        super().__init__(parent)
        self._fancy = fancy
        self._duration = 0
        self._playing = False
        self._timer = QTimer(self, interval=40)
        self._timer.timeout.connect(self.update)
        self._v = 0.0
        self._hover = -1.0
        self._drag = False
        self._peaks = _profile(0)
        self.setFixedHeight(height)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)

    def set_track(self, track):
        self._peaks = _profile(track.id if track else 0)
        self.update()

    def set_duration(self, ms: int):
        self._duration = max(0, int(ms))

    def set_playing(self, playing: bool):
        self._playing = playing
        self._sync_timer()

    def _sync_timer(self):
        if self._fancy and self._playing and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
            self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_timer()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._sync_timer()

    def set_value(self, v: float):
        if self._drag:
            return
        self._v = min(1.0, max(0.0, v))
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        bar = 4.0
        n = max(8, int(w // 9))
        top = TOP if self._fancy else 0
        area = h - top
        cy = top + area / 2
        now = time.monotonic()
        dance = self._fancy and self._playing
        base, hover = QColor(255, 255, 255, 54), QColor(255, 255, 255, 96)
        c1, c2 = QColor(theme.ACCENT), QColor(theme.ACCENT_B)  # the accent colour chosen in Settings
        for i in range(n):
            frac = i / (n - 1)
            x = bar / 2 + frac * (w - bar)
            bh = max(4.0, self._peaks[int(frac * (N - 1))] * (area - 4))
            near = max(0.0, 1.0 - abs(frac - self._v) * (n - 1) / ALIVE) if self._fancy else 0.0
            if dance and near > 0:     # the bars around the playhead bounce
                bh = min(area - 2.0, bh * (1.0 + 0.45 * near * (0.5 + 0.5 * sin(now * 9 + i * 0.9))))
            if frac <= self._v:
                color = _mix(c1, c2, frac)
                if near > 0.5:         # and shine a little
                    color = _mix(color, QColor("#ffffff"), 0.45 * (near - 0.5) * 2)
            elif 0 <= self._hover and frac <= self._hover:
                color = hover
            else:
                color = base
            p.setPen(QPen(color, bar, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, cy - bh / 2), QPointF(x, cy + bh / 2))
        if self._v > 0:
            x = self._v * w
            if self._fancy:            # glowing playhead
                pulse = 0.5 + 0.5 * sin(now * 3) if self._playing else 0.5
                glow = QRadialGradient(QPointF(x, cy), 30)
                c = QColor(theme.ACCENT)
                c.setAlpha(int(90 + 60 * pulse))
                glow.setColorAt(0, c)
                c.setAlpha(0)
                glow.setColorAt(1, c)
                p.setPen(Qt.NoPen)
                p.setBrush(glow)
                p.drawEllipse(QPointF(x, cy), 30, 30)
            p.setPen(QPen(QColor("#ffffff"), 2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, top + 2), QPointF(x, h - 2))
        if self._fancy and self._hover >= 0 and self._duration > 0:
            self._paint_bubble(p, w, top)

    def _paint_bubble(self, p: QPainter, w: int, top: int):
        """A guide line and the time of the spot under the mouse."""
        x = self._hover * w
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.drawLine(QPointF(x, top), QPointF(x, self.height()))
        text = theme.fmt_time(self._hover * self._duration)
        p.setFont(theme.font(12, QFont.Weight.DemiBold))
        bw = p.fontMetrics().horizontalAdvance(text) + 18
        r = QRectF(min(max(x - bw / 2, 0), w - bw), 0, bw, 20)
        p.setPen(QPen(QColor(255, 255, 255, 56), 1))
        p.setBrush(QColor(18, 18, 30, 235))
        p.drawRoundedRect(r, 10, 10)
        p.setPen(QColor(theme.TEXT))
        p.drawText(r, Qt.AlignCenter, text)

    def _emit(self, x: float):
        self._v = min(1.0, max(0.0, x / max(1, self.width())))
        self.update()
        self.seekRequested.emit(self._v)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = True
            self._emit(e.position().x())

    def mouseMoveEvent(self, e):
        self._hover = min(1.0, max(0.0, e.position().x() / max(1, self.width())))
        if self._drag:
            self._emit(e.position().x())
        else:
            self.update()

    def mouseReleaseEvent(self, e):
        self._drag = False

    def leaveEvent(self, e):
        self._hover = -1.0
        self.update()