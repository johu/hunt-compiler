#!/usr/bin/env python3
"""Hunt: Showdown clip compiler: NVIDIA highlight clips to YouTube compilations.

  huntcomp.py DIR plan             # show scenes, overlaps, versions
  huntcomp.py DIR segments         # stage 1: encode intro, cards, scenes
  huntcomp.py DIR mix [--no-music] # stage 2: music + final mp4 per part
  huntcomp.py DIR thumb            # only regenerate the thumbnail(s)
  huntcomp.py DIR all              # both stages

Sources are never modified; settings live in config.toml.
"""
import argparse, bisect, copy, math, time, datetime as dt, hashlib, json, os, random, re, subprocess, sys, tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
TS = re.compile(r"(\d{4})\.(\d{2})\.(\d{2}) - (\d{2})\.(\d{2})\.(\d{2})")
MUSIC_EXT = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".wav"}
MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY",
          "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"]


def P(s):
    return Path(os.path.expanduser(s))


def load_cfg():
    with open(ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)


def run(cmd, retries=0, **kw):
    """Run a command, exit with its stderr on failure; retries covers transient crashes."""
    for attempt in range(retries + 1):
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
        if not r.returncode:
            return r
        if attempt < retries:
            print(f"  command failed (exit {r.returncode}), retrying once: {str(cmd[0])}", flush=True)
            time.sleep(3)
    sys.exit(f"command failed (exit {r.returncode}): {' '.join(map(str, cmd))[:400]}\n{r.stderr[-1500:]}")


# --- probing ---
@dataclass
class Clip:
    path: Path
    ts: dt.datetime
    dur: float
    w: int
    h: int
    has_audio: bool
    size: int


def probe(path, cache):
    key = f"{path}|{path.stat().st_mtime_ns}|{path.stat().st_size}"
    if key in cache["probe"]:
        return cache["probe"][key]
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,width,height,duration:format=duration", "-of", "json", path])
    j = json.loads(r.stdout)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    audio = [s for s in j["streams"] if s["codec_type"] == "audio"]
    durs = [float(x["duration"]) for x in [v] + audio if x.get("duration")]
    dur = min(durs) if durs else float(j["format"]["duration"])
    info = {"dur": dur, "w": v["width"], "h": v["height"], "has_audio": bool(audio)}
    cache["probe"][key] = info
    return info


def parse_ts(name):
    m = TS.search(name)
    if not m:
        return None
    return dt.datetime(*map(int, m.groups()))


def audio8k(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
                        "-ar", "8000", "-f", "s16le", "-"], capture_output=True)
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32)


def loudness_lufs(path):
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(path), "-vn", "-af", "ebur128=peak=none",
                        "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?\d+\.\d+) LUFS", r.stderr)
    return float(m[-1]) if m else None


# --- overlap ---
SR = 8000


def best_lag(a, b, min_overlap_s):
    """Return (lag in seconds where b[0] meets a, normalized correlation); lag may be negative."""
    la, lb = len(a), len(b)
    if la < SR or lb < SR:
        return 0.0, 0.0
    n = la + lb
    N = 1 << (n - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(a, N) * np.conj(np.fft.rfft(b, N)), N)
    ca = np.concatenate([[0], np.cumsum(a.astype(np.float64) ** 2)])
    cb = np.concatenate([[0], np.cumsum(b.astype(np.float64) ** 2)])
    mino = int(min_overlap_s * SR)
    # positive lags k: a[k:k+L], b[:L]
    k = np.arange(0, la - mino + 1)
    L = np.minimum(la - k, lb)
    ea, eb = ca[k + L] - ca[k], cb[L]
    ncc_p = c[k] / np.sqrt(ea * eb + 1e-9)
    # negative lags -m: a[:L], b[m:m+L]
    m_ = np.arange(1, lb - mino + 1)
    L2 = np.minimum(la, lb - m_)
    ea2, eb2 = ca[L2], cb[m_ + L2] - cb[m_]
    ncc_n = c[N - m_] / np.sqrt(ea2 * eb2 + 1e-9)
    ip, ineg = int(np.argmax(ncc_p)), int(np.argmax(ncc_n)) if len(ncc_n) else 0
    if len(ncc_n) and ncc_n[ineg] > ncc_p[ip]:
        return -(m_[ineg]) / SR, float(ncc_n[ineg])
    return k[ip] / SR, float(ncc_p[ip])


# --- planning ---
@dataclass
class Scene:
    members: list = field(default_factory=list)   # [(Clip, offset_s)]
    segs: list = field(default_factory=list)      # [(Clip, t0, t1)]
    dur: float = 0.0
    start: dt.datetime = None
    version: str = ""
    overlaps: list = field(default_factory=list)  # human readable
    grade: tuple = None                           # (gamma, contrast, saturation) or None
    number: int = 0                               # stable number in the full plan
    sid: str = ""                                 # stable id = id of the scene's first clip
    excluded: bool = False
    trim: tuple = None                            # (seconds cut from start, from end) if trimmed
    tags: list = field(default_factory=list)
    new_game: bool = True                         # False: same match as previous scene


def hunt_version(day, versions):
    dates = [v["date"] for v in versions]
    i = bisect.bisect_right(dates, day.isoformat()) - 1
    return versions[i]["version"] if i >= 0 else ""


CLIPID = re.compile(r"\d{4}\.\d\d\.\d\d - \d\d\.\d\d\.\d\d\.\d+")


def clip_id(path):
    m = CLIPID.search(Path(path).name)
    return m.group(0) if m else Path(path).stem


def curation_path(name):
    return ROOT / "data/curation" / f"{name}.json"


def load_curation(name):
    p = curation_path(name)
    cur = json.loads(p.read_text()) if p.exists() else {}
    cur.setdefault("exclude", {})     # scene id -> note
    cur.setdefault("tags", {})        # tag -> {scene id -> note}
    cur.setdefault("trim", {})        # scene id -> {"start": s, "end": s, "note": ...}
    return cur


def save_curation(name, cur):
    p = curation_path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, indent=1, ensure_ascii=False, sort_keys=True))


def apply_trim(sc, start=0.0, end=0.0, min_left=3.0):
    """Cut seconds from the start and end of a scene, across merged clips."""
    segs, cut = [], start
    for clip, t0, t1 in sc.segs:
        L = t1 - t0
        if cut >= L - 0.05:
            cut -= L
            continue
        segs.append((clip, t0 + cut, t1))
        cut = 0.0
    cut = end
    while segs and cut > 0:
        clip, t0, t1 = segs[-1]
        L = t1 - t0
        if cut >= L - 0.05:
            cut -= L
            segs.pop()
            continue
        segs[-1] = (clip, t0, t1 - cut)
        cut = 0.0
    dur = sum(b - a for _, a, b in segs)
    if dur < min_left:
        sys.exit(f"trim would leave only {dur:.1f}s of scene #{sc.number:03d} - refusing")
    sc.segs, sc.dur, sc.trim = segs, dur, (start, end)


def mark_games(scenes, cfg):
    """A scene within same_game_gap_min of the previous one is the same game."""
    gap_max = cfg["transition"]["same_game_gap_min"] * 60
    for i, sc in enumerate(scenes):
        if i == 0:
            sc.new_game = True
            continue
        lc = scenes[i - 1].segs[-1][0]
        sc.new_game = (sc.start - (lc.ts + dt.timedelta(seconds=lc.dur))).total_seconds() > gap_max


