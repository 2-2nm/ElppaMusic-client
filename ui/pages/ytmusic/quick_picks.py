"""The Quick picks tab of the YT Music page: songs in a shelf of four rows that runs sideways, like the shelf on the
YouTube Music home page. Up to three columns (12 songs) are visible (the list runs down a column, then goes on in
the next one), the rest is to the right: a bar under the rows can be dragged, the arrows move one screenful, and a
sideways wheel / touchpad swipe scrolls. A click plays that song (with its radio), "Play all" plays the whole list and
Refresh asks for a new list."""
import math

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget

from ui import theme
from ui.pages.ytmusic.artist_profile import LEFT, _Arrow
from ui.rendering.cover_renderer import CoverRenderer
from ui.shell.header import CapsuleButton

ROWS = 4                # songs under each other (the list runs down a column, then goes on in the next one)
ROW_H = 64
ROW_GAP = 4
COL_GAP = 28
MIN_COL_W = 400         # narrowest column: more columns appear as the window gets wider ...
CONTENT_MAX = 1400      # widest the heading + shelf block gets; it is centred in the page (3 columns of about 450 px)
MAX_COLS = 3            # ... up to this many (3 x 4 rows = 12 songs on screen, the rest is to the right)
COVER = 48
SLIDE_MS = 320          # one screenful with the arrows
SB_H = 22               # room under the rows for the scroll bar
SB_THICK = 6            # thickness of the bar


