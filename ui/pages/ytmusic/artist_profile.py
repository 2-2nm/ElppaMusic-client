"""The profile of one YouTube Music artist, laid out like YouTube Music itself: a wide banner that fades into the
window, name / description / Play + Shuffle over it, the top songs with their covers, then rows of albums,
singles and similar artists that scroll sideways, and an About text."""
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QLabel, QMenu, QScrollArea, QVBoxLayout, QWidget)

from ui import theme
from ui.components.common import ElidedLabel
from ui.components.remote_image import RemoteImages
from ui.components.song_list import FADE_H
from ui.components.transition import Crossfade
from ui.pages.ytmusic.artist_views import GAP, Tile, TileGrid, _scroll
from ui.rendering.cover_renderer import CoverRenderer
from ui.shell.header import CapsuleButton, theme_text_width

LEFT = 12               # text starts where the pictures of the tiles start
HERO_H = 420            # first height, then it follows the width (see ArtistHero.resizeEvent)
HERO_MIN, HERO_MAX = 380, 680
BANNER_W = 1920         # width asked from the picture server for the banner
TILE = 160
SONGS_SHOWN = 5         # songs shown before "Show all"
ROW_H = 62
COVER = 46


def _dpr() -> float:
    s = QGuiApplication.primaryScreen()
    return max(1.0, s.devicePixelRatio()) if s else 1.0


# ---------------------------------------------------------------- hero

class _Description(QWidget):
    """Description text limited to two lines (with an ellipsis); `expanded` shows all of it."""
    clampChanged = Signal(bool)      # True when the text is longer than the two lines

    MAX_W = 760
    LINES = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._shown = ""
        self._expanded = False
        self._clamped = False
        self._font = theme.font(15)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedHeight(0)

    def set_text(self, text: str):
        self._text = text
        self._fit()

    def set_expanded(self, on: bool):
        self._expanded = on
        self._fit()

    def clamped(self) -> bool:
        return self._clamped

    def _width(self) -> int:
        return max(1, min(self.width(), self.MAX_W))

    def _fit(self):
        if not self._text:
            self._shown, h = "", 0
            self._set_clamped(False)
        else:
            fm = QFontMetrics(self._font)
            w = self._width()
            flags = Qt.TextWordWrap
            full = fm.boundingRect(0, 0, w, 100000, flags, self._text).height()
            limit = self.LINES * fm.lineSpacing()
            over = full > limit
            self._set_clamped(over)
            if not over or self._expanded:
                self._shown, h = self._text, full
            else:
                lo, hi = 0, len(self._text)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if fm.boundingRect(0, 0, w, 100000, flags, self._text[:mid].rstrip() + "…").height() <= limit:
                        lo = mid
                    else:
                        hi = mid - 1
                self._shown, h = self._text[:lo].rstrip() + "…", limit
        if self.height() != h:
            self.setFixedHeight(h)
        self.update()

    def _set_clamped(self, on: bool):
        if on != self._clamped:
            self._clamped = on
            self.clampChanged.emit(on)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.oldSize().width() != e.size().width():
            self._fit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setFont(self._font)
        p.setPen(QColor(243, 245, 255, 225))
        p.drawText(QRectF(0, 0, self._width(), self.height() + 2), Qt.TextWordWrap | Qt.AlignTop, self._shown)


