from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap

from ui import theme


def paint_logo(p: QPainter, rect: QRectF):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0.0, QColor(theme.GRAD_B))
    g.setColorAt(1.0, QColor(theme.GRAD_A))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    r = rect.width() * 0.24
    p.drawRoundedRect(rect, r, r)

    # Crisp Apple Music-style eighth note / beamed note
    s = rect.width() / 24.0
    ox, oy = rect.x(), rect.y()
    pt = lambda x, y: QPointF(ox + x * s, oy + y * s)
    p.setBrush(QColor("#ffffff"))
    note = QPainterPath()
    # Left note head
    note.addEllipse(pt(8.2, 16.4), 2.3 * s, 1.8 * s)
    # Right note head
    note.addEllipse(pt(15.2, 14.8), 2.3 * s, 1.8 * s)
    p.drawPath(note)
    # Stems + beam
    beam = QPainterPath()
    beam.moveTo(pt(9.3, 16.2))
    beam.lineTo(pt(9.3, 7.2))
    beam.lineTo(pt(17.5, 5.4))
    beam.lineTo(pt(17.5, 14.6))
    beam.lineTo(pt(16.0, 14.6))
    beam.lineTo(pt(16.0, 8.2))
    beam.lineTo(pt(10.8, 9.3))
    beam.lineTo(pt(10.8, 16.2))
    beam.closeSubpath()
    p.drawPath(beam)
    p.restore()


def app_icon() -> QIcon:
    ico = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        paint_logo(p, QRectF(0, 0, sz, sz))
        p.end()
        ico.addPixmap(pm)
    return ico