def build_scenes(clips, cfg, cache, versions):
    ocfg = cfg["overlap"]
    scenes = []
    for clip in clips:
        placed = False
        if scenes:
            sc = scenes[-1]
            for mem, off in reversed(sc.members[-3:]):
                gap = (clip.ts - mem.ts).total_seconds()
                if gap > mem.dur + ocfg["name_window_s"] + 10:
                    continue
                a = audio8k_cached(mem, cache)
                b = audio8k_cached(clip, cache)
                lag, ncc = best_lag(a, b, ocfg["min_overlap_s"])
                if 0.3 <= ncc < ocfg["min_correlation"]:
                    sc.overlaps.append(f"NEAR MISS (not merged): {clip.ts:%H:%M:%S} vs "
                                       f"{mem.ts:%H:%M:%S} ncc {ncc:.2f} - review manually")
                if ncc >= ocfg["min_correlation"]:
                    new_off = off + lag
                    if new_off < 0:
                        sc.members = [(m, o - new_off) for m, o in sc.members]
                        new_off = 0.0
                    sc.members.append((clip, new_off))
                    sc.overlaps.append(f"{clip.ts:%H:%M:%S} overlaps "
                                       f"{mem.ts:%H:%M:%S} (offset {lag:+.2f}s, ncc {ncc:.2f})")
                    placed = True
                    break
        if not placed and scenes and ocfg["merge_gap_s"] > 0:
            sc = scenes[-1]
            mem, off = sc.members[-1]
            if 0 <= (clip.ts - mem.ts).total_seconds() - mem.dur <= ocfg["merge_gap_s"]:
                sc.members.append((clip, max(off + mem.dur, 0)))
                placed = True
        if not placed:
            scenes.append(Scene(members=[(clip, 0.0)]))
    for sc in scenes:
        cursor = 0.0
        for clip, off in sorted(sc.members, key=lambda x: x[1]):
            if off + clip.dur <= cursor + 0.02:
                sc.overlaps.append(f"{clip.ts:%H:%M:%S} fully contained, dropped")
                continue
            t0 = max(0.0, cursor - off)
            sc.segs.append((clip, t0, clip.dur))
            cursor = off + clip.dur
        sc.dur = sum(t1 - t0 for _, t0, t1 in sc.segs)
        first = sc.segs[0][0]
        sc.start = first.ts
        sc.version = hunt_version(first.ts.date(), versions)
    mark_games(scenes, cfg)
    for i, sc in enumerate(scenes, 1):
        sc.number = i
        sc.sid = clip_id(sc.segs[0][0].path)
    return scenes


_a8 = {}


def audio8k_cached(clip, cache):
    k = str(clip.path)
    if k not in _a8:
        if len(_a8) > 6:
            _a8.clear()
        _a8[k] = audio8k(clip.path)
    return _a8[k]


