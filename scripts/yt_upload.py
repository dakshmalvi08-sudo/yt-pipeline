"""YouTube uploader for the daily 3x3 pipeline.
Manual usage:
  python scripts/yt_upload.py <file.mp4> --title "Title" [--desc "Desc"] [--tags "a,b"]
Automatic usage (run by GitHub Actions):
  python scripts/yt_upload.py --auto
"""
import json
import os
import socket
import sys
import time
# ---------- paths ----------
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPTS_DIR = os.path.join(ROOT, "scripts")
OUT_DIR = os.path.join(ROOT, "out")
CLIENT_SECRET=os.pat...DIR, "client_secret.json")
TOKEN=os.pat...DIR, "token.json")
QUEUE = os.path.join(OUT_DIR, "queue.json")
LEDGER = os.path.join(OUT_DIR, "uploaded.json")
# ---------- YouTube constants ----------
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
CATEGORY_ID = "24"                     # 24 = Education (you can change if you want)
# ---------- helper functions ----------
def read_ledger():
    if os.path.exists(LEDGER):
        with open(LEDGER, encoding="utf-8") as f:
            return json.load(f)
    return {}
def record_upload(path, video_id):
    try:
        ledger = read_ledger()
        ledger[os.path.basename(path)] = {
            "video_id": video_id,
            "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        with open(LEDGER, "w", encoding="utf-8") as f:
            json.dump(ledger, f, indent=2)
    except Exception as e:
        print(f"[upload] ledger write failed: {e}")
def fail_no_credentials():
    print("[upload] client_secret.json missing → upload queued, not sent")
    print("   Get a Desktop‑app OAuth client at https://console.cloud.google.com")
    print(f"   Save the JSON as: {CLIENT_SECRET}")
    sys.exit(2)
def get_service():
    if not os.path.exists(CLIENT_SECRET):
        fail_no_credentials()
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build as gbuild
    creds = None
    if os.path.exists(TOKEN):
        creds = Credentials.from_authorized_user_file(TOKEN, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET, SCOPES)
            creds = flow.run_local_server(port=8921, open_browser=True)
        # store the refreshed token for next runs
        with open(TOKEN, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
    return gbuild("youtube", "v3", credentials=creds)
def upload(service, path, title, description, tags):
    from googleapiclient.http import MediaFileUpload
    short = looks_like_short(path)
    body = {
        "snippet": {
            "title": title[:100],
            "description": (description or title)[:5000],
            "tags": (tags or [])[:30],
            "categoryId": CATEGORY_ID,
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": True,
        },
    }
    media = MediaFileUpload(
        path,
        chunksize=8 * 1024 * 1024,
        resumable=True,
        mimetype="video/mp4",
    )
    request = service.videos().insert(
        part="snippet,status", body=body, media_body=media
    )
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            pct = int(status.progress() * 100)
            print(f"   [upload] {os.path.basename(path)}: {pct}%")
    video_id = response.get("id")
    print(f"   [upload] DONE → https://youtu.be/{video_id} (short={short})")
    record_upload(path, video_id)
    return video_id
def looks_like_short(path):
    """Return True if video is portrait and ≤ 200 s (the “short” rule)."""
    try:
        import subprocess
        # duration in seconds
        dur_res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            capture_output=True,
            text=True,
        )
        duration = float(dur_res.stdout.strip())
        # portrait check
        dim_res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "default=noprint_wrappers=1",
            ],
            capture_output=True,
            text=True,
        )
        w = h = None
        for line in dim_res.stdout.splitlines():
            if line.startswith("width="):
                w = int(line.split("=")[1])
            elif line.startswith("height="):
                h = int(line.split("=")[1])
        portrait = (h is not None and w is not None and h > w)
        return portrait and duration <= 200
    except Exception:
        return False
def auto_upload(kind=None):
    """Process the queue.json file (created by your own pipeline)."""
    if not os.path.exists(QUEUE):
        print("[upload] queue.json not found → nothing to do")
        return 0
    with open(QUEUE, encoding="utf-8") as f:
        queue = json.load(f)
    if not queue:
        print("[upload] queue is empty")
        return 0
    remaining = []
    uploaded = 0
    service = get_service()
    ledger = read_ledger()
    for item in queue:
        # optional filter for a specific kind (e.g. "kids")
        if kind and item.get("kind") != kind:
            remaining.append(item)
            continue
        path = item["file"]
        if not os.path.isfile(path):
            print(f"[upload] missing file, dropping: {path}")
            continue
        if os.path.basename(path) in ledger:
            print(f"[upload] already uploaded, skipping: {os.path.basename(path)}")
            continue
        try:
            upload(
                service,
                path,
                item.get("title", os.path.basename(path)),
                item.get("desc", ""),
                item.get("tags", []),
            )
            uploaded += 1
        except Exception as e:
            print(f"[upload] FAILED {os.path.basename(path)}: {e}")
            remaining.append(item)
    # write back any items that failed (or were filtered out)
    with open(QUEUE, "w", encoding="utf-8") as f:
        json.dump(remaining, f, indent=2)
    print(f"[upload] finished – uploaded {uploaded}, {len(remaining)} left in queue")
    return 0 if not remaining else 3
def main():
    args = sys.argv[1:]
    # ---------- automatic mode ----------
    if "--auto" in args:
        kind = None
        if "--kind" in args:
            kind = args[args.index("--kind") + 1]
        sys.exit(auto_upload(kind))
    # ---------- manual mode ----------
    if not args or args[0].startswith("--"):
        print(__doc__)
        sys.exit(1)
    video_path = args[0]
    title = (
        args[args.index("--title") + 1]
        if "--title" in args
        else os.path.basename(video_path)
    )
    desc = args[args.index("--desc") + 1] if "--desc" in args else ""
    tags = (
        args[args.index("--tags") + 1].split(",")
        if "--tags" in args
        else []
    )
    service = get_service()
    upload(service, video_path, title, desc, [t.strip() for t in tags if t.strip()])
if __name__ == "__main__":
    main()
  
