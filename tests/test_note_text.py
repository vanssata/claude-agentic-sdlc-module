#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
note_text (docs/sdlc/specs/agent-notes.md, R6, R9, R12): make, parse, render and the round trip
between them, rev_of, secrets, matches and rule_text, plus the running time of its patterns on a
500 KB body. Invented notes only; fake secrets are built by concatenation.
"""
import importlib.util
import os
import random
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
SPEC = importlib.util.spec_from_file_location("note_text", os.path.join(ROOT, "skills", "ai-task", "note_text.py"))
nt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nt)
import memory_format as mf  # noqa: E402  pylint: disable=wrong-import-position
FACTOR = float(os.environ.get("AI_TIMED_FACTOR") or 1)

# One invented secret per mf.REDACTIONS entry, in order, each split so a scanner does not flag this file.
FAKE = [
    "-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n-----END RSA " + "PRIVATE KEY-----",
    "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "gh" + "p_" + "a" * 24,
    "github" + "_pat_" + "A" * 22,
    "xo" + "xb-" + "1234567890ab",
    "s" + "k-" + "abcdefghijklmnopqrst",
    "np" + "m_" + "a" * 24,
    "e" + "yJ" + "abcdefgh.abcdefgh.abcdefgh",
    "Bear" + "er " + "abcdefghijklmnop",
    "pass" + "word: hunter2",
    "https://us" + "er:pw@example.com/x",
]


def note(**over):
    fields = {"name": "demo-note", "type": "feedback", "description": "Prefer small steps", "body": "Body text.",
              "files": (), "extra": None}
    fields.update(over)
    return nt.make(fields["name"], fields["type"], fields["description"], fields["body"], fields["files"],
                   fields["extra"])


def parts(n):
    return n["name"], n["type"], n["description"], n["body"], n["files"], n["extra"]


class MakeCase(unittest.TestCase):
    def test_a_valid_note_has_exactly_six_fields(self):
        n = note(files=["a/b.py"], extra={"k": 1})
        self.assertEqual(sorted(n), ["body", "description", "extra", "files", "name", "type"])
        self.assertEqual((n["files"], n["extra"]), (["a/b.py"], {"k": 1}))

    def test_names(self):
        for name in ("a", "A1", "x.y_z-1", "a" * 64):
            self.assertEqual(note(name=name)["name"], name)
        for name in ("", "a" * 65, "-a", ".a", "a b", "a/b", "a\n", "é", None, 5):
            with self.assertRaises(nt.NoteError, msg=repr(name)):
                note(name=name)

    def test_types(self):
        for kind in ("user", "feedback", "project", "reference"):
            self.assertEqual(note(type=kind)["type"], kind)
        for kind in ("", "Feedback", "other", None):
            with self.assertRaises(nt.NoteError):
                note(type=kind)

    def test_blank_description_is_refused(self):
        for text in ("", "   ", "\n\t "):
            with self.assertRaises(nt.NoteError):
                note(description=text)

    def test_line_endings_become_lf(self):
        n = note(description="a\r\nb\rc", body="x\r\ny\rz", files=["p\r\nq"], extra={"k\r": "v\r\nw", "l": ["\r"]})
        self.assertEqual((n["description"], n["body"], n["files"]), ("a\nb\nc", "x\ny\nz", ["p\nq"]))
        self.assertEqual(n["extra"], {"k\n": "v\nw", "l": ["\n"]})

    def test_text_that_is_not_utf8_is_refused(self):
        for field in ("description", "body"):
            with self.assertRaises(nt.NoteError):
                note(**{field: "a\ud800b"})
        with self.assertRaises(nt.NoteError):
            note(extra={"k": "\udc00"})
        with self.assertRaises(nt.NoteError):
            note(files=["\ud800"])

    def test_files_must_be_a_list_of_paths(self):
        for files in ("a/b", b"a", [1], ["a", " "], [""]):
            with self.assertRaises(nt.NoteError, msg=repr(files)):
                note(files=files)
        self.assertEqual(note(files=("a", "b"))["files"], ["a", "b"])

    def test_extra_must_be_json(self):
        for extra in ([], "x", {1: 2}, {"k": object()}, {"k": {"j": {1, 2}}}, {"k": float("nan")}, {"k": float("inf")},
                      {"k": 10 ** 5000}):
            with self.assertRaises(nt.NoteError):
                note(extra=extra)
        deep = cur = {}
        for _ in range(40):
            cur["d"] = {}
            cur = cur["d"]
        with self.assertRaises(nt.NoteError):
            note(extra=deep)

    def test_extra_keys_that_are_note_fields_are_refused(self):
        for extra in ({"name": "x"}, {"description": "x"}, {"metadata": "x"}, {"metadata": {"type": "user"}},
                      {"metadata": {"files": []}}):
            with self.assertRaises(nt.NoteError, msg=repr(extra)):
                note(extra=extra)
        self.assertEqual(note(extra={"metadata": {}})["extra"], {})
        self.assertEqual(note(extra={"type": "x", "files": [1]})["extra"], {"type": "x", "files": [1]})

    def test_make_copies_its_input(self):
        files, extra = ["a"], {"k": [1]}
        n = note(files=files, extra=extra)
        files.append("b")
        extra["k"].append(2)
        self.assertEqual((n["files"], n["extra"]), (["a"], {"k": [1]}))

    def test_the_error_names_the_way_out_and_never_the_text(self):
        with self.assertRaises(nt.NoteError) as ctx:
            note(description="a\ud800 hunter2")
        self.assertNotIn("hunter2", str(ctx.exception))
        self.assertIn("remove", str(ctx.exception))


class ParseCase(unittest.TestCase):
    def test_no_frontmatter_is_all_body(self):
        for text in ("", "just text\n", "a\n---\nb\n", "--- not a delimiter\nx"):
            self.assertEqual(nt.parse(text), {"name": None, "type": None, "description": None, "body": text,
                                              "files": [], "extra": {}})

    def test_the_claude_format(self):
        got = nt.parse("---\nname: pref\ndescription: Short one\nmetadata:\n  type: user\n---\n\nHello\n")
        self.assertEqual(got, {"name": "pref", "type": "user", "description": "Short one", "body": "Hello",
                               "files": [], "extra": {}})

    def test_absent_fields_are_none_and_the_body_stays(self):
        got = nt.parse("---\nfoo: bar\n---\nbody\n")
        self.assertEqual((got["name"], got["type"], got["description"], got["body"], got["extra"]),
                         (None, None, None, "body", {"foo": "bar"}))
        self.assertEqual(nt.parse("---\n---\n\nx")["extra"], {})

    def test_type_from_metadata_else_top_level(self):
        self.assertEqual(nt.parse("---\ntype: project\n---\n")["type"], "project")
        self.assertEqual(nt.parse("---\nmetadata:\n  type: user\n---\n")["type"], "user")
        both = nt.parse("---\ntype: project\nmetadata:\n  type: user\n---\n")
        self.assertEqual((both["type"], both["extra"]), ("user", {"type": "project"}))

    def test_other_metadata_keys_go_to_extra_with_nothing_lost(self):
        got = nt.parse("---\nname: n\nmetadata:\n  type: user\n  originSessionId: abc\n  n: 3\nowner: me\n---\n")
        self.assertEqual(got["extra"], {"metadata": {"originSessionId": "abc", "n": 3}, "owner": "me"})

    def test_files_live_in_metadata(self):
        got = nt.parse("---\nmetadata:\n  files: [a/b.py, \"c d\"]\n---\n")
        self.assertEqual((got["files"], got["extra"]), (["a/b.py", "c d"], {}))
        got = nt.parse("---\nmetadata:\n  files:\n    - a\n    - b\n---\n")
        self.assertEqual(got["files"], ["a", "b"])
        with self.assertRaises(nt.NoteError):
            nt.parse("---\nmetadata:\n  files: a\n---\n")

    def test_bom_and_crlf(self):
        got = nt.parse("\ufeff---\r\nname: a\r\ndescription: d\r\n---\r\n\r\nl1\r\nl2\r\n")
        self.assertEqual((got["name"], got["description"], got["body"]), ("a", "d", "l1\nl2"))

    def test_quoted_values(self):
        got = nt.parse("---\ndescription: \"a \\\"b\\\" \\n \\u00e9 \\x41 \\t\"\nname: 'it''s'\n---\n")
        self.assertEqual(got["description"], 'a "b" \n é A \t')
        self.assertEqual(got["name"], "it's")
        got = nt.parse("---\nk: \"a\\ud83d\\ude00b\"\n---\n")
        self.assertEqual(got["extra"]["k"], "a\U0001f600b")

    def test_a_colon_and_a_hash_inside_a_value(self):
        got = nt.parse("---\ndescription: Use this: always # not part\nk: \"a # b: c\"\nu: http://x.y/z#a\n---\n")
        self.assertEqual(got["description"], "Use this: always")
        self.assertEqual(got["extra"], {"k": "a # b: c", "u": "http://x.y/z#a"})

    def test_plain_and_quoted_continuation_lines(self):
        got = nt.parse("---\ndescription: one\n  two\n\n  three\nk: \"a\n  b\n\n  c \\\n  d\"\nj: 'x\n y'\nz: 1\n---\n")
        self.assertEqual(got["description"], "one two\nthree")
        self.assertEqual(got["extra"], {"k": "a b\nc d", "j": "x y", "z": 1})

    def test_block_scalars(self):
        text = ("---\nlit: |\n  a\n   b\n\n  c\n\nclip: |\n  x\n\nstrip: |-\n  x\n\nkeep: |+\n  x\n\n\nfold: >\n  a\n  b\n\n  c\n"
                "   more\n  d\nfoldstrip: >-\n  p\n  q\nnum: |2\n    sp\nend: 1\n---\n")
        self.assertEqual(nt.parse(text)["extra"], {
            "lit": "a\n b\n\nc\n", "clip": "x\n", "strip": "x", "keep": "x\n\n\n",
            "fold": "a b\nc\n more\nd\n", "foldstrip": "p q", "num": "  sp\n", "end": 1})

    def test_description_as_a_block_scalar(self):
        self.assertEqual(nt.parse("---\ndescription: >-\n  long text\n  more\nname: n\n---\n")["description"],
                         "long text more")

    def test_lists_and_flow_collections(self):
        got = nt.parse("---\nl:\n  - a\n  - \"b\"\n  - 3\n  - |\n    t\nsame:\n- x\n- y\nf: [a, 'b', 2, true, null, [1, 2], {k: v}]\n"
                       "m: {\"a\": 1, b: [x]}\ne: []\nd: {}\n---\n")
        self.assertEqual(got["extra"], {"l": ["a", "b", 3, "t\n"], "same": ["x", "y"],
                                        "f": ["a", "b", 2, True, None, [1, 2], {"k": "v"}], "m": {"a": 1, "b": ["x"]},
                                        "e": [], "d": {}})

    def test_nested_blocks_and_comments(self):
        got = nt.parse("---\n# top\na:\n  b:\n    c: 1  # trailing\n  # inside\n  d: x\n\ne: ~\n---\n")
        self.assertEqual(got["extra"], {"a": {"b": {"c": 1}, "d": "x"}, "e": None})

    def test_scalars_resolve_but_name_and_description_stay_text(self):
        got = nt.parse("---\nname: 123\ndescription: true\na: 1\nb: 1.5\nc: 1e3\nd: false\ne: null\nf: 010x\ng: -0\n---\n")
        self.assertEqual((got["name"], got["description"]), ("123", "true"))
        self.assertEqual(got["extra"], {"a": 1, "b": 1.5, "c": 1000.0, "d": False, "e": None, "f": "010x", "g": 0})

    def test_body_with_delimiters_is_kept(self):
        got = nt.parse("---\nname: a\n---\n\n---\nname: b\n---\ntext\n")
        self.assertEqual((got["name"], got["body"]), ("a", "---\nname: b\n---\ntext"))

    def test_line_separators_do_not_split(self):
        got = nt.parse("---\nname: a\n---\n\nx\u2028y\u0085z\x0bw\n")
        self.assertEqual(got["body"], "x\u2028y\u0085z\x0bw")

    def test_what_it_cannot_read_names_the_line(self):
        cases = [
            ("---\nname: a\nplain text\n---\n", 3),
            ("---\nname: a\n---\n".replace("---\nname", "---\n\nname", 1).replace("name: a", "name: a\nname: b"), 4),
            ("---\na:\n  b: 1\n c: 2\n---\n", 4),
            ("---\na: &x 1\n---\n", 2),
            ("---\nl:\n  - k: v\n---\n", 3),
            ("---\nl: [a, b\n---\n", 2),
            ("---\nk: \"open\n---\n", 2),
            ("---\nk: \"\\q\"\n---\n", 2),
            ("---\nk: \"x\" tail\n---\n", 2),
            ("---\n\tk: 1\n---\n", 2),
            ("---\n- a\n---\n", 2),
            ("---\nmetadata: x\n---\n", 2),
            ("---\nname:\n  - a\n---\n", 2),
            ("---\nk: |x\n  a\n---\n", 2),
            ("---\nname: a\nmetadata:\n  type: [x]\n---\n", 4),
        ]
        for text, line in cases:
            with self.assertRaises(nt.NoteError, msg=repr(text)) as ctx:
                nt.parse(text)
            self.assertIn("line %d" % line, str(ctx.exception), repr(text))

    def test_an_unclosed_frontmatter_is_refused(self):
        with self.assertRaises(nt.NoteError) as ctx:
            nt.parse("---\nname: a\nbody\n")
        self.assertIn("line 1", str(ctx.exception))

    def test_nesting_deeper_than_the_limit_is_refused(self):
        text = "---\n" + "".join("%sk:\n" % (" " * i) for i in range(60)) + "---\n"
        with self.assertRaises(nt.NoteError):
            nt.parse(text)
        with self.assertRaises(nt.NoteError):
            nt.parse("---\nk: " + "[" * 100 + "]" * 100 + "\n---\n")


class RenderCase(unittest.TestCase):
    def test_the_layout(self):
        n = note(name="some-name", description='He said "hi": ok', body="body")
        self.assertEqual(nt.render(n), '---\nname: some-name\ndescription: "He said \\"hi\\": ok"\nmetadata:\n'
                                       '  type: feedback\n---\n\nbody\n')

    def test_files_and_extra(self):
        n = note(files=["a b/c.py"], extra={"metadata": {"s": "x"}, "k": [1, None], "odd key": True, "": 0})
        self.assertEqual(nt.render(n), '---\nname: demo-note\ndescription: "Prefer small steps"\nmetadata:\n'
                                       '  type: feedback\n  files: ["a b/c.py"]\n  s: "x"\nk: [1, null]\n'
                                       '"odd key": true\n"": 0\n---\n\nBody text.\n')

    def test_line_break_characters_are_escaped_in_the_frontmatter(self):
        text = nt.render(note(description="a\u2028b\u0085c\x0bd\u2029e\x7f", extra={"k\u2028": "\ufeff"}))
        head = text.split("\n---\n")[0]
        for ch in "\u2028\u2029\u0085\x0b\x7f\ufeff":
            self.assertNotIn(ch, head)

    def test_a_name_that_yaml_would_read_as_a_value_is_quoted(self):
        for name in ("true", "null", "123", "1.5", "1e3"):
            self.assertIn('name: "%s"' % name, nt.render(note(name=name)))
        self.assertIn("name: 1.2.3\n", nt.render(note(name="1.2.3")))

    def test_render_checks_the_note(self):
        with self.assertRaises(nt.NoteError):
            nt.render({"name": None, "type": None, "description": None, "body": "", "files": [], "extra": {}})


def hard_notes():
    nasty = ["---", "---\nname: x\n---", "\n", "\n\n", "", " ", "  lead", "trail  ", "\"", "'", "a: b", "# c", "- d", "[e]",
             "{f}", "true", "null", "123", "1.5e3", "~", "x\u2028y", "\u0085", "\x0b", "\x0c", "\x1c\x1d\x1e", "\x00",
             "\ufeff", "\U0001f600", "日本語", "Привет", "\\", "\\n", "|", ">", "&a", "*b", "!c", "%d", "@e", "`f", "'' ''",
             "\t", "name: x", "metadata:", "  type: user", "key: |", "http://x/y?a=b#c"]
    out = []
    for text in nasty:
        out.append(note(description="d" + text, body=text))
        out.append(note(description="d" + text, body="\n" + text + "\n", extra={"k": text, text or "e": text}))
    out += [
        note(body=""), note(body="\n"), note(body="\n\n\nx\n\n\n"), note(body="---"), note(body="---\n---\n"),
        note(body="---\nname: other\n---\n\nbody"), note(body="\ufeffx"),
        note(files=["a/b.py", "docs/", "*.md", "with space/x", "uni/é"]),
        note(extra={"n": None, "b": False, "i": 3, "f": 0.1, "f2": 1e22, "f3": -0.0, "big": 10 ** 40, "s": "3",
                    "l": [], "m": {}, "nest": {"a": [1, {"b": [None, "c"]}]}}),
        note(extra={"metadata": {"k": "v", "n": {"x": 1}}, "type": "project", "files": ["x"], "name.x": 1}),
        note(extra={"y": "---", "\n": 1, "---": 2, "a: b": 3, "- x": 4, "#": 5, "[": 6, "k\u2028": 7}),
    ]
    return out


def random_json(rng, pool, depth=0):
    kind = rng.randrange(8 if depth < 3 else 6)
    if kind == 0:
        return None
    if kind == 1:
        return rng.random() < 0.5
    if kind == 2:
        return rng.randrange(-10 ** rng.randrange(1, 30), 10 ** rng.randrange(1, 30))
    if kind == 3:
        return rng.uniform(-1, 1) * 10 ** rng.randrange(-20, 25)
    if kind in (4, 5):
        return random_text(rng, pool)
    if kind == 6:
        return [random_json(rng, pool, depth + 1) for _ in range(rng.randrange(4))]
    return {random_text(rng, pool): random_json(rng, pool, depth + 1) for _ in range(rng.randrange(4))}


def random_text(rng, pool):
    return "".join(rng.choice(pool) for _ in range(rng.randrange(8)))


POOL = ["a", "b", "1", "-", "---", "\n", " ", "\"", "'", ":", "#", "\\", "[", "]", "{", "}", ",", "\u2028", "\u2029", "\u0085",
        "\x0b", "\r", "\x00", "\x7f", "é", "日", "\U0001f600", "\t", "|", ">", "&", "*", "!", "%", "@", "`", "- ", "k: v",
        "true", "null", "\ufeff"]


class RoundTripCase(unittest.TestCase):
    def check(self, n):
        text = nt.render(n)
        self.assertEqual(nt.parse(text), n, repr(text))
        self.assertEqual(nt.render(nt.parse(text)), text)

    def test_hand_picked_notes(self):
        for n in hard_notes():
            self.check(n)

    def test_seeded_random_notes(self):
        rng = random.Random(20261204)
        accepted = 0
        for _ in range(2500):
            extra = {random_text(rng, POOL): random_json(rng, POOL) for _ in range(rng.randrange(4))}
            for key in ("name", "description"):
                extra.pop(key, None)
            if rng.random() < 0.3:
                extra["metadata"] = {random_text(rng, POOL): random_json(rng, POOL, 1) for _ in range(rng.randrange(3))}
                extra["metadata"].pop("type", None)
                extra["metadata"].pop("files", None)
            try:
                n = nt.make("n" + random_text(rng, "abc.-_Z09"), rng.choice(nt.TYPES), "d" + random_text(rng, POOL),
                            random_text(rng, POOL * 2), [("f" + random_text(rng, POOL)) for _ in range(rng.randrange(3))],
                            extra)
            except nt.NoteError:
                continue
            accepted += 1
            self.check(n)
        self.assertGreater(accepted, 2000)

    def test_extra_that_came_from_parsing_a_real_file(self):
        real = ("\ufeff---\r\nname: real-one\r\ndescription: >-\r\n  a long\r\n  description: with colon\r\ntype: project\r\n"
                "metadata:\r\n  type: user\r\n  originSessionId: 0f3a\r\n  tags:\r\n    - a\r\n    - 'b c'\r\n  note: |\r\n"
                "    l1\r\n\r\n    l2\r\n  deep:\r\n    x: [1, 2]\r\nother: \"multi\r\n  line\"\r\nflag: true\r\nnone:\r\n---\r\n\r\n"
                "Body --- here\r\n---\r\nmore\r\n")
        parsed = nt.parse(real)
        n = nt.make(*parts(parsed))
        self.assertEqual(n, parsed)
        self.assertEqual(parsed["extra"]["metadata"]["deep"], {"x": [1, 2]})
        self.assertEqual(parsed["extra"]["type"], "project")
        self.check(n)


class DepthCase(unittest.TestCase):
    def test_every_depth_make_accepts_can_be_parsed_again(self):
        accepted = []
        for depth in range(1, 30):
            for leaf, wrap in ((1, lambda v: [v]), ("x", lambda v: {"k": v}), ([], lambda v: [v])):
                value = leaf
                for _ in range(depth):
                    value = wrap(value)
                for extra in ({"deep": value}, {"metadata": {"deep": value}}):
                    try:
                        made = nt.make("n", "project", "d", "b", extra=extra)
                    except nt.NoteError:
                        continue
                    accepted.append(depth)
                    self.assertEqual(nt.parse(nt.render(made)), made, "depth %d" % depth)
        self.assertGreaterEqual(max(accepted), 8)


class RevCase(unittest.TestCase):
    def test_rev_is_stable_and_covers_every_field(self):
        base = note(files=["a"], extra={"k": 1})
        rev = nt.rev_of(base)
        self.assertRegex(rev, r"^n1-[0-9a-f]{24}$")
        self.assertEqual(rev, nt.rev_of(dict(reversed(list(base.items())))))
        self.assertEqual(rev, nt.rev_of(nt.parse(nt.render(base))))
        for change in ({"name": "other"}, {"type": "user"}, {"description": "x"}, {"body": "x"}, {"files": ["b"]},
                       {"extra": {"k": 2}}):
            self.assertNotEqual(rev, nt.rev_of(note(**dict({"files": ["a"], "extra": {"k": 1}}, **change))), change)

    def test_rev_uses_the_canonical_json(self):
        import hashlib  # pylint: disable=import-outside-toplevel
        n = note()
        self.assertEqual(nt.rev_of(n), "n1-" + hashlib.sha256(mf.canonical(n)).hexdigest()[:24])


class SecretsCase(unittest.TestCase):
    def test_every_pattern_has_a_name(self):
        self.assertEqual(len(nt.SECRET_NAMES), len(mf.REDACTIONS))
        self.assertEqual(len(set(nt.SECRET_NAMES)), len(nt.SECRET_NAMES))
        self.assertEqual(len(FAKE), len(mf.REDACTIONS))

    def test_each_pattern_is_found_by_name(self):
        for k, fake in enumerate(FAKE):
            hits = nt.secrets(note(body="first line\nsee " + fake + "\n"))
            self.assertIn(("body", 2, nt.SECRET_NAMES[k]), hits, nt.SECRET_NAMES[k])

    def test_every_field_is_checked(self):
        fake = FAKE[1]
        n = note(name="secret-name", description="d " + fake, body="x\n\n" + fake, files=["ok", "p/" + fake],
                 extra={"k": "a\n" + fake, "list": ["x", fake], "metadata": {"deep": {"y": fake}}})
        got = {(f, line) for f, line, name in nt.secrets(n) if name == nt.SECRET_NAMES[1]}
        self.assertEqual(got, {("description", 1), ("body", 3), ("files", 2), ("extra", 2), ("extra", 4), ("extra", 5)})

    def test_extra_is_checked_as_key_colon_value(self):
        for extra in ({"pass" + "word": "x"}, {"metadata": {"api" + "_key": "x"}}, {"to" + "ken": ["x"]}):
            self.assertEqual([h[0] for h in nt.secrets(note(extra=extra))], ["extra"], extra)
        self.assertEqual(nt.secrets(note(extra={"fine": "x", "n": 3})), [])

    def test_a_clean_note_has_none(self):
        self.assertEqual(nt.secrets(note(files=["a/b"], extra={"k": "v"})), [])

    def test_a_line_is_reported_once_per_pattern_and_the_value_never(self):
        value = "hunter" + "2zzz"
        n = note(body=("pass" + "word: " + value + " ") * 3 + "\nnext\n" + "pass" + "word=" + value)
        hits = nt.secrets(n)
        self.assertEqual(hits, [("body", 1, "secret-assignment"), ("body", 3, "secret-assignment")])
        self.assertNotIn(value, repr(hits))

    def test_a_partial_note_does_not_raise(self):
        self.assertEqual(nt.secrets({"body": "x"}), [])


class MatchCase(unittest.TestCase):
    def test_a_listed_file(self):
        n = note(files=["src/a.py", "docs/"])
        self.assertTrue(nt.matches(n, ["src/a.py"], ""))
        self.assertTrue(nt.matches(n, ["docs/x/y.md"], ""))
        self.assertTrue(nt.matches(note(files=["src/*.py"]), ["src/a.py"], ""))
        self.assertFalse(nt.matches(n, ["src/b.py", "other/"], ""))

    def test_a_path_in_the_body(self):
        n = note(body="Edit `skills/ai-task/state.py:120`, then **docs/x.md**.\nSee (lib/a/b.c).")
        for path in ("skills/ai-task/state.py", "docs/x.md", "lib/a/b.c", "skills/"):
            self.assertTrue(nt.matches(n, [path], ""), path)
        self.assertFalse(nt.matches(n, ["lib/a/b.d", "state.py"], ""))

    def test_a_url_or_a_glob_in_prose_matches_nothing(self):
        n = note(body="See https://example.com/docs/guide and http://x.y/a/b. Use src/*.py or **/* or */*.\n")
        for files in (["docs/guide"], ["example.com/docs/guide"], ["src/a.py"], ["a/b"], ["x.y/a/b"], ["src/"], ["*"]):
            self.assertFalse(nt.matches(n, files, ""), files)

    def test_a_task_file_that_is_everything_matches_nothing_by_itself(self):
        n = note(body="Look at /etc/hosts and src/a.py")
        for files in ([""], ["."], ["/"], [None, 3]):
            self.assertFalse(nt.matches(n, files, ""), files)

    def test_two_goal_words(self):
        n = note(name="release-checklist", description="Always run the Release checklist before tagging a version")
        self.assertTrue(nt.matches(n, [], "prepare the release and walk the checklist"))
        self.assertTrue(nt.matches(n, [], "TAGGING a VERSION"))
        self.assertFalse(nt.matches(n, [], "prepare the release"))
        self.assertFalse(nt.matches(n, [], "release release release"))
        self.assertFalse(nt.matches(n, [], "a bug in the run"))
        self.assertFalse(nt.matches(n, [], "releases checklists"))

    def test_cyrillic_goal_words(self):
        n = note(description="Винаги проверявай ТЕСТОВЕТЕ преди пускане")
        self.assertTrue(nt.matches(n, [], "пускане след тестовете и проверявай"))
        self.assertFalse(nt.matches(n, [], "само пускане"))

    def test_goal_words_are_words_not_substrings(self):
        n = note(name="n", description="unreleased checklists")
        self.assertFalse(nt.matches(n, [], "release checklist"))

    def test_short_words_do_not_count(self):
        n = note(description="the new way to add one api key now")
        self.assertFalse(nt.matches(n, [], "the new way to add"))

    def test_no_goal_no_files(self):
        self.assertFalse(nt.matches(note(), [], None))


class RuleCase(unittest.TestCase):
    def test_a_description_becomes_one_line(self):
        self.assertEqual(nt.rule_text(note(description="  one \n\t two\u2028three\n")), "one two three")

    def test_the_limit_is_300_characters(self):
        self.assertEqual(len(nt.rule_text(note(description="x" * 300))), 300)
        with self.assertRaises(nt.NoteError) as ctx:
            nt.rule_text(note(description="x" * 301))
        self.assertIn("300", str(ctx.exception))
        self.assertEqual(len(nt.rule_text(note(description="a " * 150))), 299)

    def test_a_character_that_cannot_be_shown_is_refused(self):
        for ch in ("\x00", "\x1b", "\u200b", "\x7f", "\ufeff"):
            with self.assertRaises(nt.NoteError, msg=repr(ch)):
                nt.rule_text(note(description="a" + ch + "b"))

    def test_it_never_cuts(self):
        n = note(description="é" * 301)
        with self.assertRaises(nt.NoteError):
            nt.rule_text(n)


def runs(size):
    unit = ["a" * 997 + "/", "/" * 1000, "." * 1000, "a/" * 500, "a." * 500, "a.b/" * 250, "a_b-c" * 200, "x\n" * 500]
    return ["".join(u * (size // len(u) + 1) for u in [unit[k]])[:size] for k in range(len(unit))]


class TimedCase(unittest.TestCase):
    """500 KB bodies of long runs of word characters, slashes and dots: each pattern of this module stays linear."""
    SIZE = 500 * 1024

    def timed(self, label, call, max_s):
        start = time.perf_counter()
        call()
        took = time.perf_counter() - start
        self.assertLess(took, max_s * FACTOR, "%s took %.2f s (budget %.1f s)" % (label, took, max_s * FACTOR))

    def test_matches_on_adversarial_bodies(self):
        files = ["src/a/b.py", "docs/", "lib/*.c"]
        for k, body in enumerate(runs(self.SIZE)):
            n = note(body=body, description="x " + body[:2000])
            self.timed("matches %d" % k, lambda n=n, goal="alpha beta gamma delta " + body[:5000]: nt.matches(n, files, goal), 3)

    def test_matches_on_many_distinct_paths(self):
        body = " ".join("dir%d/sub%d/file%d.py" % (k, k % 7, k) for k in range(20000))
        n = note(body=body[:self.SIZE])
        self.timed("many paths", lambda: nt.matches(n, ["a/b.py", "c/d/", "e/*.f"], "x"), 5)

    def test_parse_and_render_on_adversarial_bodies(self):
        for k, body in enumerate(runs(self.SIZE)):
            n = note(body=body)
            text = []
            self.timed("render %d" % k, lambda n=n, text=text: text.append(nt.render(n)), 2)
            self.timed("parse %d" % k, lambda text=text, n=n: self.assertEqual(nt.parse(text[0]), n), 2)

    def test_parse_on_adversarial_frontmatter(self):
        for k, run in enumerate(runs(self.SIZE)):
            for head in ("d: %s", "d: \"%s\"", "d: '%s'", "d: [%s]", "d: |\n  %s", "d: >\n  %s", "d: %s\n  %s"):
                text = "---\n" + head.replace("%s", run.replace("\n", " ")) + "\n---\nbody"
                self.timed("frontmatter %d %s" % (k, head), lambda t=text: nt.parse(t), 2)
        many = "---\n" + "\n".join("k%d: \"%s\"" % (i, "\\\\" * 5) for i in range(20000)) + "\n---\n"
        self.timed("20000 keys", lambda: nt.parse(many), 3)
        lines = "---\nd: \"" + "\n  word " * 50000 + "\"\n---\n"
        self.timed("long quoted scalar", lambda: nt.parse(lines), 3)

    def test_secrets_on_an_ordinary_large_body(self):
        body = ("word " * 40 + "\n") * 2500
        self.timed("secrets", lambda: nt.secrets(note(body=body)), 3)


if __name__ == "__main__":
    unittest.main()
