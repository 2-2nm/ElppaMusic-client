"""Icons. The ones Apple Music shows (transport, heart, lyrics, queue, sidebar ...) are SVG drawings below, rendered
through QtSvg and tinted with any colour; the few that have no SVG yet fall back to the old painter code."""
from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer


def _legacy_draw_icon(p: QPainter, name: str, r: QRectF, color: str, filled_color: str | None = None):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(color)
    pen = QPen(c, 1.8)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    s = min(r.width(), r.height())
    u = s / 24
    cx, cy = r.center().x(), r.center().y()

    def pt(a, b):
        return QPointF(cx + (a - 12) * u, cy + (b - 12) * u)

    def box(a, b, w, h):
        return QRectF(cx + (a - 12) * u, cy + (b - 12) * u, w * u, h * u)

    if name == "home":
        path = QPainterPath()
        path.moveTo(pt(3.5, 10.5))
        path.lineTo(pt(12, 3.5))
        path.lineTo(pt(20.5, 10.5))
        path.lineTo(pt(19, 10.5))
        path.lineTo(pt(19, 19.5))
        path.quadTo(pt(19, 20.5), pt(18, 20.5))
        path.lineTo(pt(14.5, 20.5))
        path.lineTo(pt(14.5, 14.5))
        path.lineTo(pt(9.5, 14.5))
        path.lineTo(pt(9.5, 20.5))
        path.lineTo(pt(6, 20.5))
        path.quadTo(pt(5, 20.5), pt(5, 19.5))
        path.lineTo(pt(5, 10.5))
        path.closeSubpath()
        p.drawPath(path)
    elif name == "lyrics":  # Apple Music quote-bubble lyrics icon
        path = QPainterPath()
        path.moveTo(pt(5.5, 4.5))
        path.lineTo(pt(18.5, 4.5))
        path.quadTo(pt(20.5, 4.5), pt(20.5, 6.5))
        path.lineTo(pt(20.5, 15.5))
        path.quadTo(pt(20.5, 17.5), pt(18.5, 17.5))
        path.lineTo(pt(11, 17.5))
        path.lineTo(pt(7, 20.5))
        path.lineTo(pt(7.8, 17.5))
        path.lineTo(pt(5.5, 17.5))
        path.quadTo(pt(3.5, 17.5), pt(3.5, 15.5))
        path.lineTo(pt(3.5, 6.5))
        path.quadTo(pt(3.5, 4.5), pt(5.5, 4.5))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(pt(7.5, 9.2), pt(16.5, 9.2))
        p.drawLine(pt(7.5, 12.8), pt(13.5, 12.8))
    elif name == "star":  # Apple Music New / Browse star
        import math
        path = QPainterPath()
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rad = 9.0 if i % 2 == 0 else 3.8
            q = pt(12 + rad * math.cos(ang), 12 + rad * math.sin(ang))
            path.moveTo(q) if i == 0 else path.lineTo(q)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "radio":  # Apple Music Radio broadcast waves
        p.setBrush(c)
        p.drawEllipse(pt(12, 12), 2.0 * u, 2.0 * u)
        p.setBrush(Qt.NoBrush)
        for rad in (5.2, 8.6):
            p.drawArc(box(12 - rad, 12 - rad, rad * 2, rad * 2), -45 * 16, 90 * 16)
            p.drawArc(box(12 - rad, 12 - rad, rad * 2, rad * 2), 135 * 16, 90 * 16)
    elif name == "back":
        path = QPainterPath()
        path.moveTo(pt(15, 5))
        path.lineTo(pt(8, 12))
        path.lineTo(pt(15, 19))
        p.drawPath(path)
    elif name == "grid":
        for a, b in ((3.5, 3.5), (13.5, 3.5), (3.5, 13.5), (13.5, 13.5)):
            p.drawRoundedRect(box(a, b, 7, 7), 2 * u, 2 * u)
    elif name == "wave":
        for a, t, b in ((4, 10, 14), (8, 6, 18), (12, 3, 21), (16, 8, 16), (20, 10, 14)):
            p.drawLine(pt(a, t), pt(a, b))
    elif name == "queue":
        for y, x2 in ((6, 20), (12, 14), (18, 10)):
            p.drawLine(pt(4, y), pt(x2, y))
        p.drawLine(pt(17, 15), pt(21, 15))
        p.drawLine(pt(19, 13), pt(19, 17))
    elif name == "playlist":
        for y, x2 in ((6, 20), (12, 12), (18, 10)):
            p.drawLine(pt(4, y), pt(x2, y))
        p.drawLine(pt(16, 12), pt(16, 17.5))
        p.drawLine(pt(16, 17.5), pt(20.5, 17.5))
        p.drawLine(pt(18.3, 15.3), pt(20.5, 17.5))
        p.drawLine(pt(18.3, 19.7), pt(20.5, 17.5))
    elif name == "plus":
        p.drawLine(pt(12, 4), pt(12, 20))
        p.drawLine(pt(4, 12), pt(20, 12))
    elif name == "plus_circle":
        p.drawEllipse(pt(12, 12), 9 * u, 9 * u)
        p.drawLine(pt(12, 8), pt(12, 16))
        p.drawLine(pt(8, 12), pt(16, 12))
    elif name == "clock":
        p.drawEllipse(pt(12, 12), 9 * u, 9 * u)
        p.drawLine(pt(12, 7), pt(12, 12))
        p.drawLine(pt(12, 12), pt(15.5, 14))
    elif name == "trend":
        p.drawLine(pt(3, 17), pt(9, 11))
        p.drawLine(pt(9, 11), pt(13, 15))
        p.drawLine(pt(13, 15), pt(21, 7))
        p.drawLine(pt(15, 7), pt(21, 7))
        p.drawLine(pt(21, 7), pt(21, 13))
    elif name == "heart":
        path = QPainterPath()
        path.moveTo(pt(12, 20))
        path.cubicTo(pt(6, 16), pt(3, 12.5), pt(3, 8.5))
        path.cubicTo(pt(3, 5.5), pt(5.3, 3.5), pt(7.5, 3.5))
        path.cubicTo(pt(9.5, 3.5), pt(11.2, 4.6), pt(12, 6.3))
        path.cubicTo(pt(12.8, 4.6), pt(14.5, 3.5), pt(16.5, 3.5))
        path.cubicTo(pt(18.7, 3.5), pt(21, 5.5), pt(21, 8.5))
        path.cubicTo(pt(21, 12.5), pt(18, 16), pt(12, 20))
        if filled_color:
            p.setBrush(QColor(filled_color))
        p.drawPath(path)
    elif name == "sort":
        for y, x2 in ((6, 20), (12, 14), (18, 9)):
            p.drawLine(pt(4, y), pt(x2, y))
    elif name == "edit":
        path = QPainterPath()
        path.moveTo(pt(4, 20))
        path.lineTo(pt(5.5, 15))
        path.lineTo(pt(16.5, 4))
        path.lineTo(pt(20, 7.5))
        path.lineTo(pt(9, 18.5))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(pt(14.5, 6), pt(18, 9.5))
    elif name == "shuffle":
        path = QPainterPath()
        path.moveTo(pt(3, 18))
        path.lineTo(pt(5.5, 18))
        path.cubicTo(pt(7, 18), pt(8.2, 17.4), pt(9, 16.2))
        path.lineTo(pt(14, 8.8))
        path.cubicTo(pt(14.8, 7.6), pt(16, 7), pt(17.5, 7))
        path.lineTo(pt(21, 7))
        path.moveTo(pt(18, 4))
        path.lineTo(pt(21, 7))
        path.lineTo(pt(18, 10))
        path.moveTo(pt(3, 7))
        path.lineTo(pt(5.5, 7))
        path.cubicTo(pt(7, 7), pt(8.2, 7.6), pt(9, 8.8))
        path.moveTo(pt(21, 18))
        path.lineTo(pt(17.5, 18))
        path.cubicTo(pt(16, 18), pt(14.8, 17.4), pt(14, 16.2))
        path.moveTo(pt(18, 15))
        path.lineTo(pt(21, 18))
        path.lineTo(pt(18, 21))
        p.drawPath(path)
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(pt(3, 7))
        path.lineTo(pt(9, 7))
        path.lineTo(pt(11.5, 9.5))
        path.lineTo(pt(21, 9.5))
        path.lineTo(pt(21, 19))
        path.lineTo(pt(3, 19))
        path.closeSubpath()
        p.drawPath(path)
    elif name == "folder_music":
        path = QPainterPath()
        path.moveTo(pt(3, 7))
        path.quadTo(pt(3, 5), pt(5, 5))
        path.lineTo(pt(9.3, 5))
        path.lineTo(pt(11, 7.5))
        path.lineTo(pt(19, 7.5))
        path.quadTo(pt(21, 7.5), pt(21, 9.5))
        path.lineTo(pt(21, 17))
        path.quadTo(pt(21, 19), pt(19, 19))
        path.lineTo(pt(5, 19))
        path.quadTo(pt(3, 19), pt(3, 17))
        path.closeSubpath()
        p.drawPath(path)
        note = QPainterPath()
        note.moveTo(pt(12.4, 15.4))
        note.lineTo(pt(12.4, 10.9))
        note.lineTo(pt(15, 12.1))
        p.drawPath(note)
        p.setBrush(c)
        p.drawEllipse(pt(10.9, 15.6), 1.5 * u, 1.5 * u)
        p.setBrush(Qt.NoBrush)
    elif name in ("volume", "volume_low", "volume_mute"):
        body = QPainterPath()
        body.moveTo(pt(4, 9.5))
        body.lineTo(pt(8, 9.5))
        body.lineTo(pt(13, 5.5))
        body.lineTo(pt(13, 18.5))
        body.lineTo(pt(8, 14.5))
        body.lineTo(pt(4, 14.5))
        body.closeSubpath()
        p.drawPath(body)
        if name == "volume_mute":
            p.drawLine(pt(16.5, 9.5), pt(21, 14.5))
            p.drawLine(pt(21, 9.5), pt(16.5, 14.5))
        else:
            p.drawArc(box(8.5, 7.5, 9, 9), -45 * 16, 90 * 16)
            if name == "volume":
                p.drawArc(box(5, 4, 16, 16), -45 * 16, 90 * 16)
    elif name == "search":
        p.drawEllipse(pt(10.5, 10.5), 6.2 * u, 6.2 * u)
        p.drawLine(pt(15.2, 15.2), pt(20, 20))
    elif name == "gear":
        import math
        path = QPainterPath()
        pts = []
        for i in range(8):
            base = i * math.pi / 4
            for da, r in ((-0.30, 7.2), (-0.17, 9.7), (0.17, 9.7), (0.30, 7.2)):
                pts.append(pt(12 + r * math.cos(base + da), 12 + r * math.sin(base + da)))
        path.moveTo(pts[0])
        for q in pts[1:]:
            path.lineTo(q)
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(pt(12, 12), 3 * u, 3 * u)
    elif name == "book":
        path = QPainterPath()
        path.moveTo(pt(12, 7))
        path.cubicTo(pt(10, 5.4), pt(6.5, 4.9), pt(3.5, 5.5))
        path.lineTo(pt(3.5, 18.5))
        path.cubicTo(pt(6.5, 17.9), pt(10, 18.4), pt(12, 20))
        path.cubicTo(pt(14, 18.4), pt(17.5, 17.9), pt(20.5, 18.5))
        path.lineTo(pt(20.5, 5.5))
        path.cubicTo(pt(17.5, 4.9), pt(14, 5.4), pt(12, 7))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(pt(12, 7), pt(12, 20))
    elif name == "folder_open":
        back = QPainterPath()
        back.moveTo(pt(3.5, 16.5))
        back.lineTo(pt(3.5, 6.5))
        back.quadTo(pt(3.5, 5), pt(5, 5))
        back.lineTo(pt(9, 5))
        back.quadTo(pt(9.8, 5), pt(10.3, 5.6))
        back.lineTo(pt(11.3, 6.9))
        back.quadTo(pt(11.7, 7.4), pt(12.4, 7.4))
        back.lineTo(pt(17.8, 7.4))
        back.quadTo(pt(19.3, 7.4), pt(19.3, 8.9))
        back.lineTo(pt(19.3, 10.5))
        p.drawPath(back)
        front = QPainterPath()
        front.moveTo(pt(3.2, 18.5))
        front.quadTo(pt(2.6, 18.5), pt(2.8, 17.8))
        front.lineTo(pt(4.9, 11.4))
        front.quadTo(pt(5.3, 10.4), pt(6.4, 10.4))
        front.lineTo(pt(19.8, 10.4))
        front.quadTo(pt(21.3, 10.4), pt(20.9, 11.7))
        front.lineTo(pt(19.2, 17.5))
        front.quadTo(pt(18.9, 18.5), pt(17.8, 18.5))
        front.closeSubpath()
        p.drawPath(front)
    elif name == "doc":
        path = QPainterPath()
        path.moveTo(pt(6, 3.5))
        path.lineTo(pt(14, 3.5))
        path.lineTo(pt(19, 8.5))
        path.lineTo(pt(19, 20.5))
        path.lineTo(pt(6, 20.5))
        path.closeSubpath()
        p.drawPath(path)
        fold = QPainterPath()
        fold.moveTo(pt(14, 3.5))
        fold.lineTo(pt(14, 8.5))
        fold.lineTo(pt(19, 8.5))
        p.drawPath(fold)
        p.drawLine(pt(9.3, 13), pt(15.7, 13))
        p.drawLine(pt(9.3, 16.5), pt(15.7, 16.5))
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(pt(12, 3))
        path.lineTo(pt(19.5, 6))
        path.lineTo(pt(19.5, 11.5))
        path.cubicTo(pt(19.5, 16), pt(16.5, 19.3), pt(12, 21))
        path.cubicTo(pt(7.5, 19.3), pt(4.5, 16), pt(4.5, 11.5))
        path.lineTo(pt(4.5, 6))
        path.closeSubpath()
        p.drawPath(path)
        tick = QPainterPath()
        tick.moveTo(pt(8.6, 12))
        tick.lineTo(pt(11, 14.4))
        tick.lineTo(pt(15.4, 9.6))
        p.drawPath(tick)
    elif name == "download":
        p.drawLine(pt(12, 4), pt(12, 15.5))
        p.drawLine(pt(7.5, 11.5), pt(12, 16))
        p.drawLine(pt(16.5, 11.5), pt(12, 16))
        tray = QPainterPath()
        tray.moveTo(pt(4.5, 16))
        tray.lineTo(pt(4.5, 19))
        tray.quadTo(pt(4.5, 20), pt(5.5, 20))
        tray.lineTo(pt(18.5, 20))
        tray.quadTo(pt(19.5, 20), pt(19.5, 19))
        tray.lineTo(pt(19.5, 16))
        p.drawPath(tray)
    elif name == "sun":
        p.drawEllipse(pt(12, 12), 4 * u, 4 * u)
        import math
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(pt(12 + 7 * math.cos(a), 12 + 7 * math.sin(a)), pt(12 + 9.5 * math.cos(a), 12 + 9.5 * math.sin(a)))
    else:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(filled_color or color))
        if name == "play":
            path = QPainterPath()
            path.moveTo(pt(7.5, 5))
            path.lineTo(pt(19, 12))
            path.lineTo(pt(7.5, 19))
            path.closeSubpath()
            p.drawPath(path)
        elif name == "pause":
            p.drawRoundedRect(box(6.5, 5, 3.6, 14), 1.2 * u, 1.2 * u)
            p.drawRoundedRect(box(13.9, 5, 3.6, 14), 1.2 * u, 1.2 * u)
        elif name in ("prev", "next"):
            path = QPainterPath()
            if name == "prev":
                p.drawRoundedRect(box(4.5, 5.5, 2.4, 13), 1 * u, 1 * u)
                path.moveTo(pt(19, 5.5)); path.lineTo(pt(9.2, 12)); path.lineTo(pt(19, 18.5))
            else:
                p.drawRoundedRect(box(17.1, 5.5, 2.4, 13), 1 * u, 1 * u)
                path.moveTo(pt(5, 5.5)); path.lineTo(pt(14.8, 12)); path.lineTo(pt(5, 18.5))
            path.closeSubpath()
            p.drawPath(path)
    p.restore()


