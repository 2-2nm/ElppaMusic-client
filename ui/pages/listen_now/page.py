from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ui import theme
from ui.components.smooth_scroll import SmoothScrollArea
from ui.pages.ytmusic.artist_profile import LEFT
from ui.pages.ytmusic.quick_picks import CONTENT_MAX, QuickPicksView
from ui.rendering.cover_renderer import CoverRenderer

# (name, subtitle, kind, query, gradient A, gradient B)
# kind "favorites" = seeded from your Favourites; empty query = seeded from your play history.
MIXES = [
    ("Discovery Mix", "New music picked for you", "mix", "", "#7F5AF0", "#2CB1BC"),
    ("Favourites Mix", "Your favourite songs", "favorites", "", "#FA243C", "#FF8A5B"),
    ("Chill Mix", "Relax and unwind", "mix", "chill vibes", "#2C7BE5", "#6EE7B7"),
    ("Energy Mix", "Get up and go", "mix", "workout energy hits", "#F59E0B", "#EF4444"),
]

MIX_H = 210
TILE = 168
TILE_GAP = 20


def _play_button(p: QPainter, cx: float, cy: float, r: float):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawEllipse(QPointF(cx, cy), r, r)
    tri = QPainterPath()
    k = r * 0.42
    tri.moveTo(cx - k * 0.7, cy - k)
    tri.lineTo(cx + k * 1.1, cy)
    tri.lineTo(cx - k * 0.7, cy + k)
    tri.closeSubpath()
    p.setBrush(QColor("#1F1F1F"))
    p.drawPath(tri)


class _MixCard(QWidget):
    clicked = Signal(str, str, str)  # name, kind, query

    def __init__(self, name, sub, kind, query, ca, cb, parent=None):
        super().__init__(parent)
        self._name, self._sub, self._kind, self._query = name, sub, kind, query
        self._a, self._b = QColor(ca), QColor(cb)
        self._hover = False
        self.setFixedHeight(MIX_H)
        self.setMinimumWidth(180)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self._name, self._kind, self._query)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, self._a)
        g.setColorAt(1, self._b)
        p.fillPath(path, g)
        shade = QLinearGradient(r.topLeft(), r.bottomLeft())
        shade.setColorAt(0.45, QColor(0, 0, 0, 0))
        shade.setColorAt(1, QColor(0, 0, 0, 120))
        p.fillPath(path, shade)
        if self._hover:
            p.fillPath(path, QColor(255, 255, 255, 22))

        p.setPen(QColor(255, 255, 255, 200))
        p.setFont(theme.font(11, QFont.Weight.DemiBold, 0.6))
        p.drawText(QRectF(18, 16, r.width() - 36, 18), Qt.AlignLeft | Qt.AlignVCenter, "MADE FOR YOU")

        p.setPen(QColor("#FFFFFF"))
        p.setFont(theme.font(22, QFont.Weight.Bold))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(18, r.height() - 66, r.width() - 36, 30), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(self._name, Qt.ElideRight, int(r.width() - 36)))
        p.setPen(QColor(255, 255, 255, 215))
        p.setFont(theme.font(12))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(18, r.height() - 36, r.width() - 36, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(self._sub, Qt.ElideRight, int(r.width() - 36)))
        if self._hover:
            _play_button(p, r.width() - 36, 36, 18)


class _CoverTile(QWidget):
    clicked = Signal(int)

    def __init__(self, index: int, track, parent=None):
        super().__init__(parent)
        self._i, self._t = index, track
        self._hover = False
        self.setFixedSize(TILE, TILE + 46)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self._i)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        pm = CoverRenderer.pixmap_async(self._t, TILE, 10)
        p.drawPixmap(0, 0, pm)
        if self._hover:
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, TILE, TILE), 10, 10)
            p.fillPath(path, QColor(0, 0, 0, 70))
            _play_button(p, TILE / 2, TILE / 2, 22)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.font(13, QFont.Weight.DemiBold))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(0, TILE + 6, TILE, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(self._t.title, Qt.ElideRight, TILE))
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font(12))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(0, TILE + 25, TILE, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(self._t.artist, Qt.ElideRight, TILE))


