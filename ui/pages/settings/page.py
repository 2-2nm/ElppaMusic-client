from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ui import theme
from ui.components.animated_menu import AnimatedMenu
from ui.components.common import Card, ElidedLabel
from ui.components.smooth_scroll import SmoothScrollArea
from ui.pages.settings.accent import AccentPicker
from ui.pages.settings.hotkeys import HotkeysDialog
from ui.pages.settings.switch import Switch
from ui.shell.header import CapsuleButton

CONTENT_W = 760
COLUMN_W = 680
WIDE_W = 1280
GAP = 20


class _Row(QWidget):
    def __init__(self, title: str, desc: str, control: QWidget, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 14, 0, 14)
        lay.setSpacing(20)
        text = QVBoxLayout()
        text.setSpacing(2)
        t = QLabel(title)
        t.setFont(theme.font(15, QFont.Weight.DemiBold))
        t.setStyleSheet(f"color:{theme.TEXT};")
        self.desc = ElidedLabel(desc, 13, color=theme.MUTED)
        text.addWidget(t)
        text.addWidget(self.desc)
        lay.addLayout(text, 1)
        lay.addWidget(control, 0, Qt.AlignVCenter)


class _Section(Card):
    radius = 18

    def __init__(self, caption: str, parent=None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(26, 20, 26, 8)
        self._lay.setSpacing(0)
        cap = QLabel(caption.upper())
        cap.setFont(theme.font(11, QFont.Weight.DemiBold, 1.4))
        cap.setStyleSheet(f"color:{theme.MUTED};")
        self._lay.addWidget(cap)
        self._rows = 0

    def add(self, row: QWidget, divider: bool = True):
        if self._rows and divider:
            line = QWidget()
            line.setFixedHeight(1)
            line.setStyleSheet("background:rgba(255,255,255,0.07);")
            self._lay.addWidget(line)
        self._lay.addWidget(row)
        self._rows += 1


class SettingsPage(QWidget):
    coverGlowChanged = Signal(bool)
    immersivePlayerChanged = Signal(bool)
    accentChanged = Signal(str)
    restoreChanged = Signal(bool)
    autoplayChanged = Signal(bool)
    ytCookiesChanged = Signal(str)
    ytDownloadDirRequested = Signal()

    _COOKIES_OPTIONS = (
        ("", "Off (free ~130 kbps)"),
        ("chrome", "Chrome"),
        ("edge", "Edge"),
        ("firefox", "Firefox"),
        ("brave", "Brave"),
        ("opera", "Opera"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = SmoothScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")

        body = QWidget()
        body.setAutoFillBackground(False)
        self.scroll.viewport().setAutoFillBackground(False)
        wrap = QHBoxLayout(body)
        wrap.setContentsMargins(0, 8, 0, 0)

        self._cols = QWidget()
        cols = QHBoxLayout(self._cols)
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(GAP)
        self._left_w, self._left = self._column()
        self._right_w, self._right = self._column()
        cols.addWidget(self._left_w, 1)
        cols.addWidget(self._right_w, 1)
        wrap.addStretch(1)
        wrap.addWidget(self._cols, 1000)
        wrap.addStretch(1)

        ap = _Section("Appearance")
        self.glow = Switch(True)
        self.glow.toggled.connect(self.coverGlowChanged)
        ap.add(_Row("Now Playing cover glow", "Tint the Now Playing screen with the playing album artwork.", self.glow))
        self.immersive = Switch(True)
        self.immersive.toggled.connect(self.immersivePlayerChanged)
        ap.add(_Row("Apple Music Full-Screen Player", "Hide sidebar and float lyrics over cover gradient in Now Playing.", self.immersive))

        ac = _Section("Accent colour")
        hint = QLabel("Used for active tabs, switches, progress bar, and highlights.")
        hint.setWordWrap(True)
        hint.setFont(theme.font(13))
        hint.setStyleSheet(f"color:{theme.MUTED};")
        hint.setContentsMargins(0, 10, 0, 10)
        ac.add(hint)
        self.accent = AccentPicker()
        self.accent.accentPicked.connect(self.accentChanged)
        ac.add(self.accent, divider=False)

        pb = _Section("Playback")
        self.restore = Switch(True)
        self.restore.toggled.connect(self.restoreChanged)
        pb.add(_Row("Resume last session", "Restore your last YouTube Music queue and position on launch.", self.restore))
        self.autoplay = Switch(True)
        self.autoplay.toggled.connect(self.autoplayChanged)
        pb.add(_Row("Autoplay (Infinite Radio)", "Automatically queue similar YouTube Music songs when Up Next runs low.", self.autoplay))

        yt = _Section("Elppa Music")
        self._cookies_browser = ""
        self._cookies_btn = CapsuleButton("Off (free ~130 kbps)", "secondary")
        self._cookies_menu = AnimatedMenu(self)
        self._cookies_menu.centre_on(self._cookies_btn)
        self._cookies_btn.clicked.connect(self._open_cookies_menu)
        yt.add(_Row("Premium cookies browser",
                    "Use a logged-in browser for 256 kbps AAC (requires YouTube Premium).",
                    self._cookies_btn))
        choose_dl = CapsuleButton("Choose", "secondary")
        choose_dl.clicked.connect(self.ytDownloadDirRequested)
        self._yt_dl_row = _Row("MP3 export folder", "", choose_dl)
        yt.add(self._yt_dl_row)

        self.hotkeys_section = _Section("Hotkeys")

        self._sections = [ap, ac, pb, yt, self.hotkeys_section]
        self._wide = None
        self._arrange(False)

        self.scroll.setWidget(body)
        body.setAutoFillBackground(False)       # setWidget() turns it on: grey panel
        self.scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(self.scroll)

    @staticmethod
    def _column():
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 24)
        lay.setSpacing(GAP)
        return w, lay

    def _arrange(self, wide: bool):
        self._wide = wide
        for lay in (self._left, self._right):
            while lay.count():
                lay.takeAt(0)
        for w in (self._sections[:3] if wide else self._sections):
            self._left.addWidget(w)
        for w in (self._sections[3:] if wide else []):
            self._right.addWidget(w)
        self._left.addStretch(1)
        self._right.addStretch(1)
        self._right_w.setVisible(wide)
        self._cols.setMaximumWidth(2 * COLUMN_W + GAP if wide else CONTENT_W)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        wide = self.width() >= WIDE_W
        if wide != self._wide:
            self._arrange(wide)

    def _open_cookies_menu(self):
        self._cookies_menu.clear()
        for key, label in self._COOKIES_OPTIONS:
            self._cookies_menu.add_choice(label, key == self._cookies_browser,
                                          lambda k=key: self._pick_cookies(k))
        self._cookies_menu.popup(self._cookies_btn.mapToGlobal(QPoint(0, self._cookies_btn.height() + 4)))

    def _pick_cookies(self, browser: str):
        self.set_yt_cookies(browser)
        self.ytCookiesChanged.emit(browser)

    def set_yt_cookies(self, browser: str):
        self._cookies_browser = (browser or "").strip().lower()
        label = next((lbl for k, lbl in self._COOKIES_OPTIONS if k == self._cookies_browser),
                     self._cookies_browser.title() or "Off (free ~130 kbps)")
        self._cookies_btn.setText(label)

    def set_yt_download_dir(self, path: str):
        self._yt_dl_row.desc.setText(path)

    def set_accent(self, color: str):
        self.accent.set_accent(color)

    def set_hotkeys(self, service):
        configure = CapsuleButton("Configure", "secondary")
        configure.clicked.connect(lambda: HotkeysDialog(self.window(), service).exec())
        self.hotkeys_section.add(_Row("Keyboard shortcuts", "Playback, navigation and global hotkeys.", configure))

    def set_values(self, cover_glow: bool, restore: bool, autoplay: bool = True, immersive: bool = True):
        self.glow.set_on(cover_glow)
        self.restore.set_on(restore)
        self.autoplay.set_on(autoplay)
        self.immersive.set_on(immersive)