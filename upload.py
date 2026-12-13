#!/usr/bin/env python3
"""Upload compilations to YouTube as private videos with a scheduled release.

  upload.py auth                 one-time Google sign-in, stores a token
  upload.py plan                 read-only preview of titles, schedule and checks
  upload.py upload [--only DIR] [--limit N] [--publish-at 'YYYY-MM-DD HH:MM'] [--max-mbit N] [--go]
                                 upload, set thumbnail, add to the playlist (dry run without --go)
  upload.py upload --reupload --only DIR [--publish-at 'YYYY-MM-DD HH:MM'] [--go]
                                 upload a new copy of a video, the old one stays
  upload.py update-description [--only DIR] [--go]
                                 push the local description to the live video
  upload.py reschedule --only DIR --publish-at 'YYYY-MM-DD HH:MM' [--go]
                                 move the release of a video that is still private
  upload.py verify               check processing and duration, then mark uploaded

Credentials live in ~/.config/hunt-compiler/, settings in [publish] of config.toml.
"""
import argparse, datetime as dt, json, os, sys, time, tomllib
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CONF_DIR = Path.home() / ".config/hunt-compiler"
SECRET = CONF_DIR / "client_secret.json"
TOKEN = CONF_DIR / "token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube"]


def P(s):
    return Path(os.path.expanduser(s))


def load_cfg():
    with open(ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)


