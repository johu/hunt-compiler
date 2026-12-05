# Music: where to get "hype but chill" tracks

**Why not `~/music`:** the library is copyrighted label music. YouTube Content ID would
claim, mute or block the compilations. Use only music whose licence allows YouTube,
ideally without Content ID registration.

> Findings below come from web research (2026-12-05) of the sources' own pages and
> third-party roundups. **Re-check the licence of each track at download time** and keep
> proof (screenshot / licence page) for any Content ID dispute.

## Recommended sources (in order of safety)

| Source | Licence summary | Credit needed? | Notes |
|---|---|---|---|
| **YouTube Audio Library** (YouTube Studio -> Audio Library) | Made for YouTube; copyright-safe for any YouTube video incl. monetised | Only tracks with the **CC icon**; YouTube icon = no credit | Safest. Filter genre: Electronic / Dance & Electronic / Ambient, mood: Calm/Bright/Dramatic, add "Inspirational". Download manually, no API. |
| **Pixabay Music** (pixabay.com/music) | Pixabay Content Licence, free incl. commercial | No | Avoid tracks carrying the **"YouTube Content ID" label**: those *will* trigger claims. Pixabay publishes a licence-certificate process to clear claims if one happens. |
| **StreamBeats by Harris Heller** | Free for monetised videos | No (per roundups) | Made for streamers; lots of chill-hype electronic/lo-fi. Check each track's note. |
| **NCS (NoCopyrightSounds)** | Free for monetised YouTube with credit | **Yes**, one line crediting track + artist | Real label releases (DnB, future bass, house). Can be more "hype" than "chill"; filter by Chill/Ambient. Follow NCS's credit format exactly. |
| **Kevin MacLeod / Incompetech** | CC BY 4.0 | **Yes** (credit in description) | Registers his tracks in Content ID but releases the claim when the description contains the credit. |

## What to search for

* Genres: chillstep, future garage, synthwave/outrun (mellow), melodic house, downtempo
  electronic, lo-fi beats with a driving drum line, chill trap instrumentals.
* 85-115 BPM, instrumental only (no vocals - they fight the in-game audio), steady
  energy without huge drops (ducking handles gunfire; big drops get messy).
* Aim for **20-40 tracks, 2-4 minutes each** so a 1-hour compilation does not repeat.
* Long mixes are fine too but individual tracks give per-track attribution.

## Where files go

`~/src/hunt-compiler/music/` (config key `paths.music_dir`). Subfolders allowed. Filenames
should be stable because attribution is keyed by filename.

## Attribution (`music/credits.json`)

Map **filename -> exact credit line** required by the source. Lines for the tracks actually
used are appended to each video's `*.description.txt`, ready to paste into YouTube.

```json
{
  "Night Drive.mp3": "Night Drive by Artist (https://example.com/track) - CC BY 4.0",
  "Pixabay Chill 01.mp3": ""
}
```

Empty string / missing entry = no credit line printed (use for no-credit tracks).

## How the music is used (see `docs/decisions.md`)

Tracks are shuffled deterministically per compilation, each loudness-normalised and
faded in/out (2.5 s), concatenated until the video is covered, then ducked under loud game
audio. Re-running `mix` with a different music folder never re-encodes video.
