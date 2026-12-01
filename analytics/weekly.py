#!/usr/bin/env python3
"""es-dev / analytics: turn metrics + content tags into this week's decisions.

Numbers alone decide nothing: they only steer content when every video carries
a topic and a hook. So this reads data/content_index.json (written when the
video is uploaded, or added later with add_tag.py) and ranks topics, hooks and
slots against the channel median.

    python weekly.py --csv data/metrics.csv --index data/content_index.json
"""
import argparse
import csv
import json
import os
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timezone

MIN_VIDEOS = 5
MIN_DAYS = 3


def load_metrics(path):
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("video_id")]
    for r in rows:
        r["views"] = int(r.get("views") or 0)
        try:
            r["ts"] = datetime.strptime(r["snapshot_ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (KeyError, ValueError):
            r["ts"] = None
    return [r for r in rows if r["ts"]]


def latest_per_video(rows):
    best = {}
    for r in rows:
        cur = best.get(r["video_id"])
        if cur is None or r["ts"] > cur["ts"]:
            best[r["video_id"]] = r
    return best


def load_index(path):
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("videos", data)


def group(videos, index, field):
    buckets = defaultdict(list)
    for vid, row in videos.items():
        tag = (index.get(vid) or {}).get(field)
        if tag:
            buckets[tag].append(row["views"])
    return buckets


def verdicts(videos, index, median):
    out = []
    topics = group(videos, index, "topic")
    hooks = group(videos, index, "hook")
    for name, values in sorted(topics.items(), key=lambda kv: -statistics.median(kv[1])):
        if len(values) >= 2:
            m = statistics.median(values)
            if m >= median * 1.5:
                out.append(("repeat", f"توبيك «{name}»: متوسط {m:.0f} مشاهدة مقابل {median:.0f} للقناة ({len(values)} فيديو) — كرره"))
            elif m <= median * 0.5:
                out.append(("stop", f"توبيك «{name}»: متوسط {m:.0f} مشاهدة مقابل {median:.0f} للقناة ({len(values)} فيديو) — وقفه"))
    for name, values in sorted(hooks.items(), key=lambda kv: -statistics.median(kv[1])):
        if len(values) >= 2:
            m = statistics.median(values)
            if m >= median * 1.5:
                out.append(("hook", f"هوك «{name}»: متوسط {m:.0f} مشاهدة — ثبّته كقالب"))
            elif m <= median * 0.5:
                out.append(("hook", f"هوك «{name}»: متوسط {m:.0f} مشاهدة — غيّره"))
    for vid, row in videos.items():
        if row["views"] >= median * 3 and median > 0:
            out.append(("series", f"«{row['title']}» ({row['views']} مشاهدة، {row['views'] / median:.1f}x المتوسط) — اعمله سلسلة"))
        elif row["views"] <= median * 0.5:
            out.append(("rewrite", f"«{row['title']}» ({row['views']} مشاهدة) — أقل من نص المتوسط، راجع الهوك والغلاف"))
    return out


def render(videos, index, rows, day):
    days = len({r["snapshot_date"] for r in rows})
    lines = [f"# قرارات الأسبوع — {day}", ""]
    if len(videos) < MIN_VIDEOS or days < MIN_DAYS:
        lines.append(f"البيانات مش كافية للحكم: {len(videos)} فيديو و{days} يوم (الحد الأدنى {MIN_VIDEOS} فيديو و{MIN_DAYS} يوم).")
        lines.append("الأرقام بتتسجل، والقرار بيتأجل. مفيش توصية من غير دليل.")
        return "\n".join(lines)
    median = statistics.median([r["views"] for r in videos.values()])
    lines.append(f"- فيديوهات متتبعة: {len(videos)}، أيام بيانات: {days}")
    lines.append(f"- متوسط المشاهدات (median): {median:.0f}")
    untagged = [v for v in videos if not (index.get(v) or {}).get("topic")]
    if untagged:
        lines.append(f"- بدون توبيك: {len(untagged)} فيديو (مش هيدخلوا المقارنة)")
    lines.append("")
    lines.append("## قرارات")
    items = verdicts(videos, index, median)
    if not items:
        lines.append("- مفيش قرار قاطع الأسبوع ده. كمّل تسجيل.")
    else:
        for kind, text in items:
            lines.append(f"- [{kind}] {text}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/metrics.csv")
    ap.add_argument("--index", default="data/content_index.json")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    rows = load_metrics(args.csv)
    if not rows:
        sys.exit("no usable rows")
    videos = latest_per_video(rows)
    text = render(videos, load_index(args.index), rows, max(r["snapshot_date"] for r in rows))
    if args.out:
        open(args.out, "w", encoding="utf-8").write(text)
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
