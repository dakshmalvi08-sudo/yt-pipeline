"""YouTube uploader for the daily pipeline.
Manual mode:
  python yt_upload.py <file.mp4> --title "..." [--desc "..."] [--tags "a,b"]
Auto mode:
  python yt_upload.py --auto
  Consumes out/queue.json entries and uploads each.
"""
import json
import os
import socket
import sys
import time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
OUT = os.path.join(ROOT, "out")
CLIENT_SECRET=os.pat...PTS, "client_secret.json")
TOKEN=os.pat...PTS, "token.json")
QUEUE = os.path.join(OUT, "queue.json")
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
CATEGORY_ID = "24"
LEDPATH = os.path.join(OUT, "uploaded.json")
def read_ledger():
    if os.path.exists(LEDPATH):
        with open(LEDPATH, encoding="utf-8") as f:
            return json.load(f)
    return {}
def record_upload(path, vid):
    try:
        led = read_ledger()
        led[os.path.basename(path)] = {
            "video_id": vid,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        with open(LEDPATH, "w", encoding="utf-8") as f:
            json.dump(led, f, indent=2)
    except Exception as e:
        print(f"[upload] ledger write failed: {e}")
def fail_no_creds():
    print("[upload] client_secret.json missing -> queued, not uploaded")
    print("         get one from https://console.cloud.google.com (OAuth client,")
    print("         type Desktop app) and save it as:")
    print("        ", CLIENT_SECRET)
    sys.exit(2)
def get_service():
    fail_no_creds() if not os.path.exists(CLIENT_SECRET) else None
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
        with open(TOKEN, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
    return gbuild("youtube", "v3", credentials=creds)
def open_port(_):
    return socket.socket()
def upload(service, path, title, desc, tags):
    from googleapiclient.http import MediaFileUpload
    short = _looks_short(path)
    body = {
        "snippet": {
            "title": title[:100],
            "description": (desc or title)[:5000],
            "tags": (tags or [])[:30],
            "categoryId": CATEGORY_ID,
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": True,
        },
    }
    media = MediaFileUpload(path, chunksize=8 * 1024 * 1024, resumable=True,
                            mimetype="video/mp4")
    req = service.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"   [upload] {os.path.basename(path)}: {int(status.progress() * 100)}%")
    vid = resp.get("id")
    print(f"   [upload] done -> https://youtu.be/{vid} (short={short})")
    record_upload(path, vid)
    return vid
def _looks_short(path):
    try:
        import subprocess
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True)
        dur = float(r.stdout.strip())
        return _is_tall(path) and dur <= 200
    except Exception:
        return False
def _is_tall(path):
    try:
        import subprocess
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "default=noprint_wrappers=1", path],
            capture_output=True, text=True)
        for line in r.stdout.splitlines():
            if line.startswith("width="):
                w = int(line.split("=")[1])
            elif line.startswith("height="):
                h = int(line.split("=")[1])
        return h > w
    except Exception:
        return False
def auto(kind=None):
    if not os.path.exists(QUEUE):
        print("[upload] no queue.json -> nothing to upload")
        return 0
    with open(QUEUE, encoding="utf-8") as f:
        queue = json.load(f)
    if not queue:
        print("[upload] queue empty")
        return 0
    remaining = []
    uploaded = 0
    try:
        service = get_service()
    except SystemExit:
        raise
    led = read_ledger()
    for item in queue:
        if kind and item.get("kind") and item.get("kind") != kind:
            remaining.append(item)
            continue
        path = item["file"]
        if not os.path.isfile(path):
            print(f"[upload] missing file, dropping: {path}")
            continue
        if os.path.basename(path) in led:
            print(f"[upload] already on channel, skipping duplicate: "
                  f"{os.path.basename(path)}")
            continue
        try:
            upload(service, path, item.get("title", os.path.basename(path)),
                   item.get("desc", ""), item.get("tags", []))
            uploaded += 1
        except Exception as e:
            print(f"[upload] FAILED {os.path.basename(path)}: {e}")
            remaining.append(item)
    with open(QUEUE, "w", encoding="utf-8") as f:
        json.dump(remaining, f, indent=2)
    print(f"[upload] uploaded {uploaded}, {len(remaining)} remain in queue")
    return 0 if not remaining else 3
def main():
    argv = sys.argv[1:]
    if "--auto" in argv:
        kind = argv[argv.index("--kind") + 1] if "--kind" in argv else None
        sys.exit(auto(kind))
    file = argv[0] if argv and not argv[0].startswith("--") else None
    if not file:
        print(__doc__)
        sys.exit(1)
    title = argv[argv.index("--title") + 1] if "--title" in argv else os.path.basename(file)
    desc = argv[argv.index("--desc") + 1] if "--desc" in argv else ""
    tags = argv[argv.index("--tags") + 1].split(",") if "--tags" in argv else []
    service = get_service()
    upload(service, file, title, desc, [t.strip() for t in tags if t.strip()])
if __name__ == "__main__":
    main()
