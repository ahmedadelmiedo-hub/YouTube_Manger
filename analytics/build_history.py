#!/usr/bin/env python3
"""es-dev / analytics: build data/history.json (published titles) so the QA gate
can block duplicates before render. Fixes the File 71 case where 84% of the
visible Shorts were repeats.

    python build_history.py --out data/history.json
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_stats import access_token, api, load_token  # noqa: E402


def titles(token, max_videos=500):
    ch = api("channels", {"part": "contentDetails", "mine": "true"}, token)
    uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    out, page = [], None
    while len(out) < max_videos:
        params = {"part": "snippet", "playlistId": uploads, "maxResults": 50}
        if page:
            params["pageToken"] = page
        pl = api("playlistItems", params, token)
        for item in pl.get("items", []):
            sn = item["snippet"]
            out.append(sn.get("title", ""))
        page = pl.get("nextPageToken")
        if not page:
            break
    return out[:max_videos]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/history.json")
    ap.add_argument("--keep-scripts", default="",
                    help="optional existing history.json to preserve the scripts list")
    args = ap.parse_args()
    scripts = []
    if args.keep_scripts and os.path.exists(args.keep_scripts):
        try:
            scripts = json.load(open(args.keep_scripts, encoding="utf-8")).get("scripts", [])
        except json.JSONDecodeError:
            pass
    try:
        got = titles(access_token(load_token()))
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"history build failed: {exc}", file=sys.stderr)
        return 2
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    json.dump({"titles": got, "scripts": scripts}, open(args.out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"history: {len(got)} titles -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
