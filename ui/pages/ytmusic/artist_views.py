from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QGridLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ui import theme
from ui.components.remote_image import RemoteImages
from ui.components.smooth_scroll import SmoothScrollArea
from ui.components.song_list import FADE_H

GAP = 18


def _scroll() -> SmoothScrollArea:
    sc = SmoothScrollArea()
    sc.setWidgetResizable(True)
    sc.setFrameShape(QScrollArea.NoFrame)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sc.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sc.setStyleSheet("QScrollArea{background:transparent;border:none;}")
    return sc


class Tile(QWidget):
    """A picture with a title and a line of text under it: an artist (round) or an album (rounded square)."""
    clicked = Signal(dict)
    hovered = Signal(dict)

    def __init__(self, item: dict, size: int, circle: bool, parent=None):
        super().__init__(parent)
        self.item, self.size, self.circle = item, size, circle
        self.setFixedSize(size + 24, size + 12 + 50)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        RemoteImages.instance().ready.connect(self.update)

    def enterEvent(self, e):
        super().enterEvent(e)
        self.hovered.emit(self.item)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 14))
            p.drawRoundedRect(QRectF(self.rect()), 16, 16)
        s = self.size
        r = QRectF(12, 8, s, s)
        px = RemoteImages.instance().pixmap(self.item.get("thumb", ""), s, s // 2 if self.circle else 14)
        if px is not None:
            p.drawPixmap(r.topLeft(), px)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 18))
            p.drawRoundedRect(r, s / 2 if self.circle else 14, s / 2 if self.circle else 14)
        align = Qt.AlignHCenter if self.circle else Qt.AlignLeft
        title_f, sub_f = theme.font(15, QFont.Weight.Medium), theme.font(13)
        p.setFont(title_f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(12, s + 14, s, 22), align | Qt.AlignVCenter,
                   QFontMetrics(title_f).elidedText(self.item.get("name") or self.item.get("title", ""), Qt.ElideRight, s))
        p.setFont(sub_f)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(12, s + 36, s, 20), align | Qt.AlignVCenter,
                   QFontMetrics(sub_f).elidedText(self.item.get("sub", ""), Qt.ElideRight, s))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.item)


class TileGrid(QWidget):
    """Tiles in rows; the number of columns follows the width."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tiles: list[Tile] = []
        self._cols = 0
        self._lay = QGridLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setHorizontalSpacing(GAP)
        self._lay.setVerticalSpacing(GAP)
        self._lay.setAlignment(Qt.AlignTop | Qt.AlignLeft)

    def set_tiles(self, tiles: list):
        for t in self._tiles:
            self._lay.removeWidget(t)
            t.hide()
            t.deleteLater()
        self._tiles = list(tiles)
        self._cols = 0
        self._flow()

    def _flow(self):
        if not self._tiles:
            return
        cols = max(1, (self.width() + GAP) // (self._tiles[0].width() + GAP))
        if cols == self._cols and self._lay.count() == len(self._tiles):
            return
        self._cols = cols
        for t in self._tiles:
            self._lay.removeWidget(t)
        for i, t in enumerate(self._tiles):
            self._lay.addWidget(t, i // cols, i % cols)
            t.show()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._flow()


class ArtistsView(QWidget):
    """The Artists tab: the artists found for the search text."""
    artistClicked = Signal(dict)
    artistHovered = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        self.scroll = _scroll()
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, FADE_H)
        self.grid = TileGrid()
        bl.addWidget(self.grid)
        bl.addStretch(1)
        self.scroll.setWidget(body)
        body.setAutoFillBackground(False)       # no grey panel: the window backdrop shows through
        self.scroll.viewport().setAutoFillBackground(False)
        lay.addWidget(self.scroll)
        self.empty = QLabel("Search for an artist, then pick one here.", self)
        self.empty.setFont(theme.font(14))
        self.empty.setStyleSheet(f"color:{theme.MUTED};")
        self.empty.setAlignment(Qt.AlignCenter)

    def set_artists(self, artists: list, searched: bool = True):
        tiles = []
        for a in artists:
            t = Tile(a, 150, True)
            t.clicked.connect(self.artistClicked)
            t.hovered.connect(self.artistHovered)
            tiles.append(t)
        self.grid.set_tiles(tiles)
        self.empty.setText("No artists found." if searched else "Search for an artist, then pick one here.")
        self.empty.setVisible(not tiles)
        self._place()

    def _place(self):
        self.empty.adjustSize()
        self.empty.move((self.width() - self.empty.width()) // 2, 120)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place()
