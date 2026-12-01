#!/usr/bin/env python3
"""es-dev / analytics: turn data/metrics.csv into a short Arabic numbers report.

    python report.py --csv data/metrics.csv [--out report.md] [--top 5]
"""
import argparse
import csv
import sys
from collections import defaultdict
from datetime import datetime, timezone


def parse_ts(value):
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def load(path):
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        sys.exit(f"no rows in {path}")
    for r in rows:
        for k in ("subscriber_count", "channel_total_views", "views", "likes", "comments"):
            r[k] = int(r.get(k) or 0)
        r["ts"] = parse_ts(r.get("snapshot_ts", ""))
    return [r for r in rows if r["ts"]]


def build(rows, top):
    by_channel = defaultdict(list)
    for r in rows:
        by_channel[(r["channel_id"], r["channel_title"])].append(r)

    out = []
    for (cid, title), ch_rows in sorted(by_channel.items(), key=lambda kv: -max(r["channel_total_views"] for r in kv[1])):
        ch_rows.sort(key=lambda r: r["ts"])
        first, last = ch_rows[0], ch_rows[-1]
        subs_now, subs_then = last["subscriber_count"], first["subscriber_count"]
        span_h = max(0.1, (last["ts"] - first["ts"]).total_seconds() / 3600)

        per_video = defaultdict(list)
        for r in ch_rows:
            per_video[r["video_id"]].append(r)

        gained = []
        flat = []
        for vid, snaps in per_video.items():
            snaps.sort(key=lambda r: r["ts"])
            a, b = snaps[0], snaps[-1]
            delta = b["views"] - a["views"]
            age_h = 0.0
            pub = parse_ts((b["published_at"] or "").replace("Z", "Z"))
            if pub:
                age_h = (datetime.now(timezone.utc) - pub).total_seconds() / 3600
            gained.append((delta, b["views"], b["title"], b["video_id"], age_h))
            if delta == 0 and age_h >= 24:
                flat.append((age_h, b["views"], b["title"], b["video_id"]))

        gained.sort(reverse=True)
        flat.sort(reverse=True)
        out.append({
            "title": title, "subs_now": subs_now, "subs_delta": subs_now - subs_then,
            "total_views": last["channel_total_views"], "tracked": len(per_video),
            "span_h": span_h, "top": gained[:top], "flat": flat[:top],
        })
    return out


def render(stats, day):
    lines = [f"# تقرير الأرقام — {day}", ""]
    for s in stats:
        lines.append(f"## {s['title']}")
        lines.append(
            f"- مشتركين: {s['subs_now']} ({s['subs_delta']:+d} خلال {s['span_h']:.0f} ساعة)"
        )
        lines.append(f"- إجمالي مشاهدات القناة: {s['total_views']:,}")
        lines.append(f"- فيديوهات متتبعة: {s['tracked']}")
        if s["top"] and s["top"][0][0] > 0:
            lines.append("- أعلى زيادة مشاهدات:")
            for delta, views, title, vid, age in s["top"]:
                if delta <= 0:
                    break
                lines.append(f"  - +{delta} (إجمالي {views:,}، عمرها {age:.0f} س) {title} — {vid}")
        if s["flat"]:
            lines.append("- نزلت وبقالها 24 ساعة ومشاهداتها مابتزيدش:")
            for age, views, title, vid in s["flat"]:
                lines.append(f"  - {views:,} مشاهدة، عمرها {age:.0f} س: {title} — {vid}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/metrics.csv")
    ap.add_argument("--out", default="")
    ap.add_argument("--top", type=int, default=5)
    args = ap.parse_args()
    rows = load(args.csv)
    day = max(r["snapshot_date"] for r in rows)
    text = render(build(rows, args.top), day)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
