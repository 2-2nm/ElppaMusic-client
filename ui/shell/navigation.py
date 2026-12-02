from enum import IntEnum


class Page(IntEnum):
    LISTEN_NOW = 0  # Home
    NEW = 1         # New (Top Charts & Moods/Genres)
    RADIO = 2       # Radio (Stations & Mixes)
    SEARCH = 3      # Search & Browse
    RECENT = 4      # Library: Recently Played
    FAVORITES = 5   # Library: Favourites
    PLAYLISTS = 6   # Library: Playlists
    PLAYER = 7      # Now Playing
    SETTINGS = 8    # Settings
