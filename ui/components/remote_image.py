import threading
from collections import OrderedDict

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath, QPixmap

from services import ytmusic_service

MAX_IMAGES = 300        # decoded pictures kept in memory
MAX_PIXMAPS = 400       # rendered (picture, size, radius) pixmaps kept
MAX_BANNERS = 6         # decoded wide pictures (artist banners, a few MB each) kept


class RemoteImages(QObject):
    """Pictures from a URL (artist photos, album covers of YouTube Music), downloaded in worker threads.
    pixmap() never blocks: it returns None until the picture is there, then `ready` fires so the widget repaints."""
    ready = Signal()
    _loaded = Signal(str, object)

    _inst = None

    @classmethod
    def instance(cls) -> "RemoteImages":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        super().__init__()
        self._images: "OrderedDict[str, QImage]" = OrderedDict()
        self._pixmaps: "OrderedDict[tuple, QPixmap]" = OrderedDict()
        self._pending: set[str] = set()
        self._failed: set[str] = set()
        self._banners: "OrderedDict[str, QImage]" = OrderedDict()
        self._wide_urls: set[str] = set()
        self._loaded.connect(self._on_loaded, Qt.QueuedConnection)

    def pixmap(self, url: str, px: int, radius: int):
        """The picture at px x px with rounded corners (radius px // 2 = a circle), or None while it loads."""
        if not url:
            return None
        sized = ytmusic_service._sized(url, max(px * 2, 120))    # twice the size: sharp on high-dpi screens
        key = (sized, px, radius)
        hit = self._pixmaps.get(key)
        if hit is not None:
            self._pixmaps.move_to_end(key)
            return hit
        img = self._images.get(sized)
        if img is None:
            if sized not in self._pending and sized not in self._failed:
                self._pending.add(sized)
                threading.Thread(target=self._download, args=(sized,), daemon=True).start()
            return None
        px_map = self._render(img, px, radius)
        self._pixmaps[key] = px_map
        while len(self._pixmaps) > MAX_PIXMAPS:
            self._pixmaps.popitem(last=False)
        return px_map

    def image(self, url: str, width: int):
        """A wide picture (artist banner) about `width` px wide with its own proportions, or None while it loads."""
        if not url:
            return None
        sized = ytmusic_service._wide(url, width)
        img = self._banners.get(sized)
        if img is not None:
            self._banners.move_to_end(sized)
            return img
        if sized not in self._pending and sized not in self._failed:
            self._pending.add(sized)
            self._wide_urls.add(sized)
            threading.Thread(target=self._download, args=(sized,), daemon=True).start()
        return None

    def _download(self, url: str):
        img = None
        try:
            img = QImage.fromData(ytmusic_service._get(url, timeout=15))
        except Exception:
            img = None
        self._loaded.emit(url, img if img is not None and not img.isNull() else None)

    def _on_loaded(self, url: str, img):
        self._pending.discard(url)
        if img is None:
            self._failed.add(url)
            return
        if url in self._wide_urls:
            self._banners[url] = img
            while len(self._banners) > MAX_BANNERS:
                self._banners.popitem(last=False)
            self.ready.emit()
            return
        self._images[url] = img
        while len(self._images) > MAX_IMAGES:
            self._images.popitem(last=False)
        self.ready.emit()

    @staticmethod
    def _render(img: QImage, px: int, radius: int) -> QPixmap:
        scale = max(1.0, QGuiApplication.primaryScreen().devicePixelRatio()) if QGuiApplication.primaryScreen() else 1.0
        side = int(px * scale)
        scaled = img.scaled(side, side, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        out = QPixmap(side, side)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, side, side), radius * scale, radius * scale)
        p.setClipPath(path)
        p.drawImage((side - scaled.width()) // 2, (side - scaled.height()) // 2, scaled)
        p.end()
        out.setDevicePixelRatio(scale)
        return out