class _RecentRow(QWidget):
    """One row of square covers; as many as fit the width are shown."""
    playRequested = Signal(list, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tracks: list = []
        self._tiles: list[_CoverTile] = []
        self.setFixedHeight(TILE + 46)
        CoverRenderer.signals().ready.connect(self._on_cover)

    def _on_cover(self, *_):
        for t in self._tiles:
            if t.isVisible():
                t.update()

    def set_tracks(self, tracks: list):
        self._tracks = list(tracks)
        for t in self._tiles:
            t.setParent(None)
            t.deleteLater()
        self._tiles = []
        for i, tr in enumerate(self._tracks[:20]):
            tile = _CoverTile(i, tr, self)
            tile.clicked.connect(lambda idx: self.playRequested.emit(self._tracks, idx))
            self._tiles.append(tile)
        self._layout_tiles()

    def _layout_tiles(self):
        w = max(TILE, self.width())
        fit = max(1, (w + TILE_GAP) // (TILE + TILE_GAP))
        shown = min(fit, len(self._tiles))
        if shown > 1 and shown == fit:
            gap = (w - shown * TILE) / (shown - 1)
            x0 = 0.0
        else:
            gap = float(TILE_GAP)
            total_w = shown * TILE + max(0, shown - 1) * gap
            x0 = max(0.0, (w - total_w) / 2)
        for i, t in enumerate(self._tiles):
            if i < shown:
                t.move(round(x0 + i * (TILE + gap)), 0)
                t.show()
            else:
                t.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout_tiles()


def _centered(widget: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(LEFT, 0, LEFT, 0)
    row.setSpacing(0)
    row.addStretch(1)
    widget.setMaximumWidth(CONTENT_MAX)
    row.addWidget(widget, 100, Qt.AlignTop)
    row.addStretch(1)
    return row


def _heading(text: str, px: int = 22) -> QLabel:
    lb = QLabel(text)
    lb.setFont(theme.font(px, QFont.Weight.Bold))
    lb.setStyleSheet(f"color:{theme.TEXT};")
    return lb


class ListenNowPage(QWidget):
    """Apple Music style Home: Top Picks for You, Recently Played, Quick picks."""
    quickPicksRequested = Signal(bool)
    playRequested = Signal(list, int)
    songClicked = Signal(object)
    downloadRequested = Signal(list)
    stationRequested = Signal(str, str, str)  # name, kind ("mix" / "favorites"), query

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 20, 0, 28)
        lay.setSpacing(0)

        # Title
        head_col = QWidget()
        hc = QVBoxLayout(head_col)
        hc.setContentsMargins(0, 0, 0, 0)
        hc.setSpacing(10)
        hc.addWidget(_heading("Home", 32))
        divider = QWidget()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background:rgba(255,255,255,0.08);")
        hc.addWidget(divider)
        lay.addLayout(_centered(head_col))
        lay.addSpacing(22)

        # Top Picks for You
        top_col = QWidget()
        tc = QVBoxLayout(top_col)
        tc.setContentsMargins(0, 0, 0, 0)
        tc.setSpacing(12)
        tc.addWidget(_heading("Top Picks for You"))
        cards = QHBoxLayout()
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(TILE_GAP)
        for m in MIXES:
            c = _MixCard(*m)
            c.clicked.connect(self.stationRequested)
            cards.addWidget(c, 1)
        tc.addLayout(cards)
        lay.addLayout(_centered(top_col))
        lay.addSpacing(30)

        # Recently Played
        self._recent_col = QWidget()
        rc = QVBoxLayout(self._recent_col)
        rc.setContentsMargins(0, 0, 0, 0)
        rc.setSpacing(12)
        rc.addWidget(_heading("Recently Played"))
        self.recent = _RecentRow()
        self.recent.playRequested.connect(self.playRequested)
        rc.addWidget(self.recent)
        self._recent_col.hide()
        lay.addLayout(_centered(self._recent_col))
        lay.addSpacing(30)

        # Quick picks
        self.picks = QuickPicksView(heading_px=22)
        self.picks.playRequested.connect(self.playRequested)
        self.picks.songClicked.connect(self.songClicked)
        self.picks.refreshRequested.connect(lambda: self.quickPicksRequested.emit(True))
        self.picks.downloadRequested.connect(lambda t: self.downloadRequested.emit([t]))
        lay.addWidget(self.picks)
        lay.addStretch(1)

        scroll.setWidget(body)
        body.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)

    def showEvent(self, e):
        super().showEvent(e)
        if not self.picks.has_tracks():
            self.picks.set_loading()
        self.quickPicksRequested.emit(False)

    def set_recent(self, tracks: list):
        tracks = list(tracks or [])
        for t in tracks[:20]:
            CoverRenderer.prefetch(t)
        self.recent.set_tracks(tracks)
        self._recent_col.setVisible(bool(tracks))

    def show_quick_picks(self, tracks: list):
        for t in tracks:
            CoverRenderer.prefetch(t)
        self.picks.set_tracks(tracks)

    def show_quick_picks_updated(self, tracks: list):
        self.picks.set_updated(tracks)

    def show_quick_picks_error(self, message: str):
        self.picks.set_error(message)

    def set_current(self, track_id):
        self.picks.set_current(track_id)