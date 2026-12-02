"""Small local HTTP proxy that feeds the audio of a YouTube Music song to QMediaPlayer.

Why: the stream URLs of googlevideo only work well for the client that asked for them. Qt's ffmpeg backend opens
them with its own headers and big range requests, and googlevideo cuts the connection after a while, which shows up
as "Demuxing failed -5 I/O error" in the middle of a song. Here the app itself talks to googlevideo: it sends the
headers yt-dlp gave, asks for the data in chunks of a few MB (what the YouTube player does), retries a chunk that
broke, and asks yt-dlp for a fresh URL when the old one expired. QMediaPlayer only ever sees a plain
http://127.0.0.1:<port>/s/<videoId> URL that supports Range, so seeking works as for a normal file.
"""
import atexit
import glob
import http.client
import http.server
import logging
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request

CHUNK = 4 * 1024 * 1024     # bytes asked from googlevideo per request (it refuses ranges much bigger than ~10 MB)
BLOCK = 64 * 1024           # bytes copied to the player at a time
TIMEOUT = 15                # seconds without an answer from googlevideo
MAX_FAILS = 4               # consecutive attempts without progress before the connection is dropped
KEEP_SONGS = 6              # songs whose downloaded audio is kept (the playing one and the last few before it)
CACHE_PREFIX = "jam_ytm_"   # name of the temporary cache files
_PATH = re.compile(r"/s/([\w-]{6,20})")
_RANGE = re.compile(r"bytes=(\d*)-(\d*)")
_TOTAL = re.compile(r"bytes\s+\d+-\d+/(\d+)")

log = logging.getLogger("ytmusic.proxy")


class _Gone(Exception):
    """The player closed its connection (a seek, a new song ...): nothing more to send."""


class _Cache:
    """What was downloaded of one song, in a temporary file, so a rewind (or a seek back) is answered from the disk
    instead of asking YouTube again. `have` is the sorted list of [start, end) byte ranges that are in the file."""

    def __init__(self):
        self._lock = threading.Lock()
        self._have: list[list[int]] = []
        self._f = None
        self._path = ""
        try:
            fd, self._path = tempfile.mkstemp(prefix=CACHE_PREFIX, suffix=".cache")
            self._f = os.fdopen(fd, "r+b")
        except OSError as e:     # no cache is not a problem: the song then streams like before
            log.warning("no stream cache: %s", e)

    def covered(self, pos: int) -> int:
        """End (exclusive) of the cached range that contains `pos`, 0 when `pos` is not cached."""
        with self._lock:
            if self._f is not None:
                for a, b in self._have:
                    if a <= pos < b:
                        return b
            return 0

    def next_start(self, pos: int) -> int:
        """Start of the first cached range after `pos` (0 = none): downloading stops there, it is on disk already."""
        with self._lock:
            return next((a for a, _ in self._have if a > pos), 0) if self._f is not None else 0

    def read(self, pos: int, n: int) -> bytes:
        with self._lock:
            if self._f is None:
                return b""
            try:
                self._f.seek(pos)
                return self._f.read(n)
            except (OSError, ValueError):
                return b""

    def write(self, pos: int, data: bytes):
        with self._lock:
            if self._f is None or not data:
                return
            try:
                self._f.seek(pos)
                self._f.write(data)
                self._f.flush()
            except (OSError, ValueError):
                return
            a, b, merged = pos, pos + len(data), []
            for x, y in self._have:     # merge with the ranges it touches
                if y < a or x > b:
                    merged.append([x, y])
                else:
                    a, b = min(a, x), max(b, y)
            merged.append([a, b])
            merged.sort()
            self._have = merged

    def reset(self):
        """The file on the server changed (another format after a refresh): what was kept is useless."""
        with self._lock:
            self._have = []

    def close(self):
        with self._lock:
            f, self._f, self._have = self._f, None, []
        if f is not None:
            try:
                f.close()
                os.remove(self._path)
            except OSError:
                pass


class _Entry:
    def __init__(self, url, headers, mime, size, refresh):
        self.cache = _Cache()
        self.url = url
        self.headers = dict(headers or {})
        self.mime = mime or "application/octet-stream"
        self.size = int(size or 0)
        self.refresh = refresh          # () -> {"url": ..., "headers": ...}, called when the URL stopped working
        self.lock = threading.Lock()
        self.refreshed = 0.0


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):   # a player that hangs up is normal: no traceback on the console
        pass


