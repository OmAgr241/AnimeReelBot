# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Reel-to-reel "watch next" linking.** After each part posts, the previous
  reel is automatically given a button that points forward to it, chaining a
  whole series together (`Watch Part N ▶️`, or `Next Episode ▶️` across episode
  boundaries). Endpoint documented in [docs/REEL_LINKING.md](docs/REEL_LINKING.md).
- **Rotating, engagement-style pinned comments.** Each reel gets a randomly
  chosen comment (one variant per line) posted after a short randomized delay
  and pinned to the top.

## [1.3.0]

### Added
- Optional **full-episode publishing** to Google Drive + a Telegram channel with
  Watch/Download buttons and a monetized short link.
- **System-tray launcher** and run-at-login autostart for the packaged Windows
  app.
- `--selfcheck` mode that validates a build (imports, assets, FFmpeg, dashboard)
  without starting the scheduler.

### Changed
- Passwords are now encrypted at rest with a persistent per-install key.

## [1.0.0]

### Added
- Initial release: multi-account Instagram Reels automation with a local FastAPI
  dashboard.
- Download/import → FFmpeg clip + watermark → caption → scheduled posting
  pipeline backed by SQLite.
- Per-account interval, jitter, cooldown and catch-up scheduling.

[Unreleased]: https://github.com/OmAgr241/AnimeReelBot/commits/main
