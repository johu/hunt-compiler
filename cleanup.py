#!/usr/bin/env python3
"""Free disk space after a directory is published, in two reversible steps.

  cleanup.py plan DIR                         read-only: check preconditions, list what would happen
  cleanup.py stage DIR --confirm DIR [--go]   delete work files, move clips and videos into the hold folder
  cleanup.py restore DIR [--go]               move a held directory back
  cleanup.py purge [--go]                     delete held directories whose hold has expired
  cleanup.py status                           list holds and their expiry

Only files listed in manifest.json are touched. Every video must be uploaded, verified,
public and processed on YouTube, and the source folder may not hold unknown clips.
Description and thumbnail files are kept.
"""
import argparse, datetime as dt, json, os, shutil, sys, time
from pathlib import Path

import upload as up

ROOT = up.ROOT


def P(s):
    return Path(os.path.expanduser(s))


def human(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.1f} {u}"
        n /= 1024


def du(p):
    p = Path(p)
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def youtube_check(entries, scheduled=False):
    """Live check, returns problems. scheduled: a processed private video with a future publishAt passes."""
    yt = up.service()
    ids = [m["youtube_id"] for _, m in entries]
    r = yt.videos().list(part="status,contentDetails,processingDetails", id=",".join(ids)).execute()
    got = {v["id"]: v for v in r.get("items", [])}
    import re
    probs = []
    for key, m in entries:
        v = got.get(m["youtube_id"])
        if not v:
            probs.append(f"{key}: video {m['youtube_id']} not found on YouTube")
            continue
        st, pd = v["status"], v.get("processingDetails", {})
        dur = up.parse_duration(v["contentDetails"]["duration"])
        waiting = scheduled and st.get("privacyStatus") == "private" and st.get("publishAt")
        if st.get("privacyStatus") != "public" and not waiting:
            probs.append(f"{key}: not public yet (privacy={st.get('privacyStatus')}, publishAt={st.get('publishAt')})")
        if pd.get("processingStatus") != "succeeded" or st.get("uploadStatus") != "processed":
            probs.append(f"{key}: not fully processed")
        if dur == 0 or abs(dur - (m.get("duration_s") or dur)) > 3:
            probs.append(f"{key}: duration {dur}s on YouTube vs {m.get('duration_s')}s local")
    return probs


def gather(cfg, d, check=youtube_check):
    """Collect everything about directory d; returns (info dict, problems list)."""
    out_root = P(cfg["paths"]["output_root"])
    clips_root = P(cfg["paths"]["clips_root"])
    manifest = json.loads((out_root / "manifest.json").read_text())
    entries = [(k, m) for k, m in manifest.items() if k.startswith(d + "/")]
    probs = []
    if not entries:
        return None, [f"no manifest entries for '{d}'"]
    for k, m in entries:
        if not m.get("youtube_id"):
            probs.append(f"{k}: never uploaded")
        elif not (m.get("verified") and m.get("uploaded")):
            probs.append(f"{k}: not verified (run upload.py verify)")
    known = {Path(x) for _, m in entries for x in m.get("sources", []) + m.get("dropped", []) + m.get("excluded", [])}
    # tagged clips are protected, never moved or deleted
    cur_p = ROOT / "data/curation" / f"{d}.json"
    tags = json.loads(cur_p.read_text()).get("tags", {}) if cur_p.exists() else {}
    tagged_ids = {sid for v in tags.values() for sid in v}
    scene_clips = {}
    for _, m in entries:
        scene_clips.update(m.get("scene_clips", {}))
    protected = set()
    for sid in tagged_ids:
        if sid not in scene_clips:
            probs.append(f"scene {sid} is tagged for a theme but the manifest has no clip list for it "
                         "(rebuild the directory once, or untag it) - refusing")
        protected |= {Path(x) for x in scene_clips.get(sid, [])}
    src_dir = clips_root / d
    on_disk = set(src_dir.glob("*.mp4")) if src_dir.exists() else set()
    unknown = sorted(on_disk - known)
    if unknown:
        probs.append(f"{len(unknown)} clip(s) in {src_dir} are not in the manifest, e.g. {unknown[0].name} "
                     "(new clips or an unprocessed directory) - refusing")
    missing = sorted(p for p in known if not p.exists())
    sources = sorted(p for p in known if p.exists() and p not in protected)
    kept = sorted(p for p in protected if p.exists())
    comps = [out_root / k for k, _ in entries if (out_root / k).exists()]
    work = P(cfg["paths"]["work_root"]) / d
    if not probs and check:
        probs += check(entries)
    info = dict(dir=d, entries=entries, sources=sources, kept=kept, missing=missing, comps=comps, work=work,
                src_dir=src_dir, bytes_sources=sum(p.stat().st_size for p in sources),
                bytes_comps=sum(p.stat().st_size for p in comps),
                bytes_work=du(work) if work.exists() else 0)
    return info, probs


def show(info, probs, cfg):
    d = info["dir"]
    print(f"{d}: {len(info['sources'])} source clips ({human(info['bytes_sources'])}), "
          f"{len(info['comps'])} compilation(s) ({human(info['bytes_comps'])}), "
          f"work files {human(info['bytes_work'])}")
    if info["kept"]:
        print(f"  KEPT (tagged for a themed compilation, never touched): {len(info['kept'])} clip(s)")
    if info["missing"]:
        print(f"  note: {len(info['missing'])} manifest source(s) already gone")
    total = info["bytes_sources"] + info["bytes_comps"] + info["bytes_work"]
    print(f"  would free {human(total)}: work files deleted now; sources + compilation mp4 held "
          f"{cfg['cleanup']['hold_days']} days, then purgeable")
    print("  kept: description.txt, thumbnail.jpg, manifest entry")
    if probs:
        print("\nNOT READY:")
        for p in probs:
            print("  -", p)
    else:
        print("\nall preconditions met")


