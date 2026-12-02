import time
from math import sin

from PySide6.QtCore import (QAbstractListModel, QEasingCurve, QModelIndex, QRectF, QSize, Qt, QTimer, QVariantAnimation,
                            Signal)
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from ui.rendering.cover_renderer import CoverRenderer
from ui import theme
from ui.pages.now_playing import audio_info
from ui.pages.now_playing.lyrics import LyricsView
from ui.components.smooth_scroll import SmoothListView
from ui.components.common import Card
from ui.components.fade_stack import FadeStack
from ui.components.segmented import SegmentedTabs

_SCROLL_STYLE = """
QListView{background:transparent;border:none;outline:none;}
QScrollBar:vertical{background:transparent;width:8px;margin:0;}
QScrollBar::handle:vertical{background:rgba(255,255,255,0.18);border-radius:4px;min-height:30px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}
"""


def _caps(text: str, color: str = theme.DIM) -> QLabel:
    lab = QLabel(text)
    lab.setFont(theme.font(11, QFont.Weight.Medium, 1.6))
    lab.setStyleSheet(f"color:{color};")
    return lab


ROW_H = 62  # 60 px row + 2 px gap


class QueueModel(QAbstractListModel):
    """The whole queue as a list model, so thousands of tracks cost nothing (rows are only painted when visible)."""
    TrackRole = Qt.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._immersive = False
        self._tracks: list = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._tracks)

    def data(self, index, role=Qt.DisplayRole):
        if role == self.TrackRole and index.isValid():
            return self._tracks[index.row()]
        return None

    def set_tracks(self, tracks):
        self.beginResetModel()
        self._tracks = list(tracks)
        self.endResetModel()


class QueueDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_row = -1
        self.playing = False

    def sizeHint(self, opt, index):
        return QSize(opt.rect.width(), ROW_H)

    def paint(self, p, opt, index):
        track = index.data(QueueModel.TrackRole)
        current = index.row() == self.current_row
        r = opt.rect.adjusted(0, 1, 0, -1)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if not current and (opt.state & QStyle.StateFlag.State_MouseOver):   # the current row's capsule is _CapsuleList's
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 16))
            p.drawRoundedRect(QRectF(r), 14, 14)
        p.drawPixmap(r.x() + 8, r.y() + 8, CoverRenderer.pixmap(track, 44, 10))
        if current:
            self._paint_equalizer(p, QRectF(r.x() + 8, r.y() + 8, 44, 44))
        right = r.right() - 14
        p.setFont(theme.font(12))
        p.setPen(QColor(theme.DIM))
        dur = theme.fmt_time(track.duration * 1000)
        dw = p.fontMetrics().horizontalAdvance(dur)
        p.drawText(QRectF(right - dw, r.y(), dw, r.height()), Qt.AlignRight | Qt.AlignVCenter, dur)
        tw = int(right - dw - 12 - 64)
        p.setFont(theme.font(14, QFont.Weight.DemiBold if current else QFont.Weight.Medium))
        p.setPen(QColor(theme.ACCENT if current else theme.TEXT))
        p.drawText(QRectF(r.x() + 64, r.y() + 9, tw, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(track.title, Qt.ElideRight, tw))
        p.setFont(theme.font(12))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(r.x() + 64, r.y() + 31, tw, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(track.artist, Qt.ElideRight, tw))
        p.restore()


    def _paint_equalizer(self, p: QPainter, cover: QRectF):
        """Dark veil over the cover of the current song with three bars that dance while it plays."""
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(8, 8, 16, 150))
        p.drawRoundedRect(cover, 10, 10)
        now = time.monotonic()
        p.setBrush(theme.accent_color(255))
        for k, (speed, shift) in enumerate(((7.0, 0.0), (9.5, 1.7), (8.2, 3.1))):
            level = 0.55 + 0.45 * sin(now * speed + shift) if self.playing else 0.22
            bh = 6 + 18 * level
            x = cover.center().x() - 10 + k * 8
            p.drawRoundedRect(QRectF(x, cover.center().y() + 12 - bh, 4, bh), 2, 2)


