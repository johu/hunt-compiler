# Hunt clip compiler - agent setup

You are helping the user turn NVIDIA Highlights clips of *Hunt: Showdown* into polished
YouTube compilations, one set per weapon directory, so the user can upload them and later
free disk space. **The user uploads manually. You never upload and never delete sources.**

## Layout

```
~/videos/hunt_clips/<weapon>/*.mp4   SOURCES (read-only to you). 35 dirs, 4,890 clips, 719 GB
~/videos/compilations/<weapon>/      OUTPUT: part videos + .description.txt; manifest.json
~/src/hunt-compiler/                 this project (ordinary git repo, NOT dotfiles/cfg)
  huntcomp.py      the pipeline (plan | segments | mix | all)
  config.toml      every tunable decision (levels, fades, text, encode)
  data/            hunt_versions.json (date -> game version), weapon_names.json (intro overrides),
                   teammates.json (manual roster for the outro 'PLAYED WITH' card; user maintains)
  docs/            decisions.md (what/why), hunt-versions.md, music-sources.md
  music/           user-supplied royalty-free tracks + credits.json
  fonts/           Bebas Neue (OFL)
  work/            intermediates (segments, caches); safe to delete; large
  .venv/           numpy, scipy, pillow  (run everything with .venv/bin/python)
```

`~/.local/bin/huntcomp DIR STAGE` is a shim for the same script.

## Read first
`docs/decisions.md` records every user-approved decision. Do not re-litigate them; change
behaviour through `config.toml` and update `docs/decisions.md` when the user changes a decision.

## Standard workflow for one directory

1. `huntcomp DIR plan` - prints scenes, overlaps (`overlaps ... ncc 0.97`), dropped clips,
   `NEAR MISS` pairs and game versions. Show the user a summary; flag near misses.
2. Check disk: `df -h /home` and `du -sh work`. Compilations duplicate source size
   (~1:1) plus ~1:1 for `work/` intermediates. Never queue several large dirs at once
   without checking free space (about 690 GB free at setup; winfield alone is 145 GB).
3. `huntcomp DIR segments` (long-running -> run in background, e.g. `nohup ... &`, poll
   the log; NVENC-bound ~1.7x realtime, ~15 s per 25 s scene on the RTX 3080).
4. `huntcomp DIR mix` (needs music in `music/`; use `--no-music` only for previews).
5. `mix` also writes `<video>.thumbnail.jpg` (re-run only that with `huntcomp DIR thumb`).
   Verify (see below), then tell the user the output path. Update nothing in `manifest.json`
   except what the pipeline writes; the user flips `uploaded` themselves.
6. Cleanup follows `docs/cleanup.md`: `cleanup.py plan` -> (user approves the live video) ->
   `stage --confirm DIR --go` -> 7-day hold -> `purge --go`. **Never run `stage`/`purge --go` without the
   user's explicit go-ahead for that directory.** User decided: delete everything after the hold.
   `huntcomp DIR clean-work` removes stale tuning intermediates (dry run by default).

Default output is 4K (3840x2160). Other looks: `--profile hd` (new look, 1440p) / `--profile classic` (old look, 1440p); see
`docs/quality-research.md` (suffix `[name]`, not in manifest). 4K files are ~1.8x the source size: check disk BEFORE building a big
directory (winfield will not fit without measures, see docs/decisions.md).
Uploads take 15+ min per 4 GB: start `upload.py upload ... --go` with `nohup` and a log, poll the log, and never
re-run it before checking the channel for a half-finished upload (the manifest only records the id at the end).
Re-upload of a changed video: `upload.py upload --reupload --only DIR --publish-at ...` (old video is never deleted automatically).
A/B variants (e.g. grade strength): `huntcomp DIR all --saturation 1.4 --suffix " [sat 1.40]"` writes
separate files next to the normal output and does not touch `manifest.json`.

Quick test of a big directory: `huntcomp DIR all --limit 5 --out /tmp/hc_test`.

## Curation workflow (see `docs/curation.md`)
For each directory: `plan` -> `debug` (numbered review video) -> user names scenes -> `exclude`/`tag` -> build.
Use the numbers from `plan`/the debug video (stable full-plan numbers). Tagged clips are protected from cleanup.

## Verification checklist (do before reporting a result)

* Duration of mp4 == intro + sum(cards + scenes) (the `mix` stage prints it).
* Streams: h264 2560x1440 60fps bt709 + aac. `ffprobe` it.
* Loudness ~ -16 LUFS (`ffmpeg -i f -af ebur128=peak=true -f null -`), peak <= -1 dBFS.
* Extract frames (intro, a date card, a fade-in, an overlap join) into a contact sheet and
  look at them (`read` the png). Text must be centred and readable.
* For overlap joins check the audio for clicks if anything looks off (see past check:
  max sample jump near the join vs. normal signal).

## Rules / gotchas