class StreamProxy:
    def __init__(self):
        self._entries: dict[str, _Entry] = {}   # oldest first: the songs that are dropped first when there are too many
        self._lock = threading.Lock()
        self._server = None

    # ---- used by YTMusicService ----
    def register(self, vid: str, url: str, headers: dict, mime: str = "", size: int = 0, refresh=None) -> str:
        """Makes the stream of `vid` available locally and returns the URL to give to QMediaPlayer."""
        port = self._ensure_server()
        entry = _Entry(url, headers, mime, size, refresh)
        with self._lock:
            old = self._entries.pop(vid, None)
            if old is not None:
                if size and old.size == size:   # the same file again: keep what was downloaded of it
                    entry.cache.close()
                    entry.cache = old.cache
                else:
                    old.cache.close()
            self._entries[vid] = entry
            while len(self._entries) > KEEP_SONGS:
                self._entries.pop(next(iter(self._entries))).cache.close()
        return f"http://127.0.0.1:{port}/s/{vid}"

    def close(self):
        """Deletes the cache files (also done when the app ends)."""
        with self._lock:
            for e in self._entries.values():
                e.cache.close()
            self._entries.clear()

    def _ensure_server(self) -> int:
        with self._lock:
            if self._server is None:
                owner = self

                class Handler(_Handler):
                    proxy = owner

                for old in glob.glob(os.path.join(tempfile.gettempdir(), CACHE_PREFIX + "*.cache")):
                    try:    # left behind by an app that crashed: gone after a day
                        if time.time() - os.path.getmtime(old) > 86400:
                            os.remove(old)
                    except OSError:
                        pass
                atexit.register(self.close)
                srv = _Server(("127.0.0.1", 0), Handler)
                threading.Thread(target=srv.serve_forever, daemon=True, name="ytm-proxy").start()
                self._server = srv
            return self._server.server_address[1]

    def entry(self, vid: str):
        with self._lock:
            return self._entries.get(vid)

    def refresh(self, entry: _Entry) -> bool:
        """A fresh URL for a stream whose URL stopped working (only one thread does the lookup)."""
        if entry.refresh is None:
            return False
        with entry.lock:
            if time.time() - entry.refreshed < 5:   # another request just did it
                return True
            try:
                fresh = entry.refresh()
                entry.url = fresh["url"]
                entry.headers = dict(fresh.get("headers") or entry.headers)
                new_size = int(fresh.get("size") or 0)
                if new_size and entry.size and new_size != entry.size:
                    entry.cache.reset()     # not the same file any more
                    entry.size = new_size
                entry.refreshed = time.time()
                return True
            except Exception as e:
                log.warning("could not refresh the stream URL: %s", e)
                return False


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    proxy: StreamProxy = None

    def log_message(self, *args):   # no console noise
        pass

    def do_GET(self):
        self._serve(True)

    def do_HEAD(self):
        self._serve(False)

    # ---- request ----
    def _serve(self, with_body: bool):
        m = _PATH.fullmatch(self.path.split("?")[0])
        entry = self.proxy.entry(m.group(1)) if m else None
        if entry is None:
            self.send_error(404)
            return
        try:
            size = self._size(entry)
        except Exception as e:
            log.warning("could not read the size of the stream: %s", e)
            self.send_error(502)
            return
        start, end, status = 0, size - 1, 200
        rng = _RANGE.fullmatch((self.headers.get("Range") or "").strip())
        if rng and (rng.group(1) or rng.group(2)):
            a, b = rng.groups()
            if a == "":                                     # "the last b bytes"
                start = max(0, size - int(b))
            else:
                start = int(a)
                if b:
                    end = min(int(b), size - 1)
            status = 206
        if start >= size or start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(status)
        self.send_header("Content-Type", entry.mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if not with_body:
            return
        try:
            self._stream(entry, start, end)
        except _Gone:
            self.close_connection = True
        except Exception as e:
            log.warning("stream interrupted at the source: %s", e)
            self.close_connection = True    # the player sees a short body and reconnects / reports an error

    # ---- googlevideo side ----
    def _open(self, entry: _Entry, start: int, end: int):
        for attempt in (0, 1):
            headers = {k: v for k, v in entry.headers.items() if k.lower() not in ("range", "accept-encoding")}
            headers["Accept-Encoding"] = "identity"
            headers["Range"] = f"bytes={start}-{end}"
            try:
                return urllib.request.urlopen(urllib.request.Request(entry.url, headers=headers), timeout=TIMEOUT)
            except urllib.error.HTTPError as e:
                if attempt == 0 and e.code in (401, 403, 404, 410) and self.proxy.refresh(entry):
                    continue    # the URL had expired: try again with the new one
                raise

    def _size(self, entry: _Entry) -> int:
        if entry.size:
            return entry.size
        with self._open(entry, 0, 0) as r:
            total = _TOTAL.search(r.headers.get("Content-Range") or "")
            size = int(total.group(1)) if total else int(r.headers.get("Content-Length") or 0)
        if size <= 0:
            raise RuntimeError("unknown stream size")
        entry.size = size
        return size

    def _write(self, data: bytes):
        try:
            self.wfile.write(data)
        except (ConnectionError, OSError):
            raise _Gone()

    def _stream(self, entry: _Entry, start: int, end: int):
        cache = entry.cache
        pos, fails = start, 0
        while pos <= end:
            stop = min(cache.covered(pos), end + 1)
            if stop > pos:      # already downloaded: straight from the disk
                while pos < stop:
                    data = cache.read(pos, min(BLOCK, stop - pos))
                    if not data:
                        break
                    self._write(data)
                    pos += len(data)
                continue
            before = pos
            cend = min(pos + CHUNK - 1, end)
            nxt = cache.next_start(pos)
            if nxt:
                cend = min(cend, nxt - 1)   # from there on it is on the disk
            try:
                with self._open(entry, pos, cend) as r:
                    if r.status == 200 and pos > 0:
                        raise RuntimeError("the server ignored the Range header")
                    while pos <= cend:
                        block = r.read(min(BLOCK, cend - pos + 1))
                        if not block:
                            break
                        cache.write(pos, block)     # kept even if the player hangs up right now
                        self._write(block)
                        pos += len(block)
            except _Gone:
                raise
            except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
                log.warning("googlevideo read failed at %s: %s", pos, e)
            if pos > before:
                fails = 0
            else:
                fails += 1
                if fails >= MAX_FAILS:
                    raise ConnectionError("no more data from googlevideo")
                time.sleep(0.3 * fails)