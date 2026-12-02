import math
import time

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from ui import theme

# Where the cover-colour glow sits on each page. Every page has its own pattern, and paint_backdrop blends them
# with weights, so changing page glides from one pattern to the next.
LIBRARY, PLAYER, PLAYLISTS, COLLECTION, FOLDERS, SETTINGS, ABOUT, YTMUSIC = 0, 1, 2, 3, 4, 5, 6, 7
PATTERNS = (
    ((0.45, 0.22, 0.52, 0.34, 48), (0.88, 0.14, 0.28, 32)),   # Home: subtle ambient tint
    ((0.32, 0.42, None, None, 155), (0.82, 0.85, 0.46, 110)), # Now Playing: rich Apple Music mesh
    ((0.15, 0.85, 0.55, 0.38, 45), (0.92, 0.10, 0.26, 28)),
    ((0.18, 0.14, 0.50, 0.34, 48), (0.95, 0.35, 0.28, 28)),
    ((0.30, 0.22, 0.55, 0.36, 45), (0.90, 0.88, 0.30, 28)),
    ((0.72, 0.16, 0.50, 0.34, 42), (0.08, 0.92, 0.28, 25)),
    ((0.50, 0.12, 0.50, 0.34, 42), (0.90, 0.90, 0.28, 25)),
    ((0.30, 0.20, 0.52, 0.34, 46), (0.88, 0.82, 0.30, 28)),
)


