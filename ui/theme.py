from datetime import datetime
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase

# Apple Music Dark Theme Palette (macOS / Windows current)
BG = "#1F1F1F"
SIDEBAR_BG = "#252527"
BAR_BG = "#232325"
CARD_BG = "#2C2C2E"
TEXT = "#FFFFFF"
MUTED = "#98989D"
DIM = "#636366"

# Signature Apple Music Coral Red
DEFAULT_ACCENT = "#FA243C"
CHOSEN = DEFAULT_ACCENT
ACCENT = "#FA243C"
ACCENT_B = "#FF4D63"
GRAD_A = "#FA243C"
GRAD_B = "#FF375F"


def set_accent(value: str) -> str:
    global CHOSEN, ACCENT, ACCENT_B, GRAD_A, GRAD_B
    c = QColor(str(value))
    if not c.isValid():
        c = QColor(DEFAULT_ACCENT)
    CHOSEN = c.name()
    if CHOSEN.lower() == DEFAULT_ACCENT.lower():
        ACCENT, ACCENT_B, GRAD_A, GRAD_B = "#FA243C", "#FF4D63", "#FA243C", "#FF375F"
        return CHOSEN
    h, s, l, _ = c.getHslF()
    h = max(h, 0.0)
    turn = 24 / 360
    hsl = lambda hh, ss, ll: QColor.fromHslF(hh % 1.0, min(1.0, max(0.0, ss)), min(1.0, max(0.0, ll))).name()
    ACCENT = hsl(h, s, max(l, 0.56))
    ACCENT_B = hsl(h + turn, s, max(l, 0.62))
    GRAD_A = hsl(h, s, min(max(l, 0.50), 0.60))
    GRAD_B = hsl(h + turn, s, min(max(l, 0.54), 0.66))
    return CHOSEN


def accent_color(alpha: int = 255) -> QColor:
    c = QColor(ACCENT)
    c.setAlpha(alpha)
    return c


def accentize(qss: str) -> str:
    r, g, b, _ = QColor(ACCENT).getRgb()
    return qss.replace("250,36,60", f"{r},{g},{b}").replace("#FA243C", GRAD_A)


FAMILY = "Poppins"
FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def load_fonts() -> None:
    for f in sorted(FONT_DIR.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


def font(px: int, weight=QFont.Weight.Normal, spacing: float = 0.0) -> QFont:
    f = QFont()
    f.setFamilies(["SF Pro Display", "SF Pro Text", "Inter", "Segoe UI Variable", "Segoe UI", FAMILY, "Arial"])
    f.setPixelSize(px)
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


def fmt_time(ms: float) -> str:
    s = max(0, int(ms // 1000))
    return f"{s // 60}:{s % 60:02d}"


def fmt_added(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    return f"{d.day} {d:%b}"


STYLE = """
QToolTip{background:#2C2C2E;color:#ffffff;border:1px solid rgba(255,255,255,0.14);border-radius:6px;padding:4px 8px;}
QLabel{background:transparent;}
QPushButton#pill{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.09);border-radius:8px;padding:0 14px;color:#ffffff;font-size:13px;}
QPushButton#pill:hover{background:rgba(255,255,255,0.14);}
QPushButton#pill:checked{background:rgba(250,36,60,0.28);border-color:rgba(250,36,60,0.60);}
QPushButton#pill::menu-indicator{image:none;width:0;}
QFrame#segFrame{background:rgba(255,255,255,0.07);border:1px solid rgba(255,255,255,0.06);border-radius:10px;}
QPushButton#seg{background:transparent;border:none;border-radius:7px;padding:0 16px;color:#98989D;font-size:13px;font-weight:600;}
QPushButton#seg:checked{background:rgba(255,255,255,0.16);color:#ffffff;}
QPushButton#seg:hover:!checked{color:#ffffff;}
QLineEdit#search{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.07);border-radius:8px;padding:0 12px 0 34px;color:#ffffff;font-size:13px;selection-background-color:#FA243C;}
QLineEdit#search:focus{background:rgba(255,255,255,0.11);border-color:rgba(250,36,60,0.75);}
QPushButton#primary{background:#FA243C;color:#ffffff;border:none;border-radius:8px;padding:0 20px;font-size:13px;font-weight:600;}
QPushButton#primary:hover{background:#ff3b52;}
QPushButton#secondary{background:rgba(255,255,255,0.10);color:#ffffff;border:none;border-radius:8px;padding:0 18px;font-size:13px;font-weight:600;}
QPushButton#secondary:hover{background:rgba(255,255,255,0.16);}
QListView{background:transparent;border:none;outline:none;}
QMenu{background:#2A2A2D;border:1px solid rgba(255,255,255,0.14);border-radius:10px;padding:5px;color:#ffffff;}
QMenu::item{padding:6px 18px;border-radius:6px;}
QMenu::item:selected{background:rgba(250,36,60,0.88);color:#ffffff;}
"""


def style() -> str:
    return accentize(STYLE)
