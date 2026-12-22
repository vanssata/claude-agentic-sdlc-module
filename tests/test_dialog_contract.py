#!/usr/bin/env python3
"""R36 spec design item 2: state.py keeps its own small consent-ledger reader
rather than importing the hooks' module. This contract feeds every reader the
same fixtures (tests/fixtures/dialog/ledger/), so the two cannot drift. Task 7c
asserted the state.py side; 7d1 added hooks/guard/dialog.py's reader to READERS."""

import itertools
import json
import os
import shlex
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "dialog", "ledger")
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import rr_store  # noqa: E402  pylint: disable=wrong-import-position
import state as state_mod  # noqa: E402  pylint: disable=wrong-import-position
from guard import dialog  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import dialog as rr_dialog, labels as rr_labels, ledger as rr_ledger, locks as rr_locks, profile as rr_profile  # noqa: E402  pylint: disable=wrong-import-position


def state_reader(path, session, at):
    return [p["id"] for p in rr_ledger.live_picks(rr_ledger.read_ledger(None, path), session, at)]


def hooks_reader(path, session, at):
    return [p["id"] for p in dialog.live_picks(dialog.read_ledger(None, path), session, at)]


READERS = {"state.py": state_reader, "hooks/guard/dialog.py": hooks_reader}


def cases():
    with open(os.path.join(FIXTURES, "cases.json"), encoding="utf-8") as fh:
        return json.load(fh)


