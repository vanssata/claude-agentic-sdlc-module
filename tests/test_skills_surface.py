#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The skills surface (R1): seven `rr-` skills named for the job — eight with
`rr-build-all`, the batch loop — the ten old alias skills are gone (R19), and no skill text that calls a `state.py` subcommand or an agent the
redesign removes.

`step_test_command` hands every test path to bash; the line above makes bash
re-run this file under python3.
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT =os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills")

NEW = ("rr-setup", "rr-spec", "rr-plan", "rr-build", "rr-build-all", "rr-review", "rr-ship", "rr-status")
# The ten old alias skills are gone (R19): their SKILL.md files are deleted; ai-audit, ai-init,
# ai-task, project-init, project-update and usage-report keep the code and templates their
# replacements read, so those directories stay without a SKILL.md.
ALIASES = {}
# The spec's "removed (19)" (§Interfaces, state.py surface).
REMOVED_COMMANDS = ("init get stage risk triage quick plan remediate step review-gate test-run step-split "
                    "set risks modules questions note events done archive").split()
# Every agent but the five that remain after 2.4: Explore, log-reader,
# ai-discovery, ai-reviewer, architect.
REMOVED_AGENTS = ("ai-context ai-expert ai-implementer ai-indexer ai-planner ai-release ai-risk ai-security "
                  "ai-tester ai-reviewer-balanced ai-risk-strong ai-planner-strong ai-expert-strong").split()
CALL_RE = re.compile(r"(?:state\.py|\$STATE)(?:\s+--root\s+\S+)?\s+(%s)(?![\w-])"
                     % "|".join(re.escape(c) for c in sorted(REMOVED_COMMANDS, key=len, reverse=True)))
AGENT_RE = re.compile(r"(?<![\w-])(%s)(?![\w-])" % "|".join(re.escape(a) for a in REMOVED_AGENTS))


def read(name):
    with open(os.path.join(SKILLS, name, "SKILL.md"), encoding="utf-8") as fh:
        return fh.read()


def split(text):
    """(frontmatter fields, body lines) of a SKILL.md."""
    lines = text.split("\n")
    if lines[0] != "---" or "---" not in lines[1:]:
        return {}, lines
    end = lines.index("---", 1)
    fields = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            val = value.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            fields[key.strip()] = val
    return fields, lines[end + 1:]


class TestInventory(unittest.TestCase):
    def test_eight_skills(self):
        found = sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(SKILLS, "*", "SKILL.md")))
        self.assertEqual(found, sorted(NEW + tuple(ALIASES)))

    def test_no_bare_status(self):
        self.assertFalse(os.path.exists(os.path.join(SKILLS, "status")), "skills/status moved to skills/rr-status")

    def test_status_script_moved(self):
        self.assertTrue(os.path.isfile(os.path.join(SKILLS, "rr-status", "status.py")))

    def test_names_match_directories(self):
        for name in NEW + tuple(ALIASES):
            with self.subTest(skill=name):
                self.assertEqual(split(read(name))[0].get("name"), name)


class TestAliases(unittest.TestCase):
    def test_no_alias_skill(self):
        for name in ("ai-init", "ai-audit", "project-init", "project-update", "sdlc-intent", "sdlc-spec",
                     "sdlc-plan", "ai-task", "ai-status", "usage-report"):
            with self.subTest(alias=name):
                self.assertFalse(os.path.exists(os.path.join(SKILLS, name, "SKILL.md")), "R19: alias removed")
        for name in ("ai-status", "sdlc-intent", "sdlc-plan", "sdlc-spec"):
            self.assertFalse(os.path.exists(os.path.join(SKILLS, name)), "R19: the directory is gone too")


