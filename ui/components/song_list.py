import math
import time
import traceback

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
                               QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from ui.components.animated_menu import AnimatedMenu
from ui.components.track_list_model import TrackListModel
from ui.rendering.cover_renderer import CoverRenderer
from ui import theme
from ui.icons import draw_icon
from ui.shell.backdrop import paint_backdrop
from ui.shell.header import SearchIcon
from ui.components.smooth_scroll import SmoothListView

ROW_H = 54               # roomier rows with a bigger cover and bigger text (Library and playlist pages)
COVER = 42
PAD = 12
HEART = 18               # size of the favourite heart
HEART_X = 12             # heart sits in its own column left of the cover
HEART_HIT = 38           # clickable width of that column
COVER_X = PAD + 32       # cover starts after the heart column
FAV_COLOR = "#ee4a96"
FADE_H = 90  # height of the bottom fade in px
SORTS = {"added": "Date added", "title": "Title", "artist": "Artist", "album": "Album",
         "year": "Year", "genre": "Genre"}


def columns(w: int, extra: bool = False, compact: bool = False) -> dict:
    """Column x-positions (shared by header and rows). Without the extra column they are fractions of the row
    width. With it, QUALITY / PLAYS / TIME keep a fixed size at the right edge (so PLAYS stays next to the pill
    at any window size) and the other columns share the rest."""
    if compact:  # playlist page: only title / artist - album - genre - year, the extra column and TIME
        return {"title": COVER_X + COVER + 12, "extra_right": w - 12 - 62, "time_right": w - 12}
    if extra:
        quality = w - 226
        return {"title": COVER_X + COVER + 12, "album": int(quality * 0.50), "genre": int(quality * 0.725),
                "year": int(quality * 0.89), "quality": quality, "extra_right": w - 12 - 62, "time_right": w - 12}
    # QUALITY stays a fixed distance from TIME at the right edge, and YEAR the same distance from QUALITY;
    # ALBUM / GENRE share the rest
    quality = w - 136
    year = quality - 92
    return {"title": COVER_X + COVER + 12, "album": int(year * 0.53), "genre": int(year * 0.77),
            "year": year, "quality": quality, "extra_right": w - 12 - 62, "time_right": w - 12}


def heart_hit(r: QRect) -> QRect:
    """The clickable heart column of a row (row rect in viewport coords)."""
    return QRect(r.x(), r.y(), HEART_HIT, r.height())