class ArtistHero(QWidget):
    """The banner and everything written over it."""
    backClicked = Signal()
    playClicked = Signal()
    shuffleClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._banner = ""
        self._art_key = None
        self._art = None
        self.setFixedHeight(HERO_H)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(LEFT, 6, LEFT, 26)
        lay.setSpacing(0)

        self.back = CapsuleButton("←  Back", "secondary")
        self.back.clicked.connect(self.backClicked)
        top = QHBoxLayout()
        top.addWidget(self.back)
        top.addStretch(1)
        lay.addLayout(top)
        lay.addStretch(1)

        self.name = ElidedLabel("", 54, QFont.Weight.Bold)
        self.name.setFixedHeight(76)
        self.meta = ElidedLabel("", 16, color="#c9cde3")
        self.desc = _Description()
        self.more = QLabel("MORE")
        self.more.setFont(theme.font(13, QFont.Weight.DemiBold, 1.0))
        self.more.setStyleSheet(f"color:{theme.TEXT};")
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.hide()
        self.more.mousePressEvent = lambda e: self._toggle_more()
        self.desc.clampChanged.connect(self.more.setVisible)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.play_btn = CapsuleButton("Play", "primary")
        self.shuffle_btn = CapsuleButton("Shuffle", "secondary")
        self.play_btn.clicked.connect(self.playClicked)
        self.shuffle_btn.clicked.connect(self.shuffleClicked)
        btns.addWidget(self.play_btn)
        btns.addWidget(self.shuffle_btn)
        btns.addStretch(1)

        for w in (self.name, self.meta):
            lay.addWidget(w)
        lay.addSpacing(10)
        lay.addWidget(self.desc)
        lay.addWidget(self.more)
        lay.addSpacing(16)
        lay.addLayout(btns)
        RemoteImages.instance().ready.connect(self.update)

    def _toggle_more(self):
        expanded = self.more.text() == "MORE"
        self.more.setText("LESS" if expanded else "MORE")
        self.desc.set_expanded(expanded)

    def set_artist(self, name: str, meta: str, description: str, banner: str):
        self.name.setText(name)
        self.meta.setText(meta)
        self.more.setText("MORE")
        self.desc.set_expanded(False)
        self.desc.set_text(description)
        if banner != self._banner:
            self._banner = banner
            self._art_key = None
            self._art = None
        self.update()

    def set_playable(self, on: bool):
        self.play_btn.setEnabled(on)
        self.shuffle_btn.setEnabled(on)

    def _render(self, img, w: int, h: int) -> QPixmap:
        dpr = _dpr()
        W, H = max(1, int(w * dpr)), max(1, int(h * dpr))
        out = QPixmap(W, H)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s = img.scaled(W, H, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        ratio = img.width() / max(1, img.height())
        ox = (s.width() - W) // 2
        oy = int((s.height() - H) * (0.5 if ratio >= 1.5 else 0.2))
        p.drawImage(0, 0, s, ox, oy, W, H)
        shade = QLinearGradient(0, 0, 0, H)      # a little darker towards the text
        shade.setColorAt(0.45, QColor(0, 0, 0, 0))
        shade.setColorAt(1.0, QColor(0, 0, 0, 120))
        p.fillRect(0, 0, W, H, shade)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)    # fade into the window background
        fade = QLinearGradient(0, 0, 0, H)
        fade.setColorAt(0.0, QColor(0, 0, 0, 255))
        fade.setColorAt(0.55, QColor(0, 0, 0, 240))
        fade.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, W, H, fade)
        p.end()
        out.setDevicePixelRatio(dpr)
        return out

    def resizeEvent(self, e):
        super().resizeEvent(e)
        h = max(HERO_MIN, min(HERO_MAX, int(self.width() * 0.40)))     # a wide window gets a taller banner
        if h != self.height():
            self.setFixedHeight(h)

    def paintEvent(self, e):
        img = RemoteImages.instance().image(self._banner, BANNER_W) if self._banner else None
        if img is None:
            return
        key = (img.cacheKey(), self.width(), self.height())
        if key != self._art_key:
            self._art = self._render(img, self.width(), self.height())
            self._art_key = key
        p = QPainter(self)
        p.drawPixmap(0, 0, self._art)


# ---------------------------------------------------------------- top songs

