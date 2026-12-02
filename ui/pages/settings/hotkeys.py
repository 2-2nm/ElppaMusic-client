from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from services import hotkey_service
from ui import theme
from ui.components.smooth_scroll import SmoothScrollArea
from ui.components.dialogs import ThemedDialog, confirm
from ui.pages.settings.switch import Switch
from ui.shell.header import CapsuleButton

KEY_W = 170      # width of the key capsule
KEY_H = 34
GAP = 14         # gap between the Global switch and the key capsule
GLOBAL_W = 64    # width of the Global column (the switch sits in the middle of it)
ERROR = "#ff8a98"

_MOD_MASK = (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
             | Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.MetaModifier)


class KeyCapsule(QAbstractButton):
    """Shows a key combination. A click starts listening: the next combination pressed is reported with
    `captured`, Backspace / Delete clears it (`cleared`), Esc cancels."""
    captured = Signal(object)         # hotkey_service.Captured
    cleared = Signal()
    listeningChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._listening = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.ClickFocus)  # focus only by a click, so Tab never lands here
        self.setFixedSize(KEY_W, KEY_H)
        self.clicked.connect(self._start)

    def set_text(self, text: str):
        self._text = text
        self.update()

    def _start(self):
        if not self._listening:
            self._listening = True
            self.setFocus(Qt.MouseFocusReason)
            self.listeningChanged.emit(True)
            self.update()

    def _stop(self):
        if self._listening:
            self._listening = False
            self.listeningChanged.emit(False)
            self.update()

    def event(self, e):
        if self._listening and e.type() == QEvent.Type.ShortcutOverride:
            e.accept()  # the key is for us, not for an app shortcut (Space, Ctrl+M, ...)
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if not self._listening:
            super().keyPressEvent(e)
            return
        if e.isAutoRepeat():
            return
        plain = not bool(e.modifiers() & _MOD_MASK)
        if plain and e.key() == Qt.Key_Escape:
            self._stop()
            return
        if plain and e.key() in (Qt.Key_Backspace, Qt.Key_Delete):
            self._stop()
            self.cleared.emit()
            return
        cap = hotkey_service.from_key_event(e)
        if cap is None:  # only a modifier is down so far: wait for the real key
            return
        self._stop()
        self.captured.emit(cap)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._stop()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._stop()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hover = self.underMouse()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 51 if hover else 31))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        if self._listening:
            accent = QColor(theme.ACCENT)
            p.setPen(QPen(accent, 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            text, color = "Press a key\u2026", accent
        elif self._text:
            text, color = self._text, QColor(theme.TEXT)
        else:
            text, color = "None", QColor(theme.DIM)
        p.setPen(color)
        p.setFont(theme.font(14, QFont.Weight.DemiBold))
        p.drawText(r, Qt.AlignCenter, text)


class _Line(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(1)
        self.setStyleSheet("background:rgba(255,255,255,0.07);")


class _ActionRow(QWidget):
    """One action: its name (and a note when something went wrong), the Global switch and the key."""

    def __init__(self, action, service):
        super().__init__()
        self._a, self._svc = action, service
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 7, 0, 7)
        lay.setSpacing(GAP)
        text = QVBoxLayout()
        text.setSpacing(1)
        title = QLabel(action.label)
        title.setFont(theme.font(15, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color:{theme.TEXT};")
        self.note = QLabel()
        self.note.setFont(theme.font(13))
        self.note.setStyleSheet(f"color:{ERROR};")
        self.note.hide()
        text.addWidget(title)
        text.addWidget(self.note)
        lay.addLayout(text, 1)

        self.glob = None
        if service.global_supported and action.can_global:
            self.glob = Switch(False)
            self.glob.toggled.connect(self._on_global)
            cell = QWidget()
            cell.setFixedWidth(GLOBAL_W)
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.addWidget(self.glob, 0, Qt.AlignCenter)
            lay.addWidget(cell, 0, Qt.AlignVCenter)
        self.key = KeyCapsule()
        self.key.captured.connect(self._on_captured)
        self.key.cleared.connect(lambda: service.clear(action.id))
        self.key.listeningChanged.connect(service.suspend)
        lay.addWidget(self.key, 0, Qt.AlignVCenter)
        self.refresh()

    def refresh(self):
        self.key.set_text(self._svc.display(self._a.id))
        if self.glob is not None:
            self.glob.set_on(self._svc.is_global(self._a.id))
            self.glob.setEnabled(bool(self._svc.key(self._a.id)))
        self.show_note("")

    def show_note(self, text: str):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _on_global(self, on: bool):
        if not self._svc.set_global(self._a.id, on):
            if self.glob is not None:
                self.glob.set_on(False)
            if on:
                self.show_note("Another app already uses this key, so Global stays off.")

    def _on_captured(self, cap):
        other = self._svc.owner_of(cap.key, exclude=self._a.id)
        if other is not None:
            label = hotkey_service.BY_ID[other].label
            shown = self._svc.display(other)
            if not confirm(self.window(), "Key already in use",
                           f"{shown} is used for \u201c{label}\u201d. Move it to \u201c{self._a.label}\u201d?",
                           "Move"):
                return
            self._svc.clear(other)
        self._svc.set_key(self._a.id, cap)


class HotkeysPanel(QWidget):
    """The actions grouped as Playback / General, one row each (shown in the Hotkeys dialog)."""

    def __init__(self, service, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self._rows: dict[str, _ActionRow] = {}
        group = None
        for a in service.actions():
            if a.group != group:
                group = a.group
                lay.addWidget(self._group_head(group, with_global=service.global_supported and a.can_global))
            else:
                lay.addWidget(_Line())
            row = _ActionRow(a, service)
            self._rows[a.id] = row
            lay.addWidget(row)
        lay.addStretch(1)
        service.changed.connect(self._refresh)
        service.globalFailed.connect(self._on_global_failed)

    @staticmethod
    def _group_head(name: str, with_global: bool) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 16, 0, 4)
        lay.setSpacing(GAP)
        cap = QLabel(name.upper())
        cap.setFont(theme.font(11, QFont.Weight.Medium, 1.6))
        cap.setStyleSheet(f"color:{theme.MUTED};")
        lay.addWidget(cap, 1)
        if with_global:
            g = QLabel("GLOBAL")
            g.setFont(theme.font(11, QFont.Weight.Medium, 1.6))
            g.setStyleSheet(f"color:{theme.MUTED};")
            g.setFixedWidth(GLOBAL_W)
            g.setAlignment(Qt.AlignCenter)
            lay.addWidget(g)
            lay.addSpacing(KEY_W)  # the layout's own gap sits between GLOBAL and this space
        return w

    def _refresh(self):
        for row in self._rows.values():
            row.refresh()

    def _on_global_failed(self, action_id: str):
        row = self._rows.get(action_id)
        if row is not None:
            row.show_note("Another app already uses this key, so Global stays off.")


class HotkeysDialog(ThemedDialog):
    """All hotkeys in one dialog: the list scrolls, Reset all on the left, Done on the right."""
    card_w = 640

    def __init__(self, parent, service):
        hint = "Click a key, then press the new combination. Esc cancels, Backspace clears."
        if service.global_supported:
            hint += " A Global hotkey also works while JA Music is in the background."
        super().__init__(parent, "Hotkeys", hint)
        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self.panel = HotkeysPanel(service)
        scroll.setWidget(self.panel)
        self.panel.setAutoFillBackground(False)  # after setWidget(): it switches the fill on, which paints the palette colour
        scroll.viewport().setAutoFillBackground(False)
        win = parent.window() if parent is not None else None
        avail = win.height() - 300 if win is not None else 520
        scroll.setFixedHeight(max(260, min(560, avail)))  # a short window gets a shorter list
        self.body.addWidget(scroll)
        self.body.addSpacing(22)
        row = QHBoxLayout()
        row.setSpacing(10)
        reset = CapsuleButton("Reset all", "secondary")
        reset.clicked.connect(service.reset_all)
        done = CapsuleButton("Done", "primary")
        done.clicked.connect(self.accept)
        row.addWidget(reset)
        row.addStretch(1)
        row.addWidget(done)
        self.body.addLayout(row)