def columns_for(width: int) -> int:
    """How many columns are shown at once for this width (at most MAX_COLS: wider windows get wider columns)."""
    return max(1, min(MAX_COLS, (width + COL_GAP) // (MIN_COL_W + COL_GAP)))


class _Grid(QWidget):
    clicked = Signal(int)               # index of the song
    downloadRequested = Signal(object)  # Track
    scrolled = Signal(float, float)     # how far it is scrolled (px), and the furthest it can go

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tracks: list = []
        self._offset = 0.0              # px scrolled to the right
        self._cols = 1                  # columns visible at once
        self._last_step = 1.0           # column step at the last layout (keeps the position when the window is resized)
        self._hover = -1
        self._current = None            # id of the song that is playing
        self._drag = None               # px between the left edge of the bar thumb and the mouse while it is dragged
        self._sb_hover = False
        self.setFixedHeight(self._rows_h() + SB_H)
        self.setMouseTracking(True)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(SLIDE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: self._set_offset(float(v)))
        self._repaint = QTimer(self, singleShot=True, interval=60)  # covers arrive one by one: repaint in batches
        self._repaint.timeout.connect(self.update)
        CoverRenderer.signals().ready.connect(self._repaint.start)

    # ---- geometry ----
    @staticmethod
    def _rows_h() -> int:
        return ROWS * ROW_H + (ROWS - 1) * ROW_GAP

    def _total_cols(self) -> int:
        return max(1, math.ceil(len(self._tracks) / ROWS))

    def _col_w(self) -> float:
        return (self.width() - (self._cols - 1) * COL_GAP) / self._cols

    def _step(self) -> float:
        return self._col_w() + COL_GAP

    def _max_offset(self) -> float:
        return max(0.0, self._total_cols() * self._step() - COL_GAP - self.width())

    def _thumb(self):
        """The draggable part of the bar (None when everything is visible)."""
        mx, w = self._max_offset(), self.width()
        if mx <= 0.5 or w <= 0:
            return None
        tw = max(48.0, w * w / (w + mx))
        y = self._rows_h() + (SB_H - SB_THICK) / 2 + 2
        return QRectF((w - tw) * (self._offset / mx), y, tw, SB_THICK)

    # ---- state ----
    def set_tracks(self, tracks: list, keep_page: bool = False):
        self._anim.stop()
        self._tracks = list(tracks)
        self._offset = min(self._offset if keep_page else 0.0, self._max_offset())
        self._hover = -1
        self.update()
        self.scrolled.emit(self._offset, self._max_offset())

    def set_current(self, track_id):
        if track_id != self._current:
            self._current = track_id
            self.update()

    def _set_offset(self, value: float):
        value = max(0.0, min(self._max_offset(), value))
        if value != self._offset:
            self._offset = value
            self._hover = -1
            self.update()
            self.scrolled.emit(value, self._max_offset())

    def turn(self, direction: int):
        """Scroll one screenful (as many columns as are visible) to the left (-1) or to the right (1)."""
        st = self._step()
        first = round(self._offset / st)
        target = max(0.0, min(self._max_offset(), (first + direction * self._cols) * st))
        if abs(target - self._offset) < 1:
            return
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(target)
        self._anim.start()

    def _index_at(self, x: float, y: float) -> int:
        if y >= self._rows_h():
            return -1
        st, cw = self._step(), self._col_w()
        ax = x + self._offset
        col, row = int(ax // st), int(y // (ROW_H + ROW_GAP))
        if not (0 <= row < ROWS) or ax - col * st > cw or y - row * (ROW_H + ROW_GAP) > ROW_H:   # in a gap
            return -1
        i = col * ROWS + row
        return i if 0 <= i < len(self._tracks) else -1

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._anim.stop()
        frac = self._offset / self._last_step       # keep the first column that is visible where it is
        self._cols = columns_for(self.width())
        self._last_step = max(1.0, self._step())
        self._offset = max(0.0, min(self._max_offset(), frac * self._last_step))
        self.update()
        self.scrolled.emit(self._offset, self._max_offset())

    # ---- painting ----
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        st, cw, n = self._step(), self._col_w(), len(self._tracks)
        first = max(0, int(self._offset // st))
        last = min(self._total_cols() - 1, int((self._offset + self.width()) // st))
        p.save()
        p.translate(-self._offset, 0)
        for col in range(first, last + 1):
            for row in range(ROWS):
                i = col * ROWS + row
                if i < n:
                    self._paint_cell(p, i, QRectF(col * st, row * (ROW_H + ROW_GAP), cw, ROW_H))
        p.restore()
        th = self._thumb()
        if th is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 22))
            p.drawRoundedRect(QRectF(0, th.y(), self.width(), SB_THICK), SB_THICK / 2, SB_THICK / 2)
            p.setBrush(QColor(255, 255, 255, 150 if (self._drag is not None or self._sb_hover) else 90))
            p.drawRoundedRect(th, SB_THICK / 2, SB_THICK / 2)

    def _paint_cell(self, p: QPainter, i: int, r: QRectF):
        track = self._tracks[i]
        current = self._current is not None and track.id == self._current
        if current or i == self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.accent_color(44) if current else QColor(255, 255, 255, 16))
            p.drawRoundedRect(r, 8, 8)
        else:
            p.setPen(QColor(255, 255, 255, 12))
            p.drawLine(int(r.x() + 72), int(r.bottom()), int(r.right() - 8), int(r.bottom()))
        cover = QRectF(r.x() + 8, r.y() + (ROW_H - COVER) / 2, COVER, COVER)
        p.drawPixmap(cover.topLeft(), CoverRenderer.pixmap(track, COVER, 6))
        accent = QColor(theme.ACCENT)
        if current:                             # three little equalizer bars over a dimmed cover
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 130))
            p.drawRoundedRect(cover, 8, 8)
            p.setBrush(accent)
            for k, h in enumerate((10, 18, 13)):
                p.drawRoundedRect(QRectF(cover.center().x() - 9 + k * 7, cover.center().y() - h / 2, 3.5, h), 1.7, 1.7)
        x = cover.right() + 16
        w = r.right() - x - 10
        title_f, sub_f = theme.font(16, QFont.Weight.Medium), theme.font(14)
        p.setFont(title_f)
        p.setPen(accent if current else QColor(theme.TEXT))
        p.drawText(QRectF(x, r.y() + 10, w, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(title_f).elidedText(track.title, Qt.ElideRight, int(w)))
        sub = "  \u2022  ".join(s for s in (track.artist, track.album) if s)
        p.setFont(sub_f)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(x, r.y() + 33, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(sub_f).elidedText(sub, Qt.ElideRight, int(w)))

    # ---- mouse ----
    def mousePressEvent(self, e):
        th = self._thumb()
        if e.button() == Qt.LeftButton and th is not None and e.position().y() >= self._rows_h():
            x = e.position().x()
            if th.left() <= x <= th.right():
                self._anim.stop()
                self._drag = x - th.left()
            else:                                   # a click on the bar beside the thumb: one screenful that way
                self.turn(1 if x > th.right() else -1)
            self.update()
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            th = self._thumb()
            travel = self.width() - th.width() if th is not None else 0
            if travel > 0:
                self._set_offset((e.position().x() - self._drag) / travel * self._max_offset())
            return
        sb = self._thumb() is not None and e.position().y() >= self._rows_h()
        if sb != self._sb_hover:
            self._sb_hover = sb
            self.update()
        i = self._index_at(e.position().x(), e.position().y())
        if i != self._hover:
            self._hover = i
            self.update()
        self.setCursor(Qt.PointingHandCursor if i >= 0 else Qt.ArrowCursor)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        if self._hover != -1 or self._sb_hover:
            self._hover, self._sb_hover = -1, False
            self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.update()
            return
        if e.button() == Qt.LeftButton:
            i = self._index_at(e.position().x(), e.position().y())
            if i >= 0:
                self.clicked.emit(i)

    def contextMenuEvent(self, e):
        i = self._index_at(e.pos().x(), e.pos().y())
        if i < 0 or i >= len(self._tracks):
            return
        track = self._tracks[i]
        menu = QMenu(self)
        play_act = menu.addAction("Play")
        dl_act = menu.addAction("Download (metadata + lyrics)")
        chosen = menu.exec(e.globalPos())
        if chosen is play_act:
            self.clicked.emit(i)
        elif chosen is dl_act:
            self.downloadRequested.emit(track)

    def wheelEvent(self, e):
        """A sideways wheel (or touchpad swipe, or Shift + wheel) scrolls the shelf; the normal wheel is left to the page."""
        dx, dy = e.angleDelta().x(), e.angleDelta().y()
        d = dx if abs(dx) > abs(dy) else (dy if e.modifiers() & Qt.ShiftModifier else 0)
        if d and self._max_offset() > 0:
            self._anim.stop()
            self._set_offset(self._offset - d)
            e.accept()
        else:
            e.ignore()


class QuickPicksView(QWidget):
    """Heading with Refresh / Play all / the scroll arrows, and the shelf of songs under it."""
    playRequested = Signal(list, int)   # tracks, start index (the Play button: the whole list in order)
    songClicked = Signal(object)        # a Track clicked in the grid: it plays with its radio, like YouTube Music
    refreshRequested = Signal()
    downloadRequested = Signal(object)  # Track

    def __init__(self, parent=None, heading_px: int = 30):
        super().__init__(parent)
        self._tracks: list = []
        self._busy = False              # a new list was asked for and has not arrived
        # the heading, the buttons and the shelf form one block with a largest width, centred in the page: a wide window
        # gets calm margins on both sides instead of a shelf that touches the edges (a narrow one still uses its width)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(LEFT, 14, LEFT, 0)
        outer.setSpacing(0)
        self.body = QWidget()
        self.body.setMaximumWidth(CONTENT_MAX)
        outer.addStretch(1)
        outer.addWidget(self.body, 100, Qt.AlignTop)
        outer.addStretch(1)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(18)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("Quick picks")
        title.setFont(theme.font(heading_px, QFont.Weight.Bold))
        title.setStyleSheet(f"color:{theme.TEXT};")
        head.addWidget(title, 0, Qt.AlignVCenter)
        head.addSpacing(10)
        self.status = QLabel("")
        self.status.setFont(theme.font(14))
        self.status.setStyleSheet(f"color:{theme.MUTED};")
        head.addWidget(self.status, 1, Qt.AlignVCenter)
        self.refresh_btn = CapsuleButton("Refresh", "secondary", height=34, radius=9)
        self.play_btn = CapsuleButton("Play all", "accent", height=34, radius=9)
        self.prev = _Arrow(-1)
        self.next = _Arrow(1)
        for w in (self.refresh_btn, self.play_btn):
            head.addWidget(w)
        head.addSpacing(6)
        head.addWidget(self.prev)
        head.addWidget(self.next)
        lay.addLayout(head)

        self.grid = _Grid()
        lay.addWidget(self.grid)
        lay.addStretch(1)

        self.message = QLabel("", self)         # "Loading ..." / an error, over the empty grid
        self.message.setFont(theme.font(14))
        self.message.setStyleSheet(f"color:{theme.MUTED};")
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._flash_timer = QTimer(self, singleShot=True)
        self._flash_timer.timeout.connect(lambda: self.status.setText(""))

        self.grid.clicked.connect(lambda i: 0 <= i < len(self._tracks) and self.songClicked.emit(self._tracks[i]))
        self.grid.downloadRequested.connect(self.downloadRequested)
        self.grid.scrolled.connect(self._on_scroll)
        self.prev.clicked.connect(lambda *_: self.grid.turn(-1))
        self.next.clicked.connect(lambda *_: self.grid.turn(1))
        self.play_btn.clicked.connect(lambda *_: self._tracks and self.playRequested.emit(self._tracks, 0))
        self.refresh_btn.clicked.connect(self._refresh_clicked)
        self._on_scroll(0.0, 0.0)
        self._sync()

    # ---- what the page tells the view ----
    def has_tracks(self) -> bool:
        return bool(self._tracks)

    def set_loading(self):
        if not self._tracks:
            self._message("Loading Quick picks\u2026")

    def set_tracks(self, tracks: list):
        """A new list. The same songs again (the page was shown again) change nothing, the scroll position stays where it is."""
        was_busy = self._set_busy(False)
        if tracks and [t.path for t in tracks] == [t.path for t in self._tracks]:
            if was_busy:
                self._flash("No new picks right now.")
            return
        self._tracks = list(tracks)
        self.grid.set_tracks(self._tracks)
        self._message("" if tracks else "Nothing here yet.")
        self.status.setText("")
        self._sync()

    def set_updated(self, tracks: list):
        """The same songs again with more details (the release years): the scroll position stays where it is."""
        self._tracks = list(tracks)
        self.grid.set_tracks(self._tracks, keep_page=True)

    def set_error(self, message: str):
        self._set_busy(False)
        if self._tracks:
            self._flash(message, 7000)      # keep the list that is there
        else:
            self._message(message)

    def set_current(self, track_id):
        self.grid.set_current(track_id)

    # ---- inside ----
    def _refresh_clicked(self, *_):
        if self._busy:
            return
        self._set_busy(True)
        self.status.setText("Refreshing\u2026")
        self.refreshRequested.emit()

    def _set_busy(self, on: bool) -> bool:
        """Returns whether it was busy before."""
        was = self._busy
        if was != on:
            self._busy = on
            self._flash_timer.stop()
            if not on:
                self.status.setText("")
            self.refresh_btn.setEnabled(not on)
        return was

    def _flash(self, text: str, ms: int = 5000):
        self.status.setText(text)
        self._flash_timer.start(ms)

    def _on_scroll(self, offset: float, maximum: float):
        self.prev.setVisible(maximum > 0.5)
        self.next.setVisible(maximum > 0.5)
        self.prev.setEnabled(offset > 0.5)
        self.next.setEnabled(offset < maximum - 0.5)

    def _sync(self):
        self.play_btn.setEnabled(bool(self._tracks))

    def _message(self, text: str):
        self.message.setText(text)
        self.message.setVisible(bool(text))
        self._place()

    def _place(self):
        self.message.adjustSize()
        self.message.move((self.width() - self.message.width()) // 2, 190)
        self.message.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place()