"""Download YouTube Music tracks with full embedded metadata, cover art, and lyrics."""
from __future__ import annotations

import base64
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from domain.track import Track
from services import ytmusic_service

log = logging.getLogger("ytmusic.download")

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _safe_filename(name: str) -> str:
    cleaned = _INVALID_CHARS.sub("_", name).strip(" .")
    return cleaned[:160] or "track"


def _fmt_lrc_time(ms: int) -> str:
    ms = max(0, int(ms))
    minutes, rem = divmod(ms, 60000)
    seconds = rem / 1000.0
    return f"[{minutes:02d}:{seconds:05.2f}]"


def lines_to_lrc(lines: list[tuple]) -> str:
    """Convert [(ms, text), ...] into standard LRC text."""
    return "\n".join(f"{_fmt_lrc_time(row[0])} {row[1]}" for row in lines if len(row) >= 2 and row[1])


def _detect_image_mime(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _normalize_cover(data: bytes | None) -> bytes | None:
    """Ensure cover art is JPEG or PNG (MP4/ID3/Ogg tools often reject WebP)."""
    if not data:
        return None
    mime = _detect_image_mime(data)
    if mime in ("image/jpeg", "image/png") and (data[:2] == b"\xff\xd8" or data[:8] == b"\x89PNG\r\n\x1a\n"):
        return data
    try:
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage
        img = QImage.fromData(data)
        if not img.isNull():
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if img.save(buf, "JPEG", 95):
                return bytes(buf.data())
    except Exception:
        pass
    return data


def _convert_to_mp3(src: Path, dst: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    cmd = [ffmpeg, "-y", "-i", str(src), "-vn", "-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3", str(dst)]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=creationflags)
    return proc.returncode == 0 and dst.is_file() and dst.stat().st_size > 0


def _embed_mp4(path: Path, meta: dict, cover: bytes | None, synced_lrc: str, plain_lyrics: str):
    from mutagen.mp4 import MP4, MP4Cover

    audio = MP4(str(path))
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    if meta.get("title"):
        tags["\xa9nam"] = [meta["title"]]
    if meta.get("artist"):
        tags["\xa9ART"] = [meta["artist"]]
        tags["aART"] = [meta.get("album_artist") or meta["artist"].split(",")[0].strip()]
    if meta.get("album"):
        tags["\xa9alb"] = [meta["album"]]
    if meta.get("year"):
        tags["\xa9day"] = [str(meta["year"])]
    if meta.get("genre"):
        tags["\xa9gen"] = [meta["genre"]]
    if meta.get("track_number"):
        tags["trkn"] = [(int(meta["track_number"]), int(meta.get("total_tracks") or 0))]
    lyrics_text = synced_lrc or plain_lyrics
    if lyrics_text:
        tags["\xa9lyr"] = [lyrics_text]
    if cover:
        mime = _detect_image_mime(cover)
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(cover, imageformat=fmt)]
    audio.save()


def _embed_vorbis(path: Path, meta: dict, cover: bytes | None, synced_lrc: str, plain_lyrics: str):
    import mutagen
    from mutagen.flac import Picture

    audio = mutagen.File(str(path))
    if audio is None:
        raise RuntimeError(f"Unsupported audio file for tagging: {path.name}")
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    if meta.get("title"):
        tags["TITLE"] = [meta["title"]]
    if meta.get("artist"):
        tags["ARTIST"] = [meta["artist"]]
        tags["ALBUMARTIST"] = [meta.get("album_artist") or meta["artist"].split(",")[0].strip()]
    if meta.get("album"):
        tags["ALBUM"] = [meta["album"]]
    if meta.get("year"):
        tags["DATE"] = [str(meta["year"])]
    if meta.get("genre"):
        tags["GENRE"] = [meta["genre"]]
    if meta.get("track_number"):
        tags["TRACKNUMBER"] = [str(meta["track_number"])]
    if synced_lrc:
        tags["SYNCEDLYRICS"] = [synced_lrc]
        tags["LYRICS"] = [synced_lrc]
    elif plain_lyrics:
        tags["LYRICS"] = [plain_lyrics]
    if plain_lyrics:
        tags["UNSYNCEDLYRICS"] = [plain_lyrics]
    if cover:
        pic = Picture()
        pic.type = 3  # Front cover
        pic.mime = _detect_image_mime(cover)
        pic.desc = "Cover"
        pic.data = cover
        tags["METADATA_BLOCK_PICTURE"] = [base64.b64encode(pic.write()).decode("ascii")]
    audio.save()


