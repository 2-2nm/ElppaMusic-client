"""Online-only track metadata helper for Now Playing."""


def quality(track) -> str:
    return "YouTube Music"


def load_lyrics(path: str, title: str = "", artist: str = "") -> list[tuple[int, str]]:
    return []
