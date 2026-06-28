# Reel Linking — Instagram's "Link a Reel" feature

> **STATUS: SHIPPED.** The endpoint was obtained from the upstream instagrapi
> discussion ([subzeroid/instagrapi#2708](https://github.com/subzeroid/instagrapi/issues/2708))
> and is implemented in [`src/poster.py`](../src/poster.py) (`link_reel`) and
> wired into the posting flow in [`src/engine.py`](../src/engine.py)
> (`_link_previous_reel`). This document is kept as a record of how the request
> was reverse-engineered, in case Instagram changes it and it needs to be
> re-captured.

Instagram's **"Link a Reel"** feature (launched Aug 2025) lets a reel link to one
other reel so viewers get a "next" button. It is **not** exposed by `instagrapi`
and is undocumented publicly, so to automate it we had to capture the exact
request the Instagram Android app sends and replay it from Python.

## The endpoint

```
POST media/{origin_media_id}/edit_media/
```

with a signed body containing:

```json
{ "linked_media_info": "{\"media_id\": \"<target_media_id>\", \"link_name\": \"<button text>\"}" }
```

- `origin_media_id` — the reel that **gets** the button.
- `target_media_id` — the reel the button **sends the viewer to**.
- `link_name` — the button caption. **Hard limit: 15 characters**, and the ▶️
  emoji counts as 2. (The app rejects longer text with
  *"Link name length is invalid"*.)

In this project the link is applied **forward and retroactively**: right after
Part N publishes, the previously-posted reel (Part N-1, or the last part of the
previous episode) is edited to point at the new one — building one continuous
"watch next" chain across the whole back catalogue.

---

## How the request was captured

> Do all of this on a **throwaway account**, never your production account,
> until it's proven stable.

The four things needed from the request fired by **⋯ → Link a Reel → (pick a
reel) → confirm**:

1. The **HTTP method + path**.
2. The **`X-FB-Friendly-Name`** header (most diagnostic — it names the endpoint).
3. The **request body** — the form params / JSON with the media ids and the
   link-target param name. If it's `signed_body=...{json}`, the JSON inside is
   what matters.
4. The **`X-IG-App-ID`** and **`User-Agent`** headers (for reference).

**Always redact:** `Authorization`, `Cookie`, `sessionid`, `csrftoken`,
`ig-u-*`, `X-MID` — instagrapi uses its own logged-in session, so these are
never needed and must not be shared.

### Setup (Android emulator + HTTP Toolkit)

1. Install [HTTP Toolkit](https://httptoolkit.com/) (handles cert install +
   Frida certificate-unpinning automatically) and
   [Android Studio](https://developer.android.com/studio) (for the emulator +
   `adb`).
2. Create a **rootable** emulator: in Device Manager → Create device, pick a
   **"Google APIs"** system image (**not** "Google Play" — only Google APIs
   images allow `adb root`, which the cert/Frida injection needs). Verify with
   `adb root` → it should say *"restarting adbd as root"*.
3. In HTTP Toolkit → **Intercept** → **Android device connected via ADB**. It
   auto-pushes the CA cert and applies the Frida unpinning scripts.
4. Install an Instagram APK from [APKMirror](https://www.apkmirror.com/) built
   **Aug 2025 or later** (so it has "Link a Reel"). Newer builds fight proxies
   harder — if interception is blocked, try a slightly older build.
5. Log into the throwaway account, make sure it has **2 reels**, then perform
   **⋯ → Link a Reel → select the other reel → confirm** and watch the request
   list filtered by `i.instagram.com`. The call fires the moment you confirm.
6. Export the path, the `X-FB-Friendly-Name` header and the request body
   (redacted as above). "Copy as cURL" works too — just delete the
   `Authorization`/`Cookie` lines first.

### Troubleshooting

- **App won't load / requests aborted:** newer builds detect interception. Try
  an older APK that still has the feature; restart the app after HTTP Toolkit
  shows "connected"; or clear app storage and retry.
- **`adb root` refused:** you're on a "Google Play" image — recreate the AVD
  with a "Google APIs" image.
- **No request appears on confirm:** make sure unpinning is active. If you see
  *other* IG traffic but not this one, the link call may go to a
  `graphql`/`bloks` path.

> ⚠️ Newer Instagram builds (v401+) are heavily hardened: MITM is actively
> blocked (cert pinning + proxy detection) and the API traffic doesn't go
> through the system `libssl.so` (Meta bundles its own stripped-symbol TLS), so
> naive Frida hooks capture nothing. If you ever need to re-capture, an older IG
> build or a pattern-scanned TLS capture tool (e.g. friTap) is the realistic
> path.
