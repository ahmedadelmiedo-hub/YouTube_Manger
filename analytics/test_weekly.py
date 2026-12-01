#!/usr/bin/env python3
"""Tests for the weekly decision report. Run: python -m unittest discover -s analytics -p 'test_*.py'"""
import csv
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import weekly  # noqa: E402

DAYS = ["2026-11-29", "2026-11-30", "2026-12-01"]


def write_csv(rows):
    fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8", newline="")
    w = csv.DictWriter(fh, fieldnames=["snapshot_date", "snapshot_ts", "video_id", "title", "views"])
    w.writeheader()
    for r in rows:
        w.writerow({k: r[k] for k in w.fieldnames})
    fh.close()
    return weekly.load_metrics(fh.name)


def rows_for(spec):
    rows = []
    for vid, title, _topic, views in spec:
        for i, day in enumerate(DAYS):
            rows.append({
                "snapshot_date": day,
                "snapshot_ts": f"{day}T18:10:00Z",
                "video_id": vid,
                "title": title,
                "views": max(1, views // (len(DAYS) - i)),
            })
    return rows


SPEC = [
    ("v1", "سر الموبايل", "privacy", 900),
    ("v2", "الواي فاي", "privacy", 850),
    ("v3", "الصلاحيات", "privacy", 960),
    ("v4", "خبر تقني", "news", 100),
    ("v5", "مقارنة موبايلات", "news", 90),
    ("v6", "تحديث جديد", "news", 120),
    ("v7", "نصيحة سريعة", "tips", 400),
    ("v8", "حاجة غريبة", "tips", 450),
    ("v9", "فيديو انتشر", "tips", 2000),
]
INDEX = {vid: {"topic": topic, "hook": "", "slot": "", "series": ""} for vid, _t, topic, _v in SPEC}


class WeeklyDecisions(unittest.TestCase):
    def setUp(self):
        self.rows = write_csv(rows_for(SPEC))
        self.videos = weekly.latest_per_video(self.rows)
        self.text = weekly.render(self.videos, INDEX, self.rows, "2026-12-01")

    def test_repeats_winning_topic(self):
        self.assertIn("[repeat]", self.text)
        self.assertIn("privacy", self.text)

    def test_stops_losing_topic(self):
        self.assertIn("[stop]", self.text)
        self.assertIn("news", self.text)

    def test_outlier_becomes_series(self):
        self.assertIn("[series]", self.text)
        self.assertIn("فيديو انتشر", self.text)

    def test_median_is_reported(self):
        self.assertIn("متوسط المشاهدات", self.text)


class InsufficientData(unittest.TestCase):
    def test_small_sample_refuses_to_decide(self):
        spec = [("a", "x", "privacy", 100), ("b", "y", "news", 50)]
        rows = write_csv(rows_for(spec))
        text = weekly.render(weekly.latest_per_video(rows), {"a": {"topic": "privacy"}}, rows, "2026-12-01")
        self.assertIn("البيانات مش كافية", text)
        self.assertNotIn("[repeat]", text)

    def test_one_day_refuses_to_decide(self):
        rows = write_csv([r for r in rows_for(SPEC) if r["snapshot_date"] == DAYS[0]])
        text = weekly.render(weekly.latest_per_video(rows), INDEX, rows, DAYS[0])
        self.assertIn("البيانات مش كافية", text)


class Tags(unittest.TestCase):
    def test_untagged_videos_are_counted(self):
        rows = write_csv(rows_for(SPEC))
        text = weekly.render(weekly.latest_per_video(rows), {}, rows, "2026-12-01")
        self.assertIn("بدون توبيك", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
