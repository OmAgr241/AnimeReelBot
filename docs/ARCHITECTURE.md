# Architecture

AnimeReelBot is a single Python process that runs entirely on your own machine.
It bundles three things behind one system-tray launcher:

1. a **FastAPI web dashboard** (the control panel you open in a browser),
2. a **background scheduler** (APScheduler) that does the actual work, and
3. a **SQLite database** that is the single source of truth for state.

There is no cloud component and no external server — your credentials, sessions
and content never leave the machine.

```mermaid
flowchart TD
    subgraph Process["AnimeReelBot process (system tray)"]
        UI["FastAPI dashboard<br/>(127.0.0.1:8888)"]
        SCH["APScheduler<br/>background scheduler"]
        DB[("SQLite<br/>animereelbot.db")]
    end

    UI -- "create accounts / queue episodes" --> DB
    SCH -- "reads due work" --> DB
    SCH -- "writes status & results" --> DB
    UI -- "reads live status" --> DB

    SCH --> ENG["engine.py<br/>pipeline orchestrator"]
    ENG --> DL["downloader.py<br/>yt-dlp / local import"]
    ENG --> CLIP["clipper.py<br/>FFmpeg slicing + watermark"]
    ENG --> POST["poster.py<br/>instagrapi upload"]
    ENG --> INT["integrations.py<br/>Drive + shortener + Telegram"]

    POST --> IG(["Instagram"])
    INT --> TG(["Telegram channel"])
    INT --> GD(["Google Drive"])
```

## The posting pipeline

For each episode the engine runs a deterministic pipeline
([`src/engine.py`](../src/engine.py)):

```
download / import  →  (optional) publish full episode to Drive + Telegram
        →  clip into Reel-sized vertical segments + watermark
        →  generate captions + thumbnails  →  create Clip rows
        →  schedule each clip  →  post on schedule  →  comment + pin
        →  forward-link the previous reel ("watch next")  →  cleanup
```

The scheduler posts one **Part** at a time at a configurable interval with
jitter (to look human), enforces a per-account cooldown between episodes, and
**catches up** on any posts whose scheduled time has passed (e.g. the PC was
asleep). Every posting job re-reads the database fresh so manual edits in the
dashboard are always respected.

## Data model

Four core tables plus an activity log
([`src/models.py`](../src/models.py)):

| Table | Purpose |
| --- | --- |
| `accounts` | One Instagram account: credentials (encrypted), watermark, hashtags, interval/cooldown, caption + pinned-comment templates. |
| `episodes` | A queued source video (URL or local file) and its processing status. |
| `clips` | Each generated Reel segment: sequence (`PART N`), caption, schedule, and the `ig_media_id` returned on a successful post. |
| `scheduler_state` | Per-account cursor: current episode/clip, cooldown, next post time. |
| `activity_log` | Human-readable event feed shown in the dashboard. |

## Security model

- **Passwords** are encrypted at rest with a per-install key
  (`data/secret.key`, `cryptography.Fernet`) — see
  [`src/account_manager.py`](../src/account_manager.py).
- **Instagram sessions** are cached under `data/sessions/` and reused so the bot
  rarely needs to re-authenticate.
- **Third-party tokens** (Telegram, shortener, Drive) live only in
  `data/integrations.json`.
- The entire `data/` directory is git-ignored and never bundled into the exe.
- The dashboard binds to `127.0.0.1` only (localhost) and is password-gated.

## Module map

| Module | Responsibility |
| --- | --- |
| `main.py` | Entry point: logging, single-instance lock, starts scheduler + dashboard + tray. |
| `src/app.py` | FastAPI routes for the dashboard and JSON API. |
| `src/scheduler.py` | APScheduler jobs: when to process/post, cooldowns, catch-up. |
| `src/engine.py` | The download → clip → post pipeline + reel linking. |
| `src/downloader.py` | Fetches source videos via yt-dlp, or imports local files. |
| `src/clipper.py` | FFmpeg slicing, vertical crop, watermark, thumbnails. |
| `src/captioner.py` | Builds per-clip captions from templates. |
| `src/poster.py` | instagrapi wrapper: login, reel upload, comment/pin, reel linking. |
| `src/integrations.py` | Optional Drive upload + link shortening + Telegram publish. |
| `src/account_manager.py` | Password encryption/decryption and key migration. |
| `src/tray.py` | System-tray icon and menu. |
| `src/autostart.py` | Registers/unregisters run-at-login. |