# --- color grade ---
def frame_stats(path, t):
    """(mean, std) of luma, 0..1, from a 160x90 grab."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
                        "-vf", "scale=160:90", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                       capture_output=True)
    if len(r.stdout) != 160 * 90:
        return None
    g = np.frombuffer(r.stdout, dtype=np.uint8).astype(np.float32) / 255
    return float(g.mean()), float(g.std()), float(np.percentile(g, 95))


def scene_stats(sc, cache):
    L = cache.setdefault("luma2", {})        # (mean, std, p95); old "luma" cache had no p95
    ms, ss, ps = [], [], []
    for clip, t0, t1 in sc.segs:
        for fr in (0.15, 0.4, 0.65, 0.9):
            t = t0 + (t1 - t0) * fr
            key = f"{clip.path.name}|{t:.1f}"
            if key not in L:
                L[key] = frame_stats(clip.path, t)
            if L[key]:
                ms.append(L[key][0]); ss.append(L[key][1]); ps.append(L[key][2])
    return (float(np.mean(ms)), float(np.mean(ss)), float(np.mean(ps))) if ms else (0.3, 0.15, 0.8)


def grade_params(cfg, mean, std, p95=0.0):
    """Per-scene grade: lift dark scenes, add contrast to flat ones, boost saturation.
    Returns (gamma, contrast, saturation, pivot) or None."""
    G = cfg["grade"]
    if not G["enabled"]:
        return None
    gamma = 1.0
    if mean < G["target_luma"]:
        gamma = min(G["gamma_max"], math.log(max(mean, 0.02)) / math.log(G["target_luma"]))
        # sunny sky: skip the lift, it would blow out
        hl = min(1.0, max(0.0, (G["highlight_ref"] - p95) / (G["highlight_ref"] - G["highlight_lo"])))
        gamma = 1 + (gamma - 1) * hl
    contrast = 1.0
    if std < G["flat_std"] and mean >= G["flat_min_luma"]:   # fog = flat but bright; dark != flat
        contrast = min(G["contrast_max"], (G["flat_std"] / max(std, 0.02)) ** 0.6)
    # global contrast fades out for dark scenes (it deepens shadows)
    cb = G.get("contrast_base", 1.0)
    cb = 1 + (cb - 1) * min(1.0, max(0.0, (mean - 0.12) / 0.13))
    contrast = min(G["contrast_max"] * 1.2, contrast * cb)
    pivot = round(min(0.5, max(mean, 0.05) ** (1 / gamma)), 3)   # brightness after the lift: contrast pivots here
    return round(gamma, 2), round(contrast, 2), G["saturation"], pivot


def grade_vf(g):
    """Range-aware YUV grade via lutyuv (eq would lift black to gray).
    Pass 1: y' = 16 + 219 * (x^(1/g) - b)/(1-b), b = 0.07*(g-1); uv scaled by sat.
    Pass 2 (contrast != 1): x' = x + (c-1)*(x-p)*w(x), p = scene brightness,
    w = smoothstep(0.08, 0.30, x), so deep shadows are never crushed."""
    if not g:
        return None
    gamma, contrast, sat, pivot = g
    b = round(0.07 * (gamma - 1), 4)          # black point rises with the lift so deep shadows stay deep
    y1 = f"clip(16+219*((pow(max((val-16)/219\\,0)\\,{1 / gamma:.4f})-{b})/{1 - b})\\,16\\,235)"
    c = f"clip(128+(val-128)*{sat}\\,16\\,240)"
    out = f"lutyuv=y='{y1}':u='{c}':v='{c}'"
    if abs(contrast - 1.0) > 1e-3:
        x = "((val-16)/219)"
        t = f"clip(({x}-0.08)/0.22\\,0\\,1)"
        w = f"({t}*{t}*(3-2*{t}))"
        y2 = f"clip(16+219*({x}+({contrast}-1)*({x}-{pivot})*{w})\\,16\\,235)"
        out += f",lutyuv=y='{y2}'"
    return out


LAYOUT_REV = 2   # bump when the song/teammate card layout changes
GRADE_REV = 9   # bump when the grade changes (drops cached segments)


def _odd(n):
    n = max(3, int(round(n)))
    return n if n % 2 else n + 1


def lifted(g):
    return bool(g) and g[0] >= 1.12          # the shadow lift was applied noticeably


def denoise_vf(cfg, g):
    """Denoise before the lift, which amplifies noise."""
    return "hqdn3d=3:2:5:4" if cfg["grade"].get("denoise_lifted") and lifted(g) else None


def clarity_vf(cfg, g):
    """Local contrast: large-radius unsharp on luma, weaker on lifted scenes."""
    amt = cfg["grade"].get("clarity", 0)
    if not amt:
        return None
    m = min(13, _odd(13 * cfg["video"]["height"] / 1440))     # unsharp's matrix may not exceed 13x13
    lift = min(1.0, (g[0] - 1.0)) if g else 0.0
    return f"unsharp={m}:{m}:{round(amt * (1 - 0.5 * lift), 2)}:{m}:{m}:0"


def dither_vf(cfg, g):
    """Deband and add light noise on lifted scenes so re-encoding does not band them."""
    if cfg["grade"].get("dither_lifted") and lifted(g):
        return "deband=1thr=0.02:2thr=0.02:3thr=0.02:range=16:blur=0,noise=alls=3:allf=t+u"
    return None


def sharpen_vf(cfg, g):
    """Contrast-adaptive sharpening, weaker on lifted scenes (noise)."""
    base = cfg["grade"].get("sharpen", 0)
    if not base:
        return None
    lift = min(1.0, (g[0] - 1.0)) if g else 0.0
    return f"cas=strength={round(base * (1 - 0.5 * lift), 2)}"


def scene_key(cfg, sc):
    return h8([(c.path.name, round(t0, 3), round(t1, 3)) for c, t0, t1 in sc.segs],
              cfg["video"], cfg["transition"]["fade_s"], sc.grade, cfg["grade"], GRADE_REV)


# --- cards ---
def tracked_width(text, font, tracking):
    return sum(font.getlength(ch) for ch in text) + tracking * (len(text) - 1)


def draw_tracked(d, text, font, cx, baseline, tracking, fill):
    x = cx - tracked_width(text, font, tracking) / 2
    for ch in text:
        d.text((x, baseline), ch, font=font, fill=fill, anchor="ls")
        x += font.getlength(ch) + tracking


def make_card(cfg, path, lines, accent_line=None):
    """lines: [(text, size_key, tracking_key, color)], centered as a block."""
    W, H = cfg["video"]["width"], cfg["video"]["height"]
    k = W / 2560                                   # text sizes in config are for 2560x1440
    tcfg = cfg["text"]
    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    fpath = ROOT / tcfg["font"]
    items, total = [], 0
    for text, skey, tkey, color in lines:
        size = int(round(tcfg[skey] * k))
        font = ImageFont.truetype(str(fpath), size)
        asc, desc = font.getmetrics()
        items.append((text, font, size * tcfg[tkey], color, size))
        total += size
    gap = int(items[0][4] * 0.35) if items else 0
    line_h = 0
    if accent_line:
        line_h = max(2, int(4 * k))
        total += gap + line_h
    total += gap * (len(items) - 1)
    y = (H - total) / 2
    for i, (text, font, tr, color, size) in enumerate(items):
        base = y + size * 0.82          # 0.82 centers Bebas caps in the block
        draw_tracked(d, text, font, W / 2, base, tr, color)
        y += size + gap
        if i == 0 and accent_line:
            lw = int(accent_line)
            d.rectangle([W / 2 - lw / 2, y - gap / 2, W / 2 + lw / 2, y - gap / 2 + line_h],
                        fill=cfg["intro"]["accent"])
            y += line_h + gap
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def card_spec(cfg, seg_dir, sc, show):
    """Transition before a scene: a date/version card, or a plain black gap within a game.
    Returns (png, mkv, lines, duration, text_fade)."""
    T = cfg["transition"]
    if show:
        lines = [(date_text(sc.start), "date_size", "date_tracking", "#FFFFFF")]
        if sc.version:
            lines.append((f"UPDATE {sc.version}", "version_size",
                          "version_tracking", cfg["text"]["version_color"]))
        png = seg_dir / f"card_{h8(lines, cfg['text'])}.png"
        dur, tf = T["card_s"], T["card_text_fade_s"]
    else:
        lines = []
        png = seg_dir / "gap.png"
        dur, tf = T["gap_black_s"], 0
    return png, png.with_suffix(f".{h8(dur, tf, cfg['video'])}.mkv"), lines, dur, tf


def intro_lines(cfg, name, pi, nparts):
    c = cfg["text"]["version_color"]
    lines = [(weapon_display(name), "intro_size", "intro_tracking", "#FFFFFF"),
             ("HUNT: SHOWDOWN", "version_size", "version_tracking", c)]
    if nparts > 1:
        lines.append((f"PART {pi:02d}", "version_size", "version_tracking", c))
    return lines


def part_base(name, pi, psc):
    return f"{name} - part {pi:02d} ({psc[0].start.date()} to {psc[-1].start.date()})"


def outro_spec(cfg, seg_dir):
    O = cfg["outro"]
    lines = [(O["text"], "outro_size", "intro_tracking", "#FFFFFF")]
    png = seg_dir / f"outro_{h8(lines, cfg['text'], O['duration_s'], O['fade_in_s'], O['fade_out_s'])}.png"
    return png, png.with_suffix(".mkv"), lines


def venc(cfg):
    v = cfg["video"]
    cs = v["colorspace"]
    return ["-c:v", v["encoder"], "-preset", v["nvenc_preset"], "-tune", "hq", "-rc", "vbr",
            "-cq", str(v["cq"]), "-b:v", "0", "-maxrate", v["maxrate"], "-bufsize", v["bufsize"],
            "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", str(v["fps"] * 2),
            "-colorspace", cs, "-color_primaries", cs, "-color_trc", cs, "-color_range", "tv",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]


def render_card(cfg, png, out, dur, fade_in, fade_out):
    v = cfg["video"]
    if out.exists():
        return
    tmp = out.with_suffix(".part.mkv")
    run(retries=1, cmd=["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", v["fps"], "-t", dur, "-i", png,
         "-f", "lavfi", "-t", dur, "-i", "anullsrc=r=48000:cl=stereo",
         "-vf", ",".join(([f"fade=t=in:st=0:d={fade_in}"] if fade_in else [])
                         + ([f"fade=t=out:st={dur - fade_out}:d={fade_out}"] if fade_out else [])
                         + ["format=yuv420p"]),
         "-r", v["fps"], *venc(cfg), "-shortest", tmp])
    tmp.rename(out)


def render_scene(cfg, sc, out, label=None):
    if out.exists():
        return
    v, f = cfg["video"], cfg["transition"]["fade_s"]
    W, H, fps = v["width"], v["height"], v["fps"]
    args, parts, labels = [], [], ""
    for i, (clip, t0, t1) in enumerate(sc.segs):
        args += ["-i", clip.path]
        parts.append(f"[{i}:v]trim=start={t0:.4f}:end={t1:.4f},setpts=PTS-STARTPTS,fps={fps},"
                     + ("" if (clip.w, clip.h) == (W, H) else
                        f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
                        f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,")
                     + "setsar=1,"
                     + "".join(f + "," for f in (denoise_vf(cfg, sc.grade), grade_vf(sc.grade) if sc.grade else None,
                                                 clarity_vf(cfg, sc.grade), sharpen_vf(cfg, sc.grade),
                                                 dither_vf(cfg, sc.grade)) if f)
                     + f"format=yuv420p[v{i}]")
        if clip.has_audio:
            parts.append(f"[{i}:a]atrim=start={t0:.4f}:end={t1:.4f},asetpts=PTS-STARTPTS,"
                         f"aresample=48000,aformat=channel_layouts=stereo[a{i}]")
        else:
            parts.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={t1 - t0:.4f},asetpts=PTS-STARTPTS[a{i}]")
        labels += f"[v{i}][a{i}]"
    T = sc.dur
    parts.append(f"{labels}concat=n={len(sc.segs)}:v=1:a=1[vc][ac]")
    vin = "vc"
    if label:      # debug: #NNN badge in the top-right corner
        fs = max(24, int(H * 0.075))
        parts.append(f"[vc]drawtext=fontfile={ROOT / cfg['text']['font']}:text='{label}':fontsize={fs}:"
                     f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw={fs // 5}:"
                     f"x=w-tw-{int(H * 0.04)}:y={int(H * 0.04)}[vl]")
        vin = "vl"
    parts.append(f"[{vin}]fade=t=in:st=0:d={f},fade=t=out:st={T - f:.4f}:d={f}[vo]")
    parts.append(f"[ac]afade=t=in:st=0:d={f},afade=t=out:st={T - f:.4f}:d={f}[ao]")
    tmp = out.with_suffix(".part.mkv")
    run(retries=1, cmd=["ffmpeg", "-y", "-v", "error", *args, "-filter_complex", ";".join(parts),
                        "-map", "[vo]", "-map", "[ao]", "-r", fps, *venc(cfg), tmp])
    tmp.rename(out)


# --- helpers ---
def fmt_t(t):
    t = int(t)
    h, r = divmod(t, 3600)
    return f"{h}:{r // 60:02d}:{r % 60:02d}" if h else f"{r // 60}:{r % 60:02d}"


def date_text(ts):
    return f"{ts.day} {MONTHS[ts.month - 1]} {ts.year}"


def short_date(ts):
    return f"{ts.day} {MONTHS[ts.month - 1][:3].title()} {ts.year}"


def weapon_display(name):
    p = ROOT / "data/weapon_names.json"
    over = json.loads(p.read_text()) if p.exists() else {}
    return over.get(name, name.upper())


def h8(*a):
    return hashlib.sha1("|".join(map(str, a)).encode()).hexdigest()[:8]


def vdur(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                      "-of", "csv=p=0", path]).stdout.strip())


# --- thumbnail ---
def pick_frame(cfg, scenes):
    """Return (clip, t) of the best frame: sharp, contrasty, medium brightness."""
    T = cfg["thumbnail"]
    n = len(scenes)
    k = min(n, T["max_scenes_sampled"])
    picks = sorted({int(i * n / k) for i in range(k)})
    best, best_score = None, -1.0
    for si in picks:
        clip, t0, t1 = scenes[si].segs[0]
        for fr in (0.3, 0.5, 0.7)[:T["candidates_per_scene"]]:
            t = t0 + (t1 - t0) * fr
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(clip.path),
                                "-frames:v", "1", "-vf", "scale=320:180", "-pix_fmt", "gray",
                                "-f", "rawvideo", "-"], capture_output=True)
            if len(r.stdout) != 320 * 180:
                continue
            g = np.frombuffer(r.stdout, dtype=np.uint8).reshape(180, 320).astype(np.float32)
            sharp = np.abs(np.diff(g, axis=1)).mean() + np.abs(np.diff(g, axis=0)).mean()
            pen = min(1.0, abs(g.mean() - 100) / 100)
            score = (sharp + 0.15 * g.std()) * (1 - 0.7 * pen)
            if score > best_score:
                best, best_score = (clip, t), score
    return best


def make_thumbnail(cfg, name, pi, nparts, psc, out_jpg, work):
    from PIL import ImageFilter
    T, tcfg = cfg["thumbnail"], cfg["text"]
    W, H = T["width"], T["height"]
    clip, t = pick_frame(cfg, psc)
    frame = work / f"thumb_frame_{pi:02d}.png"
    st = frame_stats(clip.path, t)
    gvf = grade_vf(grade_params(cfg, *st)) if st else None
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", clip.path, "-frames:v", "1",
         "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}" + (f",{gvf}" if gvf else ""), frame])
    img = Image.open(frame).convert("RGB")
    # darken the text side and the bottom
    xs = np.linspace(0, 1, W)[None, :]
    ys = np.linspace(0, 1, H)[:, None]
    a = np.clip(0.80 * (1 - xs / 0.80), 0, 0.80) + 0.55 * np.clip((ys - 0.5) / 0.5, 0, 1)
    a = np.clip(a, 0, 0.88)
    arr = np.asarray(img, dtype=np.float32) * (1 - a[..., None])
    img = Image.fromarray(arr.astype(np.uint8))

    fpath = str(ROOT / tcfg["font"])
    title = weapon_display(name)
    size, trk = T["name_size"], 0.06
    while size > 60:
        f = ImageFont.truetype(fpath, size)
        if tracked_width(title, f, size * trk) <= T["name_max_w"] * W:
            break
        size -= 6
    big = ImageFont.truetype(fpath, size)
    small = ImageFont.truetype(fpath, 58)
    sub = ImageFont.truetype(fpath, 52)
    versions = [sc.version for sc in psc if sc.version]
    years = sorted({sc.start.year for sc in psc})
    sub_txt = (f"{years[0]}" if len(years) == 1 else f"{years[0]} - {years[-1]}")
    if versions:
        v0, v1 = versions[0], versions[-1]
        sub_txt += f"   \u00b7   UPDATE {v0}" + (f" - {v1}" if v1 != v0 else "")

    def left(d, text, font, x, base, tr, fill):
        for ch in text:
            d.text((x, base), ch, font=font, fill=fill, anchor="ls")
            x += font.getlength(ch) + tr

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    mx, bottom = 80, H - 85
    y_sub = bottom
    y_line = y_sub - 52 - 22
    y_name = y_line - 24
    y_small = y_name - size * 0.78 - 26
    left(d, sub_txt, sub, mx, y_sub, 52 * 0.14, tcfg["version_color"])
    d.rectangle([mx, y_line, mx + 150, y_line + 6], fill=cfg["intro"]["accent"])
    left(d, title, big, mx, y_name, size * trk, "#FFFFFF")
    left(d, "HUNT: SHOWDOWN", small, mx + 4, y_small, 58 * 0.30, "#CFCFCF")
    if nparts > 1:
        pf = ImageFont.truetype(fpath, 64)
        txt = f"PART {pi:02d}"
        w = tracked_width(txt, pf, 64 * 0.2)
        d.rectangle([W - mx - w - 48, 52, W - mx, 52 + 96], fill=(255, 255, 255, 235))
        left(d, txt, pf, W - mx - w - 24, 52 + 74, 64 * 0.2, "#101010")
    shadow = layer.copy().filter(ImageFilter.GaussianBlur(10))
    sh_a = shadow.split()[3].point(lambda v: int(v * 0.8))
    black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    base_img = img.convert("RGBA")
    base_img.paste(black, (0, 0), sh_a)
    base_img.alpha_composite(layer)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    base_img.convert("RGB").save(out_jpg, quality=T["quality"], optimize=True)
    return clip, t


def debug_cfg(cfg):
    """Cheap settings for the review video: 720p30, no sharpening, short fades."""
    d = copy.deepcopy(cfg)
    d["video"].update(width=1280, height=720, fps=30, nvenc_preset="p1", cq=30, maxrate="6M", bufsize="12M")
    d["grade"]["sharpen"] = 0
    d["transition"]["fade_s"] = 0.4
    return d


def scene_status(sc):
    bits = (["EXCLUDED"] if sc.excluded else []) + [t.upper() for t in sc.tags]
    if sc.trim:
        bits.append("TRIM " + " ".join(x for x in (f"-{sc.trim[0]:g}s START" if sc.trim[0] else "",
                                                    f"-{sc.trim[1]:g}s END" if sc.trim[1] else "") if x))
    return "  \u00b7  ".join(bits)


def build_debug(cfg, name, all_scenes, work, out_root):
    """Review video of every scene: numbered card, #NNN badge, and a tsv index."""
    d = debug_cfg(cfg)
    seg = work / "debug_seg"
    seg.mkdir(parents=True, exist_ok=True)
    seq, rows, t = [], [], 0.0
    for n, sc in enumerate(all_scenes, 1):
        status = scene_status(sc)
        lines = [(f"SCENE {sc.number:03d}", "date_size", "date_tracking", "#FFFFFF"),
                 (f"{sc.start:%d %b %Y  \u00b7  %H:%M:%S}".upper() + (f"  \u00b7  UPDATE {sc.version}" if sc.version else ""),
                  "version_size", "version_tracking", d["text"]["version_color"])]
        if status:
            lines.append((status, "version_size", "version_tracking", "#FF6B6B" if sc.excluded else "#7CE38B"))
        png = seg / f"card_{h8(lines, d['text'])}.png"
        if not png.exists():
            make_card(d, png, lines)
        cdur, ctf = 2.0, 0.3
        cmkv = png.with_suffix(f".{h8(cdur, ctf, d['video'])}.mkv")
        render_card(d, png, cmkv, cdur, ctf, ctf)
        smkv = seg / f"scene_{h8(scene_key(d, sc), sc.number)}.mkv"
        print(f"[debug {n}/{len(all_scenes)}] #{sc.number:03d} {sc.start:%Y-%m-%d %H:%M} ({sc.dur:.1f}s)", flush=True)
        render_scene(d, sc, smkv, label=f"#{sc.number:03d}")
        rows.append((sc, t, status))
        seq += [cmkv, smkv]
        t += vdur(cmkv) + vdur(smkv)
    out_dir = out_root / name / "_debug"
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4 = out_dir / f"{name} - debug.mp4"
    lst = work / "debug_concat.txt"
    lst.write_text("".join(f"file '{f}'\n" for f in seq))
    tmp = mp4.with_suffix(".part.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "copy",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-f", "mp4", tmp])
    tmp.rename(mp4)
    tsv = out_dir / f"{name} - scenes.tsv"
    with open(tsv, "w") as f:
        f.write("number\tid\tvideo_time\tdate_time\tduration_s\tversion\tgrade\tstatus\tclips\n")
        for sc, t0, status in rows:
            f.write(f"{sc.number}\t{sc.sid}\t{fmt_t(t0)}\t{sc.start:%Y-%m-%d %H:%M:%S}\t{sc.dur:.1f}\t{sc.version}\t"
                    f"{'g%s c%s' % (sc.grade[0], sc.grade[1]) if sc.grade else ''}\t{status}\t"
                    f"{'; '.join(c.path.name for c, _, _ in sc.segs)}\n")
    print(f"debug video: {mp4}  ({fmt_t(t)}, {mp4.stat().st_size / 1e6:.0f} MB)\nindex: {tsv}")


