import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
                               QMessageBox, QVBoxLayout, QWidget)

from app import config
from services.hotkey_service import HotkeyService
from services.last_song import LastSongStore
from services.player_service import PlayerService
from services.session_service import SessionService
from services.ytm_download import YTMDownloadManager
from services.ytm_history import YTHistory
from services.ytm_library import YTMLibrary
from services.ytmusic_service import YTMusicService, is_yt, video_id
from ui import theme
from ui.components.common import IconButton
from ui.components.corner_close import CornerClose
from ui.components.fade_stack import FadeStack
from ui.pages.apple_music import LibraryTracksPage, NewPage, PlaylistsPage, RadioPage
from ui.pages.listen_now.page import ListenNowPage
from ui.pages.now_playing import NowPlayingPage
from ui.pages.settings import SettingsPage
from ui.pages.ytmusic import YTMusicPage
from ui.shell import frameless
from ui.shell.backdrop import Backdrop
from ui.shell.navigation import Page
from ui.shell.player_bar import PlayerBar
from ui.shell.sidebar import Sidebar
from ui.components.window_controls import WindowControls
from ui.shell.window_state import WindowStateMixin


class _TopBar(QWidget):
    """Apple Music top toolbar: hosts transport/LCD on browse pages and minimal controls on Now Playing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._show_line = True
        self.setFixedHeight(52)
        self.setProperty("dragRegion", True)

    def set_line(self, on: bool):
        self._show_line = on
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        if self._show_line:
            p.fillRect(self.rect(), QColor(35, 35, 37, 238))
            p.setPen(QColor(255, 255, 255, 20))
            p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


class MainWindow(WindowStateMixin, QMainWindow):
    """Apple Music-inspired online YouTube Music player."""

    def __init__(self):
        super().__init__()
        self._init_window_state()
        self.setWindowTitle(config.APP_NAME)
        if frameless.IS_WINDOWS and sys.getwindowsversion().build >= frameless.WIN11_BUILD:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        if not frameless.IS_WINDOWS:
            self.setWindowFlag(Qt.FramelessWindowHint, True)
        self._frame_applied = False
        self._grips = []
        self.resize(1240, 780)
        self.setMinimumSize(980, 620)

        self.settings = config.new_settings()
        self._glow = self.settings.value("appearance/cover_glow", True, type=bool)
        self._immersive = self.settings.value("appearance/immersive_player", True, type=bool)
        self._restore = self.settings.value("playback/restore_session", True, type=bool)
        self._autoplay = self.settings.value("playback/autoplay", True, type=bool)
        self._restore_window_state()

        self.player = PlayerService(self)
        self.player._smart = self._autoplay
        self.yt_history = YTHistory()
        self.yt_lib = YTMLibrary(self)
        self.ytm = YTMusicService(self, self.yt_history)
        self.ytm.set_cookies_browser(self.settings.value("ytmusic/cookies_browser", "", type=str))
        self.ytm_dl = YTMDownloadManager(self.ytm, self)
        self.player.attach_resolver(self.ytm)
        self.last_song = LastSongStore(self.ytm)        # the last played song (audio, cover, lyrics) kept for offline use
        self.last_song.seed()
        self.player.attach_offline(self.last_song)
        self._progress_saved = 0.0
        self.session = SessionService(self.settings, self.player)

        self._page = Page.LISTEN_NOW
        self._prev_page = Page.LISTEN_NOW
        self._counted_vid = ""
        self._pre_mute = 0.7

        self._build_ui()
        self._grips = frameless.build_grips(self)
        self._ui_ready = True

        self.hotkeys = HotkeyService(self.settings, self)
        self.settings_page.set_hotkeys(self.hotkeys)
        self.hotkeys.triggered.connect(self._on_hotkey)

        self._wire()
        self._refresh_library_views()

        try:
            tab = int(self.settings.value("now_playing/tab", NowPlayingPage.TAB_LYRICS))
        except (TypeError, ValueError):
            tab = NowPlayingPage.TAB_LYRICS
        self.now_tab = tab if tab in (NowPlayingPage.TAB_QUEUE, NowPlayingPage.TAB_LYRICS,
                                      NowPlayingPage.TAB_INFO) else NowPlayingPage.TAB_LYRICS

        vol = self.session.volume()
        self.player.set_volume(vol)
        self.bar.set_volume(vol)

        if self._restore:
            pos = self.session.restore()
            if pos is not None:
                self._on_position(pos)

        self._apply_page()
        self.ytm.warmup()

    def _build_ui(self):
        central = Backdrop()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar()
        root.addWidget(self.sidebar)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)

        topbar = _TopBar()
        tl = QHBoxLayout(topbar)
        tl.setContentsMargins(0, 0, 8, 0)
        tl.setSpacing(4)

        self.back_btn = IconButton("back", 34, 18)
        self.back_btn.hide()
        self.back_btn.clicked.connect(self._exit_now_playing)
        tl.addWidget(self.back_btn)

        self.bar = PlayerBar()
        tl.addWidget(self.bar, 1)

        self.top_status = QLabel("")
        self.top_status.setFont(theme.font(12))
        self.top_status.setStyleSheet(f"color:{theme.MUTED};padding-left:8px;")
        self.top_status.setProperty("dragRegion", True)
        self.top_status.hide()
        tl.addWidget(self.top_status, 1)

        self.controls = WindowControls(self)
        tl.addWidget(self.controls)
        self._topbar = topbar
        right.addWidget(topbar)

        self.listen_page = ListenNowPage()
        self.new_page = NewPage()
        self.radio_page = RadioPage()
        self.ytm_page = YTMusicPage()
        self.recent_page = LibraryTracksPage("Recently Played", "Songs you play will appear here.")
        self.favs_page = LibraryTracksPage("Favourites", "Click the heart icon on any song to save it to Favourites.")
        self.playlists_page = PlaylistsPage()
        self.now_page = NowPlayingPage(self.player)
        self.settings_page = SettingsPage()
        self.settings_page.set_values(self._glow, self._restore, self._autoplay, self._immersive)
        self.now_page.set_immersive(self._immersive)
        self.settings_page.set_accent(theme.CHOSEN)
        self.settings_page.set_yt_cookies(self.settings.value("ytmusic/cookies_browser", "", type=str))
        self.settings_page.set_yt_download_dir(self._yt_download_dir())

        self.pages = FadeStack(duration=220)
        for p in (
            self.listen_page,
            self.new_page,
            self.radio_page,
            self.ytm_page,
            self.recent_page,
            self.favs_page,
            self.playlists_page,
            self.now_page,
            self.settings_page,
        ):
            self.pages.addWidget(p)
        right.addWidget(self.pages, 1)

        root.addLayout(right, 1)

        self.corner_close = CornerClose(central)
        self.corner_close.clicked.connect(self.close)

    def _wire(self):
        p, b = self.player, self.bar
        p.trackChanged.connect(self._on_track)
        p.positionChanged.connect(self._on_position)
        p.durationChanged.connect(lambda _: self._on_position(p.position()))
        p.playingChanged.connect(b.set_playing)
        p.playingChanged.connect(self.ytm_page.songs.set_playing)
        p.volumeChanged.connect(b.set_volume)
        p.modesChanged.connect(self._sync_bar_modes)
        p.modesChanged.connect(self.session.save)
        p.queueChanged.connect(self.session.save)
        p.streamError.connect(self._show_error)

        b.prevClicked.connect(p.prev)
        b.nextClicked.connect(p.next)
        b.toggleClicked.connect(p.toggle)
        b.shuffleClicked.connect(lambda: p.set_shuffle(not p.shuffle))
        b.repeatClicked.connect(p.cycle_repeat)
        b.seekRequested.connect(p.seek_ratio)
        b.volumeChanged.connect(p.set_volume)
        b.openRequested.connect(self._open_now_playing)
        b.lyricsRequested.connect(lambda: self._open_now_playing(NowPlayingPage.TAB_LYRICS))
        b.queueRequested.connect(lambda: self._open_now_playing(NowPlayingPage.TAB_QUEUE))
        b.downloadRequested.connect(lambda: p.current and self._download_ytm_tracks([p.current]))
        b.favoriteRequested.connect(lambda: p.current and self.yt_lib.toggle_favorite(p.current))

        self.sidebar.pageSelected.connect(self._on_page)
        self.sidebar.searchSubmitted.connect(self._on_sidebar_search)

        # Home
        ln = self.listen_page
        ln.quickPicksRequested.connect(self.ytm.quick_picks)
        ln.playRequested.connect(p.play_queue)
        ln.songClicked.connect(lambda t: p.play_queue([t], 0))
        ln.downloadRequested.connect(self._download_ytm_tracks)
        ln.stationRequested.connect(self._on_station_requested)

        # New (Top Charts & Moods/Genres)
        np = self.new_page
        np.chartsRequested.connect(self.ytm.load_charts)
        np.playRequested.connect(p.play_queue)
        np.moodSelected.connect(self._on_mood_selected)

        # Radio
        rp = self.radio_page
        rp.stationRequested.connect(self._on_station_requested)

        # Library (Recently Played, Favourites, Playlists)
        self.recent_page.playRequested.connect(p.play_queue)
        self.recent_page.shuffleRequested.connect(p.shuffle_all)
        self.recent_page.favoriteToggled.connect(self.yt_lib.toggle_favorite)

        self.favs_page.playRequested.connect(p.play_queue)
        self.favs_page.shuffleRequested.connect(p.shuffle_all)
        self.favs_page.favoriteToggled.connect(self.yt_lib.toggle_favorite)

        plp = self.playlists_page
        plp.playRequested.connect(p.play_queue)
        plp.shuffleRequested.connect(p.shuffle_all)
        plp.favoriteToggled.connect(self.yt_lib.toggle_favorite)
        plp.createRequested.connect(self.yt_lib.create_playlist)
        plp.renameRequested.connect(self.yt_lib.rename_playlist)
        plp.deleteRequested.connect(self.yt_lib.delete_playlist)
        plp.removeTrackRequested.connect(self.yt_lib.remove_from_playlist)

        self.yt_lib.favoritesChanged.connect(self._refresh_library_views)
        self.yt_lib.playlistsChanged.connect(self._refresh_library_views)

        # Search & Browse (YTMusicPage)
        yp = self.ytm_page
        yp.searchRequested.connect(self.ytm.search)
        yp.quickPicksRequested.connect(self.ytm.quick_picks)
        yp.rowActivated.connect(lambda row: p.play_queue([yp.model.visible_tracks()[row]], 0))
        yp.radioRequested.connect(lambda t: p.play_queue([t], 0))
        yp.suggestRequested.connect(self.ytm.suggest)
        yp.songChosen.connect(lambda t: p.play_queue([t], 0))
        yp.artistRequested.connect(self.ytm.artist_profile)
        yp.albumRequested.connect(self.ytm.album_tracks)
        yp.releasesRequested.connect(self.ytm.artist_releases)
        yp.playRequested.connect(p.play_queue)
        yp.shuffleRequested.connect(p.shuffle_all)
        yp.artistPrefetch.connect(self.ytm.artist_profile)
        yp.downloadRequested.connect(self._download_ytm_tracks)
        yp.favoriteRequested.connect(self.yt_lib.toggle_favorite)
        yp.addToPlaylistRequested.connect(self._add_to_playlist_dialog)

        # YTMusicService signals
        self.ytm.searchDone.connect(yp.show_results, Qt.QueuedConnection)
        self.ytm.searchUpdated.connect(yp.show_updated, Qt.QueuedConnection)
        self.ytm.searchFailed.connect(lambda rid, msg: yp.show_error(msg), Qt.QueuedConnection)
        self.ytm.lyricsReady.connect(self.now_page.panel.set_remote_lyrics, Qt.QueuedConnection)
        self.ytm.lyricsReady.connect(self.last_song.lyrics_ready, Qt.QueuedConnection)
        self.ytm.quickPicksReady.connect(ln.show_quick_picks, Qt.QueuedConnection)
        self.ytm.quickPicksUpdated.connect(ln.show_quick_picks_updated, Qt.QueuedConnection)
        self.ytm.quickPicksFailed.connect(ln.show_quick_picks_error, Qt.QueuedConnection)
        self.ytm.quickPicksReady.connect(yp.show_quick_picks, Qt.QueuedConnection)
        self.ytm.quickPicksUpdated.connect(yp.show_quick_picks_updated, Qt.QueuedConnection)
        self.ytm.quickPicksFailed.connect(yp.show_quick_picks_error, Qt.QueuedConnection)
        self.ytm.quickPicksReady.connect(
            lambda tr: tr and self.ytm.prefetch(video_id(tr[0].path)), Qt.QueuedConnection)
        self.ytm.chartsReady.connect(np.show_charts, Qt.QueuedConnection)
        self.ytm.chartsFailed.connect(np.show_error, Qt.QueuedConnection)
        self.ytm.moodTracksReady.connect(self._on_mood_tracks, Qt.QueuedConnection)
        self.ytm.moodTracksFailed.connect(lambda title, msg: self._show_error(msg), Qt.QueuedConnection)
        self.ytm.stationReady.connect(self._on_station_ready, Qt.QueuedConnection)
        self.ytm.stationFailed.connect(lambda name, msg: self._show_error(msg), Qt.QueuedConnection)
        self.ytm.suggestionsReady.connect(yp.show_suggestions, Qt.QueuedConnection)
        self.ytm.topSongsReady.connect(yp.show_top_songs, Qt.QueuedConnection)
        self.ytm.artistsDone.connect(yp.show_artists, Qt.QueuedConnection)
        self.ytm.artistReady.connect(yp.show_artist, Qt.QueuedConnection)
        self.ytm.artistFailed.connect(yp.show_artist_error, Qt.QueuedConnection)
        self.ytm.albumReady.connect(yp.show_album, Qt.QueuedConnection)
        self.ytm.albumFailed.connect(lambda aid, msg: yp.show_error(msg), Qt.QueuedConnection)
        self.ytm.releasesReady.connect(yp.show_releases, Qt.QueuedConnection)
        self.ytm.releasesFailed.connect(yp.show_releases_error, Qt.QueuedConnection)
        self.ytm.artistSongsUpdated.connect(yp.show_artist_songs, Qt.QueuedConnection)

        # Now Playing
        self.now_page.accentChanged.connect(lambda c: self.centralWidget().set_tint(self._page_tint()))
        self.now_page.meshChanged.connect(self.centralWidget().set_mesh)
        self.now_page.tabChanged.connect(self._on_tab)
        self.now_page.downloadRequested.connect(lambda t: self._download_ytm_tracks([t]))
        self.now_page.favoriteRequested.connect(self.yt_lib.toggle_favorite)

        # Downloads
        self.ytm_dl.downloadStarted.connect(
            lambda vid, title: self._set_status(f"Downloading: {title}…"), Qt.QueuedConnection)
        self.ytm_dl.downloadFinished.connect(
            lambda vid, title, path: self._set_status(f"Saved MP3: {title}", 5000), Qt.QueuedConnection)
        self.ytm_dl.downloadFailed.connect(self._on_download_failed, Qt.QueuedConnection)

        # Settings
        sp = self.settings_page
        sp.coverGlowChanged.connect(self._set_glow)
        sp.immersivePlayerChanged.connect(self._set_immersive)
        sp.accentChanged.connect(self._set_accent)
        sp.restoreChanged.connect(self._set_restore)
        sp.autoplayChanged.connect(self._set_autoplay)
        sp.ytCookiesChanged.connect(self._set_yt_cookies)
        sp.ytDownloadDirRequested.connect(self._pick_yt_download_dir)

    # ---------- Apple Music New, Radio & Library handlers ----------
    def _on_mood_selected(self, title: str, query: str, params: str):
        self._set_status(f"Loading {title}…", 3000)
        self.ytm.load_mood_tracks(title, query, params)

    def _on_mood_tracks(self, title: str, tracks: list):
        self._set_status(f"Playing {title}", 3000)
        self.player.play_queue(tracks, 0)

    def _on_station_requested(self, name: str, kind: str, query: str):
        self._set_status(f"Starting {name}…", 3000)
        seeds = self.yt_lib.favorites() if kind == "favorites" else None
        self.ytm.start_station(name, query=query, seed_tracks=seeds)

    def _on_station_ready(self, name: str, tracks: list):
        self._set_status(f"Playing {name}", 3000)
        self.player.play_queue(tracks, 0)

    def _add_to_playlist_dialog(self, tracks: list):
        pls = self.yt_lib.playlists()
        names = [p["name"] for p in pls] + ["+ Create New Playlist…"]
        choice, ok = QInputDialog.getItem(self, "Add to Playlist", "Choose a playlist:", names, 0, False)
        if not ok or not choice:
            return
        if choice == "+ Create New Playlist…":
            new_name, ok2 = QInputDialog.getText(self, "New Playlist", "Playlist name:")
            if not ok2 or not new_name.strip():
                return
            pid = self.yt_lib.create_playlist(new_name.strip())
        else:
            pid = pls[names.index(choice)]["id"]
        self.yt_lib.add_to_playlist(pid, tracks)
        self._set_status(f"Added {len(tracks)} song(s) to playlist", 3000)

    def _refresh_library_views(self):
        fav_ids = self.yt_lib.fav_ids()
        recent = self.yt_history.recent_tracks()
        self.listen_page.set_recent(recent)
        self.recent_page.set_tracks(recent, fav_ids)
        self.favs_page.set_tracks(self.yt_lib.favorites(), fav_ids)
        self.playlists_page.set_data(self.yt_lib.playlists(), fav_ids)
        cur = self.player.current
        self.bar.set_favorite(self.yt_lib.is_favorite(cur))
        self.now_page.set_favorite(self.yt_lib.is_favorite(cur))

    # ---------- navigation ----------
    def _on_sidebar_search(self, query: str):
        self.sidebar.nav_search.setChecked(True)
        self._on_page(Page.SEARCH)
        self.ytm_page.run_search(query)

    def _open_now_playing(self, tab: int | None = None):
        if tab is not None:
            self.now_tab = tab
            self.settings.setValue("now_playing/tab", tab)
            self.now_page.show_tab(tab)
        self.sidebar.nav_now.setChecked(True)
        self._on_page(Page.PLAYER)

    def _exit_now_playing(self):
        target = self._prev_page if self._prev_page != Page.PLAYER else Page.LISTEN_NOW
        btn = {
            Page.LISTEN_NOW: self.sidebar.nav_listen,
            Page.NEW: self.sidebar.nav_new,
            Page.RADIO: self.sidebar.nav_radio,
            Page.SEARCH: self.sidebar.nav_search,
            Page.RECENT: self.sidebar.nav_recent,
            Page.FAVORITES: self.sidebar.nav_favs,
            Page.PLAYLISTS: self.sidebar.nav_playlists,
            Page.SETTINGS: self.sidebar.nav_settings,
        }.get(target, self.sidebar.nav_listen)
        btn.setChecked(True)
        self._on_page(target)

    def _on_page(self, i: int):
        if self._page != Page.PLAYER and i == Page.PLAYER:
            self._prev_page = self._page
        self._page = Page(i)
        if self._page in (Page.RECENT, Page.LISTEN_NOW):
            recent = self.yt_history.recent_tracks()
            self.listen_page.set_recent(recent)
            self.recent_page.set_tracks(recent, self.yt_lib.fav_ids())

        def prepare():
            is_player = self._page == Page.PLAYER
            self.sidebar.setVisible(not (is_player and self._immersive))
            self.bar.setVisible(not is_player)
            self.back_btn.setVisible(is_player)
            self.top_status.setVisible(is_player)
            self._topbar.set_line(not is_player)
            if is_player:
                self.now_page.show_tab(self.now_tab)
            self._apply_page()

        self.pages.fade_to(self._page, prepare)

    def _on_tab(self, i: int):
        if self._page == Page.PLAYER:
            self.now_tab = i
            self.settings.setValue("now_playing/tab", i)

    def _apply_page(self):
        backdrop = self.centralWidget()
        backdrop.set_pattern(1 if self._page == Page.PLAYER else 0)
        backdrop.set_tint(self._page_tint(), glide=True)

    def _page_tint(self):
        # Apple Music uses a flat dark background on browse/library pages; glow only on Now Playing
        if not self._glow:
            return None
        if self._page == Page.PLAYER:
            return self.now_page.accent
        return None

    # ---------- playback & status ----------
    def _on_track(self, t):
        self._counted_vid = ""
        self.listen_page.set_current(t.id)
        self.new_page.set_current(t.id)
        self.recent_page.set_current(t.id)
        self.favs_page.set_current(t.id)
        self.playlists_page.set_current(t.id)
        self.ytm_page.songs.set_current(t.id)
        self.ytm_page.profile.set_current(t.id)
        self.ytm_page.album_view.set_current(t.id)
        self.ytm_page.picks.set_current(t.id)
        if is_yt(t.path):
            self.ytm.request_lyrics(t)
            self.last_song.track_started(t)
        self.bar.set_track(t)
        fav = self.yt_lib.is_favorite(t)
        self.bar.set_favorite(fav)
        self.now_page.set_favorite(fav)
        self._sync_bar_modes()
        self.session.save()

    def _on_position(self, pos: int):
        cur = self.player.current
        dur = self.player.duration() or (int(cur.duration * 1000) if cur else 0)
        self.bar.set_progress(pos, dur)
        if self.player.is_playing() and time.monotonic() - self._progress_saved > 5:
            self._progress_saved = time.monotonic()
            self.session.save_progress()    # where the song is, so a crash does not lose the place
        if cur and is_yt(cur.path) and dur > 0:
            vid = video_id(cur.path)
            if vid != self._counted_vid and pos >= min(25000, dur * 0.4):
                self._counted_vid = vid
                self.yt_history.record(cur)
                recent = self.yt_history.recent_tracks()
                self.listen_page.set_recent(recent)
                self.recent_page.set_tracks(recent, self.yt_lib.fav_ids())

    def _sync_bar_modes(self):
        self.bar.set_modes(self.player.shuffle, self.player.repeat)

    def _set_status(self, msg: str, timeout: int = 0):
        self.top_status.setText(msg)
        self.ytm_page.show_download_status(msg, timeout=timeout)
        if timeout > 0:
            QTimer.singleShot(timeout, lambda m=msg: self.top_status.text() == m and self.top_status.setText(""))

    def _show_error(self, msg: str):
        self.ytm_page.show_error(msg)
        self._set_status(msg, 6000)

    def _on_download_failed(self, vid: str, title: str, err: str):
        self._show_error(f"Download failed ({title}): {err}")
        QMessageBox.warning(self, "Download failed", f"Could not download “{title}”:\n{err}")

    # ---------- downloads & settings ----------
    def _yt_download_dir(self) -> str:
        saved = self.settings.value("ytmusic/download_dir", "", type=str)
        return saved or str(Path.home() / "Music")

    def _pick_yt_download_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose MP3 export folder", self._yt_download_dir())
        if folder:
            self.settings.setValue("ytmusic/download_dir", folder)
            self.settings_page.set_yt_download_dir(folder)

    def _set_yt_cookies(self, browser: str):
        self.settings.setValue("ytmusic/cookies_browser", browser)
        self.ytm.set_cookies_browser(browser)

    def _download_ytm_tracks(self, tracks: list):
        yt_tracks = [t for t in tracks if is_yt(t.path)]
        if yt_tracks:
            self.ytm_dl.download(yt_tracks, self._yt_download_dir(), cookies_browser=self.ytm.get_cookies_browser())

    def _set_glow(self, on: bool):
        self._glow = on
        self.settings.setValue("appearance/cover_glow", on)
        self.centralWidget().set_tint(self._page_tint(), glide=True)

    def _set_immersive(self, on: bool):
        self._immersive = bool(on)
        self.settings.setValue("appearance/immersive_player", self._immersive)
        self.now_page.set_immersive(self._immersive)
        self.sidebar.setVisible(not (self._page == Page.PLAYER and self._immersive))

    def _set_accent(self, color: str):
        chosen = theme.set_accent(color)
        self.settings.setValue("appearance/accent", chosen)
        self.settings_page.set_accent(chosen)
        app = QApplication.instance()
        app.setStyleSheet(theme.style())
        for w in app.allWidgets():
            w.update()

    def _set_restore(self, on: bool):
        self._restore = on
        self.settings.setValue("playback/restore_session", on)

    def _set_autoplay(self, on: bool):
        self._autoplay = on
        self.player._smart = on
        self.settings.setValue("playback/autoplay", on)

    # ---------- hotkeys ----------
    def _on_hotkey(self, action: str):
        p = self.player
        if action == "play_pause":
            p.toggle()
        elif action == "next":
            p.next()
        elif action == "prev":
            p.prev()
        elif action in ("seek_fwd", "seek_back"):
            ms = p.position() + (5000 if action == "seek_fwd" else -5000)
            dur = p.duration()
            p.seek_ms(max(0, min(ms, dur - 300)) if dur else max(0, ms))
        elif action in ("vol_up", "vol_down"):
            p.set_volume(round(p.volume() + (0.05 if action == "vol_up" else -0.05), 2))
        elif action == "mute":
            if p.volume() > 0.001:
                self._pre_mute = p.volume()
                p.set_volume(0.0)
            else:
                p.set_volume(self._pre_mute or 0.7)
        elif action == "shuffle":
            p.set_shuffle(not p.shuffle)
        elif action == "repeat":
            p.cycle_repeat()
        elif action == "fullscreen":
            self.toggle_fullscreen()
        elif action == "search":
            self.sidebar.search_box.setFocus(Qt.ShortcutFocusReason)
            self.sidebar.search_box.selectAll()

    # ---------- frameless window ----------
    def _place_close(self):
        if not self._ui_ready:
            return
        slot = self.controls.close_slot
        central = self.centralWidget()
        if central is None or not slot.isVisible():
            return
        pos = slot.mapTo(central, QPoint(0, 0))
        self.corner_close.place(pos.x(), pos.y(), central.width())
        self.corner_close.raise_()

    def _is_caption_at(self, p: QPoint) -> bool:
        bar_bottom = self._topbar.mapTo(self, QPoint(0, self._topbar.height())).y()
        if p.y() >= bar_bottom:
            return False
        child = self.childAt(p)
        if child is None or child is self.centralWidget() or child is self._topbar:
            return True
        return isinstance(child, QLabel) or bool(child.property("dragRegion"))

    def _is_client_at(self, p: QPoint) -> bool:
        if not self.corner_close.isVisible():
            return False
        rect = QRect(self.corner_close.mapTo(self, QPoint(0, 0)), self.corner_close.size())
        return rect.contains(p)

    def _on_caption_press(self):
        if self.sidebar.search_box.hasFocus() and self.centralWidget() is not None:
            self.centralWidget().setFocus(Qt.FocusReason.MouseFocusReason)

    def nativeEvent(self, event_type, message):
        result = frameless.handle_native_event(
            self, event_type, message, self._is_caption_at, self._is_client_at, self._on_caption_press
        )
        if result is not None:
            return result
        return super().nativeEvent(event_type, message)

    def showEvent(self, e):
        super().showEvent(e)
        if frameless.IS_WINDOWS and not self._frame_applied:
            self._frame_applied = True
            frameless.apply_frame(self)
            frameless.round_corners(self)
        QTimer.singleShot(0, self._place_close)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        frameless.place_grips(self, self._grips)
        frameless.refresh_corner_region(self)
        self._place_close()
        QTimer.singleShot(0, self._place_close)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange and hasattr(self, "controls"):
            self.controls.set_maximized(self.isMaximized())
            frameless.place_grips(self, self._grips)
            if frameless.IS_WINDOWS and not self.isMinimized():
                QTimer.singleShot(0, self._refresh_frame)

    def _refresh_frame(self):
        if frameless.IS_WINDOWS and self.isVisible() and not self.isMinimized():
            frameless.ensure_system_menu(self)
            frameless.apply_frame(self)
            frameless.refresh_corner_region(self)
            self._place_close()

    def closeEvent(self, e):
        self.hotkeys.shutdown()
        self._save_window_state()
        self.player.pause()
        self.session.save()
        super().closeEvent(e)