"""Keeps the last song that was played on disk, so it can be continued without internet.

What is kept (one song only, in <data dir>/last_song):
  audio.<ext>   the whole audio file (downloaded in the background a few seconds after the song starts)
  cover_small / cover_full   the two cover pictures
  meta.json     the song (title, artist, album, year, duration ...), its synced lyrics and the audio format

The position the song was left at is saved by SessionService (every few seconds and on exit).
When the app starts again, PlayerService asks `local_audio(video id)`: when it is the cached song, the file is
played directly and nothing is asked from YouTube. The covers and the lyrics are put back into the in-memory caches
of YTMusicService (`seed`), so they show up without the network too.

The previous song stays on disk until the next one has been downloaded completely, so closing the app in the
middle of a download never leaves nothing behind.
"""
import dataclasses
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request

from app import config
from domain.track import Track
from services import ytmusic_service

DELAY_S = 6            # the song must have played this long before it is downloaded (skipping through songs costs nothing)
CHUNK = 2 * 1024 * 1024
TIMEOUT = 20
FOLDER = "last_song"
META = "meta.json"
_EXT = {"audio/webm": ".webm", "audio/mp4": ".m4a", "audio/ogg": ".ogg"}
_TOTAL = re.compile(r"bytes\s+\d+-\d+/(\d+)")

log = logging.getLogger("ytmusic.last_song")


