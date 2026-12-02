"""The YouTube Music songs that were played, remembered between runs."""
import hashlib
import json
import logging
import os
import random
import threading
import time
from pathlib import Path

from app import config
from domain.track import Track
from services import ytmusic_service

FILE = "ytm_history.json"
MAX_SONGS = 300
HALF_LIFE = 21 * 86400
log = logging.getLogger("ytmusic")


def _vid(path: str) -> str:
    return (path or "")[len("ytm://"):].split("#")[0]


def _track_id(vid: str) -> int:
    return -(int(hashlib.md5(vid.encode()).hexdigest()[:12], 16) + 1)


class YTHistory:
    def __init__(self, path=None):
        self._path = Path(path) if path else config.data_dir() / FILE
        self._lock = threading.Lock()
        self._songs: dict[str, dict] = self._load()

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except Exception as e:
            log.warning("the YT Music history could not be read: %s", e)
            return {}
        if not isinstance(data, dict):
            return {}
        songs = {k: v for k, v in data.items() if isinstance(v, dict)}
        ytmusic_service.remember_thumb_urls({
            vid: s["thumb"] for vid, s in songs.items() if isinstance(s.get("thumb"), str)
        })
        return songs

    def _save(self):
        tmp = self._path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self._songs, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as e:
            log.warning("the YT Music history could not be saved: %s", e)

    @staticmethod
    def _score(song: dict, now: float) -> float:
        age = max(0.0, now - float(song.get("last", 0) or 0))
        return int(song.get("count", 0) or 0) * 0.5 ** (age / HALF_LIFE)

    def __len__(self) -> int:
        with self._lock:
            return len(self._songs)

    def record(self, track):
        vid = _vid(track.path)
        if not vid:
            return
        now = time.time()
        thumbs = ytmusic_service.thumb_urls_for([track.path])
        with self._lock:
            song = self._songs.get(vid) or {}
            self._songs[vid] = {
                "title": track.title,
                "artist": track.artist,
                "album": getattr(track, "album", "") or song.get("album", ""),
                "duration": float(getattr(track, "duration", 0) or song.get("duration", 0) or 0),
                "year": int(getattr(track, "year", 0) or song.get("year", 0) or 0),
                "thumb": thumbs.get(vid) or song.get("thumb", ""),
                "count": int(song.get("count", 0) or 0) + 1,
                "last": now,
            }
            if len(self._songs) > MAX_SONGS:
                ranked = sorted(self._songs, key=lambda v: self._score(self._songs[v], now), reverse=True)
                self._songs = {v: self._songs[v] for v in ranked[:MAX_SONGS]}
            self._save()

    def recent_tracks(self, limit: int = 50) -> list[Track]:
        """Most recently played tracks as Track objects."""
        with self._lock:
            items = sorted(self._songs.items(), key=lambda kv: float(kv[1].get("last", 0) or 0), reverse=True)
        ytmusic_service.remember_thumb_urls({
            vid: s["thumb"] for vid, s in items[:limit] if isinstance(s.get("thumb"), str)
        })
        out = []
        for vid, s in items[:limit]:
            out.append(Track(
                id=_track_id(vid),
                path=f"ytm://{vid}",
                title=s.get("title") or "Unknown",
                artist=s.get("artist") or "",
                album=s.get("album") or "",
                added=float(s.get("last", 0) or 0),
                fmt="YT",
                duration=float(s.get("duration", 0) or 0),
                year=int(s.get("year", 0) or 0),
            ))
        return out

    def seeds(self, n: int) -> list[dict]:
        now = time.time()
        with self._lock:
            ranked = sorted(((self._score(s, now), vid, s) for vid, s in self._songs.items()), reverse=True)
        pool, artists = [], set()
        for _, vid, s in ranked:
            artist = (s.get("artist") or "").split(",")[0].strip().casefold()
            if artist and artist in artists:
                continue
            if artist:
                artists.add(artist)
            pool.append({"id": vid, "title": s.get("title", ""), "artist": s.get("artist", "")})
            if len(pool) >= n * 3:
                break
        return random.sample(pool, min(n, len(pool)))