class TestNewSkills(unittest.TestCase):
    def test_size(self):
        for name in NEW:
            with self.subTest(skill=name):
                text = read(name)
                self.assertLessEqual(len(text.rstrip("\n").split("\n")), 300, "at most 300 lines")
                description = split(text)[0].get("description", "")
                self.assertTrue(description, "has a description")
                self.assertLessEqual(len(description.encode()), 1024, "description ≤ 1024 B")

    def test_no_removed_subcommand(self):
        for name in NEW:
            with self.subTest(skill=name):
                hits = ["%d: %s" % (n, line.strip()) for n, line in enumerate(read(name).split("\n"), 1)
                        if CALL_RE.search(line)]
                self.assertEqual(hits, [], "calls a removed state.py subcommand")

    def test_no_removed_agent(self):
        for name in NEW:
            with self.subTest(skill=name):
                hits = ["%d: %s" % (n, line.strip()) for n, line in enumerate(read(name).split("\n"), 1)
                        if AGENT_RE.search(line)]
                self.assertEqual(hits, [], "names an agent 2.4 removes")

    def test_ship_names_the_dialog_commands(self):
        """R36 7c: rr-ship lists the decision commands state.py now has; each
        one it names must be a subcommand state.py accepts."""
        text = read("rr-ship").replace("\n  ", " ")
        state_py = os.path.join(SKILLS, "ai-task", "state.py")
        for phrase in ("$STATE decision show --json", "$STATE decision settle --id", "$STATE decision open --kind commit",
                       "$STATE decision fallback --id", "$STATE consent"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        usage = {name: subprocess.run([sys.executable, "-I", state_py, name, "--help"], capture_output=True,
                                      text=True, check=False) for name in ("decision", "consent")}
        self.assertTrue(all(done.returncode == 0 for done in usage.values()))
        self.assertIn("{show,open,settle,fallback}", usage["decision"].stdout)
        self.assertIn("{audit}", usage["consent"].stdout)

    def test_rr_setup_storage_round(self):
        """WP8 (docs/sdlc/specs/storage-modes.md, Design 6): step 0d of /rr-setup opens round S before 0b, runs a picked
        storage command first and verbatim, opens round S2 only after `storage=share`, prints the commands without a
        dialog, never asks for or reads the connection string; every flag and marker it names is one setup.py has."""
        flat = " ".join(read("rr-setup").split())
        start = flat.find("**0d — storage**")
        self.assertTrue(0 <= start < flat.find("1. **Scaffold.**", start), "/rr-setup has no step 0d")
        text = flat[start:flat.find("1. **Scaffold.**", start)]
        for phrase in ("$SETUP options --open --storage", "$SETUP options --open --share", "SETUP_PICK storage=share",
                       "verbatim and alone", "storage migrate --to <mode> --apply", "OPTIONS_FALLBACK",
                       "storage is switched from the human's own terminal", "RISKRAILS_DB_URL", ".ai/local/storage.json",
                       "never ask for the connection string", "memory option is `unavailable`"):
            self.assertIn(phrase, text)
        with open(os.path.join(SKILLS, "rr-setup", "setup.py"), encoding="utf-8") as fh:
            source = fh.read()
        for marker in ('"--storage"', '"--share"', "storage is switched from the human's own terminal"):
            self.assertIn(marker, source, "setup.py no longer has %s" % marker)

    def test_rr_setup_notes_round(self):
        """Step 0f of /rr-setup (agent-notes R11): round N, the pick applied with `notes --auto-memory`, the way back; the
        flags and markers it names are ones setup.py has."""
        flat = " ".join(read("rr-setup").split())
        start = flat.find("**0f — notes**")
        text = flat[start:flat.find("1. **Scaffold.**", start)]
        self.assertTrue(start >= 0 and text, "/rr-setup has no step 0f")
        for phrase in ("$SETUP options --open --notes", "`note import --check`", "OPTIONS_NOTE",
                       "`SETUP_PICK notes=off` → `$SETUP notes --auto-memory off`", "`keep` or empty → nothing",
                       "Way back: `$SETUP notes --auto-memory on`", "Claude Code only"):
            self.assertIn(phrase, text)
        with open(os.path.join(SKILLS, "rr-setup", "setup.py"), encoding="utf-8") as fh:
            source = fh.read()
        for marker in ('"--notes"', '"--auto-memory"', "OPTIONS_NOTE auto-memory stays on"):
            self.assertIn(marker, source, "setup.py no longer has %s" % marker)

    def test_rr_setup_options_flow(self):
        """R19 (docs/sdlc/specs/interactive-setup-options.md): step 0 of /rr-setup asks the options still open in
        one dialog before any work — 0a opens .ai/ with no instruction file, 0b opens the dialog, 0c runs a picked
        memory command first and verbatim, settles the rest and reads the SETUP_PICK lines — and each pick is
        applied where its step needs it; `--options` asks all of them again. Every command and marker the text
        names is one the code has."""
        text = read("rr-setup")
        fields = split(text)[0]
        flat = " ".join(text.split())        # a wrapped line is one phrase

        def part(head, tail):
            start = flat.find(head)
            end = flat.find(tail, start)
            self.assertTrue(0 <= start < end, "/rr-setup has no part from %r to %r" % (head, tail))
            return flat[start:end]

        step0, step1 = part("0. **Options.**", "1. **Scaffold.**"), part("1. **Scaffold.**", "2. **Stack.**")
        pick0 = part("**0c**", "1. **Scaffold.**")
        before_settle = part("**0c**", "$STATE decision settle --id")
        with self.subTest("the hint and the description name --options"):
            self.assertEqual(fields["argument-hint"],
                             "[--survey light|full] | --options | --update [--apply] | "
                             "--consolidate [--apply|--resume] | --audit [context]")
            self.assertIn("--options", fields["description"])
            self.assertIn("`--options`, `--update`, `--consolidate` and `--audit` go to their sections", flat)
        with self.subTest("0a: scaffold-ai.sh --runtime none, which project-scaffold.sh refuses"):
            self.assertIn('scaffold-ai.sh" "$PWD" --runtime none', step0)
            self.assertRegex(step0, r"project-scaffold\.sh` refuses it")
        with self.subTest("0b: the opener, --all under --options, --skip survey under --survey"):
            for phrase in ("$SETUP options --open", "--options adds --all", "a given --survey adds --skip survey"):
                self.assertIn(phrase, step0)
        with self.subTest("0b: the three first lines, each handled"):
            for phrase in ("OPTIONS_DIALOG", "`DIALOG_PENDING` line", "exactly as printed", "AskUserQuestion",
                           "request_user_input", "OPTIONS_FALLBACK", "never run it", "OPTIONS_NONE"):
                self.assertIn(phrase, step0)
        with self.subTest("0b: exit 6 settles what is open and runs 0b once more; any other refusal is prose"):
            for phrase in ("Exit 6", "`DECISION_LIMIT` or `DECISION_DUPLICATE`", "$STATE decision show",
                           '$STATE decision fallback --id <Dn> --why "<why>"', "once more",
                           "ask the questions of steps 1, 3 and 5 in prose", "memory enable --period quarter"):
                self.assertIn(phrase, step0)
        with self.subTest("0c: the memory command first, verbatim and alone; then every other decision is settled"):
            for phrase in ("memory command", "first", "verbatim", "alone", "memory: via dialog"):
                self.assertIn(phrase, before_settle)
            for phrase in ("`SETUP_PICK <key>=<value>`", "`SETUP_PICK <key>=`"):
                self.assertIn(phrase, pick0)
        with self.subTest("0c: each pick is applied where its step needs it, in the order of the steps"):
            marks = ("`runtime=<v>` → step 1's two scaffolds with `--runtime <v>`",
                     '`verify=<cmd>` → `$SETUP verify --set "<cmd>"` after step 2',
                     "`survey=light` or `full` → step 3's depth", "`keep` → no new survey",
                     "`memory=off` or `keep` → nothing")
            at = [pick0.index(mark) for mark in marks]          # raises when one is missing
            self.assertEqual(at, sorted(at))
            for phrase in ("An empty value", '"Not now"', "`other`", "step 5 asks in chat"):
                self.assertIn(phrase, pick0)
        with self.subTest("steps 1, 2, 3 and 5 take the picks; the set-up-before check reads 0a's output"):
            self.assertEqual(step1.count("--runtime <pick>"), 2)
            self.assertIn("If 0a did **not** create `.ai/project/context.md`, the project was set up before", step1)
            self.assertNotIn("context.md` was **not** created", flat)
            for phrase in ("overview.md", "rules.md", "known-risks.md", "--consolidate", "$SETUP consolidate", "--resume"):
                self.assertIn(phrase, flat)
            self.assertIn("write the `verify=<cmd>` pick", part("2. **Stack.**", "3. **Survey.**"))
            self.assertIn("`survey` pick", part("3. **Survey.**", "4. **Write"))
            policies = part("5. **Policies.**", "6. **Weight table.**")
            self.assertIn("only if 0a created them", policies)
            self.assertIn("`verify=<cmd>` pick", policies)
        with self.subTest("--options reopens every option on a set-up project, applies the picks and stops"):
            options = part("## --options", "## --update")
            for phrase in ("$SETUP options --open --all", "settle and apply as in step 0", "Say what changed and stop",
                           "no other step reruns", "plain **Setup**"):
                self.assertIn(phrase, options)
        with self.subTest("setup.py takes the flags and prints the markers the text names"):
            usage = subprocess.run([sys.executable, "-I", os.path.join(SKILLS, "rr-setup", "setup.py"), "options",
                                    "--help"], capture_output=True, text=True, check=False)
            self.assertEqual(usage.returncode, 0, usage.stderr)
            for flag in ("--all", "--skip", "--open"):
                self.assertIn(flag, usage.stdout)
            for path, markers in ((("rr-setup", "setup.py"), ("OPTIONS_DIALOG", "OPTIONS_FALLBACK", "OPTIONS_NONE",
                                                              "memory is the human's, in their own terminal")),
                                  (("ai-task", "rr_state", "dialog_cmd.py"), ("SETUP_PICK", "DECISION_LIMIT",
                                                                              "DECISION_DUPLICATE")),
                                  (("ai-task", "rr_state", "memory_cmd.py"), ("memory: via dialog",))):
                with open(os.path.join(SKILLS, *path), encoding="utf-8") as fh:
                    source = fh.read()
                for marker in markers:
                    self.assertIn(marker, source, "%s no longer prints %r" % ("/".join(path), marker))
        with self.subTest("0a: --runtime none makes .ai/ and no instruction file; a second run lists nothing"):
            scaffold = ["bash", os.path.join(SKILLS, "ai-init", "scaffold-ai.sh")]
            with tempfile.TemporaryDirectory() as tmp:
                first = subprocess.run(scaffold + [tmp, "--runtime", "none"], capture_output=True, text=True, check=False)
                again = subprocess.run(scaffold + [tmp, "--runtime", "none"], capture_output=True, text=True, check=False)
                self.assertEqual((first.returncode, again.returncode), (0, 0), first.stderr + again.stderr)
                self.assertTrue(os.path.isfile(os.path.join(tmp, ".ai", "policies", "dialog.json")))
                self.assertEqual([n for n in ("CLAUDE.md", "AGENTS.md", ".claude", ".codex")
                                  if os.path.exists(os.path.join(tmp, n))], [])
            self.assertIn(".ai/project/context.md", first.stdout)
            self.assertNotIn("context.md", again.stdout)
            with tempfile.TemporaryDirectory() as tmp:
                refused = subprocess.run(["bash", os.path.join(ROOT, "hooks", "project-scaffold.sh"), tmp, "--runtime",
                                          "none"], capture_output=True, text=True, check=False)
                self.assertNotEqual(refused.returncode, 0, "project-scaffold.sh takes `none` now: 0a says it refuses it")

    def test_build_all_names_live_commands(self):
        """The batch loop's skill names the state.py commands it runs, and each
        one is a subcommand state.py accepts (docs/sdlc/specs/batch-build.md R12)."""
        text = read("rr-build-all").replace("\n  ", " ").replace(" \\\n", " ")
        for phrase in ("$STATE batch off --by", "--batch --by", "$STATE step-done",
                       "$STATE verify --scope all --after-fix",
                       "$STATE review --closes", "batch.review_rounds_max",
                       "batch.max_suite_runs", "batch.parallel", "batch.tier", "batch.default"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertNotIn("Sonnet", text, "tiers, never models (Codex runs the same text)")
        with open(os.path.join(ROOT, "ai", "workers.md"), encoding="utf-8") as fh:
            workers = fh.read().replace("\n  ", " ")
        for phrase in ("$STATE steps --ready", "$STATE start --amend --files", "agents/implementer.md"):
            with self.subTest(phrase=phrase, file="workers.md"):      # §3 points here; the wave rules live there
                self.assertIn(phrase, workers)
        state_py = os.path.join(SKILLS, "ai-task", "state.py")
        usage = {name: subprocess.run([sys.executable, "-I", state_py, name, "--help"], capture_output=True,
                                      text=True, check=False) for name in ("steps", "batch", "start")}
        self.assertTrue(all(done.returncode == 0 for done in usage.values()))
        self.assertIn("--ready", usage["steps"].stdout)
        self.assertIn("{on,off}", usage["batch"].stdout)
        self.assertIn("--no-batch", usage["start"].stdout)

    def test_medium_and_low_findings_go_to_the_register(self):
        """R8 (2a): pass_with_findings fixes the in-scope HIGHs; each MEDIUM and LOW is one
        `memory risk add`; only a BLOCKER, a HIGH or a regression buys an --after-fix run."""
        for name, marker in (("rr-review", "- **pass_with_findings:**"), ("rr-build-all", "- **pass_with_findings**")):
            text = read(name)
            start = text.index(marker)
            bullet = re.split(r"\n- \*\*|\n\n", text[start + 2:], maxsplit=1)[0]
            with self.subTest(skill=name):
                self.assertIn("memory risk add", bullet)
                self.assertIn("MEDIUM", bullet)
                self.assertIn("regression", bullet)
                self.assertNotIn("the MEDIUMs worth it", text)

    def test_light_route_weight_first(self):
        body = read("rr-build").split("**No task in flight:**", 1)[1].split("**`$STATE status", 1)[0]
        self.assertLess(body.index("$STATE weight"), body.index("/rr-plan"))
        self.assertIn("start → verify --scope all → close", body)
        self.assertIn("no plan document", body)
        self.assertIn("no workers, research or architect questions", body)

    def test_review_tiers_explicit(self):
        text = read("rr-review")
        for tier in ("BALANCED", "STRONG"):
            self.assertIn("model: $($STATE profile --tier %s)" % tier, text)
        self.assertIn("review waived", read("rr-build"))
        route = re.search(r"Codex BALANCED: `agent_type: (\w+)`, `fork_turns: none`, "
                          r"`model: \$\(\$STATE profile --tier BALANCED\)`", text)
        self.assertIsNotNone(route)
        for path in glob.glob(os.path.join(ROOT, "profiles", "codex-*.json")):
            with open(path, encoding="utf-8") as fh:
                profile = json.load(fh)
            if "roles" in profile:
                pinned = profile["roles"].get(route.group(1), {}).get("tier", "BALANCED")
                self.assertEqual(pinned, "BALANCED", path)

    def test_the_reviewer_is_bounded(self):
        """R11 (3): the reviewer runs only the named tests and stops at about 40 tool calls in
        light and guarded, about 80 in full; what it did not reach is listed, not hidden."""
        with open(os.path.join(ROOT, "agents", "ai-reviewer.md.tmpl"), encoding="utf-8") as fh:
            tmpl = fh.read()
        for needle in ("step_test_command", "40 tool calls", "80", "not reached (budget)"):
            with self.subTest(needle=needle):
                self.assertIn(needle, tmpl)
        self.assertNotIn("Verify by execution where execution is possible", tmpl)
        text = read("rr-review")
        brief = text[text.index("## 2. Brief"):text.index("## 3.")]
        self.assertIn("40 tool calls", brief)
        self.assertIn("80", brief)

    def test_the_chains_are_named(self):
        """R15 (5): the calls that always follow each other are one `&&` line; `review && close`
        only after `pass` (concern 13: `review` exits 0 for every verdict)."""
        def section(text, head, nxt):
            return text[text.index(head):text.index(nxt, text.index(head))]

        build = section(read("rr-build"), "## 4.", "## 5.")
        self.assertIn("step-done <id> && $STATE verify --scope all", build)
        self.assertRegex(build, r"(?i)last step")
        review = read("rr-review")
        review = review[review.index("## 4."):]
        self.assertRegex(review, r"--verdict pass\b[^\n]*&& \$STATE close")
        self.assertRegex(review, r"`pass` only")
        chain = 'verify --scope step --files "<doc_tests>" && $STATE verify --scope e2e && $STATE close'
        self.assertIn(chain, section(read("rr-ship"), "## 1.", "## 2."))
        self.assertIn("only documents changed since run", section(read("rr-ship"), "## 1.", "## 2."))
        # M3: `close` prints that text under `review required`, never `verify required`.
        rows = [r for r in section(read("rr-ship"), "## 1.", "## 2.").splitlines()
                if "only documents changed since run" in r and r.startswith("|")]
        self.assertEqual(len(rows), 1, rows)
        self.assertIn("review required", rows[0])
        self.assertNotIn("verify required", rows[0])
        build_all = read("rr-build-all")
        self.assertIn("step-done <id> && $STATE verify --scope all", section(build_all, "## 4.", "## 5."))
        self.assertIn(chain, section(build_all, "## 6.", "## Switching"))

    def test_a_review_pass_goes_through_the_simplify_question(self):
        # H3: `pass` hands over to /rr-ship from §0 on, never straight to close.
        review = read("rr-review")
        pass_item = review[review.index("- **pass:**"):review.index("- **pass_with_findings:**")]
        self.assertIn("/rr-ship", pass_item)
        self.assertIn("§0", pass_item)
        self.assertNotIn("directly", pass_item)
        # the one-call chain only when the ask prints skip or done; `off` is never printed, `run` may not have run
        self.assertIn("`simplify=skip` or `simplify=done`", pass_item)
        self.assertNotIn("prints `off`", pass_item)

    def test_the_batch_loop_points_at_workers_md(self):
        # §3 and §4 are pointers: the wave and fixer rules live in ai/workers.md, once.
        text = read("rr-build-all")
        waves = text[text.index("## 3."):text.index("## 4.")]
        fixers = text[text.index("## 4."):text.index("## 5.")]
        for part, head in ((waves, "Waves"), (fixers, "Fixers")):
            self.assertIn("workers.md", part)
            self.assertIn("**%s**" % head, part)
        self.assertNotIn("cap.n", waves, "the cap rule is workers.md's")
        with open(os.path.join(ROOT, "ai", "workers.md"), encoding="utf-8") as fh:
            headings = fh.read().split("\n")
        for head in ("## Waves", "## Fixers"):
            self.assertIn(head, headings)

    def test_the_picks_and_the_plan_texts_match_the_code(self):
        flat = lambda name: " ".join(read(name).split())
        # --from-topic carries what START_KINDS says, and not simplify
        build_all = flat("rr-build-all")
        self.assertIn("(workers, research, architect)", build_all)
        self.assertIn("not simplify", build_all)
        self.assertIn("/rr-ship` §0", build_all)
        # the research ask comes before plan mode; the project-default command carries --root
        plan = flat("rr-plan")
        self.assertLess(plan.index("--kind research --stage plan"), plan.index("`EnterPlanMode`"))
        self.assertRegex(plan, r"workers --set architect=on --root <project>")
        self.assertIn("`--via self` is refused for the workers, research and architect picks", flat("rr-spec"))
        ship = flat("rr-ship")
        self.assertIn("`simplify: off`", ship)
        self.assertIn("has not started", ship)
        self.assertIn("was already started", ship)

    def test_spec_and_plan_ask_the_architect_model(self):
        # The architect pick is asked before `architect` starts, in both skills; the plan records it.
        for name, stage in (("rr-spec", "spec"), ("rr-plan", "plan")):
            text = read(name)
            self.assertIn("choice ask --kind architect --stage %s" % stage, text, name)
            self.assertIn("ARCHITECT_MODEL", text, name)
        self.assertIn("--choice architect=", read("rr-plan"))

    def test_the_checks_bite(self):
        # The two patterns must catch the forms the old text used, or a clean
        # pass above proves nothing.
        for line in ("$STATE quick --goal x", "python3 state.py --root /p test-run --scope all",
                     "`state.py set review_status passed`", "$STATE questions --sync", "$STATE step s1"):
            self.assertRegex(line, CALL_RE)
        for line in ("$STATE step-done s1", "state.py review --verdict pass", "state.py verify --scope all",
                     "state.py start --amend", "$STATE handoff --print", "$STATE decision show --json",
                     "$STATE consent audit"):
            self.assertNotRegex(line, CALL_RE)
        self.assertRegex("`ai-reviewer-balanced` on Codex", AGENT_RE)
        self.assertNotRegex("one `ai-reviewer` on STRONG", AGENT_RE)


if __name__ == "__main__":
    unittest.main()
