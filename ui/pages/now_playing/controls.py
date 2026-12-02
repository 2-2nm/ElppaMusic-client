import time

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QTimer, QVariantAnimation, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QAbstractButton

from ui import theme
from ui.icons import draw_icon

_SHAPES = {
    "shuffle": [[(3, 7), (7, 7), (16, 17), (20, 17)], [(3, 17), (7, 17), (9.5, 14)], [(13, 10), (16, 7), (20, 7)],
                [(17.5, 4.5), (20.5, 7), (17.5, 9.5)], [(17.5, 14.5), (20.5, 17), (17.5, 19.5)]],
    "repeat": [[(4, 11), (4, 9), (6, 6.5), (19, 6.5)], [(16.5, 4), (19, 6.5), (16.5, 9)],
               [(20, 13), (20, 15), (18, 17.5), (5, 17.5)], [(7.5, 15), (5, 17.5), (7.5, 20)]],
}


class ModeButton(QAbstractButton):
    """Shuffle / repeat toggle. Active = accent colour with a small dot underneath."""

    def __init__(self, kind: str, size: int = 44, icon_px: int = 20, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._icon_px = icon_px
        self._on = False
        self._one = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def set_state(self, on: bool, one: bool = False):
        self._on, self._one = on, one
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = QColor(theme.ACCENT) if self._on else QColor("#ffffff" if self.underMouse() else theme.MUTED)
        r = QRectF(0, 0, self._icon_px, self._icon_px)
        r.moveCenter(QRectF(self.rect()).center())
        draw_icon(p, self.kind, r, color)
        if self._one:
            p.setPen(color)
            p.setFont(theme.font(max(7, int(self._icon_px * 0.42)), QFont.Weight.Bold))
            p.drawText(r.adjusted(0, 0.5, 0, 0.5), Qt.AlignCenter, "1")
        if self._on:
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(QPointF(self.width() / 2, self.height() - 4), 1.8, 1.8)


class BigPlayButton(QAbstractButton):
    """Clean Apple Music tactile play / pause button with subtle translucent glass disc."""
    SIZE = 68

    def __init__(self, parent=None):
        super().__init__(parent)
        self._playing = False
        self._accent = QColor(theme.ACCENT)
        self._morph = 0.0
        self._anim = QVariantAnimation(self, duration=200)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._set_morph)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def _set_morph(self, v):
        self._morph = float(v)
        self.update()

    def set_playing(self, v: bool):
        self._playing = v
        self._anim.stop()
        self._anim.setStartValue(self._morph)
        self._anim.setEndValue(1.0 if v else 0.0)
        self._anim.start()

    def set_accent(self, c: QColor):
        self._accent = QColor(c)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        r = 29 if self.isDown() else (32 if self.underMouse() else 30)
        p.setPen(QColor(255, 255, 255, 26))
        p.setBrush(QColor(255, 255, 255, 42 if self.underMouse() else 28))
        p.drawEllipse(c, r, r)
        for name, opacity, scale in (("play", 1.0 - self._morph, 1.0 - 0.25 * self._morph),
                                     ("pause", self._morph, 0.75 + 0.25 * self._morph)):
            if opacity <= 0.01:
                continue
            icon = QRectF(0, 0, 26 * scale, 26 * scale)
            icon.moveCenter(c)
            p.setOpacity(opacity)
            draw_icon(p, name, icon, "#ffffff")
        p.setOpacity(1.0)