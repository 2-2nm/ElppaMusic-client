"""Apple Music 'New' page: Top Charts (with rank numbers) and Moods & Genres powered by YouTube Music."""
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ui import theme
from ui.components.smooth_scroll import SmoothScrollArea
from ui.pages.ytmusic.artist_profile import LEFT
from ui.pages.ytmusic.quick_picks import CONTENT_MAX
from ui.rendering.cover_renderer import CoverRenderer
from ui.shell.header import CapsuleButton

_DEFAULT_MOODS = [
    ("Pop Hits", "top pop hits", "#FA243C", "#FF6B8B"),
    ("Hip-Hop", "hip hop rap hits", "#FF9500", "#FF5E3A"),
    ("R&B & Soul", "r&b soul music", "#AF52DE", "#5856D6"),
    ("Chill", "chill lo-fi beats", "#30B0C7", "#007AFF"),
    ("Workout", "workout gym motivation", "#FF3B30", "#FF9500"),
    ("Focus", "deep focus instrumental", "#34C759", "#00C7BE"),
    ("Indie & Alt", "indie alternative hits", "#5856D6", "#FF2D55"),
    ("K-Pop", "k-pop top hits", "#FF2D55", "#AF52DE"),
    ("Rock", "rock classics hits", "#8E8E93", "#48484A"),
    ("Electronic", "electronic dance edm", "#00C7BE", "#007AFF"),
    ("Jazz", "jazz smooth classics", "#AC8E68", "#6C5B3E"),
    ("Acoustic", "acoustic unplugged hits", "#30D158", "#0A84FF"),
]

_PALETTE = [
    ("#FA243C", "#FF6B8B"),
    ("#FF9500", "#FF5E3A"),
    ("#AF52DE", "#5856D6"),
    ("#30B0C7", "#007AFF"),
    ("#34C759", "#00C7BE"),
    ("#FF2D55", "#AF52DE"),
]


class _MoodCard(QAbstractButton):
    def __init__(self, title: str, query: str, params: str, c1: str, c2: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.query = query
        self.params = params
        self._c1, self._c2 = QColor(c1), QColor(c2)
        self.setFixedHeight(78)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, self._c1.lighter(110) if self.underMouse() else self._c1)
        g.setColorAt(1, self._c2.lighter(110) if self.underMouse() else self._c2)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, 12, 12)
        p.setFont(theme.font(15, QFont.Weight.Bold))
        p.setPen(QColor("#ffffff"))
        p.drawText(r.adjusted(14, 0, -14, -10), Qt.AlignLeft | Qt.AlignBottom,
                   QFontMetrics(p.font()).elidedText(self.title, Qt.ElideRight, int(r.width() - 28)))


