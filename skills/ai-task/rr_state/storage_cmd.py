"""storage_cmd: `state.py storage show / export / set / migrate` -- what the storage mode is, the record read out of its store, and the human's two ways to change the mode (docs/sdlc/specs/storage-modes.md, Design 7 and 9).

core: dsn_fingerprint, dsn_has_password, as_line, pick_lines, header, split_lines, canon, sha, verified, phase_no, open_decision_ids, track_target, safe_rel, make_item, row_item
shell: store_module, memory_module, memory_problems, remote_config, tree_bytes, backups, db_size, quick_check_result, unfinished_migration, show_facts, print_show, cmd_storage_show, use_db, open_db, read_file, walk_names, files_task_items, db_task_items, task_items, log_item, hot_items, task_ids, all_items, all_log_names, check_out, write_items, export_selection, cmd_storage_export, refuse, crash_at, storage_human, run_git, set_by, tracked_paths, sqlite_problem, mount_fstype, wal_problem, files_manifest, db_manifest, json_file, flight_refusals, plan_refusals, build_plan, print_plan, restore_hint, corrupt, open_migrate_db, source_bytes, db_bytes, put_journal, put_consent, put_db, put_file, copy_item, scan, mark_item, mark_phase, pending_items, phase_backup, phase_copy, phase_verify, phase_move, prune_empty, gitignore_overrides, flip, phase_flip, phase_finish, migrate_run, migrate_abort, finish_text, cmd_storage_set, migrate_target, cmd_storage_migrate, cmd_storage_sync, cmd_storage
"""
import hashlib
import io
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse

from rr_state import dialog, fs, task
from rr_state import runtime as rr_runtime

# rr_store.py sits beside state.py; the entry puts that directory on sys.path.
try:
    import rr_store
except ImportError:                       # an old install that shipped state.py alone
    rr_store = None
try:
    import memory_store                   # the memory record's packages; beside state.py as rr_store is
except ImportError:
    memory_store = None
try:
    import memory_remote                  # the Postgres sync; it loads psycopg only inside its functions
except ImportError:
    memory_remote = None

ENV_DSN = "RISKRAILS_DB_URL"
WHAT = ("task.md", "journal", "state", "docs", "all")
LOG_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
PASSWORD_RE = re.compile(r"(?:^|[\s?&;])password\s*=", re.I)


def dsn_fingerprint(dsn):
    """Eight hex digits that tell two DSNs apart and tell nothing about either."""
    return hashlib.sha256(dsn.encode("utf-8")).hexdigest()[:8]


def dsn_has_password(dsn):
    """True when the DSN carries a password: `user:pw@host`, or a `password=` key."""
    try:
        if urllib.parse.urlsplit(dsn).password:
            return True
    except ValueError:
        pass
    return bool(PASSWORD_RE.search(dsn))


def as_line(raw):
    """One stored journal or consent line as the file holds it: ends in a newline."""
    return raw if raw.endswith(b"\n") else raw + b"\n"


def pick_lines(data, pattern=None, tail=None):
    """The lines of a log that match `pattern` (a compiled regex), then the last `tail` of them.
    Neither given: the bytes as they are."""
    if pattern is None and tail is None:
        return data
    lines = data.splitlines(keepends=True)
    if pattern is not None:
        lines = [line for line in lines if pattern.search(line.decode("utf-8", "replace"))]
    if tail is not None:
        lines = lines[-tail:] if tail else []
    return b"".join(as_line(line) for line in lines)


def header(name):
    return b"==> " + name.encode("utf-8", "replace") + b" <==\n"


def store_module():
    if rr_store is None:
        fs.die("rr_store.py is missing beside state.py: re-run `npx riskrails`")
    return rr_store


def memory_module():
    if memory_store is None:
        fs.die("memory_store.py is missing beside state.py: re-run `npx riskrails`")
    return memory_store


def remote_config(root):
    """Where the DSN comes from, never the DSN: the env var wins over .ai/local/storage.json."""
    dsn, via = os.environ.get(ENV_DSN, "").strip(), "env"
    problem = None
    if not dsn:
        via = "file"
        path = os.path.join(root, store_module().LOCAL_REL)
        try:
            mode = os.stat(path).st_mode & 0o777
            if mode & 0o077:
                problem = "%s is mode %04o, readable by others: chmod 600 it, it holds the remote's URL (sync refuses it)" \
                    % (store_module().LOCAL_REL, mode)
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            url = (data.get("remote") or {}).get("url") if isinstance(data, dict) else None
            dsn = url.strip() if isinstance(url, str) else ""
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, RecursionError) as exc:
            problem = "%s unreadable: %s" % (store_module().LOCAL_REL, exc.__class__.__name__)
    if not dsn:
        return {"configured": False, "via": None, "fingerprint": None, "password": False, "problem": problem}
    return {"configured": True, "via": via, "fingerprint": dsn_fingerprint(dsn),
            "password": dsn_has_password(dsn), "problem": problem}


