from PySide6.QtCore import QCoreApplication, QEasingCurve, QEvent, QObject, QPoint, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QImage, QPainter, QRegion
from PySide6.QtWidgets import QStackedWidget, QWidget


def snapshot(w: QWidget) -> QImage:
    """Picture of a page on a transparent background. Only the page and its children are drawn: no window
    background fill (the palette's dark Window colour is what showed up as a black flash in the translucent window)."""
    dpr = w.devicePixelRatioF()
    img = QImage(max(1, int(w.width() * dpr)), max(1, int(w.height() * dpr)), QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    w.render(img, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return img


class _Blend(QWidget):
    """Draws the page that is leaving fading out and the page that is arriving fading in."""

    def __init__(self, parent, old: QImage, new: QImage):
        super().__init__(parent)
        self._old, self._new = old, new
        self._t = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_progress(self, t: float):
        self._t = t
        self.update()

    def paintEvent(self, e):
        dpr = self.devicePixelRatioF()
        mix = QImage(max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)), QImage.Format_ARGB32_Premultiplied)
        mix.setDevicePixelRatio(dpr)
        mix.fill(Qt.transparent)
        q = QPainter(mix)  # mixed off screen first, so "plus" adds the two pages and not the window behind them
        q.setOpacity(1.0 - self._t)
        q.drawImage(0, 0, self._old)
        q.setCompositionMode(QPainter.CompositionMode_Plus)
        q.setOpacity(self._t)
        q.drawImage(0, 0, self._new)
        q.end()
        QPainter(self).drawImage(0, 0, mix)


class FadeStack(QStackedWidget):
    """QStackedWidget whose pages cross-fade when switched with fade_to(). setCurrentIndex() switches at once."""

    def __init__(self, parent=None, duration: int = 220):
        super().__init__(parent)
        self._anim = QVariantAnimation(self, duration=duration)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._step)
        self._anim.finished.connect(self._finish)
        self._blend = None
        self._page = None  # the page that is current but hidden while the two pictures blend

    def _set(self, index: int):
        QStackedWidget.setCurrentIndex(self, index)

    def setCurrentIndex(self, index: int):
        self._finish()
        self._set(index)

    def fade_to(self, index: int, prepare=None):
        """`prepare` (optional) runs after the picture of the old page was taken and before the new page is
        shown: use it for changes around the stack that resize it (they must not end up in the old picture)."""
        self._finish()  # a fade still running is completed first, so quick clicks never stack up
        if index == self.currentIndex():
            if prepare:
                prepare()
            return
        old = self.currentWidget()
        if old is None or not self.isVisible():
            if prepare:
                prepare()
            self._set(index)
            return
        old_img = snapshot(old)
        if prepare:
            prepare()
        self._set(index)  # shows the new page, which lays it out; nothing is painted before this method returns
        self._page = self.currentWidget()
        new_img = snapshot(self._page)
        self._page.hide()  # no real page while the two pictures blend (it stays the current one)
        self._blend = _Blend(self, old_img, new_img)
        self._blend.setGeometry(self.rect())
        self._blend.show()
        self._blend.raise_()
        self._anim.start()

    def _step(self, v):
        if self._blend is not None:
            self._blend.set_progress(float(v))

    def _finish(self):
        if self._blend is None:
            return
        self._anim.stop()
        blend, self._blend = self._blend, None
        self._page.show()  # the real page takes over from the picture in the same step
        self._page = None
        blend.hide()
        blend.deleteLater()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._blend is not None:
            self._blend.setGeometry(self.rect())


class ContentFade(QObject):
    """Cross-fades the area of `host` under its top bar when `change` swaps which of the `content` widgets is shown
    there (tabs, a list -> a profile -> an album ...). The top bar itself stays live. The real widgets are hidden while
    the two pictures blend; when they come back and differ from the picture of the new state (data that arrived
    meanwhile, covers), one short extra blend settles the difference, so nothing ever pops in."""

    def __init__(self, host: QWidget, content: list, duration: int = 220):
        super().__init__(host)
        self._host, self._content, self._duration = host, list(content), duration
        self._blend = None
        self._shown: list = []      # the content widgets hidden while the pictures blend
        self._new = None            # the picture of the state that is being blended in
        self._settle = 0            # extra blends still allowed for this change
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._step)
        self._anim.finished.connect(self._done)
        host.installEventFilter(self)

    def _rect(self) -> QRect:
        lay = self._host.layout()
        y = lay.itemAt(0).geometry().bottom() + 1 + lay.spacing()       # under the top bar
        return QRect(0, y, self._host.width(), max(0, self._host.height() - y))

    def _grab(self, rect: QRect) -> QImage:
        dpr = self._host.devicePixelRatioF()
        img = QImage(max(1, int(rect.width() * dpr)), max(1, int(rect.height() * dpr)),
                     QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        self._host.render(img, QPoint(), QRegion(rect), QWidget.RenderFlag.DrawChildren)
        return img

    def _settled(self):
        self._host.layout().activate()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)  # lay the new content out before it is pictured

    def run(self, change):
        self.finish()  # a fade still running is completed first, so quick clicks never stack up
        if not self._host.isVisible() or self._rect().height() <= 0:
            change()
            return
        rect = self._rect()
        old = self._grab(rect)
        change()
        self._settled()
        new = self._grab(rect)
        if new == old:
            return
        self._settle = 1
        self._begin(old, new, rect, self._duration)

    def _begin(self, old: QImage, new: QImage, rect: QRect, duration: int):
        self._new = new
        self._shown = [w for w in self._content if w.isVisible()]
        for w in self._shown:  # hidden, but they keep their space: the top bar must not slide down into the free room
            self._retain(w, True)
            w.hide()
        self._blend = _Blend(self._host, old, new)
        self._blend.setGeometry(rect)
        self._blend.show()
        self._blend.raise_()
        self._anim.setDuration(duration)
        self._anim.start()

    @staticmethod
    def _retain(w: QWidget, on: bool):
        sp = w.sizePolicy()
        sp.setRetainSizeWhenHidden(on)
        w.setSizePolicy(sp)

    def _step(self, v):
        if self._blend is not None:
            self._blend.set_progress(float(v))

    def _done(self):
        if self._blend is None:
            return
        rect, new = self._blend.geometry(), self._new
        self.finish()
        if self._settle > 0:
            self._settle -= 1
            self._settled()
            cur = self._grab(rect)
            if cur != new:  # something changed while the pictures blended: fade to the real thing (same event: no flicker)
                self._begin(new, cur, rect, int(self._duration * 0.8))

    def finish(self):
        if self._blend is None:
            return
        self._anim.stop()
        blend, self._blend = self._blend, None
        blend.hide()
        blend.deleteLater()
        for w in self._shown:  # the real widgets take over from the picture in the same step
            self._retain(w, False)
            w.show()
        self._shown = []

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize and self._blend is not None:
            self.finish()
        return False