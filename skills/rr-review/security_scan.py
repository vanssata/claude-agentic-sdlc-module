#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
Turn a claude-security report directory into facts for the reviewer's brief.

Usage: security_scan.py <report dir>

Prints the effort level, files read / total and each finding as
`<severity> <rule> file:line <message>`, bounded. A scan at low effort, or one that
read 0 files, is `not measured` and never "no findings". A missing or broken report
prints `not measured: <why>`; the exit code is always 0. Stdlib only.
"""
import glob
import json
import os
import sys

MAX_FINDINGS = 25
MAX_MESSAGE = 200
MEASURED_EFFORTS = ("medium", "high", "xhigh", "max")
SEVERITY = {"error": "HIGH", "warning": "MEDIUM", "note": "LOW", "none": "LOW"}


def _load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _first(directory, pattern):
    hits = sorted(glob.glob(os.path.join(directory, pattern)))
    return hits[0] if hits else None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _clip(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _finding(result, rules):
    if not isinstance(result, dict):
        return None
    rule = result.get("ruleId")
    if rule is None and isinstance(result.get("ruleIndex"), int) and 0 <= result["ruleIndex"] < len(rules):
        rule = _dict(rules[result["ruleIndex"]]).get("id")
    props = _dict(result.get("properties"))
    severity = str(props.get("severity") or SEVERITY.get(str(result.get("level")), "UNKNOWN")).upper()
    where = "unknown:0"
    locations = result.get("locations")
    if isinstance(locations, list) and locations:
        physical = _dict(_dict(locations[0]).get("physicalLocation"))
        uri = _dict(physical.get("artifactLocation")).get("uri")
        line = _dict(physical.get("region")).get("startLine")
        where = "%s:%s" % (uri or "unknown", line if isinstance(line, int) else 0)
    message = _dict(result.get("message")).get("text", "")
    return "%s %s %s %s" % (_clip(severity, 12), _clip(rule or "unknown", 60), _clip(where, 160), _clip(message, MAX_MESSAGE))


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def scan(directory):
    """Return the output lines for a report directory."""
    if not os.path.isdir(directory):
        return ["not measured: report directory not found"]
    sarif_path = _first(directory, "*.sarif")
    if not sarif_path:
        return ["not measured: no .sarif file in the report directory"]
    try:
        run = _load(sarif_path)["runs"][0]
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        return ["not measured: the SARIF file cannot be read (%s)" % type(exc).__name__]
    if not isinstance(run, dict):
        return ["not measured: the SARIF file has no run"]
    plugin = _dict(_dict(run.get("properties")).get("claudeSecurityPlugin"))
    revision_path = _first(directory, "*REVISION*.json")
    revision = {}
    if revision_path:
        try:
            revision = _dict(_load(revision_path))
        except (OSError, ValueError):
            revision = {}
    effort = plugin.get("effort") or revision.get("effort")
    effort = str(effort).lower() if isinstance(effort, str) else "unknown"
    shape = _dict(plugin.get("run_shape")) or _dict(revision.get("run_shape"))
    coverage = _dict(shape.get("research_coverage"))
    read, total = _count(coverage.get("files_read")), _count(coverage.get("files_total"))
    dispatched = _count(shape.get("researchers_dispatched"))
    reasons = []
    if effort not in MEASURED_EFFORTS:
        reasons.append("effort %s" % effort)
    if read is None:
        reasons.append("coverage unknown")
    elif read == 0:
        reasons.append("0 files read")
    if dispatched == 0:
        reasons.append("no researcher ran")
    lines = []
    if reasons:
        lines.append("not measured: %s; this is not evidence of no findings" % ", ".join(reasons))
    lines.append("effort: %s" % effort)
    lines.append("files read: %s / %s" % ("unknown" if read is None else read, "unknown" if total is None else total))
    rules = _dict(_dict(run.get("tool")).get("driver")).get("rules")
    rules = rules if isinstance(rules, list) else []
    results = run.get("results")
    results = results if isinstance(results, list) else []
    found = [line for line in (_finding(item, rules) for item in results) if line]
    if found:
        lines.append("findings: %d" % len(found))
        lines.extend(found[:MAX_FINDINGS])
        if len(found) > MAX_FINDINGS:
            lines.append("... %d more not shown" % (len(found) - MAX_FINDINGS))
    elif not reasons:
        lines.append("findings: 0")
    else:
        lines.append("findings: 0 reported, not measured")
    return lines


def main(argv):
    if len(argv) != 2:
        print("not measured: usage: security_scan.py <report dir>")
        return 0
    try:
        lines = scan(argv[1])
    except Exception as exc:  # pylint: disable=broad-except
        lines = ["not measured: unexpected report shape (%s)" % type(exc).__name__]
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
