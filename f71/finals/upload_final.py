import json, os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

item = os.environ["ITEM"].strip()
meta = json.load(open("f71/finals/meta.json", encoding="utf-8"))[item]
publish_at = os.environ.get("PUBLISH_AT", "").strip()
privacy = (os.environ.get("PRIVACY", "public").strip() or "public")

creds = Credentials(
    None,
    refresh_token=os.environ["YT_REFRESH_TOKEN"],
    token_uri="https://oauth2.googleapis.com/token",
    client_id=os.environ["YT_CLIENT_ID"],
    client_secret=os.environ["YT_CLIENT_SECRET"],
    scopes=["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"],
)
yt = build("youtube", "v3", credentials=creds)

status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
if publish_at:
    status["privacyStatus"] = "private"
    status["publishAt"] = publish_at

body = {
    "snippet": {
        "title": meta["title"][:100],
        "description": meta["description"][:4900],
        "tags": meta.get("tags", [])[:15],
        "categoryId": "27",
        "defaultLanguage": "ar",
        "defaultAudioLanguage": "ar",
    },
    "status": status,
}
media = MediaFileUpload(meta["file"], chunksize=-1, resumable=True, mimetype="video/mp4")
req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
resp = None
while resp is None:
    st, resp = req.next_chunk()
    if st:
        print("progress", int(st.progress() * 100), flush=True)
print("UPLOADED_ID", resp["id"], flush=True)
print("STATUS", json.dumps(resp.get("status", {}), ensure_ascii=False), flush=True)
