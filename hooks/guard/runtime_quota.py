"""Quota of the runtime gate (advice only): the numbers the Claude Code statusline payload and the newest
Codex rollout carry, and the record of them in the state file.

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import datetime as dt
import json
import math
import os
import time
from guard.runtime_conf import CFG
from guard.runtime_store import load, locked, save


def reset_epoch(value):
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
        epoch = float(value)
        return epoch / 1000 if epoch > 1e12 else epoch
    if isinstance(value, str) and value:
        try:
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


QUOTA_STALE = 24 * 3600


ROLLOUT_EVERY = 60


ROLLOUT_TAIL = 64 * 1024


def number(value):
    try:
        x = None if value is None else float(value)
    except (TypeError, ValueError):
        return None
    return x if x is None or math.isfinite(x) else None   # NaN/Infinity is no reading


def record_quota(weekly, five_hour, resets_at, source, seen_at=None):
    """Store what the runtime last said about the account's limits. A write
    happens only when a number moved or the record is a minute old, so a
    statusline that redraws every second does not rewrite the file each time."""
    weekly, five_hour = number(weekly), number(five_hour)
    if weekly is None and five_hour is None:
        return
    now = time.time()
    new = {"weekly_pct": weekly, "five_hour_pct": five_hour, "resets_at": int(resets_at or 0),
           "seen_at": int(seen_at or now), "source": source}
    old = load(CFG.QUOTA_STATE).get("quota")
    old = old if isinstance(old, dict) else {}
    same = all(old.get(k) == new[k] for k in ("weekly_pct", "five_hour_pct", "resets_at", "source"))
    if same and now - float(old.get("seen_at") or 0) < ROLLOUT_EVERY:
        return                                  # checked unlocked: a redraw that changes nothing takes no lock
    with locked(CFG.QUOTA_STATE):
        data = load(CFG.QUOTA_STATE)
        data["quota"] = new
        save(data, CFG.QUOTA_STATE)


def newest_rollout():
    """The newest rollout-*.jsonl in the three newest day directories."""
    root = os.path.join(CFG.HOME, "sessions")
    days = []
    for year in sorted(os.listdir(root), reverse=True) if os.path.isdir(root) else []:
        for month in sorted(os.listdir(os.path.join(root, year)), reverse=True):
            for day in sorted(os.listdir(os.path.join(root, year, month)), reverse=True):
                days.append(os.path.join(root, year, month, day))
                if len(days) == 3:
                    break
            if len(days) == 3:
                break
        if len(days) == 3:
            break
    files = [os.path.join(d, f) for d in days if os.path.isdir(d)
             for f in os.listdir(d) if f.startswith("rollout-") and f.endswith(".jsonl")]
    return max(files, key=os.path.getmtime) if files else None


def rollout_limits(path):
    """(weekly_pct, five_hour_pct, weekly resets_at, seen_at) from the last
    token_count event in the last 64 KB of a rollout, or None."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - ROLLOUT_TAIL))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if '"token_count"' not in line or '"rate_limits"' not in line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        limits = (event.get("payload") or {}).get("rate_limits") or {}
        weekly = five = None
        resets = 0
        for window in (limits.get("primary"), limits.get("secondary")):
            if not isinstance(window, dict):
                continue
            minutes = number(window.get("window_minutes")) or 0
            if minutes >= 7 * 24 * 60:
                weekly, resets = window.get("used_percent"), window.get("resets_at") or 0
            elif minutes:
                five = window.get("used_percent")
        if weekly is None and five is None:
            continue
        seen = reset_epoch(event.get("timestamp")) or os.path.getmtime(path)
        return weekly, five, reset_epoch(resets) or 0, seen
    return None


def refresh_codex_quota():
    """Read the newest rollout, at most once a minute."""
    with locked(CFG.QUOTA_STATE):
        data = load(CFG.QUOTA_STATE)
        if time.time() - float(data.get("quota_checked_at") or 0) < ROLLOUT_EVERY:
            return
        data["quota_checked_at"] = int(time.time())
        save(data, CFG.QUOTA_STATE)
    path = newest_rollout()
    found = rollout_limits(path) if path else None
    if found:
        record_quota(found[0], found[1], found[2], "rollout", seen_at=found[3])


def quota():
    if CFG.RUNTIME == "codex":
        refresh_codex_quota()
    q = load(CFG.QUOTA_STATE).get("quota")
    q = q if isinstance(q, dict) else {}
    now = time.time()
    seen = float(q.get("seen_at") or 0)
    resets = float(q.get("resets_at") or 0)
    return {
        "runtime": CFG.RUNTIME,
        "weekly_pct": q.get("weekly_pct"),
        "five_hour_pct": q.get("five_hour_pct"),
        "resets_at": int(resets),
        "seen_at": int(seen),
        "source": q.get("source"),
        "stale": not seen or now - seen > QUOTA_STALE or (resets and now > resets),
    }
