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

## Transitions *(code: `render_scene`, `render_card`)*
* Each scene fades to black (0.5 s), then a black **date card** (1.6 s), then the next scene
  fades in (0.5 s). Game audio fades with the picture.
* Card = two lines, centred: big date (`14 NOVEMBER 2023`), small grey
  `HUNT: SHOWDOWN · UPDATE 1.14` (see `docs/hunt-versions.md`). Font: Bebas Neue (OFL),
  tracked caps, rendered with Pillow.
* The card is shown before **every** scene, including the first.

## Intro
Black, weapon name centred (directory name uppercased, overrides in
`data/weapon_names.json`), thin white line below, 3.0 s, fade in 0.8 s / out 0.6 s.
Multi-part videos add a small `PART 02` line.

## Audio
* Game sound `-9 dB` (`audio.game_gain_db`).
* Music `-16 dB` relative to the **original** game loudness (`audio.music_offset_db`):
  the pipeline measures the clips' average loudness (EBU R128, ~ -16.6 LUFS on cyclone)
  and normalises each music track to that minus 16 dB. That puts music ~7 dB under the
  turned-down game. **Light ducking** (sidechain compressor, ratio 2.5) dips music when
  the game gets loud. If music is too quiet/loud, change `music_offset_db`;
  if ducking is too strong/weak change `duck_threshold` / `duck_ratio`.
* Whole mix is then loudness-normalised to **-16 LUFS** (`final_lufs`) with a linear gain
  (balance untouched, peaks <= -1.5 dBTP). Without this the video was -26 LUFS, ~10 dB
  quieter than the raw clips, and YouTube does not boost quiet uploads.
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
