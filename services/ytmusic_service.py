"""YouTube Music as a second source of songs (experimental, separate from the local library).

Search goes through `ytmusicapi` (the unofficial YouTube Music API) and the audio stream of a song comes from
`yt-dlp`. Both are installed with:  pip install ytmusicapi yt-dlp
A YouTube Music song is a normal Track whose path is "ytm://<videoId>" and whose id is negative, so it never
clashes with a track of the local library; the existing lists, the mini player and the Player page work with it.

Quality: yt-dlp takes the best audio YouTube offers for the account. Without Premium that is about 130-160 kb/s
(opus). With a Premium account, set the environment variable JAM_YT_COOKIES_BROWSER to the browser you are logged
in with (chrome, firefox, edge ...) and yt-dlp can use the 256 kb/s stream.
"""
import dataclasses
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal

from app import config
from domain.track import Track
from services.ytm_proxy import StreamProxy

SCHEME = "ytm://"
STREAM_TTL = 20 * 60          # seconds a resolved stream URL is reused (they expire after some hours)
INSTALL_HINT = "Install the packages first:  pip install ytmusicapi yt-dlp"
USER_AGENT = "Mozilla/5.0 (JA Music, experimental)"
_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
COVER_SMALL = 160             # px: the cover in the lists (search results, queue, mini player): small and quick to download
COVER_FULL = 1000             # px: the cover of the song on the Player page (the original is 1200 px at most)
FULL = "#hq"                  # suffix of a path that stands for the full-size cover: "ytm://<id>#hq"
ALBUM_RETRY = 90              # seconds before an album whose year could not be read is asked for again
SUGGEST_WORDS = 6             # suggested words shown under the search box
SUGGEST_SONGS = 3             # top songs shown under the search box
SONGS_FIRST = 5               # top songs of an artist looked up before the profile is shown (= the ones visible)
ARTIST_CACHE = 30             # artist profiles kept in memory
RELEASE_CACHE = 40            # full album / single lists kept in memory
SUGGEST_CACHE = 150           # typed texts whose suggestions are kept (so backspace is instant)
QUICK_SEEDS = 4               # played songs that Quick picks asks a radio for
QUICK_PER_SEED = 12           # songs taken from each radio (more when there are few favourites, see _quick_rows)
QUICK_SIZE = 24               # songs in Quick picks
RADIO_SIZE = 25               # songs asked for when the queue is extended with a radio (smart autoplay)
QUICK_TTL = 15 * 60           # seconds the list is kept (opening the page again shows the same one)
SEARCH_TTL = 10 * 60          # seconds a search answer is kept (same query again = instant)
SEARCH_CACHE = 60             # queries kept in memory
QUICK_FILE = "quick_picks.json"   # last Quick picks, shown at once on the next start while a new list loads
log = logging.getLogger("ytmusic")

_thumb_urls: dict[str, str] = {}                 # video id -> cover URL (read by the cover loader)
_cover_small: "OrderedDict[str, bytes]" = OrderedDict()  # path -> small cover picture (about 10 kB each)
_cover_full: "OrderedDict[str, bytes]" = OrderedDict()   # path#hq -> full-size cover (a few hundred kB each)
_vid_album: dict[str, str] = {}                  # video id -> album id (the release year is read from the album)
_album_years: dict[str, int] = {}                # album id -> release year (only years that were really found)
_album_failed: dict[str, float] = {}             # album id -> time of the last failed lookup (retried after a while)
_vid_year: dict[str, int] = {}                   # video id -> release year found by yt-dlp when the song was played
_artist_cache: "OrderedDict[str, dict]" = OrderedDict()   # artist id -> profile dict (open an artist again: no wait)
_release_cache: "OrderedDict[tuple, list]" = OrderedDict()   # (artist id, kind) -> every album or single of the artist
_lock = threading.Lock()


def is_yt(path: str) -> bool:
    return bool(path) and path.startswith(SCHEME)


def video_id(path: str) -> str:
    return path[len(SCHEME):].split("#")[0]


def full_path(path: str) -> str:
    """The path that stands for the full-size cover of the same song."""
    return path if path.endswith(FULL) else path + FULL


def _track_id(vid: str) -> int:
    """Stable negative id per video, so the playing row stays highlighted across searches."""
    return -(int(hashlib.md5(vid.encode()).hexdigest()[:12], 16) + 1)


def _year_of(value) -> int:
    """A 4-digit year from '2008', '2008-05-03', '20080503' or an int; 0 when there is none."""
    text = str(value or "").strip()
    if text[:4].isdigit() and 1900 <= int(text[:4]) <= 2100:
        return int(text[:4])
    m = re.search(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", text)
    return int(m.group(1)) if m else 0


def _year_from_info(info: dict) -> int:
    """Release year from what yt-dlp knows about a video. The upload date only counts for the auto-generated
    "<artist> - Topic" channels, where it is the day the label released the song."""
    for key in ("release_year", "release_date"):
        y = _year_of(info.get(key))
        if y:
            return y
    who = f"{info.get('uploader') or ''} {info.get('channel') or ''}".lower()
    return _year_of(info.get("upload_date")) if "topic" in who else 0


def with_year(track: Track) -> Track:
    """The track with its release year filled in, when the year of its album has been looked up since the search."""
    if track.year:
        return track
    vid = video_id(track.path)
    year = _album_years.get(_vid_album.get(vid, ""), 0) or _vid_year.get(vid, 0)
    return dataclasses.replace(track, year=year) if year else track


def thumb_urls_for(paths) -> dict:
    """video id -> cover URL for the given song paths (saved with the session, so covers survive a restart)."""
    out = {}
    for pth in paths:
        if is_yt(pth):
            vid = video_id(pth)
            if vid in _thumb_urls:
                out[vid] = _thumb_urls[vid]
    return out


def remember_thumb_urls(urls) -> None:
    """Puts cover URLs saved by thumb_urls_for() back (used when a session is restored)."""
    if isinstance(urls, dict):
        for vid, url in urls.items():
            if isinstance(vid, str) and isinstance(url, str) and url.startswith("http"):
                _thumb_urls.setdefault(vid, url)


def _center_square(data: bytes) -> bytes:
    """Crops a 16:9 / 4:3 video thumbnail to its centre square (art tracks have the album art there)."""
    try:
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage
        img = QImage.fromData(data)
        if img.isNull() or img.width() == img.height():
            return data
        side = min(img.width(), img.height())
        img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "JPG", 92)
        return bytes(buf.data())
    except Exception:
        return data


def cached_cover(path: str):
    """The cover picture of a YT song if it was downloaded already (never touches the network)."""
    with _lock:
        return (_cover_full if path.endswith(FULL) else _cover_small).get(path)


_tls_http = threading.local()


