#!/usr/bin/env python3
"""es-dev / analytics: snapshot YouTube stats into a CSV the reports read.

Uses only the Python standard library and the OAuth token the uploaders already
have (secret name: YT_TOKEN_JSON). No new scopes, no new accounts, no API key.

    python collect_stats.py --out data/metrics.csv
    python collect_stats.py --self-test --out /tmp/metrics.csv

Exit codes: 0 ok, 2 auth/API failure (loud, so the cron shows red).
"""
import argparse
import csv
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://www.googleapis.com/youtube/v3"
TOKEN_URI = "https://oauth2.googleapis.com/token"
FIELDS = [
    "snapshot_date", "snapshot_ts", "channel_id", "channel_title",
    "subscriber_count", "channel_total_views", "video_id", "published_at",
    "title", "views", "likes", "comments",
]


def load_token():
    raw = (os.environ.get("YT_TOKEN_JSON") or "").strip()
    if not raw:
        keys = {k: os.environ.get(k, "") for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")}
        if all(keys.values()):
            return {"client_id": keys["YT_CLIENT_ID"], "client_secret": keys["YT_CLIENT_SECRET"], "refresh_token": keys["YT_REFRESH_TOKEN"]}
        sys.exit("YouTube credentials missing: use existing token JSON or existing separate OAuth secrets")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        if os.path.exists(raw):
            with open(raw, encoding="utf-8") as fh:
                return json.load(fh)
        sys.exit("YT_TOKEN_JSON is neither JSON nor a readable path")


def access_token(tok):
    if tok.get("refresh_token") and tok.get("client_id") and tok.get("client_secret"):
        body = urllib.parse.urlencode({
            "client_id": tok["client_id"],
            "client_secret": tok["client_secret"],
            "refresh_token": tok["refresh_token"],
            "grant_type": "refresh_token",
        }).encode()
        req = urllib.request.Request(tok.get("token_uri") or TOKEN_URI, data=body)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)["access_token"]
        except Exception as exc:  # noqa: BLE001
            if not (tok.get("token") or tok.get("access_token")):
                sys.exit(f"token refresh failed and no access token: {exc}")
    at = tok.get("token") or tok.get("access_token")
    if not at:
        sys.exit("no access token in YT_TOKEN_JSON")
    return at


def api(path, params, token):
    url = f"{API}/{path}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def snapshot(token, max_videos=200):
    ch = api("channels", {"part": "snippet,statistics,contentDetails", "mine": "true"}, token)
    items = ch.get("items") or []
    if not items:
        sys.exit("channels.list(mine=true) returned nothing: token is not a channel owner")
    c = items[0]
    channel_id = c["id"]
    channel_title = c["snippet"]["title"]
    subs = int(c["statistics"].get("subscriberCount", 0))
    total_views = int(c["statistics"].get("viewCount", 0))
    uploads = c["contentDetails"]["relatedPlaylists"]["uploads"]

    video_ids, page = [], None
    while len(video_ids) < max_videos:
        params = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50}
        if page:
            params["pageToken"] = page
        pl = api("playlistItems", params, token)
        video_ids += [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
        page = pl.get("nextPageToken")
        if not page:
            break
    video_ids = video_ids[:max_videos]

    rows = []
    for i in range(0, len(video_ids), 50):
        chunk = video_ids[i:i + 50]
        vids = api("videos", {"part": "snippet,statistics", "id": ",".join(chunk)}, token)
        for v in vids.get("items", []):
            st = v.get("statistics", {})
            rows.append({
                "channel_id": channel_id,
                "channel_title": channel_title,
                "subscriber_count": subs,
                "channel_total_views": total_views,
                "video_id": v["id"],
                "published_at": v["snippet"].get("publishedAt", ""),
                "title": v["snippet"].get("title", ""),
                "views": int(st.get("viewCount", 0)),
                "likes": int(st.get("likeCount", 0)),
                "comments": int(st.get("commentCount", 0)),
            })
    return rows


def write_csv(path, rows):
    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    kept = []
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as fh:
            for old in csv.DictReader(fh):
                if not (old.get("snapshot_date") == day
                        and old.get("video_id") in {r["video_id"] for r in rows}):
                    kept.append(old)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for old in kept:
            w.writerow({k: old.get(k, "") for k in FIELDS})
        for r in rows:
            out = dict(r, snapshot_date=day, snapshot_ts=stamp)
            w.writerow({k: out.get(k, "") for k in FIELDS})
    return day, len(rows)


SELF_TEST_ROWS = [
    {"channel_id": "UCtest", "channel_title": "تقني", "subscriber_count": 3,
     "channel_total_views": 2831, "video_id": "vidA", "published_at": "2026-11-30T15:00:00Z",
     "title": "واي فاي v4", "views": 960, "likes": 12, "comments": 0},
    {"channel_id": "UCtest", "channel_title": "تقني", "subscriber_count": 3,
     "channel_total_views": 2831, "video_id": "vidB", "published_at": "2026-11-30T18:00:00Z",
     "title": "perm v2", "views": 0, "likes": 0, "comments": 0},
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/metrics.csv")
    ap.add_argument("--max-videos", type=int, default=200)
    ap.add_argument("--self-test", action="store_true",
                    help="write fixture rows instead of calling the API")
    args = ap.parse_args()
    if args.self_test:
        day, n = write_csv(args.out, SELF_TEST_ROWS)
        print(f"self-test ok: {n} rows for {day} -> {args.out}")
        return 0
    try:
        token = access_token(load_token())
        rows = snapshot(token, args.max_videos)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"stats collection failed: {exc}", file=sys.stderr)
        return 2
    day, n = write_csv(args.out, rows)
    print(f"collected {n} videos for {day} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