# ---------------------------------------------------------------------------------------------------------------
# SVG icons (24 x 24 grid). Stroke icons use the default line style; solid parts say fill="#000" stroke="none".
# The colour is only a mask here: draw_icon tints it with the colour that is asked for.
# ---------------------------------------------------------------------------------------------------------------
_F = 'fill="#000" stroke="none"'
_TRI_L = ('<path ' + _F + ' d="M11.3 6.3v11.4c0 .7-.8 1.1-1.4.7L2.4 12.7c-.5-.3-.5-1 0-1.4l7.5-5.7c.6-.4 1.4 0 1.4.7z"/>')

_SVG_BODIES = {
    # --- transport (solid, rounded) ---
    "play": f'<path {_F} transform="translate(-.8 .6)" d="M7.4 5.2c0-1 1.1-1.6 2-1.1l9.9 6.2c.8.5.8 1.7 0 2.2l-9.9 6.2c-.9.5-2-.1-2-1.1z"/>',
    "pause": f'<rect {_F} x="6.2" y="4.8" width="4" height="14.4" rx="1.4"/><rect {_F} x="13.8" y="4.8" width="4" height="14.4" rx="1.4"/>',
    "prev": _TRI_L + f'<g transform="translate(10 0)">{_TRI_L}</g>',
    "next": f'<g transform="translate(24 0) scale(-1 1)">{_TRI_L}<g transform="translate(10 0)">{_TRI_L}</g></g>',
    # --- modes ---
    "shuffle": ('<path d="M3 7h3.1c1.5 0 2.9.7 3.8 1.9l4.2 6.2c.9 1.2 2.3 1.9 3.8 1.9H21"/>'
                '<path d="M3 17h3.1c1.5 0 2.9-.7 3.8-1.9"/><path d="M14.1 8.9C15 7.7 16.4 7 17.9 7H21"/>'
                '<path d="M18.5 4.4 21 7l-2.5 2.6"/><path d="M18.5 14.4 21 17l-2.5 2.6"/>'),
    "repeat": ('<path d="M4 12v-1.4a4.1 4.1 0 0 1 4.1-4.1H20"/><path d="M17 3.4l3 3.1-3 3.1"/>'
               '<path d="M20 12v1.4a4.1 4.1 0 0 1-4.1 4.1H4"/><path d="M7 20.6l-3-3.1 3-3.1"/>'),
    # --- player bar / now playing ---
    "fav": '<path stroke-width="1.8" d="M12.00 3.40 L14.53 9.22 L20.84 9.83 L16.09 14.03 L17.47 20.22 L12.00 17.00 L6.53 20.22 L7.91 14.03 L3.16 9.83 L9.47 9.22z"/>',
    "fav_fill": '<path fill="#000" stroke="#000" stroke-width="1.8" d="M12.00 3.40 L14.53 9.22 L20.84 9.83 L16.09 14.03 L17.47 20.22 L12.00 17.00 L6.53 20.22 L7.91 14.03 L3.16 9.83 L9.47 9.22z"/>',
    "lyrics": ('<path d="M7 4h10a4 4 0 0 1 4 4v6a4 4 0 0 1-4 4h-5.300l-3.900 3.100c-.5.400-1.300 0-1.300-.6V18H7a4 4 0 0 1-4-4V8a4 4 0 0 1 4-4z"/>'
               f'<path {_F} d="M8.4 8.6h2.3v2.4c0 .9-.5 1.6-1.4 1.8l-.3-.7c.4-.2.6-.5.6-.9H8.4z"/>'
               f'<path {_F} transform="translate(4.800 0)" d="M8.4 8.6h2.3v2.4c0 .9-.5 1.6-1.4 1.8l-.3-.7c.4-.2.6-.5.6-.9H8.4z"/>'),
    "queue": ('<path d="M3.500 6.500h12M3.500 12h12M3.500 17.500h6"/>'
              f'<path {_F} d="M15.600 14.600c0-.6.7-1 1.200-.6l4 2.700c.5.3.5 1 0 1.400l-4 2.700c-.5.4-1.200 0-1.200-.6z"/>'),
    "doc": ('<circle cx="12" cy="12" r="9"/><path d="M12 11v5.400"/>'
            f'<circle {_F} cx="12" cy="7.800" r="1.200"/>'),
    "download": '<circle cx="12" cy="12" r="9"/><path d="M12 7.500v8M8.700 12.300l3.300 3.300 3.300-3.300"/>',
    "volume": (f'<path {_F} d="M3.500 9.600v4.800c0 .5.4.9.9.9h2.900l3.900 3.400c.6.5 1.500.1 1.500-.7V5.700c0-.8-.9-1.200-1.500-.7L7.300 8.700H4.400c-.5 0-.9.4-.9.9z"/>'
               '<path d="M15.700 9.200a4 4 0 0 1 0 5.600"/><path d="M18.400 6.500a7.600 7.600 0 0 1 0 11"/>'),
    "volume_low": (f'<path {_F} d="M3.500 9.600v4.800c0 .5.4.9.9.9h2.900l3.900 3.400c.6.5 1.500.1 1.500-.7V5.700c0-.8-.9-1.200-1.500-.7L7.300 8.700H4.400c-.5 0-.9.4-.9.900z"/>'
                   '<path d="M15.700 9.200a4 4 0 0 1 0 5.600"/>'),
    "volume_mute": (f'<path {_F} d="M3.500 9.600v4.800c0 .5.4.9.9.9h2.900l3.900 3.400c.6.5 1.500.1 1.500-.7V5.700c0-.8-.9-1.200-1.500-.7L7.300 8.700H4.400c-.5 0-.9.4-.9.900z"/>'
                    '<path d="M16 9.600l4.800 4.800M20.800 9.600L16 14.400"/>'),
    # --- sidebar / general ---
    "home": '<path d="M4 10.800 12 4.200l8 6.600V19a1.600 1.600 0 0 1-1.600 1.600H15v-5.300a1.200 1.200 0 0 0-1.200-1.200h-3.600a1.200 1.200 0 0 0-1.200 1.200v5.300H5.600A1.600 1.600 0 0 1 4 19z"/>',
    "star": ('<rect x="4" y="4" width="6.500" height="6.500" rx="1.800"/><rect x="13.500" y="4" width="6.500" height="6.500" rx="1.800"/>'
             '<rect x="4" y="13.500" width="6.500" height="6.500" rx="1.800"/><rect x="13.500" y="13.500" width="6.500" height="6.500" rx="1.800"/>'),
    "radio": (f'<circle {_F} cx="12" cy="12" r="2.100"/><path d="M8.500 8.500a5 5 0 0 0 0 7"/><path d="M15.500 8.500a5 5 0 0 1 0 7"/>'
              '<path d="M5.600 5.600a9 9 0 0 0 0 12.800"/><path d="M18.400 5.600a9 9 0 0 1 0 12.800"/>'),
    "search": '<circle cx="10.500" cy="10.500" r="6"/><path d="M15 15l5 5"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7.300V12l3.300 2"/>',
    "playlist": ('<path d="M3.500 6.500h11M3.500 11.500h11M3.500 16.500h6"/>'
                 f'<circle {_F} cx="17" cy="17" r="2.600"/><path d="M19.600 17V6.200l2.400.8"/>'),
    "wave": '<path d="M5 10v4M8.500 7v10M12 4.500v15M15.500 8v8M19 10.500v3"/>',
    "back": '<path d="M14.500 5.500 8 12l6.500 6.500" stroke-width="2.200"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "plus_circle": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
    "more": f'<circle {_F} cx="5" cy="12" r="1.900"/><circle {_F} cx="12" cy="12" r="1.900"/><circle {_F} cx="19" cy="12" r="1.900"/>',
}
_SVG_STROKE = 1.9
_ALIASES = {"heart": "fav"}
_renderers: dict = {}
_pixmaps: dict = {}


