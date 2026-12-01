#!/usr/bin/env python3
"""es-dev / analytics: token guard.

Catches a dead or dying YouTube token before the upload silently stops.
Runs one cheap live call per day and keeps its own state file so it can also
warn ~48h ahead when the app is still in Google's "Testing" mode (tokens die
about 7 days after consent there).

    python token_guard.py --state data/token_health.json --repo owner/repo
    python token_guard.py --self-test --state /tmp/th.json

Exit codes: 0 healthy, 1 warning (act within ~48h), 3 dead (uploads stopped).
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_stats import access_token, api, load_token  # noqa: E402

TESTING_DEATH_DAYS = 7
WARN_BEFORE_HOURS = 48


def load_state(path):
    if os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def save_state(path, state):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    json.dump(state, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def hours_since(iso, now):
    if not iso:
        return None
    try:
        then = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (now - then).total_seconds() / 3600


def testing_warn(first_ok_at, now, mode):
    """Pure decision for the 48h warning, so it can be tested without a live token.

    Only an explicitly declared Testing mode can trigger this. "unknown" never
    warns: assuming a mode is how a false alarm gets sent to the owner.
    """
    if mode != "testing":
        return False, None
    age_h = hours_since(first_ok_at, now) or 0.0
    left_h = TESTING_DEATH_DAYS * 24 - age_h
    return left_h <= WARN_BEFORE_HOURS, left_h


def alert(repo, dead, detail):
    if dead:
        return (f"[تنبيه توكن] {repo}: التوكن مات — الرفع واقف دلوقتي. "
                f"السبب: {detail}. المطلوب: إعادة توثيق من حساب جوجل.")
    return (f"[تنبيه توكن] {repo}: التوكن هيموت خلال ~48 ساعة. "
            f"السبب: {detail}. المطلوب: Publish app من جوجل كلاود قبل الموعد.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="data/token_health.json")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "local"))
    ap.add_argument("--app-mode", default=os.environ.get("YT_APP_MODE", "unknown"),
                    choices=["unknown", "testing", "production"],
                    help="declare the Google Cloud app mode; unknown = no expiry warning")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    state = load_state(args.state)
    mode = args.app_mode if args.app_mode != "unknown" else state.get("app_mode", "unknown")

    if args.self_test:
        state.update({"app_mode": "testing", "first_ok_at": "2026-11-26T00:00:00Z",
                      "last_ok_at": stamp, "consecutive_failures": 0})
        save_state(args.state, state)
        age_days = (hours_since(state["first_ok_at"], now) or 0) / 24
        print(f"self-test ok: mode=testing age={age_days:.1f}d -> {args.state}")
        return 0

    try:
        token = access_token(load_token())
        api("channels", {"part": "id", "mine": "true"}, token)
    except SystemExit as exc:
        detail = str(exc)
        state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
        state.update({"app_mode": mode, "last_check_at": stamp, "last_error": detail[:300]})
        save_state(args.state, state)
        print(f"TOKEN DEAD: {detail}", file=sys.stderr)
        print(alert(args.repo, True, detail[:120]))
        return 3
    except Exception as exc:  # noqa: BLE001
        detail = f"{type(exc).__name__}: {exc}"
        state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
        state.update({"app_mode": mode, "last_check_at": stamp, "last_error": detail[:300]})
        save_state(args.state, state)
        print(f"TOKEN CHECK FAILED: {detail}", file=sys.stderr)
        print(alert(args.repo, True, detail[:120]))
        return 3

    state.update({"app_mode": mode, "last_ok_at": stamp, "last_check_at": stamp,
                  "consecutive_failures": 0, "last_error": None})
    state.setdefault("first_ok_at", stamp)
    save_state(args.state, state)

    warn, left_h = testing_warn(state["first_ok_at"], now, mode)
    if warn:
        print(f"token alive but {left_h:.0f}h left in Testing mode")
        print(alert(args.repo, False, f"وضع Testing وفاضل {left_h:.0f} ساعة"))
        return 1
    print(f"token healthy ({args.repo}, mode={mode})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
