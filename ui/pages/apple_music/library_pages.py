"""Apple Music Library pages: Recently Played, Favourites, and Custom Playlists."""
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractButton, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QMenu,
                               QScrollArea, QVBoxLayout, QWidget)

from ui import theme
from ui.components.common import IconButton
from ui.components.smooth_scroll import SmoothScrollArea
from ui.icons import draw_icon
from ui.pages.ytmusic.artist_profile import LEFT
from ui.pages.ytmusic.quick_picks import CONTENT_MAX
from ui.rendering.cover_renderer import CoverRenderer
from ui.shell.header import CapsuleButton


class _TrackRow(QAbstractButton):
    favClicked = Signal(object)
    removeClicked = Signal(int)

    def __init__(self, index: int, track, is_fav: bool, removable: bool = False, parent=None):
        super().__init__(parent)
        self.index = index
        self.track = track
        self._fav = is_fav
        self._removable = removable
        self._current = False
        self.setFixedHeight(56)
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
            p.setBrush(theme.accent_color(40) if self._current else QColor(255, 255, 255, 14))
            p.drawRoundedRect(r, 8, 8)
        else:
            p.setPen(QColor(255, 255, 255, 10))
            p.drawLine(int(r.x() + 62), int(r.bottom()), int(r.right() - 8), int(r.bottom()))

        cov = QRectF(r.x() + 8, r.y() + 7, 42, 42)
        p.drawPixmap(cov.topLeft(), CoverRenderer.pixmap(self.track, 42, 6))

        dur = theme.fmt_time(self.track.duration * 1000) if self.track.duration else ""
        p.setFont(theme.font(12))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(r.right() - 60, r.y(), 50, r.height()), Qt.AlignRight | Qt.AlignVCenter, dur)

        if self._fav or self.underMouse():
            hr = QRectF(r.right() - 90, r.y() + (r.height() - 16) / 2, 16, 16)
            draw_icon(p, "heart", hr, theme.ACCENT if self._fav else theme.MUTED,
                      theme.ACCENT if self._fav else None)

        tx = cov.right() + 14
        tw = max(60, int(r.right() - 104 - tx))
        p.setFont(theme.font(14, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.ACCENT if self._current else theme.TEXT))
        p.drawText(QRectF(tx, r.y() + 8, tw, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(self.track.title, Qt.ElideRight, tw))
        sub = " \u00b7 ".join(x for x in (self.track.artist, self.track.album) if x)
        p.setFont(theme.font(12))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(tx, r.y() + 28, tw, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(sub, Qt.ElideRight, tw))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            hr = QRectF(self.width() - 96, 0, 32, self.height())
            if hr.contains(e.position()):
                self.favClicked.emit(self.track)
                return
        super().mouseReleaseEvent(e)


class LibraryTracksPage(QWidget):
    """Reusable Apple Music Library list page (Recently Played & Favourites)."""
    playRequested = Signal(list, int)
    shuffleRequested = Signal(list)
    favoriteToggled = Signal(object)
    downloadRequested = Signal(list)

    def __init__(self, title: str, empty_msg: str, parent=None):
        super().__init__(parent)
        self._title_text = title
        self._empty_msg = empty_msg
        self._tracks: list = []
        self._fav_ids: set[int] = set()
        self._current_id = None
        self._rows: list[_TrackRow] = []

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
        lay.setSpacing(14)

        h_box = QVBoxLayout()
        h_box.setSpacing(10)
        top_row = QHBoxLayout()
        t_col = QVBoxLayout()
        t_col.setSpacing(2)
        self.title_lbl = QLabel(title)
        self.title_lbl.setFont(theme.font(32, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet(f"color:{theme.TEXT};")
        self.sub_lbl = QLabel("0 songs")
        self.sub_lbl.setFont(theme.font(13))
        self.sub_lbl.setStyleSheet(f"color:{theme.MUTED};")
        t_col.addWidget(self.title_lbl)
        t_col.addWidget(self.sub_lbl)
        top_row.addLayout(t_col, 1)

        self.play_btn = CapsuleButton("Play", "accent", height=34, radius=8)
        self.shuf_btn = CapsuleButton("Shuffle", "secondary", height=34, radius=8)
        self.play_btn.clicked.connect(lambda: self._tracks and self.playRequested.emit(self._tracks, 0))
        self.shuf_btn.clicked.connect(lambda: self._tracks and self.shuffleRequested.emit(self._tracks))
        top_row.addWidget(self.play_btn)
        top_row.addSpacing(8)
        top_row.addWidget(self.shuf_btn)
        h_box.addLayout(top_row)

        div = QWidget()
        div.setFixedHeight(1)
        div.setStyleSheet("background:rgba(255,255,255,0.08);")
        h_box.addWidget(div)
        lay.addLayout(h_box)

        self.empty_lbl = QLabel(empty_msg)
        self.empty_lbl.setFont(theme.font(14))
        self.empty_lbl.setStyleSheet(f"color:{theme.MUTED};padding:36px 0;")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.empty_lbl)

        self.list_lay = QVBoxLayout()
        self.list_lay.setSpacing(2)
        lay.addLayout(self.list_lay)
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

    def _update_rows(self):
        for r in self._rows:
            r.update()

    def set_tracks(self, tracks: list, fav_ids: set[int]):
        self._tracks = list(tracks)
        self._fav_ids = set(fav_ids)
        for t in self._tracks:
            CoverRenderer.prefetch(t)
        n = len(self._tracks)
        self.sub_lbl.setText(f"{n} song" + ("" if n == 1 else "s"))
        self.play_btn.setEnabled(bool(n))
        self.shuf_btn.setEnabled(bool(n))
        self.empty_lbl.setVisible(n == 0)

        while self.list_lay.count():
            w = self.list_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        self._rows.clear()
        for idx, tr in enumerate(self._tracks):
            row = _TrackRow(idx, tr, tr.id in self._fav_ids)
            row.set_current(tr.id == self._current_id)
            row.clicked.connect(lambda _=False, i=idx: self.playRequested.emit(self._tracks, i))
            row.favClicked.connect(self.favoriteToggled)
            self._rows.append(row)
            self.list_lay.addWidget(row)

    def set_current(self, track_id):
        self._current_id = track_id
        for r in self._rows:
            r.set_current(r.track.id == track_id)


class _PlaylistCard(QAbstractButton):
    def __init__(self, pl: dict, parent=None):
        super().__init__(parent)
        self.pl = pl
        self.setFixedHeight(110)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(QColor(255, 255, 255, 20))
        p.setBrush(QColor(255, 255, 255, 24 if self.underMouse() else 14))
        p.drawRoundedRect(r, 12, 12)

        tracks = self.pl.get("tracks") or []
        cov = QRectF(r.x() + 14, r.y() + 15, 80, 80)
        if tracks:
            p.drawPixmap(cov.topLeft(), CoverRenderer.pixmap(tracks[0], 80, 8))
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 14))
            p.drawRoundedRect(cov, 8, 8)
            draw_icon(p, "playlist", cov.adjusted(22, 22, -22, -22), theme.ACCENT)

        tx = cov.right() + 16
        tw = max(60, int(r.right() - tx - 14))
        p.setFont(theme.font(16, QFont.Weight.Bold))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(tx, r.y() + 28, tw, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(self.pl["name"], Qt.ElideRight, tw))
        n = len(tracks)
        p.setFont(theme.font(13))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(tx, r.y() + 56, tw, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{n} song" + ("" if n == 1 else "s"))


class PlaylistsPage(QWidget):
    """Apple Music Playlists manager & detail view."""
    playRequested = Signal(list, int)
    shuffleRequested = Signal(list)
    favoriteToggled = Signal(object)
    createRequested = Signal(str)
    renameRequested = Signal(str, str)
    deleteRequested = Signal(str)
    removeTrackRequested = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._playlists: list[dict] = []
        self._fav_ids: set[int] = set()
        self._active_pid: str | None = None
        self._current_id = None
        self._rows: list[_TrackRow] = []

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
        self._lay = QVBoxLayout(col)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(16)

        # Header
        h_box = QVBoxLayout()
        h_box.setSpacing(10)
        h_row = QHBoxLayout()
        self.back_btn = IconButton("back", 32, 16)
        self.back_btn.clicked.connect(self._go_back)
        self.back_btn.hide()
        h_row.addWidget(self.back_btn)

        self.title_lbl = QLabel("Playlists")
        self.title_lbl.setFont(theme.font(32, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet(f"color:{theme.TEXT};")
        h_row.addWidget(self.title_lbl, 1)

        self.new_btn = CapsuleButton("+ New Playlist", "accent", height=34, radius=8)
        self.new_btn.clicked.connect(self._create_dialog)
        h_row.addWidget(self.new_btn)

        self.play_btn = CapsuleButton("Play", "accent", height=34, radius=8)
        self.shuf_btn = CapsuleButton("Shuffle", "secondary", height=34, radius=8)
        self.del_btn = CapsuleButton("Delete", "secondary", height=34, radius=8)
        self.play_btn.clicked.connect(self._play_active)
        self.shuf_btn.clicked.connect(self._shuffle_active)
        self.del_btn.clicked.connect(self._delete_active)
        for b in (self.play_btn, self.shuf_btn, self.del_btn):
            b.hide()
            h_row.addWidget(b)
        h_box.addLayout(h_row)

        div = QWidget()
        div.setFixedHeight(1)
        div.setStyleSheet("background:rgba(255,255,255,0.08);")
        h_box.addWidget(div)
        self._lay.addLayout(h_box)

        self.empty_lbl = QLabel("No playlists yet. Click '+ New Playlist' to create one, then right-click any song to add it.")
        self.empty_lbl.setFont(theme.font(14))
        self.empty_lbl.setStyleSheet(f"color:{theme.MUTED};padding:36px 0;")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self._lay.addWidget(self.empty_lbl)

        self.grid_wrap = QWidget()
        self.grid = QGridLayout(self.grid_wrap)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(14)
        self._lay.addWidget(self.grid_wrap)

        self.detail_wrap = QWidget()
        self.detail_lay = QVBoxLayout(self.detail_wrap)
        self.detail_lay.setContentsMargins(0, 0, 0, 0)
        self.detail_lay.setSpacing(2)
        self.detail_wrap.hide()
        self._lay.addWidget(self.detail_wrap)

        self._lay.addStretch(1)
        wrap.addWidget(col, 100)
        wrap.addStretch(1)
        scroll.setWidget(body)
        body.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)

    def _create_dialog(self):
        name, ok = QInputDialog.getText(self, "New Playlist", "Playlist name:")
        if ok and name.strip():
            self.createRequested.emit(name.strip())

    def _go_back(self):
        self._active_pid = None
        self._render()

    def _active_pl(self):
        return next((p for p in self._playlists if p["id"] == self._active_pid), None)

    def _play_active(self):
        pl = self._active_pl()
        if pl and pl["tracks"]:
            self.playRequested.emit(pl["tracks"], 0)

    def _shuffle_active(self):
        pl = self._active_pl()
        if pl and pl["tracks"]:
            self.shuffleRequested.emit(pl["tracks"])

    def _delete_active(self):
        if self._active_pid:
            pid = self._active_pid
            self._active_pid = None
            self.deleteRequested.emit(pid)

    def set_data(self, playlists: list[dict], fav_ids: set[int]):
        self._playlists = playlists
        self._fav_ids = set(fav_ids)
        for pl in playlists:
            if pl["tracks"]:
                CoverRenderer.prefetch(pl["tracks"][0])
        self._render()

    def _render(self):
        pl = self._active_pl()
        detail = pl is not None
        self.back_btn.setVisible(detail)
        self.new_btn.setVisible(not detail)
        self.play_btn.setVisible(detail)
        self.shuf_btn.setVisible(detail)
        self.del_btn.setVisible(detail)
        self.grid_wrap.setVisible(not detail)
        self.detail_wrap.setVisible(detail)

        if not detail:
            self.title_lbl.setText("Playlists")
            self.empty_lbl.setVisible(len(self._playlists) == 0)
            while self.grid.count():
                w = self.grid.takeAt(0).widget()
                if w:
                    w.deleteLater()
            for idx, item in enumerate(self._playlists):
                card = _PlaylistCard(item)
                card.clicked.connect(lambda _=False, pid=item["id"]: self._open_pl(pid))
                self.grid.addWidget(card, idx // 2, idx % 2)
        else:
            self.title_lbl.setText(pl["name"])
            tracks = pl["tracks"]
            self.empty_lbl.setVisible(len(tracks) == 0)
            if len(tracks) == 0:
                self.empty_lbl.setText("This playlist is empty. Right-click any song in Browse or Home to add it here.")
            self.play_btn.setEnabled(bool(tracks))
            self.shuf_btn.setEnabled(bool(tracks))
            while self.detail_lay.count():
                w = self.detail_lay.takeAt(0).widget()
                if w:
                    w.deleteLater()
            self._rows.clear()
            for idx, tr in enumerate(tracks):
                CoverRenderer.prefetch(tr)
                row = _TrackRow(idx, tr, tr.id in self._fav_ids, removable=True)
                row.set_current(tr.id == self._current_id)
                row.clicked.connect(lambda _=False, i=idx, ts=tracks: self.playRequested.emit(ts, i))
                row.favClicked.connect(self.favoriteToggled)
                row.setContextMenuPolicy(Qt.CustomContextMenu)
                row.customContextMenuRequested.connect(
                    lambda pos, r=row, i=idx, pid=pl["id"]: self._row_menu(r, pos, pid, i))
                self._rows.append(row)
                self.detail_lay.addWidget(row)

    def _open_pl(self, pid: str):
        self._active_pid = pid
        self._render()

    def _row_menu(self, row, pos, pid: str, idx: int):
        menu = QMenu(self)
        rm = menu.addAction("Remove from Playlist")
        if menu.exec(row.mapToGlobal(pos)) is rm:
            self.removeTrackRequested.emit(pid, idx)

    def set_current(self, track_id):
        self._current_id = track_id
        for r in self._rows:
            r.set_current(r.track.id == track_id)
