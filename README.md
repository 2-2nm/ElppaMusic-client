# ElppaMusic-client

**An Apple Music-inspired desktop client powered by YouTube Music.**

Built with Python and PySide6.

![PYTHON](https://img.shields.io/badge/PYTHON-3.10%2B-3776ab?style=for-the-badge&logo=python&logoColor=white&labelColor=555555)
![UI](https://img.shields.io/badge/UI-PYSIDE6-41cd52?style=for-the-badge&labelColor=555555)
![BACKEND](https://img.shields.io/badge/BACKEND-YOUTUBE%20MUSIC-ff0000?style=for-the-badge&labelColor=555555)
![LICENSE](https://img.shields.io/badge/LICENSE-ALL%20RIGHTS%20RESERVED-red?style=for-the-badge&labelColor=555555)

---

## Disclaimer

- **Source code only.** No pre-built executable (`.exe`) is provided. Please don't use this project if you are not comfortable setting up and running a Python project from source.
- **Educational purposes only.** This project is created strictly for educational and personal learning purposes.
- **Not affiliated.** This project is not affiliated with, endorsed by, or connected to Apple Inc., YouTube, or Google LLC. The interface is merely inspired by Apple Music's design; all trademarks belong to their respective owners.

## About

ElppaMusic-client pairs a polished, Apple Music-style interface with YouTube Music as its backend. The look and feel is modeled after Apple Music, while search, metadata, and streaming are handled through `ytmusicapi` and `yt-dlp`.

## Features

- Apple Music-inspired desktop UI built with PySide6
- YouTube Music as the backend for search, browsing, and streaming
- Metadata handling via `ytmusicapi` and `mutagen`

## Requirements

- **Python 3.10+**
- Dependencies listed in `requirements.txt`:

| Package      | Version      |
| ------------ | ------------ |
| `PySide6`    | `>= 6.6`     |
| `ytmusicapi` | `>= 1.7`     |
| `yt-dlp`     | `>= 2024.10` |
| `mutagen`    | `>= 1.47`    |

## Getting Started

```bash
git clone https://github.com/2-2nm/ElppaMusic-client.git
cd ElppaMusic-client
pip install -r requirements.txt
python run.py
```

> **Tip:** Use a virtual environment to keep dependencies isolated:
>
> ```bash
> python -m venv .venv
> # Windows
> .venv\Scripts\activate
> # macOS / Linux
> source .venv/bin/activate
> ```

## License

All Rights Reserved. See [LICENSE](LICENSE) for details.