class LastSongStore:
    def __init__(self, ytm, root=None):
        self._ytm = ytm
        self._dir = (root if root is not None else config.data_dir()) / FOLDER
        self._lock = threading.Lock()
        self._gen = 0                       # grows with every new song: a download of an older one stops
        self._meta = self._read_meta()

    # ---------------------------------------------------------------- reading
    def _read_meta(self) -> dict:
        try:
            data = json.loads((self._dir / META).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def local_audio(self, vid: str) -> str | None:
        """Path of the saved audio file when `vid` is the saved song and the file is complete, else None."""
        with self._lock:
            m = self._meta
            if not m.get("complete") or m.get("vid") != vid:
                return None
            f = self._dir / str(m.get("file", ""))
        try:
            if f.is_file() and f.stat().st_size == int(m.get("size", -1)):
                return str(f)
        except OSError:
            pass
        return None

    def track(self) -> Track | None:
        """The saved song as a Track (the session stores it as well; this is the fallback)."""
        try:
            return Track(**self._meta["track"])
        except Exception:
            return None

    def seed(self):
        """Puts the saved covers and lyrics into the in-memory caches (call once at start, before the song is shown)."""
        m = self._meta
        if not m.get("complete"):
            return
        t = self.track()
        if t is None:
            return
        for key, path in (("cover_small", t.path), ("cover_full", t.path + ytmusic_service.FULL)):
            try:
                data = (self._dir / m[key]).read_bytes() if m.get(key) else b""
            except OSError:
                data = b""
            if data:
                ytmusic_service.seed_cover(path, data)
        lines = m.get("lyrics")
        if isinstance(lines, list) and lines:
            self._ytm.seed_lyrics(t.path, [tuple(x) for x in lines])

    # ---------------------------------------------------------------- writing
    def track_started(self, track: Track):
        """A song started playing: after DELAY_S seconds it is saved (unless it is the saved one already)."""
        if not ytmusic_service.is_yt(track.path):
            return
        vid = ytmusic_service.video_id(track.path)
        with self._lock:
            self._gen += 1
            gen = self._gen
            if self._meta.get("complete") and self._meta.get("vid") == vid:
                return
        threading.Thread(target=self._job, args=(gen, track, vid), daemon=True, name="last-song").start()

    def lyrics_ready(self, path: str, lines: list):
        """Lyrics of a song arrived: kept with the saved song (when it is that one)."""
        if not lines:
            return
        with self._lock:
            if self._meta.get("path") != path:
                return
            self._meta["lyrics"] = [list(x) for x in lines]
            self._write_meta()

    def _write_meta(self):
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp = self._dir / (META + ".tmp")
            tmp.write_text(json.dumps(self._meta, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._dir / META)
        except OSError as e:
            log.warning("could not save the last song info: %s", e)

    def _alive(self, gen: int) -> bool:
        return gen == self._gen

    def _wait(self, gen: int, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not self._alive(gen):
                return False
            time.sleep(0.25)
        return self._alive(gen)

    def _job(self, gen: int, track: Track, vid: str):
        tmp = self._dir / "tmp"
        try:
            if not self._wait(gen, DELAY_S):
                return
            found = None
            for _ in range(60):             # the stream is looked up when the song starts: wait for it
                found = self._ytm._found.get(vid)
                if found or not self._alive(gen):
                    break
                time.sleep(0.5)
            if not found or not self._alive(gen):
                return
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True, exist_ok=True)
            ext = _EXT.get(found.get("mime") or "", ".audio")
            size = self._download(gen, vid, found, tmp / ("audio" + ext))
            if size is None or not self._alive(gen):
                return
            covers = {}
            for key, p in (("cover_small", track.path), ("cover_full", track.path + ytmusic_service.FULL)):
                data = ytmusic_service.fetch_cover(p)
                if data:
                    (tmp / key).write_bytes(data)
                    covers[key] = key
            meta = {"vid": vid, "path": track.path, "track": dataclasses.asdict(track), "file": "audio" + ext,
                    "size": size, "mime": found.get("mime") or "", "complete": True,
                    "lyrics": [list(x) for x in (self._ytm._lyrics.get(track.path) or [])], **covers}
            with self._lock:
                if not self._alive(gen):
                    return
                for old in self._dir.iterdir():     # the previous song goes now that the new one is complete
                    if old.name != "tmp":
                        try:
                            old.unlink() if old.is_file() else shutil.rmtree(old, ignore_errors=True)
                        except OSError:
                            pass
                for f in tmp.iterdir():
                    os.replace(f, self._dir / f.name)
                self._meta = meta
                self._write_meta()
            log.info("saved the last song %s (%d kB)", vid, size // 1024)
        except Exception as e:
            log.warning("could not save the last song: %s", e)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---------------------------------------------------------------- download
    def _request(self, found: dict, start: int, end: int):
        headers = {k: v for k, v in (found.get("headers") or {}).items() if k.lower() not in ("range", "accept-encoding")}
        headers["Accept-Encoding"] = "identity"
        headers["Range"] = f"bytes={start}-{end}"
        return urllib.request.urlopen(urllib.request.Request(found["url"], headers=headers), timeout=TIMEOUT)

    def _download(self, gen: int, vid: str, found: dict, dest) -> int | None:
        """Downloads the whole audio file in chunks (like the stream proxy); returns its size, None when it failed."""
        size = int(found.get("size") or 0)
        pos, fails, refreshed = 0, 0, False
        with open(dest, "wb") as out:
            while self._alive(gen) and (not size or pos < size):
                end = pos + CHUNK - 1 if not size else min(pos + CHUNK - 1, size - 1)
                try:
                    with self._request(found, pos, end) as r:
                        if r.status == 200 and pos > 0:
                            raise RuntimeError("the server ignored the Range header")
                        if not size:
                            m = _TOTAL.search(r.headers.get("Content-Range") or "")
                            size = int(m.group(1)) if m else 0
                        data = r.read()
                    if not data:
                        raise RuntimeError("empty answer")
                    out.write(data)
                    pos += len(data)
                    fails = 0
                    if not size and r.status == 200:    # no Range support and no size: that was everything
                        size = pos
                except urllib.error.HTTPError as e:
                    if e.code in (401, 403, 404, 410) and not refreshed:
                        refreshed = True                # the URL expired: ask for a new one once
                        try:
                            found = self._ytm._extract(vid)
                            continue
                        except Exception:
                            return None
                    return None
                except (urllib.error.URLError, OSError, RuntimeError) as e:
                    fails += 1
                    log.debug("last song download: %s", e)
                    if fails >= 4:
                        return None
                    time.sleep(1.0)
        return pos if size and pos == size else None