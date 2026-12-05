# Publishing options (researched 2026-12-05)

Status: **`upload.py` is built and dry-run tested; it has NOT uploaded anything yet** (needs the OAuth setup below). Each video already ships with
`.mp4`, `.description.txt` (chapters, versions, teammates, music credits - paste verbatim) and
`.thumbnail.jpg` (1280x720, < 2 MB).

## YouTube Data API v3 (official, resumable upload)
Facts from Google's docs (quota page + revision history, Nov 2026 - verify before building):
* `videos.insert` now uses a **dedicated Video Uploads quota bucket: 1 unit per call, default
  100 uploads/day and 100/min per project**. (Older docs: 1,600 units/upload = ~6/day; that is
  outdated.) Other endpoints share 10,000 units/day (writes such as `videos.update`/playlist edits ~50 each).
* **2 Nov 2026: uploads from unverified API projects are no longer forced to private** (reverses the
  2020 rule). A forum post from Oct 2026 still reported private-locking, so **test with one upload**.
* Needs: Google Cloud project, YouTube Data API enabled, OAuth consent screen + client (Desktop app),
  scope `youtube.upload` (+ `youtube` for playlists/thumbnails). Consent screen in "Testing" mode makes
  refresh tokens expire after 7 days -> publish the app (unverified is fine for personal use) or re-auth.
* Things the API can set: title, description, tags, category (Gaming = 20), privacy
  (`private`/`unlisted`/`public`), `publishAt` (scheduled release; needs private), `selfDeclaredMadeForKids`,
  default language, playlist membership (`playlistItems.insert`), custom thumbnail (`thumbnails.set`,
  needs a phone-verified channel).
* Limits: 256 GB / 12 h per file, 15 min unless the channel is phone-verified. Resumable uploads survive
  network drops. Real bottleneck = home upload bandwidth (e.g. 100 GB at 50 Mbit/s ~ 4.5 h).
* Library size now: ~35-40 videos (one per weapon dir, split at 10 h / 200 GB), so quota is not an issue.

## Alternatives
| Option | Effort | Notes |
|---|---|---|
| Manual in YouTube Studio | none | Files are ready. Best for the first test uploads. |
| Small script on the API (python google-api-python-client or `youtubeuploader`) | ~1 evening | Reads our manifest + description + thumbnail, uploads private/unlisted, adds to a playlist per weapon, marks `uploaded` in `manifest.json`. Recommended. |
| Browser automation of YouTube Studio | high, brittle | UI changes break it; Zen has no remote-debugging, Chrome DevTools tool could drive Chrome. Gray area under YouTube ToS. Not recommended. |
| Third-party schedulers (TubeBuddy, etc.) | n/a | Do not upload large files for you / paid; no benefit here. |

## Things to decide before automating
1. Privacy: upload **private/unlisted first**, review (Content ID claims from NCS/Incompetech?), then publish.
2. Title/description templates (title e.g. `Hunt: Showdown | <WEAPON> highlights (2023-2024)`), tags, language.
3. Playlist per weapon + one master playlist; release cadence (all at once vs. scheduled 1-2 per week via `publishAt`).
4. Verification before the user deletes local clips: API `videos.list` -> `processingDetails.processingStatus == succeeded`,
   duration matches, then flip `uploaded: true`. The pipeline itself **never deletes sources**.
5. Copyright: a Content ID claim on a track may monetise/mute; the credit lines in the description are required by NCS/CC BY.

## Decisions (user, 2026-12-05) and the built uploader
* Private + scheduled publish (`publishAt`), releases spread over days, no "highlights" in titles, one existing
  playlist "Hunt Showdown". See `docs/decisions.md` -> Publishing.
* `upload.py auth | plan | upload [--only DIR] [--limit N] [--go] | verify`.

## One-time setup (user)
1. <https://console.cloud.google.com> -> new project (e.g. "hunt-compiler").
2. APIs & Services -> Library -> enable **YouTube Data API v3**.
3. OAuth consent screen: User type *External*, add yourself as a test user. In "Testing" mode refresh tokens
   expire after 7 days; click *Publish app* (stays unverified, fine for personal use) to avoid re-signing-in.
4. Credentials -> Create credentials -> **OAuth client ID** -> type **Desktop app** -> download the JSON to
   `~/.config/hunt-compiler/client_secret.json` (directory mode 700).
5. `cd ~/src/hunt-compiler && .venv/bin/python upload.py auth` -> browser sign-in. The token is stored mode 600.
   The scope is `youtube` (full channel management - needed for playlists/thumbnails). The token can also
   delete videos, so keep `~/.config/hunt-compiler/` private. Revoke any time at
   <https://myaccount.google.com/permissions>.
6. First real run: `upload.py upload --only cyclone --go` (one 0.7 GB video), check it in Studio (private,
   scheduled, thumbnail, playlist), then `upload.py verify`.