def _embed_mp3(path: Path, meta: dict, cover: bytes | None, synced_lrc: str, plain_lyrics: str):
    from mutagen.id3 import APIC, ID3, SYLT, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TPOS, TPUB, TRCK, USLT, Encoding

    try:
        tags = ID3(str(path))
    except Exception:
        tags = ID3()
    if meta.get("title"):
        tags.add(TIT2(encoding=Encoding.UTF16, text=meta["title"]))
    if meta.get("artist"):
        tags.add(TPE1(encoding=Encoding.UTF16, text=meta["artist"]))
        tags.add(TPE2(encoding=Encoding.UTF16, text=meta.get("album_artist") or meta["artist"].split(",")[0].strip()))
    if meta.get("album"):
        tags.add(TALB(encoding=Encoding.UTF16, text=meta["album"]))
    if meta.get("year"):
        tags.add(TDRC(encoding=Encoding.UTF16, text=str(meta["year"])))
    if meta.get("genre"):
        tags.add(TCON(encoding=Encoding.UTF16, text=meta["genre"]))
    if meta.get("track_number"):
        num = f"{meta['track_number']}/{meta['total_tracks']}" if meta.get("total_tracks") else str(meta["track_number"])
        tags.add(TRCK(encoding=Encoding.UTF16, text=num))
    if meta.get("disc_number"):
        dnum = f"{meta['disc_number']}/{meta['disc_count']}" if meta.get("disc_count") else str(meta["disc_number"])
        tags.add(TPOS(encoding=Encoding.UTF16, text=dnum))
    if meta.get("publisher"):
        tags.add(TPUB(encoding=Encoding.UTF16, text=meta["publisher"]))
    if synced_lrc or plain_lyrics:
        tags.add(USLT(encoding=Encoding.UTF16, lang="eng", desc="", text=synced_lrc or plain_lyrics))
    if synced_lrc:
        parsed = ytmusic_service.parse_lrc(synced_lrc)
        if parsed:
            tags.add(SYLT(encoding=Encoding.UTF16, lang="eng", format=2, type=1,
                          text=[(line, ms) for ms, line in parsed]))
    if cover:
        tags.add(APIC(encoding=Encoding.UTF16, mime=_detect_image_mime(cover), type=3, desc="Cover", data=cover))
    tags.save(str(path), v2_version=3)



def _lookup_itunes_metadata(title: str, artist: str, album: str = "") -> dict:
    """Fetch genre, track/disc numbers, album, and release year from iTunes Search API (no key required)."""
    clean_artist = (artist or "").split(",")[0].strip()
    term = f"{title} {clean_artist}".strip()
    if not term:
        return {}
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
        "term": term,
        "entity": "song",
        "limit": 6,
    })
    try:
        req = urllib.request.Request(url, headers={"User-Agent": ytmusic_service.USER_AGENT})
        with urllib.request.urlopen(req, timeout=6) as r:
            rows = (json.loads(r.read().decode("utf-8")) or {}).get("results") or []
    except Exception:
        return {}
    if not rows:
        return {}

    norm = lambda s: re.sub(r"[^\w]+", "", (s or "").lower())
    nt, na, nalb = norm(title), norm(clean_artist), norm(album)
    best = None
    best_score = -1
    for row in rows:
        rt = norm(row.get("trackName"))
        ra = norm(row.get("artistName"))
        ralb = norm(row.get("collectionName"))
        score = 0
        if nt and (rt == nt or nt in rt or rt in nt):
            score += 3
        if na and (ra == na or na in ra or ra in na):
            score += 3
        if nalb and (ralb == nalb or nalb in ralb or ralb in nalb):
            score += 2
        if score > best_score:
            best_score = score
            best = row
    if not best or best_score < 3:
        best = rows[0]

    rel = str(best.get("releaseDate") or "")
    year = int(rel[:4]) if len(rel) >= 4 and rel[:4].isdigit() else 0
    return {
        "genre": (best.get("primaryGenreName") or "").strip(),
        "album": (best.get("collectionName") or "").strip(),
        "album_artist": (best.get("collectionArtistName") or best.get("artistName") or "").strip(),
        "year": year,
        "track_number": int(best.get("trackNumber") or 0),
        "total_tracks": int(best.get("trackCount") or 0),
        "disc_number": int(best.get("discNumber") or 0),
        "disc_count": int(best.get("discCount") or 0),
    }


