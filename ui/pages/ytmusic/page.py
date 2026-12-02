from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter
from PySide6.QtWidgets import (QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QMenu, QScrollArea,
                               QVBoxLayout, QWidget)

from ui import theme
from ui.components.fade_stack import ContentFade
from ui.components.segmented import SegmentedTabs
from ui.components.smooth_scroll import SmoothScrollArea
from ui.components.song_list import FADE_H, SongList
from ui.components.suggest_popup import SuggestPopup
from ui.components.track_list_model import TrackListModel
from ui.pages.ytmusic.artist_profile import AlbumView, ArtistProfile, LEFT, ReleasesView
from ui.pages.ytmusic.artist_views import ArtistsView
from ui.pages.ytmusic.quick_picks import CONTENT_MAX, QuickPicksView
from ui.rendering.cover_renderer import CoverRenderer
from ui.shell.header import CapsuleButton

TYPING_DELAY = 250
TAB_SONGS, TAB_ARTISTS = 0, 1

_CATEGORIES = [
    ("Pop", "top pop hits", "#FA243C", "#FF6B8B"),
    ("Hip-Hop", "hip hop rap hits", "#FF9500", "#FF5E3A"),
    ("R&B & Soul", "r&b soul hits", "#AF52DE", "#5856D6"),
    ("Chill", "chill lo-fi beats", "#30B0C7", "#007AFF"),
    ("Workout", "workout gym hits", "#FF3B30", "#FF9500"),
    ("Focus", "deep focus instrumental", "#34C759", "#00C7BE"),
    ("K-Pop", "k-pop top hits", "#FF2D55", "#AF52DE"),
    ("Indie", "indie alternative hits", "#5856D6", "#FF2D55"),
    ("Rock", "rock classics hits", "#8E8E93", "#48484A"),
    ("Electronic", "electronic dance edm", "#00C7BE", "#007AFF"),
    ("Jazz", "jazz classics", "#AC8E68", "#6C5B3E"),
    ("Classical", "classical essentials", "#5E5CE6", "#32ADE6"),
    ("Acoustic", "acoustic unplugged", "#30D158", "#0A84FF"),
    ("2010s Hits", "2010s pop throwback", "#FF375F", "#FF9F0A"),
    ("Party", "party dance hits", "#BF5AF2", "#FF375F"),
    ("Feel Good", "feel good happy hits", "#FFD60A", "#FF9500"),
]


