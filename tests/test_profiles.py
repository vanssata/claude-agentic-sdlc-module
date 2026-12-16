#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
profiles/*.json and scripts/resolve-profile.py: every plan carries the plugin's
own tables under `riskrails`, ultra (once max20) is max plus budgets and nothing else,
and the budgets carry no fan-out and no direct-mode cap since redesign 2.4 —
what is left is the EXPERT rule and the token table.

The sections share the resolved profiles of the first one, in the shell suite's
order: test_NN_ names keep it. A shell message such as "$name resolves with
every key" is filled in with the case's values by lbl().
"""
import glob
import json
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from install_harness import PLUGIN, ScratchCase, read_json, write  # noqa: E402  pylint: disable=wrong-import-position

TWIN_OF = "test-profiles.sh"

RESOLVE = os.path.join(PLUGIN, "scripts", "resolve-profile.py")
PROFILES = os.path.join(PLUGIN, "profiles")
TIERS = ("FAST", "BALANCED", "STRONG", "EXPERT")
CODEX = ("codex-plus", "codex-go", "codex-free", "codex-pro-100", "codex-pro-200", "codex-pro-500", "codex-business")


def lbl(template, **values):
    """A shell message with its $variables filled in."""
    for key in sorted(values, key=len, reverse=True):
        template = template.replace("$" + key, str(values[key]))
    return template


def truthy(value):
    """jq truthiness: only null and false are false."""
    return value is not None and value is not False


def resolve(*args):
    proc = subprocess.run(["python3", RESOLVE, *args], capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def jq_str(value):
    """jq -r of a value inside a string interpolation."""
    return value if isinstance(value, str) else json.dumps(value)


class Profiles(ScratchCase):
    def test_s6_claude_choices_resolve_once(self):
        for name in ("max", "ultra"):
            for enabled in (True, False):
                rc, out, _ = resolve(name, "--fable", "yes" if enabled else "no", "--print", "full")
                self.assertEqual(rc, 0)
                data = json.loads(out)
                self.assertEqual(data["model"], "fable[1m]" if enabled else "claude-opus-5-5[1m]")
                self.assertEqual(data["fallbackModel"], ["opus"] if enabled else ["sonnet"])
                expert = data["riskrails"]["tiers"]["EXPERT"]
                self.assertEqual((expert["model"], expert["effort"]), ("fable", "xhigh") if enabled else ("opus", "high"))
                self.assertEqual("architect_model_with_fable" in expert, enabled)
        rc, out, _ = resolve("balanced-max", "--fable", "no", "--print", "full")
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["model"], "claude-opus-5-5")
        self.assertNotIn("claude-fable-5-1", data["modelSettings"])

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agentic = {}

    @classmethod
    def resolved(cls, name, *extra, key=None):
        """`resolve-profile.py <name> <extra> --print agentic` parsed, cached under key (the shell's $TMP/<key>.json)."""
        key = key or name
        if key not in cls.agentic:
            rc, out, _err = resolve(name, *extra, "--print", "agentic")
            cls.agentic[key] = json.loads(out) if rc == 0 else None
        return cls.agentic[key]

    def check(self, label, cond, detail=""):
        with self.subTest(label):
            self.assertTrue(cond, detail or label)

    def names(self):
        return [os.path.basename(f)[:-len(".json")] for f in sorted(glob.glob(os.path.join(PROFILES, "*.json")))
                if os.path.basename(f) != "codex-models.json"]      # the confirmed ids, not a profile

    def test_00_a_codex_profile_names_only_confirmed_models(self):
        """PLW-R14: every model id of a Codex profile is on profiles/codex-models.json."""
        listed = set(read_json(os.path.join(PROFILES, "codex-models.json"))["models"])
        for name in (n for n in self.names() if n.startswith("codex-")):
            doc = read_json(os.path.join(PROFILES, name + ".json"))
            used = {doc["session"]["model"], doc["agents"]["default_subagent_model"]}
            used |= {t["model"] for t in doc["tiers"].values()} | set(doc["labels"])
            self.check("%s: confirmed models" % name, used <= listed, "%s names %s" % (name, sorted(used - listed)))

    def test_01_R1_every_profile_has_riskrails_with_tiers_budgets_preferred_runtime(self):
        for name in self.names():
            rc, out, err = resolve(name, "--print", "agentic")
            if rc != 0:
                self.check(lbl("$name does not resolve", name=name), False, lbl("$name does not resolve", name=name) + "\n" + err[:200])
                continue
            doc = json.loads(out)
            self.agentic[name] = doc
            missing = ",".join(k for k in ("tiers", "budgets", "preferred_runtime", "plan", "label", "runtime") if k not in doc)
            self.check(lbl("$name resolves with every key", name=name), missing == "", lbl("$name misses: $missing", name=name, missing=missing))
            tiers = doc["tiers"]
            n = sum(1 for k in TIERS if isinstance(tiers.get(k), dict) and truthy(tiers[k].get("model")) and truthy(tiers[k].get("effort")))
            self.check(lbl("$name has the four tiers with model and effort", name=name), n == 4,
                       lbl("$name: $n of 4 tiers complete", name=name, n=n))

        ultra = read_json(os.path.join(PROFILES, "ultra.json"))
        keys = ",".join(sorted(ultra))
        self.check("ultra.json holds only riskrails", keys == "riskrails", "ultra.json top-level keys: " + keys)
        self.check("ultra inherits max", ultra["riskrails"].get("inherits") == "max", "ultra should inherit max")
        self.check("max20.json is gone (the plan is an alias of ultra)", not os.path.exists(os.path.join(PROFILES, "max20.json")))

        settings_ultra = json.loads(resolve("ultra", "--print", "settings")[1])
        settings = json.loads(resolve("max", "--print", "settings")[1])
        raw = read_json(os.path.join(PROFILES, "max.json"))
        raw.pop("riskrails", None)
        self.check("resolved(ultra) minus riskrails equals max.json minus it", settings_ultra == settings and settings == raw,
                   "ultra settings differ from max")
        doc_ultra, doc = self.resolved("ultra"), self.resolved("max")
        self.check("ultra: own plan and label, max's tiers",
                   doc_ultra["plan"] == "ultra" and doc_ultra["label"] == "Ultra" and doc_ultra["tiers"] == doc["tiers"],
                   "ultra plan/label/tiers wrong")
        for alias in ("max20", "max-20x", "max_20x"):
            via = json.loads(resolve(alias, "--print", "agentic")[1])
            self.check("%s as a profile name resolves to ultra" % alias, via["plan"] == "ultra" and via["label"] == "Ultra", json.dumps(via["plan"]))
            via = json.loads(resolve("max", "--plan", alias, "--print", "agentic")[1])
            self.check("--plan %s records ultra" % alias, via["plan"] == "ultra", json.dumps(via["plan"]))

    def test_01b_workers_level_and_codex_plan_tables(self):
        want = {"pro": "low", "max": "medium", "ultra": "xhigh", "balanced-max": "medium",
                "codex-go": "low", "codex-plus": "low", "codex-pro-100": "medium", "codex-business": "medium",
                "codex-pro-200": "xhigh", "codex-pro-500": "xhigh", "codex-free": "off"}
        for name, level in want.items():
            self.check("%s: riskrails.workers.level is %s" % (name, level),
                       (self.resolved(name).get("workers") or {}).get("level") == level, json.dumps(self.resolved(name).get("workers")))
        self.check("no codex-pro.json: Codex pro was split, not aliased", not os.path.exists(os.path.join(PROFILES, "codex-pro.json")))
        base = read_json(os.path.join(PROFILES, "codex-pro-200.json"))
        for name in ("codex-pro-100", "codex-pro-500"):
            other = read_json(os.path.join(PROFILES, name + ".json"))
            for key in ("session", "agents", "tiers", "roles", "labels"):
                self.check("%s keeps pro-200's %s" % (name, key), other[key] == base[key], key)
            self.check("%s keeps pro-200's token budgets" % name, other["riskrails"]["budgets"] == base["riskrails"]["budgets"])
        for name in ("codex-pro-100", "codex-pro-200", "codex-pro-500"):
            profile = read_json(os.path.join(PROFILES, name + ".json"))
            self.check(name + " selects Astra for session and expert", profile["session"]["model"] == "gpt-6.3-astra" and profile["tiers"]["EXPERT"] == {"model": "gpt-6.3-astra", "effort": "xhigh"})
            self.check(name + " selects Luna for fast readers", profile["tiers"]["FAST"] == {"model": "gpt-6-luna", "effort": "low"})
            self.check(name + " retains Terra and Sol", profile["tiers"]["BALANCED"] == {"model": "gpt-6.1-terra", "effort": "medium"} and profile["tiers"]["STRONG"] == {"model": "gpt-6.2-sol", "effort": "high"})
        for name, plan, label in (("codex-pro-100", "pro-100", "Pro 100"), ("codex-pro-200", "pro-200", "Pro 200"),
                                  ("codex-pro-500", "pro-500", "Pro 500"), ("codex-go", "go", "Go"),
                                  ("codex-free", "free", "Free"), ("codex-business", "business", "Business")):
            doc = self.resolved(name)
            self.check("%s: plan %s, label %s" % (name, plan, label), doc["plan"] == plan and doc["label"] == label, json.dumps([doc["plan"], doc["label"]]))
        self.check("codex free runs one thread", read_json(os.path.join(PROFILES, "codex-free.json"))["agents"]["max_concurrent_threads_per_session"] == 1)

    def test_02_resolver_overrides(self):
        doc = self.resolved("pro", "--plan", "team-pro", "--label", "Team Pro", key="team-pro")
        out = "%s|%s" % (jq_str(doc["plan"]), jq_str(doc["label"]))
        self.check("--plan/--label override", out == "team-pro|Team Pro", "--plan/--label: " + out)
        doc = json.loads(resolve("max", "--fable", "no", "--print", "agentic")[1])
        out = "%s|%s" % (jq_str(doc["fable"]), jq_str("architect_model_with_fable" in doc["tiers"]["EXPERT"]))
        self.check("--fable no drops the Fable architect", out == "false|false", "--fable no: " + out)
        doc = json.loads(resolve("max", "--fable", "yes", "--print", "agentic")[1])
        out = "%s|%s" % (jq_str(doc["fable"]), jq_str(doc["tiers"]["EXPERT"]["architect_model_with_fable"]))
        self.check("--fable yes keeps it", out == "true|fable[1m]", "--fable yes: " + out)
        self.check("pro has no Fable key", "architect_model_with_fable" not in self.resolved("pro")["tiers"]["EXPERT"],
                   "pro should not name Fable")
        rc = resolve("no-such-plan")[0]
        self.check("unknown profile exits 2", rc == 2, "unknown profile exit %s" % rc)
        write(self.path("loop-a.json"), '{"riskrails":{"inherits":"loop-b"}}')
        write(self.path("loop-b.json"), '{"riskrails":{"inherits":"loop-a"}}')
        for loop in ("loop-a", "loop-b"):
            write(self.path("src", "profiles", loop + ".json"), read_text(self.path(loop + ".json")))
        rc = resolve("loop-a", "--src", self.path("src"))[0]
        self.check("an inheritance cycle exits 2", rc == 2, "cycle exit %s" % rc)

    def test_03_R2_R29_budgets_carry_no_fan_out_and_no_direct_mode(self):
        self.resolved("pro", "--plan", "team-pro", key="team-pro")
        for name in ("pro", "team-pro", "max", "ultra", "balanced-max", "codex-plus", "codex-go", "codex-free", "codex-pro-100", "codex-pro-200", "codex-pro-500", "codex-business", "codex-balanced-max"):
            doc = self.resolved(name, *(("--plan", "team-pro") if name == "team-pro" else ()))
            budgets = doc["budgets"] if doc else {}
            self.check(lbl("$name: budgets.fan_out and budgets.direct_mode are gone", name=name),
                       doc is not None and "fan_out" not in budgets and "direct_mode" not in budgets,
                       lbl("$name still carries fan_out or direct_mode", name=name) + "\n" + json.dumps(budgets))
            expert = budgets.get("expert") if doc else None
            ok = (isinstance(expert, dict) and isinstance(expert.get("without_asking"), bool)
                  and isinstance(expert.get("max_per_task"), (int, float)) and not isinstance(expert.get("max_per_task"), bool)
                  and expert["max_per_task"] >= 1)
            self.check(lbl("$name: the EXPERT rule stays", name=name), ok, lbl("$name: budgets.expert", name=name))
        offenders = [f for f in sorted(glob.glob(os.path.join(PROFILES, "*.json")))
                     if '"fan_out"' in read_text(f) or '"direct_mode"' in read_text(f)]
        self.check("no profile source names fan_out or direct_mode", not offenders,
                   "a profile source still names fan_out or direct_mode: %s" % offenders)
        for name in CODEX:
            doc = self.resolved(name)
            self.check(lbl("$name: codex runtime, no workflow preference", name=name),
                       doc["preferred_runtime"].get("by_workflow") == {} and doc.get("runtime") == "codex",
                       lbl("$name: runtime/by_workflow", name=name))
            profile = read_json(os.path.join(PROFILES, name + ".json"))
            got = {k: {"model": v.get("model"), "effort": v.get("effort")} for k, v in doc["tiers"].items()}
            want = {k: {"model": v.get("model"), "effort": v.get("effort")} for k, v in profile["tiers"].items()}
            self.check(lbl("$name: tiers read from the Codex profile", name=name), got == want,
                       lbl("$name: tiers differ from the top-level tiers", name=name))
        for name in ("pro", "max", "ultra"):
            doc = self.resolved(name)
            self.check(lbl("$name: refactoring prefers codex", name=name),
                       doc["preferred_runtime"].get("by_workflow") == {"refactoring": "codex"} and doc.get("runtime") == "claude",
                       lbl("$name: runtime/by_workflow", name=name))

    def test_04_R16_each_agent_template_tier_is_its_tier_everywhere(self):
        for t in sorted(glob.glob(os.path.join(PLUGIN, "agents", "*.md.tmpl"))):
            n = os.path.basename(t)[:-len(".md.tmpl")]
            text = read_text(t)
            tier = "\n".join(re.findall(r"^model: \{\{([A-Z]*)_MODEL\}\}$", text, re.M))
            # architect carries a whole model line rendered per plan
            # (ARCHITECT_MODEL_LINE), not a tier placeholder.
            if not tier:
                continue
            self.check(lbl("$n names no model in its source", n=n), not re.search(r"^model: [a-z]", text, re.M),
                       lbl("$n names a model in its source", n=n))
            for p in CODEX:
                roles = read_json(os.path.join(PROFILES, p + ".json")).get("roles") or {}
                role = (roles.get(n) or {}).get("tier")
                role = "none" if role is None or role is False else role
                self.check(lbl("$n: $tier in the template and in $p", n=n, tier=tier, p=p), role == tier,
                           lbl("$n: template $tier, $p role $role", n=n, tier=tier, p=p, role=role))
            for p in ("pro", "max"):
                agents = ((self.resolved(p)["tiers"].get(tier) or {}).get("agents"))
                self.check(lbl("$n listed under $tier in $p", n=n, tier=tier, p=p), isinstance(agents, list) and n in agents,
                           lbl("$n not listed under $tier in $p's riskrails.tiers", n=n, tier=tier, p=p))
            effs = re.findall(r"^effort: (.*)$", text, re.M)
            eff = "\n".join(effs)
            self.check(lbl("$n: effort is its tier's placeholder or a literal", n=n),
                       eff in ("{{%s_EFFORT}}" % tier, "low", "medium", "high"),
                       lbl("$n: effort '$eff' is neither its tier's placeholder nor a literal", n=n, eff=eff))

    def test_05_R36_20_no_profile_sets_a_dialog_timeout(self):
        for name in self.names():
            rc, out, _ = resolve(name, "--print", "full")
            self.check(lbl("$name resolves and sets no askUserQuestionTimeout", name=name),
                       rc == 0 and "askUserQuestionTimeout" not in out, out)

    def test_06_context_default_leaves_compaction_to_the_runtime_economy_restores_the_window(self):
        for name, window in (("max", 800000), ("pro", 300000), ("ultra", 800000), ("balanced-max", 800000)):
            raw = read_json(os.path.join(PROFILES, name + ".json"))
            self.check(lbl("$name.json sets no top-level autoCompactWindow", name=name), "autoCompactWindow" not in raw)
            settings = json.loads(resolve(name, "--print", "settings")[1])
            self.check(lbl("$name default: no autoCompactWindow in settings", name=name), "autoCompactWindow" not in settings,
                       json.dumps(settings.get("autoCompactWindow")))
            doc = json.loads(resolve(name, "--print", "agentic")[1])
            self.check(lbl("$name default: context mode default, window null", name=name),
                       doc["context"] == {"mode": "default", "window": None}, json.dumps(doc["context"]))
            settings = json.loads(resolve(name, "--context", "economy", "--print", "settings")[1])
            self.check(lbl("$name economy: autoCompactWindow $w", name=name, w=window),
                       settings.get("autoCompactWindow") == window, json.dumps(settings.get("autoCompactWindow")))
            doc = json.loads(resolve(name, "--context", "economy", "--print", "agentic")[1])
            self.check(lbl("$name economy: context window $w", name=name, w=window),
                       doc["context"] == {"mode": "economy", "window": window}, json.dumps(doc["context"]))
        doc = json.loads(resolve("codex-pro-200", "--context", "economy", "--print", "agentic")[1])
        self.check("a Codex profile without economy: window null", doc["context"] == {"mode": "economy", "window": None},
                   json.dumps(doc["context"]))
        rc = resolve("max", "--context", "huge")[0]
        self.check("an unknown --context is refused", rc == 2, "exit %s" % rc)


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


if __name__ == "__main__":
    unittest.main()