class TrackDelegate(QStyledItemDelegate):
    def __init__(self, parent=None, compact: bool = False):
        super().__init__(parent)
        self.compact = compact
        self.current_id = None
        self.playing = False    # the equalizer bars only move while music is playing
        self.drag_row = -1      # row being dragged to a new place (not drawn in the list: the ghost shows it), -1 = none
        self.offsets = {}       # row -> vertical shift in px while a drag is going on (rows make room for the song)
        self.cover_rect = None  # where the playing row's cover was last painted (viewport coords), for cheap repaints
        W = QFont.Weight
        self.row_h = ROW_H
        self.cover = COVER
        self.f_title = theme.font(15, W.DemiBold)
        self.f_sub = theme.font(13)
        self.f_col = theme.font(14)
        self.f_pill = theme.font(12, W.DemiBold)

    def sizeHint(self, opt, index):
        return QSize(opt.rect.width(), self.row_h)

    def paint(self, p, opt, index):
        if index.row() == self.drag_row:
            return
        t = index.data(TrackListModel.TrackRole)
        r = opt.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        off = self.offsets.get(index.row(), 0)
        if off:
            p.translate(0, off)
        playing = t.id == self.current_id
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver) and self.drag_row < 0

        # Row background: accent tint for the playing row, subtle white for hover/selection
        if playing or selected or hover:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.accent_color(36) if playing else QColor(255, 255, 255, 24 if selected else 12))
            p.drawRoundedRect(QRectF(r).adjusted(0, 2, 0, -2), 8, 8)

        # Cover art
        cv = self.cover
        cy = r.y() + (r.height() - cv) // 2
        p.drawPixmap(r.x() + COVER_X, cy, CoverRenderer.pixmap(t, cv, 8))

        # Favourite heart: always filled for a favourite, an outline only while the row is hovered / selected
        fav = bool(index.data(TrackListModel.FavRole))
        if fav or hover or selected:
            hr = QRectF(r.x() + HEART_X, r.y() + (r.height() - HEART) / 2, HEART, HEART)
            draw_icon(p, "heart", hr, theme.ACCENT if fav else "#8d93ad", theme.ACCENT if fav else None)

        # "Now playing" equalizer bars drawn over the cover
        if playing:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 90))
            p.drawRoundedRect(QRectF(r.x() + COVER_X, cy, cv, cv), 8, 8)
            p.setBrush(QColor("#ffffff"))
            self.cover_rect = QRect(r.x() + COVER_X, cy, cv, cv)
            now = time.monotonic()
            for i, still in enumerate((8, 15, 11)):
                if self.playing:  # each bar bounces at its own pace, so it never looks like a loop of one shape
                    wave = 0.5 + 0.5 * math.sin(now * (5.2 + 1.7 * i) + i * 2.1)
                    h = 4 + 12 * wave
                else:
                    h = still
                p.drawRoundedRect(QRectF(r.x() + COVER_X + (cv - 13) // 2 + i * 5, cy + (cv + 15) / 2 - h, 3, h), 1.5, 1.5)

        extra = index.data(TrackListModel.ExtraRole)
        c = columns(r.width(), bool(index.model().extra_title), self.compact)
        x0, y0 = r.x(), r.y()

        # Title + artist (compact: artist - album - genre - year)
        if self.compact:
            sub = " \u00b7 ".join(x for x in (t.artist, t.album, t.genre, str(t.year) if t.year else "") if x)
            maxw = (c["extra_right"] - 72 if extra else c["time_right"] - 64) - c["title"]
        else:
            sub = t.artist
            maxw = c["album"] - c["title"] - 16
        th, sh = 20, 18  # heights of the title and the sub line
        ty = y0 + (r.height() - (th + 1 + sh)) // 2      # the two lines sit in the middle of the row
        p.setFont(self.f_title)
        p.setPen(QColor(theme.ACCENT if playing else theme.TEXT))
        p.drawText(QRectF(x0 + c["title"], ty, maxw, th), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(t.title, Qt.ElideRight, maxw))
        p.setFont(self.f_sub)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(x0 + c["title"], ty + th + 1, maxw, sh), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(sub, Qt.ElideRight, maxw))

        # Album, genre, year, duration
        p.setFont(self.f_col)
        p.setPen(QColor("#c4c9de"))
        if not self.compact:
            aw = c["genre"] - c["album"] - 16
            p.drawText(QRectF(x0 + c["album"], y0, aw, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(t.album, Qt.ElideRight, aw))
            gw = c["year"] - c["genre"] - 16
            p.drawText(QRectF(x0 + c["genre"], y0, gw, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(t.genre, Qt.ElideRight, gw))
            p.drawText(QRectF(x0 + c["year"], y0, 60, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       str(t.year) if t.year else "")
        p.drawText(QRectF(x0, y0, c["time_right"], r.height()), Qt.AlignRight | Qt.AlignVCenter,
                   theme.fmt_time(t.duration * 1000))
        if extra:  # play count / last played, right before TIME
            p.drawText(QRectF(x0, y0, c["extra_right"], r.height()), Qt.AlignRight | Qt.AlignVCenter, extra)

        # Quality pill (MP3 / FLAC / ...)
        if not self.compact:
            p.setFont(self.f_pill)
            pw = p.fontMetrics().horizontalAdvance(t.fmt) + 22
            pill = QRectF(x0 + c["quality"], y0 + (r.height() - 26) / 2, pw, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 24))
            p.drawRoundedRect(pill, 7, 7)
            p.setPen(QColor("#d6dbf2"))
            p.drawText(pill, Qt.AlignCenter, t.fmt)

        p.restore()


class ColumnHeader(QWidget):
    def __init__(self, model: TrackListModel, parent=None):
        super().__init__(parent)
        self._model = model
        self.setFixedHeight(34)
        model.extraChanged.connect(self.update)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setFont(theme.font(11, QFont.Weight.Medium, 1.6))
        p.setPen(QColor(theme.DIM))
        title = self._model.extra_title
        c = columns(self.width(), bool(title))
        h = self.height() - 4
        for key, text in (("title", "TITLE"), ("album", "ALBUM"), ("genre", "GENRE"), ("year", "YEAR"), ("quality", "QUALITY")):
            p.drawText(QRectF(c[key], 0, 120, h), Qt.AlignLeft | Qt.AlignVCenter, text)
        if title:
            p.drawText(QRectF(0, 0, c["extra_right"], h), Qt.AlignRight | Qt.AlignVCenter, title)
        p.drawText(QRectF(0, 0, c["time_right"], h), Qt.AlignRight | Qt.AlignVCenter, "TIME")
        # Bottom divider line
        p.setPen(QColor(255, 255, 255, 22))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


class FadeOverlay(QWidget):
    """Repaints the real window backdrop with an alpha that grows downward,
    so the song rows dissolve into the background without a visible color band."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, e):
        w, h = self.width(), self.height()
        central = self.window().centralWidget() if hasattr(self.window(), "centralWidget") else None
        if central is None or w <= 0 or h <= 0:
            return
        dpr = self.devicePixelRatioF()

        # Render the matching slice of the backdrop into an offscreen image
        img = QImage(max(1, int(w * dpr)), max(1, int(h * dpr)), QImage.Format_ARGB32_Premultiplied)
        if img.isNull():
            return
        img.setDevicePixelRatio(dpr)
        img.fill(0)
        q = QPainter(img)
        try:
            off = self.mapTo(central, QPoint(0, 0))
            q.translate(-off.x(), -off.y())
            if hasattr(central, "paint_into"):
                central.paint_into(q)  # exactly what the window paints behind it, tint and pattern included
            else:
                paint_backdrop(q, central.width(), central.height())
            q.resetTransform()

            # Multiply by a vertical alpha ramp: transparent at the top, opaque at the bottom
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            g = QLinearGradient(0, 0, 0, h)
            g.setColorAt(0.0, QColor(0, 0, 0, 0))
            g.setColorAt(0.55, QColor(0, 0, 0, 150))
            g.setColorAt(1.0, QColor(0, 0, 0, 255))
            q.fillRect(QRectF(0, 0, w, h), g)
        except Exception:
            traceback.print_exc()
        finally:
            q.end()

        p = QPainter(self)
        try:
            p.drawImage(0, 0, img)
        finally:
            p.end()


def _icon(name: str, size: int = 18) -> QIcon:
    pm = QPixmap(size * 2, size * 2)  # drawn at 2x so it stays sharp on a high-dpi screen
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(2)
    p = QPainter(pm)
    draw_icon(p, name, QRectF(0, 0, size, size), theme.TEXT)
    p.end()
    return QIcon(pm)


class SongList(QWidget):
    rowActivated = Signal(int)
    sortPicked = Signal(str)  # the user chose a sort in the menu (not when it is set from code)
    favouriteToggled = Signal(int)  # track id whose heart was clicked
    rowMoved = Signal(int, int)     # a row was dragged: (from row, insertion index before the move)

    def __init__(self, model: TrackListModel, sorts: dict | None = None, heading: str = "All songs", parent=None,
                 compact: bool = False):
        super().__init__(parent)
        self.model = model
        self.sorts = sorts or SORTS
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # Section title + Sort / Filter / Select buttons
        top = QHBoxLayout()
        if heading:
            title = QLabel(heading)
            title.setFont(theme.font(22, QFont.Weight.Bold))
            title.setStyleSheet(f"color:{theme.TEXT};")
            top.addWidget(title)
        top.addStretch(1)
        self.search = None  # the search box of the compact list (replaces Filter)
        self.sort_btn = QPushButton("Sort: " + next(iter(self.sorts.values())))
        self.filter_btn = QPushButton("Filter")
        self.select_btn = QPushButton("Select")
        self.select_btn.setCheckable(True)
        for b in (self.sort_btn, self.filter_btn, self.select_btn):
            b.setObjectName("pill")
            b.setFixedHeight(36)
            b.setCursor(Qt.PointingHandCursor)
            if compact and b is self.sort_btn:  # playlist page: Sort sits at the left, above the list, with its icon
                b.setIcon(_icon("sort"))
                b.setIconSize(QSize(18, 18))
                top.insertWidget(0, b)
            elif compact and b is self.filter_btn:
                # playlist page: no filter by format, a search box instead (title / artist / album / genre)
                b.setParent(self)
                b.hide()
                self.search = QLineEdit()
                self.search.setObjectName("search")
                self.search.setPlaceholderText("Search in playlist")
                self.search.setFixedSize(240, 36)
                self.search.setStyleSheet("QLineEdit#search{border-radius:18px;}")  # half the height: a capsule like the pills
                SearchIcon(self.search)
                self.search.textChanged.connect(self.model.set_query)
                top.addWidget(self.search)
            else:
                top.addWidget(b)
        lay.addLayout(top)
        if not compact:  # the compact list has no columns to name
            lay.addWidget(ColumnHeader(model))

        # List view (scrollbar hidden so row widths line up with the column header)
        # Wheel glides like Modern Photos; the list scrolls FADE_H past its last row so the fade never hides it
        self.view = SmoothListView(bottom_padding=FADE_H)
        self.view.setModel(model)
        self.delegate = TrackDelegate(self.view, compact)
        self.view.setItemDelegate(self.delegate)
        self._eq_timer = QTimer(self, interval=40)  # drives the equalizer bars on the playing row
        self._eq_timer.timeout.connect(self._tick_eq)
        self.view.setUniformItemSizes(True)
        self.view.setMouseTracking(True)
        self.view.setSelectionMode(QAbstractItemView.NoSelection)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # One click plays a song. In Select mode a click selects the row instead, and a double click plays it.
        self.view.clicked.connect(self._on_clicked)
        self.view.doubleClicked.connect(self._on_double_clicked)
        lay.addWidget(self.view, 1)
        self._heart_down = False  # a press started on a heart: it toggles on release and never plays / selects the row
        # drag to reorder (playlists, while the sort is "manual")
        self._reorderable = False
        self._press_row, self._press_pos = -1, QPoint()
        self._dragging, self._drag_row, self._drag_dy = False, -1, 0
        self._last_pos = QPoint()
        self._ghost = None
        self._swallow_click = False  # the release that ends a drag must not play the song under it
        self._scroll_timer = QTimer(self, interval=16)  # scrolls while the dragged row is near the top / bottom edge
        self._scroll_timer.timeout.connect(self._autoscroll)
        self._shift_target = {}  # row -> where its shift is heading while a song is dragged
        self._shift_timer = QTimer(self, interval=16)  # glides the other rows aside
        self._shift_timer.timeout.connect(self._tick_shift)
        self.view.viewport().installEventFilter(self)

        # Fade sits on top of the list's bottom edge
        self.fade = FadeOverlay(self)
        self.fade.raise_()

        # Sort menu and Filter menu: drop-downs in the style of Modern Photos, opened centred under their button.
        # Both are rebuilt each time they open, so the check marks and the formats are always current.
        self.sort_menu = AnimatedMenu(self)
        self.sort_menu.centre_on(self.sort_btn)
        self.sort_menu.aboutToShow.connect(self._build_sort_menu)
        self.sort_btn.setMenu(self.sort_menu)
        self.filter_menu = AnimatedMenu(self)
        self.filter_menu.centre_on(self.filter_btn)
        self.filter_menu.aboutToShow.connect(self._build_filter_menu)
        self.filter_btn.setMenu(self.filter_menu)

        self.select_btn.toggled.connect(self._toggle_select)

    def eventFilter(self, obj, e):
        if obj is self.view.viewport() and e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick,
                                                        QEvent.MouseButtonRelease, QEvent.MouseMove):
            pos = e.position().toPoint()
            ix = self.view.indexAt(pos)
            on = ix.isValid() and heart_hit(self.view.visualRect(ix)).contains(pos)
            t = e.type()
            if t == QEvent.MouseMove:
                if self._dragging:
                    self._drag_move(pos)
                    return True
                if (self._press_row >= 0 and (e.buttons() & Qt.LeftButton) and not self._heart_down
                        and (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance()
                        and self._can_reorder()):
                    self._begin_drag(pos)
                    return True
                self.view.viewport().setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
            elif t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) and e.button() == Qt.LeftButton:
                if on:
                    self._heart_down = True
                    return True
                self._press_pos, self._press_row = pos, (ix.row() if ix.isValid() else -1)
            elif t == QEvent.MouseButtonRelease and e.button() == Qt.LeftButton:
                self._press_row = -1
                if self._heart_down:
                    self._heart_down = False
                    track = self.model.track_at(ix.row()) if on else None
                    if track:
                        self.favouriteToggled.emit(track.id)
                    return True
                if self._dragging:
                    self._end_drag(pos)
        return super().eventFilter(obj, e)

    # ---------- drag to reorder ----------
    def set_reorderable(self, on: bool):
        """Playlists can be reordered by dragging a song (only while the sort is the manual one, nothing is
        filtered and Select mode is off)."""
        self._reorderable = on

    def _can_reorder(self) -> bool:
        return (self._reorderable and getattr(self, "_sort_key", "") == "manual"
                and not self.model.is_filtered() and not self.select_btn.isChecked())

    def _drop_slot(self) -> int:
        """Row the dragged song would take: the one under the middle of the ghost."""
        n = self.model.rowCount()
        if self._ghost is None or n == 0:
            return self._drag_row
        cy = self._ghost.y() + self._ghost.height() // 2
        ix = self.view.indexAt(QPoint(self.view.viewport().width() // 2, cy))
        if ix.isValid():
            return ix.row()
        return 0 if cy < 0 else n - 1

    def _set_shift_targets(self, src: int, slot: int):
        """The rows between the old and the new place move one row aside: the ones below the dragged song slide up
        into its old place, and a gap opens where it will land."""
        t = {}
        if slot > src:
            t = {r: -self.delegate.row_h for r in range(src + 1, slot + 1)}
        elif slot < src:
            t = {r: self.delegate.row_h for r in range(slot, src)}
        if t != self._shift_target:
            self._shift_target = t
            self._shift_timer.start()

    def _tick_shift(self):
        offs, tgt = self.delegate.offsets, self._shift_target
        settled = True
        for k in set(offs) | set(tgt):
            cur, to = offs.get(k, 0.0), tgt.get(k, 0.0)
            if abs(to - cur) < 0.6:
                cur = to
            else:
                cur += (to - cur) * 0.35
                settled = False
            if cur == 0:
                offs.pop(k, None)
            else:
                offs[k] = cur
        self.view.viewport().update()
        if settled:
            self._shift_timer.stop()

    def _begin_drag(self, pos):
        row = self._press_row
        rect = self.view.visualRect(self.model.index(row))
        pm = self.view.viewport().grab(rect)
        faded = QPixmap(pm.size())
        faded.setDevicePixelRatio(pm.devicePixelRatio())
        faded.fill(Qt.transparent)
        q = QPainter(faded)
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(28, 31, 50, 235))  # a solid plate, so nothing shows through the lifted row
        q.drawRoundedRect(QRectF(0, 0, rect.width(), rect.height()).adjusted(0, 2, 0, -2), 14, 14)
        q.drawPixmap(0, 0, pm)
        q.end()
        self._ghost = QLabel(self.view.viewport())
        self._ghost.setPixmap(faded)
        self._ghost.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._ghost.resize(rect.size())
        self._ghost.show()
        self._ghost.raise_()
        self._dragging, self._drag_row, self._drag_dy = True, row, pos.y() - rect.y()
        self.delegate.drag_row = row
        self.view.viewport().setCursor(Qt.ClosedHandCursor)
        self._scroll_timer.start()
        self._drag_move(pos)

    def _drag_move(self, pos):
        self._last_pos = pos
        if self._ghost is not None:
            y = max(0, min(pos.y() - self._drag_dy, self.view.viewport().height() - self._ghost.height()))
            self._ghost.move(0, y)
        self._set_shift_targets(self._drag_row, self._drop_slot())
        self.view.viewport().update()

    def _autoscroll(self):
        if not self._dragging:
            return
        y, h = self._last_pos.y(), self.view.viewport().height()
        bar = self.view.verticalScrollBar()
        if y < 40:
            bar.setValue(bar.value() - 10)
        elif y > h - 40:
            bar.setValue(bar.value() + 10)
        else:
            return
        self._drag_move(self._last_pos)

    def _stop_drag(self):
        self._dragging, self._drag_row = False, -1
        self._scroll_timer.stop()
        if self._ghost is not None:
            self._ghost.deleteLater()
            self._ghost = None
        self.delegate.drag_row = -1
        self._shift_timer.stop()
        self._shift_target = {}
        self.delegate.offsets = {}
        self.view.viewport().setCursor(Qt.ArrowCursor)
        self.view.viewport().update()

    def _end_drag(self, pos):
        src, slot = self._drag_row, self._drop_slot()
        self._stop_drag()
        self._swallow_click = True
        QTimer.singleShot(0, lambda: setattr(self, "_swallow_click", False))
        if slot != src:  # dropped where it already was: nothing to do
            self.rowMoved.emit(src, slot + 1 if slot > src else slot)  # insertion index before the move

    def rename_sort(self, key: str, label: str):
        """Another name for a sort (the playlist page calls its own order "Manual order")."""
        self.sorts[key] = label
        if getattr(self, "_sort_key", None) == key:
            self.sort_btn.setText(f"Sort: {label}")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # Keep the fade pinned to the bottom of the list view
        v = self.view.geometry()
        self.fade.setGeometry(v.x(), v.bottom() - FADE_H + 1, v.width(), FADE_H)

    def reset(self, sort_key: str):
        """Back to a clean view: no filter, no selection, the given sort."""
        self.select_btn.setChecked(False)
        if self.search is not None:
            self.search.clear()
        self.model.set_query("")
        self.model.set_formats(set())
        self.filter_btn.setText("Filter")
        self._set_sort(sort_key)

    def set_sort(self, key: str):
        """Sort from code (e.g. the one remembered from the last session); unknown keys are ignored."""
        if key in self.sorts:
            self._set_sort(key)

    def _pick_sort(self, key: str):
        self._set_sort(key)
        self.sortPicked.emit(key)

    def _set_sort(self, key: str):
        self._sort_key = key
        self.model.set_sort(key)
        self.sort_btn.setText(f"Sort: {self.sorts[key]}")

    def _build_sort_menu(self):
        self.sort_menu.clear()
        current = getattr(self, "_sort_key", next(iter(self.sorts)))
        for key, label in self.sorts.items():
            self.sort_menu.add_choice(label, key == current, lambda k=key: self._pick_sort(k))

    def _build_filter_menu(self):
        menu = self.filter_menu
        menu.clear()
        formats = self.model.available_formats()
        for fmt in formats:
            on = fmt in self.model.formats
            menu.add_choice(fmt, on, lambda f=fmt, on=on: self._toggle_format(f, not on))
        if not formats:
            menu.addAction("No songs yet").setEnabled(False)
        elif self.model.formats:
            menu.addSeparator()
            menu.addAction("Clear filter").triggered.connect(lambda _=False: self._clear_filter())

    def _clear_filter(self):
        self.model.set_formats(set())
        self.filter_btn.setText("Filter")

    def _toggle_format(self, fmt: str, on: bool):
        s = set(self.model.formats)
        s.add(fmt) if on else s.discard(fmt)
        self.model.set_formats(s)
        self.filter_btn.setText(f"Filter ({len(s)})" if s else "Filter")

    def _on_clicked(self, index):
        if self._swallow_click:
            return
        if not self.select_btn.isChecked():
            self.rowActivated.emit(index.row())

    def _on_double_clicked(self, index):
        if self._swallow_click:
            return
        if self.select_btn.isChecked():
            self.rowActivated.emit(index.row())

    def _toggle_select(self, on: bool):
        self.view.setSelectionMode(QAbstractItemView.MultiSelection if on else QAbstractItemView.NoSelection)
        if not on:
            self.view.clearSelection()

    def set_playing(self, playing: bool):
        """Equalizer bars on the current row move while music plays and freeze when it is paused."""
        self.delegate.playing = playing
        if playing:
            self._eq_timer.start()
        else:
            self._eq_timer.stop()
        self.view.viewport().update()

    def _tick_eq(self):
        # Repaint only the cover of the playing row. The delegate re-arms cover_rect whenever that row is painted,
        # so nothing is repainted (and the timer costs nothing) while the row is scrolled out of view.
        rect, self.delegate.cover_rect = self.delegate.cover_rect, None
        if rect is not None:
            self.view.viewport().update(rect)

    def set_current(self, track_id):
        """Highlight the row of the currently playing track."""
        self.delegate.current_id = track_id
        self.view.viewport().update()