def curate(cmd, args, note, all_scenes, name, trim_start=None, trim_end=None):
    """exclude, include, tag, untag, marks; numbers refer to the full plan."""
    cur = load_curation(name)
    by_num = {sc.number: sc for sc in all_scenes}
    if cmd == "marks":
        print(f"{name}: excluded {len(cur['exclude'])}, trimmed {len(cur['trim'])}, tags: "
              + (", ".join(f"{t} ({len(v)})" for t, v in cur["tags"].items()) or "none"))
        for sc in all_scenes:
            t_ = cur["trim"].get(sc.sid)
            if t_:
                sc.trim = (t_.get("start", 0) or 0, t_.get("end", 0) or 0)
            st = scene_status(sc)
            if st:
                note_ = cur["exclude"].get(sc.sid) or next((v[sc.sid] for v in cur["tags"].values() if sc.sid in v), "")
                print(f"  #{sc.number:03d} {sc.start:%Y-%m-%d %H:%M:%S}  {st}  {note_}")
        return
    tag = None
    if cmd in ("trim", "untrim") and False:
        pass
    if cmd in ("tag", "untag"):
        if not args:
            sys.exit(f"usage: {cmd} <tagname> <scene numbers...>")
        tag, args = args[0].lower(), args[1:]
    try:
        nums = [int(x) for x in args]
    except ValueError:
        sys.exit("scene numbers must be integers (see `plan` or the debug video)")
    if not nums:
        sys.exit("no scene numbers given")
    bad = [n for n in nums if n not in by_num]
    if bad:
        sys.exit(f"unknown scene number(s) {bad}; valid: 1..{len(all_scenes)}")
    for n in nums:
        sc = by_num[n]
        if cmd == "exclude":
            cur["exclude"][sc.sid] = note
        elif cmd == "include":
            cur["exclude"].pop(sc.sid, None)
        elif cmd == "tag":
            cur["tags"].setdefault(tag, {})[sc.sid] = note
        elif cmd == "trim":
            if trim_start is None and trim_end is None:
                sys.exit("trim needs --start SECONDS and/or --end SECONDS")
            t = cur["trim"].setdefault(sc.sid, {})
            if trim_start is not None:
                t["start"] = trim_start
            if trim_end is not None:
                t["end"] = trim_end
            if note:
                t["note"] = note
        elif cmd == "untrim":
            cur["trim"].pop(sc.sid, None)
        elif cmd == "untag":
            cur["tags"].get(tag, {}).pop(sc.sid, None)
            if tag in cur["tags"] and not cur["tags"][tag]:
                del cur["tags"][tag]
        print(f"  {cmd} #{n:03d} {sc.start:%Y-%m-%d %H:%M:%S} ({sc.sid})")
    save_curation(name, cur)
    print(f"saved {curation_path(name)}")


