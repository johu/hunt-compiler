# Curation: blocklist, numbered debug video, theme tags

Feedback round 7. Purpose: (1) exclude scenes/clips you do not want in a compilation, (2) review with numbered
scenes so you can tell me which, (3) mark scenes for other themed compilations (wallbangs, funny teammate calls...).

## Scene numbers and ids
* `huntcomp DIR plan` lists the **full plan** (every clip of the directory, nothing excluded) with a stable
  number `#001..` per scene. Excluding scenes does **not** renumber the others.
* A scene's stable **id** = the id of its first clip, e.g. `2022.11.11 - 21.12.12.08` (from the DVR filename).
  Curation is stored by id (`data/curation/<dir>.json`), so it survives renumbering when clips are added
  (numbers can shift then; ids do not). Scene = a clip, or a chain of overlapping clips merged into one.

## Debug (review) video
`huntcomp DIR debug` -> `~/videos/compilations/<dir>/_debug/<dir> - debug.mp4` + `<dir> - scenes.tsv`.
* Contains **every** scene of the full plan (excluded ones too, marked red `EXCLUDED`; tagged ones green).
* Before each scene: a card `SCENE 014`, date/time, game version, status. During the scene: a `#014` badge top-right.
* 720p30, fast encode (martini: 15 scenes / 6:48 built in 56 s), original game audio, no music/outro. Grade applied.
* `scenes.tsv` = number, id, time in the debug video, date/time, duration, version, grade, status, clip files.
  Tell the agent scene numbers; it translates them via the plan.

## Commands (numbers = full-plan numbers)
```
huntcomp DIR exclude 7 12 [--note "bad audio"]     # blocklist (removed from the real compilation)
huntcomp DIR include 7                              # undo
huntcomp DIR tag wallbang 3 9 [--note "..."]        # collect for a theme (any tag name)
huntcomp DIR untag wallbang 3
huntcomp DIR trim 4 5 --start 8 [--end 2] [--note "..."]   # cut seconds from the start/end of a scene
huntcomp DIR untrim 4
huntcomp DIR marks                                  # list exclusions, trims and tags
```
Excluded scenes are dropped before building; the "same game / new game" decision (plain fade vs. date card)
is recomputed among the remaining scenes. Re-run `segments`/`mix`/`all` afterwards (cached segments are reused).
Trims are stored per scene id (`trim: {start, end, note}`), applied across merged clips, shown in `plan` and in the
debug video (`TRIM -8s START`); a trim that would leave < 3 s is refused. Scene-level only: to drop one clip of an overlapping chain, exclude the scene.

## Cleanup interaction (`cleanup.py`)
* Clips of **tagged** scenes are **protected**: never moved or deleted, until the tag is removed (`untag`),
  e.g. after the themed compilation was built and published. The directory then stays partially filled.
* Excluded clips are recorded in `manifest.json` (`excluded`) and are staged/purged with the rest.
* The manifest stores `scene_clips` (scene id -> clip paths) for the full plan; cleanup refuses if a tagged
  scene is missing from it (rebuild once or untag).

## Themed compilations (NOT built yet - design)
Collect all scenes with tag X across all directories, chronological, one video with the same look
(intro = theme name, date card + weapon name per scene, outro with music/teammates). Needs: multi-directory
scene loading, weapon name on the card, a manifest entry per theme. Build after tagging has started.

## Trimming guidance (from martini)
NVIDIA clips are ~25 s with the action (gunshots) at about **19-21 s**: ~18 s of quiet lead-up precede it. Per-second
audio levels (peak dB) show this clearly; scenes 4 and 5 were trimmed by 8 s (action then at ~11-13 s of the scene).
To suggest a trim for other scenes, look for the first second whose peak exceeds about -12 dB.