class TestLedgerContract(unittest.TestCase):
    def test_every_reader_agrees_on_every_case(self):
        for case in cases():
            at = datetime.strptime(case["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            for name, reader in READERS.items():
                with self.subTest(case=case["name"], reader=name):
                    self.assertEqual(reader(os.path.join(FIXTURES, case["ledger"]), case["session"], at),
                                     case["live"])

    def test_every_fixture_has_a_case(self):
        used = {case["ledger"] for case in cases()}
        present = {name for name in os.listdir(FIXTURES) if name.endswith(".jsonl")}
        self.assertEqual(present - used, set())

    def test_fixture_lines_fit_one_write(self):
        for name in os.listdir(FIXTURES):
            if name.endswith(".jsonl"):
                with open(os.path.join(FIXTURES, name), "rb") as fh:
                    for line in fh:
                        self.assertLessEqual(len(line), rr_ledger.LEDGER_LINE_MAX, name)

    def test_both_readers_skip_only_a_too_deep_line(self):
        """A line nested past the parser's stack is torn like any other: both
        readers skip it and nothing else (written to a temp file: a fixture
        line may not pass LEDGER_LINE_MAX)."""
        good = json.dumps({"v": 1, "type": "void", "ids": ["C1"]})
        other = json.dumps({"v": 1, "type": "void", "ids": ["C2"]})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "consent.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("%s\n%s\n%s\n" % (good, "[" * 200000, other))
            seen = {"state.py": rr_ledger.read_ledger(None, path), "hooks/guard/dialog.py": dialog.read_ledger(None, path)}
        for name, entries in seen.items():
            with self.subTest(reader=name):
                self.assertEqual([e["ids"] for e in entries], [["C1"], ["C2"]])

    def test_too_deep_codex_tool_response_reads_as_malformed(self):
        """Risk 0cad: the recorder's Codex answers reader takes a too-deep
        tool_response as a malformed one — no answers, no RecursionError."""
        tool_input = {"questions": [{"id": "q1", "question": "Commit?"}]}
        seen = [dialog.adapt_response("codex", {"tool_input": tool_input, "tool_response": text})
                for text in ('{"answers": ', "[" * 200000)]
        self.assertEqual(seen, [[[]], [[]]])

    def test_only_revision_bound_park_is_a_label(self):
        prefix = "python3 %s --root /p " % os.path.abspath(state_mod.__file__)
        command = "park --id T-1 --by Rita --revision " + "a" * 64
        for tail in (command, command[:-1], command + " --by Bob", command.replace("T-1", "../x"),
                     "unpark --id T-1", "park --by Rita"):
            for validator in (dialog.validate_label, rr_labels.validate_label):
                self.assertEqual(validator(prefix + tail) is None, tail == command)

    def test_both_label_rules_agree(self):
        """Review L1: the hooks' validate_label and state.py's, over labels that
        name this repository's state.py (state.py also checks the path)."""
        here = os.path.abspath(state_mod.__file__)
        labels = ["git commit -m 'fix' -- a.py", "git commit -m \"it's done\" -- a.py", "git push origin feat/x",
                  "git push origin mäin", "git push origin ma٣in", "git push origin +feat", "git push origin a:b",
                  "git push -f origin main", "git push origin", "npx riskrails@3.1.0 --target claude --yes",
                  "npx riskrails@１.0 --yes", "npx other@1.0.0 --yes", "git status", "",
                  "python3 %s --root /p approve --by me" % here, "python3 -I -S %s reject --by me" % here,
                  "python3 %s profile set max20" % here, "python3 %s --root /p verify --scope all" % here,
                  "python3 %s --root /p review --verdict pass --by me" % here, "python3 %s close" % here,
                  "python3 %s start --mode light --by me" % here, "python %s approve --by me" % here,
                  "git commit -m x; ls", "git commit -m $(id)", "git commit -m 'a\tb'"]
        for label in labels:
            with self.subTest(label=label):
                self.assertEqual(dialog.validate_label(label) is None, rr_labels.validate_label(label) is None)
        # R13: `memory enable` with --author, --period, --index each at most once, two words each, in any
        # order — and no other memory verb. Both rules take, or both refuse, each of these (the same cases as
        # tests/test_dialog_gate.py::test_label_validator).
        memory = "python3 %s --root /p memory" % here
        taken = [" enable" + tail for tail in (
            "", " --author ivan", " --author 'Ivan Kakurov'", " --period month", " --period quarter", " --period year",
            " --index none", " --index sqlite", " --author ivan --period quarter --index sqlite",
            " --index sqlite --period year --author ivan")]
        refused = [
            # every other verb, and what only looks like the verb
            "", " disable", " cleanup", " pack", " redact", " migrate --apply", " status", " export", " show T-1",
            " verify", " search x", " risk add", " risks", " enabled", " Enable", " --author ivan enable",
            # a missing value, the `=` form, a repeated option, an unknown one (an argparse abbreviation too)
            " enable --author", " enable --period", " enable --index", " enable --author ivan --period",
            " enable --author=ivan", " enable --period=quarter", " enable --index=sqlite",
            " enable --author ivan --author bob", " enable --period month --period year",
            " enable --period quarter --period quarter", " enable --index none --index sqlite",
            " enable --force", " enable --apply", " enable --confirm-delete ivan", " enable --help", " enable -h",
            " enable --json", " enable --auth ivan", " enable --per quarter", " enable --ind sqlite",
            " enable --root /q", " enable --runtime claude", " enable --by me",
            # a positional extra
            " enable now", " enable --author ivan now", " enable now --author ivan", " enable -- --author ivan",
            " enable --author ivan --period quarter --index sqlite extra",
            # a value of the wrong kind
            " enable --period week", " enable --period Quarter", " enable --period ''", " enable --period quarter,year",
            " enable --index fts", " enable --index SQLITE", " enable --index ''", " enable --index sqlite3",
            " enable --author -ivan", " enable --author -1", " enable --author ''", " enable --author --index",
            " enable --author --period quarter",
            # the one-simple-command rule still holds
            " enable --author ivan; ls", " enable --author $(id)", " enable --author `id`",
            " enable --author ivan && git push origin main", " enable --author ivan | tee x",
            " enable --author ivan > f"]
        for tail, ok in [(t, True) for t in taken] + [(t, False) for t in refused]:
            label = memory + tail
            with self.subTest(label=label):
                self.assertEqual((dialog.validate_label(label) is None, rr_labels.validate_label(label) is None),
                                 (ok, ok))
        for message in (dialog.validate_label("git status"), rr_labels.validate_label("git status")):
            self.assertIn("memory enable", message)

    def test_both_memory_enable_rules_match_the_rule_as_a_parser(self):
        """R13: every argv of up to 4 words over the rule's own words and its near misses, and of up to 6 over
        its plain ones (so all three options appear, in every order, repeated, with a positional), is taken
        or refused by both copies as a reference written the other way round says: a loop, not slices."""
        kinds = {"--author": None, "--period": ("month", "quarter", "year"), "--index": ("none", "sqlite")}

        def reference(tail):
            seen, i = set(), 0
            while i < len(tail):
                name, value = tail[i], tail[i + 1] if i + 1 < len(tail) else None
                if name not in kinds or name in seen or value is None:
                    return False
                if (value == "" or value.startswith("-")) if kinds[name] is None else value not in kinds[name]:
                    return False
                seen.add(name)
                i += 2
            return True

        wide = ["--author", "--period", "--index", "ivan", "-x", "", "quarter", "year", "none", "sqlite", "week",
                "--period=quarter", "enable"]
        plain = ["--author", "--period", "--index", "ivan", "quarter", "sqlite"]
        tails = [list(t) for words, longest in ((wide, 4), (plain, 6))
                 for n in range(longest + 1) for t in itertools.product(words, repeat=n)]
        wrong = []
        for tail in tails:
            want = reference(tail)
            got = (rr_labels.state_label_ok(["--root", "/p", "memory", "enable"] + tail),
                   dialog.state_label_ok(["python3", "-I", "/h/state.py", "--root", "/p", "memory", "enable"] + tail))
            if got != (want, want):
                wrong.append((tail, want, got))
        self.assertEqual(wrong[:5], [])
        # not vacuous: the full three-option form, in every order, is among what was taken
        taken = [t for t in tails if reference(t)]
        for order in itertools.permutations([["--author", "ivan"], ["--period", "quarter"], ["--index", "sqlite"]]):
            self.assertIn([word for pair in order for word in pair], taken)

    def test_batch_on_rule_is_one_table_and_both_twins_take_the_same_argv(self):
        """R1: the `batch on` rule is data in each twin; the tables are equal and every argv over the rule's
        words and its near misses is taken or refused alike, as a reference written as a loop says."""
        self.assertEqual(dialog.BATCH_ON, rr_labels.BATCH_ON)
        self.assertEqual(dialog.BATCH_ON, {"--by": True, "--why": False})

        def reference(tail):
            seen, i = {}, 0
            while i < len(tail):
                name, value = tail[i], tail[i + 1] if i + 1 < len(tail) else None
                if name not in ("--by", "--why") or name in seen or value in (None, "") or value.startswith("-"):
                    return False
                seen[name] = value
                i += 2
            return "--by" in seen

        words = ["--by", "--why", "ivan", "-x", "", "--by=ivan", "--b", "--force", "on", "off"]
        tails = [list(t) for n in range(5) for t in itertools.product(words, repeat=n)]
        wrong = []
        for tail in tails:
            want = reference(tail)
            got = (rr_labels.state_label_ok(["--root", "/p", "--runtime", "claude", "batch", "on"] + tail),
                   dialog.state_label_ok(["python3", "-I", "/h/state.py", "--root", "/p", "batch", "on"] + tail))
            if got != (want, want):
                wrong.append((tail, want, got))
        self.assertEqual(wrong[:5], [])
        taken = [t for t in tails if reference(t)]   # not vacuous: both orders of the two options were taken
        self.assertIn(["--by", "ivan", "--why", "ivan"], taken)
        self.assertIn(["--why", "ivan", "--by", "ivan"], taken)
        for argv in (["batch", "off", "--by", "me"], ["batch"], ["batch", "--by", "me"], ["batch", "on", "now"]):
            with self.subTest(argv=argv):
                self.assertEqual((rr_labels.state_label_ok(argv), dialog.state_label_ok(["python3", "/h/state.py"] + argv)),
                                 (False, False))
        here = os.path.abspath(state_mod.__file__)
        for tail in (" --by me", " --by me --why 'one batch'", " --why x --by me", " --by", " --why x", " --by=me",
                     " --by me --by you", " --by me now", " --by me --who x", " --by me; ls", " --by me --why $(id)"):
            label = "python3 %s --root /p batch on%s" % (here, tail)
            with self.subTest(label=label):
                want = reference(shlex.split(tail)) and not any(c in tail for c in ";$")
                self.assertEqual((dialog.validate_label(label) is None, rr_labels.validate_label(label) is None),
                                 (want, want))
        for message in (dialog.validate_label("git status"), rr_labels.validate_label("git status")):
            self.assertIn("batch on", message)

    def test_storage_migrate_rule_is_exactly_one_command_in_both_twins(self):
        """WP8 (docs/sdlc/specs/storage-modes.md, Setup option): `storage migrate --to <MODE> --apply` is a label, and
        no other storage argv is; the mode list is rr_store's in both twins; every argv over the rule's words is taken
        or refused alike by the two twins."""
        self.assertEqual(dialog.STORAGE_MODES, rr_labels.STORAGE_MODES)
        self.assertEqual(rr_labels.STORAGE_MODES, rr_store.MODES)

        def reference(rest):
            return len(rest) == 5 and rest[:3] == ["storage", "migrate", "--to"] and rest[3] in rr_store.MODES \
                and rest[4] == "--apply"

        words = ["storage", "migrate", "--to", "--apply", "--resume", "--abort", "set", "show", "db-local", "db-shared",
                 "files-shared-full", "nowhere", "--to=db-local", "--force"]
        argvs = [list(t) for n in range(6) for t in itertools.product(words, repeat=n)]
        wrong = []
        for rest in argvs:
            want = reference(rest)
            got = (rr_labels.state_label_ok(["--root", "/p", "--runtime", "claude"] + rest),
                   dialog.state_label_ok(["python3", "-I", "/h/state.py", "--root", "/p"] + rest))
            if got != (want, want):
                wrong.append((rest, want, got))
        self.assertEqual(wrong[:5], [])
        for mode in rr_store.MODES:    # not vacuous: every mode is taken
            self.assertTrue(rr_labels.state_label_ok(["storage", "migrate", "--to", mode, "--apply"]), mode)
            self.assertTrue(dialog.state_label_ok(["python3", "/h/state.py", "storage", "migrate", "--to", mode, "--apply"]), mode)
        here = os.path.abspath(state_mod.__file__)
        for tail, ok in (("--to db-local --apply", True), ("--to db-local", False), ("--apply", False), ("--resume", False),
                         ("--abort", False), ("--to db-local --apply --force", False), ("--to nowhere --apply", False),
                         ("--to db-local --apply; ls", False)):
            label = "python3 %s --root /p storage migrate %s" % (here, tail)
            with self.subTest(label=label):
                self.assertEqual((dialog.validate_label(label) is None, rr_labels.validate_label(label) is None), (ok, ok))
        self.assertEqual(rr_labels.describe(shlex.split("python3 %s --root /p storage migrate --to db-local --apply" % here)),
                         "Switch where the project's task record is kept, and what of it git sees.")
        for message in (dialog.validate_label("git status"), rr_labels.validate_label("git status")):
            self.assertIn("storage migrate", message)

    def test_note_bind_and_unbind_labels_are_one_exact_form_in_both_twins(self):
        """`note bind|unbind <name> --sha <12 lowercase hex>`, in this order and count, and nothing else."""
        sha, here = "0123456789ab", os.path.abspath(state_mod.__file__)
        name64 = "a" + "b" * 63
        forms = [(["note", "bind", "no-mocks", "--sha", sha], True), (["note", "unbind", "no-mocks", "--sha", sha], True),
                 (["note", "bind", name64, "--sha", sha], True), (["note", "bind", "A.b_c-1", "--sha", sha], True),
                 (["note", "bind", "x", "--sha", sha], True), (["note", "bind", name64 + "b", "--sha", sha], False),
                 (["note", "bind", "-x", "--sha", sha], False), (["note", "bind", ".x", "--sha", sha], False),
                 (["note", "bind", "a b", "--sha", sha], False), (["note", "bind", "a/b", "--sha", sha], False),
                 (["note", "bind", "--sha", sha], False), (["note", "bind", "x"], False),
                 (["note", "bind", "x", "--sha"], False), (["note", "bind", "x", "--sha", sha[:11]], False),
                 (["note", "bind", "x", "--sha", sha + "0"], False), (["note", "bind", "x", "--sha", sha.upper()], False),
                 (["note", "bind", "x", "--sha", "0123456789ag"], False), (["note", "bind", "x", "--sha=" + sha], False),
                 (["note", "bind", "x", "--sh", sha], False), (["note", "bind", "x", sha, "--sha"], False),
                 (["note", "bind", "x", "--sha", sha, "--sha", sha], False), (["note", "bind", "x", "--sha", sha, "y"], False),
                 (["note", "bind", "x\n", "--sha", sha], False), (["note", "bind", "x", "--sha", sha + "\n"], False),
                 (["note", "bound", "x", "--sha", sha], False), (["note", "BIND", "x", "--sha", sha], False),
                 (["note", "put", "x", "--sha", sha], False), (["note", "rebuild"], False),
                 (["note", "erase", "x", "--sha", sha], False), (["note"], False), (["notes", "bind", "x", "--sha", sha], False)]
        for argv, want in forms:
            with self.subTest(argv=argv):
                got = (rr_labels.state_label_ok(["--root", "/p", "--runtime", "claude"] + argv),
                       dialog.state_label_ok(["python3", "-I", here, "--root", "/p"] + argv))
                self.assertEqual(got, (want, want))
        for verb in ("bind", "unbind"):
            label = "python3 %s --root /p note %s no-mocks --sha %s" % (here, verb, sha)
            self.assertEqual((dialog.validate_label(label), rr_labels.validate_label(label)), (None, None))
            self.assertEqual(rr_labels.describe(shlex.split(label)), rr_labels.DESCRIPTIONS[("note", verb)])
        for message in (dialog.validate_label("git status"), rr_labels.validate_label("git status")):
            self.assertIn("note bind|unbind <name> --sha <12 hex>", message)
        self.assertEqual((dialog.NOTE_NAME_RE.pattern, dialog.NOTE_SHA_RE.pattern),
                         (rr_labels.NOTE_NAME_RE.pattern, rr_labels.NOTE_SHA_RE.pattern))

    def test_describe_is_plain_words_for_every_offered_command(self):
        here = os.path.abspath(state_mod.__file__)
        labels = ["python3 %s --root /p approve --by me" % here, "python3 %s reject --by me" % here,
                  "python3 %s profile set max20" % here, "python3 %s verify --scope all --by me" % here,
                  "python3 %s review --verdict pass --by me" % here, "python3 %s start --mode full --by me" % here,
                  "python3 %s memory enable" % here, "python3 %s --root /p batch on --by me" % here,
                  "python3 %s --root /p storage migrate --to db-local --apply" % here,
                  "git commit -m x -- a.py", "git push origin main", "npx riskrails@3.1.0 --yes"]
        lines = [rr_labels.describe(shlex.split(label)) for label in labels]
        self.assertEqual(len(set(lines)), len(labels))
        for line in lines:
            with self.subTest(line=line):
                self.assertTrue(line and "\n" not in line)
                for token in ("state.py", "--", "argv", "DIALOG", "python"):
                    self.assertNotIn(token, line)
        self.assertEqual(rr_labels.describe(["ls"]), rr_labels.describe(["python3", "/tmp/other.py", "x"]))

    def test_both_sides_share_the_limits(self):
        self.assertEqual((dialog.LINE_MAX, dialog.LOCK_STALE_S, dialog.LABEL_MAX, dialog.LEDGER_TYPES),
                         (rr_ledger.LEDGER_LINE_MAX, rr_locks.LOCK_STALE, rr_labels.LABEL_MAX,
                          rr_ledger.LEDGER_TYPES))


class TestSwitchContract(unittest.TestCase):
    """One rule for both switches: state.py dialog_on() and the hooks'
    switch_state() agree on every combination of their inputs."""

    CLEAR = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "AI_UNATTENDED", "CLAUDE_CODE_SESSION_ATTENDED",
             "CLAUDE_CONFIG_DIR", "CODEX_HOME", "CLAUDE_CODE_ENTRYPOINT")

    def test_tables_are_equal(self):
        self.assertEqual(rr_dialog.SESSION_ENV, dialog.SESSION_ENV)
        self.assertEqual(rr_dialog.DIALOG_TOOL, dialog.DIALOG_TOOL)
        self.assertEqual(rr_dialog.JSON_DEPTH_MAX, dialog.JSON_DEPTH_MAX)

    @staticmethod
    def nested(total, key_tail):
        """A valid object of exactly `total` nesting levels, the outer one counted."""
        return '{"%s": %s, "s": "[[{\\"]"}' % (key_tail, "[" * (total - 1) + "0" + "]" * (total - 1)) \
            if total > 1 else '{}'

    def test_nesting_cap_is_one_rule(self):
        """A file nested exactly JSON_DEPTH_MAX deep reads in both modules; one level
        deeper is malformed in both, whatever the stack depth."""
        cap = dialog.JSON_DEPTH_MAX
        for runtime in ("claude", "codex"):
            for total, ok in ((cap, True), (cap + 1, False)):
                with self.subTest(runtime=runtime, total=total), tempfile.TemporaryDirectory() as tmp:
                    root = os.path.join(tmp, "project")
                    os.makedirs(os.path.join(root, ".ai", "policies"))
                    with open(os.path.join(root, ".ai", "policies", "dialog.json"), "w", encoding="utf-8") as fh:
                        fh.write(self.nested(total, "enabled").replace('"enabled": ', '"enabled": true, "x": ', 1))
                    home = os.path.join(tmp, "home")
                    os.makedirs(os.path.join(home, "riskrails"))
                    tool = dialog.DIALOG_TOOL[runtime]
                    with open(os.path.join(home, "riskrails", "profile.json"), "w", encoding="utf-8") as fh:
                        fh.write(self.nested(total, "dialog").replace('"dialog": ', '"dialog": {"tool": "%s"}, "x": ' % tool, 1))
                    env = {"CODEX_HOME" if runtime == "codex" else "CLAUDE_CONFIG_DIR": home}
                    with mock.patch.dict(os.environ, env, clear=False):
                        self.assertEqual(dialog.dialog_policy(root) is not None, ok)
                        self.assertEqual(rr_dialog.dialog_policy(root) is not None, ok)
                        self.assertEqual(dialog.dialog_tool(runtime) == tool, ok)
                        self.assertEqual(rr_dialog.dialog_tool_verified(runtime) == tool, ok)

    def test_read_profile_survives_deep_nesting(self):
        """read_profile returns {} for a non-dict too, so the cap cases are objects: a dict
        nested exactly JSON_DEPTH_MAX deep is read, one level deeper is {} only because of the cap."""
        cap = rr_dialog.JSON_DEPTH_MAX

        def balanced(total):
            return '{"a":' + "[" * (total - 1) + "0" + "]" * (total - 1) + "}"
        for name, text, want in (("unterminated 200000", "[" * 200000, {}),
                                 ("balanced cap + 1", balanced(cap + 1), {}),
                                 ("balanced cap", balanced(cap), json.loads(balanced(cap)))):
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                os.makedirs(os.path.join(tmp, "riskrails"))
                with open(os.path.join(tmp, "riskrails", "profile.json"), "w", encoding="utf-8") as fh:
                    fh.write(text)
                with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp}, clear=False):
                    self.assertEqual(rr_profile.read_profile("claude"), want)

    def test_scanner_copies_agree_on_escapes(self):
        """The two json_loads_capped scanners are copies; a drift in one copy's string/escape
        handling must turn this red, so the table puts brackets next to quotes and backslashes."""
        cap = dialog.JSON_DEPTH_MAX

        def deep(total, head):
            return '{%s"a":%s0%s}' % (head, "[" * (total - 1), "]" * (total - 1))
        texts = [
            '{"a": "\\\\", "b": [[0]]}',                    # escaped backslash before the closing quote
            '{"a": "\\"[[", "b": 1}',                        # escaped quote, then brackets, inside a string
            '{"a": "[[[{{{]]]}}}", "b": [1]}',
            '{"a": "\u005b\u00e9\u4e2d", "b": []}',
            '{}', '[]', '',
            deep(cap, '"s": "\\"[[[", '),
            deep(cap + 1, '"s": "\\"[[[", '),
            deep(cap, '"s": "\\\\", '),
            deep(cap + 1, '"s": "\\\\", '),
            deep(cap, '"s": "\\\\\\"[{", '),
            deep(cap + 1, '"s": "]]]}}}", '),
        ]

        def run(module, text):
            try:
                return ("ok", module.json_loads_capped(text))
            except ValueError as exc:
                return ("err", type(exc).__name__ if not isinstance(exc, json.JSONDecodeError) else "decode")
        for text in texts:
            with self.subTest(text=text[:60]):
                a, b = run(dialog, text), run(rr_dialog, text)
                self.assertEqual(a[0], b[0])
                if a[0] == "ok":
                    self.assertEqual(a[1], b[1])
        # the cap itself is enforced, not just agreed on, in both copies
        for module in (dialog, rr_dialog):
            self.assertEqual(module.json_loads_capped(deep(cap, '"s": "\\"[[[", '))["s"], '"[[[')
            with self.assertRaises(ValueError):
                module.json_loads_capped(deep(cap + 1, '"s": "\\\\", '))

    @staticmethod
    def build(tmp, runtime, policy, tool):
        root = os.path.join(tmp, "project")
        os.makedirs(os.path.join(root, ".ai", "policies"))
        deep = "[" * 200000                  # nested past the parser's recursion limit
        if policy is not None:
            with open(os.path.join(root, ".ai", "policies", "dialog.json"), "w", encoding="utf-8") as fh:
                if policy == "nested":
                    fh.write(deep)
                elif policy in ("background", "background-text"):
                    # background_sessions: only the boolean true counts, a string is no opt-in
                    json.dump({"enabled": True,
                               "background_sessions": True if policy == "background" else "true"}, fh)
                else:
                    json.dump({"enabled": policy}, fh)
        home = os.path.join(tmp, "home")
        if tool != "missing":
            # "legacy": the verified tool, but only in the pre-3.4b <home>/claude-agentic/ file,
            # which no reader falls back to any more: it counts as no tool.
            folder = "claude-agentic" if tool == "legacy" else "riskrails"
            os.makedirs(os.path.join(home, folder))
            value = dialog.DIALOG_TOOL[runtime] if tool in ("verified", "legacy") else "Wrong"
            with open(os.path.join(home, folder, "profile.json"), "w", encoding="utf-8") as fh:
                if tool == "nested":
                    fh.write(deep)
                else:
                    json.dump({"dialog": {"tool": value}}, fh)
        return root, home

    def test_dialog_on_agrees_with_switch_state(self):
        """On the diagonal, where the environment and the payload carry the same
        session id or both none: "on" is a dict, "off" and "closed" are None.
        The off-diagonal cases are test_session_ids_that_differ."""
        seen = set()
        for runtime in ("claude", "codex"):
            for policy in (True, None, False, "nested", "background", "background-text"):
                for unattended in (False, True):
                    for attended0 in (False, True):
                        for tool in ("verified", "wrong", "missing", "legacy", "nested"):
                            for sid in ("sess-1234", ""):
                                for entrypoint in (None, "sdk-cli"):
                                    self.check(runtime, policy, unattended, attended0, tool, sid, sid, seen,
                                               entrypoint=entrypoint)
        self.assertEqual(seen, {"on", "off", "closed"})

    def test_background_sessions_opt_in(self):
        """dialog.json background_sessions: true keeps the switch on when Claude
        Code marks the session unattended (CLAUDE_CODE_SESSION_ATTENDED=0, a
        background job a human may still be chatting in). Only that marker: an
        explicit AI_UNATTENDED, a subagent, a missing session id, an unverified
        tool and a string instead of true still turn it off or close it."""
        for runtime in ("claude", "codex"):
            seen = set()
            with self.subTest(runtime=runtime):
                switch_cases = (
                    # policy, AI_UNATTENDED, ATTENDED=0, tool, session id -> hooks' state
                    (("background", False, True, "verified", "sess-1234"), "on"),
                    (("background", False, False, "verified", "sess-1234"), "on"),
                    ((True, False, True, "verified", "sess-1234"), "off"),
                    (("background-text", False, True, "verified", "sess-1234"), "off"),
                    (("background", True, True, "verified", "sess-1234"), "off"),
                    (("background", True, False, "verified", "sess-1234"), "off"),
                    (("background", False, True, "wrong", "sess-1234"), "off"),
                    (("background", False, True, "verified", ""), "closed"),
                    # risk ffae: the opt-in is for a background job of the CLI, never
                    # `claude -p` or an SDK host (CLAUDE_CODE_ENTRYPOINT sdk-*)
                    (("background", False, True, "verified", "sess-1234", "cli"), "on"),
                    (("background", False, True, "verified", "sess-1234", "sdk-cli"), "off"),
                    (("background", False, True, "verified", "sess-1234", "sdk-py"), "off"),
                    (("background", False, True, "verified", "sess-1234", "sdk-ts"), "off"),
                    (("background", False, False, "verified", "sess-1234", "sdk-cli"), "on"),
                )
                for args, want in switch_cases:
                    entrypoint = args[5] if len(args) > 5 else None
                    hooks, got = self.check(runtime, args[0], args[1], args[2], args[3], args[4], args[4], seen,
                                            entrypoint=entrypoint)
                    self.assertEqual(hooks, want, args)
                    self.assertEqual(bool(got), want == "on", args)
                with tempfile.TemporaryDirectory() as tmp:
                    root, home = self.build(tmp, runtime, "background", "verified")
                    env = {"CODEX_HOME" if runtime == "codex" else "CLAUDE_CONFIG_DIR": home,
                           "CLAUDE_CODE_SESSION_ATTENDED": "0"}
                    with mock.patch.dict(os.environ, env):
                        for var in self.CLEAR:      # the scratch home only, never the machine's profile
                            if var not in env:
                                os.environ.pop(var, None)
                        payload = {"session_id": "sess-1234", "agent_id": "a1"}
                        self.assertEqual(dialog.switch_state(root, runtime, payload), "closed",
                                         "a subagent stays closed under the opt-in")

    def test_session_ids_that_differ(self):
        """The one place the switches may differ. The hooks compare the payload's
        session id with their own environment's; dialog_on() only has the
        environment. (a) payload id, no environment id: hooks "on" (no own id to
        contradict), dialog_on None (no session to bind a pick to) - a pick cannot
        be bound, so the commit is denied: fail-safe. (b) environment id, no
        payload id: hooks "closed", dialog_on a dict (it never sees the payload),
        so only a payload-less call, which the hooks refuse anyway, differs.
        (c) different ids: hooks "closed", dialog_on a dict for the environment's
        id; the hook refuses the call, so the dict is never used to act on it."""
        for runtime in ("claude", "codex"):
            for tool in ("verified", "wrong"):
                seen = set()
                with self.subTest(runtime=runtime, tool=tool):
                    hooks, got = self.check(runtime, True, False, False, tool, "", "sess-1234", seen)
                    self.assertEqual((hooks, got), ("on" if tool == "verified" else "off", None))
                    hooks, got = self.check(runtime, True, False, False, tool, "sess-1234", "", seen)
                    self.assertEqual(hooks, "closed" if tool == "verified" else "off")
                    self.assertEqual(bool(got), tool == "verified")
                    hooks, got = self.check(runtime, True, False, False, tool, "sess-1234", "sess-other", seen)
                    self.assertEqual(hooks, "closed" if tool == "verified" else "off")
                    self.assertEqual(bool(got), tool == "verified")
                    if got:
                        self.assertEqual(got["session"], "sess-1234")

    def test_ai_unattended_is_one_rule(self):
        """Risk 0587: AI_UNATTENDED is set when it is non-empty and not 0, false
        or no (case and blanks ignored) — in both switches."""
        for runtime in ("claude", "codex"):
            seen = set()
            for value, want in (("1", "off"), ("yes", "off"), ("true", "off"), ("TRUE", "off"),
                                ("anything", "off"), ("0", "on"), ("false", "on"), ("No", "on"),
                                (" 0 ", "on"), ("", "on")):
                with self.subTest(runtime=runtime, value=value):
                    hooks, got = self.check(runtime, True, value, False, "verified", "sess-1234", "sess-1234",
                                            seen)
                    self.assertEqual(hooks, want)
                    self.assertEqual(bool(got), want == "on")

    def check(self, runtime, policy, unattended, attended0, tool, env_sid, payload_sid, seen,
              entrypoint=None):
        """Runs both switches; returns (hooks' state, dialog_on's result).
        unattended: True sets AI_UNATTENDED=1, a string sets that very value."""
        name = "%s policy=%s unattended=%r attended0=%s tool=%s env_session=%r payload_session=%r entrypoint=%s" % (
            runtime, policy, unattended, attended0, tool, env_sid, payload_sid, entrypoint)
        sid = payload_sid
        diagonal = env_sid == payload_sid
        with tempfile.TemporaryDirectory() as tmp:
            root, home = self.build(tmp, runtime, policy, tool)
            env = {"CODEX_HOME" if runtime == "codex" else "CLAUDE_CONFIG_DIR": home}
            if env_sid:
                env[dialog.SESSION_ENV[runtime]] = env_sid
            if isinstance(unattended, str):
                env["AI_UNATTENDED"] = unattended
            elif unattended:
                env["AI_UNATTENDED"] = "1"
            if attended0:
                env["CLAUDE_CODE_SESSION_ATTENDED"] = "0"
            if entrypoint:
                env["CLAUDE_CODE_ENTRYPOINT"] = entrypoint
            payload = {"session_id": sid, "hook_event_name": "PreToolUse"}
            with mock.patch.dict(os.environ, env, clear=False):
                for var in self.CLEAR:
                    if var not in env:
                        os.environ.pop(var, None)
                hooks = dialog.switch_state(root, runtime, payload)
                got = rr_dialog.dialog_on(root, runtime=runtime)
        with self.subTest(name):
            seen.add(hooks)
            if diagonal:
                self.assertEqual(bool(got), hooks == "on")
                if hooks == "on":
                    self.assertEqual(got["session"], payload["session_id"])
                if not sid and policy is True and tool == "verified" and not unattended and not attended0:
                    self.assertEqual(hooks, "closed")
                    self.assertIsNone(got)
            if hooks == "off":
                self.assertIsNone(got)
        return hooks, got


if __name__ == "__main__":
    unittest.main()