def clean_work(cfg, name, parts, scenes, work, go):
    """Delete cached segments the current settings no longer reference, plus mix files."""
    vw, vh = cfg["video"]["width"], cfg["video"]["height"]
    seg_dir = work / ("seg" if (vw, vh) == (2560, 1440) else f"seg_{vw}x{vh}")
    keep = set()
    for sc in scenes:
        keep.add(f"scene_{scene_key(cfg, sc)}.mkv")
    for pi, psc in enumerate(parts, 1):
        png = seg_dir / f"intro_{pi:02d}_{h8(intro_lines(cfg, name, pi, len(parts)), cfg['text'], cfg['intro'])}"
        keep |= {png.name + ".mkv", png.name + ".png"}
        o_png, o_mkv, _ = outro_spec(cfg, seg_dir)
        keep |= {o_png.name, o_mkv.name}
        for si, sc in enumerate(psc):
            c_png, c_mkv, _, _, _ = card_spec(cfg, seg_dir, sc, sc.new_game or si == 0)
            keep |= {c_png.name, c_mkv.name}
    total = n = 0
    for f in sorted(seg_dir.glob("*")) if seg_dir.exists() else []:
        if f.name not in keep and f.is_file():
            total += f.stat().st_size
            n += 1
            if go:
                f.unlink()
    for f in work.glob("mix_*.flac"):
        total += f.stat().st_size; n += 1
        if go:
            f.unlink()
    print(f"{'deleted' if go else 'would delete'} {n} stale file(s), {total / 1e9:.2f} GB"
          + ("" if go else "   (add --go to delete)"))


# --- main ---
def load_clips(src, cache):
    clips = []
    for f in sorted(src.glob("*.mp4")):
        ts = parse_ts(f.name)
        if not ts:
            print(f"skip (no timestamp): {f.name}")
            continue
        i = probe(f, cache)
        clips.append(Clip(f, ts, i["dur"], i["w"], i["h"], i["has_audio"], f.stat().st_size))
    clips.sort(key=lambda c: (c.ts, c.path.name))
    return clips


