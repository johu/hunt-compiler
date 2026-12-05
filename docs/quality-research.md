# Video quality research (2026-12-05) and the "alt" profiles

Question: can we visually improve the compilations, and what do Hunt: Showdown editors usually do?

## What the sources say
Readable sources (web search; Reddit pages could not be fetched, so no Reddit content is used here):
* **Hunt-specific** - Crytek banned ReShade; players complain about the lack of sharpness/vibrancy options and use NVIDIA
  Freestyle / ReShade presets whose stated goals are *"increased visibility, high-fidelity textures, higher saturation"*
  (e.g. sfx.thelazy.net "NFS 1.7" preset). No numeric parameters are published, so numbers below are our own.
* **Generic gaming-montage grading advice** - raise contrast ~20-30 %, a slight saturation boost, adjust highlights and
  shadows; common looks: flat/muted, high contrast ("punchy"), warm orange/teal, dark/grungy.
* **YouTube recompression** (freefilmgrain.org, Resolve forum, others): YouTube re-encodes every upload; at streaming
  bitrates fine detail/grain is smoothed away and **dark flat areas turn into blocks and banding**; subtle grain/dither
  is a last-resort fix; **uploading in 4K, even for HD-finished material, is a common way to get more bitrate** (the platform
  streams higher resolutions with more data); sharpen before export, not after; heavy sharpening costs bitrate.

## What the current ("default") look already does
Saturation x1.5, adaptive shadow lift (night/interiors), contrast on flat scenes (fog), CAS sharpening 0.7 (weaker on lifted scenes).

> **Update (round 10): the former `alt4k` is now the DEFAULT** (the user chose it). `alt` was renamed `hd`; the former default is `classic`.

## Alt profiles (config.toml `[profiles.*]`, build with `--profile alt` / `--profile alt4k`)
| | default | alt | alt4k |
|---|---|---|---|
| global contrast (mids/highlights only, deep shadows untouched, pivot = scene brightness) | x1.00 | **x1.10** | x1.10 |
| clarity (large-radius unsharp, luma only) | - | **0.30** | 0.30 |
| CAS sharpening | 0.7 | **0.5** | 0.5 |
| lifted dark scenes: denoise (hqdn3d) before the lift | - | **yes** | yes |
| lifted dark scenes: deband + light temporal noise (dither) | - | **yes** | yes |
| resolution / max bitrate | 2560x1440 / 50M | 2560x1440 / 50M | **3840x2160 / 90M** (lanczos upscale) |
Outputs get the suffix `[alt]` / `[alt4k]`, are not tracked in `manifest.json` and never overwrite the normal file.

## Measurements (local proxies - NOT YouTube itself)
Test scene: cyclone #1 (night interior, strongest shadow lift). "YouTube-like" = libx264 at a low bitrate.
* Dark-scene treatment (alt vs default, both encoded at 10 Mbps 1440p): SSIM vs own master **0.919 vs 0.909**, flat-area
  noise 1.05 vs 1.56 (master) -> 0.81 vs 1.20 after encode, detail retention equal (0.77), blockiness equal within noise.
  => **small, real gain, not dramatic**.
* 4K idea (assumed YouTube bitrates: 12 Mbps @1440p vs 30 Mbps @2160p, upscaled with lanczos, viewed back at 1440p):
  SSIM **0.923 vs 0.913**, fine-detail retention **0.90 vs 0.80**. => **the largest lever**, but it rests on the assumed
  bitrates and on YouTube actually serving the 4K ladder for these uploads.
* Costs of 4K: ~1.7-2x file size (upload time!), longer encode, upscaled pixels carry no new detail.

## How to decide (needs the platform, not the proxy)
Upload both versions **privately** and compare in the YouTube player (desktop + phone, 1440p/2160p quality setting, dark
scenes first). Only then change the default. Uploads are outward-facing: ask the user first.

## Bugs found and fixed while building this (so they do not return)
* First alt contrast pivoted around the scene average and **darkened a dark scope frame by 30 %** (0.087 -> 0.061). Fix:
  the contrast curve now leaves deep shadows (x < 0.08) untouched (smoothstep weight) and the extra global contrast fades
  out for dark scenes. Re-measured: 0.087 -> 0.085, contrast +2 %.
* The first 4K file was **2560x1440 + 3840x2160 segments glued together**: intro/outro caches were not keyed by
  resolution. Fixed: separate segment cache per resolution (`work/<dir>/seg_3840x2160`), and `mix` now **refuses** to
  assemble segments whose size differs from the profile.
* `unsharp` accepts at most a 13x13 matrix (clarity radius is capped, so at 4K it is relatively finer).
* One 4K scene encode crashed once without an error message and succeeded on retry: encodes now retry once.
* Disk: 4K variants are big (martini: 3.8 GB vs 2.1 GB) and the work folder for martini reached 24 GB with three variants;
  `huntcomp DIR clean-work --go` removes unreferenced segments (only for the profile you run it with).

## Results on martini (6:46)
| file | resolution | size | video bitrate |
|---|---|---|---|
| standard | 2560x1440 | 2.1 GB | 42 Mbps |
| `[alt]` | 2560x1440 | 2.1 GB | 42 Mbps |
| `[alt4k]` | 3840x2160 | 3.8 GB | 75 Mbps |
