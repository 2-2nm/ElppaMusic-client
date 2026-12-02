"""Keyboard shortcuts of the app: the list of actions, the key of each (saved in the settings), the shortcuts that
work while the window is in front, and the global hotkeys that also work while it is in the background (Windows).

The service only says *which* action was triggered (`triggered(action_id)`); the main window does the work."""
import ctypes
import json
import sys
from ctypes import wintypes
from dataclasses import dataclass

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut

IS_WINDOWS = sys.platform == "win32"

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    group: str
    key: str                 # default key (portable text, as QKeySequence writes it)
    vk: int = 0              # Windows virtual-key code of the default key (only needed for global ones)
    mods: int = 0            # MOD_* flags of the default key
    can_global: bool = False  # playback actions only: navigating the app from outside makes no sense
    repeat: bool = False     # holding the key repeats the action (seek, volume)


PLAYBACK, GENERAL = "Playback", "General"

ACTIONS = (
    Action("play_pause", "Play / Pause", PLAYBACK, "Space", 0x20, 0, True),
    Action("next", "Next song", PLAYBACK, "Ctrl+Right", 0x27, MOD_CONTROL, True),
    Action("prev", "Previous song", PLAYBACK, "Ctrl+Left", 0x25, MOD_CONTROL, True),
    Action("seek_fwd", "Skip forward 5 seconds", PLAYBACK, "Alt+Right", 0x27, MOD_ALT, True, True),
    Action("seek_back", "Skip back 5 seconds", PLAYBACK, "Alt+Left", 0x25, MOD_ALT, True, True),
    Action("vol_up", "Volume up", PLAYBACK, "Ctrl+Up", 0x26, MOD_CONTROL, True, True),
    Action("vol_down", "Volume down", PLAYBACK, "Ctrl+Down", 0x28, MOD_CONTROL, True, True),
    Action("mute", "Mute", PLAYBACK, "Ctrl+M", 0x4D, MOD_CONTROL, True),
    Action("shuffle", "Shuffle", PLAYBACK, "Ctrl+S", 0x53, MOD_CONTROL, True),
    Action("repeat", "Repeat", PLAYBACK, "Ctrl+R", 0x52, MOD_CONTROL, True),
    Action("fullscreen", "Full screen", GENERAL, "F11"),
    Action("search", "Search", GENERAL, "Ctrl+F"),
    Action("go_library", "Go to Library", GENERAL, "Ctrl+1"),
    Action("go_player", "Go to Player", GENERAL, "Ctrl+2"),
    Action("go_playlists", "Go to Playlists", GENERAL, "Ctrl+3"),
    Action("go_folders", "Go to Folders", GENERAL, "Ctrl+4"),
    Action("go_settings", "Go to Settings", GENERAL, "Ctrl+5"),
)
BY_ID = {a.id: a for a in ACTIONS}


def _portable(text: str) -> str:
    return QKeySequence(text).toString(QKeySequence.SequenceFormat.PortableText) if text else ""


@dataclass
class Captured:
    """A key combination as the user pressed it."""
    key: str      # portable text, what is saved and given to QShortcut
    vk: int       # Windows virtual-key code (0 when unknown)
    mods: int     # MOD_* flags


_MODIFIER_KEYS = {int(k) for k in (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
                                   Qt.Key.Key_AltGr, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R,
                                   Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock, Qt.Key.Key_ScrollLock,
                                   Qt.Key.Key_unknown)}


def _fallback_vk(key: int) -> int:
    """Virtual-key code from the Qt key, for when the event has no native one: letters, digits, F1-F24, space."""
    if 0x30 <= key <= 0x39 or 0x41 <= key <= 0x5A or key == 0x20:
        return key
    f1 = int(Qt.Key.Key_F1)
    if f1 <= key <= f1 + 23:
        return 0x70 + (key - f1)
    return 0


def from_key_event(e) -> Captured | None:
    """The combination of a key press, or None while only modifier keys are down."""
    combo = e.keyCombination()
    key = int(combo.key().value if hasattr(combo.key(), "value") else combo.key())
    if key in _MODIFIER_KEYS:
        return None
    m = e.modifiers()
    mods = 0
    if m & Qt.KeyboardModifier.AltModifier:
        mods |= MOD_ALT
    if m & Qt.KeyboardModifier.ControlModifier:
        mods |= MOD_CONTROL
    if m & Qt.KeyboardModifier.ShiftModifier:
        mods |= MOD_SHIFT
    if m & Qt.KeyboardModifier.MetaModifier:
        mods |= MOD_WIN
    text = QKeySequence(combo).toString(QKeySequence.SequenceFormat.PortableText)
    if not text:
        return None
    vk = int(e.nativeVirtualKey()) if IS_WINDOWS else 0
    return Captured(text, vk or _fallback_vk(key), mods)


class _HotkeyFilter(QAbstractNativeEventFilter):
    """Receives WM_HOTKEY (thread-level hotkeys, registered without a window)."""

    def __init__(self, on_id):
        super().__init__()
        self._on_id = on_id

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                self._on_id(int(msg.wParam))
                return True, 0
        return False, 0


