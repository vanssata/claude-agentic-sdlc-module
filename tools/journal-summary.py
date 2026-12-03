#!/usr/bin/env python3
"""Read-only summary of .ai/reports/<task>/ journals and state snapshots.

usage: tools/journal-summary.py <project-root> [--timeline TASK ...]

Read-only: prints report directories, the state snapshot fields and the journal
event counts per task; with --timeline, the dated stage transitions of the named
tasks. Used for docs/redesign-analysis-2026-10-24.md.
"""
import collections
import datetime
import glob
import json
import os
import sys


def parse_ts(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def load_events(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def db_reports(root):
    """{task id: (file names, state snapshot text or None, journal text or None)} of the tasks the
    database holds, as `state.py storage export --task T` reads them; {} for a project without one."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "ai-task"))
    sys.dont_write_bytecode = True
    try:
        import rr_store  # pylint: disable=import-outside-toplevel  # a database project only
    except ImportError:
        return {}
    if not rr_store.has_db(root):
        return {}
    try:
        con = rr_store.connect(root, "hook-read")
    except (ImportError, rr_store.StoreError):
        return {}
    try:
        ids = sorted({row[0] for row in con.execute("SELECT task_id FROM journal UNION SELECT task_id FROM docs"
                                                    " UNION SELECT task_id FROM tasks")})
        out = {}
        for task_id in ids:
            names = [row[0] for row in con.execute("SELECT name FROM docs WHERE task_id = ?", (task_id,))]
            row = con.execute("SELECT archived_state FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            lines = rr_store.journal_lines(con, task_id)
            if lines:
                names.append("events.jsonl")
            out[task_id] = (sorted(names), bytes(row[0]).decode("utf-8") if row and row[0] is not None else None,
                            b"".join(lines).decode("utf-8") if lines else None)
        return out
    finally:
        con.close()


def main():
    root = sys.argv[1]
    timeline = sys.argv[3:] if len(sys.argv) > 3 and sys.argv[2] == "--timeline" else []
    reports = sorted(glob.glob(os.path.join(root, ".ai", "reports", "T-*")))
    stored = {} if reports else db_reports(root)
    print("report dirs:", len(reports) or len(stored))
    for report in reports or sorted(stored):
        task_id = os.path.basename(report)
        files, snapshot_text, journal_text = stored.get(task_id) or (None, None, None)
        if files is None:
            files = sorted(os.listdir(report))
        print("==", task_id, " ".join(files))
        snapshot = os.path.join(report, "state.json")
        if snapshot_text is not None or (task_id not in stored and os.path.exists(snapshot)):
            if snapshot_text is None:
                with open(snapshot, encoding="utf-8") as handle:
                    state = json.load(handle)
            else:
                state = json.loads(snapshot_text)
            plan = state.get("approved_plan") or {}
            print("   tier=%s workflow=%s stage=%s created=%s updated=%s steps=%d review=%s test=%s e2e=%s security=%s"
                  % (state.get("risk_tier"), state.get("workflow"), state.get("current_stage"),
                     (state.get("created_at") or "")[:16], (state.get("updated_at") or "")[:16],
                     len(plan.get("steps") or []), state.get("review_status"), state.get("test_status"),
                     state.get("e2e_status"), state.get("security_status")))
            print("   goal:", (state.get("goal") or "")[:160])
        journal = os.path.join(report, "events.jsonl")
        if journal_text is not None or (task_id not in stored and os.path.exists(journal)):
            if journal_text is None:
                events = load_events(journal)
            else:
                events = [json.loads(line) for line in journal_text.splitlines() if line.strip()]
            stamps = [e["ts"] for e in events if e.get("ts")]
            minutes = round((parse_ts(stamps[-1]) - parse_ts(stamps[0])).total_seconds() / 60) if len(stamps) > 1 else 0
            tiers = [e.get("data", {}).get("tier") for e in events if e.get("event") == "tier_set"]
            print("   journal: %d events, %d min, tiers %s" % (len(events), minutes, tiers))
            print("   ", dict(collections.Counter(e.get("event") for e in events)))
            if os.path.basename(report) in timeline:
                prev = None
                for e in events:
                    if e.get("event") in ("handoff_written", "note"):
                        continue
                    stamp = parse_ts(e["ts"])
                    delta = "" if prev is None else "+%dm" % ((stamp - prev).total_seconds() / 60)
                    print("      %-6s %-16s %s" % (delta, e.get("event"), (e.get("detail") or "")[:110]))
                    prev = stamp


if __name__ == "__main__":
    main()