* **Never** modify, move or delete anything under `~/videos/hunt_clips`.
* Exception, keep sets: `p100 day` holds the clips of the day Prestige 100 was reached (2021-08-15) for a dedicated
  video. `progress` holds the clips for the final progress video (see below). Both are copied into, never moved.
  When a weapon video is built, before its directory can be cleaned up, copy (`cp -n`, same file name, existing
  files skipped) into `progress` every clip dated up to 2021-08-22: everything before the P100 day plus the 7 days
  after it (the P100 day itself also goes into `p100 day`). Selection is by date only, the user is not asked per
  scene. Tell the user what was copied. Cleanup of a weapon directory must not start before this is done.
* `stretched` holds clips recorded in 4:3, either native (1920x1440) or stretched into a 2560x1440 file. When a
  directory is reviewed, move native 4:3 clips there (`ffprobe` shows 1920x1440), never overwrite (`mv -n`) and
  log the origin in `~/videos/compilations/stretched_moves.tsv`. Stretched 2560x1440 clips cannot be detected by size.
* Do not invent music. Only tracks in `music/` (royalty-free; see `docs/music-sources.md`).
  `~/music` is copyrighted label music - do not use it.
* Hunt versions come from the wiki-scraped table only. Clips newer than the last table
  entry get the last known version - extend the table first
  (`docs/hunt-versions.md` has the scrape recipe; the wiki needs a full browser User-Agent).
* `snippets/` contains clips without a `YYYY.MM.DD - HH.MM.SS` timestamp in their name
  (e.g. `AT-cm-....mp4`); the pipeline skips such files with a message. Ask the user how
  to treat that directory instead of guessing an order.
* Long commands: use background jobs + log files. Large outputs: summarise (the
  context-mode tools `ctx_execute` / `ctx_search` keep raw output out of the chat).
* The `ffmpeg` filter graph and encoder flags are in `huntcomp.py` (`render_scene`,
  `venc`, `mix_parts`). Change values in `config.toml` first; touch code only for new
  behaviour. Segment filenames embed a hash of their inputs, so config changes that
  affect video re-render only the affected segments. **Exception:** if you change filter *maths*
  in code (e.g. `grade_vf`), bump `GRADE_REV`, or old cached segments are silently reused.
* Re-running a stage resumes: finished segments/music files are skipped.

## Ask the user before
* running the whole library or any directory > ~40 GB,
* changing a decision in `docs/decisions.md`,
* deleting anything (including `work/`; `clean-work --go`, `cleanup.py stage/purge --go`),
* anything that talks to YouTube.

## Publishing
Release slots: two videos per week, Wednesday and Sunday at 18:00 CET. Pass `--publish-at` for each upload (move one
later with `upload.py reschedule --only DIR --publish-at ... --go`) and
take the next free slot after the latest scheduled video.
See `docs/publishing.md` (options researched; nothing automated; ask before anything that talks to YouTube).

## Progress video (built last)
A chronological road-to-Prestige-100 video across all weapons, ending with the P100 day. It is built after every
weapon directory, because its clips come from all of them.
* Clips are chosen by date (the P100 week) and copied into `progress` as above; no per-scene questions.
* All clips up to 2021-08-22 are kept, about 1,600 clips and 250 GB in the library. This is far above the earlier
  150-clip budget; the user decides later how many scenes the video uses.
* Chapters are per period (year, update) instead of per game. It needs more music tracks than a weapon video.

## Code comments
* Comment sparingly and briefly: one short line that says why, not what. A clearer name beats a comment.
* Docstrings are one line. Only command line entry points keep a short usage block.
* No banner or decoration lines, and no decision history in code; that belongs in `docs/decisions.md`.

## Commits and secrets
* Conventional commits: `type(scope): subject` with type one of feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert.
* 50/72 rule: subject at most 50 characters, imperative, lowercase after the colon, no period. Blank line, then a body wrapped at 72.
* The body is short human prose that says why the change was made, not what the diff already shows. No bullet or numbered lists, no headings.
* One topic per commit. Squash false starts so the history shows only the final approach.
* This is an ordinary git repo, not the dotfiles repo. Never run `git add -A` blindly: read `git status` first.
* Credentials never enter the repo: `client_secret*.json`, `token.json`, `.env`, `data/teammates.json` and `data/curation/*.json` are git-ignored, never force-add them. Credentials live in `~/.config/hunt-compiler/`.
* After cloning, enable the hooks: `git config core.hooksPath .githooks`. The commit-msg hook enforces the message rules, the pre-commit hook refuses credentials.

## Open items
* Music: 22 Incompetech tracks downloaded (metadata-picked, not auditioned). More sources
  (Jamendo needs a free API key from the user) are optional; NCS is manual-download only
  (user downloads, run `import_music.py`; never automate ncs.io or rip YouTube), see `docs/music-sources.md`.
* First fully-judged reference render: `cyclone`. After the user approves it, the same
  settings apply to every directory.
