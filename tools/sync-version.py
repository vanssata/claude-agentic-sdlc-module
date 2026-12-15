#!/usr/bin/env python3
"""Check or set the one version the riskrails package carries as six version keys in five files.

  tools/sync-version.py --check                  exit 0 when all six keys agree
  tools/sync-version.py --check --tag v3.0.1     also: the tag must equal package.json's version
  tools/sync-version.py 3.0.2                    rewrite the version in all six keys (five files)
  tools/sync-version.py ... --root DIR           act on the tree at DIR (default: this repository)

The five files: package.json, .claude-plugin/plugin.json, .claude-plugin/marketplace.json
(two "version" keys), .codex-plugin/plugin.json, .antigravity-plugin/plugin.json. Setting replaces only the value of
each "version" key, so every other byte survives. A version with no prerelease part
also rewrites each doc's own version (read from its badge, else its release-tag link,
else the version of the doc before it, README.md first) in `npx riskrails@V`, `badge/version-V-` and `releases/tag/vV` in README.md,
docs/installation.md and docs/getting-started.md (older versions in history lines
stay; --check compares them with package.json, skips a missing doc, and skips the
docs entirely for a prerelease). A version is X.Y.Z, optionally -prerelease. Exit 0 ok, 1 a mismatch, 2 a refused version or a usage error.
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("package.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
         ".codex-plugin/plugin.json", ".antigravity-plugin/plugin.json")
DOCS = ("README.md", "docs/installation.md", "docs/getting-started.md")
VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")
KEY = re.compile(r'("version"\s*:\s*")([^"]*)(")')


def read(root, name):
    """The text of one file, bytes kept (no newline translation)."""
    with open(os.path.join(root, name), encoding="utf-8", newline="") as fh:
        return fh.read()


def versions(root):
    """[(file, version)] for every "version" key in the five files (six keys)."""
    found = []
    for name in FILES:
        for match in KEY.finditer(read(root, name)):
            found.append((name, match.group(2)))
    return found


def doc_forms(version):
    """The three anchored forms of version as compiled patterns."""
    v = re.escape(version)
    end = r"(?![0-9A-Za-z]|[.-][0-9A-Za-z])"
    return [re.compile(r"(npx riskrails@)" + v + end),
            re.compile(r"(badge/version-)" + v + r"(?=-)"),
            re.compile(r"(releases/tag/v)" + v + end)]


def doc_mismatches(root, expected):
    """Docs holding a form of the version in which no occurrence is the current one."""
    bad = []
    anyver = [r"npx riskrails@\d+\.\d+\.\d+", r"badge/version-\d+\.\d+\.\d+", r"releases/tag/v\d+\.\d+\.\d+"]
    for name in DOCS:
        if not os.path.isfile(os.path.join(root, name)):
            continue
        text = read(root, name)
        for form, pattern in zip(doc_forms(expected), anyver):
            if re.search(pattern, text) and not form.search(text):
                bad.append(name)
                break
    return bad


def check(root, tag):
    """Exit status of --check; prints each file:version on a mismatch."""
    found = versions(root)
    pkg = [v for n, v in found if n == "package.json"]
    expected = pkg[0] if pkg else None
    bad = len(found) != 6 or any(v != expected for _, v in found)
    # a prerelease leaves the docs on the last release, as the setter does
    for name in doc_mismatches(root, expected) if expected and "-" not in expected else []:
        bad = True
        print("%s: version differs from package.json %s" % (name, expected))
    if tag is not None and tag.removeprefix("v") != expected:
        bad = True
        print("tag %s != package.json %s" % (tag, expected))
    if bad:
        for name, version in found:
            print("%s:%s" % (name, version))
    return 1 if bad else 0


def setv(root, version):
    """Rewrite every "version" value, and the three doc forms for a release version; returns 0."""
    if "-" not in version:
        current = None  # a doc with neither form (installation, getting-started) is on README's version
        for name in DOCS:
            if not os.path.isfile(os.path.join(root, name)):
                continue
            text = read(root, name)
            # the docs' own current version: the badge or release-tag form, never a history line
            cur = re.search(r"badge/version-(\d+\.\d+\.\d+)-", text) or re.search(r"releases/tag/v(\d+\.\d+\.\d+)(?![0-9A-Za-z])", text)
            current = cur.group(1) if cur else current
            if not current:
                continue
            for form in doc_forms(current):
                text = form.sub(lambda m: m.group(1) + version, text)
            with open(os.path.join(root, name), "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
    for name in FILES:
        text = KEY.sub(lambda m: m.group(1) + version + m.group(3), read(root, name))
        with open(os.path.join(root, name), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    return 0


def main(argv):
    """Entry point."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("version", nargs="?")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--tag")
    ap.add_argument("--root", default=ROOT)
    args = ap.parse_args(argv)
    if args.check == bool(args.version) or (args.tag and not args.check):
        ap.error("give either --check [--tag T] or a version")
    if args.check:
        return check(args.root, args.tag)
    if not VERSION.fullmatch(args.version):
        print("refused: %r is not X.Y.Z[-prerelease]" % args.version, file=sys.stderr)
        return 2
    return setv(args.root, args.version)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