class _ChartRow(QAbstractButton):
    def __init__(self, rank: int, track, parent=None):
        super().__init__(parent)
        self.rank = rank
        self.track = track
        self._current = False
        self.setFixedHeight(58)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def set_current(self, on: bool):
        if on != self._current:
            self._current = on
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        if self._current or self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.accent_color(44) if self._current else QColor(255, 255, 255, 16))
            p.drawRoundedRect(r, 8, 8)
        else:
            p.setPen(QColor(255, 255, 255, 12))
            p.drawLine(int(r.x() + 92), int(r.bottom()), int(r.right() - 8), int(r.bottom()))

        p.setFont(theme.font(14, QFont.Weight.Bold))
        p.setPen(QColor(theme.ACCENT if self._current else theme.MUTED))
        p.drawText(QRectF(r.x() + 6, r.y(), 28, r.height()), Qt.AlignCenter, str(self.rank))

        cov = QRectF(r.x() + 40, r.y() + 7, 44, 44)
        p.drawPixmap(cov.topLeft(), CoverRenderer.pixmap(self.track, 44, 6))

        tx = cov.right() + 14
        tw = max(40, int(r.right() - tx - 10))
        p.setFont(theme.font(14, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.ACCENT if self._current else theme.TEXT))
        p.drawText(QRectF(tx, r.y() + 8, tw, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(self.track.title, Qt.ElideRight, tw))
        sub = " \u00b7 ".join(x for x in (self.track.artist, self.track.album) if x)
        p.setFont(theme.font(12))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(tx, r.y() + 29, tw, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(sub, Qt.ElideRight, tw))


class NewPage(QWidget):
    """Apple Music 'New' tab: Top Charts + Moods & Genres."""
    chartsRequested = Signal(bool)
    playRequested = Signal(list, int)
    moodSelected = Signal(str, str, str)  # title, query, params

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loaded = False
        self._current_id = None
        self._rows: list[_ChartRow] = []
        self._tracks: list = []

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
        h_row = QHBoxLayout()
        title = QLabel("New")
        title.setFont(theme.font(32, QFont.Weight.Bold))
        title.setStyleSheet(f"color:{theme.TEXT};")
        h_row.addWidget(title)
        h_row.addStretch(1)
        self.refresh_btn = CapsuleButton("Refresh", "secondary", height=32, radius=8)
        self.refresh_btn.clicked.connect(lambda: self.chartsRequested.emit(True))
        h_row.addWidget(self.refresh_btn)
        h_box.addLayout(h_row)
        div = QWidget()
        div.setFixedHeight(1)
        div.setStyleSheet("background:rgba(255,255,255,0.08);")
        h_box.addWidget(div)
        lay.addLayout(h_box)

        # Top Charts section
        ch_head = QHBoxLayout()
        ch_lbl = QLabel("Top Charts")
        ch_lbl.setFont(theme.font(20, QFont.Weight.Bold))
        ch_lbl.setStyleSheet(f"color:{theme.TEXT};")
        ch_head.addWidget(ch_lbl)
        self.status = QLabel("Loading charts…")
        self.status.setFont(theme.font(13))
        self.status.setStyleSheet(f"color:{theme.MUTED};padding-left:10px;")
        ch_head.addWidget(self.status, 1)
        self.play_all = CapsuleButton("Play All", "accent", height=32, radius=8)
        self.play_all.setEnabled(False)
        self.play_all.clicked.connect(lambda: self._tracks and self.playRequested.emit(self._tracks, 0))
        ch_head.addWidget(self.play_all)
        lay.addLayout(ch_head)

        self.charts_grid = QGridLayout()
        self.charts_grid.setHorizontalSpacing(24)
        self.charts_grid.setVerticalSpacing(2)
        lay.addLayout(self.charts_grid)

        # Moods & Genres section
        mg_lbl = QLabel("Moods & Genres")
        mg_lbl.setFont(theme.font(20, QFont.Weight.Bold))
        mg_lbl.setStyleSheet(f"color:{theme.TEXT};padding-top:6px;")
        lay.addWidget(mg_lbl)

        self.mood_grid = QGridLayout()
        self.mood_grid.setSpacing(14)
        lay.addLayout(self.mood_grid)
        self._populate_moods([])
        lay.addStretch(1)

        wrap.addWidget(col, 100)
        wrap.addStretch(1)
        scroll.setWidget(body)
        body.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)

        self._repaint = QTimer(self, singleShot=True, interval=60)
        self._repaint.timeout.connect(self._update_rows)
        CoverRenderer.signals().ready.connect(self._repaint.start)

    def showEvent(self, e):
        super().showEvent(e)
        if not self._loaded:
            self.chartsRequested.emit(False)

    def _update_rows(self):
        for r in self._rows:
            r.update()

    def _populate_moods(self, moods: list):
        while self.mood_grid.count():
            w = self.mood_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        items = []
        if moods:
            for i, m in enumerate(moods[:12]):
                c1, c2 = _PALETTE[i % len(_PALETTE)]
                items.append((m["title"], f"{m['title']} hits", m.get("params", ""), c1, c2))
        else:
            items = [(t, q, "", c1, c2) for t, q, c1, c2 in _DEFAULT_MOODS]
        for idx, (t, q, params, c1, c2) in enumerate(items):
            card = _MoodCard(t, q, params, c1, c2)
            card.clicked.connect(lambda _=False, tt=t, qq=q, pp=params: self.moodSelected.emit(tt, qq, pp))
            self.mood_grid.addWidget(card, idx // 4, idx % 4)

    def show_charts(self, data: dict):
        self._loaded = True
        songs = data.get("songs") or data.get("trending") or []
        self._tracks = list(songs)
        for t in self._tracks:
            CoverRenderer.prefetch(t)
        self.status.setText("" if self._tracks else "No chart tracks available.")
        self.play_all.setEnabled(bool(self._tracks))

        while self.charts_grid.count():
            w = self.charts_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self._rows.clear()

        shown = self._tracks[:12]
        half = (len(shown) + 1) // 2
        for idx, tr in enumerate(shown):
            row = _ChartRow(idx + 1, tr)
            row.set_current(tr.id == self._current_id)
            row.clicked.connect(lambda _=False, i=idx: self.playRequested.emit(self._tracks, i))
            self._rows.append(row)
            self.charts_grid.addWidget(row, idx % half, idx // half)

        if data.get("moods"):
            self._populate_moods(data["moods"])

    def show_error(self, msg: str):
        self.status.setText(msg)

    def set_current(self, track_id):
        self._current_id = track_id
        for r in self._rows:
            r.set_current(r.track.id == track_id)
