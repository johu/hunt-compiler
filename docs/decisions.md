# Decisions (user-approved) and rationale

Every behaviour below is a config key in `config.toml` unless marked *(code)*.

## Goal
Back up ~719 GB / 4,890 NVIDIA highlight clips (35 weapon directories) as polished
compilations the user uploads **manually** to YouTube. Sources are **never deleted or
modified**; progress is tracked in `~/videos/compilations/manifest.json`
(`"uploaded": false` -> user flips it).

## Per-directory output
* One or more videos per directory, chronological. A new part starts only when a limit is
  hit (`output.max_hours` 10 h / `output.max_gb` 200 GB; YouTube max is 12 h / 256 GB).
* Name: `<dir> - part NN (<first date> to <last date>).mp4` plus a
  `.description.txt` (chapters, version list, music credits) next to it.
* Clips of different resolution are fitted (letter/pillar-boxed) into 2560x1440@60
  instead of splitting the video.

## Overlapping clips *(code: `build_scenes`, `[overlap]`)*
NVIDIA saves N seconds around each kill, so consecutive kills overlap (verified: two clips
8 s apart shared 16.9 s of identical audio, correlation 0.97).
* Candidate pairs: filename timestamps within clip duration + `name_window_s`.
* Confirmation: normalised audio cross-correlation >= `min_correlation` (0.70) with
  >= `min_overlap_s` overlap. Genuine overlaps score 0.95-1.00, unrelated pairs ~0.
* A **scene** = chain of overlapping clips, cut so each moment appears once: the later
  clip is trimmed to start where the earlier one ends (sample-accurate audio, nearest
  video frame). A clip fully inside another is dropped. Verified: no audio click at join.
* Borderline pairs (ncc 0.3-0.7) are logged as `NEAR MISS` in `plan` for manual review.
* Non-overlapping clips stay separate scenes (a fade between them). `merge_gap_s` can also
  merge clips separated by a small gap; default 0 (off).

## Transitions *(code: `render_scene`, `render_card`, `card_spec`)*
Feedback round 1 (cyclone review): fades were too fast, the first two clips were the same
game and did not need a date card.
* **Same game** (next scene starts <= `same_game_gap_min` = 10 min after the previous
  one ended): plain dip-to-black, scene fades out 1.5 s, black hold 0.6 s (`gap_black_s`),
  next scene fades in 1.5 s. **No text.** Game audio fades with the picture.
* **New game** (longer gap, new day, or first scene of a part): fade out 1.0 s, black
  **date card** 3.0 s, fade in 1.5 s.
  Card = two lines, centred: big date (`14 NOVEMBER 2023`), small grey `UPDATE 1.14`
  (game name moved to the intro; see `docs/hunt-versions.md`). Font: Bebas Neue (OFL),
  tracked caps, rendered with Pillow.
* "Same game" is a time heuristic (Hunt matches last up to ~40 min, but clips 26 min apart
  were judged different games by the user). `plan` prints `NEW GAME` / `same game` per
  scene; tune `same_game_gap_min` if it guesses wrong.
* YouTube chapters: one per game (same-game scenes continue the previous chapter).

## Intro
Black, weapon name centred (directory name uppercased, overrides in
`data/weapon_names.json`), thin white line below, small grey `HUNT: SHOWDOWN` under it,
4.5 s, fade in 1.2 s / out 1.0 s. Multi-part videos add a small `PART 02` line.
(Feedback round 3: game name moved here from the date cards; everything got more time.)

