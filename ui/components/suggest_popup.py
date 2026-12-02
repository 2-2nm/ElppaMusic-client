from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ui import theme
from ui.icons import draw_icon
from ui.rendering.cover_renderer import CoverRenderer

WORD_H = 38     # height of a suggested word
SONG_H = 56     # height of a suggested song
PAD_Y = 8
COVER_PX = 40
GAP = 8         # space around the divider between the words and the songs


class SuggestPopup(QWidget):
    """The drop-down under the YouTube Music search box: suggested words (like the web) and the top songs for what
    is typed so far. It is a plain child widget that never takes the keyboard focus, so typing goes on in the box;
    the page moves the selection with step() and runs it with activate_selected()."""
    wordChosen = Signal(str)
    songChosen = Signal(object)     # Track

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.query = ""
        self.words: list[str] = []
        self.songs: list = []
        self._sel = -1          # row moved to with the keyboard
        self._hover = -1        # row under the mouse
        self.hide()

    # ---- content ----
    def clear(self):
        self.words, self.songs, self._sel, self._hover = [], [], -1, -1
        self.query = ""

    def has_items(self) -> bool:
        return bool(self.words or self.songs)

    def set_items(self, query: str, words: list | None = None, songs: list | None = None):
        """Replaces the words and / or the songs (None keeps what is shown). The selected row stays selected when
        it is still there."""
        keep = self._selected()
        if query != self.query:     # results of another text: start again
            self.words, self.songs, keep = [], [], None
            self.query = query
        if words is not None:
            self.words = list(words)
        if songs is not None:
            self.songs = list(songs)
        self._sel = -1
        self._hover = -1
        if keep:
            for i, (kind, data, _r) in enumerate(self._rows()):
                if kind == keep[0] and (data == keep[1] if kind == "word" else data.id == keep[1].id):
                    self._sel = i
                    break
        self.setFixedHeight(self._height())
        self.update()

    # ---- layout ----
    def _height(self) -> int:
        h = PAD_Y * 2 + len(self.words) * WORD_H + len(self.songs) * SONG_H
        if self.words and self.songs:
            h += 1 + GAP * 2
        return max(h, 1)

    def _rows(self) -> list:
        """[(kind, data, rect)] for every row, top to bottom."""
        out, y, w = [], PAD_Y, self.width()
        for word in self.words:
            out.append(("word", word, QRect(0, y, w, WORD_H)))
            y += WORD_H
        if self.words and self.songs:
            y += 1 + GAP * 2
        for t in self.songs:
            out.append(("song", t, QRect(0, y, w, SONG_H)))
            y += SONG_H
        return out

    def _selected(self):
        rows = self._rows()
        return (rows[self._sel][0], rows[self._sel][1]) if 0 <= self._sel < len(rows) else None

    # ---- keyboard / mouse ----
    def step(self, delta: int):
        """Moves the selection down (+1) or up (-1); going up from the first row selects nothing."""
        n = len(self._rows())
        if not n:
            return
        self._sel = max(-1, min(n - 1, self._sel + delta)) if self._sel >= 0 or delta > 0 else -1
        self.update()

    def activate_selected(self) -> bool:
        """Runs the row selected with the keyboard; False when there is none (the Enter then searches the text)."""
        sel = self._selected()
        if not sel:
            return False
        self._choose(*sel)
        return True

    def _choose(self, kind: str, data):
        if kind == "word":
            self.wordChosen.emit(data)
        else:
            self.songChosen.emit(data)

    def _index_at(self, pos: QPoint) -> int:
        for i, (_k, _d, r) in enumerate(self._rows()):
            if r.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position().toPoint())
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        i = self._index_at(e.position().toPoint())
        rows = self._rows()
        if 0 <= i < len(rows):
            self._choose(rows[i][0], rows[i][1])

    # ---- painting ----
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(QColor(18, 19, 28, 246))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)

        rows = self._rows()
        for i, (kind, data, r) in enumerate(rows):
            if i == self._sel or i == self._hover:
                p.setPen(Qt.NoPen)
                p.setBrush(theme.accent_color(46) if i == self._sel else QColor(255, 255, 255, 16))
                p.drawRoundedRect(QRectF(r).adjusted(6, 0, -6, 0), 10, 10)
            if kind == "word":
                self._paint_word(p, data, r)
            else:
                self._paint_song(p, data, r)

        if self.words and self.songs:   # thin divider between the words and the songs
            y = PAD_Y + len(self.words) * WORD_H + GAP
            p.setPen(QPen(QColor(255, 255, 255, 22), 1))
            p.drawLine(16, y, self.width() - 16, y)

    def _paint_word(self, p: QPainter, word: str, r: QRect):
        draw_icon(p, "search", QRectF(r.x() + 18, r.y() + (r.height() - 16) / 2, 16, 16), theme.MUTED)
        x, avail = r.x() + 46, r.width() - 46 - 18
        q = self.query
        # the part that was typed is dimmer, the completion the suggestion adds is bold (like the web)
        if q and word.lower().startswith(q.lower()):
            head, tail = word[:len(q)], word[len(q):]
        else:
            head, tail = "", word
        normal, bold = theme.font(14), theme.font(14, QFont.Weight.Bold)
        base = r.y() + (r.height() + QFontMetrics(normal).ascent() - QFontMetrics(normal).descent()) // 2
        p.setFont(normal)
        p.setPen(QColor(theme.MUTED))
        p.drawText(x, base, head)
        x += QFontMetrics(normal).horizontalAdvance(head)
        p.setFont(bold)
        p.setPen(QColor(theme.TEXT))
        fm = QFontMetrics(bold)
        p.drawText(x, base, fm.elidedText(tail, Qt.ElideRight, max(0, avail - (x - r.x() - 46))))

    def _paint_song(self, p: QPainter, t, r: QRect):
        cy = r.y() + (r.height() - COVER_PX) // 2
        p.drawPixmap(r.x() + 16, cy, CoverRenderer.pixmap_async(t, COVER_PX, 8))
        x, avail = r.x() + 16 + COVER_PX + 12, r.width() - (16 + COVER_PX + 12) - 18
        title_f, sub_f = theme.font(14, QFont.Weight.Medium), theme.font(12)
        p.setFont(title_f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRect(x, r.y() + 8, avail, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(title_f).elidedText(t.title, Qt.ElideRight, avail))
        p.setFont(sub_f)
        p.setPen(QColor(theme.MUTED))
        sub = " \u00b7 ".join(s for s in (t.artist, t.album) if s)
        p.drawText(QRect(x, r.y() + 29, avail, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(sub_f).elidedText(sub, Qt.ElideRight, avail))
