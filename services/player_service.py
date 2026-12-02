import dataclasses
import random

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from services import ytmusic_service
from domain.track import Track


RADIO_LOW = 3  # the radio is asked for when this many songs or fewer are left after the current one


class PlayerService(QObject):
    trackChanged = Signal(object)
    trackMetaChanged = Signal(object)  # the current track got more details (the release year of a YT song)
    positionChanged = Signal(int)
    durationChanged = Signal(int)
    playingChanged = Signal(bool)
    volumeChanged = Signal(float)
    modesChanged = Signal()
    streamError = Signal(str)  # a YouTube Music song could not be found / played
    queueChanged = Signal()  # songs were added to the queue by the smart autoplay

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        self._queue: list[Track] = []
        self._index = -1
        self._pending_seek: int | None = None
        self._shuffle = False
        self._repeat = "off"  # off | all | one
        self._orig: list[Track] = []  # queue order before shuffling
        self._player.positionChanged.connect(lambda v: self.positionChanged.emit(int(v)))
        self._player.durationChanged.connect(lambda v: self.durationChanged.emit(int(v)))
        self._player.playbackStateChanged.connect(
            lambda s: self.playingChanged.emit(s == QMediaPlayer.PlaybackState.PlayingState))
        self._player.mediaStatusChanged.connect(self._on_status)
        self._player.errorOccurred.connect(self._on_error)
        self._resolver = None      # YTMusicService, set by attach_resolver()
        self._offline = None       # LastSongStore: the audio of the last song saved on disk, set by attach_offline()
        self._stream_for = None    # video id whose stream URL is being looked up
        self._autoplay = False
        self._retries = 0          # automatic recoveries of the YT song on screen after a broken stream
        self._smart = True         # smart autoplay: a YT queue that runs low is extended with the radio of the song
        self._radio_for = None     # video id whose radio is being looked up
        self._radio_done: set[str] = set()  # video ids whose radio was already added (or came back empty)
        self._wait_radio = False   # the queue ended while the radio was still coming: go on when it arrives

    # --- state ---
    @property
    def current(self) -> Track | None:
        return self._queue[self._index] if 0 <= self._index < len(self._queue) else None

    @property
    def queue(self) -> list[Track]:
        return self._queue

    @property
    def index(self) -> int:
        return self._index

    @property
    def orig_queue(self) -> list[Track]:
        """The queue in its order before shuffling (empty while shuffle is off)."""
        return self._orig

    @property
    def smart(self) -> bool:
        return self._smart

    @property
    def shuffle(self) -> bool:
        return self._shuffle

    @property
    def repeat(self) -> str:
        return self._repeat

    def position(self) -> int:
        return self._player.position()

    def duration(self) -> int:
        return self._player.duration()

    def is_playing(self) -> bool:
        return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    # --- control ---
    def play_queue(self, tracks: list[Track], index: int = 0):
        self._orig = []
        self._radio_for, self._wait_radio = None, False
        self._radio_done.clear()
        self._queue = list(tracks)
        if self._shuffle and 0 <= index < len(self._queue):
            self._orig = list(self._queue)
            picked = self._queue.pop(index)
            random.shuffle(self._queue)
            self._queue.insert(0, picked)
            index = 0
        self._load(index, autoplay=True)

    def enqueue(self, tracks: list[Track]):
        """Add songs to the end of the queue (starts playing them when nothing is queued)."""
        if not tracks:
            return
        if not self._queue or self._index < 0:
            self.play_queue(tracks, 0)
            return
        self._queue.extend(tracks)
        if self._orig:
            self._orig.extend(tracks)

    def play_index(self, index: int):
        """Jump to a position of the current queue without touching its order."""
        self._load(index, autoplay=True)

    def shuffle_all(self, tracks: list[Track]):
        q = list(tracks)
        random.shuffle(q)
        if q:
            self.play_queue(q, 0)

    def restore(self, tracks: list[Track], index: int, position_ms: int,
                orig: list[Track] | None = None, shuffle: bool = False, repeat: str = "off"):
        """Bring back the queue of the last session (same order, shuffle and repeat), paused at `position_ms`."""
        self._queue = list(tracks)
        self._orig = list(orig) if (shuffle and orig) else []
        self._shuffle = shuffle and bool(self._orig)  # shuffle without its original order could not be undone
        self._repeat = repeat if repeat in ("off", "all", "one") else "off"
        self._load(index, autoplay=False, seek=position_ms)
        self.modesChanged.emit()

    def _load(self, index: int, autoplay: bool, seek: int = 0):
        if not (0 <= index < len(self._queue)):
            return
        self._index = index
        self._pending_seek = seek or None
        self._retries = 0
        self._wait_radio = False
        cur = self.current
        self._maybe_radio()
        if ytmusic_service.is_yt(cur.path):  # a YouTube Music song: its stream URL is looked up first
            full = ytmusic_service.with_year(cur)  # the release year may have been found since the search
            if full is not cur:
                self._queue[index] = cur = full
            self._player.stop()
            self._player.setSource(QUrl())
            self.trackChanged.emit(cur)
            self._autoplay = autoplay
            if self._resolver is None:
                self.streamError.emit("YouTube Music is not available.")
                return
            vid = ytmusic_service.video_id(cur.path)
            local = self._offline.local_audio(vid) if self._offline is not None else None
            if local:  # the last song was saved on disk: no internet needed to play (or continue) it
                self._stream_for = None
                self._player.setSource(QUrl.fromLocalFile(local))
                if autoplay:
                    self._player.play()
                self._prefetch_next()
                return
            self._stream_for = vid
            self._resolver.resolve(self._stream_for)
            return
        self._stream_for = None
        self._player.setSource(QUrl.fromLocalFile(cur.path))
        self.trackChanged.emit(self.current)
        if autoplay:
            self._player.play()

    def set_smart(self, on: bool):
        """Smart autoplay on / off (YouTube Music songs only)."""
        self._smart = bool(on)
        if on:
            self._maybe_radio()

    def _maybe_radio(self):
        """Few songs left after the current YT song: ask for its radio, to be added at the end of the queue."""
        cur = self.current
        if (not self._smart or self._resolver is None or self._repeat != "off" or cur is None
                or not ytmusic_service.is_yt(cur.path) or len(self._queue) - self._index - 1 > RADIO_LOW):
            return
        vid = ytmusic_service.video_id(cur.path)
        if vid in self._radio_done or self._radio_for == vid:
            return
        self._radio_for = vid
        self._resolver.radio(vid)

    def _on_radio(self, vid: str, tracks: list):
        if self._radio_for != vid:  # a new queue was started meanwhile: this radio belongs to the old one
            return
        self._radio_for = None
        self._radio_done.add(vid)
        have = {t.path for t in self._queue}
        new = []
        for t in tracks:
            if t.path not in have:
                have.add(t.path)
                new.append(t)
        if new:
            self._queue.extend(new)
            if self._orig:
                self._orig.extend(new)
            self.queueChanged.emit()
            self._prefetch_next()
        if self._wait_radio:  # the queue had already ended while waiting
            self._wait_radio = False
            if new:
                self.next()

    def attach_offline(self, store):
        """The store that keeps the last played song on disk (see services/last_song.py)."""
        self._offline = store

    def attach_resolver(self, service):
        """The YouTube Music service that turns a song into a stream URL."""
        self._resolver = service
        service.streamReady.connect(self._on_stream_ready, Qt.QueuedConnection)
        service.streamFailed.connect(self._on_stream_failed, Qt.QueuedConnection)
        service.yearFound.connect(self._on_year_found, Qt.QueuedConnection)
        service.radioReady.connect(self._on_radio, Qt.QueuedConnection)

    def _on_year_found(self, vid: str, year: int):
        """yt-dlp found the release year of a song that had none: put it in the queue and tell the screens."""
        path = ytmusic_service.SCHEME + vid
        for q in (self._queue, self._orig):
            for i, t in enumerate(q):
                if t.path == path and not t.year:
                    q[i] = dataclasses.replace(t, year=year)
        cur = self.current
        if cur is not None and cur.path == path:
            self.trackMetaChanged.emit(cur)

    def _on_stream_ready(self, vid: str, url: str):
        if self._stream_for != vid:  # the user already moved on to another song
            return
        self._stream_for = None
        self._player.setSource(QUrl(url))
        if self._autoplay:
            self._player.play()
        self._prefetch_next()

    def _prefetch_next(self):
        """Looks the stream of the next YT song up already, so the change of song has no wait."""
        if self._resolver is None or self._repeat == "one" or not self._queue:
            return
        i = self._index + 1
        if i >= len(self._queue):
            if self._repeat != "all":
                return
            i = 0
        nxt = self._queue[i]
        if ytmusic_service.is_yt(nxt.path):
            self._resolver.prefetch(ytmusic_service.video_id(nxt.path))

    def _on_stream_failed(self, vid: str, message: str):
        if self._stream_for == vid:
            self._stream_for = None
            self.streamError.emit(message)

    def _on_error(self, error, message: str):
        cur = self.current
        if cur is not None and ytmusic_service.is_yt(cur.path) and message:
            if self._retries < 2 and self._resolver is not None:
                # the stream broke (network, expired URL ...): look the stream up again and go on from the same second
                self._retries += 1
                self._pending_seek = max(self._player.position(), 0) or None
                self._autoplay = True
                self._stream_for = ytmusic_service.video_id(cur.path)
                self._resolver.resolve(self._stream_for)
                return
            self.streamError.emit(f"Could not play this song: {message}")

    def play(self):
        if self.current:
            self._player.play()

    def pause(self):
        self._player.pause()

    def toggle(self):
        self.pause() if self.is_playing() else self.play()

    def next(self):
        if self._index + 1 < len(self._queue):
            self._load(self._index + 1, autoplay=True)
        elif self._repeat == "all" and self._queue:
            self._load(0, autoplay=True)
        elif self._radio_for is not None:  # the radio is still on its way: wait for it instead of stopping
            self._wait_radio = True
        else:
            self._player.stop()

    def prev(self):
        if self.position() > 3000 or self._index <= 0:
            self.seek_ms(0)
        else:
            self._load(self._index - 1, autoplay=True)

    def seek_ms(self, ms: int):
        self._player.setPosition(int(ms))

    def seek_ratio(self, r: float):
        if self.duration() > 0:
            self.seek_ms(int(self.duration() * r))

    def set_volume(self, v: float):
        self._audio.setVolume(min(1.0, max(0.0, v)))
        self.volumeChanged.emit(self._audio.volume())

    def volume(self) -> float:
        return self._audio.volume()

    def set_shuffle(self, on: bool):
        if on == self._shuffle:
            return
        self._shuffle = on
        cur = self.current
        if on:
            self._orig = list(self._queue)
            start = self._index + 1 if cur else 0
            rest = self._queue[start:]
            random.shuffle(rest)
            self._queue[start:] = rest
        elif self._orig:
            self._queue = self._orig
            self._orig = []
            if cur:
                self._index = next((i for i, t in enumerate(self._queue) if t.id == cur.id), self._index)
        self.modesChanged.emit()

    def cycle_repeat(self):
        self._repeat = {"off": "all", "all": "one", "one": "off"}[self._repeat]
        self.modesChanged.emit()

    def _on_status(self, status):
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self._pending_seek is not None:
            self._player.setPosition(self._pending_seek)
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self._repeat == "one":
                self.seek_ms(0)
                self._player.play()
            else:
                self.next()