# --- plan ---
def build_plan(cfg):
    """One entry per pending video: title, description, thumbnail, publish time."""
    out_root = P(cfg["paths"]["output_root"])
    mp = out_root / "manifest.json"
    if not mp.exists():
        sys.exit(f"no manifest at {mp}")
    manifest = json.loads(mp.read_text())
    pub = cfg["publish"]
    tz = ZoneInfo(pub["timezone"])
    first = dt.datetime.strptime(pub["first_publish"], "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    days = set(pub["weekdays"])

    def next_slot(after):
        d = after.date() + dt.timedelta(days=1)
        while d.weekday() not in days:
            d += dt.timedelta(days=1)
        return dt.datetime.combine(d, first.timetz())

    keys = sorted(manifest) if pub["order"] == "alphabetical" else list(manifest)
    # earlier uploads keep their slot, new ones follow
    taken = [dt.datetime.fromisoformat(v["publish_at"]) for v in manifest.values() if v.get("publish_at")]
    slot = next_slot(max(taken)) if taken else first
    plan = []
    for key in keys:
        m = manifest[key]
        mp4 = out_root / key
        if not mp4.exists():
            continue
        wpn, fname = key.split("/", 1)
        stem = mp4.with_suffix("")
        desc_p = Path(str(stem) + ".description.txt")
        thumb_p = Path(str(stem) + ".thumbnail.jpg")
        import re
        pm = re.search(r"- part (\d+) \((\d{4})-\d\d-\d\d to (\d{4})-\d\d-\d\d\)", fname)
        part, y0, y1 = int(pm[1]), pm[2], pm[3]
        years = y0 if y0 == y1 else f"{y0}-{y1}"
        multi = sum(1 for k in manifest if k.startswith(wpn + "/")) > 1
        weapon = json.loads((ROOT / "data/weapon_names.json").read_text()).get(wpn, wpn.upper())
        title = pub["title"].format(weapon=weapon, years=years) + (f" - Part {part:02d}" if multi else "")
        entry = dict(key=key, title=title, mp4=mp4, desc=desc_p, thumb=thumb_p, manifest=m,
                     size_gb=mp4.stat().st_size / 1e9, duration_s=m.get("duration_s"))
        if m.get("publish_at"):
            entry["publish_at"] = dt.datetime.fromisoformat(m["publish_at"])
        elif not m.get("youtube_id"):
            entry["publish_at"] = slot
            slot = next_slot(slot)
        plan.append(entry)
    return manifest, mp, plan


def check_entry(e):
    probs = []
    if not e["desc"].exists():
        probs.append("missing description file")
    else:
        n = len(e["desc"].read_text().encode())
        if n > 5000:
            probs.append(f"description {n} bytes > 5000")
    if not e["thumb"].exists():
        probs.append("missing thumbnail")
    elif e["thumb"].stat().st_size > 2_000_000:
        probs.append("thumbnail > 2 MB")
    if len(e["title"]) > 100:
        probs.append("title > 100 chars")
    return probs


def cmd_plan(cfg):
    manifest, _, plan = build_plan(cfg)
    pending = [e for e in plan if not e["manifest"].get("youtube_id")]
    done = [e for e in plan if e["manifest"].get("youtube_id")]
    print(f"{len(plan)} video(s) in manifest: {len(done)} already uploaded, {len(pending)} pending\n")
    tot = 0.0
    for e in plan:
        st = "UPLOADED " + e["manifest"]["youtube_id"] if e["manifest"].get("youtube_id") else "pending"
        when = e["publish_at"].strftime("%a %Y-%m-%d %H:%M %Z") if e.get("publish_at") else "-"
        print(f"- {e['title']}\n    {e['size_gb']:.1f} GB, {fmt(e['duration_s'])}  publish: {when}  [{st}]")
        for p in check_entry(e):
            print("    PROBLEM:", p)
        if not e["manifest"].get("youtube_id"):
            tot += e["size_gb"]
    print(f"\nto upload: {tot:.1f} GB")
    print("playlist:", cfg["publish"]["playlist"], "| privacy: private until publish time | category: Gaming")


def fmt(s):
    if not s:
        return "?"
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


# --- google ---
def service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN.write_text(creds.to_json())
    if not creds or not creds.valid:
        sys.exit("not signed in (or token expired): run `upload.py auth`")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def cmd_auth():
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not SECRET.exists():
        sys.exit(f"missing {SECRET}\nCreate an OAuth client (type: Desktop app) in Google Cloud Console and save "
                 "its JSON there - see docs/publishing.md")
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONF_DIR, 0o700)
    flow = InstalledAppFlow.from_client_secrets_file(str(SECRET), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    TOKEN.write_text(creds.to_json())
    os.chmod(TOKEN, 0o600)
    yt = service()
    ch = yt.channels().list(part="snippet", mine=True).execute()["items"][0]["snippet"]["title"]
    print(f"signed in; channel: {ch}  (token stored with mode 600 at {TOKEN})")


def find_playlist(yt, title):
    token = None
    while True:
        r = yt.playlists().list(part="snippet", mine=True, maxResults=50, pageToken=token).execute()
        for it in r.get("items", []):
            if it["snippet"]["title"].casefold() == title.casefold():
                return it["id"]
        token = r.get("nextPageToken")
        if not token:
            sys.exit(f"playlist '{title}' not found on this channel (I never create playlists automatically)")


def upload_one(yt, cfg, e, playlist_id, max_mbit=None):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    pub = cfg["publish"]
    publish_utc = e["publish_at"].astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = {
        "snippet": {"title": e["title"], "description": e["desc"].read_text(),
                    "tags": pub["tags"], "categoryId": str(pub["category_id"]),
                    "defaultLanguage": pub["language"], "defaultAudioLanguage": pub["language"]},
        "status": {"privacyStatus": "private", "publishAt": publish_utc,
                   "selfDeclaredMadeForKids": pub["made_for_kids"], "embeddable": True},
    }
    chunk = 4 * 1024 * 1024 if max_mbit else 128 * 1024 * 1024    # small chunks keep a limit smooth
    media = MediaFileUpload(str(e["mp4"]), mimetype="video/mp4", resumable=True, chunksize=chunk)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp, tries, t0 = None, 0, time.time()
    while resp is None:
        try:
            status, resp = req.next_chunk()
            if max_mbit and status:      # sleep until the average rate is at most max_mbit
                ahead = status.progress() * e["size_gb"] * 8000 / max_mbit - (time.time() - t0)
                if ahead > 0:
                    time.sleep(ahead)
            if status:
                done = status.progress()
                print(f"\r  uploading {done * 100:5.1f}%  {done * e['size_gb']:.1f}/{e['size_gb']:.1f} GB  "
                      f"{(time.time() - t0) / 60:.0f} min", end="", flush=True)
            tries = 0
        except HttpError as ex:
            if ex.resp.status in (500, 502, 503, 504) and tries < 8:
                tries += 1
                time.sleep(min(60, 2 ** tries))
                continue
            raise
        except (ConnectionError, TimeoutError, OSError):
            if tries < 8:
                tries += 1
                time.sleep(min(60, 2 ** tries))
                continue
            raise
    print()
    vid = resp["id"]
    yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(e["thumb"]))).execute()
    yt.playlistItems().insert(part="snippet", body={"snippet": {
        "playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
    return vid, publish_utc


def cmd_upload(cfg, only, limit, go, reupload=False, publish_at=None, max_mbit=None):
    manifest, mp, plan = build_plan(cfg)
    if reupload:
        # re-upload: needs --only, creates a new video, never deletes the old
        if not only:
            sys.exit("--reupload needs --only <directory>")
        todo = [e for e in plan if e["manifest"].get("youtube_id") and e["key"].startswith(only + "/")]
    else:
        todo = [e for e in plan if not e["manifest"].get("youtube_id") and (not only or e["key"].startswith(only + "/"))]
    todo = todo[:limit]
    if not todo:
        sys.exit("nothing to upload")
    tz = ZoneInfo(cfg["publish"]["timezone"])
    for e in todo:
        if publish_at:
            e["publish_at"] = dt.datetime.strptime(publish_at, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        if (reupload or publish_at) and e["publish_at"] <= dt.datetime.now(tz) + dt.timedelta(minutes=30):
            sys.exit(f"the scheduled time {e['publish_at']:%Y-%m-%d %H:%M} is in the past/too close: "
                     "pass --publish-at 'YYYY-MM-DD HH:MM' (local time)")
        probs = check_entry(e)
        print(f"- {e['title']}  ({e['size_gb']:.1f} GB)  publish {e['publish_at']:%Y-%m-%d %H:%M %Z}"
              + (f"   REUPLOAD (old video https://youtu.be/{e['manifest']['youtube_id']} stays untouched)" if reupload else ""))
        if probs:
            sys.exit("  refusing: " + "; ".join(probs))
    if not go:
        print("\nDRY RUN (add --go to really upload; videos stay PRIVATE until their publish time).")
        return
    yt = service()
    playlist_id = find_playlist(yt, cfg["publish"]["playlist"])
    for e in todo:
        print(f"uploading {e['title']} ...", flush=True)
        vid, pub_utc = upload_one(yt, cfg, e, playlist_id, max_mbit)
        m = manifest[e["key"]]
        if reupload:        # remember the replaced id; deleting it is up to the user
            m.setdefault("previous_youtube_ids", []).append(m["youtube_id"])
        m.update(youtube_id=vid, publish_at=e["publish_at"].isoformat(), publish_at_utc=pub_utc,
                 title=e["title"], uploaded=False, verified=False)
        mp.write_text(json.dumps(manifest, indent=1))     # saved right after each upload
        print(f"  done: https://youtu.be/{vid}  (private, goes public {e['publish_at']:%Y-%m-%d %H:%M %Z})")
    print("run `upload.py verify` after YouTube finishes processing")


def cmd_update_description(cfg, only, go):
    """Push the local description to the live video, keeping title, tags and category."""
    manifest, _, plan = build_plan(cfg)
    todo = [e for e in plan if e["manifest"].get("youtube_id") and (not only or e["key"].startswith(only + "/"))]
    if not todo:
        sys.exit("no uploaded videos to update")
    yt = service() if go else None
    for e in todo:
        new = e["desc"].read_text()
        print(f"- {e['key']}  ->  https://youtu.be/{e['manifest']['youtube_id']}")
        if not go:
            print(f"  would set description ({len(new.encode())} bytes); add --go to apply")
            continue
        v = yt.videos().list(part="snippet", id=e["manifest"]["youtube_id"]).execute()["items"][0]
        sn = v["snippet"]
        if sn["description"].strip() == new.strip():
            print("  already up to date")
            continue
        sn["description"] = new
        yt.videos().update(part="snippet", body={"id": v["id"], "snippet": sn}).execute()
        print(f"  description updated (title kept: {sn['title']!r})")


def cmd_reschedule(cfg, only, publish_at, go):
    """Move the release of an unreleased video; public or past-due videos are refused."""
    if not only or not publish_at:
        sys.exit("reschedule needs --only DIR and --publish-at 'YYYY-MM-DD HH:MM'")
    manifest, mp, plan = build_plan(cfg)
    todo = [e for e in plan if e["manifest"].get("youtube_id") and e["key"].startswith(only + "/")]
    if not todo:
        sys.exit("no uploaded video for " + only)
    tz = ZoneInfo(cfg["publish"]["timezone"])
    new = dt.datetime.strptime(publish_at, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    if new <= dt.datetime.now(tz) + dt.timedelta(minutes=30):
        sys.exit(f"{new:%Y-%m-%d %H:%M} is in the past/too close")
    utc = new.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    yt = service()
    for e in todo:
        vid = e["manifest"]["youtube_id"]
        st = yt.videos().list(part="status", id=vid).execute()["items"][0]["status"]
        if st["privacyStatus"] != "private" or "publishAt" not in st:
            sys.exit(f"{e['key']} is already {st['privacyStatus']}, refusing")
        print(f"- {e['title']}: {st['publishAt']} -> {utc}")
        if not go:
            print("  DRY RUN (add --go to apply)")
            continue
        st["publishAt"] = utc
        yt.videos().update(part="status", body={"id": vid, "status": st}).execute()
        m = manifest[e["key"]]
        m.update(publish_at=new.isoformat(), publish_at_utc=utc)
        mp.write_text(json.dumps(manifest, indent=1))
        print("  rescheduled")


def parse_duration(iso):
    """ISO 8601 duration in seconds; YouTube reports 'P0D' while processing, which gives 0."""
    import re
    mm = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", iso or "")
    if not mm:
        return 0
    return int(mm[1] or 0) * 3600 + int(mm[2] or 0) * 60 + int(mm[3] or 0)


def cmd_verify(cfg):
    out_root = P(cfg["paths"]["output_root"])
    mp = out_root / "manifest.json"
    manifest = json.loads(mp.read_text())
    yt = service()
    ids = {k: v["youtube_id"] for k, v in manifest.items() if v.get("youtube_id") and not v.get("verified")}
    if not ids:
        print("nothing to verify")
        return
    rev = {v: k for k, v in ids.items()}
    r = yt.videos().list(part="snippet,status,processingDetails,contentDetails", id=",".join(ids.values())).execute()
    import re
    for it in r.get("items", []):
        k = rev[it["id"]]
        m = manifest[k]
        pd, st = it.get("processingDetails", {}), it["status"]
        dur = parse_duration(it["contentDetails"]["duration"])      # 0 while YouTube is still processing
        ok = (pd.get("processingStatus") == "succeeded" and st.get("uploadStatus") == "processed"
              and dur > 0 and abs(dur - (m.get("duration_s") or dur)) <= 3)
        print(f"{k}: processing={pd.get('processingStatus')} upload={st.get('uploadStatus')} "
              f"privacy={st.get('privacyStatus')} publishAt={st.get('publishAt')} "
              f"duration {dur}s (expected {m.get('duration_s')}s) -> {'VERIFIED' if ok else 'not yet'}")
        if st.get("rejectionReason"):
            print("   rejected:", st["rejectionReason"])
        # sync the manifest with Studio edits
        m["title"] = it["snippet"]["title"]
        if st.get("publishAt"):
            utc = dt.datetime.fromisoformat(st["publishAt"].replace("Z", "+00:00"))
            m["publish_at"] = utc.astimezone(ZoneInfo(cfg["publish"]["timezone"])).isoformat()
            m["publish_at_utc"] = st["publishAt"]
        if ok:
            m["verified"] = True
            m["uploaded"] = True
    mp.write_text(json.dumps(manifest, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["auth", "plan", "upload", "verify", "update-description", "reschedule"])
    ap.add_argument("--only", help="weapon directory name")
    ap.add_argument("--limit", type=int, default=1)
    ap.add_argument("--go", action="store_true", help="really upload (otherwise dry run)")
    ap.add_argument("--reupload", action="store_true",
                    help="upload a NEW copy of an already uploaded video (needs --only); the old one is NOT deleted")
    ap.add_argument("--publish-at", help="release time 'YYYY-MM-DD HH:MM' (local), overrides the planned slot")
    ap.add_argument("--max-mbit", type=float, help="limit the upload speed to this many Mbit/s on average")
    a = ap.parse_args()
    cfg = load_cfg()
    if a.cmd == "auth":
        cmd_auth()
    elif a.cmd == "plan":
        cmd_plan(cfg)
    elif a.cmd == "upload":
        cmd_upload(cfg, a.only, a.limit, a.go, a.reupload, a.publish_at, a.max_mbit)
    elif a.cmd == "reschedule":
        cmd_reschedule(cfg, a.only, a.publish_at, a.go)
    elif a.cmd == "update-description":
        cmd_update_description(cfg, a.only, a.go)
    else:
        cmd_verify(cfg)


if __name__ == "__main__":
    main()