class _SongRow(QWidget):
    clicked = Signal(int)
    downloadRequested = Signal(object)

    def __init__(self, index: int, track, parent=None):
        super().__init__(parent)
        self.index, self.track = index, track
        self.current = False
        self.setFixedHeight(ROW_H)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def set_current(self, on: bool):
        if on != self.current:
            self.current = on
            self.update()

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        if self.current or self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.accent_color(56) if self.current else QColor(255, 255, 255, 14))
            p.drawRoundedRect(r, 14, 14)
        cover = QRectF(LEFT, (r.height() - COVER) / 2, COVER, COVER)
        p.drawPixmap(cover.topLeft(), CoverRenderer.pixmap(self.track, COVER, 8))
        accent = QColor(theme.ACCENT)
        if self.current:                         # three little equalizer bars over a dimmed cover
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 130))
            p.drawRoundedRect(cover, 8, 8)
            p.setBrush(accent)
            for i, h in enumerate((10, 18, 13)):
                p.drawRoundedRect(QRectF(cover.center().x() - 9 + i * 7, cover.center().y() - h / 2, 3.5, h), 1.7, 1.7)
        w = r.width()
        x = LEFT + COVER + 18
        title_w = int(w * 0.44) - x
        p.setPen(accent if self.current else QColor(theme.TEXT))
        p.setFont(theme.font(16, QFont.Weight.Medium))
        p.drawText(QRectF(x, 0, title_w, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.track.title, Qt.ElideRight, title_w))
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font(14))
        ax = x + title_w + 16
        aw = int((w - ax - 90) * 0.5)
        p.drawText(QRectF(ax, 0, aw, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.track.artist, Qt.ElideRight, aw))
        bx = ax + aw + 16
        bw = int(w - bx - 90)
        if bw > 40:
            p.drawText(QRectF(bx, 0, bw, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(self.track.album, Qt.ElideRight, bw))
        p.drawText(QRectF(w - 84, 0, 62, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                   theme.fmt_time(self.track.duration * 1000))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.index)

    def contextMenuEvent(self, e):
        menu = QMenu(self)
        play_act = menu.addAction("Play")
        dl_act = menu.addAction("Download (metadata + lyrics)")
        chosen = menu.exec(e.globalPos())
        if chosen is play_act:
            self.clicked.emit(self.index)
        elif chosen is dl_act:
            self.downloadRequested.emit(self.track)


class TopSongs(QWidget):
    """The artist's top songs with covers; five at first, "Show all" for the rest. Clicking one plays from there."""
    rowClicked = Signal(int)
    downloadRequested = Signal(list)

    def __init__(self, limit=SONGS_SHOWN, parent=None):
        super().__init__(parent)
        self._limit = limit             # None: always all the songs (an album)
        self._rows: list[_SongRow] = []
        self._current = None
        self._all = False
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(2)
        self.toggle = CapsuleButton("Show all", "secondary")
        self.toggle.clicked.connect(self._toggle)
        box = QHBoxLayout()
        box.setContentsMargins(LEFT, 12, 0, 0)
        box.addWidget(self.toggle)
        box.addStretch(1)
        self._lay.addLayout(box)
        CoverRenderer.signals().ready.connect(self._covers_arrived)

    def _covers_arrived(self):
        for r in self._rows:
            r.update()

    def set_tracks(self, tracks: list):
        for r in self._rows:
            self._lay.removeWidget(r)
            r.hide()
            r.deleteLater()
        self._rows = []
        self._all = False
        for i, t in enumerate(tracks):
            CoverRenderer.prefetch(t)           # the small cover is also what the mini player and Continue card show
            row = _SongRow(i, t)
            row.clicked.connect(self.rowClicked)
            row.downloadRequested.connect(lambda tr: self.downloadRequested.emit([tr]))
            row.set_current(t.id == self._current)
            self._lay.insertWidget(i, row)
            self._rows.append(row)
        self._apply()

    def _toggle(self):
        self._all = not self._all
        self._apply()

    def _apply(self):
        for i, r in enumerate(self._rows):
            r.setVisible(self._all or self._limit is None or i < self._limit)
        self.toggle.setText("Show less" if self._all else "Show all")
        self.toggle.setFixedWidth(theme_text_width(self.toggle.text()) + 52)
        self.toggle.setVisible(self._limit is not None and len(self._rows) > self._limit)

    def set_current(self, track_id):
        self._current = track_id
        for r in self._rows:
            r.set_current(r.track.id == track_id)


# ---------------------------------------------------------------- carousels

class _HScroll(QScrollArea):
    """Sideways scroll area: the mouse wheel keeps scrolling the page (only a sideways wheel moves the row)."""

    def wheelEvent(self, e):
        if abs(e.angleDelta().x()) > abs(e.angleDelta().y()):
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - e.angleDelta().x())
            e.accept()
        else:
            e.ignore()


class _Arrow(QAbstractButton):
    def __init__(self, direction: int, parent=None):
        super().__init__(parent)
        self.direction = direction
        self.setFixedSize(36, 36)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else 0.35)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 51 if self.underMouse() and self.isEnabled() else 31))
        p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        c, d = self.width() / 2, self.direction
        path = QPainterPath()
        path.moveTo(c - 3 * d, c - 7)
        path.lineTo(c + 4 * d, c)
        path.lineTo(c - 3 * d, c + 7)
        pen = QPen(QColor(theme.TEXT), 2.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)