class HotkeyService(QObject):
    triggered = Signal(str)       # action id
    changed = Signal()            # a key or a Global switch changed
    globalFailed = Signal(str)    # action id: another app already owns that combination (sent after `changed`)

    def __init__(self, settings, window, parent=None):
        super().__init__(parent or window)
        self._settings = settings
        self._window = window
        self._b: dict[str, dict] = {}
        self._shortcuts: dict[str, QShortcut] = {}
        self._registered: set[int] = set()
        self._suspended = False
        self._filter = None
        self.global_supported = IS_WINDOWS
        self._load()
        for a in ACTIONS:
            sc = QShortcut(QKeySequence(), window)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.setAutoRepeat(a.repeat)
            sc.activated.connect(lambda aid=a.id: self.triggered.emit(aid))
            self._shortcuts[a.id] = sc
        self._apply()

    # ---------- reading ----------
    def actions(self):
        return ACTIONS

    def key(self, action_id: str) -> str:
        return self._b[action_id]["k"]

    def display(self, action_id: str) -> str:
        k = self._b[action_id]["k"]
        return QKeySequence(k).toString(QKeySequence.SequenceFormat.NativeText) if k else ""

    def is_global(self, action_id: str) -> bool:
        return self._b[action_id]["g"]

    def is_default(self, action_id: str) -> bool:
        return self._b[action_id] == self._default(BY_ID[action_id])

    def owner_of(self, key: str, exclude: str = "") -> str | None:
        """The action that already uses this key (portable text), if any."""
        for a in ACTIONS:
            if a.id != exclude and self._b[a.id]["k"] and self._b[a.id]["k"] == key:
                return a.id
        return None

    # ---------- changing ----------
    def set_key(self, action_id: str, cap: Captured):
        b = self._b[action_id]
        b.update(k=cap.key, vk=cap.vk, m=cap.mods)
        self._commit()

    def clear(self, action_id: str):
        self._b[action_id].update(k="", vk=0, m=0, g=False)
        self._commit()

    def set_global(self, action_id: str, on: bool) -> bool:
        """Turns Global on / off; False when it could not be turned on (the combination is taken)."""
        a, b = BY_ID[action_id], self._b[action_id]
        if on and not (self.global_supported and a.can_global and b["k"]):
            return False
        b["g"] = on
        self._commit()
        return b["g"] == on

    def reset(self, action_id: str):
        self._b[action_id] = self._default(BY_ID[action_id])
        self._commit()

    def reset_all(self):
        for a in ACTIONS:
            self._b[a.id] = self._default(a)
        self._commit()

    def suspend(self, on: bool):
        """While a key is being recorded no shortcut and no global hotkey may fire."""
        if on != self._suspended:
            self._suspended = on
            if on:
                self._apply()
            else:
                self._commit()  # registers the global hotkeys again (and tells the page if one was refused)

    def shutdown(self):
        self._unregister_all()
        if self._filter is not None:
            QCoreApplication.instance().removeNativeEventFilter(self._filter)
            self._filter = None

    # ---------- storage ----------
    @staticmethod
    def _default(a: Action) -> dict:
        return {"k": _portable(a.key), "vk": a.vk, "m": a.mods, "g": False}

    def _load(self):
        for a in ACTIONS:
            raw = self._settings.value(f"hotkeys/{a.id}", "", type=str)
            b = None
            if raw:
                try:
                    d = json.loads(raw)
                    b = {"k": _portable(str(d.get("k", ""))), "vk": int(d.get("vk", 0)), "m": int(d.get("m", 0)),
                         "g": bool(d.get("g", False)) and a.can_global}
                except (ValueError, TypeError, AttributeError):
                    b = None
            self._b[a.id] = b or self._default(a)

    def _save(self):
        for a in ACTIONS:
            self._settings.setValue(f"hotkeys/{a.id}", json.dumps(self._b[a.id]))

    def _commit(self):
        failed = self._apply()
        self._save()
        self.changed.emit()
        for aid in failed:
            self.globalFailed.emit(aid)

    # ---------- shortcuts and global hotkeys ----------
    def _apply(self) -> list[str]:
        """Sets the shortcuts and registers the global hotkeys; returns the actions whose global hotkey was refused."""
        self._unregister_all()
        failed = []
        for i, a in enumerate(ACTIONS, start=1):
            b = self._b[a.id]
            is_global = False
            if b["g"] and not self._suspended:
                is_global = self._register(i, b["vk"], b["m"])
                if not is_global:
                    b["g"] = False
                    failed.append(a.id)
            sc = self._shortcuts[a.id]
            sc.setKey(QKeySequence(b["k"]) if b["k"] else QKeySequence())
            # a registered global hotkey swallows its key system-wide, so the shortcut would never fire anyway
            sc.setEnabled(not self._suspended and not is_global and bool(b["k"]))
        return failed

    def _register(self, index: int, vk: int, mods: int) -> bool:
        if not IS_WINDOWS or not vk:
            return False
        if self._filter is None:
            self._filter = _HotkeyFilter(self._on_global)
            QCoreApplication.instance().installNativeEventFilter(self._filter)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        ok = bool(user32.RegisterHotKey(None, index, mods | MOD_NOREPEAT, vk))
        if ok:
            self._registered.add(index)
        return ok

    def _unregister_all(self):
        if not IS_WINDOWS or not self._registered:
            self._registered.clear()
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        for index in self._registered:
            user32.UnregisterHotKey(None, index)
        self._registered.clear()

    def _on_global(self, index: int):
        if 1 <= index <= len(ACTIONS) and not self._suspended:
            self.triggered.emit(ACTIONS[index - 1].id)