def split_parts(scenes, cfg):
    o = cfg["output"]
    intro_s, card_s = cfg["intro"]["duration_s"], cfg["transition"]["card_s"]
    parts, cur, dur, size = [], [], intro_s, 0.0
    for sc in scenes:
        sz = sum(c.size * (t1 - t0) / c.dur for c, t0, t1 in sc.segs) * (1.8 if cfg["video"]["height"] > 1440 else 1.0)
        add = sc.dur + card_s
        if cur and (dur + add > o["max_hours"] * 3600 or size + sz > o["max_gb"] * 1e9):
            parts.append(cur); cur, dur, size = [], intro_s, 0.0
        cur.append(sc); dur += add; size += sz
    if cur:
        parts.append(cur)
    return parts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("stage", choices=["plan", "segments", "mix", "thumb", "clean-work", "debug", "exclude", "include", "tag", "untag", "trim", "untrim", "marks", "all"])
    ap.add_argument("args", nargs="*", help="exclude/include: scene numbers; tag/untag: tagname then scene numbers")
    ap.add_argument("--note", default="", help="note stored with exclude/tag/trim")
    ap.add_argument("--start", type=float, help="trim: seconds to cut from the START of the scene(s)")
    ap.add_argument("--end", type=float, help="trim: seconds to cut from the END of the scene(s)")
    ap.add_argument("--no-music", action="store_true", help="mix with original game gain, no music")
    ap.add_argument("--music-dir", help="override [paths].music_dir")
    ap.add_argument("--out", help="override [paths].output_root")
    ap.add_argument("--only", action="append",
                    help="restrict music to files whose name contains this text (repeatable)")
    ap.add_argument("--profile", help="named settings overlay from [profiles.<name>] in config.toml (e.g. alt, alt4k); "
                    "output gets the suffix ' [<name>]' and is not tracked in manifest.json")
    ap.add_argument("--saturation", type=float, help="override [grade].saturation (for A/B comparisons)")
    ap.add_argument("--suffix", default="", help="append to output file names, e.g. ' [sat 1.40]'; "
                    "suffixed runs are not written to manifest.json")
    ap.add_argument("--go", action="store_true", help="clean-work: really delete (default: dry run)")
    ap.add_argument("--limit", type=int, help="only the first N scenes (quick test)")
    a = ap.parse_args()

    cfg = load_cfg()
    if a.music_dir:
        cfg["paths"]["music_dir"] = a.music_dir
    if a.out:
        cfg["paths"]["output_root"] = a.out
    if a.profile:
        prof = cfg.get("profiles", {}).get(a.profile)
        if prof is None:
            sys.exit(f"unknown profile '{a.profile}'; defined: {', '.join(cfg.get('profiles', {})) or 'none'}")
        for sec, vals in prof.items():
            cfg[sec].update(vals)
        a.suffix = a.suffix or f" [{a.profile}]"
    if a.saturation:
        cfg["grade"]["saturation"] = a.saturation
    cfg["_suffix"] = a.suffix
    versions = json.loads((ROOT / "data/hunt_versions.json").read_text())["versions"]
    src = Path(a.dir).expanduser().resolve()
    name = src.name
    work = P(cfg["paths"]["work_root"]) / name
    work.mkdir(parents=True, exist_ok=True)
    cpath = work / "cache.json"
    cache = json.loads(cpath.read_text()) if cpath.exists() else {}
    cache.setdefault("probe", {}); cache.setdefault("loud", {})

    clips = load_clips(src, cache)
    if not clips:
        sys.exit("no clips")
    all_scenes = build_scenes(clips, cfg, cache, versions)       # FULL plan: stable numbers
    cur = load_curation(name)
    for sc in all_scenes:
        sc.excluded = sc.sid in cur["exclude"]
        sc.tags = sorted(t for t, v in cur["tags"].items() if sc.sid in v)
    cpath.write_text(json.dumps(cache))
    if a.stage in ("exclude", "include", "tag", "untag", "trim", "untrim", "marks"):
        curate(a.stage, a.args, a.note, all_scenes, name, a.start, a.end)
        return
    for sc in all_scenes:
        t = cur["trim"].get(sc.sid)
        if t and (t.get("start") or t.get("end")):
            apply_trim(sc, t.get("start", 0.0) or 0.0, t.get("end", 0.0) or 0.0)
    scenes = [sc for sc in all_scenes if not sc.excluded]         # what gets built
    mark_games(scenes, cfg)                                        # same-game logic among the kept scenes
    if a.limit:
        scenes = scenes[:a.limit]
    parts = split_parts(scenes, cfg)

    for sc in all_scenes:
        sc.grade = grade_params(cfg, *scene_stats(sc, cache))
    cpath.write_text(json.dumps(cache))
    ndrop = len(clips) - sum(len(s.segs) for s in all_scenes)
    nex = len(all_scenes) - len([sc for sc in all_scenes if not sc.excluded])
    print(f"{name}: {len(clips)} clips -> {len(all_scenes)} scenes"
          f"{f', {nex} excluded' if nex else ''}, {len(parts)} part(s)"
          f"{f' ({ndrop} fully-contained dropped)' if ndrop else ''}")
    for sc in all_scenes:
        flag = "  [EXCLUDED]" if sc.excluded else ("  NEW GAME" if sc.new_game else "  same game")
        tag = (f"  #{sc.number:03d} {sc.start:%Y-%m-%d %H:%M:%S}  v{sc.version:<6} {sc.dur:6.1f}s  "
               f"{len(sc.segs)} clip(s){flag}"
               + (f"  grade g{sc.grade[0]} c{sc.grade[1]}" if sc.grade else "")
               + (f"  tags: {','.join(sc.tags)}" if sc.tags else "")
               + (f"  TRIM {scene_status(sc).split('TRIM ')[1]}" if sc.trim else ""))
        print(tag)
        for o in sc.overlaps:
            print("       ", o)
    if a.stage == "plan":
        return
    if a.stage == "debug":
        build_debug(cfg, name, all_scenes, work, P(cfg["paths"]["output_root"]))
        return
    if a.stage == "clean-work":
        clean_work(cfg, name, parts, scenes, work, a.go)
        return

    vw, vh = cfg["video"]["width"], cfg["video"]["height"]
    seg_dir = work / ("seg" if (vw, vh) == (2560, 1440) else f"seg_{vw}x{vh}")   # caches never mix resolutions
    seg_dir.mkdir(exist_ok=True)
    F, CARD, tf = cfg["transition"]["fade_s"], cfg["transition"]["card_s"], cfg["transition"]["card_text_fade_s"]
    I = cfg["intro"]
    W = cfg["video"]["width"]
    nparts = len(parts)
    index = []   # per part: list of (file, label|None)

    if a.stage in ("segments", "all"):
        total = sum(len(p) for p in parts)
        n = 0
        for pi, psc in enumerate(parts, 1):
            lines = intro_lines(cfg, name, pi, nparts)
            png = seg_dir / f"intro_{pi:02d}_{h8(lines, cfg['text'], cfg['intro'])}.png"
            if not png.exists():
                make_card(cfg, png, lines, accent_line=W * 0.12)
            render_card(cfg, png, png.with_suffix(".mkv"), I["duration_s"], I["fade_in_s"], I["fade_out_s"])
            for si, sc in enumerate(psc):
                n += 1
                cpng, cmkv, clines, cdur, ctf = card_spec(cfg, seg_dir, sc, sc.new_game or si == 0)
                if not cpng.exists():
                    make_card(cfg, cpng, clines)
                render_card(cfg, cpng, cmkv, cdur, ctf, ctf)
                key = scene_key(cfg, sc)
                out = seg_dir / f"scene_{key}.mkv"
                print(f"[{n}/{total}] {sc.start:%Y-%m-%d %H:%M} ({sc.dur:.1f}s)", flush=True)
                render_scene(cfg, sc, out)
            opng, omkv, olines = outro_spec(cfg, seg_dir)
            if not opng.exists():
                make_card(cfg, opng, olines, accent_line=W * 0.12)
            O = cfg["outro"]
            render_card(cfg, opng, omkv, O["duration_s"], O["fade_in_s"], O["fade_out_s"])

    if a.stage == "thumb":
        out_root = P(cfg["paths"]["output_root"]) / name
        for pi, psc in enumerate(parts, 1):
            jpg = out_root / f"{part_base(name, pi, psc)}{cfg['_suffix']}.thumbnail.jpg"
            clip, t = make_thumbnail(cfg, name, pi, len(parts), psc, jpg, work)
            print(f"thumbnail -> {jpg} (frame from {clip.path.name} @ {t:.1f}s)")

    if a.stage in ("mix", "all"):
        mix_parts(cfg, name, parts, work, seg_dir, a.no_music, cache, cpath, clips, a.only, all_scenes)


def song_display(credit, track):
    """'Artist \u00b7 Title' for the songs card."""
    if isinstance(credit, dict) and credit.get("display"):
        return credit["display"]
    line = credit if isinstance(credit, str) else (credit or {}).get("line", "")
    m = re.search(r"^Song:\s*(.+?)\s*$", line, re.M)
    sname = re.sub(r"\s*\[NCS Release\]", "", m.group(1)) if m else track.stem
    return sname.replace(" - ", " \u00b7 ", 1)


def load_teammates(dates, order="alphabetical", dirname=None):
    """Names from data/teammates.json, each with an optional from/to period.
    Listed when a scene date of the video falls inside the period; no period = always."""
    p = ROOT / "data/teammates.json"
    if not p.exists():
        return []
    out = []
    for t in json.loads(p.read_text()).get("teammates", []):
        lo = dt.date.fromisoformat(t["from"]) if t.get("from") else dt.date.min
        hi = dt.date.fromisoformat(t["to"]) if t.get("to") else dt.date.max
        if t.get("dirs") and dirname not in t["dirs"]:      # optional: only for these directories
            continue
        if any(lo <= d <= hi for d in dates) and t["name"] not in out:
            out.append(t["name"])
    return sorted(out, key=str.casefold) if order == "alphabetical" else out


def songs_card_s(cfg, n):
    O = cfg["outro"]
    return min(O["songs_max_s"], O["songs_base_s"] + O["songs_per_track_s"] * n)