class Carousel(QWidget):
    """A heading with two arrows and one row of tiles that scrolls sideways."""
    itemClicked = Signal(dict)
    moreClicked = Signal()

    def __init__(self, title: str, circle: bool, parent=None):
        super().__init__(parent)
        self._circle = circle
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(LEFT, 0, 0, 0)
        self.heading = QLabel(title)
        self.heading.setFont(theme.font(24, QFont.Weight.Bold))
        self.heading.setStyleSheet(f"color:{theme.TEXT};")
        self.left, self.right = _Arrow(-1), _Arrow(1)
        self.more = CapsuleButton("More", "secondary")
        self.more.clicked.connect(self.moreClicked)
        self.more.hide()
        head.addWidget(self.heading)
        head.addStretch(1)
        head.addWidget(self.more)
        head.addSpacing(10)
        head.addWidget(self.left)
        head.addSpacing(6)
        head.addWidget(self.right)
        lay.addLayout(head)

        self.area = _HScroll()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QScrollArea.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self.area.setFixedHeight(TILE + 12 + 50 + 4)
        self.row = QWidget()
        self._rlay = QHBoxLayout(self.row)
        self._rlay.setContentsMargins(0, 0, 0, 0)
        self._rlay.setSpacing(GAP)
        self.area.setWidget(self.row)
        self.row.setAutoFillBackground(False)       # setWidget() turns it on: that was the grey panel behind the tiles
        self.area.viewport().setAutoFillBackground(False)
        lay.addWidget(self.area)

        self._anim = QPropertyAnimation(self.area.horizontalScrollBar(), b"value", self)
        self._anim.setDuration(280)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.left.clicked.connect(lambda: self._page(-1))
        self.right.clicked.connect(lambda: self._page(1))
        bar = self.area.horizontalScrollBar()
        bar.valueChanged.connect(self._update_arrows)
        bar.rangeChanged.connect(self._update_arrows)

    def set_items(self, items: list):
        while self._rlay.count():
            w = self._rlay.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        for it in items:
            t = Tile(it, TILE, self._circle)
            t.clicked.connect(self.itemClicked)
            self._rlay.addWidget(t)
        self._rlay.addStretch(1)
        self.area.horizontalScrollBar().setValue(0)
        self.setVisible(bool(items))
        self._update_arrows()

    def set_more(self, on: bool):
        self.more.setVisible(on)

    def _page(self, direction: int):
        bar = self.area.horizontalScrollBar()
        step = max(1, int(self.area.viewport().width() * 0.85))
        self._anim.stop()
        self._anim.setStartValue(bar.value())
        self._anim.setEndValue(max(bar.minimum(), min(bar.maximum(), bar.value() + direction * step)))
        self._anim.start()

    def _update_arrows(self, *_):
        bar = self.area.horizontalScrollBar()
        self.left.setEnabled(bar.value() > bar.minimum())
        self.right.setEnabled(bar.value() < bar.maximum())
        both = bar.maximum() > bar.minimum()
        self.left.setVisible(both)
        self.right.setVisible(both)


# ---------------------------------------------------------------- the profile