def _mix(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _glow(p, cx, cy, rx, ry, color: QColor, alpha: float, w: int, h: int):
    """Elliptical radial glow: strongest in the centre, fully transparent at the edge."""
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    p.save()
    p.translate(cx, cy)
    p.scale(1.0, ry / rx)
    g = QRadialGradient(0, 0, rx)
    g.setColorAt(0, c)
    c.setAlpha(0)
    g.setColorAt(1, c)
    p.fillRect(QRectF(-cx, -cy * rx / ry, w, h * rx / ry), g)
    p.restore()


MESH_SCALE = 6        # the mesh is painted at 1/6 size and stretched: cheap, and the stretching adds to the blur
MESH_DRIFT = 0.035    # how far (share of the window) each colour blob wanders
MESH_SPEED = 0.16     # drift speed (higher = faster)
MESH_DARKEN = 20      # 0-255 black laid over the mesh so the white text stays readable
MESH_BLOB = 0.7       # size of each colour blob (bigger = softer, more mixed)


def _paint_mesh(p, w: int, h: int, colors: list, t: float, opacity: float):
    """Apple Music style Now Playing background: the cover's own colours (a grid of them) as soft blobs that stay
    where they are on the cover, painted small and stretched up so everything is blurred."""
    if not colors or opacity <= 0:
        return
    n = len(colors)
    cols = int(round(math.sqrt(n))) or 1
    rows = max(1, math.ceil(n / cols))
    sw, sh = max(8, w // MESH_SCALE), max(8, h // MESH_SCALE)
    img = QImage(sw, sh, QImage.Format_ARGB32_Premultiplied)
    dark = min(colors, key=lambda c: c.valueF())
    img.fill(QColor.fromHsvF(max(0.0, dark.hsvHueF()), min(1.0, dark.hsvSaturationF()), 0.10))
    q = QPainter(img)
    q.setRenderHint(QPainter.Antialiasing)
    rx = sw * MESH_BLOB / max(1, cols - 1) * 2.2        # each blob reaches about its neighbours
    for k, col in enumerate(colors):
        r, c = divmod(k, cols)
        x = (c + 0.5) / cols + MESH_DRIFT * math.sin(t * MESH_SPEED + k * 1.9)
        y = (r + 0.5) / rows + MESH_DRIFT * math.cos(t * MESH_SPEED * 0.83 + k * 2.4)
        q.save()
        q.translate(x * sw, y * sh)
        q.scale(1.0, sh / sw)
        g = QRadialGradient(0, 0, rx)
        c0 = QColor(col)
        c0.setAlpha(255)
        g.setColorAt(0.0, c0)
        c1 = QColor(col)
        c1.setAlpha(150)
        g.setColorAt(0.45, c1)
        c2 = QColor(col)
        c2.setAlpha(0)
        g.setColorAt(1.0, c2)
        q.fillRect(QRectF(-rx, -rx * 2, rx * 2, rx * 4), g)
        q.restore()
    q.fillRect(0, 0, sw, sh, QColor(0, 0, 0, MESH_DARKEN))
    q.end()
    p.save()
    p.setOpacity(max(0.0, min(1.0, opacity)))
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawImage(QRectF(0, 0, w, h), img)
    p.restore()


def _weights(mode) -> list:
    if isinstance(mode, (int, float)):
        m = min(1.0, max(0.0, float(mode)))
        return [1.0 - m, m, 0.0, 0.0]
    return list(mode)


def _blend(weights, w: int, h: int):
    total = sum(weights) or 1.0
    big = max(w, h) * 0.58
    a = [0.0] * 5
    b = [0.0] * 4
    for k, pat in zip(weights, PATTERNS):
        if k <= 0:
            continue
        k /= total
        (x, y, rx, ry, al), (x2, y2, r2, al2) = pat
        main = (x * w, y * h, big if rx is None else rx * w, big if ry is None else ry * h, al)
        sec = (x2 * w, y2 * h, r2 * max(w, h), al2)
        a = [u + k * v for u, v in zip(a, main)]
        b = [u + k * v for u, v in zip(b, sec)]
    return a, b


def paint_backdrop(p, w: int, h: int, tint=None, mode=1.0, strength: float = 1.0):
    """Apple Music neutral charcoal canvas, with cover-art ambient mesh when active."""
    p.fillRect(0, 0, w, h, QColor(theme.BG))
    if tint is None or strength <= 0:
        return
    (cx, cy, rx, ry, al), (cx2, cy2, r2, al2) = _blend(_weights(mode), w, h)
    _glow(p, cx, cy, rx, ry, QColor(tint), al * strength, w, h)
    c2 = QColor.fromHsv((tint.hue() + 36) % 360, min(255, int(tint.saturation() * 1.1)), tint.value())
    _glow(p, cx2, cy2, r2, r2, c2, al2 * strength, w, h)


class Backdrop(QWidget):
    """Central widget: paints the window background behind the split-view layout."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tint = None
        self._tint_from = self._tint_goal = None
        self._strength = 0.0
        self._strength_goal = 0.0
        n = len(PATTERNS)
        self._weights = [1.0] + [0.0] * (n - 1)
        self._w_from = list(self._weights)
        self._w_goal = list(self._weights)
        self._weights_anim = self._make_anim(self._set_weights)
        self._strength_anim = self._make_anim(self._set_strength)
        self._mesh = None                   # [QColor]: the cover's colours (grid), None = no cover
        self._mesh_from = self._mesh_goal = None
        self._mesh_cache = None
        self._mesh_cache_key = None
        self._mesh_anim = self._make_anim(self._set_mesh_mix)
        self._mesh_anim.setDuration(900)
        self._pattern = 0
        self._t0 = time.monotonic()
        self._tint_anim = self._make_anim(self._set_tint_mix)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def _make_anim(self, setter):
        a = QVariantAnimation(self, duration=550)
        a.setEasingCurve(QEasingCurve.Type.InOutCubic)
        a.valueChanged.connect(setter)
        return a

    def _set_weights(self, t):
        t = float(t)
        self._weights = [a + (b - a) * t for a, b in zip(self._w_from, self._w_goal)]
        self.update()

    def _set_strength(self, v):
        self._strength = float(v)
        self.update()

    def _set_tint_mix(self, t):
        a, b, t = self._tint_from, self._tint_goal, float(t)
        dh = ((b.hsvHueF() - a.hsvHueF() + 0.5) % 1.0) - 0.5
        hue = (a.hsvHueF() + dh * t) % 1.0 if a.hsvHue() >= 0 and b.hsvHue() >= 0 else b.hsvHueF()
        self._tint = QColor.fromHsvF(hue, _mixf(a.hsvSaturationF(), b.hsvSaturationF(), t),
                                     _mixf(a.valueF(), b.valueF(), t))
        self.update()

    def _set_mesh_mix(self, t):
        t = float(t)
        self._mesh = [QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                             int(a.blue() + (b.blue() - a.blue()) * t))
                      for a, b in zip(self._mesh_from, self._mesh_goal)]
        self._mesh_cache = None
        self.update()

    def set_mesh(self, colors):
        """The cover's colours (a square grid of QColor, row by row from the top left) for the Now Playing background, or None."""
        if not colors:
            self._mesh_anim.stop()
            self._mesh = None
            self._mesh_cache = None
            self._mesh_cache_key = None
        elif self._mesh is None or len(self._mesh) != len(colors):
            self._mesh_anim.stop()
            self._mesh = [QColor(c) for c in colors]
            self._mesh_cache = None
        else:
            self._mesh_from, self._mesh_goal = [QColor(c) for c in self._mesh], [QColor(c) for c in colors]
            self._glide(self._mesh_anim, 0.0, 1.0)
        self.update()

    def _get_mesh_pixmap(self, w: int, h: int) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (w, h, dpr, tuple(c.rgba() for c in self._mesh))
        if self._mesh_cache is not None and self._mesh_cache_key == key:
            return self._mesh_cache
        pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        _paint_mesh(p, w, h, self._mesh, 0.0, 1.0)
        p.end()
        self._mesh_cache = pm
        self._mesh_cache_key = key
        return pm

    @staticmethod
    def _glide(anim, current: float, goal: float):
        anim.stop()
        anim.setStartValue(float(current))
        anim.setEndValue(float(goal))
        anim.start()

    def set_tint(self, color, glide: bool = False):
        if color is not None:
            c = QColor(color)
            running = self._tint_anim.state() == QVariantAnimation.State.Running
            if running and c == self._tint_goal:
                pass
            elif glide and self._tint is not None and self._strength_goal == 1.0 and c != self._tint:
                self._tint_from, self._tint_goal = QColor(self._tint), c
                self._glide(self._tint_anim, 0.0, 1.0)
            else:
                self._tint_anim.stop()
                self._tint = self._tint_goal = c
            if self._strength_goal != 1.0:
                self._strength_goal = 1.0
                self._glide(self._strength_anim, self._strength, 1.0)
        elif self._strength_goal != 0.0:
            self._strength_goal = 0.0
            self._glide(self._strength_anim, self._strength, 0.0)
        self.update()

    def set_pattern(self, index: int):
        self._pattern = index
        goal = [1.0 if i == index else 0.0 for i in range(len(PATTERNS))]
        if goal != self._w_goal:
            self._w_from = list(self._weights)
            self._w_goal = goal
            self._glide(self._weights_anim, 0.0, 1.0)

    def paint_into(self, painter):
        w, h = self.width(), self.height()
        if not self._mesh:
            paint_backdrop(painter, w, h, self._tint, self._weights, self._strength)
            return
        # the cover-colour mesh replaces the Now Playing glow; the other patterns are painted as before
        total = sum(self._weights) or 1.0
        rest = list(self._weights)
        rest[PLAYER] = 0.0
        paint_backdrop(painter, w, h, self._tint, rest if sum(rest) > 0 else [1.0] + [0.0] * (len(rest) - 1),
                       self._strength * (sum(rest) / total))
        opacity = max(0.0, min(1.0, (self._weights[PLAYER] / total) * self._strength))
        if opacity > 0 and w > 0 and h > 0:
            pm = self._get_mesh_pixmap(w, h)
            painter.save()
            painter.setOpacity(opacity)
            painter.drawPixmap(0, 0, pm)
            painter.restore()

    def paintEvent(self, e):
        p = QPainter(self)
        self.paint_into(p)


def _mixf(a: float, b: float, t: float) -> float:
    return a + (b - a) * t