def embed_metadata(path: Path, meta: dict, cover: bytes | None, synced_lrc: str, plain_lyrics: str):
    ext = path.suffix.lower()
    if ext in (".m4a", ".mp4"):
        _embed_mp4(path, meta, cover, synced_lrc, plain_lyrics)
    elif ext in (".opus", ".ogg", ".flac"):
        _embed_vorbis(path, meta, cover, synced_lrc, plain_lyrics)
    elif ext == ".mp3":
        _embed_mp3(path, meta, cover, synced_lrc, plain_lyrics)


def download_track(track: Track, dest_dir: str | Path, ytm_service,
                   cookies_browser: str = "", progress_cb=None) -> str:
    """Download a YouTube Music track into `dest_dir` with full metadata, cover art, and embedded lyrics.

    Returns the final saved file path.
    """
    import yt_dlp

    vid = ytmusic_service.video_id(track.path)
    out_dir = Path(dest_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    has_ffmpeg = bool(shutil.which("ffmpeg"))

    base_name = _safe_filename(f"{track.artist} - {track.title}" if track.artist else track.title)
    url = f"https://music.youtube.com/watch?v={vid}"

    with tempfile.TemporaryDirectory(prefix="jam_dl_") as tmp:
        tmp_dir = Path(tmp)
        fmt = ("bestaudio[protocol=https]/bestaudio/best" if has_ffmpeg
               else "bestaudio[ext=m4a][protocol=https]/bestaudio[ext=m4a]/best[ext=m4a]/bestaudio/best")

        def hook(d):
            if progress_cb and d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                if total > 0:
                    progress_cb(min(99, int(done * 100 / total)))

        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": fmt,
            "outtmpl": str(tmp_dir / "raw.%(ext)s"),
            "progress_hooks": [hook],
        }
        browser = (cookies_browser or os.environ.get("JAM_YT_COOKIES_BROWSER") or "").strip()
        if browser:
            opts["cookiesfrombrowser"] = (browser,)

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)

        req_dls = info.get("requested_downloads") or []
        downloaded = Path(req_dls[0]["filepath"]) if req_dls and req_dls[0].get("filepath") else None
        if not downloaded or not downloaded.is_file():
            downloaded = next((p for p in tmp_dir.iterdir() if p.is_file() and p.name.startswith("raw.")), None)
        if downloaded is None:
            raise RuntimeError("Download did not produce an audio file.")

        raw_ext = downloaded.suffix.lower()
        target_ext = raw_ext
        staged = downloaded
        if has_ffmpeg:
            mp3_out = tmp_dir / "converted.mp3"
            if not _convert_to_mp3(downloaded, mp3_out):
                raise RuntimeError("Failed to convert audio to MP3 with FFmpeg.")
            staged = mp3_out
            target_ext = ".mp3"
        elif raw_ext == ".webm":
            raise RuntimeError("FFmpeg is required to convert WebM audio to MP3.")
        elif raw_ext in (".m4a", ".mp4"):
            target_ext = ".m4a"

        # Gather complete metadata (YTMusic + yt-dlp + iTunes Search API for genre/disc/track)
        extra = ytm_service.fetch_metadata_for_download(track)
        title = track.title or info.get("track") or info.get("title") or "Unknown"
        artist = track.artist or info.get("artist") or info.get("uploader") or ""
        album = track.album or info.get("album") or extra.get("album") or ""
        it = _lookup_itunes_metadata(title, artist, album)
        year = track.year or ytmusic_service._year_from_info(info) or extra.get("year") or it.get("year") or 0
        genre = track.genre or info.get("genre") or extra.get("genre") or it.get("genre") or ""
        meta = {
            "title": title,
            "artist": artist,
            "album": album or it.get("album") or "",
            "album_artist": extra.get("album_artist") or it.get("album_artist") or "",
            "year": year,
            "genre": genre,
            "track_number": extra.get("track_number") or info.get("track_number") or it.get("track_number") or 0,
            "total_tracks": extra.get("total_tracks") or it.get("total_tracks") or 0,
            "disc_number": info.get("disc_number") or it.get("disc_number") or 0,
            "disc_count": it.get("disc_count") or 0,
            "publisher": (info.get("label") or "").strip(),
        }

        # High-resolution cover art (1000x1000 from YTMusic, fallback to get_song / yt-dlp thumbnail)
        cover = ytmusic_service.fetch_cover(ytmusic_service.full_path(track.path))
        if not cover:
            thumb_url = info.get("thumbnail") or ""
            if not thumb_url:
                try:
                    song_info = ytm_service._client().get_song(vid)
                    thumbs = ((song_info or {}).get("videoDetails") or {}).get("thumbnail", {}).get("thumbnails") or []
                    if thumbs:
                        thumb_url = thumbs[-1].get("url") or ""
                except Exception:
                    pass
            if thumb_url:
                try:
                    req = urllib.request.Request(thumb_url, headers={"User-Agent": ytmusic_service.USER_AGENT})
                    with urllib.request.urlopen(req, timeout=12) as r:
                        cover = r.read()
                except Exception:
                    cover = None
        cover = _normalize_cover(cover)

        # Synced + plain lyrics
        synced_lrc, plain_lyrics = ytm_service.fetch_lyrics_for_download(track)

        # Embed tags into staged audio file before moving to final destination
        embed_metadata(staged, meta, cover, synced_lrc, plain_lyrics)

        final_path = out_dir / f"{base_name}{target_ext}"
        if final_path.exists():
            # Keep unique filename if another track already exists with the same name
            idx = 2
            while (out_dir / f"{base_name} ({idx}){target_ext}").exists():
                idx += 1
            final_path = out_dir / f"{base_name} ({idx}){target_ext}"

        shutil.move(str(staged), str(final_path))
        if progress_cb:
            progress_cb(100)
        return str(final_path)