class ArtistProfile(QWidget):
    """One YouTube Music artist: banner, top songs, albums, singles, similar artists, about."""
    backClicked = Signal()
    playRequested = Signal(list, int)     # tracks, start index
    shuffleRequested = Signal(list)
    albumClicked = Signal(dict)
    artistClicked = Signal(dict)
    moreRequested = Signal(str)
    downloadRequested = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._more: dict = {}
        self.current_id = ""
        self.artist_name = ""
        self.loaded = False             # the data of current_id is on screen (nothing to load when it is opened again)
        self._thumb = ""
        self._songs: list = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        self.scroll = _scroll()
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, FADE_H)
        bl.setSpacing(30)

        self.hero = ArtistHero()
        self.hero.backClicked.connect(self.backClicked)
        self.hero.playClicked.connect(lambda: self._songs and self.playRequested.emit(self._songs, 0))
        self.hero.shuffleClicked.connect(lambda: self._songs and self.shuffleRequested.emit(self._songs))
        bl.addWidget(self.hero)

        self.status = QLabel("")
        self.status.setFont(theme.font(14))
        self.status.setStyleSheet(f"color:{theme.MUTED};")
        self.status.setContentsMargins(LEFT, 0, 0, 0)
        bl.addWidget(self.status)

        self.songs_head = self._heading("Top songs")
        self.top = TopSongs()
        self.top.rowClicked.connect(lambda i: self.playRequested.emit(self._songs, i))
        self.top.downloadRequested.connect(self.downloadRequested)
        self.albums = Carousel("Albums", False)
        self.singles = Carousel("Singles & EPs", False)
        self.related = Carousel("Fans might also like", True)
        self.albums.itemClicked.connect(self.albumClicked)
        self.singles.itemClicked.connect(self.albumClicked)
        self.related.itemClicked.connect(self.artistClicked)
        self.albums.moreClicked.connect(lambda: self.moreRequested.emit("albums"))
        self.singles.moreClicked.connect(lambda: self.moreRequested.emit("singles"))
        self.about_head = self._heading("About")
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setFont(theme.font(15))
        self.about.setStyleSheet(f"color:{theme.MUTED};")
        self.about.setContentsMargins(LEFT, 0, LEFT, 0)
        self.about.setMaximumWidth(900)
        self.about_box = QWidget()
        al = QVBoxLayout(self.about_box)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(10)
        al.addWidget(self.about_head)
        al.addWidget(self.about)

        songs_box = QWidget()
        sl = QVBoxLayout(songs_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(10)
        sl.addWidget(self.songs_head)
        sl.addWidget(self.top)
        self.songs_box = songs_box

        for w in (self.songs_box, self.albums, self.singles, self.related, self.about_box):
            bl.addWidget(w)
        bl.addStretch(1)
        self.scroll.setWidget(body)
        body.setAutoFillBackground(False)       # no grey panel: the window backdrop shows through
        self.scroll.viewport().setAutoFillBackground(False)
        lay.addWidget(self.scroll)
        self._fade = Crossfade(self.scroll, body)   # Loading... -> the artist cross-fades
        self._clear()

    @staticmethod
    def _heading(text: str) -> QLabel:
        lb = QLabel(text)
        lb.setFont(theme.font(24, QFont.Weight.Bold))
        lb.setStyleSheet(f"color:{theme.TEXT};")
        lb.setContentsMargins(LEFT, 0, 0, 0)
        return lb

    def _clear(self):
        self._songs = []
        self.top.set_tracks([])
        self._more = {}
        for c in (self.albums, self.singles, self.related):
            c.set_items([])
            c.set_more(False)
        for w in (self.songs_box, self.about_box):
            w.hide()
        self.hero.set_playable(False)

    def show_loading(self, artist: dict):
        """Opens the profile at once with what the search result already knows (the banner comes with the profile)."""
        self.current_id = artist.get("id", "")
        self.loaded = False
        self.artist_name = artist.get("name", "")
        self._thumb = artist.get("thumb", "")
        self._clear()
        self.hero.set_artist(artist.get("name", ""), artist.get("sub", ""), "", "")
        self.status.setText("Loading…")
        self.status.show()
        self.scroll.verticalScrollBar().setValue(0)

    def set_failed(self, message: str):
        self.loaded = False
        self.status.setText(message)
        self.status.show()

    def set_data(self, d: dict):
        self._fade.run(lambda: self._set_data(d))

    def _set_data(self, d: dict):
        self.current_id = d.get("id", self.current_id)
        self.loaded = True
        self.artist_name = d.get("name", "") or self.artist_name
        desc = d.get("description", "")
        self.hero.set_artist(d.get("name", ""), d.get("sub", ""), desc, d.get("banner") or d.get("thumb") or self._thumb)
        self._songs = list(d.get("songs", []))
        self.top.set_tracks(self._songs)
        self.albums.set_items(d.get("albums", []))
        self.singles.set_items(d.get("singles", []))
        self.related.set_items(d.get("related", []))
        self._more = {"albums": d.get("albums_more"), "singles": d.get("singles_more")}
        self.albums.set_more(bool(self._more["albums"]))
        self.singles.set_more(bool(self._more["singles"]))
        self.songs_box.setVisible(bool(self._songs))
        self.about.setText(desc)
        self.about_box.setVisible(bool(desc))
        self.hero.set_playable(bool(self._songs))
        something = bool(self._songs or d.get("albums") or d.get("singles") or d.get("related"))
        self.status.setText("" if something else "Nothing to show for this artist.")
        self.status.setVisible(not something)

    def more_of(self, kind: str):
        return self._more.get(kind)

    def update_songs(self, songs: list):
        """The top songs again, now all with their audio versions: the list keeps its \"Show all\" state."""
        self._songs = list(songs)
        was_all = self.top._all
        self.top.set_tracks(self._songs)
        if was_all:
            self.top._all = True
            self.top._apply()

    def set_current(self, track_id):
        self.top.set_current(track_id)


# ---------------------------------------------------------------- every album or single of an artist

class ReleasesView(QWidget):
    """All the albums (or singles) of one artist in a grid, opened with the More button of the profile."""
    backClicked = Signal()
    itemClicked = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.artist_id = ""
        self.kind = ""
        self.loaded = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        self.scroll = _scroll()
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, FADE_H)
        bl.setSpacing(24)

        back = CapsuleButton("\u2190  Back", "secondary")
        back.clicked.connect(self.backClicked)
        row = QHBoxLayout()
        row.setContentsMargins(LEFT, 0, LEFT, 0)
        row.addWidget(back)
        row.addStretch(1)
        bl.addLayout(row)

        head = QVBoxLayout()
        head.setContentsMargins(LEFT, 0, LEFT, 0)
        head.setSpacing(0)
        self.title = ElidedLabel("", 42, QFont.Weight.Bold)
        self.title.setFixedHeight(64)
        self.meta = ElidedLabel("", 16, color="#c9cde3")
        head.addWidget(self.title)
        head.addWidget(self.meta)
        bl.addLayout(head)

        self.status = QLabel("")
        self.status.setFont(theme.font(14))
        self.status.setStyleSheet(f"color:{theme.MUTED};")
        self.status.setContentsMargins(LEFT, 0, 0, 0)
        bl.addWidget(self.status)
        self.grid = TileGrid()
        bl.addWidget(self.grid)
        bl.addStretch(1)
        self.scroll.setWidget(body)
        body.setAutoFillBackground(False)
        self.scroll.viewport().setAutoFillBackground(False)
        lay.addWidget(self.scroll)
        self._fade = Crossfade(self.scroll, body)   # Loading... -> the releases cross-fades

    def show_loading(self, artist_id: str, kind: str, title: str, artist: str):
        self.artist_id, self.kind, self.loaded = artist_id, kind, False
        self.title.setText(title)
        self.meta.setText(artist)
        self.grid.set_tiles([])
        self.status.setText("Loading\u2026")
        self.status.show()
        self.scroll.verticalScrollBar().setValue(0)

    def set_items(self, items: list):
        self._fade.run(lambda: self._set_items(items))

    def _set_items(self, items: list):
        self.loaded = True
        tiles = []
        for it in items:
            t = Tile(it, TILE, False)
            t.clicked.connect(self.itemClicked)
            tiles.append(t)
        self.grid.set_tiles(tiles)
        self.status.setText("" if items else "Nothing found.")
        self.status.setVisible(not items)

    def set_failed(self, message: str):
        self.status.setText(message)
        self.status.show()


