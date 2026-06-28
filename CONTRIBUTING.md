# Contributing to AnimeReelBot

Thanks for taking the time to contribute! 🎉 This document explains how to get a
development environment running and the conventions the project follows.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By
participating you are expected to uphold it.

## Ways to contribute

- 🐛 **Report a bug** — open a [bug report](../../issues/new?template=bug_report.yml).
- 💡 **Request a feature** — open a [feature request](../../issues/new?template=feature_request.yml).
- 📖 **Improve the docs** — typos, clarifications and examples are all welcome.
- 🔧 **Send a pull request** — see below.

> ⚠️ **Please do not** open issues asking for help to evade Instagram rate
> limits, bypass bans, or scrape/automate accounts you don't own. See the
> [disclaimer](README.md#-disclaimer).

## Development setup

Requires **Python 3.11+**, **FFmpeg** and **FFprobe** on your `PATH`.

```bash
# 1. Clone and enter
git clone https://github.com/OmAgr241/AnimeReelBot.git
cd AnimeReelBot

# 2. Create a virtualenv
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

# 3. Install runtime + dev dependencies
pip install -r requirements.txt -r requirements-dev.txt

# 4. Run it (dashboard at http://127.0.0.1:8888, default password: admin)
python main.py --headless
```

> The app is built and tested on **Windows** (system tray, autostart, the
> packaged exe). The core pipeline runs anywhere Python + FFmpeg do; use
> `--headless` to skip the tray on macOS/Linux.

## Before you open a PR

1. **Keep changes focused.** One logical change per PR.
2. **Match the surrounding style.** The codebase favours clear names, module
   docstrings and explanatory comments over cleverness.
3. **Byte-compile cleanly:**
   ```bash
   python -m compileall src main.py
   ```
4. **Lint (optional but appreciated):**
   ```bash
   ruff check src main.py
   ```
5. **Never commit secrets.** Anything under `data/` (sessions, `secret.key`,
   `integrations.json`, the database) is git-ignored — keep it that way. Use
   `integrations.example.json` as the template for config docs.
6. **Test posting against a throwaway account**, never a production one — the
   posting path is irreversible.

## Commit messages

Short, imperative subject lines ("Add catch-up for missed posts"). Reference an
issue with `Fixes #123` where relevant.

## Project layout

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for a map of the modules and the
posting pipeline.