def make_songs_card(cfg, path, entries, header="MUSIC"):
    """Header + one line per entry; two columns when there are many."""
    W, H = cfg["video"]["width"], cfg["video"]["height"]
    O, tcfg = cfg["outro"], cfg["text"]
    k = W / 2560
    cap = O["songs_max_listed"]
    shown = entries[:cap]
    extra = len(entries) - len(shown)
    if extra > 0:
        shown.append(f"+ {extra} MORE  \u00b7  SEE DESCRIPTION")
    cols = 2 if len(shown) > 8 else 1
    per = -(-len(shown) // cols)
    colw = W * (0.44 if cols == 2 else 0.8)
    fpath = str(ROOT / tcfg["font"])
    size = int(round(k * (84 if len(shown) <= 3 else 64 if len(shown) <= 6 else 52 if len(shown) <= 12 else 42)))
    trk = 0.12
    while size > int(20 * k):
        font = ImageFont.truetype(fpath, size)
        if max(tracked_width(e.upper(), font, size * trk) for e in shown) <= colw:
            break
        size -= 2
    font = ImageFont.truetype(fpath, size)
    hsize = int(round(tcfg["version_size"] * k))
    hfont = ImageFont.truetype(fpath, hsize)
    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    rowh = size * 1.45
    block = hsize + hsize * 0.9 + per * rowh
    y0 = (H - block) / 2
    draw_tracked(d, header, hfont, W / 2, y0 + hsize * 0.82, hsize * tcfg["version_tracking"],
                 tcfg["version_color"])
    y1 = y0 + hsize + hsize * 0.9
    colsets = [shown[c * per:(c + 1) * per] for c in range(cols)]
    widths = [max(tracked_width(e.upper(), font, size * trk) for e in cs) for cs in colsets]
    gap = max(size * 3, W * 0.06)                       # space between the columns
    x0 = (W - (sum(widths) + gap * (cols - 1))) / 2     # the whole block of columns is centred on the frame
    centers, x = [], x0
    for wd in widths:
        centers.append(x + wd / 2)
        x += wd + gap
    for i, e in enumerate(shown):
        col, row = divmod(i, per)
        draw_tracked(d, e.upper(), font, centers[col], y1 + row * rowh + size * 0.82, size * trk, "#FFFFFF")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def music_tracks(cfg, only=None):
    md = P(cfg["paths"]["music_dir"])
    tr = sorted(p for p in md.rglob("*")
                if p.suffix.lower() in MUSIC_EXT
                and not any(part.startswith("_") for part in p.relative_to(md).parts)) if md.exists() else []
    if only:
        tr = [p for p in tr if any(o.lower() in p.name.lower() for o in only)]
    return tr


def game_ref_lufs(clips, cache, cpath):
    vals = []
    for c in clips:
        k = f"{c.path}|{c.size}"
        if k not in cache["loud"]:
            cache["loud"][k] = loudness_lufs(c.path)
            cpath.write_text(json.dumps(cache))
        if cache["loud"][k] is not None and cache["loud"][k] > -70:
            vals.append(cache["loud"][k])
    return float(np.mean(vals))


def music_bed(cfg, tracks, seed, need_s, target_lufs, work):
    A = cfg["audio"]
    fade = A["music_fade_s"]
    mdir = work / "music"
    mdir.mkdir(exist_ok=True)
    order = list(tracks)
    random.Random(seed).shuffle(order)
    order = order[:A.get("music_max_unique", len(order))]   # keeps the credit block short
    files, total, i, starts = [], 0.0, 0, []
    while total < need_s + fade:
        t = order[i % len(order)]
        i += 1
        dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                         "-of", "csv=p=0", t]).stdout.strip())
        out = mdir / f"{h8(t, t.stat().st_mtime_ns, round(target_lufs, 1), fade)}.wav"
        if not out.exists():
            run(["ffmpeg", "-y", "-v", "error", "-i", t, "-vn", "-af",
                 f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=7,aresample=48000,"
                 f"afade=t=in:st=0:d={fade},afade=t=out:st={dur - fade:.3f}:d={fade}",
                 "-ac", "2", "-ar", "48000", out])
        files.append(out); starts.append((t, total)); total += dur
    lst = work / f"music_{h8(seed)}.txt"
    lst.write_text("".join(f"file '{f}'\n" for f in files))
    return lst, starts


def build_description(cfg, name, psc, chapters, team, used, credits, t_outro=None, total=None):
    """YouTube description; over 5000 bytes, chapters coarsen from game to day to month.
    chapters = [(seconds, first Scene of a game)], listed as Intro, games, Outro.
    Every chapter must last >= 10 s, so the first game starts at 0:10 and Outro needs >= 10 s."""
    limit = cfg["publish"]["description_max_bytes"]
    head = [f"{weapon_display(name)} - Hunt: Showdown", ""]
    vs = sorted({sc.version for sc in psc if sc.version}, key=lambda v: [int(x) for x in v.split(".")])
    tail = []
    if vs:
        tail += ["", "Game versions in this video: " + ", ".join(vs)]
    if team:
        tail += ["", "Played with: " + ", ".join(team)]
    groups = {}                      # credits grouped by license footer
    for u in used:
        c = credits.get(u.name)
        if not c:
            continue
        line = c if isinstance(c, str) else c["line"]
        foot = tuple(c.get("footer", [])) if isinstance(c, dict) else ()
        g = groups.setdefault(foot, [])
        if line and line not in g:
            g.append(line)
    if groups:
        tail += ["", "Music:"]
        for foot, lines_ in groups.items():
            for ln_ in lines_:
                tail += [ln_] + ([""] if "\n" in ln_ else [])
            if foot:
                tail += list(foot) + [""]
        while tail and tail[-1] == "":
            tail.pop()

    def chap(gran):
        out, last, vers = [], None, []
        for t, sc in chapters:
            key = {"game": id(sc), "day": sc.start.date(), "month": (sc.start.year, sc.start.month)}[gran]
            if key != last:
                out.append([t, sc, []])
                last = key
            if sc.version and sc.version not in out[-1][2]:
                out[-1][2].append(sc.version)
        lines = ["0:00 Intro"]
        out[0][0] = max(out[0][0], cfg["publish"]["min_chapter_s"])
        for t, sc, v in out:
            lab = short_date(sc.start) if gran != "month" else f"{MONTHS[sc.start.month - 1].title()} {sc.start.year}"
            if v:
                lab += f" \u00b7 Update {'/'.join(v)}"
            lines.append(f"{fmt_t(t)} {lab}")
        if t_outro is not None and total is not None and total - t_outro >= cfg["publish"]["min_chapter_s"] + 0.5:
            lines.append(f"{fmt_t(t_outro)} Outro")
        return lines

    for gran in ("game", "day", "month"):
        text = "\n".join(head + chap(gran) + tail) + "\n"
        if len(text.encode()) <= limit:
            return text, gran
    return text, "month"


