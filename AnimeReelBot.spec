# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller build spec for AnimeReelBot (Windows, single-file, no console).

Build:   .venv\\Scripts\\pyinstaller.exe AnimeReelBot.spec --noconfirm --clean
Output:  dist\\AnimeReelBot.exe   (double-click -> system tray, no terminal)

Notes
-----
* console=False -> windowed app, no terminal window. Logs go to
  data/logs/animereelbot.log next to the exe.
* FFmpeg/FFprobe/yt-dlp are NOT bundled (the full FFmpeg build is ~217 MB
  each). At runtime config._find_binary() finds them on PATH, or in a `bin/`
  folder dropped next to the exe. To bundle them anyway, drop the .exe files
  into ./bin before building — they'll be picked up automatically below.
"""
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

# --- App assets (read-only, extracted to _MEIPASS at runtime) ---------------
datas = [
    ("templates", "templates"),
    ("static", "static"),
    ("fonts", "fonts"),
]
binaries = []
hiddenimports = []

# --- Packages with dynamic imports PyInstaller can't follow statically ------
for pkg in ("uvicorn", "apscheduler", "instagrapi", "pystray"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("apscheduler")

# --- Optionally bundle external binaries dropped into ./bin -----------------
if os.path.isdir("bin"):
    for fn in os.listdir("bin"):
        binaries.append((os.path.join("bin", fn), "bin"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="AnimeReelBot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon="static/img/icon.ico",
)
