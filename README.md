# hunt-compiler

Turns the NVIDIA Highlights clips of *Hunt: Showdown* into polished YouTube compilations, one per weapon directory.

It is a personal tool, shared in case it is useful. It is not affiliated with Crytek, NVIDIA or YouTube. Hunt: Showdown is a trademark of Crytek, other names belong to their owners.

## What it does

* Merges overlapping clips. NVIDIA pads every kill with a few seconds, so consecutive kills overlap. The overlap is found by cross-correlating the audio, and each moment appears once.
* Builds the video: an intro with the weapon name, a date and game version card before each new match, fades, an outro with teammates and used songs, and a thumbnail from the sharpest frame.
* Grades the footage: more saturation, a lift for dark and foggy scenes that spares sunny ones, light sharpening, and denoising and dithering for lifted dark scenes. The default output is 4K.
* Mixes the game audio down under royalty-free music with ducking, then normalizes the loudness to -16 LUFS.
* Writes the YouTube description with chapters, game versions, teammates and music credits.
* Curates: a numbered review video, a blocklist, trims, and tags for themed compilations.
* Uploads to YouTube as private with a scheduled release, and verifies the processing. Nothing is sent without `--go`.
* Cleans up after publishing: files are moved into a holding folder first and deleted for good only after a hold period.

## Requirements

* Linux. It was developed and tested on Gentoo only.
* An NVIDIA GPU with NVENC. The default encoder is `h264_nvenc` at 4K, tested on an RTX 3080.
* ffmpeg with NVENC and libfreetype (for `drawtext`), developed with ffmpeg 9.1. Besides the usual filters it uses `cas`, `unsharp`, `deband`, `hqdn3d`, `lutyuv`, `loudnorm` and `sidechaincompress`.
* Python 3.11 or newer.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The paths in `config.toml` are examples. Set `clips_root`, `output_root`, `work_root` and `music_dir` for your machine; the defaults of the last two assume a clone in `~/src/hunt-compiler`.

## Quick start

Clips are expected to keep the NVIDIA names, for example `Hunt  Showdown 2023.03.11 - 18.54.20.12.DVR.mp4`, sorted into one directory per weapon.

```sh
.venv/bin/python huntcomp.py ~/videos/hunt_clips/mosin plan      # scenes, overlaps, versions, grade
.venv/bin/python huntcomp.py ~/videos/hunt_clips/mosin debug     # numbered review video
.venv/bin/python huntcomp.py ~/videos/hunt_clips/mosin exclude 7 12
.venv/bin/python huntcomp.py ~/videos/hunt_clips/mosin all       # encode and mix
```

The result lands in `<output_root>/<weapon>/`: the video, a `.description.txt` with chapters and credits to paste into YouTube, and a `.thumbnail.jpg`.

Music is not part of the repository. Put royalty-free tracks into `music/` (see `docs/music-sources.md`) and keep the credits in `music/credits.json`. `import_music.py` imports hand-downloaded tracks together with their credit text. The credit lines are printed into the description, following each license is up to you. Teammates are listed from `data/teammates.json`; copy `data/teammates.example.json` to start.

## Limits

* The game version table in `data/hunt_versions.json` ends with Update 2.0 (August 2024). Clips from later updates get the last known version until the table is extended, see `docs/hunt-versions.md`.
* 4K output is large: about 1.8 times the size of the source clips, roughly 34 GB per hour of video, and the working files need about as much again. Use `--profile hd` for 1440p, and check the free disk space before building a big directory.
* There is no automated test suite. Changes were verified by rendering real clips.

## Publishing and cleanup

`upload.py` needs a Google Cloud OAuth client. Setup is described in `docs/publishing.md`. The credentials live in `~/.config/hunt-compiler/` and must never be committed; the pre-commit hook refuses them. `cleanup.py` frees disk space after a video is public, see `docs/cleanup.md`.

## Documentation

`docs/decisions.md` records every decision and why it was taken. The other files in `docs/` cover the game version table, curation, quality research, music sources, publishing and cleanup. `AGENTS.md` is the setup for a coding agent that continues the work.

## Contributing

Commits follow conventional commits with the 50/72 rule and a prose body. Enable the hooks once per clone with `git config core.hooksPath .githooks`.

## License

The code is released under the MIT license, see `LICENSE`. The bundled Bebas Neue font keeps its own license in `fonts/OFL-BebasNeue.txt`. Music and footage are not included, and their licenses belong to their owners.