def mix_parts(cfg, name, parts, work, seg_dir, no_music, cache, cpath, clips, only=None, all_scenes=None):
    A, F, CARD, tf = cfg["audio"], cfg["transition"]["fade_s"], cfg["transition"]["card_s"], cfg["transition"]["card_text_fade_s"]
    out_root = P(cfg["paths"]["output_root"]) / name
    out_root.mkdir(parents=True, exist_ok=True)
    manifest_p = P(cfg["paths"]["output_root"]) / "manifest.json"
    manifest = json.loads(manifest_p.read_text()) if manifest_p.exists() else {}
    tracks = [] if no_music else music_tracks(cfg, only)
    credits = {}
    cp = P(cfg["paths"]["music_dir"]) / "credits.json"
    if cp.exists():
        credits = json.loads(cp.read_text())
    if not no_music and not tracks:
        sys.exit(f"no music found in {cfg['paths']['music_dir']} - add tracks or pass --no-music")
    ref = None if no_music else game_ref_lufs(clips, cache, cpath)
    if ref is not None:
        print(f"game reference loudness: {ref:.1f} LUFS -> music target {ref + A['music_offset_db']:.1f} LUFS")

    for pi, psc in enumerate(parts, 1):
        # sequence of files + chapters
        lines = intro_lines(cfg, name, pi, len(parts))
        intro = next(seg_dir.glob(f"intro_{pi:02d}_{h8(lines, cfg['text'], cfg['intro'])}.mkv"))
        seq, chapters, t = [intro], [], vdur(intro)
        for si, sc in enumerate(psc):
            show = sc.new_game or si == 0
            _, card, _, _, _ = card_spec(cfg, seg_dir, sc, show)
            key = scene_key(cfg, sc)
            scene = seg_dir / f"scene_{key}.mkv"
            for f in (card, scene):
                if not f.exists():
                    sys.exit(f"missing segment {f.name} - run the 'segments' stage first")
            if show:   # one chapter per game
                chapters.append((t, sc))
            seq += [card, scene]
            t += vdur(card) + vdur(scene)
        t_outro = t        # outro cards start here (chapter 'Outro')
        O = cfg["outro"]
        team = load_teammates([sc.start.date() for sc in psc], O["teammates_sort"], name)
        if team:
            tcd = songs_card_s(cfg, len(team))
            tpng = seg_dir / f"team_{h8(team, cfg['text'], O['teammates_header'], LAYOUT_REV)}.png"
            tmkv = tpng.with_suffix(f".{h8(tcd, cfg['video'])}.mkv")
            if not tpng.exists():
                make_songs_card(cfg, tpng, team, header=O["teammates_header"])
            render_card(cfg, tpng, tmkv, tcd, O["songs_fade_s"], O["songs_fade_s"])
            seq.append(tmkv)
            t += vdur(tmkv)
        D_base = t
        _, thanks, _ = outro_spec(cfg, seg_dir)
        if not thanks.exists():
            sys.exit("missing outro segment - run the 'segments' stage first")
        thanks_d = vdur(thanks)
        used, bed = [], None
        if not no_music:
            # pick the audible songs; the card length depends on their count,
            # and the card extends the video, so iterate until stable
            bed, starts = music_bed(cfg, tracks, f"{name}-{pi}", D_base + 90, ref + A["music_offset_db"], work)

            def audible(Dv):
                seen = []
                for tr, st in starts:
                    if st < Dv - 3.0 and tr not in seen:
                        seen.append(tr)
                return seen

            used = audible(D_base)
            for _ in range(6):
                new = audible(D_base + songs_card_s(cfg, len(used)) + thanks_d)
                if new == used:
                    break
                used = new
            entries = [song_display(credits.get(u.name), u) for u in used]
            cd = songs_card_s(cfg, len(used))
            spng = seg_dir / f"songs_{h8(entries, cfg['text'], O, LAYOUT_REV)}.png"
            smkv = spng.with_suffix(f".{h8(cd, cfg['video'])}.mkv")
            if not spng.exists():
                make_songs_card(cfg, spng, entries)
            render_card(cfg, spng, smkv, cd, O["songs_fade_s"], O["songs_fade_s"])
            seq.append(smkv)
            t += vdur(smkv)
        seq.append(thanks)
        t += thanks_d
        # chapters need 0:00 first and >= 10 s each:
        # the first game's chapter starts at 0:00
        D = t
        want = (cfg["video"]["width"], cfg["video"]["height"])
        for f_ in seq:                       # never mix segments of different resolutions
            r_ = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                      "-of", "csv=p=0", f_]).stdout.strip().split(",")
            if (int(r_[0]), int(r_[1])) != want:
                sys.exit(f"{f_.name} is {r_[0]}x{r_[1]}, expected {want[0]}x{want[1]} - stale cache; "
                         "run `segments` again (or `clean-work`)")
        base = part_base(name, pi, psc) + cfg["_suffix"]
        mp4 = out_root / f"{base}.mp4"
        lst = work / f"concat_{pi:02d}.txt"
        lst.write_text("".join(f"file '{f}'\n" for f in seq))

        if no_music:
            fc = "[0:a]anull[aout]"
            inputs = ["-f", "concat", "-safe", "0", "-i", lst]
        else:
            inputs = ["-f", "concat", "-safe", "0", "-i", lst, "-f", "concat", "-safe", "0", "-i", bed]
            fm = A["music_fade_s"]
            fc = (f"[0:a]volume={A['game_gain_db']}dB,asplit=2[g1][g2];"
                  f"[1:a]atrim=0:{D:.3f},afade=t=in:st=0:d={fm},afade=t=out:st={D - fm * 1.5:.3f}:d={fm * 1.5}[m];"
                  f"[m][g2]sidechaincompress=threshold={A['duck_threshold']}:ratio={A['duck_ratio']}:"
                  f"attack={A['duck_attack_ms']}:release={A['duck_release_ms']}[md];"
                  f"[g1][md]amix=inputs=2:duration=first:normalize=0[aout]")
        print(f"mixing part {pi}/{len(parts)} -> {mp4.name} ({fmt_t(D)})", flush=True)
        # pass 1: mix the audio to flac
        mixf = work / f"mix_{pi:02d}.flac"
        run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", fc, "-map", "[aout]",
             "-t", f"{D:.3f}", "-c:a", "flac", mixf])
        # pass 2: measure, then normalize loudness linearly
        tgt = A["final_lufs"]
        m = run(["ffmpeg", "-nostats", "-i", mixf, "-af",
                 f"loudnorm=I={tgt}:TP=-1.5:LRA=20:print_format=json", "-f", "null", "-"])
        j, _ = json.JSONDecoder().raw_decode(m.stderr[m.stderr.rindex("{"):])
        ln = (f"loudnorm=I={tgt}:TP=-2.0:LRA=20:measured_I={j['input_i']}:measured_TP={j['input_tp']}:"
              f"measured_LRA={j['input_lra']}:measured_thresh={j['input_thresh']}:"
              f"offset={j['target_offset']}:linear=true,aresample=48000,alimiter=limit={A['limiter']}:level=disabled")
        print(f"  mix loudness {j['input_i']} LUFS -> {tgt} LUFS", flush=True)
        tmp = mp4.with_suffix(".part.mp4")
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-i", mixf,
             "-af", ln, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
             "-b:a", A["aac_bitrate"], "-t", f"{D:.3f}", "-movflags", "+faststart", "-f", "mp4", tmp])
        tmp.rename(mp4)

        desc_text, gran = build_description(cfg, name, psc, chapters, team, used, credits, t_outro, D)
        if gran != "game":
            print(f"  note: description too long for YouTube (5000 B) -> chapters per {gran}")
        mp4.with_suffix(".description.txt").write_text(desc_text)
        if cfg["_suffix"]:      # A/B variant: do not track in the manifest
            print(f"  -> {mp4}")
            jpg = out_root / f"{base}.thumbnail.jpg"
            make_thumbnail(cfg, name, pi, len(parts), psc, jpg, work)
            continue
        key_ = f"{name}/{mp4.name}"
        prev = manifest.get(key_, {})       # keep the upload record on re-mix
        manifest[key_] = {**prev,
            "scenes": len(psc), "duration_s": round(D),
            "sources": [str(c.path) for sc in psc for c, _, _ in sc.segs],
            "dropped": [str(c.path) for sc in psc for c, _ in sc.members
                        if c.path not in {x[0].path for x in sc.segs}],   # fully overlapped, content is in the video
            "scene_clips": {sc.sid: [str(c.path) for c, _ in sc.members] for sc in (all_scenes or [])},
            "excluded": [str(c.path) for sc in (all_scenes or []) if sc.excluded for c, _ in sc.members],
            "music": [u.name for u in used], "uploaded": prev.get("uploaded", False)}
        manifest_p.write_text(json.dumps(manifest, indent=1))
        print(f"  -> {mp4}")
        jpg = out_root / f"{base}.thumbnail.jpg"
        clip_, t_ = make_thumbnail(cfg, name, pi, len(parts), psc, jpg, work)
        print(f"  -> {jpg} (frame from {clip_.path.name} @ {t_:.1f}s)")


if __name__ == "__main__":
    main()