def _http_session():
    s = getattr(_tls_http, "session", None)
    if s is None:
        try:
            import requests
            s = requests.Session()
            s.headers["User-Agent"] = USER_AGENT
        except Exception:
            s = False
        _tls_http.session = s
    return s


def _get(url: str, timeout: int = 10) -> bytes:
    s = _http_session()
    if s:
        r = s.get(url, timeout=timeout)
        r.raise_for_status()
        return r.content
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _sized(url: str, px: int) -> str:
    """The same picture at another size (the cover servers of YouTube Music take the size from the URL)."""
    out = re.sub(r"=w\d+-h\d+", f"=w{px}-h{px}", url)
    if out == url:
        out = re.sub(r"=s\d+(?=[-&?]|$)", f"=s{px}", url)
    return out


def _wide(url: str, px: int) -> str:
    """A banner `px` wide at the proportions and crop of the original URL."""
    m = re.search(r"=w(\d+)-h(\d+)", url)
    if not m:
        return url
    w, h = int(m.group(1)), int(m.group(2))
    return f"{url[:m.start()]}=w{px}-h{max(1, round(px * h / max(1, w)))}{url[m.end():]}"


def fetch_cover(path: str):
    """Downloads the cover of a YT song (call from a worker thread): small for a plain path, full-size for a path
    that ends with FULL. Returns the picture bytes or None."""
    data = cached_cover(path)
    if data:
        return data
    vid = video_id(path)
    url = _thumb_urls.get(vid)
    full = path.endswith(FULL)
    try:
        is_ytimg = bool(url and "i.ytimg.com/vi/" in url)
        if url and not (full and is_ytimg):
            data = _get(_sized(url, COVER_FULL if full else COVER_SMALL), timeout=15 if full else 10)
            if is_ytimg:
                data = _center_square(data)
        else:
            names = ("maxresdefault", "sddefault", "hqdefault") if full else ("mqdefault",)
            data = None
            for name in names:
                try:
                    data = _center_square(_get(f"https://i.ytimg.com/vi/{vid}/{name}.jpg", timeout=15 if full else 10))
                    break
                except Exception:
                    continue
            if not data and url:
                data = _center_square(_get(url, timeout=15 if full else 10))
            if not data:
                return None
    except Exception:
        return None
    with _lock:
        store, limit = (_cover_full, 12) if full else (_cover_small, 400)
        store[path] = data
        while len(store) > limit:
            store.popitem(last=False)
    return data


def seed_cover(path: str, data: bytes) -> None:
    """Puts a cover picture that was saved on disk into the in-memory cache (small, or full-size for a path with FULL)."""
    if not data:
        return
    with _lock:
        store = _cover_full if path.endswith(FULL) else _cover_small
        store[path] = data


def _to_track(row: dict, rank: int, base: float):
    vid = row.get("videoId")
    if not vid:
        return None
    thumbs = row.get("thumbnails") or []
    if thumbs and thumbs[-1].get("url"):
        _thumb_urls[vid] = thumbs[-1]["url"]    # sized when it is downloaded (small for lists, big for the Player)
    artists = ", ".join(a.get("name", "") for a in (row.get("artists") or []) if a.get("name"))
    alb = row.get("album") or {}
    album_id = alb.get("id") or ""
    if album_id:
        _vid_album[vid] = album_id
    year = row.get("year")
    year = int(year) if str(year).isdigit() else (_album_years.get(album_id, 0) or _vid_year.get(vid, 0))
    return Track(id=_track_id(vid), path=SCHEME + vid, title=row.get("title") or "Unknown", artist=artists,
                 album=alb.get("name", "") or "", added=base - rank * 0.001,  # newest first = the order of the results
                 fmt="YT", duration=float(row.get("duration_seconds") or 0), year=year)


def _watch_row(r: dict) -> dict:
    """A song of get_watch_playlist in the shape of a search() row (a few keys are named differently there)."""
    artists = r.get("artists")
    if not artists and r.get("artist"):
        artists = [{"name": n.strip()} for n in str(r["artist"]).split(",") if n.strip()]
    secs = r.get("duration_seconds") or 0
    if not secs and r.get("length"):
        try:
            for part in str(r["length"]).split(":"):
                secs = secs * 60 + int(part)
        except ValueError:
            secs = 0
    return {**r, "artists": artists or [], "thumbnails": r.get("thumbnails") or r.get("thumbnail") or [],
            "duration_seconds": secs}


def parse_lrc(raw: str) -> list[tuple[int, str]]:
    """[(ms, text)] from the text of a .lrc file."""
    lines: list[tuple[int, str]] = []
    for row in raw.splitlines():
        stamps = _STAMP.findall(row)
        if not stamps:
            continue
        text = _STAMP.sub("", row).strip() or "\u266a"
        for minutes, seconds in stamps:
            lines.append((int((int(minutes) * 60 + float(seconds.replace(":", "."))) * 1000), text))
    lines.sort(key=lambda x: x[0])
    return lines


def _lrclib_raw(track: Track) -> tuple[str, str]:
    """(syncedLyrics, plainLyrics) from LRCLIB."""
    artist = track.artist.split(",")[0].strip()
    base = "https://lrclib.net/api/"
    synced, plain = "", ""
    try:
        q = {"track_name": track.title, "artist_name": artist}
        if track.album:
            q["album_name"] = track.album
        if track.duration:
            q["duration"] = int(track.duration)
        data = json.loads(_get(base + "get?" + urllib.parse.urlencode(q)))
        synced = data.get("syncedLyrics") or ""
        plain = data.get("plainLyrics") or ""
    except Exception:
        pass
    if not synced:
        try:
            # Check if the track title specifies a special edition (not just feat./ft./with)
            ed_tags = [
                m.group(1).strip().lower()
                for m in re.finditer(r"\(([^)]+)\)|\[([^\]]+)\]", track.title)
                for g in [m.group(1) or m.group(2)]
                if g and not re.match(r"^(feat|ft|with)\b", g.strip(), re.I)
            ]
            rows = json.loads(_get(base + "search?" + urllib.parse.urlencode({"q": f"{track.title} {artist}"})))
            for r in rows if isinstance(rows, list) else []:
                r_dur = r.get("duration") or 0
                if track.duration and r_dur:
                    tol = 1 if ed_tags else 2
                    if abs(r_dur - track.duration) > tol:
                        continue
                elif ed_tags:
                    continue
                r_name = (r.get("trackName") or "").lower()
                if ed_tags and not all(tag in r_name for tag in ed_tags):
                    continue
                if r.get("syncedLyrics"):
                    synced = r["syncedLyrics"]
                    plain = plain or (r.get("plainLyrics") or "")
                    break
                if not plain and r.get("plainLyrics"):
                    plain = r["plainLyrics"]
        except Exception:
            pass
    return synced, plain


