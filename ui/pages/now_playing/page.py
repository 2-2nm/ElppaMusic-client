from PySide6.QtCore import QRectF, QVariantAnimation, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget)

from ui import theme
from ui.components.common import ElidedLabel, IconButton
from ui.components.progress_bar import ProgressBar
from ui.pages.now_playing.controls import BigPlayButton, ModeButton
from ui.pages.now_playing.side_panel import SidePanel
from ui.rendering.cover_renderer import CoverRenderer


def _dominant_color(track) -> QColor:
    """Extract a rich ambient tint from the track's cover art."""
    if track is None:
        return QColor(theme.ACCENT)
    pm = CoverRenderer.pixmap(track, 64, 0)
    if pm.isNull():
        return QColor(theme.ACCENT)
    img = pm.toImage().scaled(16, 16)
    r = g = b = n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.value() > 30:
                r += c.red()
                g += c.green()
                b += c.blue()
                n += 1
    if not n:
        return QColor(theme.ACCENT)
    col = QColor(r // n, g // n, b // n)
    h, s, l, _ = col.getHslF()
    return QColor.fromHslF(max(0.0, h), min(1.0, max(0.35, s)), min(0.62, max(0.38, l)))


MESH_TARGET_V = 0.46  # average brightness (0-1) the background is brought down to when the cover is lighter than this
MESH_MIN_V, MESH_MAX_V = 0.20, 0.66   # darkest and lightest the background gets
MESH_N = 6           # the cover is read as a MESH_N x MESH_N grid of colours: light and dark areas stay where they are


def _cover_mesh(track):
    """The cover as a grid of colours (row by row from the top left), more vivid and with more contrast, for the blurred
    Now Playing background. The layout of the cover (where it is light, dark, coloured) is kept."""
    if track is None:
        return None
    pm = CoverRenderer.pixmap(track, 96, 0)
    if pm.isNull():
        return None
    img = pm.toImage().scaled(MESH_N, MESH_N, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    cells = []
    for y in range(MESH_N):
        for x in range(MESH_N):
            h, s, v, _ = img.pixelColor(x, y).getHsvF()
            cells.append((max(0.0, h), min(1.0, s * 1.5 + 0.10), 0.20 + (v - 0.20) * 1.2))
    # Same overall brightness for every cover (like Apple Music): a light cover (yellow, pastel) is brought down so the
    # white text stays readable; a dark cover is left as it is. The light and dark areas keep their places.
    mean = sum(v for _, _, v in cells) / len(cells)
    k = min(1.0, MESH_TARGET_V / mean) if mean > 0 else 1.0
    return [QColor.fromHsvF(h, s, min(MESH_MAX_V, max(MESH_MIN_V, v * k))) for h, s, v in cells]


class _ArtworkCard(QWidget):
    """Apple Music large rounded-corner album art with soft layered shadow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._track = None
        self._shadow_key = None
        self._shadow_px = None
        self.setMinimumSize(260, 260)

    def set_track(self, track):
        self._track = track
        self.update()

    # Two shadows stacked like the Apple Music artwork: a wide soft one and a small tight one under the edge.
    # (offset y, blur, black opacity) -- the same numbers as the CSS  0 8px 30px .3  +  0 2px 8px .2
    SHADOW_LAYERS = ((8, 15.0, 0.30), (2, 4.0, 0.20))
    SHADOW_PAD = 60      # px of room around the cover for the blur

    def _shadow(self, side: int, dpr: float) -> QPixmap:
        """The shadow as one picture (made once per size): real Gaussian blur, so it fades with no visible edges."""
        key = (side, dpr)
        if self._shadow_key == key:
            return self._shadow_px
        pad = self.SHADOW_PAD
        size = int((side + pad * 2) * dpr)
        out = QPixmap(size, size)
        out.fill(Qt.transparent)
        op = QPainter(out)
        op.setRenderHint(QPainter.Antialiasing)
        op.setRenderHint(QPainter.SmoothPixmapTransform)
        for dy, blur, alpha in self.SHADOW_LAYERS:
            src = QPixmap(size, size)
            src.fill(Qt.transparent)
            sp = QPainter(src)
            sp.setRenderHint(QPainter.Antialiasing)
            sp.scale(dpr, dpr)
            sp.setPen(Qt.NoPen)
            sp.setBrush(QColor(0, 0, 0, int(255 * alpha)))
            sp.drawRoundedRect(QRectF(pad, pad + dy, side, side), 12, 12)
            sp.end()
            scene = QGraphicsScene()
            item = QGraphicsPixmapItem(src)
            eff = QGraphicsBlurEffect()
            eff.setBlurRadius(blur * dpr)
            eff.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
            item.setGraphicsEffect(eff)
            scene.addItem(item)
            scene.render(op, QRectF(0, 0, size, size), QRectF(0, 0, size, size))
        op.end()
        out.setDevicePixelRatio(dpr)
        self._shadow_px, self._shadow_key = out, key
        return out

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        side = min(self.width() - 24, self.height() - 16, 420)
        if side <= 20:
            return
        x = (self.width() - side) / 2
        y = (self.height() - side) / 2
        rect = QRectF(x, y, side, side)

        # Soft shadow, a little lower than the cover
        pad = self.SHADOW_PAD
        p.drawPixmap(int(x) - pad, int(y) - pad, self._shadow(int(side), self.devicePixelRatioF()))

        if self._track is not None:
            pm = CoverRenderer.pixmap(self._track, int(side), 12)
            p.drawPixmap(int(x), int(y), pm)
        else:
            path = QPainterPath()
            path.addRoundedRect(rect, 12, 12)
            p.setBrush(QColor(44, 44, 48))
            p.drawPath(path)


class NowPlayingPage(QWidget):
    """Apple Music Now Playing screen: crisp artwork + controls on left, synced lyrics / queue on right."""
    TAB_QUEUE, TAB_LYRICS, TAB_INFO = SidePanel.TAB_QUEUE, SidePanel.TAB_LYRICS, SidePanel.TAB_INFO
    accentChanged = Signal(QColor)
    meshChanged = Signal(object)    # [QColor] grid for the blurred background (None = no cover)
    tabChanged = Signal(int)
    downloadRequested = Signal(object)
    favoriteRequested = Signal(object)

    def __init__(self, player, parent=None):
        super().__init__(parent)
        self.player = player
        self._accent = QColor(theme.ACCENT)
        self._anim = QVariantAnimation(self, duration=500)
        self._anim.valueChanged.connect(self._set_accent)
        self._build()
        self._wire()
        self._on_modes()
        self._on_playing(player.is_playing())
        if player.current:
            self._on_track(player.current)

    @property
    def accent(self) -> QColor:
        return QColor(self._accent)

    def _build(self):
        col = self._col = QWidget()
        col.setMaximumWidth(520)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(16, 8, 16, 20)
        lay.setSpacing(0)

        self.art = _ArtworkCard()
        lay.addWidget(self.art, 1)

        inner = QVBoxLayout()
        inner.setContentsMargins(20, 10, 20, 4)
        inner.setSpacing(0)

        title_row = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.title = ElidedLabel("Nothing Playing", 22, QFont.Weight.Bold)
        self.sub = ElidedLabel("YouTube Music", 15, color="#c8c8cd")
        title_box.addWidget(self.title)
        title_box.addWidget(self.sub)
        title_row.addLayout(title_box, 1)

        self.fav_btn = IconButton("heart", 34, 18, checkable=True)
        self.fav_btn.hide()
        self.fav_btn.clicked.connect(lambda: self.player.current and self.favoriteRequested.emit(self.player.current))
        title_row.addWidget(self.fav_btn)

        self.dl_btn = IconButton("download", 34, 18)
        self.dl_btn.hide()
        self.dl_btn.clicked.connect(lambda: self.player.current and self.downloadRequested.emit(self.player.current))
        title_row.addWidget(self.dl_btn)
        inner.addLayout(title_row)

        inner.addSpacing(14)
        self.scrubber = ProgressBar("#ffffff", "#ffffff")
        self.scrubber.setFixedHeight(16)
        inner.addWidget(self.scrubber)
        inner.addSpacing(2)

        times = QHBoxLayout()
        self.t_cur, self.t_rem = QLabel("0:00"), QLabel("-0:00")
        for l in (self.t_cur, self.t_rem):
            l.setFont(theme.font(11, QFont.Weight.Medium))
            l.setStyleSheet("color:rgba(255,255,255,0.62);")
        times.addWidget(self.t_cur)
        times.addStretch(1)
        times.addWidget(self.t_rem)
        inner.addLayout(times)

        inner.addSpacing(10)
        row = QHBoxLayout()
        self.shuffle_btn = ModeButton("shuffle", size=38, icon_px=18)
        self.repeat_btn = ModeButton("repeat", size=38, icon_px=18)
        self.prev_btn, self.next_btn = IconButton("prev", 44, 24), IconButton("next", 44, 24)
        self.play_btn = BigPlayButton()
        row.addStretch(1)
        for i, w in enumerate((self.shuffle_btn, self.prev_btn, self.play_btn, self.next_btn, self.repeat_btn)):
            if i:
                row.addSpacing(12)
            row.addWidget(w)
        row.addStretch(1)
        inner.addLayout(row)
        lay.addLayout(inner)

        self.panel = SidePanel()
        self.panel.setFixedWidth(440)

        self._imm_bar = QWidget()
        ib = QHBoxLayout(self._imm_bar)
        ib.setContentsMargins(20, 0, 20, 4)
        ib.setSpacing(12)
        ib.addStretch(1)
        self._btn_lyrics = IconButton("lyrics", 34, 18, checkable=True)
        self._btn_queue = IconButton("queue", 34, 18, checkable=True)
        self._btn_info = IconButton("doc", 34, 17, checkable=True)
        for idx, btn in ((self.TAB_LYRICS, self._btn_lyrics), (self.TAB_QUEUE, self._btn_queue), (self.TAB_INFO, self._btn_info)):
            btn.clicked.connect(lambda _=False, t=idx: self._pick_imm_tab(t))
            ib.addWidget(btn)
        ib.addStretch(1)
        self._imm_bar.hide()

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(6)
        right_col.addWidget(self.panel, 1)
        right_col.addWidget(self._imm_bar)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 4, 24, 20)
        root.setSpacing(0)
        root.addStretch(1)
        root.addWidget(col, 100)
        root.addStretch(1)
        root.addSpacing(20)
        root.addLayout(right_col)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = self.width()
        self._col.setMaximumWidth(max(460, int(w * 0.48)))
        self.panel.setFixedWidth(max(400, min(580, int(w * 0.40))))

    def _wire(self):
        p = self.player
        p.trackChanged.connect(self._on_track)
        p.trackMetaChanged.connect(self._on_meta)
        CoverRenderer.signals().ready.connect(self._on_cover_ready)
        p.positionChanged.connect(self._on_position)
        p.durationChanged.connect(lambda _: self._on_position(p.position()))
        p.playingChanged.connect(self._on_playing)
        p.modesChanged.connect(self._on_modes)
        p.queueChanged.connect(lambda: self.panel.set_queue(self.player.queue, self.player.index))
        self.play_btn.clicked.connect(p.toggle)
        self.prev_btn.clicked.connect(p.prev)
        self.next_btn.clicked.connect(p.next)
        self.shuffle_btn.clicked.connect(lambda: p.set_shuffle(not p.shuffle))
        self.repeat_btn.clicked.connect(p.cycle_repeat)
        self.scrubber.seekRequested.connect(p.seek_ratio)
        self.panel.seekMs.connect(p.seek_ms)
        self.panel.playIndex.connect(p.play_index)
        self.panel.tabChanged.connect(self.tabChanged)

    def show_tab(self, i: int):
        self.panel.set_tab(i)
        self._sync_imm_btns(i)

    def _pick_imm_tab(self, i: int):
        self.panel.set_tab(i)
        self._sync_imm_btns(i)
        self.tabChanged.emit(i)

    def _sync_imm_btns(self, i: int):
        self._btn_lyrics.setChecked(i == self.TAB_LYRICS)
        self._btn_queue.setChecked(i == self.TAB_QUEUE)
        self._btn_info.setChecked(i == self.TAB_INFO)

    def set_immersive(self, on: bool):
        self.panel.set_immersive(on)
        self._imm_bar.setVisible(bool(on))
        self._sync_imm_btns(self.panel.seg.current())

    def set_favorite(self, fav: bool):
        self.fav_btn.setChecked(fav)

    def _on_track(self, t):
        CoverRenderer.prefetch_full(t)
        self.title.setText(t.title)
        self.sub.setText(" \u2014 ".join(x for x in (t.artist, t.album, str(t.year) if t.year else "") if x))
        self.art.set_track(t)
        self.fav_btn.setVisible(True)
        self.dl_btn.setVisible(True)
        self.panel.set_track(t)
        self.panel.set_queue(self.player.queue, self.player.index)
        self._retint(_dominant_color(t))
        self.meshChanged.emit(_cover_mesh(t))
        self._on_position(self.player.position())

    def _on_cover_ready(self):
        if self.isVisible():
            self.art.update()
        if self.player.current:
            self._retint(_dominant_color(self.player.current))
            self.meshChanged.emit(_cover_mesh(self.player.current))

    def _on_meta(self, t):
        self.sub.setText(" \u2014 ".join(x for x in (t.artist, t.album, str(t.year) if t.year else "") if x))
        self.panel.info.set_track(t)

    def _on_position(self, pos: int):
        cur = self.player.current
        dur = self.player.duration() or (int(cur.duration * 1000) if cur else 0)
        self.t_cur.setText(theme.fmt_time(pos))
        self.t_rem.setText("-" + theme.fmt_time(max(0, dur - pos)))
        self.scrubber.set_value(pos / dur if dur else 0)
        self.panel.set_position(pos)

    def _on_playing(self, playing: bool):
        self.play_btn.set_playing(playing)
        self.panel.set_playing(playing)

    def _on_modes(self):
        self.shuffle_btn.set_state(self.player.shuffle)
        mode = self.player.repeat
        self.repeat_btn.set_state(mode != "off", mode == "one")
        self.panel.set_queue(self.player.queue, self.player.index)

    def _retint(self, color: QColor):
        self._anim.stop()
        self._anim.setStartValue(QColor(self._accent))
        self._anim.setEndValue(QColor(color))
        self._anim.start()

    def _set_accent(self, c):
        self._accent = QColor(c)
        self.play_btn.set_accent(self._accent)
        self.accentChanged.emit(self._accent)