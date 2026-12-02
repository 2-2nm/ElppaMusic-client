from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui import theme
from ui.components.common import CoverLabel, ElidedLabel, IconButton
from ui.components.progress_bar import ProgressBar
from ui.icons import draw_icon
from ui.logo import paint_logo
from ui.pages.now_playing.controls import ModeButton


class VolumeIcon(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._name = "volume"

    def set_level(self, v: float):
        name = "volume_mute" if v <= 0.001 else "volume_low" if v < 0.5 else "volume"
        if name != self._name:
            self._name = name
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        draw_icon(p, self._name, QRectF(self.rect()), theme.MUTED)


class _TopPlayButton(QAbstractButton):
    """Flat Apple Music transport play/pause glyph without a heavy circle."""

    def __init__(self, size=34, parent=None):
        super().__init__(parent)
        self._playing = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def set_playing(self, v: bool):
        self._playing = v
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.underMouse() or self.isDown():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 32 if self.isDown() else 20))
            p.drawEllipse(QRectF(self.rect()).adjusted(2, 2, -2, -2))
        r = QRectF(0, 0, 20, 20)
        r.moveCenter(QRectF(self.rect()).center())
        draw_icon(p, "pause" if self._playing else "play", r, "#ffffff")


class _IdleLogo(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(22, 22)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setOpacity(0.55)
        paint_logo(p, QRectF(0, 0, 22, 22))


class _LcdPill(QWidget):
    """Apple Music center LCD display: cover + title + artist/album + flush bottom scrubber."""
    clicked = Signal()
    seekRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(42)
        self.setMinimumWidth(240)
        self.setMaximumWidth(480)
        self.setCursor(Qt.PointingHandCursor)
        self._pressed = False
        self._has_track = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 1)
        outer.setSpacing(1)

        top = QHBoxLayout()
        top.setSpacing(9)
        self.cover = CoverLabel(30, 5)
        top.addWidget(self.cover)

        info = QVBoxLayout()
        info.setSpacing(0)
        self.title = ElidedLabel("Not Playing", 12, QFont.Weight.DemiBold)
        self.sub = ElidedLabel("YouTube Music", 11, color=theme.MUTED)
        info.addWidget(self.title)
        info.addWidget(self.sub)
        top.addLayout(info, 1)

        self.t_cur = QLabel("0:00")
        self.t_tot = QLabel("0:00")
        sep = QLabel("/")
        for l in (self.t_cur, sep, self.t_tot):
            l.setFont(theme.font(10))
            l.setStyleSheet(f"color:{theme.DIM};")
        top.addWidget(self.t_cur)
        top.addWidget(sep)
        top.addWidget(self.t_tot)
        outer.addLayout(top)

        self.bar = ProgressBar(theme.ACCENT, theme.ACCENT_B)
        self.bar.setFixedHeight(6)
        self.bar.seekRequested.connect(self.seekRequested)
        outer.addWidget(self.bar)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(255, 255, 255, 16))
        p.setPen(QColor(255, 255, 255, 20))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

    def mousePressEvent(self, e):
        self._pressed = e.button() == Qt.LeftButton
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pressed and e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        self._pressed = False
        super().mouseReleaseEvent(e)


class PlayerBar(QWidget):
    """Apple Music top transport & LCD toolbar."""
    prevClicked = Signal()
    nextClicked = Signal()
    toggleClicked = Signal()
    shuffleClicked = Signal()
    repeatClicked = Signal()
    seekRequested = Signal(float)
    volumeChanged = Signal(float)
    openRequested = Signal()
    lyricsRequested = Signal()
    queueRequested = Signal()
    downloadRequested = Signal()
    favoriteRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(52)
        self.setProperty("dragRegion", True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 8, 0)
        lay.setSpacing(12)

        # Left: Flat Apple Music transport controls
        self.shuffle_btn = ModeButton("shuffle", size=30, icon_px=15)
        self.repeat_btn = ModeButton("repeat", size=30, icon_px=15)
        prev = IconButton("prev", 30, 17)
        nxt = IconButton("next", 30, 17)
        self.play_btn = _TopPlayButton(34)
        self.shuffle_btn.clicked.connect(self.shuffleClicked)
        self.repeat_btn.clicked.connect(self.repeatClicked)
        prev.clicked.connect(self.prevClicked)
        nxt.clicked.connect(self.nextClicked)
        self.play_btn.clicked.connect(self.toggleClicked)

        ctl = QHBoxLayout()
        ctl.setSpacing(2)
        for w in (self.shuffle_btn, prev, self.play_btn, nxt, self.repeat_btn):
            ctl.addWidget(w)
        lay.addLayout(ctl)

        lay.addStretch(1)

        # Center: Apple Music LCD pill
        self.lcd = _LcdPill()
        self.lcd.clicked.connect(self.openRequested)
        self.lcd.seekRequested.connect(self.seekRequested)
        lay.addWidget(self.lcd, 10)

        lay.addStretch(1)

        # Right: Volume + Download + Lyrics + Up Next
        self.vol_icon = VolumeIcon()
        self.volume = ProgressBar("#ffffff", "#ffffff")
        self.volume.setFixedWidth(74)
        self.volume.seekRequested.connect(self.volumeChanged)

        self.fav_btn = IconButton("heart", 28, 15, checkable=True)
        self.fav_btn.clicked.connect(self.favoriteRequested)
        self.fav_btn.setEnabled(False)

        self.dl_btn = IconButton("download", 28, 15)
        self.dl_btn.clicked.connect(self.downloadRequested)
        self.dl_btn.setEnabled(False)

        self.lyrics_btn = IconButton("lyrics", 28, 16)
        self.lyrics_btn.clicked.connect(self.lyricsRequested)

        self.queue_btn = IconButton("queue", 28, 16)
        self.queue_btn.clicked.connect(self.queueRequested)

        right = QHBoxLayout()
        right.setSpacing(4)
        right.addWidget(self.vol_icon)
        right.addWidget(self.volume)
        right.addSpacing(8)
        right.addWidget(self.fav_btn)
        right.addWidget(self.dl_btn)
        right.addWidget(self.lyrics_btn)
        right.addWidget(self.queue_btn)
        lay.addLayout(right)

    def set_track(self, track):
        self.lcd.cover.set_track(track)
        self.lcd.title.setText(track.title)
        sub = " \u2014 ".join(x for x in (track.artist, track.album) if x)
        self.lcd.sub.setText(sub or "YouTube Music")
        self.dl_btn.setEnabled(True)
        self.fav_btn.setEnabled(True)

    def set_playing(self, v: bool):
        self.play_btn.set_playing(v)

    def set_modes(self, shuffle: bool, repeat: str):
        self.shuffle_btn.set_state(shuffle)
        self.repeat_btn.set_state(repeat != "off", repeat == "one")

    def set_progress(self, pos_ms: int, dur_ms: int):
        self.lcd.t_cur.setText(theme.fmt_time(pos_ms))
        self.lcd.t_tot.setText(theme.fmt_time(dur_ms))
        self.lcd.bar.set_value(pos_ms / dur_ms if dur_ms else 0)

    def set_volume(self, v: float):
        self.volume.set_value(v)
        self.vol_icon.set_level(v)

    def set_favorite(self, fav: bool):
        self.fav_btn.setStyleSheet(f"color:{theme.ACCENT};" if fav else "")
        self.fav_btn.setChecked(fav)