def _renderer(name: str):
    r = _renderers.get(name)
    if r is None:
        body = _SVG_BODIES[name]
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#000" '
               f'stroke-width="{_SVG_STROKE}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        r = _renderers[name] = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    return r


def _tinted(name: str, px: int, color: QColor, dpr: float) -> QPixmap:
    key = (name, px, color.rgba(), dpr)
    pm = _pixmaps.get(key)
    if pm is None:
        img = QImage(px, px, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        q = QPainter(img)
        q.setRenderHint(QPainter.Antialiasing)
        _renderer(name).render(q, QRectF(0, 0, px, px))
        q.setCompositionMode(QPainter.CompositionMode_SourceIn)
        q.fillRect(img.rect(), color)
        q.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        if len(_pixmaps) > 600:
            _pixmaps.clear()
        _pixmaps[key] = pm
    return pm


def draw_icon(p: QPainter, name: str, r: QRectF, color, filled_color=None):
    """Draws icon `name` centred in `r` in `color`. "heart" (the favourite star) is solid when `filled_color` is given."""
    key = _ALIASES.get(name, name)      # the favourite icon is a star (Apple Music), whatever the caller calls it
    if key == "fav" and filled_color:
        key = "fav_fill"
    if key not in _SVG_BODIES:
        _legacy_draw_icon(p, name, r, color, filled_color)
        return
    s = min(r.width(), r.height())
    if s <= 0:
        return
    dev = p.device()
    dpr = float(dev.devicePixelRatioF()) if hasattr(dev, "devicePixelRatioF") else 1.0
    px = max(1, int(round(s * dpr)))
    c = QColor(filled_color or color)
    pm = _tinted(key, px, c, dpr)
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawPixmap(QPointF(r.center().x() - px / dpr / 2, r.center().y() - px / dpr / 2), pm)
    p.restore()