# ---------------------------------------------------------------- an album, inside the Artists tab

class AlbumView(QWidget):
    """The songs of one album (opened from an artist's profile): cover, title, Play / Shuffle and the song list."""
    backClicked = Signal()
    playRequested = Signal(list, int)
    shuffleRequested = Signal(list)
    downloadRequested = Signal(list)

    COVER_PX = 220

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_id = ""
        self.loaded = False
        self._thumb = ""
        self._tracks: list = []
        self._artist = self._sub = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        self.scroll = _scroll()
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(LEFT, 0, LEFT, FADE_H)
        bl.setSpacing(24)

        back = CapsuleButton("\u2190  Back", "secondary")
        back.clicked.connect(self.backClicked)
        row = QHBoxLayout()
        row.addWidget(back)
        row.addStretch(1)
        bl.addLayout(row)

        head = QHBoxLayout()
        head.setSpacing(30)
        self.cover = QLabel()
        self.cover.setFixedSize(self.COVER_PX, self.COVER_PX)
        head.addWidget(self.cover, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(0)
        kicker = QLabel("ALBUM")
        kicker.setFont(theme.font(13, QFont.Weight.Medium, 2.2))
        kicker.setStyleSheet("color:#aab6ee;")
        self.title = ElidedLabel("", 42, QFont.Weight.Bold)
        self.title.setFixedHeight(64)
        self.meta = ElidedLabel("", 16, color="#c9cde3")
        info.addStretch(1)
        info.addWidget(kicker)
        info.addWidget(self.title)
        info.addWidget(self.meta)
        info.addSpacing(16)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.play_btn = CapsuleButton("Play", "primary")
        self.shuffle_btn = CapsuleButton("Shuffle", "secondary")
        self.dl_btn = CapsuleButton("Download", "secondary")
        self.play_btn.clicked.connect(lambda: self._tracks and self.playRequested.emit(self._tracks, 0))
        self.shuffle_btn.clicked.connect(lambda: self._tracks and self.shuffleRequested.emit(self._tracks))
        self.dl_btn.clicked.connect(lambda: self._tracks and self.downloadRequested.emit(list(self._tracks)))
        btns.addWidget(self.play_btn)
        btns.addWidget(self.shuffle_btn)
        btns.addWidget(self.dl_btn)
        btns.addStretch(1)
        info.addLayout(btns)
        info.addStretch(1)
        head.addLayout(info, 1)
        bl.addLayout(head)

        self.status = QLabel("")
        self.status.setFont(theme.font(14))
        self.status.setStyleSheet(f"color:{theme.MUTED};")
        bl.addWidget(self.status)
        self.songs = TopSongs(limit=None)
        self.songs.rowClicked.connect(lambda i: self.playRequested.emit(self._tracks, i))
        self.songs.downloadRequested.connect(self.downloadRequested)
        bl.addWidget(self.songs)
        bl.addStretch(1)
        self.scroll.setWidget(body)
        body.setAutoFillBackground(False)       # setWidget() turns it on: no grey panel
        self.scroll.viewport().setAutoFillBackground(False)
        lay.addWidget(self.scroll)
        self._fade = Crossfade(self.scroll, body)   # Loading... -> the songs cross-fades
        RemoteImages.instance().ready.connect(self._refresh_cover)
        self._set_buttons(False)

    def _set_buttons(self, on: bool):
        self.play_btn.setEnabled(on)
        self.shuffle_btn.setEnabled(on)
        self.dl_btn.setEnabled(on)

    def _refresh_cover(self):
        px = RemoteImages.instance().pixmap(self._thumb, self.COVER_PX, 18)
        if px is not None:
            self.cover.setPixmap(px)

    def show_loading(self, album: dict, artist: str):
        self.current_id = album.get("id", "")
        self.loaded = False
        self._thumb = album.get("thumb", "")
        self._tracks = []
        self._artist, self._sub = artist, album.get("sub", "")
        self.songs.set_tracks([])
        self._set_buttons(False)
        self.cover.clear()
        self.title.setText(album.get("title", ""))
        self.meta.setText(" \u00b7 ".join(x for x in (artist, album.get("sub", "")) if x))
        self.status.setText("Loading\u2026")
        self.status.show()
        self.scroll.verticalScrollBar().setValue(0)
        self._refresh_cover()

    def set_failed(self, message: str):
        self.status.setText(message)
        self.status.show()

    def set_tracks(self, tracks: list):
        self._fade.run(lambda: self._set_tracks(tracks))

    def _set_tracks(self, tracks: list):
        self.loaded = True
        self._tracks = list(tracks)
        self.songs.set_tracks(self._tracks)
        self._set_buttons(bool(tracks))
        minutes = round(sum(t.duration for t in tracks) / 60)
        self.status.setText("" if tracks else "Nothing found.")
        self.status.setVisible(not tracks)
        if tracks:
            n = f"{len(tracks)} songs" + (f" \u00b7 {minutes} min" if minutes else "")
            self.meta.setText(" \u00b7 ".join(x for x in (self._artist, self._sub, n) if x))

    def set_current(self, track_id):
        self.songs.set_current(track_id)