class _CapsuleList(SmoothListView):
    """The queue list. The capsule behind the current song is painted here, under the rows, so that it can glide from
    one song to the next (like the highlight of the Tracks / Lyrics / Info tabs)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._row = -1.0       # where the capsule is, in rows (fractional while it glides)
        self._target = -1
        self._anim = QVariantAnimation(self, duration=360)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._set_row)

    def _set_row(self, v):
        self._row = float(v)
        self.viewport().update()

    def move_capsule(self, row: int, animate: bool):
        if row == self._target:
            return
        self._target = row
        self._anim.stop()
        if row < 0 or not animate or self._row < 0:
            self._row = float(row)
            self.viewport().update()
            return
        self._anim.setStartValue(self._row)
        self._anim.setEndValue(float(row))
        self._anim.start()

    def paintEvent(self, e):
        if self._row >= 0:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing)
            y = self._row * ROW_H - self.verticalScrollBar().value() + 1
            p.setPen(Qt.NoPen)
            p.setBrush(theme.accent_color(40))
            p.drawRoundedRect(QRectF(0, y, self.viewport().width(), ROW_H - 2), 14, 14)
            p.end()
        super().paintEvent(e)


class QueueView(QWidget):
    """Every track in the queue (already played ones included), scrollable, with the current one highlighted."""
    playIndex = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.head = _caps("TRACKS")
        lay.addWidget(self.head)

        self._ids: tuple = ()
        self._index = -1
        self.model = QueueModel(self)
        self.view = _CapsuleList()  # same wheel glide as the Library song list
        self.view.setModel(self.model)
        self.delegate = QueueDelegate(self.view)
        self.view.setItemDelegate(self.delegate)
        self.view.setUniformItemSizes(True)
        self.view.setMouseTracking(True)
        self.view.setSelectionMode(QAbstractItemView.NoSelection)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setStyleSheet(_SCROLL_STYLE)
        self.view.clicked.connect(lambda i: self.playIndex.emit(i.row()))
        lay.addWidget(self.view, 1)
        self._eq_timer = QTimer(self, interval=60)   # repaints the dancing bars of the current song
        self._eq_timer.timeout.connect(self._tick_eq)
        CoverRenderer.signals().ready.connect(self._on_cover_ready)

    def set_playing(self, playing: bool):
        self.delegate.playing = playing
        self._sync_eq()
        self.view.viewport().update()

    def _sync_eq(self):
        if self.delegate.playing and self.isVisible():
            self._eq_timer.start()
        else:
            self._eq_timer.stop()

    def _tick_eq(self):
        if self._index >= 0 and self._current_visible():
            self.view.viewport().update()

    def _on_cover_ready(self):
        if self.isVisible():
            self.view.viewport().update()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._sync_eq()

    def set_queue(self, queue, index: int):
        self._index = index
        self.delegate.current_row = index
        if index < 0 or not queue:
            self.head.setText("QUEUE IS EMPTY")
        else:
            self.head.setText(f"TRACKS · {len(queue)} SONGS")
        if queue:
            cur = max(0, index)
            start = max(0, cur - 8)
            end = min(len(queue), cur + 32)
            for t in queue[cur:end]:
                CoverRenderer.prefetch(t)
            for t in queue[start:cur]:
                CoverRenderer.prefetch(t)
        ids = tuple(t.id for t in queue)
        if ids != self._ids:  # a different queue (new list, shuffle): rebuild and show the current track
            self._ids = ids
            self.model.set_tracks(queue)
            self.view.move_capsule(index, animate=False)
            QTimer.singleShot(0, lambda: self._center_current(animate=False))
        else:  # same queue, another track: the capsule glides to it, and the list follows when it is out of view
            self.view.move_capsule(index, animate=self.isVisible())
            self.view.viewport().update()
            if not self._current_visible():
                self._center_current(animate=self.isVisible())

    def _current_visible(self) -> bool:
        top = self._index * ROW_H - self.view.verticalScrollBar().value()
        return self._index < 0 or (0 <= top and top + ROW_H <= self.view.viewport().height())

    def _center_current(self, animate: bool):
        if self._index < 0:
            return
        self.view.doItemsLayout()  # make sure the scroll range is up to date
        bar = self.view.verticalScrollBar()
        target = self._index * ROW_H - (self.view.viewport().height() - ROW_H) // 2
        if animate:
            self.view.scroll_to(target)
        else:
            self.view._glide.stop()
            bar.setValue(max(bar.minimum(), min(bar.maximum(), target)))

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_eq()
        QTimer.singleShot(0, lambda: self._center_current(animate=False))  # sizes are final once shown


class InfoView(QWidget):
    FIELDS = ("TITLE", "ARTIST", "ALBUM", "FORMAT", "LENGTH", "YEAR", "FILE")

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(2)
        self._values: dict[str, QLabel] = {}
        for name in self.FIELDS:
            lay.addWidget(_caps(name))
            val = QLabel("–")
            val.setFont(theme.font(14))
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            val.setStyleSheet(f"color:{theme.TEXT};padding-bottom:10px;")
            self._values[name] = val
            lay.addWidget(val)
        lay.addStretch(1)

    def set_track(self, t):
        vals = {"TITLE": t.title, "ARTIST": t.artist, "ALBUM": t.album, "FORMAT": audio_info.quality(t),
                "LENGTH": theme.fmt_time(t.duration * 1000), "YEAR": str(t.year) if t.year else "", "FILE": "YouTube Music" if t.path.startswith("ytm://") else t.path}
        for k, v in vals.items():
            self._values[k].setText(v if k == "YEAR" else (v or "–"))  # no release year: left empty


class SidePanel(Card):
    """Right panel: Tracks / Lyrics / Info."""
    seekMs = Signal(int)
    playIndex = Signal(int)
    tabChanged = Signal(int)  # only when the user picks a tab, not when it is set from code
    TAB_QUEUE, TAB_LYRICS, TAB_INFO = 0, 1, 2
    radius = 18

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 16)
        lay.setSpacing(14)

        self.seg = SegmentedTabs(("Up Next", "Lyrics", "Info"), height=34)
        lay.addWidget(self.seg)

        self.queue, self.lyrics, self.info = QueueView(), LyricsView(), InfoView()
        self.stack = FadeStack()
        for w in (self.queue, self.lyrics, self.info):
            self.stack.addWidget(w)
        lay.addWidget(self.stack, 1)

        self.seg.idClicked.connect(self.stack.fade_to)  # tabs cross-fade
        self.seg.idClicked.connect(self.tabChanged)
        self.queue.playIndex.connect(self.playIndex)
        self.lyrics.seekRequested.connect(self.seekMs)
        self.set_tab(self.TAB_QUEUE)  # default tab: Tracks

    def set_immersive(self, on: bool):
        self._immersive = bool(on)
        self.seg.setVisible(not self._immersive)
        self.queue.head.setVisible(not self._immersive)
        self.update()

    def paintEvent(self, e):
        if self._immersive:
            return
        super().paintEvent(e)

    def set_tab(self, i: int):
        self.seg.set_current(i)  # from code: the highlight jumps, it only glides when the user clicks
        self.stack.setCurrentIndex(i)

    def set_track(self, t):
        self._lyrics_track = t
        self.lyrics.set_lines(audio_info.load_lyrics(t.path, t.title, t.artist))
        self.info.set_track(t)

    def set_remote_lyrics(self, path: str, lines: list):
        """Lyrics that arrived from the internet (YouTube Music songs): shown if that song is still on screen."""
        t = getattr(self, "_lyrics_track", None)
        if t is not None and t.path == path:
            self.lyrics.set_lines(lines)

    def reload_lyrics(self):
        """The lyrics folders changed: look again for the lyrics of the song on screen."""
        t = getattr(self, "_lyrics_track", None)
        if t is not None and not t.path.startswith("ytm://"):
            self.lyrics.set_lines(audio_info.load_lyrics(t.path, t.title, t.artist))

    def set_queue(self, queue, index: int):
        self.queue.set_queue(queue, index)

    def set_playing(self, playing: bool):
        self.queue.set_playing(playing)

    def set_position(self, ms: int):
        self.lyrics.set_position(ms)