# Publishing options (researched 2026-12-05)

Status: **no automation built yet; the user uploads manually for now.** Each video already ships with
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
