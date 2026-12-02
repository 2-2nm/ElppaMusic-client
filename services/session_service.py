"""Remembers volume and the last online queue/position across launches."""
import json
from dataclasses import asdict

from domain.track import Track
from services import ytmusic_service
from services.player_service import PlayerService


class SessionService:
    def __init__(self, settings, player: PlayerService):
        self._s = settings
        self._p = player

    def volume(self) -> float:
        try:
            return float(self._s.value("playback/volume", 0.7))
        except (TypeError, ValueError):
            return 0.7

    def save(self):
        self._s.setValue("playback/volume", round(self._p.volume(), 3))
        q = self._p.queue
        idx = self._p.index
        if not q or idx < 0:
            self._s.remove("playback/ytm_session")
            self._s.remove("playback/ytm_progress")
            self._s.sync()
            return
        if len(q) > 50:
            start = max(0, min(idx - 10, len(q) - 50))
            sub = q[start:start + 50]
            saved_idx = idx - start
        else:
            sub = q
            saved_idx = idx
        payload = {
            "queue": [asdict(t) for t in sub],
            "index": saved_idx,
            "pos": max(0, int(self._p.position())),
            "shuffle": bool(self._p.shuffle),
            "repeat": self._p.repeat,
            "thumbs": ytmusic_service.thumb_urls_for(t.path for t in sub),
        }
        self._s.setValue("playback/ytm_session", json.dumps(payload))
        self.save_progress()

    def save_progress(self):
        """Only where the current song is (cheap: called every few seconds while playing, so a crash loses little)."""
        cur = self._p.current
        if cur is None or self._p.index < 0:
            return
        self._s.setValue("playback/ytm_progress", json.dumps({"path": cur.path, "pos": max(0, int(self._p.position()))}))
        self._s.sync()

    def restore(self) -> int | None:
        raw = self._s.value("playback/ytm_session", "", type=str)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            tracks = [Track(**item) for item in data.get("queue", [])]
            idx = int(data.get("index", 0))
            pos = int(data.get("pos", 0))
            if not tracks or not (0 <= idx < len(tracks)):
                return None
            ytmusic_service.remember_thumb_urls(data.get("thumbs"))
            try:    # the position saved most recently for this very song
                prog = json.loads(self._s.value("playback/ytm_progress", "", type=str) or "{}")
                if prog.get("path") == tracks[idx].path:
                    pos = max(0, int(prog.get("pos", pos)))
            except Exception:
                pass
            self._p.restore(tracks, idx, pos, shuffle=bool(data.get("shuffle", False)),
                            repeat=data.get("repeat", "off"))
            return pos
        except Exception:
            return None