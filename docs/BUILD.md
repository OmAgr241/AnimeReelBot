# Building the Windows executable

AnimeReelBot ships as a single-file, no-console Windows app built with
[PyInstaller](https://pyinstaller.org/).

## Prerequisites

- The project virtualenv with everything in `requirements.txt` **and**
  `requirements-dev.txt` installed (the latter pulls in `pyinstaller`).

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt
```

## Build

```powershell
.venv\Scripts\pyinstaller.exe AnimeReelBot.spec --noconfirm --clean
```

Output: **`dist\AnimeReelBot.exe`** (~35 MB, windowed / no-console).

## Verify the build (no side effects)

```powershell
$p = Start-Process -FilePath dist\AnimeReelBot.exe -ArgumentList "--selfcheck" -PassThru -Wait
$p.ExitCode                       # 0 = pass
Get-Content dist\data\selfcheck_report.txt
```

`--selfcheck` validates imports, bundled assets, FFmpeg discovery, password
decryption and that the dashboard serves — **without** starting the scheduler
(so no clipping or posting happens).

## What the build does

- `console=False` → no terminal window; the app runs from the system tray.
  Logs go to `data\logs\animereelbot.log` next to the exe.
- Paths are frozen-aware (`src/config.py`): writable data lives next to the exe
  (`data\`), bundled read-only assets come from PyInstaller's `_MEIPASS`.
- `templates/`, `static/` and `fonts/` are bundled via the spec's `datas`.
- `collect_all()` pulls in dynamic-import packages (uvicorn, apscheduler,
  instagrapi, pystray) that PyInstaller can't trace statically.

## FFmpeg / yt-dlp

These are **not** bundled — the Gyan full FFmpeg build is ~217 MB per binary.
At runtime the app finds them on `PATH`, or in a `bin\` folder next to the exe.
To bundle them anyway, drop `ffmpeg.exe` / `ffprobe.exe` / `yt-dlp.exe` into
`./bin` before building; the spec picks up anything in `bin/` automatically.

## Notes

- Single-file (onefile) extracts to a temp dir on launch and runs the app as a
  child process; this is why force-killing the launcher PID can orphan it. The
  tray **Quit** menu shuts everything down cleanly.
- `build/` and `dist/` are build artifacts and are git-ignored; the deliverable
  is `dist\AnimeReelBot.exe`.
