# Freeing disk space after publishing

**User decisions (2026-12-05):** after a video is live and approved, delete **everything** (sources and the
compilation mp4) after a **7-day hold** (reduced from 30 on 2026-12-05; `hold_days` in config.toml). YouTube then holds the only copy of the footage, in its re-encoded
form (Studio only offers that processed version for download). The user accepted this trade-off.

Why not "keep compilations": they are ~87 % of the source size (cyclone 658 MB vs 755 MB), so keeping them frees almost nothing.

## Lifecycle of one directory
1. build (`huntcomp`) - sources untouched
2. `upload.py upload --only DIR --go` (private, scheduled) -> `upload.py verify`
3. the video goes public; the user watches it, checks for Content ID claims, **approves**
4. `cleanup.py plan DIR` (read-only; shows what is checked and what would be freed)
5. `cleanup.py stage DIR --confirm DIR --go`
   * deletes `work/DIR` immediately (regenerable intermediates, usually the biggest part)
   * **moves** (never deletes) the source clips and the compilation mp4(s) into `~/videos/_pending_delete/<date>_<DIR>/`
     (same filesystem -> instant, no extra space), with `hold.json` (expiry date, original paths)
   * keeps `.description.txt`, `.thumbnail.jpg` and the manifest entry
6. during the hold: `cleanup.py restore DIR --go` puts everything back; `cleanup.py status` lists holds
7. after 7 days (`[cleanup] hold_days`): `cleanup.py purge` (dry run), `cleanup.py purge --go` deletes expired holds permanently

## Hard preconditions (code refuses otherwise)
* every manifest entry of DIR: uploaded + `verified`
* **live YouTube check**: video exists, `privacyStatus == public`, processing succeeded, duration within 3 s of local
* every `*.mp4` in the source directory is known to the manifest (`sources` or `dropped`); unknown files
  (new clips, `snippets/`) make it refuse and list them
* only the exact manifest files are moved, never a glob of the folder; the empty source dir is removed only if empty
* `--scheduled` (opt-in per run, user's decision): a processed private video with a future `publishAt` also passes the public check
* `--go` AND `--confirm <dir name>` both required; `purge` needs `--go`, only touches the holding folder, only after expiry
* `cleanup.py` is never run by an agent without the user's explicit go-ahead per directory (see AGENTS.md)

## Keep sets

Before a directory is staged, every clip dated up to 2021-08-22 (before P100 plus 7 days after) is copied into
`progress` (the P100 day also into `p100 day`), because the sources are deleted. See `AGENTS.md`.

## Tested
Sandbox lifecycle test (fake files): refusals (not public, unknown clip, wrong confirm), dry run moves nothing,
stage, early purge keeps, restore, expiry + purge. Real cyclone: `plan` correctly reports "not public yet".

## Other housekeeping
`huntcomp DIR clean-work [--go]` deletes stale intermediates left by tuning runs (scene/card variants the current
settings no longer reference + `mix_*.flac`); on cyclone that was 7.04 of 7.4 GB. Dry run by default.
