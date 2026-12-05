#!/usr/bin/env python3
"""Import hand-downloaded music (e.g. from ncs.io) into music/<source>/ and credits.json.

Reads audio files and zips from a download folder (default ~/Downloads, last --hours),
stores the credit text shipped with each download verbatim and never deletes originals.
Audio without a credit text is imported but reported as NO CREDIT.

  import_music.py [--src ~/Downloads] [--source ncs] [--hours 6] [--dry-run]
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AUDIO = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".wav"}


def tags(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags=title,artist",
                        "-of", "json", str(p)], capture_output=True, text=True)
    t = json.loads(r.stdout or "{}").get("format", {}).get("tags", {}) or {}
    t = {k.lower(): v for k, v in t.items()}
    return t.get("title"), t.get("artist")


def credit_from(text):
    text = text.strip().replace("\r", "")
    return text if text else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="~/Downloads")
    ap.add_argument("--source", default="ncs", help="subfolder name under music/")
    ap.add_argument("--hours", type=float, default=6)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    src = Path(a.src).expanduser()
    dest = ROOT / "music" / a.source
    cp = ROOT / "music" / "credits.json"
    credits = json.loads(cp.read_text()) if cp.exists() else {}
    cutoff = time.time() - a.hours * 3600

    items = [p for p in src.iterdir()
             if p.is_file() and p.stat().st_mtime >= cutoff and p.suffix.lower() in AUDIO | {".zip"}]
    if not items:
        sys.exit(f"nothing new in {src} (last {a.hours} h)")

    imported = nocredit = 0
    with tempfile.TemporaryDirectory() as tmp:
        work = []                      # (audio path, credit text|None)
        for p in sorted(items):
            if p.suffix.lower() == ".zip":
                d = Path(tmp) / p.stem
                with zipfile.ZipFile(p) as z:
                    # zip-slip safe extraction
                    for m in z.namelist():
                        t = (d / m).resolve()
                        if not str(t).startswith(str(d.resolve())):
                            sys.exit(f"unsafe path in {p.name}: {m}")
                    z.extractall(d)
                files = [f for f in d.rglob("*") if f.is_file()]
                txts = [f for f in files if f.suffix.lower() in (".txt", ".md")]
                ctext = None
                for f in txts:
                    t = f.read_text(errors="replace")
                    if "NoCopyrightSounds" in t or "Music provided" in t or len(txts) == 1:
                        ctext = credit_from(t); break
                for f in files:
                    if f.suffix.lower() in AUDIO:
                        work.append((f, ctext))
            else:
                sib = [p.with_name(p.stem + "-credit.txt"), p.with_suffix(".txt"), p.with_name(p.stem + " credit.txt")]
                ctext = next((credit_from(s.read_text(errors="replace")) for s in sib if s.exists()), None)
                work.append((p, ctext))

        for f, ctext in work:
            title, artist = tags(f)
            name = f.name
            if not a.dry_run:
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest / name)
            if ctext:
                m = re.search(r"^Song:\s*(.+?)\s*$", ctext, re.M)
                disp = (re.sub(r"\s*\[NCS Release\]", "", m.group(1)).replace(" - ", " \u00b7 ", 1)
                        if m else f"{artist} \u00b7 {title}")
                entry = {"line": ctext, "display": disp, "license": "NCS creator licence",
                         "source": a.source, "title": title, "artist": artist}
                imported += 1
            else:
                entry = {"line": "", "license": "UNKNOWN", "source": a.source,
                         "title": title, "artist": artist, "todo": "paste credit text"}
                nocredit += 1
            tag = "ok       " if ctext else "NO CREDIT"
            print(f"{tag} {name}  ({artist} - {title})")
            if not a.dry_run:
                credits[name] = entry

    if not a.dry_run:
        cp.write_text(json.dumps(credits, indent=1, ensure_ascii=False))
    print(f"{imported} imported with credit, {nocredit} without credit"
          + (" (dry run)" if a.dry_run else ""))
    if nocredit:
        print("Tracks without credit would be used but print no attribution line -"
              " fix music/credits.json or delete them.")


main()