def _lrclib(track: Track) -> list[tuple[int, str]]:
    """Synced lyrics from LRCLIB (a free, open lyrics database)."""
    synced, _ = _lrclib_raw(track)
    return parse_lrc(synced) if synced else []


class YTMusicService(QObject):
    searchDone = Signal(int, list)      # request number, [Track]
    searchUpdated = Signal(int, list)   # the same tracks again, now with their release year
    searchFailed = Signal(int, str)
    streamReady = Signal(str, str)      # video id, stream URL
    streamFailed = Signal(str, str)     # video id, message
    yearFound = Signal(str, int)        # video id, release year (found by yt-dlp when the song starts)
    lyricsReady = Signal(str, list)     # track path, [(ms, text)] (empty = none found)
    suggestionsReady = Signal(str, list)  # typed text, [suggested words]
    topSongsReady = Signal(str, list)     # typed text, [Track] (the top songs for that text)
    artistsDone = Signal(int, list)       # request number, [artist dict] (found by the same search as the songs)
    artistReady = Signal(str, object)     # artist id, profile dict (see _artist_job)
    artistFailed = Signal(str, str)       # artist id, message
    artistSongsUpdated = Signal(str, list)  # artist id, [Track] (all top songs, audio versions)
    albumReady = Signal(str, str, list)   # album id, title, [Track]
    albumFailed = Signal(str, str)        # album id, message
    releasesReady = Signal(str, str, list)  # artist id, "albums" / "singles", [release dict]
    releasesFailed = Signal(str, str, str)  # artist id, "albums" / "singles", message
    quickPicksReady = Signal(list)      # [Track] (built from the played songs; the home feed when there is no history)
    quickPicksUpdated = Signal(list)    # the same tracks again, now with their release years
    quickPicksFailed = Signal(str)      # message
    radioReady = Signal(str, list)      # seed video id, [Track] (the songs that follow it; empty = none found)
    chartsReady = Signal(dict)          # {"songs": [Track], "trending": [Track], "artists": [dict], "moods": [dict]}
    chartsFailed = Signal(str)
    moodTracksReady = Signal(str, list) # title, [Track]
    moodTracksFailed = Signal(str, str)
    stationReady = Signal(str, list)    # station name, [Track]
    stationFailed = Signal(str, str)

    def __init__(self, parent=None, history=None):
        super().__init__(parent)
        self.history = history              # YTHistory: the songs played so far (Quick picks is built from them)
        self._qp_lock = threading.Lock()
        self._qp_busy = False
        self._qp_cache = None               # (time, [Track])
        self._qp_disk = self._load_quick_disk()   # [Track] saved by the last run (shown while the new list loads)
        self._search_rows: "OrderedDict[str, tuple]" = OrderedDict()    # query -> (time, rows)
        self._artist_rows: "OrderedDict[str, tuple]" = OrderedDict()    # query -> (time, [artist dict])
        self._charts_cache = None           # (time, dict)
        self._charts_busy = False
        self._api = None
        self._req = 0
        self._streams: dict[str, tuple[str, float]] = {}  # video id -> (local url, valid until)
        self._found: dict[str, dict] = {}   # video id -> last yt-dlp result (re-registered in the proxy without yt-dlp)
        self._inflight: set[str] = set()    # video ids being resolved right now
        self._want: set[str] = set()        # ... of which the player is waiting for the answer
        self._art_inflight: set[str] = set()
        self._rlock = threading.Lock()
        self._pool = ThreadPoolExecutor(3, thread_name_prefix="ytm-resolve")
        self._tls = threading.local()       # one YoutubeDL per worker thread (created once, cookies loaded once)
        self._cookies_browser = ""          # browser name for cookiesfrombrowser (e.g. "chrome"), "" = env/none
        self._ydl_gen = 0                   # incremented when cookies_browser changes so worker threads rebuild ydl
        self._lyrics: dict[str, list] = {}
        self._proxy = StreamProxy()  # local URL that QMediaPlayer reads the YouTube audio from (see ytm_proxy.py)
        self._api_lock = threading.Lock()
        self._sug_req = 0                  # number of the latest "suggest" call (older answers are not sent)
        self._sug_lock = threading.Lock()
        self._sug_words: "OrderedDict[str, list]" = OrderedDict()   # typed text (lower case) -> words
        self._sug_songs: "OrderedDict[str, list]" = OrderedDict()   # typed text (lower case) -> [Track]
        threading.Thread(target=self._warm_up, daemon=True).start()

    # ---- search ----
    def search(self, query: str) -> int:
        self._req += 1
        rid = self._req
        threading.Thread(target=self._search, args=(rid, query), daemon=True).start()
        threading.Thread(target=self._search_artists, args=(rid, query), daemon=True).start()
        return rid

    def _cache_get(self, store: "OrderedDict", key: str):
        with self._sug_lock:
            hit = store.get(key)
            if hit and time.time() - hit[0] < SEARCH_TTL:
                store.move_to_end(key)
                return hit[1]
        return None

    def _cache_put(self, store: "OrderedDict", key: str, value):
        with self._sug_lock:
            store[key] = (time.time(), value)
            store.move_to_end(key)
            while len(store) > SEARCH_CACHE:
                store.popitem(last=False)

    def _warm_up(self):
        """Builds the YouTube Music client (it makes a request) and the Quick picks before the user needs them."""
        try:
            self._client()
            self.quick_picks()
        except Exception as e:
            log.debug("warm up failed: %s", e)

    def _search(self, rid: int, query: str):
        key = query.strip().lower()
        rows = self._cache_get(self._search_rows, key)
        try:
            if rows is None:
                rows = self._client().search(query, filter="songs", limit=30)
                self._cache_put(self._search_rows, key, rows)
            base = time.time()
            tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
        except ImportError:
            self.searchFailed.emit(rid, INSTALL_HINT)
            return
        except Exception as e:  # network down, YouTube changed something ...
            self.searchFailed.emit(rid, f"Search failed: {e}")
            return
        if rid != self._req:    # a newer search is already running: drop this one
            return
        self.searchDone.emit(rid, tracks)
        self._fill_years(rid, rows, base, tracks)

    @staticmethod
    def _need_years(rows: list) -> set:
        """Albums of these rows whose release year is not known yet (and not asked for a moment ago)."""
        now = time.time()
        need = {(r.get("album") or {}).get("id") for r in rows if not str(r.get("year")).isdigit()}
        return {a for a in need if a and a not in _album_years and now - _album_failed.get(a, 0) > ALBUM_RETRY}

    def _lookup_years(self, need: set):
        """Reads the release year of these albums (a few at a time) into _album_years."""
        def one(aid):
            for attempt in range(2):
                try:
                    y = _year_of(self._client().get_album(aid).get("year"))
                    if y:
                        _album_years[aid] = y
                        _album_failed.pop(aid, None)
                        return
                    log.warning("get_album(%s) has no year", aid)
                    break
                except Exception as e:
                    log.warning("get_album(%s) failed: %s", aid, e)
                    time.sleep(0.5)
            _album_failed[aid] = time.time()    # not stored as 0: it is tried again later

        with ThreadPoolExecutor(4) as ex:
            list(ex.map(one, need))

    def _fill_years(self, rid: int, rows: list, base: float, shown: list):
        """The search results carry no release year: read it from the albums (a few at a time), then send the list again."""
        need = self._need_years(rows)
        if not need:
            return
        try:
            self._lookup_years(need)
            if rid != self._req:
                return
            tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
            if [t.year for t in tracks] != [t.year for t in shown]:
                self.searchUpdated.emit(rid, tracks)
        except Exception as e:
            log.warning("filling the release years failed: %s", e)

    # ---- artists and albums ----
    @staticmethod
    def _thumb_of(row: dict) -> str:
        thumbs = row.get("thumbnails") or []
        return (thumbs[-1].get("url") or "") if thumbs else ""

    def _search_artists(self, rid: int, query: str):
        key = query.strip().lower()
        out = self._cache_get(self._artist_rows, key)
        if out is None:
            try:
                rows = self._client().search(query, filter="artists", limit=12)
                out = []
                for r in rows:
                    if not r.get("browseId"):
                        continue
                    subs = r.get("subscribers")
                    out.append({"id": r["browseId"], "name": r.get("artist") or r.get("title") or "",
                                "sub": f"{subs} subscribers" if subs else "Artist", "thumb": self._thumb_of(r)})
                self._cache_put(self._artist_rows, key, out)
            except Exception as e:
                log.debug("artist search for %r failed: %s", query, e)
                out = []
        if rid == self._req:
            self.artistsDone.emit(rid, out)

    def _release_items(self, rows: list, label: str) -> list:
        out = []
        for r in rows:
            if r.get("browseId"):
                year = str(r.get("year") or "")
                kind = r.get("type") or label
                out.append({"id": r["browseId"], "title": r.get("title") or "",
                            "sub": f"{year} \u00b7 {kind}" if year else kind, "thumb": self._thumb_of(r)})
        return out

    def artist_releases(self, bid: str, kind: str, channel_id: str, params: str):
        """Loads every album or single of an artist; answers with releasesReady / releasesFailed."""
        hit = _release_cache.get((bid, kind))
        if hit is not None:
            self.releasesReady.emit(bid, kind, hit)
            return
        threading.Thread(target=self._releases_job, args=(bid, kind, channel_id, params), daemon=True).start()

    def _releases_job(self, bid: str, kind: str, channel_id: str, params: str):
        try:
            rows = self._client().get_artist_albums(channel_id, params) or []
            items = self._release_items(rows, "Album" if kind == "albums" else "Single")
        except Exception as e:
            self.releasesFailed.emit(bid, kind, f"Could not load the list: {e}")
            return
        with _lock:
            _release_cache[(bid, kind)] = items
            while len(_release_cache) > RELEASE_CACHE:
                _release_cache.popitem(last=False)
        self.releasesReady.emit(bid, kind, items)

    def artist_profile(self, browse_id: str):
        """Loads an artist's profile; answers with artistReady / artistFailed. Profiles seen before come from memory."""
        hit = _artist_cache.get(browse_id)
        if hit is not None:
            self.artistReady.emit(browse_id, hit)
            return
        with self._rlock:
            if browse_id in self._art_inflight:     # already loading (hover prefetch): its answer reaches the page
                return
            self._art_inflight.add(browse_id)
        threading.Thread(target=self._artist_job, args=(browse_id,), daemon=True).start()

    def _artist_job(self, bid: str):
        try:
            self._artist_job_inner(bid)
        finally:
            with self._rlock:
                self._art_inflight.discard(bid)

    def _artist_job_inner(self, bid: str):
        """Profile dict: {id, name, sub, thumb, banner, description, songs: [Track],
        albums / singles: [{id, title, sub, thumb}], related: [{id, name, sub, thumb}]}."""
        try:
            api = self._client()
            d = api.get_artist(bid)
            blk = d.get("songs") or {}
            rows = blk.get("results") or []
            if blk.get("browseId"):     # the full song list of the artist carries the durations, the preview does not
                try:
                    rows = api.get_playlist(blk["browseId"], limit=10).get("tracks") or rows
                except Exception as e:
                    log.debug("top songs of %s failed: %s", bid, e)
            base = time.time()
            raw = rows[:10]
            # the songs on screen first (one parallel round of lookups), the hidden ones after the profile is shown
            rows = self._prefer_audio(raw[:SONGS_FIRST])
            songs = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]

            def releases(key: str, label: str) -> list:
                return self._release_items((d.get(key) or {}).get("results") or [], label)

            def more(key: str):
                blk = d.get(key) or {}
                if blk.get("browseId") and blk.get("params"):
                    return {"id": blk["browseId"], "params": blk["params"]}
                return None

            related = []
            for r in (d.get("related") or {}).get("results") or []:
                if r.get("browseId"):
                    rs = r.get("subscribers")
                    related.append({"id": r["browseId"], "name": r.get("title") or "",
                                    "sub": f"{rs} subscribers" if rs else "Artist", "thumb": self._thumb_of(r)})
            subs = d.get("subscribers")
            data = {"id": bid, "name": d.get("name") or "", "sub": f"{subs} subscribers" if subs else "Artist",
                    "thumb": self._thumb_of(d), "banner": self._thumb_of(d),
                    "description": (d.get("description") or "").strip(), "songs": songs,
                    "albums": releases("albums", "Album"), "singles": releases("singles", "Single"),
                    "related": related, "albums_more": more("albums"), "singles_more": more("singles")}
        except Exception as e:
            self.artistFailed.emit(bid, f"Could not load the artist: {e}")
            return
        with _lock:
            _artist_cache[bid] = data
            while len(_artist_cache) > ARTIST_CACHE:
                _artist_cache.popitem(last=False)
        self.artistReady.emit(bid, data)
        if len(raw) > SONGS_FIRST:      # the rest of the top songs: same audio-version lookup, but in the background
            try:
                more = self._prefer_audio(raw[SONGS_FIRST:])
                tail = [t for t in (_to_track(r, SONGS_FIRST + i, base) for i, r in enumerate(more)) if t]
                full = songs + tail
                with _lock:
                    data["songs"] = full
                self.artistSongsUpdated.emit(bid, full)
            except Exception as e:
                log.debug("audio versions of the other songs of %s failed: %s", bid, e)

    def _prefer_audio(self, rows: list) -> list:
        """The videoId of a song on an artist's page or in an album list can be the music video (or another upload),
        not the song: it plays a different length. Every song is looked up with the same "songs" search the Songs tab
        uses, which only returns the real song, and the match (same title and artist, about the same length, the
        same album when known) replaces it. When no result matches, the original is kept."""
        def norm(text) -> str:
            return re.sub(r"[^\w]+", "", (text or "").lower())

        def fix(r: dict) -> dict:
            names = {norm(a.get("name")) for a in (r.get("artists") or []) if a.get("name")}
            title = norm(r.get("title"))
            first = ((r.get("artists") or [{}])[0].get("name")) or ""
            try:
                found = self._client().search(f"{r.get('title') or ''} {first}".strip(), filter="songs", limit=6)
            except Exception as e:
                log.debug("audio version of %r not found: %s", r.get("title"), e)
                return r
            dur = r.get("duration_seconds") or 0
            album = norm((r.get("album") or {}).get("name"))
            matches = []
            for f in found:
                ft = norm(f.get("title"))
                if not f.get("videoId") or not ft or not (ft == title or ft.startswith(title) or title.startswith(ft)):
                    continue
                if names and not names & {norm(a.get("name")) for a in (f.get("artists") or [])}:
                    continue
                fd = f.get("duration_seconds") or 0
                if dur and fd and abs(dur - fd) > 20:
                    continue
                matches.append(f)
            if not matches:
                return r
            same_album = [f for f in matches if album and norm((f.get("album") or {}).get("name")) == album]
            f = (same_album or matches)[0]
            has_album = bool((r.get("album") or {}).get("name"))
            return {**r, "videoId": f["videoId"], "thumbnails": f.get("thumbnails") or r.get("thumbnails"),
                    "album": r.get("album") if has_album else (f.get("album") or r.get("album")),
                    "year": r.get("year") or f.get("year"),
                    "duration_seconds": f.get("duration_seconds") or dur, "videoType": "MUSIC_VIDEO_TYPE_ATV"}

        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(5) as ex:
                return list(ex.map(fix, rows))
        except Exception as e:
            log.debug("looking for the audio versions failed: %s", e)
            return rows

    def album_tracks(self, browse_id: str):
        """Loads the songs of an album; answers with albumReady / albumFailed."""
        threading.Thread(target=self._album_job, args=(browse_id,), daemon=True).start()

    def _album_job(self, aid: str):
        try:
            a = self._client().get_album(aid)
            rows = []
            for r in a.get("tracks") or []:     # the songs of an album come without cover, album and year: add them
                r = dict(r)
                r["thumbnails"] = r.get("thumbnails") or a.get("thumbnails") or []
                r["artists"] = r.get("artists") or a.get("artists") or []
                r["album"] = {"name": a.get("title") or "", "id": aid}
                r["year"] = a.get("year")
                rows.append(r)
            rows = self._prefer_audio(rows)
            base = time.time()
            tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
        except Exception as e:
            self.albumFailed.emit(aid, f"Could not load the album: {e}")
            return
        self.albumReady.emit(aid, a.get("title") or "", tracks)

    # ---- radio (smart autoplay) ----
    def radio(self, vid: str):
        """Answers with radioReady(vid, [Track]): the songs YouTube Music plays after `vid` (its "Up next")."""
        threading.Thread(target=self._radio_job, args=(vid,), daemon=True).start()

    def _radio_job(self, vid: str):
        tracks = []
        try:
            data = self._client().get_watch_playlist(videoId=vid, radio=True, limit=RADIO_SIZE)
            base = time.time()
            rows = [_watch_row(r) for r in (data.get("tracks") or [])
                    if r.get("videoType") != "MUSIC_VIDEO_TYPE_UGC"]    # UGC = someone's upload
            tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
        except Exception as e:      # offline, no package ...: the queue just ends as before
            log.debug("the radio of %s failed: %s", vid, e)
        self.radioReady.emit(vid, tracks)

    # ---- quick picks ----
    def quick_picks(self, refresh: bool = False):
        """Answers with quickPicksReady (and later quickPicksUpdated, when the release years are known).
        refresh=True ignores the kept list and builds a new one (other favourites are picked).

        Built from the songs played in this app: a YouTube Music radio is asked for a few of the favourites and the
        radios are mixed. Without history (a new install) it is the generic "Quick picks" shelf of the home feed.
        No account is used. The list is kept for QUICK_TTL seconds."""
        with self._qp_lock:
            hit = self._qp_cache
            start = False
            if hit and not refresh and time.time() - hit[0] < QUICK_TTL:
                tracks = hit[1]                         # fresh: nothing to load
            else:
                # old list (this run, or saved by the last run) is shown at once while the new one loads
                tracks = None if refresh else (hit[1] if hit else self._qp_disk) or None
                if not self._qp_busy:
                    self._qp_busy = start = True
        if tracks:
            self.quickPicksReady.emit(tracks)
        if start:
            threading.Thread(target=self._quick_job, daemon=True).start()

    @staticmethod
    def _load_quick_disk() -> list:
        try:
            data = json.loads((config.data_dir() / QUICK_FILE).read_text(encoding="utf-8"))
            remember_thumb_urls({d["vid"]: d.get("thumb") for d in data})
            return [Track(**d["track"]) for d in data]
        except Exception:
            return []

    @staticmethod
    def _save_quick_disk(tracks: list):
        try:
            data = [{"track": dataclasses.asdict(t), "vid": video_id(t.path), "thumb": _thumb_urls.get(video_id(t.path))}
                    for t in tracks]
            (config.data_dir() / QUICK_FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            log.debug("could not save Quick picks: %s", e)

    def _quick_job(self):
        try:
            rows = self._quick_rows()
            base = time.time()
            tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
            if not tracks:
                self.quickPicksFailed.emit("No Quick picks found.")
                return
            self._qp_cache = (time.time(), tracks)
            self.quickPicksReady.emit(tracks)
            self._save_quick_disk(tracks)
            need = self._need_years(rows)
            if need:
                self._lookup_years(need)
                tracks2 = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
                if [t.year for t in tracks2] != [t.year for t in tracks]:
                    self._qp_cache = (self._qp_cache[0], tracks2)
                    self.quickPicksUpdated.emit(tracks2)
                    self._save_quick_disk(tracks2)
        except ImportError:
            self.quickPicksFailed.emit(INSTALL_HINT)
        except Exception as e:
            self.quickPicksFailed.emit(f"Could not load Quick picks: {e}")
        finally:
            with self._qp_lock:
                self._qp_busy = False

    def _quick_rows(self) -> list:
        """Rows in the shape of a search() result: the mixed radios of the favourites, else the home feed."""
        api = self._client()
        seeds = self.history.seeds(QUICK_SEEDS) if self.history else []
        rows, seen = [], {s["id"] for s in seeds}     # the favourites themselves are not suggested back
        if seeds:
            # few favourites (a new history): each radio is longer, so the list still has about QUICK_SIZE songs
            per = max(QUICK_PER_SEED, math.ceil(QUICK_SIZE * 1.3 / len(seeds)))

            def radio(seed):
                try:
                    data = api.get_watch_playlist(videoId=seed["id"], radio=True, limit=per + 1)
                    return [_watch_row(r) for r in (data.get("tracks") or [])][:per + 1]
                except Exception as e:
                    log.debug("the radio of %s failed: %s", seed["id"], e)
                    return []

            with ThreadPoolExecutor(len(seeds)) as ex:
                lists = list(ex.map(radio, seeds))
            for i in range(max((len(x) for x in lists), default=0)):    # one song of each radio in turn
                for lst in lists:
                    if i >= len(lst):
                        continue
                    r = lst[i]
                    vid = r.get("videoId")
                    if not vid or vid in seen or r.get("videoType") == "MUSIC_VIDEO_TYPE_UGC":  # UGC = someone's upload
                        continue
                    seen.add(vid)
                    rows.append(r)
            rows = rows[:QUICK_SIZE]
        if len(rows) < QUICK_SIZE:      # still short: filled up with the generic Quick picks of the home feed
            try:
                for r in self._home_rows(api):
                    if r["videoId"] not in seen and len(rows) < QUICK_SIZE:
                        seen.add(r["videoId"])
                        rows.append(r)
            except Exception as e:
                log.debug("the home feed failed: %s", e)
                if not rows:
                    raise
        return rows

    @staticmethod
    def _home_rows(api) -> list:
        """The songs of the "Quick picks" shelf of the home feed (the first shelf with songs when it is not found)."""
        def songs(shelf):
            return [c for c in (shelf.get("contents") or []) if isinstance(c, dict) and c.get("videoId")]

        shelves = api.get_home(limit=3) or []
        shelf = (next((x for x in shelves if "quick" in str(x.get("title", "")).lower() and songs(x)), None)
                 or next((x for x in shelves if songs(x)), None))
        return songs(shelf) if shelf else []

    # ---- suggestions while typing ----
    def _client(self):
        """The shared YTMusic client (created once, also when two worker threads ask at the same moment)."""
        from ytmusicapi import YTMusic
        with self._api_lock:
            if self._api is None:
                self._api = YTMusic()
            return self._api

    def _remember(self, store: "OrderedDict[str, list]", key: str, value: list):
        with self._sug_lock:
            store[key] = value
            store.move_to_end(key)
            while len(store) > SUGGEST_CACHE:
                store.popitem(last=False)

    def suggest(self, query: str):
        """Suggested words and the top songs for a text that is still being typed. Answers with suggestionsReady and
        topSongsReady (each when it is ready, the words are usually first). Does not touch the full search: it has its
        own request counter, and the release years are not looked up here."""
        q = query.strip()
        self._sug_req += 1
        rid = self._sug_req
        if not q:
            return
        key = q.lower()
        with self._sug_lock:
            words, songs = self._sug_words.get(key), self._sug_songs.get(key)
        if words is not None:
            self.suggestionsReady.emit(q, words)
        else:
            threading.Thread(target=self._suggest_words, args=(rid, q), daemon=True).start()
        if songs is not None:
            self.topSongsReady.emit(q, songs)
        else:
            threading.Thread(target=self._suggest_songs, args=(rid, q), daemon=True).start()

    def _suggest_words(self, rid: int, q: str):
        try:
            rows = self._client().get_search_suggestions(q)
            words = [w.strip() for w in rows if isinstance(w, str) and w.strip()][:SUGGEST_WORDS]
        except Exception as e:      # no network, ytmusicapi missing ...: the full search reports it when it is run
            log.debug("suggestions for %r failed: %s", q, e)
            return
        self._remember(self._sug_words, q.lower(), words)
        if rid == self._sug_req:
            self.suggestionsReady.emit(q, words)

    def _suggest_songs(self, rid: int, q: str):
        try:
            rows = self._client().search(q, filter="songs", limit=SUGGEST_SONGS)
            base = time.time()
            tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows[:SUGGEST_SONGS])) if t]
        except Exception as e:
            log.debug("top songs for %r failed: %s", q, e)
            return
        self._remember(self._sug_songs, q.lower(), tracks)
        if rid == self._sug_req:
            self.topSongsReady.emit(q, tracks)

    # ---- stream ----
    def warmup(self):
        """Loads yt-dlp, the YTMusic client and the first YoutubeDL in the background, so the first song is not slower."""
        def run():
            try:
                import yt_dlp  # noqa: F401
                self._client()
                self._pool.submit(self._ydl)
            except Exception as e:
                log.debug("warm-up failed: %s", e)
        threading.Thread(target=run, daemon=True).start()

    def resolve(self, vid: str):
        """Finds the audio stream of a song; answers with streamReady / streamFailed (also when it is cached)."""
        hit = self._streams.get(vid)
        if hit and time.time() < hit[1]:
            if self._proxy.entry(vid) is not None:
                self.streamReady.emit(vid, hit[0])
                return
            found = self._found.get(vid)
            if found:   # the proxy dropped this song meanwhile: register it again, no need to ask yt-dlp
                local = self._register(vid, found)
                self._streams[vid] = (local, hit[1])
                self.streamReady.emit(vid, local)
                return
        self._start(vid, True)

    def prefetch(self, vid: str):
        """Looks the stream of a song up before it is needed (next song in the queue, a song under the mouse)."""
        hit = self._streams.get(vid)
        if hit and time.time() < hit[1] and self._proxy.entry(vid) is not None:
            return
        self._start(vid, False)

    def _start(self, vid: str, wanted: bool):
        with self._rlock:
            if wanted:
                self._want.add(vid)
            if vid in self._inflight:
                return
            self._inflight.add(vid)
        self._pool.submit(self._resolve, vid)

    def set_cookies_browser(self, browser: str):
        browser = (browser or "").strip().lower()
        if browser != self._cookies_browser:
            self._cookies_browser = browser
            self._ydl_gen += 1
            self._streams.clear()

    def get_cookies_browser(self) -> str:
        return (self._cookies_browser or os.environ.get("JAM_YT_COOKIES_BROWSER") or "").strip()

    def _ydl(self):
        import yt_dlp
        gen = self._ydl_gen
        y = getattr(self._tls, "ydl", None)
        if y is None or getattr(self._tls, "gen", -1) != gen:
            opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True,
                    "format": "bestaudio[protocol=https]/bestaudio/best"}  # the highest bitrate on offer (opus; 256 kb/s AAC with Premium cookies)
            browser = self.get_cookies_browser()
            if browser:
                opts["cookiesfrombrowser"] = (browser,)     # read once per worker thread, not once per song
            y = self._tls.ydl = yt_dlp.YoutubeDL(opts)
            self._tls.gen = gen
        return y

    def _extract(self, vid: str) -> dict:
        """Asks yt-dlp for the audio stream: {url, headers, size, mime, year}. Raises when there is none."""
        ydl = self._ydl()
        info = ydl.extract_info(f"https://music.youtube.com/watch?v={vid}", download=False)
        fmt = info
        url = info.get("url")
        if not url:
            audio = [f for f in info.get("formats", []) if f.get("acodec") not in (None, "none") and f.get("url")]
            fmt = audio[-1] if audio else {}
            url = fmt.get("url")
        if not url:
            raise RuntimeError("no audio stream found")
        headers = {**(info.get("http_headers") or {}), **(fmt.get("http_headers") or {})}
        try:  # with JAM_YT_COOKIES_BROWSER the stream request needs the cookies too
            cookie = ydl.cookiejar.get_cookie_header(url)
            if cookie:
                headers["Cookie"] = cookie
        except Exception:
            pass
        size = int(fmt.get("filesize") or 0)   # filesize_approx is only a guess: not used
        if not size:
            clen = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("clen", ["0"])[0]
            size = int(clen) if clen.isdigit() else 0
        mime = {"webm": "audio/webm", "m4a": "audio/mp4", "mp4": "audio/mp4", "opus": "audio/ogg"}.get(
            fmt.get("ext") or info.get("ext"), "")
        return {"url": url, "headers": headers, "size": size, "mime": mime, "year": _year_from_info(info)}

    @staticmethod
    def _valid_until(url: str) -> float:
        """The stream URL carries its own expiry time (`expire=`): use it, with a margin, instead of a fixed guess."""
        exp = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("expire", [""])[0]
        now = time.time()
        if exp.isdigit() and int(exp) - 600 > now:
            return min(int(exp) - 600, now + 5 * 3600)
        return now + STREAM_TTL

    def _register(self, vid: str, found: dict) -> str:
        # the player reads from the local proxy; the proxy asks yt-dlp again by itself when the URL expires
        return self._proxy.register(vid, found["url"], found["headers"], found["mime"], found["size"],
                                    refresh=lambda: self._extract(vid))

    def _resolve(self, vid: str):
        err = None
        found = None
        try:
            found = self._extract(vid)
        except ImportError:
            err = INSTALL_HINT
        except Exception as e:
            err = f"Could not get the audio: {e}"
        with self._rlock:
            self._inflight.discard(vid)
            wanted = vid in self._want
            self._want.discard(vid)
        if found is None:
            if wanted:
                self.streamFailed.emit(vid, err or "no audio stream found")
            return
        self._found[vid] = found
        local = self._register(vid, found)
        self._streams[vid] = (local, self._valid_until(found["url"]))
        if found["year"]:
            _vid_year[vid] = found["year"]
        if wanted:
            self.streamReady.emit(vid, local)
        if found["year"]:
            self.yearFound.emit(vid, found["year"])

    # ---- lyrics ----
    def seed_lyrics(self, path: str, lines: list):
        """Lyrics that were saved on disk (the last song): shown without asking the network."""
        if lines:
            self._lyrics[path] = lines

    def request_lyrics(self, track: Track):
        """Looks for synced lyrics of a song; answers with lyricsReady (an empty list when there are none)."""
        hit = self._lyrics.get(track.path)
        if hit is not None:
            self.lyricsReady.emit(track.path, hit)
            return
        threading.Thread(target=self._lyrics_job, args=(track,), daemon=True).start()

    def _lyrics_job(self, track: Track):
        lines: list = []
        try:
            lines = self._yt_lyrics(track)
        except Exception:
            lines = []
        if not lines:
            try:
                lines = _lrclib(track)
            except Exception:
                lines = []
        self._lyrics[track.path] = lines
        self.lyricsReady.emit(track.path, lines)

    def _yt_lyrics(self, track: Track) -> list:
        """The lyrics YouTube Music itself has, when they come with timing."""
        from ytmusicapi import YTMusic
        if self._api is None:
            self._api = YTMusic()
        browse_id = self._api.get_watch_playlist(videoId=video_id(track.path)).get("lyrics")
        if not browse_id:
            return []
        try:
            res = self._api.get_lyrics(browse_id, timestamps=True)
        except TypeError:  # an older ytmusicapi without timed lyrics
            return []
        rows = (res or {}).get("lyrics")
        if not isinstance(rows, list):
            return []
        out = []
        for r in rows:
            get = (lambda k: r.get(k)) if isinstance(r, dict) else (lambda k: getattr(r, k, None))
            if get("start_time") is not None:
                end = get("end_time")
                out.append((int(get("start_time")), get("text") or "\u266a") + ((int(end),) if end else ()))
        return sorted(out)

    # ---- download helpers (metadata + lyrics) ----
    def fetch_metadata_for_download(self, track: Track) -> dict:
        """Fetch extra metadata (album, year, track_number, total_tracks, album_artist) for embedding."""
        vid = video_id(track.path)
        out = {"album": track.album or "", "year": track.year or 0,
               "genre": track.genre or "", "track_number": 0, "total_tracks": 0, "album_artist": ""}
        aid = _vid_album.get(vid, "")
        if aid:
            try:
                alb = self._client().get_album(aid)
                out["album"] = out["album"] or (alb.get("title") or "")
                out["year"] = out["year"] or _year_of(alb.get("year"))
                artists = alb.get("artists") or []
                if artists:
                    out["album_artist"] = ", ".join(a.get("name", "") for a in artists if a.get("name"))
                tracks = alb.get("tracks") or []
                out["total_tracks"] = len(tracks)
                for idx, item in enumerate(tracks, 1):
                    if item.get("videoId") == vid:
                        out["track_number"] = idx
                        break
            except Exception as e:
                log.debug("album metadata lookup for %s failed: %s", vid, e)
        return out

    def fetch_lyrics_for_download(self, track: Track) -> tuple[str, str]:
        """Return (synced_lrc, plain_lyrics) from LRCLIB or YouTube Music."""
        synced, plain = _lrclib_raw(track)
        if not synced:
            try:
                yt_lines = self._yt_lyrics(track)
                if yt_lines:
                    from services.ytm_download import lines_to_lrc
                    synced = lines_to_lrc(yt_lines)
            except Exception:
                pass
        if not plain and not synced:
            try:
                api = self._client()
                browse_id = api.get_watch_playlist(videoId=video_id(track.path)).get("lyrics")
                if browse_id:
                    res = api.get_lyrics(browse_id, timestamps=False)
                    raw = (res or {}).get("lyrics")
                    if isinstance(raw, str) and raw.strip():
                        plain = raw.strip()
            except Exception:
                pass
        if synced and not plain:
            plain = "\n".join(text for _, text, *_ in parse_lrc(synced) if text)
        return synced, plain

    # ---- Apple Music New (Charts & Moods) & Radio Stations ----
    def load_charts(self, refresh: bool = False):
        if self._charts_busy:
            return
        if self._charts_cache and not refresh and time.time() - self._charts_cache[0] < QUICK_TTL:
            self.chartsReady.emit(self._charts_cache[1])
            return
        self._charts_busy = True
        threading.Thread(target=self._charts_job, daemon=True).start()

    def _charts_job(self):
        try:
            api = self._client()
            def _chart_items(val) -> list:
                if isinstance(val, list):
                    return val
                if isinstance(val, dict):
                    return val.get("items") or []
                return []

            charts = api.get_charts(country="ZZ") or {}
            base = time.time()
            if isinstance(charts, dict):
                songs_raw = _chart_items(charts.get("songs")) or _chart_items(charts.get("videos"))
                trending_raw = _chart_items(charts.get("trending"))
                artists_raw = _chart_items(charts.get("artists"))
            elif isinstance(charts, list):
                songs_raw, trending_raw, artists_raw = charts, [], []
            else:
                songs_raw, trending_raw, artists_raw = [], [], []
            songs = [t for t in (_to_track(r, i, base) for i, r in enumerate(songs_raw[:20])) if t]
            trending = [t for t in (_to_track(r, i, base) for i, r in enumerate(trending_raw[:20])) if t]
            if not songs:
                # Global charts (ZZ) often return playlist references (e.g. Top 100 Songs/Videos Global) instead of raw tracks
                pid = None
                if isinstance(charts, dict):
                    s_obj = charts.get("songs")
                    if isinstance(s_obj, dict) and s_obj.get("playlist"):
                        pid = s_obj["playlist"]
                if not pid:
                    for item in songs_raw + trending_raw:
                        if isinstance(item, dict) and item.get("playlistId"):
                            pid = item["playlistId"]
                            break
                if pid:
                    try:
                        pl = api.get_playlist(pid, limit=25) or {}
                        songs = [t for t in (_to_track(r, i, base) for i, r in enumerate((pl.get("tracks") or [])[:20])) if t]
                    except Exception as e:
                        log.debug("global chart playlist fetch failed: %s", e)
            if not songs and not trending:
                # Search global charts playlist instead of IP/VPN-based home feed
                try:
                    pls = api.search("Top 100 Songs Global", filter="playlists", limit=3) or []
                    for p_item in pls:
                        pid = p_item.get("browseId") or p_item.get("playlistId")
                        if pid:
                            pid = pid[2:] if pid.startswith("VL") else pid
                            pl = api.get_playlist(pid, limit=25) or {}
                            songs = [t for t in (_to_track(r, i, base) for i, r in enumerate((pl.get("tracks") or [])[:20])) if t]
                            if songs:
                                break
                except Exception as e:
                    log.debug("global chart search fallback failed: %s", e)
            artists = [
                {"id": a.get("browseId", ""), "name": a.get("title") or a.get("artist") or "",
                 "sub": a.get("subscribers") or "Artist", "thumb": self._thumb_of(a)}
                for a in artists_raw[:12] if a.get("browseId")
            ]
            moods = []
            try:
                cats = api.get_mood_categories() or {}
                ordered = [cats[k] for k in ("Moods & moments", "Genres") if k in cats]
                ordered += [v for k, v in cats.items() if k not in ("Moods & moments", "Genres")]
                for idx_g, group in enumerate(ordered):
                    limit_g = 12 if idx_g == 0 else 4
                    for item in group[:limit_g]:
                        if item.get("title") and item.get("params"):
                            moods.append({"title": item["title"], "params": item["params"]})
            except Exception as e:
                log.debug("get_mood_categories failed: %s", e)
            payload = {"songs": songs, "trending": trending, "artists": artists, "moods": moods[:16]}
            self._charts_cache = (time.time(), payload)
            self.chartsReady.emit(payload)
        except Exception as e:
            self.chartsFailed.emit(f"Could not load charts: {e}")
        finally:
            self._charts_busy = False

    def load_mood_tracks(self, title: str, query: str = "", params: str = ""):
        threading.Thread(target=self._mood_job, args=(title, query, params), daemon=True).start()

    def _mood_job(self, title: str, query: str, params: str):
        try:
            api = self._client()
            base = time.time()
            tracks: list[Track] = []
            if params:
                try:
                    pls = api.get_mood_playlists(params) or []
                    if pls and pls[0].get("playlistId"):
                        pl = api.get_playlist(pls[0]["playlistId"], limit=25) or {}
                        tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(pl.get("tracks") or [])) if t]
                except Exception as e:
                    log.debug("mood playlist failed for %s: %s", title, e)
            if not tracks:
                q = query or f"{title} music hits"
                rows = api.search(q, filter="songs", limit=25) or []
                tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
            if tracks:
                self.moodTracksReady.emit(title, tracks)
            else:
                self.moodTracksFailed.emit(title, f"No tracks found for {title}.")
        except Exception as e:
            self.moodTracksFailed.emit(title, f"Could not load {title}: {e}")

    def start_station(self, name: str, query: str = "", seed_tracks: list | None = None):
        threading.Thread(target=self._station_job, args=(name, query, list(seed_tracks or [])), daemon=True).start()

    def _station_job(self, name: str, query: str, seed_tracks: list):
        try:
            api = self._client()
            base = time.time()
            seed_vid = ""
            if seed_tracks:
                import random
                pick = random.choice(seed_tracks[:10])
                seed_vid = video_id(pick.path) if is_yt(pick.path) else ""
            elif not query and self.history:
                seeds = self.history.seeds(3)
                if seeds:
                    seed_vid = seeds[0]["id"]
            if not seed_vid:
                q = query or "top hits music"
                rows = api.search(q, filter="songs", limit=8) or []
                if rows and rows[0].get("videoId"):
                    seed_vid = rows[0]["videoId"]
            if not seed_vid:
                self.stationFailed.emit(name, f"Could not start {name}.")
                return
            data = api.get_watch_playlist(videoId=seed_vid, radio=True, limit=RADIO_SIZE)
            rows = [_watch_row(r) for r in (data.get("tracks") or [])
                    if r.get("videoType") != "MUSIC_VIDEO_TYPE_UGC"]
            tracks = [t for t in (_to_track(r, i, base) for i, r in enumerate(rows)) if t]
            if tracks:
                self.stationReady.emit(name, tracks)
            else:
                self.stationFailed.emit(name, f"No songs returned for {name}.")
        except Exception as e:
            self.stationFailed.emit(name, f"Could not start {name}: {e}")