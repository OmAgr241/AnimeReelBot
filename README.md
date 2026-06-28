<div align="center">

<img src="docs/assets/banner.svg" alt="AnimeReelBot" width="100%" />

# AnimeReelBot

**Turn long-form videos into a self-running Instagram Reels channel — auto-clip, watermark, caption, schedule, cross-link, and cross-post.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6.svg?logo=windows&logoColor=white)](#-getting-started)
[![Built with FastAPI](https://img.shields.io/badge/built%20with-FastAPI-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![CI](https://github.com/OmAgr241/AnimeReelBot/actions/workflows/ci.yml/badge.svg)](https://github.com/OmAgr241/AnimeReelBot/actions/workflows/ci.yml)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

</div>

---

AnimeReelBot is a **local, self-hosted automation tool** that runs your entire
short-form content pipeline for you. Feed it long videos (a URL or a local
file); it slices them into vertical, Reel-sized clips with your watermark,
writes captions, and **posts them to Instagram on a human-like schedule** —
then drops a rotating engagement comment, pins it, and links each reel forward
to the next so viewers binge the whole series. Optionally it also mirrors the
**full episode** to a Telegram channel and Google Drive behind a monetized
short link.

Everything runs on your own PC from a clean web dashboard and a system-tray
icon. **No cloud, no third-party server — your credentials never leave your
machine.**

> 📺 Built originally to run an anime-clips page, but it's content-agnostic:
> point it at any long video you have the rights to repurpose.

## ✨ Features

- 🎬 **Automatic clipping** — slices long videos into Reel-length vertical
  segments with FFmpeg, randomized skip-intros, and a configurable duration
  range.
- 💧 **Watermarking** — burns your handle onto every clip (bundled Montserrat
  font, configurable position/opacity).
- ✍️ **Smart captions** — per-clip captions from reusable templates, with
  `PART N` numbering and your hashtag set.
- 🗓️ **Human-like scheduling** — per-account interval + jitter, episode
  cooldowns, and automatic **catch-up** for posts missed while the PC was
  asleep.
- 💬 **Rotating pinned comments** — a randomly chosen engagement comment posted
  after a short delay and pinned to the top of each reel.
- 🔗 **"Watch next" reel linking** — each part automatically gets a button
  pointing to the next part (and episodes chain into each other), turning your
  back catalogue into one continuous binge.
- 📨 **Telegram + Drive publishing** *(optional)* — pushes the full HD episode
  to a Telegram channel with Watch/Download buttons behind a monetized short
  link.
- 🔐 **Multi-account** — manage several Instagram accounts independently, each
  with its own watermark, schedule and content queue.
- 🖥️ **Local dashboard + system tray** — a password-protected FastAPI control
  panel on `localhost`, plus a tray launcher and run-at-login autostart.
- 🔒 **Secure by default** — passwords encrypted at rest, sessions cached
  locally, secrets never bundled or committed.
- 📦 **One-file Windows build** — ship it as a single no-console `.exe`.

## 🎬 How it works

```mermaid
flowchart LR
    A["📥 Source video<br/>(URL or local file)"] --> B["✂️ Clip + watermark<br/>(FFmpeg)"]
    B --> C["✍️ Caption + thumbnail"]
    C --> D["🗓️ Schedule clips"]
    D --> E["📤 Post to Instagram<br/>on schedule"]
    E --> F["💬 Comment + pin"]
    F --> G["🔗 Link previous reel<br/>→ 'Watch next'"]
    A -. optional .-> H["📨 Full episode →<br/>Telegram + Drive"]
```

The scheduler posts **one Part at a time** at your chosen cadence, enforces a
cooldown between episodes, and re-reads the database on every job so manual
tweaks in the dashboard are always respected. See
[**docs/ARCHITECTURE.md**](docs/ARCHITECTURE.md) for the full design.

## 🧰 Tech stack

| Layer | Tech |
| --- | --- |
| Dashboard / API | [FastAPI](https://fastapi.tiangolo.com/) · [Uvicorn](https://www.uvicorn.org/) · Jinja2 |
| Scheduler | [APScheduler](https://apscheduler.readthedocs.io/) |
| Database | SQLite via [SQLAlchemy 2](https://www.sqlalchemy.org/) |
| Instagram | [instagrapi](https://github.com/subzeroid/instagrapi) |
| Media | [FFmpeg](https://ffmpeg.org/) · [yt-dlp](https://github.com/yt-dlp/yt-dlp) · [Pillow](https://python-pillow.org/) |
| Desktop | [pystray](https://github.com/moses-palmer/pystray) · [PyInstaller](https://pyinstaller.org/) |
| Crypto | [cryptography](https://cryptography.io/) (Fernet) |

## 🚀 Getting started

### Prerequisites

- **Python 3.11+**
- **FFmpeg** and **FFprobe** on your `PATH` ([download](https://ffmpeg.org/download.html))
- An Instagram account you own *(use a throwaway account while testing)*

### Run from source

```bash
# Clone
git clone https://github.com/OmAgr241/AnimeReelBot.git
cd AnimeReelBot

# Virtualenv
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

# Install
pip install -r requirements.txt

# Launch (system tray on Windows; use --headless elsewhere)
python main.py
```

Open **http://127.0.0.1:8888** and log in with the default password **`admin`**
(change it on first launch). Add an account, queue a few episodes, set a
schedule — and you're done.

```bash
python main.py --headless     # no system tray (servers / macOS / Linux)
python main.py --selfcheck    # validate the install and exit (no posting)
```

### Run as a Windows app

Build a single-file, no-console executable that lives in your system tray:

```powershell
pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\pyinstaller.exe AnimeReelBot.spec --noconfirm --clean
```

Full instructions in [**docs/BUILD.md**](docs/BUILD.md).

## ⚙️ Configuration

### Per-account settings (in the dashboard)

Watermark text, hashtags, posting interval & jitter, episode cooldown, clip
min/max duration, intro-skip range, caption template, and the rotating
pinned-comment variants — all editable per account.

### Optional integrations

To enable Telegram / Drive / shortener publishing, copy the example config and
fill in your own values:

```bash
cp integrations.example.json data/integrations.json
```

```jsonc
{
  "enabled": true,
  "telegram": {
    "bot_token": "YOUR_TELEGRAM_BOT_TOKEN",
    "chat_id": "@your_channel"
  },
  "shortener": { "api_base": "https://your-shortener.example/api", "token": "…" },
  "drive": { "remote": "gdrive", "folder": "MyShow" }
}
```

> 🔐 `data/` is **git-ignored** — your tokens, sessions, encryption key and
> database never get committed or bundled into the exe. See [SECURITY.md](SECURITY.md).

## 📂 Project structure

```
AnimeReelBot/
├── main.py                 # entry point (dashboard + scheduler + tray)
├── src/
│   ├── app.py              # FastAPI routes (dashboard + JSON API)
│   ├── scheduler.py        # APScheduler jobs: when to process/post
│   ├── engine.py           # download → clip → post pipeline + reel linking
│   ├── downloader.py       # yt-dlp / local import
│   ├── clipper.py          # FFmpeg slicing, crop, watermark, thumbnails
│   ├── captioner.py        # caption templating
│   ├── poster.py           # instagrapi: upload, comment/pin, reel linking
│   ├── integrations.py     # Drive + shortener + Telegram (optional)
│   ├── account_manager.py  # password encryption / key migration
│   ├── models.py           # SQLAlchemy models + Pydantic schemas
│   ├── tray.py             # system-tray icon
│   └── config.py           # paths, defaults, binary discovery
├── templates/  static/  fonts/    # dashboard UI + watermark font
├── docs/                   # architecture, build & reel-linking docs
├── AnimeReelBot.spec       # PyInstaller build spec
└── integrations.example.json
```

## 🗺️ Roadmap

- [ ] Cross-platform tray (first-class macOS/Linux support)
- [ ] Pluggable poster backends (TikTok / YouTube Shorts)
- [ ] Built-in analytics (views/reach per part)
- [ ] Test suite + coverage
- [ ] Dark/light dashboard themes

Have an idea? [Open a feature request](../../issues/new?template=feature_request.yml).

## 🤝 Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) for the
dev setup and conventions, and our [Code of Conduct](CODE_OF_CONDUCT.md). Good
first steps: improve docs, add tests, or pick something off the roadmap.

## ⚠️ Disclaimer

This project is provided **for educational and personal-automation purposes
only**. Automating Instagram may conflict with
[Instagram's Terms of Use](https://help.instagram.com/581066165581870) and can
put an account at risk of action. **You are solely responsible** for how you use
it — only automate accounts you own and content you have the rights to, and use
sensible posting rates. The authors provide no warranty and accept no liability
(see [LICENSE](LICENSE)). AnimeReelBot is **not affiliated with, endorsed by, or
sponsored by** Instagram, Meta, Telegram, or any other platform.

## 📄 License

Released under the [MIT License](LICENSE).

## 🙏 Acknowledgements

- [instagrapi](https://github.com/subzeroid/instagrapi) — the private Instagram
  API client this builds on (incl. the reel-linking endpoint from
  [#2708](https://github.com/subzeroid/instagrapi/issues/2708)).
- [FFmpeg](https://ffmpeg.org/), [yt-dlp](https://github.com/yt-dlp/yt-dlp),
  [FastAPI](https://fastapi.tiangolo.com/) and [APScheduler](https://apscheduler.readthedocs.io/).
- [Montserrat](https://fonts.google.com/specimen/Montserrat) by Julieta Ulanovsky
  (SIL Open Font License), bundled for watermark rendering.

<div align="center">

If AnimeReelBot saved you time, consider leaving a ⭐ — it helps a lot!

</div>