class YTMDownloadManager(QObject):
    """Background download queue for YouTube Music tracks."""
    downloadStarted = Signal(str, str)          # video_id, title
    downloadProgress = Signal(str, str, int)    # video_id, title, percent
    downloadFinished = Signal(str, str, str)    # video_id, title, file_path
    downloadFailed = Signal(str, str, str)      # video_id, title, error

    def __init__(self, ytm_service, parent=None):
        super().__init__(parent)
        self._ytm = ytm_service
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="ytm-dl")
        self._lock = threading.Lock()
        self._active: set[str] = set()

    def download(self, tracks: list[Track], dest_dir: str | Path, cookies_browser: str = ""):
        for t in tracks:
            if not ytmusic_service.is_yt(t.path):
                continue
            vid = ytmusic_service.video_id(t.path)
            with self._lock:
                if vid in self._active:
                    continue
                self._active.add(vid)
            self.downloadStarted.emit(vid, t.title)
            self._pool.submit(self._run, t, vid, str(dest_dir), cookies_browser)

    def _run(self, track: Track, vid: str, dest_dir: str, cookies_browser: str):
        try:
            saved = download_track(
                track,
                dest_dir,
                self._ytm,
                cookies_browser=cookies_browser,
                progress_cb=lambda pct: self.downloadProgress.emit(vid, track.title, pct),
            )
            self.downloadFinished.emit(vid, track.title, saved)
        except Exception as e:
            import traceback
            traceback.print_exc()
            log.warning("download failed for %s (%s): %s", track.title, vid, e)
            self.downloadFailed.emit(vid, track.title, str(e))
        finally:
            with self._lock:
                self._active.discard(vid)