# Security Policy

## Reporting a vulnerability

If you discover a security vulnerability in AnimeReelBot, **please do not open a
public issue.** Instead, report it privately:

- Use GitHub's [**Report a vulnerability**](../../security/advisories/new) form
  (Security → Advisories), or
- Open a minimal issue asking for a private contact channel (no details), and a
  maintainer will follow up.

Please include:

- a description of the issue and its impact,
- steps to reproduce (a proof of concept if possible),
- the version / commit you tested.

You can expect an initial response within a few days. Thank you for helping keep
users safe.

## Scope & handling of secrets

AnimeReelBot is a **local, self-hosted** application. It stores sensitive data on
the user's own machine only:

- Instagram passwords are **encrypted at rest** with a per-install key
  (`data/secret.key`).
- Cached Instagram sessions live under `data/sessions/`.
- Third-party tokens (Telegram, link shortener, Google Drive) live in
  `data/integrations.json`.

The **entire `data/` directory is git-ignored** and is never bundled into the
built executable. If you fork or contribute, double-check that no file under
`data/` is ever staged. The dashboard binds to `127.0.0.1` (localhost) and is
password-protected.

> **Change the default dashboard password** (`admin`) immediately after first
> launch.
