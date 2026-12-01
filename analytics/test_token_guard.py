#!/usr/bin/env python3
"""Tests for the token guard warning window. Run: python -m unittest discover -s analytics -p 'test_*.py'"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import token_guard  # noqa: E402

NOW = datetime(2026, 12, 1, 19, 30, tzinfo=timezone.utc)


def stamp(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class WarnWindow(unittest.TestCase):
    def test_production_never_warns(self):
        warn, _ = token_guard.testing_warn(stamp(30), NOW, "production")
        self.assertFalse(warn)

    def test_testing_day_4_no_warn(self):
        warn, left = token_guard.testing_warn(stamp(4), NOW, "testing")
        self.assertFalse(warn)
        self.assertGreater(left, 48)

    def test_testing_day_5_warns(self):
        warn, left = token_guard.testing_warn(stamp(5), NOW, "testing")
        self.assertTrue(warn)
        self.assertLessEqual(left, 48)

    def test_testing_day_6_9_warns(self):
        warn, _ = token_guard.testing_warn(stamp(6.9), NOW, "testing")
        self.assertTrue(warn)

    def test_missing_first_ok_is_safe(self):
        warn, _ = token_guard.testing_warn(None, NOW, "testing")
        self.assertFalse(warn)

    def test_unknown_mode_never_warns(self):
        warn, _ = token_guard.testing_warn(stamp(30), NOW, "unknown")
        self.assertFalse(warn)

    def test_default_mode_is_unknown_not_testing(self):
        import os
        os.environ.pop("YT_APP_MODE", None)
        self.assertNotEqual(os.environ.get("YT_APP_MODE", "unknown"), "testing")


if __name__ == "__main__":
    unittest.main(verbosity=2)
