"""Persistent Apple Music-style Library for YouTube Music tracks: Favourites & Custom Playlists."""
import hashlib
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from app import config
from domain.track import Track

FAV_FILE = "ytm_favorites.json"
PL_FILE = "ytm_playlists.json"
log = logging.getLogger("ytmusic")


def _vid(path: str) -> str:
    return (path or "")[len("ytm://"):].split("#")[0]


def _track_id(vid: str) -> int:
    return -(int(hashlib.md5(vid.encode()).hexdigest()[:12], 16) + 1)


def _track_to_dict(t: Track) -> dict:
    return {
        "id": t.id,
        "path": t.path,
        "title": t.title,
        "artist": t.artist,
        "album": t.album,
        "added": t.added or time.time(),
        "fmt": t.fmt,
        "duration": float(t.duration or 0),
        "year": int(t.year or 0),
        "genre": t.genre or "",
    }


def _dict_to_track(d: dict) -> Track:
    path = d.get("path") or ""
    vid = _vid(path)
    tid = int(d.get("id") or (_track_id(vid) if vid else 0))
    return Track(
        id=tid,
        path=path,
        title=d.get("title") or "Unknown",
        artist=d.get("artist") or "",
        album=d.get("album") or "",
        added=float(d.get("added") or 0),
        fmt=d.get("fmt") or "YT",
        duration=float(d.get("duration") or 0),
        year=int(d.get("year") or 0),
        genre=d.get("genre") or "",
    )


class YTMLibrary(QObject):
    """Stores Favourites and user Playlists locally for YouTube Music tracks."""
    favoritesChanged = Signal()
    playlistsChanged = Signal()

    def __init__(self, parent=None, data_dir: Path | None = None):
        super().__init__(parent)
        base = data_dir or config.data_dir()
        self._fav_path = base / FAV_FILE
        self._pl_path = base / PL_FILE
        self._lock = threading.Lock()
        self._favs: list[dict] = self._load_json(self._fav_path, [])
        self._playlists: list[dict] = self._load_json(self._pl_path, [])

    @staticmethod
    def _load_json(path: Path, default):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, type(default)) else default
        except FileNotFoundError:
            return default
        except Exception as e:
            log.warning("Could not read %s: %s", path.name, e)
            return default

    @staticmethod
    def _save_json(path: Path, data):
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as e:
            log.warning("Could not save %s: %s", path.name, e)

    # ---------- Favourites ----------
    def is_favorite(self, track: Track | None) -> bool:
        if track is None:
            return False
        with self._lock:
            return any(x.get("path") == track.path for x in self._favs)

    def fav_ids(self) -> set[int]:
        with self._lock:
            return {int(x.get("id", 0)) for x in self._favs}

    def favorites(self) -> list[Track]:
        with self._lock:
            return [_dict_to_track(x) for x in self._favs]

    def toggle_favorite(self, track: Track) -> bool:
        if track is None:
            return False
        with self._lock:
            idx = next((i for i, x in enumerate(self._favs) if x.get("path") == track.path), -1)
            if idx >= 0:
                self._favs.pop(idx)
                added = False
            else:
                d = _track_to_dict(track)
                d["added"] = time.time()
                self._favs.insert(0, d)
                added = True
            self._save_json(self._fav_path, self._favs)
        self.favoritesChanged.emit()
        return added

    # ---------- Playlists ----------
    def playlists(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "tracks": [_dict_to_track(t) for t in p.get("tracks", [])],
                }
                for p in self._playlists
            ]

    def create_playlist(self, name: str) -> str:
        name = name.strip() or "New Playlist"
        pid = uuid.uuid4().hex[:10]
        with self._lock:
            self._playlists.append({"id": pid, "name": name, "tracks": []})
            self._save_json(self._pl_path, self._playlists)
        self.playlistsChanged.emit()
        return pid

    def rename_playlist(self, pid: str, name: str):
        name = name.strip()
        if not name:
            return
        with self._lock:
            for p in self._playlists:
                if p["id"] == pid:
                    p["name"] = name
                    break
            self._save_json(self._pl_path, self._playlists)
        self.playlistsChanged.emit()

    def delete_playlist(self, pid: str):
        with self._lock:
            self._playlists = [p for p in self._playlists if p["id"] != pid]
            self._save_json(self._pl_path, self._playlists)
        self.playlistsChanged.emit()

    def add_to_playlist(self, pid: str, tracks: list[Track]):
        if not tracks:
            return
        with self._lock:
            for p in self._playlists:
                if p["id"] == pid:
                    existing = {t.get("path") for t in p["tracks"]}
                    for t in tracks:
                        if t.path not in existing:
                            p["tracks"].append(_track_to_dict(t))
                            existing.add(t.path)
                    break
            self._save_json(self._pl_path, self._playlists)
        self.playlistsChanged.emit()

    def remove_from_playlist(self, pid: str, index: int):
        with self._lock:
            for p in self._playlists:
                if p["id"] == pid and 0 <= index < len(p["tracks"]):
                    p["tracks"].pop(index)
                    break
            self._save_json(self._pl_path, self._playlists)
        self.playlistsChanged.emit()
