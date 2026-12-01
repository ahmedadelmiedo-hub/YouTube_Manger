#!/usr/bin/env python3
"""es-dev / analytics: tag one published video so the weekly report can judge it.

    python add_tag.py --video-id ABC123 --topic privacy --hook question --slot 17:00
"""
import argparse
import json
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default="data/content_index.json")
    ap.add_argument("--video-id", required=True)
    ap.add_argument("--topic", required=True)
    ap.add_argument("--hook", default="")
    ap.add_argument("--slot", default="")
    ap.add_argument("--series", default="")
    args = ap.parse_args()
    data = {"videos": {}}
    if os.path.exists(args.index):
        data = json.load(open(args.index, encoding="utf-8"))
        data.setdefault("videos", {})
    data["videos"][args.video_id] = {
        "topic": args.topic, "hook": args.hook, "slot": args.slot, "series": args.series,
    }
    os.makedirs(os.path.dirname(args.index) or ".", exist_ok=True)
    json.dump(data, open(args.index, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"tagged {args.video_id} -> {args.topic} ({args.index})")


if __name__ == "__main__":
    main()
