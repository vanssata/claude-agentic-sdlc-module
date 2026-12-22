"""Checks for an explicitly submitted spec, including projects without task state."""
import os
import re
from pathlib import Path

from rr_state import fs, policy


def has_exclusions(lines):
    inside = False
    fence = None
    for line in lines:
        text = line.strip()
        if fence:
            if text.startswith(fence):
                fence = None
        elif text.startswith(("```", "~~~")):
            fence = text[:3]
        elif re.match(r"^#{1,6}\s", text):
            inside = text.strip("# ").casefold() == "not in version 1"
        elif inside and re.match(r"(?:[-*+]|\d+[.)])\s+\S", text):
            return True
    return False


def cmd_doc(args, root):
    config = policy.weight_policy(root).get("docs", {})
    cap = config.get("spec_max_lines", 250) if isinstance(config, dict) else None
    if type(cap) is not int or cap < 1:
        fs.die("docs.spec_max_lines must be a positive integer")
    path = Path(os.path.abspath(args.root)) / args.path
    facts = path.with_suffix(".facts.md")
    try:
        with path.open(encoding="utf-8") as handle:
            lines = handle.readlines()
        missing = args.research and (not facts.is_file() or not facts.read_text(encoding="utf-8").strip())
    except (OSError, UnicodeError) as exc:
        fs.die("cannot check spec: %s" % exc)
    size = f"{len(lines)}/{cap}"
    over = len(lines) > cap
    if over:
        print(f"SPEC_SIZE over {size} — move research facts to {facts.name} and cut to version 1")
    else:
        print(f"SPEC_SIZE ok {size}")
    exclusions = has_exclusions(lines)
    if not exclusions:
        print("SPEC_EXCLUSIONS add a Not in version 1 heading and list")
    if missing:
        print("SPEC_FACTS put research evidence in %s" % facts.name)
    if over or missing or not exclusions:
        raise SystemExit(3)