class _CategoryTile(QAbstractButton):
    def __init__(self, title: str, query: str, c1: str, c2: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.query = query
        self._c1, self._c2 = QColor(c1), QColor(c2)
        self.setFixedHeight(88)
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
        p.drawRoundedRect(r, 12, 12)
        p.setFont(theme.font(16, QFont.Weight.Bold))
        p.setPen(QColor("#ffffff"))
        p.drawText(r.adjusted(14, 0, -14, -12), Qt.AlignLeft | Qt.AlignBottom,
                   QFontMetrics(p.font()).elidedText(self.title, Qt.ElideRight, int(r.width() - 28)))


class _CategoriesView(QWidget):
    """Apple Music Search idle state: Browse Categories grid."""
    categoryClicked = Signal(str)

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
        wrap.setContentsMargins(LEFT, 8, LEFT, 32)
        wrap.addStretch(1)

        col = QWidget()
        col.setMaximumWidth(CONTENT_MAX)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        lbl = QLabel("Browse Categories")
        lbl.setFont(theme.font(20, QFont.Weight.Bold))
        lbl.setStyleSheet(f"color:{theme.TEXT};")
        lay.addWidget(lbl)

        grid = QGridLayout()
        grid.setSpacing(14)
        for idx, (title, query, c1, c2) in enumerate(_CATEGORIES):
            tile = _CategoryTile(title, query, c1, c2)
            tile.clicked.connect(lambda _=False, q=query: self.categoryClicked.emit(q))
            grid.addWidget(tile, idx // 4, idx % 4)
        lay.addLayout(grid)
        lay.addStretch(1)

        wrap.addWidget(col, 100)
        wrap.addStretch(1)
        scroll.setWidget(body)
        body.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)


class YTMusicPage(QWidget):
    """Apple Music Search page: Browse Categories when idle, Songs | Artists results when searching."""
    searchRequested = Signal(str)
    quickPicksRequested = Signal(bool)
    suggestRequested = Signal(str)
    radioRequested = Signal(object)
    songChosen = Signal(object)
    artistRequested = Signal(str)
    artistPrefetch = Signal(str)
    albumRequested = Signal(str)
    releasesRequested = Signal(str, str, str, str)
    playRequested = Signal(list, int)
    shuffleRequested = Signal(list)
    rowActivated = Signal(int)
    downloadRequested = Signal(list)
    favoriteRequested = Signal(object)
    addToPlaylistRequested = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model = TrackListModel(self)
        self.songs = SongList(self.model, sorts={"manual": "Default order"}, heading="", compact=True)
        self.model.set_sort("manual")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 16, 0, 0)
        lay.setSpacing(6)

        # Apple Music Search header
        head_wrap = QHBoxLayout()
        head_wrap.setContentsMargins(LEFT, 0, LEFT, 0)
        h_col = QWidget()
        h_col.setMaximumWidth(CONTENT_MAX)
        hc = QVBoxLayout(h_col)
        hc.setContentsMargins(0, 0, 0, 0)
        hc.setSpacing(8)
        title = QLabel("Search")
        title.setFont(theme.font(32, QFont.Weight.Bold))
        title.setStyleSheet(f"color:{theme.TEXT};")
        hc.addWidget(title)
        div = QWidget()
        div.setFixedHeight(1)
        div.setStyleSheet("background:rgba(255,255,255,0.08);")
        hc.addWidget(div)
        head_wrap.addStretch(1)
        head_wrap.addWidget(h_col, 100)
        head_wrap.addStretch(1)
        lay.addLayout(head_wrap)

        lay.addWidget(self.songs, 1)
        self.songs.rowActivated.connect(self.rowActivated)
        self.songs.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.songs.view.customContextMenuRequested.connect(self._song_context_menu)

        box = self.songs.search
        try:
            box.textChanged.disconnect()
        except (RuntimeError, TypeError):
            pass
        box.setPlaceholderText("Artists, Songs, Lyrics, and More")
        box.setFixedSize(360, 34)
        box.setStyleSheet("")
        box.returnPressed.connect(self._submit)
        box.textChanged.connect(self._on_text)
        box.installEventFilter(self)
        self.songs.select_btn.setFixedHeight(34)

        self._quiet = False
        self._closed = False
        self._searching = False
        self.popup = SuggestPopup(self)
        self.popup.wordChosen.connect(self._word_chosen)
        self.popup.songChosen.connect(self._song_chosen)
        self._typing = QTimer(self, singleShot=True, interval=TYPING_DELAY)
        self._typing.timeout.connect(lambda: self.suggestRequested.emit(self.songs.search.text().strip()))

        # Wrap SongList top toolbar inside CONTENT_MAX + LEFT so everything lines up with Search & Categories
        self.songs.sort_btn.hide()
        top_item = self.songs.layout().takeAt(0)
        top = top_item.layout()
        top.setContentsMargins(0, 0, 0, 0)
        self.tabs = SegmentedTabs(["Songs", "Artists"], 34)
        self.tabs.set_current(TAB_SONGS)
        top.insertWidget(0, self.tabs)
        self.tabs.idClicked.connect(lambda i: self._apply_mode())

        self.clear_btn = CapsuleButton("Clear", "secondary", height=34, radius=8)
        self.clear_btn.clicked.connect(self._clear_search)
        top.addWidget(self.clear_btn)

        top_col = QWidget()
        top_col.setMaximumWidth(CONTENT_MAX)
        top_col.setLayout(top)
        top_wrap = QHBoxLayout()
        top_wrap.setContentsMargins(LEFT, 4, LEFT, 4)
        top_wrap.setSpacing(0)
        top_wrap.addStretch(1)
        top_wrap.addWidget(top_col, 100)
        top_wrap.addStretch(1)
        self.songs.layout().insertLayout(0, top_wrap)

        self._profile_open = False
        self._album_open = False
        self._releases_open = False
        self.categories_view = _CategoriesView()
        self.categories_view.categoryClicked.connect(self.run_search)
        self.artists_view = ArtistsView()
        self.profile = ArtistProfile()
        self.album_view = AlbumView()
        self.releases_view = ReleasesView()
        self.picks = QuickPicksView()
        self.picks.hide()

        for w in (self.categories_view, self.artists_view, self.profile, self.releases_view, self.album_view):
            self.songs.layout().addWidget(w, 1)
            w.hide()

        self._fade = ContentFade(self.songs, [self.songs.view, self.songs.fade, self.categories_view,
                                              self.artists_view, self.profile, self.releases_view, self.album_view])
        self.artists_view.set_artists([], searched=False)
        self.artists_view.artistClicked.connect(self._open_artist)
        self._hover_id = ""
        self._hover = QTimer(self, singleShot=True, interval=180)
        self._hover.timeout.connect(lambda: self._hover_id and self.artistPrefetch.emit(self._hover_id))
        self.artists_view.artistHovered.connect(self._hover_artist)
        self.profile.backClicked.connect(lambda: self._apply_mode(False))
        self.profile.albumClicked.connect(self._open_album)
        self.profile.artistClicked.connect(self._open_artist)
        self.profile.moreRequested.connect(self._open_releases)
        self.profile.playRequested.connect(self.playRequested)
        self.profile.shuffleRequested.connect(self.shuffleRequested)
        self.profile.downloadRequested.connect(self.downloadRequested)
        self.releases_view.backClicked.connect(lambda: self._apply_mode(releases=False))
        self.releases_view.itemClicked.connect(self._open_album)
        self.album_view.backClicked.connect(lambda: self._apply_mode(album=False))
        self.album_view.playRequested.connect(self.playRequested)
        self.album_view.shuffleRequested.connect(self.shuffleRequested)
        self.album_view.downloadRequested.connect(self.downloadRequested)

        self.note = QLabel(self)
        self.note.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.note.setFont(theme.font(13))
        self.note.setStyleSheet(f"color:{theme.MUTED};background:rgba(36,36,38,230);border-radius:10px;padding:8px 16px;")
        self.note.setAlignment(Qt.AlignCenter)
        self._hide_note = QTimer(self, singleShot=True)
        self._hide_note.timeout.connect(lambda: self._set_note(""))
        self._repaint = QTimer(self, singleShot=True, interval=60)
        self._repaint.timeout.connect(self.songs.view.viewport().update)
        self._repaint.timeout.connect(self.popup.update)
        CoverRenderer.signals().ready.connect(self._repaint.start)
        self._set_note("")
        self._apply_mode()

    def _clear_search(self):
        self._quiet = True
        self.songs.search.clear()
        self._quiet = False
        self._dismiss()
        self._searching = False
        self._set_note("")
        self._apply_mode(False)

    def _submit(self):
        if self.popup.isVisible() and self.popup.activate_selected():
            return
        q = self.songs.search.text().strip()
        if q:
            self._dismiss()
            self._searching = True
            self._apply_mode(False)
            self._set_note("Searching\u2026")
            self.searchRequested.emit(q)

    def _apply_mode(self, profile=None, album=None, releases=None, before=None):
        def change():
            if before:
                before()
            self._switch(profile, album, releases)
        self._fade.run(change)

    def _switch(self, profile, album, releases):
        if profile is not None:
            self._profile_open = profile
            if not profile:
                self._album_open = False
                self._releases_open = False
        if album is not None:
            self._album_open = album
        if releases is not None:
            self._releases_open = releases

        searching = self._searching
        tab = self.tabs.current()
        self.tabs.setVisible(searching)
        self.clear_btn.setVisible(searching)
        self.songs.select_btn.setVisible(searching and tab == TAB_SONGS)

        self.categories_view.setVisible(not searching)
        self.songs.view.setVisible(searching and tab == TAB_SONGS)
        self.songs.fade.setVisible(searching and tab == TAB_SONGS)
        self.artists_view.setVisible(searching and tab == TAB_ARTISTS and not self._profile_open)
        deep = searching and tab == TAB_ARTISTS and self._profile_open
        self.profile.setVisible(deep and not self._album_open and not self._releases_open)
        self.releases_view.setVisible(deep and self._releases_open and not self._album_open)
        self.album_view.setVisible(deep and self._album_open)
        self._sync_note()
        self._place_note()

    def show_quick_picks(self, tracks: list):
        pass

    def show_quick_picks_updated(self, tracks: list):
        pass

    def show_quick_picks_error(self, message: str):
        pass

    def show_artists(self, rid: int, artists: list):
        self.artists_view.set_artists(artists)

    def _open_artist(self, artist: dict):
        if artist.get("id") == self.profile.current_id and self.profile.loaded:
            self._apply_mode(True)
            return
        def loading():
            self.profile.show_loading(artist)
            self._album_open = False
            self._releases_open = False
        self._apply_mode(True, before=loading)
        self.artistRequested.emit(artist["id"])

    def show_artist(self, bid: str, data: dict):
        if bid == self.profile.current_id:
            self.profile.set_data(data)

    def _hover_artist(self, artist: dict):
        self._hover_id = artist.get("id", "")
        self._hover.start()

    def show_artist_songs(self, bid: str, songs: list):
        if bid == self.profile.current_id and self.profile.loaded:
            self.profile.update_songs(songs)

    def show_artist_error(self, bid: str, message: str):
        if bid == self.profile.current_id:
            self.profile.set_failed(message)

    def _open_releases(self, kind: str):
        info = self.profile.more_of(kind)
        if not info:
            return
        view = self.releases_view
        if view.artist_id == self.profile.current_id and view.kind == kind and view.loaded:
            self._apply_mode(releases=True)
            return
        title = "Albums" if kind == "albums" else "Singles & EPs"
        self._apply_mode(releases=True, before=lambda: view.show_loading(
            self.profile.current_id, kind, title, self.profile.artist_name))
        self.releasesRequested.emit(self.profile.current_id, kind, info["id"], info["params"])

    def show_releases(self, bid: str, kind: str, items: list):
        if bid == self.releases_view.artist_id and kind == self.releases_view.kind:
            self.releases_view.set_items(items)

    def show_releases_error(self, bid: str, kind: str, message: str):
        if bid == self.releases_view.artist_id and kind == self.releases_view.kind:
            self.releases_view.set_failed(message)

    def _open_album(self, album: dict):
        if album.get("id") == self.album_view.current_id and self.album_view.loaded:
            self._apply_mode(album=True)
            return
        self._apply_mode(album=True, before=lambda: self.album_view.show_loading(album, self.profile.artist_name))
        self.albumRequested.emit(album["id"])

    def show_album(self, aid: str, title: str, tracks: list):
        if aid == self.album_view.current_id:
            self.album_view.set_tracks(tracks)

    def _on_text(self, text: str):
        if self._quiet:
            return
        self._closed = False
        if text.strip():
            self._typing.start()
        else:
            self._typing.stop()
            self._hide_popup()
            if self._searching:
                self._searching = False
                self._set_note("")
                self._apply_mode(False)

    def _dismiss(self):
        self._closed = True
        self._typing.stop()
        self._hide_popup()

    def _hide_popup(self):
        self.popup.hide()
        self.popup.clear()

    def _current(self, query: str) -> bool:
        return (not self._closed and query.lower() == self.songs.search.text().strip().lower()
                and self.songs.search.hasFocus())

    def show_suggestions(self, query: str, words: list):
        if self._current(query):
            self.popup.set_items(query, words=words)
            self._place_popup()

    def show_top_songs(self, query: str, tracks: list):
        if self._current(query):
            for t in tracks:
                CoverRenderer.prefetch(t)
            self.popup.set_items(query, songs=tracks)
            self._place_popup()

    def _place_popup(self):
        if not self.popup.has_items():
            self.popup.hide()
            return
        box = self.songs.search
        top_left = box.mapTo(self, QPoint(0, box.height() + 6))
        self.popup.setGeometry(top_left.x(), top_left.y(), box.width(), self.popup.height())
        self.popup.show()
        self.popup.raise_()

    def _word_chosen(self, word: str):
        self._quiet = True
        self.songs.search.setText(word)
        self._quiet = False
        self._dismiss()
        self._searching = True
        self.tabs.set_current(TAB_SONGS, animate=False)
        self._apply_mode(False)
        self._set_note("Searching\u2026")
        self.searchRequested.emit(word)

    def _song_chosen(self, track):
        self._dismiss()
        self.songChosen.emit(track)

    def eventFilter(self, obj, e):
        if obj is self.songs.search:
            t = e.type()
            if t == QEvent.KeyPress and self.popup.isVisible():
                key = e.key()
                if key == Qt.Key_Down:
                    self.popup.step(1)
                    return True
                if key == Qt.Key_Up:
                    self.popup.step(-1)
                    return True
                if key == Qt.Key_Escape:
                    self._dismiss()
                    return True
            elif t == QEvent.FocusOut:
                if not self.popup.underMouse():
                    self._dismiss()
            elif t == QEvent.FocusIn:
                self._closed = False
                if self.songs.search.text().strip():
                    self._typing.start()
        return super().eventFilter(obj, e)

    def hideEvent(self, e):
        super().hideEvent(e)
        self._dismiss()

    def show_results(self, rid: int, tracks: list):
        self.model.set_tracks(tracks)
        for t in tracks:
            CoverRenderer.prefetch(t)
        self._set_note("" if tracks else "Nothing found.")

    def show_updated(self, rid: int, tracks: list):
        bar = self.songs.view.verticalScrollBar()
        pos = bar.value()
        self.model.set_tracks(tracks)
        bar.setValue(pos)

    def show_error(self, message: str):
        if self._album_open and not self.album_view.loaded:
            self.album_view.set_failed(message)
        self._set_note(message, timeout=7000)

    def _set_note(self, text: str, timeout: int = 0):
        self._hide_note.stop()
        self.note.setText(text)
        self._sync_note()
        self.note.adjustSize()
        self._place_note()
        if text and timeout:
            self._hide_note.start(timeout)

    def _sync_note(self):
        text = self.note.text()
        self.note.setVisible(bool(text) and self._searching and self.tabs.current() == TAB_SONGS)

    def _place_note(self):
        n = self.note
        y = 200 if self.model.rowCount() == 0 else self.height() - FADE_H - n.height() - 12
        n.move((self.width() - n.width()) // 2, max(0, y))
        n.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_note()
        if self.popup.isVisible():
            self._place_popup()

    def _song_context_menu(self, pos):
        view = self.songs.view
        vpos = view.viewport().mapFrom(view, pos)
        rows = []
        if self.songs.select_btn.isChecked():
            rows = sorted(ix.row() for ix in view.selectionModel().selectedRows())
        if not rows:
            ix = view.indexAt(vpos)
            if not ix.isValid():
                return
            rows = [ix.row()]
        tracks = [t for t in (self.model.track_at(r) for r in rows) if t]
        if not tracks:
            return
        menu = QMenu(self)
        play_act = menu.addAction("Play") if len(rows) == 1 else None
        fav_act = menu.addAction("Toggle Favourite") if len(rows) == 1 else None
        pl_act = menu.addAction("Add to Playlist…")
        label = f"Download {len(tracks)} songs (metadata + lyrics)" if len(tracks) > 1 else "Download (metadata + lyrics)"
        dl_act = menu.addAction(label)
        chosen = menu.exec(view.viewport().mapToGlobal(vpos))
        if chosen is not None and chosen is play_act:
            self.rowActivated.emit(rows[0])
        elif fav_act is not None and chosen is fav_act:
            self.favoriteRequested.emit(tracks[0])
        elif chosen is pl_act:
            self.addToPlaylistRequested.emit(list(tracks))
        elif chosen is dl_act:
            self.downloadRequested.emit(list(tracks))

    def show_download_status(self, message: str, timeout: int = 4000):
        self._set_note(message, timeout=timeout)

    def run_search(self, query: str):
        q = query.strip()
        if not q:
            return
        self._quiet = True
        self.songs.search.setText(q)
        self._quiet = False
        self._dismiss()
        self._searching = True
        self.tabs.set_current(TAB_SONGS, animate=False)
        self._apply_mode(False)
        self._set_note("Searching\u2026")
        self.searchRequested.emit(q)