def pending_root(cfg):
    pr = P(cfg["cleanup"]["pending_root"])
    return pr


def cmd_stage(cfg, d, confirm, go, check=youtube_check):
    info, probs = gather(cfg, d, check)
    if info is None:
        sys.exit(probs[0])
    show(info, probs, cfg)
    if probs:
        sys.exit(1)
    if not go:
        print("\nDRY RUN. To do it: cleanup.py stage %s --confirm %s --go" % (d, d))
        return
    if confirm != d:
        sys.exit(f"--confirm must equal the directory name ('{d}')")
    pr = pending_root(cfg)
    clips_root = P(cfg["paths"]["clips_root"])
    if os.stat(clips_root).st_dev != os.stat(pr.parent if not pr.exists() else pr).st_dev:
        sys.exit("holding folder is on a different filesystem than the clips (moves would copy) - fix pending_root")
    stamp = dt.date.today().isoformat()
    hold = pr / f"{stamp}_{d}"
    if hold.exists():
        sys.exit(f"{hold} already exists")
    (hold / "sources").mkdir(parents=True)
    (hold / "compilations").mkdir()
    moved = {"sources": [], "compilations": []}
    for f in info["sources"]:
        shutil.move(str(f), hold / "sources" / f.name)
        moved["sources"].append(str(f))
    for f in info["comps"]:
        shutil.move(str(f), hold / "compilations" / f.name)
        moved["compilations"].append(str(f))
    meta = dict(dir=d, staged=stamp,
                delete_after=(dt.date.today() + dt.timedelta(days=cfg["cleanup"]["hold_days"])).isoformat(),
                moved=moved, bytes=info["bytes_sources"] + info["bytes_comps"],
                youtube_ids=[m["youtube_id"] for _, m in info["entries"]])
    (hold / "hold.json").write_text(json.dumps(meta, indent=1))
    freed_work = info["bytes_work"]
    if info["work"].exists():
        shutil.rmtree(info["work"])
    if info["src_dir"].exists() and not any(info["src_dir"].iterdir()):   # only if nothing (e.g. kept clips) is left
        info["src_dir"].rmdir()
    print(f"\nstaged: moved {len(moved['sources'])} clips + {len(moved['compilations'])} compilation(s) to {hold}")
    print(f"deleted work files: {human(freed_work)} freed now")
    print(f"held {human(meta['bytes'])} - purgeable after {meta['delete_after']}")


def held(cfg):
    pr = pending_root(cfg)
    out = []
    if pr.exists():
        for h in sorted(pr.iterdir()):
            if (h / "hold.json").exists():
                out.append((h, json.loads((h / "hold.json").read_text())))
    return out


def cmd_status(cfg):
    hs = held(cfg)
    if not hs:
        print("nothing held")
        return
    today = dt.date.today()
    for h, m in hs:
        left = (dt.date.fromisoformat(m["delete_after"]) - today).days
        print(f"{h.name}: {human(m['bytes'])}  purgeable after {m['delete_after']} "
              f"({'EXPIRED' if left <= 0 else f'{left} days left'})")


def cmd_restore(cfg, d, go):
    hs = [(h, m) for h, m in held(cfg) if m["dir"] == d]
    if not hs:
        sys.exit(f"nothing held for {d}")
    h, m = hs[-1]
    n = 0
    for kind in ("sources", "compilations"):
        for orig in m["moved"][kind]:
            src = h / kind / Path(orig).name
            if not src.exists():
                continue
            print(f"{'would restore' if not go else 'restoring'} {src.name} -> {orig}")
            if go:
                Path(orig).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), orig)
            n += 1
    if go:
        shutil.rmtree(h)
        print(f"restored {n} files; hold folder removed")
    else:
        print(f"DRY RUN ({n} files); add --go")


def cmd_purge(cfg, go):
    pr = pending_root(cfg).resolve()
    today = dt.date.today()
    todo = []
    for h, m in held(cfg):
        if dt.date.fromisoformat(m["delete_after"]) <= today:
            todo.append((h, m))
        else:
            print(f"keep {h.name}: {m['delete_after']}")
    if not todo:
        print("nothing expired")
        return
    for h, m in todo:
        real = h.resolve()
        if pr not in real.parents:
            sys.exit(f"refusing: {real} is not inside {pr}")
        print(f"{'DELETE' if go else 'would delete'} {h.name} ({human(du(h))}, expired {m['delete_after']})")
        if go:
            shutil.rmtree(real)
    if not go:
        print("\nDRY RUN; add --go to delete permanently")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "stage", "restore", "purge", "status"])
    ap.add_argument("dir", nargs="?")
    ap.add_argument("--confirm")
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--scheduled", action="store_true",
                    help="accept processed videos that are private but scheduled to go public")
    a = ap.parse_args()
    check = lambda entries: youtube_check(entries, a.scheduled)
    cfg = up.load_cfg()
    if a.cmd in ("plan", "stage", "restore") and not a.dir:
        sys.exit("directory name required")
    if a.cmd == "plan":
        info, probs = gather(cfg, a.dir, check)
        if info is None:
            sys.exit(probs[0])
        show(info, probs, cfg)
    elif a.cmd == "stage":
        cmd_stage(cfg, a.dir, a.confirm, a.go, check)
    elif a.cmd == "restore":
        cmd_restore(cfg, a.dir, a.go)
    elif a.cmd == "purge":
        cmd_purge(cfg, a.go)
    else:
        cmd_status(cfg)


if __name__ == "__main__":
    main()
