"""Where the notes live: the `.ai/` of the primary checkout, shared by every git worktree.

Standard library only and no riskrails import: the hooks load it by path under `python3 -I -S`.
It reads `.git`, `gitdir:` and `commondir` as files, as git does, because a process per call is
too dear for a hook and `git` may be missing. It never creates anything and never raises for a
filesystem or decoding problem.
"""
import os


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def _resolve(base, text):
    return os.path.realpath(os.path.join(base, text))


def _top(root):
    """The nearest directory at or above root that holds `.git`."""
    here = root
    while not os.path.lexists(os.path.join(here, ".git")):
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent
    return here


def _primary(top):
    """(primary checkout, reason) for the repository whose top is `top`; primary None if it is its own."""
    dot_git = os.path.join(top, ".git")
    if os.path.isdir(dot_git):
        return None, None
    line = _read(dot_git)
    if not line.startswith("gitdir:") or not line[7:].strip():
        return None, "the .git file here is malformed, so notes stay in this checkout"
    gitdir = _resolve(top, line[7:].strip())
    if not os.path.isdir(gitdir):
        return None, "the git directory this worktree links to is gone, so notes stay in this checkout"
    common_file = os.path.join(gitdir, "commondir")
    if not os.path.isfile(common_file):
        return None, None
    common = _resolve(gitdir, _read(common_file))
    if os.path.basename(common) != ".git" or not os.path.isdir(common):
        return None, "the repository of this worktree has no primary checkout beside its .git, so notes stay in this checkout"
    return os.path.dirname(common), None


def locate(root):
    """(home, reason): the directory that holds the notes' `.ai/`, and why it is not the primary's."""
    try:
        real = os.path.realpath(root)
        top = _top(real)
        if top is None:
            return root, None
        primary, reason = _primary(top)
        if primary is None:
            return root, reason
        home = os.path.normpath(os.path.join(primary, os.path.relpath(real, top)))
        if not os.path.isdir(os.path.join(home, ".ai")):
            return root, "the primary checkout has no .ai/ at this position, so notes stay in this checkout"
        return home, None
    except (OSError, ValueError):  # ValueError covers UnicodeDecodeError
        return root, "the git link of this checkout cannot be read, so notes stay in this checkout"