def tree_bytes(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for base, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return total


def backups(root):
    """The entries under .ai/local/backup/ with their size (F15)."""
    base = os.path.join(root, ".ai", "local", "backup")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [{"name": name, "bytes": tree_bytes(os.path.join(base, name))} for name in names]


def db_size(root):
    try:
        return os.path.getsize(store_module().db_path(root))
    except OSError:
        return None


def quick_check_result(root):
    """(problems, error): PRAGMA quick_check on the existing database, read-only. A store that cannot be
    opened is a problem too; only the class of the failure is named."""
    store = store_module()
    try:
        con = store.connect(root, "hook-read")
    except store.StoreError as exc:
        return [str(exc)], exc.code
    except ImportError:
        return ["python has no sqlite3"], 3
    try:
        return store.quick_check(con), 3
    except Exception as exc:  # pylint: disable=broad-except
        return ["quick_check failed: %s" % exc.__class__.__name__], 3
    finally:
        con.close()


def unfinished_migration(root):
    """The migration that has no finished_at, as {id, from_mode, to_mode, phase, started_at, backup}, or None.
    Read-only; a store that cannot be read has none to show (`show --check` says why)."""
    store = store_module()
    if not store.has_db(root):
        return None
    try:
        con = store.connect(root, "hook-read")
    except (store.StoreError, ImportError):
        return None
    try:
        row = con.execute("SELECT id, from_mode, to_mode, phase, started_at, backup FROM migrations"
                          " WHERE finished_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
    except Exception:  # pylint: disable=broad-exception-caught  # an unreadable store is reported by --check
        return None
    finally:
        con.close()
    return dict(zip(("id", "from_mode", "to_mode", "phase", "started_at", "backup"), row)) if row else None


def show_facts(root, check):
    store = store_module()
    found = store.mode(root)
    exists = store.has_db(root)
    facts = {"mode": found["mode"], "explicit": found["explicit"], "store": found["store"],
             "git": found["git"], "project_id": found["project_id"], "problem": found["problem"],
             "database": {"path": store.DB_REL, "exists": exists, "bytes": db_size(root) if exists else None},
             "backups": backups(root), "remote": remote_config(root)}
    unfinished = unfinished_migration(root)
    if unfinished:
        facts["migration"] = unfinished
    facts["exit"] = 0
    if check:
        problems, code = quick_check_result(root) if exists else ([], 0)
        facts["check"] = {"ran": exists, "problems": problems}
        facts["exit"] = code if problems else 0
    return facts


def print_show(facts):
    out = ["mode: %s (%s)" % (facts["mode"], "explicit" if facts["explicit"]
                              else "no .ai/policies/storage.json: today's behaviour"),
           "store: %s" % facts["store"], "git: %s" % facts["git"]]
    if facts["project_id"]:
        out.append("project_id: %s" % facts["project_id"])
    if facts["problem"]:
        out.append("problem: %s" % facts["problem"])
    db = facts["database"]
    out.append("database: %s (%d bytes)" % (db["path"], db["bytes"]) if db["exists"]
               else "database: %s not present" % db["path"])
    mig = facts.get("migration")
    if mig:
        out.append("migration: unfinished %s -> %s at %s since %s: 'state.py storage migrate --resume' finishes it, "
                   "'--abort' drops it (before the flip)" % (mig["from_mode"], mig["to_mode"], mig["phase"],
                                                              mig["started_at"]))
    if facts["backups"]:
        out.append("backups: %d under .ai/local/backup/" % len(facts["backups"]))
        out.extend("  %s (%d bytes)" % (b["name"], b["bytes"]) for b in facts["backups"])
    else:
        out.append("backups: none")
    remote = facts["remote"]
    if remote["configured"]:
        out.append("remote: configured via %s (fingerprint %s)" % (remote["via"], remote["fingerprint"]))
        if remote["password"]:
            out.append("warning: the DSN carries a password; keep it in ~/.pgpass or PGPASSFILE instead")
    else:
        out.append("remote: not configured")
    if remote["problem"]:
        out.append("problem: %s" % remote["problem"])
    check = facts.get("check")
    if check:
        out.append("check: %s" % ("not run, no database" if not check["ran"]
                                  else "ok" if not check["problems"] else "%d problem(s)" % len(check["problems"])))
        out.extend("  %s" % line for line in check["problems"])
    print("\n".join(out))


def cmd_storage_show(args, root, rt=rr_runtime.Runtime()):
    """Read-only. Prints the mode and what is on disk; --check adds PRAGMA quick_check, a problem exits 3."""
    del rt
    facts = show_facts(root, args.check)
    if args.json:
        print(json.dumps({k: v for k, v in facts.items() if k != "exit"}, ensure_ascii=False))
    else:
        print_show(facts)
    sys.exit(facts["exit"])


def use_db(root):
    """The record is read from the database when the mode says db and the file is there; the files
    otherwise (a mode flipped by a pull, a database not yet built)."""
    store = store_module()
    return store.mode(root)["store"] == "db" and store.has_db(root)


def open_db(root):
    store = store_module()
    try:
        return store.connect(root, "hook-read")
    except store.StoreError as exc:
        fs.die(str(exc), exc.code)
    except ImportError:
        fs.die("python has no sqlite3", 3)
    return None


def read_file(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def walk_names(base):
    """Relative names of the files under `base`, sorted."""
    names = []
    for here, _dirs, files in os.walk(base):
        names.extend(os.path.relpath(os.path.join(here, f), base) for f in files)
    return sorted(names)


def files_task_items(root, task_id, wanted):
    """(name, bytes) of a task's record read from the files, through the fs choke points."""
    items = []
    paths = {"task.md": fs.task_md_path(root, {"task_id": task_id}), "journal": fs.journal_path(root, task_id),
             "state": os.path.join(fs.logs_dir(root, task_id), "state.json")}
    for key in ("task.md", "journal", "state"):
        if key in wanted:
            data = read_file(paths[key])
            if data is not None:
                items.append((os.path.basename(paths[key]), data))
    if "docs" in wanted:
        base = os.path.dirname(paths["task.md"])
        for name in walk_names(base):
            if name not in ("task.md", "events.jsonl"):
                items.append((name, read_file(os.path.join(base, name)) or b""))
    return items


def db_task_items(root, task_id, wanted):
    """The same items, read from the database."""
    con = open_db(root)
    store = store_module()
    try:
        items = []
        if "task.md" in wanted:
            data = store.doc_get(con, task_id, "task.md")
            if data is not None:
                items.append(("task.md", data))
        if "journal" in wanted:
            lines = store.journal_lines(con, task_id)
            if lines:
                items.append(("events.jsonl", b"".join(as_line(line) for line in lines)))
        if "state" in wanted:
            row = con.execute("SELECT archived_state FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if row and row[0] is not None:
                items.append(("state.json", bytes(row[0])))
        if "docs" in wanted:
            for (name,) in con.execute("SELECT name FROM docs WHERE task_id = ? ORDER BY name", (task_id,)):
                if name != "task.md":
                    items.append((name, store.doc_get(con, task_id, name)))
        return items
    finally:
        con.close()


def task_items(root, task_id, what):
    wanted = {"task.md", "journal", "state", "docs"} if what == "all" else {what}
    return (db_task_items if use_db(root) else files_task_items)(root, task_id, wanted)


def log_item(root, task_id, name):
    """One log of a task, whole, or None."""
    if use_db(root):
        con = open_db(root)
        try:
            return store_module().log_get(con, task_id, name)
        finally:
            con.close()
    return read_file(os.path.join(fs.logs_dir(root, task_id), name))


def hot_items(root, handoff, consent):
    """The hot state that is not a task's: handoff.md and the consent ledger."""
    items = []
    if use_db(root):
        store = store_module()
        con = open_db(root)
        try:
            if handoff:
                body = store.hot_get(con, "handoff")
                if body is not None:
                    items.append(("handoff.md", body))
            lines = store.consent_lines(con) if consent else []
            if lines:                         # files mode emits no consent.jsonl when there is none
                items.append(("consent.jsonl", b"".join(as_line(line) for line in lines)))
        finally:
            con.close()
        return items
    for wanted, name, path in ((handoff, "handoff.md", fs.handoff_path(root)),
                               (consent, "consent.jsonl", fs.ledger_path(root))):
        data = read_file(path) if wanted else None
        if data is not None:
            items.append((name, data))
    return items


def task_ids(root):
    """Every task with a record: a directory under .ai/reports/ or .ai/state/logs/, or a row of the database."""
    ids = set()
    for base in (os.path.join(root, ".ai", "reports"), os.path.join(root, ".ai", "state", "logs")):
        try:
            ids.update(n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n)))
        except OSError:
            pass
    if use_db(root):
        con = open_db(root)
        try:
            for table in ("docs", "journal", "logs", "tasks"):
                ids.update(r[0] for r in con.execute("SELECT DISTINCT task_id FROM %s" % table))
        finally:
            con.close()
    return sorted(i for i in ids if task.TASK_ID_RE.match(i))


def all_items(root):
    items = hot_items(root, True, True)
    for task_id in task_ids(root):
        items.extend(("%s/%s" % (task_id, n), d) for n, d in task_items(root, task_id, "all"))
        for name in all_log_names(root, task_id):
            data = log_item(root, task_id, name)
            if data is not None and name != "state.json":
                items.append(("%s/logs/%s" % (task_id, name), data))
    return items


def all_log_names(root, task_id):
    names = set(walk_names(fs.logs_dir(root, task_id)))
    if use_db(root):
        con = open_db(root)
        try:
            names.update(r[0] for r in con.execute("SELECT name FROM logs WHERE task_id = ?", (task_id,)))
        finally:
            con.close()
    return sorted(n for n in names if n != ".gitignore")


def check_out(root, out):
    """--out inside the tree is allowed only for a path git ignores: an export holds the consent ledger and
    handoffs, which must not slip into a commit."""
    base, target = os.path.realpath(root), os.path.realpath(out)
    if target != base and not target.startswith(base + os.sep):
        return
    rel = os.path.relpath(target, base)
    probe = "x" if rel == "." else os.path.join(rel, "x")
    try:
        ignored = subprocess.run(["git", "-C", base, "check-ignore", "-q", "--", probe], check=False,
                                 capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ignored = False
    if not ignored:
        fs.die("--out %s is inside the project and not git-ignored: pick a path outside it or an ignored one "
               "such as .ai/local/export" % out)


def write_items(items, out):
    """To stdout (`-`, with a `==> name <==` line before each when there are several) or under `out`."""
    if out == "-":
        many = len(items) > 1
        for name, data in items:
            if many:
                sys.stdout.buffer.write(header(name))
            sys.stdout.buffer.write(as_line(data) if many and data else data)
        sys.stdout.buffer.flush()
        return
    base = os.path.realpath(out)
    for name, data in items:
        target = os.path.realpath(os.path.join(base, name))
        if not target.startswith(base + os.sep):
            fs.die("refusing to write %r outside %s" % (name, out))
        os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    print("exported %d file(s) to %s" % (len(items), out), file=sys.stderr)


def export_selection(args):
    """The items the arguments ask for, or exit 2 for a combination that makes no sense."""
    if args.task is None and (args.what or args.log or args.grep or args.tail is not None):
        fs.die("--what, --log, --grep and --tail go with --task", 2)
    if (args.grep or args.tail is not None) and not args.log:
        fs.die("--grep and --tail need --log NAME", 2)
    if args.log and args.what:
        fs.die("--log and --what are two different exports: give one", 2)
    if args.tail is not None and args.tail < 0:
        fs.die("--tail takes a number of lines, 0 or more", 2)
    if args.what and args.what not in WHAT:
        fs.die("--what takes one of %s" % ", ".join(WHAT), 2)
    pattern = None
    if args.grep:
        try:
            pattern = re.compile(args.grep)
        except re.error as exc:
            fs.die("--grep is not a regular expression: %s" % exc, 2)
    if args.log and not LOG_NAME_RE.match(args.log):
        fs.die("--log takes a file name, not %r" % args.log, 2)
    return pattern


def cmd_storage_export(args, root, rt=rr_runtime.Runtime()):
    """Read-only: the record out of the active store, byte for byte. Exit 1 when there is nothing to export."""
    del rt
    pattern = export_selection(args)
    if args.task is not None:
        task.valid_task_id(args.task, "--task")
        if args.log:
            data = log_item(root, args.task, args.log)
            items = [] if data is None else [(args.log, pick_lines(data, pattern, args.tail))]
        else:
            items = task_items(root, args.task, args.what or "all")
    elif args.all:
        items = all_items(root)
    else:
        items = hot_items(root, args.handoff, args.consent)
    if not items:
        fs.die("nothing to export for that selection")
    if args.out != "-":
        check_out(root, args.out)
    write_items(items, args.out)


# ----------------------------------------------------------------------------- set and migrate
#
# Read by the human who runs `storage set` or `storage migrate`, and by the model that reads their output.
# The phases are the spec's M1..M7 (Design 7): every one is recorded in the database's `migrations` and
# `migration_items`, so a crash at any point is finished by --resume with no row lost and none doubled.

REFUSED = "STORAGE_REFUSED — "
WAL_FS = ("nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "drvfs", "vboxsf")
# the managed .gitignore block's lines, and a path that tells whether git honours each of them
PROBES = {"docs/sdlc/intent/*.questions.md": "docs/sdlc/intent/x.questions.md",
          ".ai/state/logs/": ".ai/state/logs/x/x.log", ".ai/memory/": ".ai/memory/x.jsonl",
          ".ai/reports/": ".ai/reports/x/task.md"}
HOT_FILES = ((".ai/state/handoff.md", "handoff"), (".ai/state/consent.jsonl", "consent"))
SESSION_REL = ".ai/state/session.json"
ITEM_COLUMNS = ("copied_at", "verified_at", "moved_at")


def split_lines(data):
    """The lines of a log, split on newlines only (a carriage return belongs to its line)."""
    return io.BytesIO(data).readlines()


def canon(kind, data):
    """The bytes an item is stored as: a journal or consent line always ends in a newline, the rest as it is."""
    if kind in ("journal", "consent"):
        return b"".join(as_line(line) for line in split_lines(data))
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verified(kind, src, dst, to_db):
    """Does the copy hold the source? A journal may hold more lines than the file (it kept growing), a
    consent copy holds every source line among others; everything else must be equal."""
    if src is None or dst is None:
        return False
    if to_db and kind == "journal":
        return dst.startswith(src)
    if to_db and kind == "consent":
        return set(split_lines(src)) <= set(split_lines(dst))
    return src == dst


def phase_no(phase):
    """3 for 'M3'; 0 for anything else."""
    return int(phase[1:]) if phase[:1] == "M" and phase[1:].isdigit() else 0


def open_decision_ids(doc):
    opened = doc.get("open")
    return [d.get("id", "?") if isinstance(d, dict) else "?" for d in opened] if isinstance(opened, list) else []


def track_target(rel):
    """What `git rm -r --cached` names for a tracked item: its task's directory, or the file."""
    parts = rel.split("/")
    if parts[:2] == [".ai", "reports"]:
        return "/".join(parts[:3])
    return "/".join(parts[:4]) if parts[:3] == [".ai", "state", "logs"] else rel


def safe_rel(name):
    """A name a task's document or log can have: relative, normal, inside the task's directory."""
    return name not in ("", ".") and posixpath.normpath(name) == name and not name.startswith(("/", "../")) \
        and name != ".."


def refuse(text):
    fs.die(REFUSED + text, 9)


def crash_at(phase):
    """AI_STORAGE_CRASH_AT=M1..M7: the process ends here at once, as a power cut would. For tests."""
    if os.environ.get("AI_STORAGE_CRASH_AT") == phase:
        os._exit(86)  # pylint: disable=protected-access


def storage_human(root, what, rt=rr_runtime.Runtime(), allow_dialog=False):
    """`set` and `migrate --apply|--resume|--abort` are the human's, as `memory enable` is: a terminal outside
    any agent session or AI_UNATTENDED. Only `migrate --to <mode> --apply` passes allow_dialog: the exact command the
    human picked in /rr-setup's storage round is their answer (WP8). Returns the route for storage.json's `via`;
    else exit 5 and the command."""
    via, why = dialog.human_route(root, allow_dialog=allow_dialog, rt=rt)
    if via is None:
        cmd = " ".join(shlex.quote(a) for a in sys.argv[sys.argv.index("storage"):]) if "storage" in sys.argv \
            else "storage %s" % what
        fs.die("APPROVAL_REFUSED — 'storage %s' is the human's, from their own terminal:\n  python3 %s --root %s "
               "%s\nRefused because %s." % (what, shlex.quote(fs.ENTRY), shlex.quote(root), cmd, why), 5)
    return via


def run_git(root, *args):
    """(exit code, stdout) of one git call, outside any write transaction; (128, b"") when git cannot run."""
    try:
        done = subprocess.run(["git", "-C", root] + list(args), check=False, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return 128, b""
    return done.returncode, done.stdout


def set_by(root):
    code, out = run_git(root, "config", "user.name")
    return (out.decode("utf-8", "replace").strip() if code == 0 else "") or os.environ.get("USER") or "unknown"


def tracked_paths(root):
    """The record's paths git tracks, as project-relative names: a tracked original is copied, never removed."""
    code, out = run_git(root, "ls-files", "-z", "--", ".ai/reports", ".ai/state", ".ai/memory")
    if code != 0:
        return set()
    return {p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p}


def sqlite_problem():
    """F6: the hooks run `python3 -I -S`, so the database modes need sqlite3 there too."""
    try:
        done = subprocess.run([sys.executable, "-I", "-S", "-c", "import sqlite3"], check=False,
                              capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return "python3 could not be started to test `python3 -I -S -c 'import sqlite3'`"
    return None if done.returncode == 0 else \
        "`python3 -I -S -c 'import sqlite3'` fails here: the database modes need sqlite3 in the hooks' interpreter"


def mount_fstype(path):
    """The file system type of the mount `path` is on, from /proc/mounts; None where it cannot be read."""
    best, kind = "", None
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return None
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        mount = parts[1].replace("\\040", " ")
        if (path == mount or path.startswith(mount.rstrip("/") + "/")) and len(mount) >= len(best):
            best, kind = mount, parts[2]
    return kind


def wal_problem(root):
    """F12: WAL needs shared memory the network and Windows-mounted file systems do not give."""
    real = os.path.realpath(root)
    kind = mount_fstype(real)
    if kind in WAL_FS or re.match(r"^/mnt/[a-z](/|$)", real):
        return "SQLite's WAL journal is unsafe on this file system (%s at %s): keep the project on a local disk" % (
            kind or "a Windows drive", real)
    return None


def make_item(rel, kind, task_id, name, data, tracked):
    stored = canon(kind, data)
    return {"rel": rel, "kind": kind, "task": task_id, "name": name, "sha": sha(stored), "bytes": len(stored),
            "tracked": rel in tracked}


def row_item(rel, kind, sha_, size, tracked):
    """The item a migration_items row names: the task and the name come back out of the path."""
    parts = rel.split("/")
    if parts[:2] == [".ai", "reports"]:
        task_id, name = parts[2], "/".join(parts[3:])
    elif parts[:3] == [".ai", "state", "logs"]:
        task_id, name = parts[3], "/".join(parts[4:])
    else:
        task_id, name = None, parts[-1]
    return {"rel": rel, "kind": kind, "task": task_id, "name": name, "sha": sha_, "bytes": size,
            "tracked": bool(tracked)}


def files_manifest(root):
    """(items, skipped): every file of the record the files store holds. A name that is not a task's, and
    a symlink, is skipped and stays where it is."""
    tracked, items, skipped = tracked_paths(root), [], []
    for top, journal_name, state_name in ((".ai/reports", "events.jsonl", None), (".ai/state/logs", None, "state.json")):
        base = os.path.join(root, *top.split("/"))
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for task_id in names:
            full = os.path.join(base, task_id)
            if not os.path.isdir(full):
                continue                      # .ai/state/logs/.gitignore
            if os.path.islink(full) or not task.TASK_ID_RE.match(task_id):
                skipped.append("%s/%s" % (top, task_id))
                continue
            for name in walk_names(full):
                rel = "%s/%s/%s" % (top, task_id, name.replace(os.sep, "/"))
                data = None if os.path.islink(os.path.join(full, name)) else read_file(os.path.join(full, name))
                if data is None:
                    skipped.append(rel)
                    continue
                kind = "journal" if name == journal_name else "state" if name == state_name else \
                    "doc" if top == ".ai/reports" else "log"
                items.append(make_item(rel, kind, task_id, name.replace(os.sep, "/"), data, tracked))
    for rel, kind in HOT_FILES:
        data = None if os.path.islink(os.path.join(root, rel)) else read_file(os.path.join(root, rel))
        if data is not None:
            items.append(make_item(rel, kind, None, os.path.basename(rel), data, tracked))
    for name in memory_module().package_files(root):
        rel = ".ai/memory/" + name
        path = os.path.join(root, *rel.split("/"))
        data = None if os.path.islink(path) else read_file(path)
        if data is None:
            skipped.append(rel)
        else:
            items.append(make_item(rel, "memory", None, name, data, tracked))
    return items, skipped


def memory_problems(root, items):
    """The parse problems of the memory packages among `items`, as texts naming the file and the line."""
    out = []
    for it in items:
        if it["kind"] != "memory":
            continue
        head, _, found = memory_module().mf.parse_package(source_bytes(root, it), it["name"])
        out.extend("%s line %d: %s" % (it["rel"], line, what) for line, what in found)
        if head is None and not found:
            out.append("%s line 1: empty package" % it["rel"])
    return out


def db_manifest(con):
    """(items, skipped): the files the database's record would write, under the paths files mode uses."""
    store = store_module()
    items, skipped, ids = [], [], set()
    for table in ("docs", "journal", "logs", "tasks"):
        ids.update(r[0] for r in con.execute("SELECT DISTINCT task_id FROM %s" % table))
    for task_id in sorted(ids):
        if not task.TASK_ID_RE.match(task_id):
            skipped.append("task %s" % task_id)
            continue
        found = [("doc", name, ".ai/reports") for (name,) in
                 con.execute("SELECT name FROM docs WHERE task_id = ? ORDER BY name", (task_id,))]
        found += [("log", name, ".ai/state/logs") for (name,) in
                  con.execute("SELECT name FROM logs WHERE task_id = ? ORDER BY name", (task_id,))]
        if store.journal_lines(con, task_id):
            found.append(("journal", "events.jsonl", ".ai/reports"))
        if con.execute("SELECT 1 FROM tasks WHERE task_id = ? AND archived_state IS NOT NULL", (task_id,)).fetchone():
            found.append(("state", "state.json", ".ai/state/logs"))
        for kind, name, top in found:
            if not safe_rel(name):
                skipped.append("%s/%s: unsafe name" % (task_id, name))
                continue
            item = {"kind": kind, "task": task_id, "name": name}
            data = db_bytes(con, item)
            items.append(make_item("%s/%s/%s" % (top, task_id, name), kind, task_id, name, data or b"", set()))
    for rel, kind in HOT_FILES:
        item = {"kind": kind, "task": None, "name": os.path.basename(rel)}
        data = db_bytes(con, item)
        if data:
            items.append(make_item(rel, kind, None, item["name"], data, set()))
    for name, data in sorted(memory_module().export_packages(con).items()):
        if safe_rel(name):
            items.append(make_item(".ai/memory/" + name, "memory", None, name, data, set()))
        else:
            skipped.append("memory/%s: unsafe name" % name)
    return items, skipped


def json_file(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def flight_refusals(root):
    """A task in flight, or a decision still open, in either store: it would finish in the store it began in."""
    store, out = store_module(), []
    tail = "'state.py close' (or 'close --abandon') first; a task finishes in the store it started in"
    if os.path.exists(fs.state_path(root)):
        out.append("task %s is in flight in the files store: %s"
                   % (json_file(fs.state_path(root)).get("task_id") or "(state.json unreadable)", tail))
    for did in open_decision_ids(json_file(fs.decision_path(root))):
        out.append("decision %s is open in the files store: settle it first ('state.py decision settle', or the "
                   "dialog); a decision is answered in the store it was asked in" % did)
    if store.has_db(root):
        try:
            con = store.connect(root, "hook-read")
        except (store.StoreError, ImportError):
            return out
        try:
            row = con.execute("SELECT task_id FROM hot WHERE slot = 'state'").fetchone()
            if row:
                out.append("task %s is in flight in the db store: %s" % (row[0], tail))
            body = store.hot_get(con, "decision")
            for did in open_decision_ids(json.loads(body.decode("utf-8")) if body else {}):
                out.append("decision %s is open in the db store: settle it first" % did)
        except Exception:  # pylint: disable=broad-exception-caught  # a store that cannot answer is the check's to report
            pass
        finally:
            con.close()
    return out


def plan_refusals(root, found, to, items):
    """Everything M1 refuses on, as texts: no write has happened yet."""
    store = store_module()
    out = flight_refusals(root)
    to_db, from_db = store.store_of(to) == "db", found["store"] == "db"
    if to_db or from_db:
        out.extend(p for p in (sqlite_problem(), wal_problem(root) if to_db else None) if p)
    need = 2 * sum(it["bytes"] for it in items)
    if items and shutil.disk_usage(root).free < need:
        out.append("free space is under twice the record (%d bytes needed): free some, then run again" % need)
    if not from_db:
        out.extend("memory package has a problem, nothing is moved until it is fixed or moved aside: " + p
                   for p in memory_problems(root, items))
    if from_db:
        for it in items:
            data = read_file(os.path.join(root, *it["rel"].split("/")))
            if data is not None and sha(data) != it["sha"]:
                out.append("%s exists and differs from the database's copy: move it aside, then run again" % it["rel"])
    try:
        store.gitignore_plan(root, to)
    except store.StoreError as exc:
        out.append(str(exc)[len(REFUSED):] if str(exc).startswith(REFUSED) else str(exc))
    return out


def build_plan(root, found, to, row=None):
    """What a migration to `to` would move, and what refuses it. A resumed one (`row`) plans from its own
    from_mode, because the flip may have changed the mode already."""
    store = store_module()
    frm = {"mode": row["from_mode"], "store": store.store_of(row["from_mode"])} if row else found
    items, skipped = [], []
    if frm["store"] != store.store_of(to) or row:
        if frm["store"] == "files":
            items, skipped = files_manifest(root)
        elif store.has_db(root):
            con = open_db(root)
            try:
                items, skipped = db_manifest(con)
            finally:
                con.close()
    refusals = [] if row and phase_no(row["phase"]) >= 5 else plan_refusals(root, frm, to, items)
    return {"from": frm["mode"], "to": to, "direction": frm["store"], "items": items, "skipped": skipped,
            "refusals": refusals}


def print_plan(plan, dry):
    kinds = {}
    for it in plan["items"]:
        count, size = kinds.get(it["kind"], (0, 0))
        kinds[it["kind"]] = (count + 1, size + it["bytes"])
    out = ["storage migrate %s -> %s%s" % (plan["from"], plan["to"], " (dry run: nothing is written)" if dry else ""),
           "manifest: %d item(s), %d bytes, %d tracked by git (copied, never removed)"
           % (len(plan["items"]), sum(it["bytes"] for it in plan["items"]),
              sum(1 for it in plan["items"] if it["tracked"]))]
    out.extend("  %s: %d (%d bytes)" % (kind, count, size) for kind, (count, size) in sorted(kinds.items()))
    out.extend("skipped, stays where it is: %s" % s for s in plan["skipped"])
    out.extend("refused: %s" % r for r in plan["refusals"])
    print("\n".join(out))


def restore_hint(root):
    names = sorted(b["name"] for b in backups(root) if b["name"].endswith(".tar"))
    if not names:
        return "no backup exists under .ai/local/backup/ yet: keep a copy of .ai/local/riskrails.sqlite3 aside"
    path = os.path.join(root, ".ai", "local", "backup", names[-1])
    return "restore from the newest backup: move .ai/local/riskrails.sqlite3 aside, then\n  tar -xf %s -C %s" % (
        shlex.quote(path), shlex.quote(root))


def corrupt(root, why):
    fs.die("the store database is corrupt (%s); nothing was changed.\n%s" % (why, restore_hint(root)), 3)


def open_migrate_db(root):
    """The migration's connection: creates the file for a move into the database, exit 3 for a locked or
    corrupt one (the corrupt one with the restore command), 9 where WAL does not work."""
    store = store_module()
    try:
        return store.connect(root, "migrate")
    except ImportError:
        refuse("python has no sqlite3, and the database modes need it")
    except store.StoreError as exc:
        if exc.code == 9:
            refuse(str(exc))
        if "DatabaseError" in str(exc):
            corrupt(root, "not a SQLite database")
        fs.die(str(exc) + "; nothing was flipped, run it again", exc.code)
    return None


def db_bytes(con, item):
    """What the database holds of one item, as the file would hold it; None when it holds nothing."""
    store, kind, task_id = store_module(), item["kind"], item["task"]
    if kind == "doc":
        return store.doc_get(con, task_id, item["name"])
    if kind == "journal":
        return b"".join(as_line(line) for line in store.journal_lines(con, task_id))
    if kind == "state":
        row = con.execute("SELECT archived_state FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        return bytes(row[0]) if row and row[0] is not None else None
    if kind == "log":
        return store.log_get(con, task_id, item["name"])
    if kind == "handoff":
        return store.hot_get(con, "handoff")
    if kind == "memory":
        return memory_module().export_packages(con).get(item["name"])
    return b"".join(as_line(line) for line in store.consent_lines(con))


def source_bytes(root, item):
    data = read_file(os.path.join(root, *item["rel"].split("/")))
    if data is None:
        fs.die("%s is gone or unreadable: nothing was removed; run 'storage migrate --resume' once it is back, or "
               "'--abort'" % item["rel"], 1)
    return canon(item["kind"], data)


def put_journal(con, task_id, data):
    store = store_module()
    src, have = split_lines(data), store.journal_lines(con, task_id)
    if src[:len(have)] != have[:len(src)]:
        raise store.StoreError("the journal of %s in the database and the file differ line for line: neither is "
                               "touched; compare them with 'storage export --task %s --what journal'"
                               % (task_id, task_id), 1)
    for line in src[len(have):]:
        store.journal_append(con, task_id, line)


def put_consent(con, data):
    """The source's lines the ledger lacks, in order, with origin 'migrated' and their own bytes."""
    store = store_module()
    have = set(store.consent_lines(con))
    for line in split_lines(data):
        if line not in have:
            store.consent_append(con, line, origin="migrated")
            have.add(line)


def put_db(con, item, data):
    store, kind, task_id = store_module(), item["kind"], item["task"]
    if kind == "consent":
        put_consent(con, data)                # its own transactions: each line is written with synchronous=FULL
        return
    with store.write_txn(con):
        if kind == "doc":
            store.doc_put(con, task_id, item["name"], data)
        elif kind == "log":
            store.log_put(con, task_id, item["name"], data)
        elif kind == "state":
            try:
                state = json.loads(data)
            except (ValueError, RecursionError):
                state = None
            state = state if isinstance(state, dict) else {}
            store.task_archive(con, task_id, data, state.get("created"), state.get("closed_at"), state.get("result"))
        elif kind == "handoff":
            store.hot_put(con, "handoff", data)
        else:
            put_journal(con, task_id, data)


def put_file(root, item, data):
    """One file of the record as files mode writes it: logs go through ensure_logs, handoff and consent are 0600."""
    if item["kind"] in ("log", "state"):
        fs.ensure_logs(root, item["task"])
    store_module().atomic_write(os.path.join(root, *item["rel"].split("/")), data,
                                0o600 if item["kind"] in ("handoff", "consent") else 0o644)


def copy_item(root, con, item, direction):
    if direction == "files":
        data = source_bytes(root, item)
        if item["kind"] == "memory":
            memory_module().import_packages(con, root)    # idempotent by rid; every package, once per call
        else:
            put_db(con, item, data)
        return
    data = db_bytes(con, item)
    if data is None:
        fs.die("the database holds no %s any more: nothing was written" % item["rel"], 1)
    put_file(root, item, data)


def scan(root, con, direction):
    return files_manifest(root)[0] if direction == "files" else db_manifest(con)[0]


def mark_item(con, mid, rel, column, sha_=None, size=None):
    store = store_module()
    assert column in ITEM_COLUMNS
    with store.write_txn(con):
        con.execute("UPDATE migration_items SET %s = ? WHERE migration_id = ? AND rel = ?" % column,
                    (store.now(), mid, rel))
        if sha_ is not None:
            con.execute("UPDATE migration_items SET sha256 = ?, bytes = ? WHERE migration_id = ? AND rel = ?",
                        (sha_, size, mid, rel))


def mark_phase(con, mid, phase):
    """The phase just completed. M5 is the flip: its record is written with synchronous=FULL."""
    store = store_module()
    if phase == "M5":
        con.execute("PRAGMA synchronous=FULL")
    try:
        with store.write_txn(con):
            con.execute("UPDATE migrations SET phase = ? WHERE id = ?", (phase, mid))
    finally:
        con.execute("PRAGMA synchronous=NORMAL")


def pending_items(con, mid, missing, present=None):
    """The migration_items rows with `missing` unset (and `present` set), as items."""
    where = "%s IS NULL" % missing + (" AND %s IS NOT NULL" % present if present else "")
    return [row_item(*r) for r in con.execute(
        "SELECT rel, kind, sha256, bytes, tracked FROM migration_items WHERE migration_id = ? AND %s ORDER BY rel"
        % where, (mid,))]


def phase_backup(root, con, mid, direction):
    """M2: the source set in a tar under .ai/local/backup/, a snapshot of the database in it when there is one.
    A backup that already exists is never touched: a name is never reused."""
    store = store_module()
    done = con.execute("SELECT backup FROM migrations WHERE id = ?", (mid,)).fetchone()[0]
    if done and os.path.isfile(os.path.join(root, *done.split("/"))):
        return
    import sqlite3  # pylint: disable=import-outside-toplevel
    items = scan(root, con, direction)
    base = os.path.join(root, ".ai", "local", "backup")
    os.makedirs(base, mode=0o700, exist_ok=True)
    stamp, number = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), 1
    path = os.path.join(base, "storage-%s.tar" % stamp)
    while os.path.exists(path):
        number += 1
        path = os.path.join(base, "storage-%s-%d.tar" % (stamp, number))
    with tempfile.TemporaryDirectory() as scratch, tarfile.open(path + ".part", "w") as tar:
        if direction == "files":
            for it in items:
                full = os.path.join(root, *it["rel"].split("/"))
                if os.path.isfile(full) and not os.path.islink(full):
                    tar.add(full, arcname=it["rel"], recursive=False)
            session = os.path.join(root, *SESSION_REL.split("/"))
            if os.path.isfile(session) and not os.path.islink(session):
                tar.add(session, arcname=SESSION_REL, recursive=False)
        snap = os.path.join(scratch, "riskrails.sqlite3")
        copy = sqlite3.connect(snap)
        try:
            con.backup(copy)
        finally:
            copy.close()
        tar.add(snap, arcname=store.DB_REL)
    os.chmod(path + ".part", 0o600)
    os.replace(path + ".part", path)
    crash_at("M2")
    with store.write_txn(con):
        con.execute("UPDATE migrations SET backup = ? WHERE id = ?", (os.path.relpath(path, root), mid))


def phase_copy(root, con, mid, direction):
    """M3: every item into the other store, the ones already copied skipped. The source wins over what the
    other store held (the active store is the files', or the database's, until M5)."""
    store = store_module()
    found = scan(root, con, direction)        # runs git: outside the transaction
    with store.write_txn(con):
        for it in found:
            con.execute("INSERT OR IGNORE INTO migration_items(migration_id, rel, kind, sha256, bytes, tracked)"
                        " VALUES (?, ?, ?, ?, ?, ?)", (mid, it["rel"], it["kind"], it["sha"], it["bytes"],
                                                       int(it["tracked"])))
    pending = pending_items(con, mid, "copied_at")
    for number, it in enumerate(pending):
        copy_item(root, con, it, direction)
        mark_item(con, mid, it["rel"], "copied_at")
        if number == 0:
            crash_at("M3")
    if not pending:
        crash_at("M3")


def phase_verify(root, con, mid, direction):
    """M4: the stored bytes against the source as it is now. An item that changed since M3 is copied again
    once; a second mismatch stops the migration with nothing removed."""
    to_db = direction == "files"
    pending = pending_items(con, mid, "verified_at")
    for number, it in enumerate(pending):
        for attempt in (1, 2):
            src = source_bytes(root, it) if to_db else db_bytes(con, it)
            dst = db_bytes(con, it) if to_db else read_file(os.path.join(root, *it["rel"].split("/")))
            if verified(it["kind"], src, dst, to_db):
                break
            if attempt == 2:
                fs.die("%s does not verify after a second copy: nothing was removed or flipped; compare it by hand"
                       % it["rel"], 1)
            copy_item(root, con, it, direction)
        mark_item(con, mid, it["rel"], "verified_at", sha(src), len(src))
        if number == 0:
            crash_at("M4")
    if not pending:
        crash_at("M4")


def prune_empty(path, stop):
    """Remove `path` and its parents while they are empty, never `stop` itself."""
    while path != stop and path.startswith(stop + os.sep):
        try:
            os.rmdir(path)
        except OSError:
            return
        path = os.path.dirname(path)


def drop_session(root):
    """The session sidecar is not migrated (spec Design 7, R7): M2 put it in the backup, and M6 removes it unless
    git tracks it; the next prompt recreates it in the database. A symlink stays."""
    path = os.path.join(root, *SESSION_REL.split("/"))
    if os.path.isfile(path) and not os.path.islink(path) and SESSION_REL not in tracked_paths(root):
        os.remove(path)


def phase_move(root, con, mid, direction):
    """M6: remove each verified, untracked original that is still the bytes M4 verified (it is in the
    backup too). A tracked one, or one changed since, stays. Going to files, nothing is removed: the database
    stays as a copy, and only its handoff slot, now a file, is dropped."""
    store = store_module()
    removed = 0
    for it in pending_items(con, mid, "moved_at", present="verified_at"):
        path = os.path.join(root, *it["rel"].split("/"))
        if direction == "db":
            if it["kind"] == "handoff":
                store.hot_del(con, "handoff")
        elif it["tracked"]:
            continue
        else:
            data = read_file(path)
            if data is not None and sha(canon(it["kind"], data)) != it["sha"]:
                continue                      # changed after M4: it stays, and the summary names it
            if data is not None:
                os.remove(path)
                removed += 1
                if removed == 1:
                    crash_at("M6")
        mark_item(con, mid, it["rel"], "moved_at")
    if direction == "files":
        drop_session(root)
    if not removed:
        crash_at("M6")
    for top in (".ai/reports", ".ai/state/logs"):
        base = os.path.join(root, *top.split("/"))
        for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            prune_empty(os.path.join(base, name), base)


def finish_text(con, mid, plan):
    """What the human reads when the migration is done: counts, the backup, and the git line for tracked files."""
    rows = con.execute("SELECT rel, tracked, moved_at FROM migration_items WHERE migration_id = ? ORDER BY rel",
                       (mid,)).fetchall()
    backup = con.execute("SELECT backup FROM migrations WHERE id = ?", (mid,)).fetchone()[0]
    out = ["migrated %s -> %s: %d item(s) copied and verified, %d original(s) removed; backup %s"
           % (plan["from"], plan["to"], len(rows), sum(1 for r in rows if r[2] and plan["direction"] == "files"),
              backup)]
    kept = [r[0] for r in rows if not r[2] and not r[1]]
    out.extend("kept, changed after it was verified: %s" % rel for rel in kept)
    tracked = sorted({track_target(r[0]) for r in rows if r[1]})
    if tracked:
        out.append("tracked by git, copied and left in place; to stop tracking them run:\n  git rm -r --cached -- %s"
                   % " ".join(shlex.quote(p) for p in tracked))
    print("\n".join(out))


def gitignore_overrides(root, to):
    """Messages for each line of the block that git does not honour, or None outside a git work tree."""
    code, out = run_git(root, "rev-parse", "--is-inside-work-tree")
    if code != 0 or out.strip() != b"true":
        return None
    problems = []
    for line in store_module().gitignore_block(to)[1:-1]:
        probe = PROBES.get(line.lstrip("!"))
        if probe is None:
            continue
        code, text = run_git(root, "check-ignore", "-v", "--no-index", "--", probe)
        if code not in (0, 1):
            continue                          # git could not answer: nothing is claimed
        head = text.decode("utf-8", "replace").split("\t")[0].split(":", 2)
        ignored = code == 0 and not (len(head) == 3 and head[2].startswith("!"))   # -v also prints a matching "!" rule
        if ignored != (not line.startswith("!")):
            where = "%s:%s (%s)" % tuple(head) if len(head) == 3 else "no rule"
            problems.append("%s decides %s is %s, against the block's '%s'"
                            % (where, probe, "ignored" if ignored else "not ignored", line))
    return problems


def flip(root, to, via):
    """The mode file and the .gitignore block, together: the block first, checked against git, put back when
    something overrides it, so a refusal leaves the project as it was."""
    store = store_module()
    gitignore = os.path.join(root, ".gitignore")
    before = read_file(gitignore)
    wrote = store.gitignore_apply(root, to)
    problems = gitignore_overrides(root, to)
    if problems:
        if wrote and before is None:
            os.remove(gitignore)
        elif wrote:
            store.atomic_write(gitignore, before)
        fs.die("the .gitignore block for %s is overridden, so nothing was flipped: %s" % (to, "; ".join(problems)), 1)
    store.write_mode_file(root, to, via, set_by(root))
    print("storage mode: %s (via %s); .gitignore block %s" % (to, via, "rewritten" if wrote else "already in place"))
    if problems is None:
        print("git: not a git work tree — nothing verified about .gitignore")


def phase_flip(root, to, via):
    flip(root, to, via)
    crash_at("M5")


def phase_finish(con, mid):
    crash_at("M7")
    store = store_module()
    with store.write_txn(con):
        con.execute("UPDATE migrations SET phase = 'M7', finished_at = ? WHERE id = ?", (store.now(), mid))


def migrate_run(root, plan, via, row):
    """M1 (new) or the rest of a recorded migration, phase by phase, each recorded when it completes."""
    store = store_module()
    to = plan["to"]
    if row is None and not plan["items"]:
        flip(root, to, via)                   # no record to move: no database, no migration row
        return
    con = open_migrate_db(root)
    try:
        try:
            problems = store.quick_check(con)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            problems = [exc.__class__.__name__]
        if problems:
            corrupt(root, problems[0])
        if row is None:
            crash_at("M1")
            with store.write_txn(con):
                mid = con.execute("INSERT INTO migrations(from_mode, to_mode, phase, started_at) VALUES (?, ?, 'M1', ?)",
                                  (plan["from"], to, store.now())).lastrowid
            done = 1
        else:
            mid, done = row["id"], phase_no(row["phase"])
        direction = plan["direction"]
        for number, step in ((2, lambda: phase_backup(root, con, mid, direction)),
                             (3, lambda: phase_copy(root, con, mid, direction)),
                             (4, lambda: phase_verify(root, con, mid, direction)),
                             (5, lambda: phase_flip(root, to, via)),
                             (6, lambda: phase_move(root, con, mid, direction))):
            if number > done:
                step()
                mark_phase(con, mid, "M%d" % number)
        if done < 7:
            phase_finish(con, mid)
        finish_text(con, mid, plan)
    finally:
        con.close()


def migrate_abort(root, found, row):
    """Before the flip only: the mode is unchanged and every original is intact (M6 has not run), so it
    is a mark on the migration row. Rows already copied stay in the database for a later try."""
    store = store_module()
    if row is None:
        print("nothing to abort: no unfinished migration")
        return
    if (found["explicit"] and found["mode"] == row["to_mode"]) or phase_no(row["phase"]) >= 5:
        refuse("the migration to %s is past the flip (phase %s): '--abort' cannot undo it, "
               "'state.py storage migrate --resume' finishes it" % (row["to_mode"], row["phase"]))
    con = open_migrate_db(root)
    try:
        with store.write_txn(con):
            con.execute("UPDATE migrations SET phase = 'aborted', finished_at = ? WHERE id = ?",
                        (store.now(), row["id"]))
    finally:
        con.close()
    print("migration to %s aborted at %s: the mode is still %s and no original was touched; the rows copied into the "
          "database stay for a later try" % (row["to_mode"], row["phase"], found["mode"]))


def cmd_storage_set(args, root, rt=rr_runtime.Runtime()):
    """The human's, and only when no data moves; otherwise exit 9 naming migrate."""
    store = store_module()
    if args.mode not in store.MODES:
        fs.die("unknown storage mode %r: one of %s" % (args.mode, ", ".join(store.MODES)), 2)
    via = storage_human(root, "set", rt)
    found, row = store.mode(root), unfinished_migration(root)
    with store.exit_on_failure():
        if row:
            refuse("a migration to %s is unfinished (phase %s): 'state.py storage migrate --resume' finishes it, "
                   "'--abort' drops it" % (row["to_mode"], row["phase"]))
        if found["explicit"] and found["mode"] == args.mode:
            print("nothing to set — mode already %s" % args.mode)
            return
        plan = build_plan(root, found, args.mode)
        problems = list(plan["refusals"])
        if plan["items"]:
            problems.insert(0, "'storage set' moves no data, and %d item(s) of the record would move from the %s "
                            "store: run 'state.py storage migrate --to %s' (a dry run first)"
                            % (len(plan["items"]), found["store"], args.mode))
        if problems:
            fs.die("\n".join(REFUSED + p for p in problems), 9)
        flip(root, args.mode, via)


def migrate_target(args, found, row):
    """The mode to migrate to, or None when there is nothing to do; exit 9 for a second target."""
    to = row["to_mode"] if args.resume and row else args.to
    if args.resume and not row:
        print("nothing to resume: no unfinished migration")
        return None
    if row and row["to_mode"] != to:
        refuse("a migration to %s is unfinished (phase %s): 'state.py storage migrate --resume' finishes it, "
               "'--abort' drops it first" % (row["to_mode"], row["phase"]))
    if not row and found["explicit"] and found["mode"] == to:
        print("nothing to migrate — mode already %s" % to)
        return None
    return to


def cmd_storage_migrate(args, root, rt=rr_runtime.Runtime()):
    """Dry run by default (writes nothing); --apply, --resume and --abort are the human's."""
    store = store_module()
    if bool(args.to) == bool(args.resume or args.abort) or (args.resume and args.abort) or \
            (args.apply and not args.to) or (args.apply and (args.resume or args.abort)):
        fs.die("give --to MODE [--apply], or --resume, or --abort", 2)
    if args.to and args.to not in store.MODES:
        fs.die("unknown storage mode %r: one of %s" % (args.to, ", ".join(store.MODES)), 2)
    applying = args.apply or args.resume or args.abort
    via = storage_human(root, "migrate", rt, allow_dialog=bool(args.apply and args.to)) if applying else None
    if via == "dialog":
        pick = dialog.pick_data(dialog.DIALOG_PICK[0])
        print("storage: via dialog (consent %s, decision %s)" % (pick["consent"], pick["decision"]))
    found, row = store.mode(root), unfinished_migration(root)
    with store.exit_on_failure():
        if args.abort:
            migrate_abort(root, found, row)
            return
        to = migrate_target(args, found, row)
        if to is None:
            return
        if applying:
            dialog.sync_dialog(root, rt=rt)   # the ledger and decision.json as the dialog left them
        plan = build_plan(root, found, to, row)
        print_plan(plan, dry=not applying)
        if plan["refusals"]:
            fs.die("\n".join(REFUSED + r for r in plan["refusals"]), 9)
        if applying:
            migrate_run(root, plan, via, row)


def doc_path(root, task_id, name):
    return os.path.join(root, ".ai", "reports", task_id, name)


def cmd_storage_doc(args, root, rt=rr_runtime.Runtime()):
    """`storage doc put|show`: a file an agent authors under .ai/reports/<id>/ (the reviewer's
    review-ledger.md) goes into the docs table in a db mode and into that path in files mode. Read by the
    model that runs it. task.md is state.py's own and put refuses it; events.jsonl is the journal's."""
    del rt
    task.valid_task_id(args.task, "--task")
    if not safe_rel(args.name):
        fs.die("--name takes a relative file name inside the task's directory, not %r" % args.name, 2)
    con = fs.db_for(root)
    if args.doc_action == "show":
        if con is None:
            data = read_file(doc_path(root, args.task, args.name))
        else:
            data = fs.dbx(root, "doc_get", args.task, args.name)
        if data is None:
            fs.die("no document %s for task %s" % (args.name, args.task))
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return
    if args.name in ("task.md", "events.jsonl"):
        fs.die("%s is written by state.py, not stored by doc put" % args.name, 2)
    if args.source == "-":
        data = sys.stdin.buffer.read()
    else:
        data = read_file(args.source)
        if data is None:
            fs.die("cannot read %s" % args.source, 2)
    if con is None:
        target = doc_path(root, args.task, args.name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as fh:
            fh.write(data)
    else:
        fs.dbx(root, "doc_put", args.task, args.name, data)
    print("stored %s for task %s" % (args.name, args.task))


def cmd_storage_sync(args, root, rt=rr_runtime.Runtime()):
    """`storage sync`: push the unsynced record to the Postgres of db-shared and pull the other clones'
    (memory_remote does the work). Read by the human at the terminal and the model that ran it: a
    failure is a fixed class and the SQLSTATE, never the driver's text, so no DSN reaches it. Exit 3 when
    the remote failed (the records stay pending), 1 when it is not configured, 9 outside db-shared."""
    del rt
    store = store_module()
    found = store.mode(root)
    if found["mode"] != "db-shared":
        refuse("'storage sync' is for the db-shared mode; this project is %s" % found["mode"])
    if memory_remote is None:
        fs.die("memory_remote.py is missing beside state.py: re-run `npx riskrails`")
    con = fs.db_for(root)
    if con is None:
        fs.die("the record of this project is not in the database right now (a task begun as files is in flight)", 3)
    if args.status:
        remote = remote_config(root)
        print("remote: %s" % ("configured via %s (fingerprint %s)" % (remote["via"], remote["fingerprint"])
                              if remote["configured"] else "not configured"))
        if remote["problem"]:
            print("problem: %s" % remote["problem"])
        print("\n".join(memory_remote.status_lines(con)))
        return
    try:
        cfg = memory_remote.read_config(root)
        timeout = args.timeout if args.timeout is not None else cfg.timeout
        if timeout <= 0:
            fs.die("--timeout takes a number of seconds above 0", 2)
        print("\n".join(memory_remote.sync(root, con, cfg, timeout, do_push=not args.pull_only,
                                           do_pull=not args.push_only)))
    except memory_remote.ConfigError as exc:
        fs.die(str(exc), 1)
    except memory_remote.SyncError as exc:
        fs.die(memory_remote.failure_text(exc), 3)


def cmd_storage(args, root, rt=rr_runtime.Runtime()):
    """Dispatch of `state.py storage <action>`."""
    {"show": cmd_storage_show, "export": cmd_storage_export, "set": cmd_storage_set,
     "migrate": cmd_storage_migrate, "doc": cmd_storage_doc,
     "sync": cmd_storage_sync}[args.storage_action](args, root, rt=rt)
