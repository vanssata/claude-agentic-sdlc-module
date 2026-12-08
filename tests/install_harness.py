"""The install suites' shared harness: one place that names the installer.

Every install suite runs the installer through `install()`, so switching the
installer under test is one line here (INSTALLER). The environment is the
caller's with overrides; a value of None removes the variable, which is how a
suite keeps an inherited CLAUDE_DIR/CODEX_DIR from leaking into an auto run.
"""
import atexit
import json
import os
import shutil
import subprocess
import tempfile
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(TESTS)
# node by its absolute path, found on this process's PATH: a suite that cuts PATH to
# /usr/bin:/bin would otherwise miss a node installed elsewhere (CI's setup-node).
INSTALLER = [shutil.which("node") or "node", os.path.join(PLUGIN, "bin", "riskrails.js")]


def env_with(**overrides):
    env = dict(os.environ)
    for key in ("CLAUDE_DIR", "CODEX_DIR"):
        env.pop(key, None)
    for key, value in overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env


def install(*args, env=None, stdin=None, cwd=None, merge=True):
    """Run the installer; (exit code, stdout+stderr) or, with merge=False, (exit code, stdout, stderr).

    stdin is /dev/null unless given as text: the installer must never wait on a terminal in a test."""
    proc = subprocess.run([*INSTALLER, *args], input=stdin,
                          stdin=None if stdin is not None else subprocess.DEVNULL,
                          capture_output=True, text=True, env=env if env is not None else env_with(),
                          cwd=cwd, check=False)
    if merge:
        return proc.returncode, proc.stdout + proc.stderr
    return proc.returncode, proc.stdout, proc.stderr


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


_TEMPLATE_ROOT = []
_TEMPLATES = {}


class InstallTemplate:
    """One real install, built once per process, handed back byte-identical to every test that asks.

    build(home) runs once, with an empty directory it may install into (its return value is
    `result`). restore() puts the pristine tree back at that same path and returns it: the paths an
    install bakes into routing.md, the agents and settings.json then name the directory the test
    sees, so the tree is the one a real install there would write. copy_to(dest) copies it
    elsewhere: only for a test that never looks at those paths."""

    def __init__(self, build):
        if not _TEMPLATE_ROOT:
            _TEMPLATE_ROOT.append(tempfile.mkdtemp(prefix="install-template-"))
            atexit.register(shutil.rmtree, _TEMPLATE_ROOT[0], True)
        base = os.path.join(_TEMPLATE_ROOT[0], "t%d" % len(_TEMPLATES))
        self.home = os.path.join(base, "home")
        self._pristine = os.path.join(base, "pristine")
        os.makedirs(self.home)
        self.result = build(self.home)
        shutil.copytree(self.home, self._pristine, symlinks=True)

    def restore(self):
        """The home as the install left it, replacing whatever a test did to it; its path."""
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.copytree(self._pristine, self.home, symlinks=True)
        return self.home

    def copy_to(self, dest):
        """A copy of the pristine install at dest (not an install at dest); dest."""
        shutil.copytree(self._pristine, dest, symlinks=True)
        return dest


def install_template(key, build):
    """The InstallTemplate for key, built on first use. Equal keys must mean equal builds."""
    if key not in _TEMPLATES:
        _TEMPLATES[key] = InstallTemplate(build)
    return _TEMPLATES[key]


class ScratchCase(unittest.TestCase):
    """A TestCase with one scratch directory per class, as the shell suites' $TMP."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="install-suite-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)
