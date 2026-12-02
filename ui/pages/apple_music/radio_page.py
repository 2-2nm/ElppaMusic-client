"""Apple Music 'Radio' page: Personal Discovery, Favourites Radio, and Curated Stations powered by YTM."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ui import theme
from ui.components.smooth_scroll import SmoothScrollArea
from ui.icons import draw_icon
from ui.pages.ytmusic.artist_profile import LEFT
from ui.pages.ytmusic.quick_picks import CONTENT_MAX

STATIONS = [
    ("Discovery Station", "Based on your listening history", "", "#FA243C", "#AF52DE", "personal"),
    ("Favourites Radio", "Continuous mix from your favourites", "", "#FF2D55", "#FF9500", "favorites"),
    ("Chill Station", "Lo-fi, ambient & mellow beats", "chill lo-fi mellow music", "#007AFF", "#30B0C7", "query"),
    ("Energy Station", "Upbeat pop, dance & workout hits", "upbeat workout dance hits", "#FF3B30", "#FF9500", "query"),
    ("Focus Station", "Instrumental & deep concentration", "instrumental focus study music", "#34C759", "#00C7BE", "query"),
    ("Late Night R&B", "Smooth R&B, neo-soul & slow jams", "late night r&b soul", "#5856D6", "#AF52DE", "query"),
    ("Indie & Alt Mix", "Modern indie rock & alternative", "indie alternative rock hits", "#FF6B8B", "#5856D6", "query"),
    ("Acoustic Sessions", "Stripped-back & unplugged tracks", "acoustic unplugged songs", "#AC8E68", "#48484A", "query"),
]


class _StationCard(QAbstractButton):
    def __init__(self, name: str, desc: str, query: str, c1: str, c2: str, kind: str, parent=None):
        super().__init__(parent)
        self.station_name = name
        self.desc = desc
        self.query = query
        self.kind = kind
        self._c1, self._c2 = QColor(c1), QColor(c2)
        self.setFixedHeight(156)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, self._c1.lighter(108) if self.underMouse() else self._c1)
        g.setColorAt(1, self._c2.lighter(108) if self.underMouse() else self._c2)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, 14, 14)

        # Subtle radio badge top-left
        draw_icon(p, "radio", QRectF(r.x() + 16, r.y() + 16, 24, 24), "#ffffff")
        p.setFont(theme.font(10, QFont.Weight.Bold, 1.0))
        p.setPen(QColor(255, 255, 255, 200))
        p.drawText(QRectF(r.x() + 46, r.y() + 18, r.width() - 60, 20), Qt.AlignLeft | Qt.AlignVCenter, "Elppa Music RADIO")

        # Title + description at bottom
        w = int(r.width() - 32)
        p.setFont(theme.font(18, QFont.Weight.Bold))
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(r.x() + 16, r.bottom() - 56, w, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(self.station_name, Qt.ElideRight, w))
        p.setFont(theme.font(12))
        p.setPen(QColor(255, 255, 255, 210))
        p.drawText(QRectF(r.x() + 16, r.bottom() - 32, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(self.desc, Qt.ElideRight, w))


class RadioPage(QWidget):
    """Apple Music Radio tab backed by YouTube Music continuous radio playlists."""
    stationRequested = Signal(str, str, str)  # name, kind, query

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
        wrap = QHBoxLayout(body)
        wrap.setContentsMargins(LEFT, 20, LEFT, 32)
        wrap.addStretch(1)

        col = QWidget()
        col.setMaximumWidth(CONTENT_MAX)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(20)

        # Header
        h_box = QVBoxLayout()
        h_box.setSpacing(10)
        title = QLabel("Radio")
        title.setFont(theme.font(32, QFont.Weight.Bold))
        title.setStyleSheet(f"color:{theme.TEXT};")
        h_box.addWidget(title)
        div = QWidget()
        div.setFixedHeight(1)
        div.setStyleSheet("background:rgba(255,255,255,0.08);")
        h_box.addWidget(div)
        lay.addLayout(h_box)

        sub = QLabel("Stations for You")
        sub.setFont(theme.font(20, QFont.Weight.Bold))
        sub.setStyleSheet(f"color:{theme.TEXT};")
        lay.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(16)
        for idx, (name, desc, query, c1, c2, kind) in enumerate(STATIONS):
            card = _StationCard(name, desc, query, c1, c2, kind)
            card.clicked.connect(lambda _=False, n=name, k=kind, q=query: self.stationRequested.emit(n, k, q))
            grid.addWidget(card, idx // 3, idx % 3)
        lay.addLayout(grid)
        lay.addStretch(1)

        wrap.addWidget(col, 100)
        wrap.addStretch(1)
        scroll.setWidget(body)
        body.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)
