"""App-wide names and locations for the Apple Music-inspired online YouTube Music player."""
import os
from pathlib import Path

APP_NAME = "Elppa Music"
APP_USER_MODEL_ID = "ElppaMusic.Player"
SETTINGS_ORG = "ElppaMusic"
SETTINGS_APP = "ElppaMusic"


def data_dir() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home())) / SETTINGS_APP
    base.mkdir(parents=True, exist_ok=True)
    return base


def new_settings():
    from PySide6.QtCore import QSettings
    return QSettings(SETTINGS_ORG, SETTINGS_APP)
