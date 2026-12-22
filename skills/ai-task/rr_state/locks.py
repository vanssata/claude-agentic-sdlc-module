"""locks: the two locks that serialise writers of the questions file and the consent ledger.

LOCK_DEPTH: shell
question_lock: shell
LOCK_STALE: core
ledger_lock: shell
"""
import contextlib
import os
import time

try:
    import fcntl
except ImportError:                       # not POSIX: the journal falls back to O_APPEND alone
    fcntl = None

# rr_store.py sits beside state.py; the entry puts that directory on sys.path.
try:
    import rr_store
except ImportError:                       # an old install that shipped state.py alone
    rr_store = None


# One counter per process, held in a list changed in place: `global` is refused under
# rr_state/ (R4), and a per-object counter would deadlock on the second descriptor
# (the gate locks the questions file and write_task_md locks it again inside).
LOCK_DEPTH = [0]


@contextlib.contextmanager
def question_lock(path):
    """The questions are read, modified and written back. Without a lock across
    that window two `ask` calls lose a block — and the journal would then name a
    question the file does not hold, which nothing would ever block on.

    Re-entrant within the process: flock is per open file description, so a
    nested acquisition on a second fd would wait for the first for ever. That is
    what lets the gate decide and apply inside one critical section.

    In the database the same section is one re-entrant write transaction: BEGIN IMMEDIATE takes
    the writer's place before the questions are read, and nothing is held across a subprocess."""
    if rr_store is not None and os.path.basename(path) == "task.md":
        with rr_store.exit_on_failure():
            target = rr_store.task_doc_db(path)
        if target is not None:
            with rr_store.exit_on_failure(), rr_store.write_txn(target[0]):
                yield
            return
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    if fcntl is None or LOCK_DEPTH[0]:
        LOCK_DEPTH[0] += 1
        try:
            yield
        finally:
            LOCK_DEPTH[0] -= 1
        return
    # The lock is taken on the directory itself, so the audit trail gains no
    # lock file and the lock survives the os.replace that swaps the inode.
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        yield
        return
    LOCK_DEPTH[0] += 1
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        LOCK_DEPTH[0] -= 1
        os.close(fd)


LOCK_STALE = 2.0


@contextlib.contextmanager
def ledger_lock(root):
    """consent.lock by O_EXCL, portable where flock is not; a lock older than
    LOCK_STALE belongs to a writer that died and is taken over (R36.6).

    In the database it is one write transaction, opened with synchronous=FULL so the consent line
    inside it is as durable as its own commit would be (rr_store.consent_append, on its own)."""
    if rr_store is not None:
        with rr_store.exit_on_failure():
            con = rr_store.task_db(root)
        if con is not None:
            outer = con.depth == 0
            with rr_store.exit_on_failure():
                if outer:
                    con.execute("PRAGMA synchronous=FULL")
                try:
                    with rr_store.write_txn(con):
                        yield
                finally:
                    if outer:
                        con.execute("PRAGMA synchronous=NORMAL")
            return
    path = os.path.join(root, ".ai", "state", "consent.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    deadline = time.time() + 3 * LOCK_STALE
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - os.stat(path).st_mtime > LOCK_STALE:
                    os.remove(path)
                    continue
            if time.time() > deadline:
                raise OSError("consent.lock is held and cannot be taken over") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


@contextlib.contextmanager
def slot_lock(root):
    """Serialize start and transfers even when the two task.md locks differ."""
    if fcntl is None:
        # Windows releases the byte-range lock on process exit, including a crash.
        import msvcrt  # pylint: disable=import-outside-toplevel,import-error
        directory = os.path.join(root, ".ai", "state")
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, "slot.lock"), "a+b") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            yield
        return
    fd = os.open(os.path.join(root, ".ai"), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