## Outro
Up to three cards at the end of every part (config `[outro]`), in this order:
0. **Teammates card** (only if the roster has names for this video) - grey `PLAYED WITH`
   header, one name per line, same layout/timing rules as the songs card. Names come from the
   **manual roster** `data/teammates.json` (user's decision: no OCR). Names are listed
   **alphabetically** (case-insensitive, `teammates_sort = "alphabetical"`; set `"roster"` to keep
   the file order), so nobody is ranked above anyone else. Each entry
   `{"name": "TOB2TA", "from": "YYYY-MM-DD"?, "to": "YYYY-MM-DD"?}`: with dates the person is
   listed only in videos whose clip dates overlap that range, without dates in every video.
   Also printed as `Played with: ...` in the description. Why manual: the names visible in the
   clips are the Discord voice overlay (nicknames change, low contrast, not necessarily the Hunt
   squad), so automatic reading would be unreliable. `tesseract` is installed if that is ever wanted.
1. **Songs card** - small grey `MUSIC` header and one line `ARTIST · TITLE` per song that was
   actually audible in this part (a track starting <3 s before the end does not count).
   Length = 2.5 s + 0.9 s per song (max 10 s). Layout scales: 1-3 songs large, up to 8 one
   column, more in two columns, max 20 listed then `+ N MORE TRACKS · SEE DESCRIPTION`.
   Built at **mix** time (it depends on the music selection; the video gets longer by its
   length). Skipped with `--no-music`. Songs card: 3.5 s + 1.2 s per song (max 12 s).
2. **Thank-you card** - black, `THANKS FOR WATCHING` centred with the same thin line as
   the intro, 6.0 s (fade in 1.2 s / out 2.0 s).

Music keeps playing through both cards and fades out over the thank-you card.

## Thumbnail *(code: `pick_frame`, `make_thumbnail`, `[thumbnail]`)*
One 1280x720 JPG per part (`<video>.thumbnail.jpg`, ~220 KB, YouTube limit 2 MB), generated
by `mix`/`all` or alone with `huntcomp DIR thumb`.
* Background = best frame from the part's own clips: up to 40 scenes evenly spread, frames
  at 30/50/70 % of each, scored for sharpness + contrast with a penalty for dark/blown-out.
* Left/bottom dark gradient for legibility. Text, left-aligned at the bottom:
  small `HUNT: SHOWDOWN`, huge weapon name (auto-shrinks to fit), thin line, then
  `2023 · UPDATE 1.14` (years and version range of the part). Multi-part: white `PART 02` badge.
* Only automatic: no kill detection, so the frame is "sharp and well exposed", not
  necessarily "a kill". Delete/replace the jpg by hand if you prefer another frame.

## Publishing *(code: `upload.py`, `[publish]`; details in `docs/publishing.md`)*
User's decisions: upload **private with a scheduled public release date** (`publishAt`), releases
**spread over days** (the next Wednesday or Sunday after the latest slot, `weekdays` in `config.toml`), **title without the word "highlights"**:
`Hunt: Showdown | CYCLONE (2023)` (+ ` - Part NN` for multi-part), all videos into the **existing playlist
"Hunt Showdown"** (found by title, never created). Category Gaming, not made for kids.
Nothing uploads without `--go`; `plan` and a plain `upload` are read-only/dry runs. `uploaded: true` is set
only by `verify` (processed + duration matches). The pipeline/uploader never deletes local files.
`first_publish` / `weekdays` in `config.toml` set the slots (Wednesday and Sunday, 18:00 CET)
Existing uploads keep their slot.

## Cleanup (feedback round 6; details `docs/cleanup.md`)
After a video is live and approved: **delete everything** (sources + compilation mp4; work files at once) after a
**7-day hold** (was 30; user reduced it) in `~/videos/_pending_delete/`. Two steps (`stage` moves, `purge` deletes), live YouTube check
required, manifest-exact file lists, typed confirmation. YouTube is then the only copy (re-encoded) - accepted by the user.

## Curation, debug video, tags (feedback round 7; `docs/curation.md`)
Blocklist by stable scene id with numbers from the full plan (`exclude/include/tag/untag/marks`), a fast numbered
**debug video** of all scenes (card + corner badge + index tsv), and **theme tags** (wallbang, funny...) that
also protect clips from cleanup. Themed compilations are designed but not built.

## Music pool and teammates (feedback round 7)
* Music = **only the tracks the user downloaded** (`music/ncs/`, imported with `import_music.py`; the user adds more
  later). Incompetech and the chill set are parked in `music/_incompetech`, `music/_chill` (folders starting with `_`
  are ignored).
* Teammates are listed when **at least one scene of the video** falls inside their period (previously: any overlap with
  the video's whole date range, which wrongly listed people on long multi-year videos like martini). Roster now only
  lists <names> for 2023-10-14..2023-11-18 (cyclone); other periods are empty until the user provides them.
* Daytime brightness: the shadow lift now fades out with bright highlights (p95 luma 0.60 -> 0.85, sunny sky = no lift)
  and the target is 0.28. Martini daytime scene: +13 % -> +3 % brighter than the raw clip.

## Martini decisions (round 8)
Scene #014 excluded; scenes #004 and #005 trimmed by 8 s at the start (quiet lead-in; action at ~19-21 s of the 25 s clip).
Teammates for martini (roster entries restricted with `dirs: ["martini"]`): <names> (no periods given, so the whole video); the cyclone trio is pinned to `dirs: ["cyclone"]`.
`dirs` is a new optional roster field.

## Quality alternatives (round 9; `docs/quality-research.md`)
Researched common editing/upload practice; built `--profile alt` (more contrast on mids/highlights, clarity, gentler CAS,
denoise+deband+dither on lifted dark scenes) and `--profile alt4k` (same + 3840x2160 upscale). **Undecided**: the default is
unchanged until the user compares the variants (ideally as private uploads on YouTube). Teammate **<name>** added to martini.
Cards scale with the output width (text sizes in config are for 2560x1440).

## 4K is the default (round 10)
User compared standard / alt / alt4k on martini and chose **alt4k**. It is now the default: 3840x2160, VBR CQ 20, maxrate 90M,
new look (contrast x1.10 on mids/highlights, clarity 0.30, CAS 0.5, denoise+deband+dither on lifted scenes). Old look =
`--profile classic` (2560x1440), new look at 1440p = `--profile hd`. Output is ~1.8x the source bytes (martini 2.3 GB -> 3.8 GB,
cyclone 0.75 -> 1.23 GB); a part's size estimate uses that factor.
**Disk consequence:** sources + segments + final are all ~1-1.8x the source each. Process one directory at a time; the biggest
(winfield 145 GB -> ~260 GB output + ~260 GB segments + 145 GB sources) will NOT fit in ~660 GB free without measures
(build/clean per part, lower 4K bitrate, or HEVC) - decide before building winfield. Upload time at 4K ~34 GB per hour of video.
Two-column name/song cards: the block of columns is centred on the frame (column gap = max(3 x font size, 6 % width)).
Cyclone re-rendered in 4K (same single track "Energy"); the uploaded 1440p version is kept locally as `[1440p]`.
`upload.py upload --reupload --only DIR [--publish-at ...]` uploads a NEW copy of an uploaded video; the old video is never
deleted by the tool (the user removes/unschedules it in Studio, or explicitly asks for an API action).

## Cyclone re-upload (round 11)
Cyclone 4K was uploaded as a NEW video `<video-id>` (private, scheduled 2026-12-05 18:00 CET, in the "Hunt Showdown"
playlist); the manifest keeps the replaced id in `previous_youtube_ids` (`<video-id>`, private, same schedule). The old video
is NOT deleted/unscheduled by the tools: user decision pending (delete in Studio, or ask the agent to unschedule it).

## Martini final state (round 12)
Martini rebuilt with the default settings (4K, new look, outro with the centred two-column teammates card, 9 teammates incl.
<name>, NCS music, scene 14 excluded, scenes 4/5 trimmed). Bug fixed on the way: the songs/teammates card PNG cache key
did not include the layout code, so an old layout would have been reused; keys now include `LAYOUT_REV` (bump it when the
card layout changes). Removed (user said unneeded / superseded): cyclone `[1440p]` files, martini `[alt]` and `[alt4k]` A/B
files, martini `_debug`, the 1440p and debug work caches (28 GB). The first cyclone upload `<video-id>` was deleted by the
user in Studio; the 4K re-upload `<video-id>` is verified.

## Description size (YouTube limit 5000 bytes)
Chapters + credits can exceed it on big directories. Therefore: (1) at most `music_max_unique` = 12
different songs per video (a seeded subset that is cycled), which bounds the credit block; (2) chapters
are per game, and if the text does not fit in `description_max_bytes` (4900) they coarsen to per day, then
per month (tested with 400 games: per-month, 2.5 KB). The word "highlights" was also removed from the
description heading.

## Credits in the description
`<video>.description.txt` lists chapters, game versions and a `Music:` block with the credit
of every audible song, **verbatim from `music/credits.json`** (NCS: the 3-line block shipped
with the download incl. its tracking suffix; Incompetech: one line per track plus the
CC BY footer once). The credit must be pasted into the YouTube description.

## YouTube chapters
YouTube ignores chapters unless the first one is at 0:00 and every chapter lasts >= 10 s.
So there is no "Intro" chapter (3 s) and no "Outro" chapter (4 s): the first game's chapter
starts at 0:00 and the last one runs to the end.

## Colour grade *(code: `scene_stats`, `grade_params`, `[grade]`)*
Hunt looks washed out and night/fog scenes are hard to see (feedback round 5). Grade is applied
per scene in the scene encode, and to the thumbnail frame, as one range-aware `lutyuv` filter on
the YUV frames (no colour-space conversion). Not `eq`: its gamma treats studio-range black
(Y=16) as 16/255 and lifts blacks into a milky haze (first attempt, rejected).
* **Saturation x1.50** on every scene (A/B-tested 1.30 / 1.40 / 1.50 on cyclone; user chose 1.50; autumn
  foliage gets rich, skin/wood start to drift orange beyond this).
* **Sharpening: CAS 0.7** (`ffmpeg cas`, contrast-adaptive: sharpens edges, leaves flat areas alone) after the grade.
  Reduced up to 50 % on scenes that got the shadow lift (it amplifies noise). Measured +48 % edge energy on a
  daytime frame; checked at 1:1 for halos (none). YouTube re-compresses, so a little pre-sharpening helps.
  Chosen over `unsharp` for fewer halos/less noise boost. (flat boost; the footage is desaturated overall).
* **Dark scenes lifted** (night, interiors): luma is measured on 4 frames per clip segment;
  if mean luma < 0.30 a gamma lift pulls it towards 0.30, capped at gamma 1.9. Bright scenes
  get none. Highlights are untouched. A black-point offset (0.07 x (gamma-1)) keeps the deepest
  shadows deep after the lift.
* **Flat scenes get contrast** (fog/haze): if luma std < 0.11 **and** mean luma >= 0.25, contrast
  up to x1.35, **pivoting around the scene's own brightness** (not mid-grey; found on martini scene 14:
  a mid-grey pivot darkened a dusk scene 0.27 -> 0.21; with the scene-mean pivot it stays 0.28 and contrast is +23 %).
  The brightness condition matters: a dark scene also has low std, and contrast
  pivoting at mid-grey crushed it (first attempt: brightness went *down*).
* Calibrated on 70 random clips: median mean luma 0.27, 5 % below 0.09 (night), median std 0.14,
  flattest 0.045. `plan` prints `grade gX cY` per scene so the effect is visible before encoding.
* Result on cyclone (night interior): mean luma 0.083 -> 0.220, deepest 2 % of pixels 0.023 -> 0.106;
  bright daytime scene unchanged in brightness, more saturated; autumn scene +15 % brightness.
* Changing the grade maths? Bump `GRADE_REV` in `huntcomp.py`, otherwise cached segments are reused.
* Limits: 8-bit lifting amplifies noise/banding a little in very dark scenes; the lift is capped
  for that reason. Tune `gamma_max`, `target_luma`, `saturation` in `config.toml`.

## Audio
* Game sound `-9 dB` (`audio.game_gain_db`).
* Music `-16 dB` relative to the **original** game loudness (`audio.music_offset_db`):
  the pipeline measures the clips' average loudness (EBU R128, ~ -16.6 LUFS on cyclone)
  and normalises each music track to that minus 16 dB. That puts music ~7 dB under the
  turned-down game. **Light ducking** (sidechain compressor, ratio 2.5) dips music when
  the game gets loud. If music is too quiet/loud, change `music_offset_db`;
  if ducking is too strong/weak change `duck_threshold` / `duck_ratio`.
* Credits in the description are grouped by source (each licence footer follows its own tracks).
* Whole mix is then loudness-normalised to **-16 LUFS** (`final_lufs`) with a linear gain
  (balance untouched), then a limiter (`limiter = 0.72`, ~-2.9 dBFS sample peak; AAC adds ~1.5 dB) so AAC encoding stays below 0 dBFS (without it
  the hype music measured +1.1 dBFS true peak). Without this the video was -26 LUFS, ~10 dB
  quieter than the raw clips, and YouTube does not boost quiet uploads.
* **Music mood: hype**, not chill (feedback round 1: first set was too chill). Active set is
  electronic/rock/action tracks, 118-170 BPM, in `music/incompetech/`; the chill tracks are parked
  in `music/_chill/` (any folder starting with `_` is ignored). Level offsets unchanged;
  re-tune `music_offset_db` after listening.
* Music: royalty-free only, supplied by the user (see `docs/music-sources.md`).
  Deterministic shuffle per compilation, each track faded in/out, bed fades out at the end.
* Audio delivered as AAC 320k.

## Video encoding
* Re-encode is required for fades/cards. H.264 NVENC (RTX 3080), preset p5, VBR CQ 20,
  maxrate 50M (source is ~50 Mbps, so output is similar size per minute). 2560x1440@60.
* **Colour tag: BT.709.** NVIDIA tags the clips `smpte170m` (BT.601) although the content
  is HD/BT.709; keeping that tag makes YouTube/players shift colours.
* Scenes/cards are encoded as separate MKV segments, concatenated losslessly, and the audio
  is mixed in a separate pass; so changing music/levels never re-encodes video.

## Not decided yet / future
* Optional smaller output (HEVC/lower CQ) to cut upload time.
* Per-scene kill/fight markers or on-screen kill counters.
* Title/thumbnail generation, upload automation (API quota ~6 uploads/day by default,
  see chat history; user uploads manually for now).
