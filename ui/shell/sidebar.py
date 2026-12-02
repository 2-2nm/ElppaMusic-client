from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from ui import theme
from ui.components.common import ElidedLabel
from ui.icons import draw_icon
from ui.logo import paint_logo
from ui.shell.navigation import Page

SIDEBAR_W = 236


class Logo(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 26)
        self.setProperty("dragRegion", True)

    def paintEvent(self, e):
        p = QPainter(self)
        paint_logo(p, QRectF(0, 0, 26, 26))


class _SearchIcon(QWidget):
    def __init__(self, box: QLineEdit):
        super().__init__(box)
        self.setFixedSize(15, 15)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.move(10, (box.height() - 15) // 2)

    def paintEvent(self, e):
        p = QPainter(self)
        draw_icon(p, "search", QRectF(self.rect()), theme.MUTED)


class NavItem(QAbstractButton):
    def __init__(self, icon: str, text: str, parent=None):
        super().__init__(parent)
        self.icon_name, self.label = icon, text
        self.setFixedHeight(31)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        active, hover = self.isChecked(), self.underMouse()
        if active or hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 28 if active else 12))
            p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        draw_icon(p, self.icon_name, QRectF(10, (self.height() - 16) / 2, 16, 16), theme.ACCENT)
        p.setFont(theme.font(13, QFont.Weight.DemiBold if active else QFont.Weight.Medium))
        p.setPen(QColor("#ffffff" if (active or hover) else "#e5e5ea"))
        w = max(0, self.width() - 42)
        p.drawText(QRectF(34, 0, w, self.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.label, Qt.ElideRight, int(w)))


class SectionLabel(QWidget):
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._text = text
        self.setFixedHeight(22)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setFont(theme.font(11, QFont.Weight.DemiBold, 0.3))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(10, 4, self.width() - 12, 16), Qt.AlignLeft | Qt.AlignVCenter, self._text)


class Sidebar(QWidget):
    pageSelected = Signal(int)
    searchSubmitted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(SIDEBAR_W)
        self.setProperty("dragRegion", True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 14, 12, 14)
        lay.setSpacing(2)

        # Brand header (drag region)
        head = QWidget()
        head.setProperty("dragRegion", True)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(6, 0, 0, 0)
        hl.setSpacing(8)
        hl.addWidget(Logo())
        self.title = ElidedLabel("Elppa Music", 18, QFont.Weight.Bold)
        self.title.setProperty("dragRegion", True)
        hl.addWidget(self.title, 1)
        lay.addWidget(head)

        lay.addSpacing(10)

        # Apple Music sidebar search box
        self.search_box = QLineEdit()
        self.search_box.setObjectName("search")
        self.search_box.setFixedHeight(32)
        self.search_box.setPlaceholderText("Search")
        _SearchIcon(self.search_box)
        self.search_box.returnPressed.connect(self._on_search)
        lay.addWidget(self.search_box)

        lay.addSpacing(12)
        lay.addWidget(SectionLabel("Elppa Music"))

        self._group = QButtonGroup(self)
        self.nav_listen = NavItem("home", "Home")
        self.nav_new = NavItem("star", "New")
        self.nav_radio = NavItem("radio", "Radio")
        self.nav_search = NavItem("search", "Search")
        for pid, item in ((Page.LISTEN_NOW, self.nav_listen),
                          (Page.NEW, self.nav_new),
                          (Page.RADIO, self.nav_radio),
                          (Page.SEARCH, self.nav_search)):
            self._group.addButton(item, pid)
            lay.addWidget(item)

        lay.addSpacing(12)
        lay.addWidget(SectionLabel("Library"))
        self.nav_recent = NavItem("clock", "Recently Played")
        self.nav_favs = NavItem("heart", "Favourites")
        self.nav_playlists = NavItem("playlist", "Playlists")
        for pid, item in ((Page.RECENT, self.nav_recent),
                          (Page.FAVORITES, self.nav_favs),
                          (Page.PLAYLISTS, self.nav_playlists)):
            self._group.addButton(item, pid)
            lay.addWidget(item)

        lay.addSpacing(12)
        lay.addWidget(SectionLabel("Player"))
        self.nav_now = NavItem("wave", "Now Playing")
        self._group.addButton(self.nav_now, Page.PLAYER)
        lay.addWidget(self.nav_now)

        self.nav_listen.setChecked(True)
        self._group.idClicked.connect(self.pageSelected)

        lay.addStretch(1)

        div = QWidget()
        div.setFixedHeight(1)
        div.setStyleSheet("background:rgba(255,255,255,0.08);")
        lay.addWidget(div)
        lay.addSpacing(6)

        self.nav_settings = NavItem("gear", "Settings")
        self._group.addButton(self.nav_settings, Page.SETTINGS)
        lay.addWidget(self.nav_settings)

    def _on_search(self):
        q = self.search_box.text().strip()
        if q:
            self.searchSubmitted.emit(q)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(37, 37, 39, 245))
        p.setPen(QColor(255, 255, 255, 20))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
