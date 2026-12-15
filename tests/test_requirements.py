#!/usr/bin/env python3
"""Guard for requirements.txt: every third-party import is pinned there.

Run from the repo root:  python3 -m unittest discover -s tests -v
Stdlib only (reads requirements.txt as text), so it runs even without the venv.
"""

import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = ROOT / "requirements.txt"

# Import name -> distribution name in requirements.txt, where they differ.
IMPORT_TO_DIST = {"yaml": "pyyaml"}


# Scripts that run in another Python, not venv/: kolibri2zim's wrapper runs inside its pinned podman image.
OTHER_PYTHON = {"content/kolibri2zim_pruned.py"}


def python_files():
    out = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout.split()
    return [ROOT / f for f in out if f not in OTHER_PYTHON]


def local_modules(files):
    # Scripts import each other by file name (sys.path tweaks), e.g. `import stage`.
    return {f.stem for f in files}


def third_party_imports(files):
    stdlib = set(sys.stdlib_module_names)
    local = local_modules(files)
    found = {}
    for f in files:
        tree = ast.parse(f.read_text(), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in stdlib and top not in local:
                    found.setdefault(top, set()).add(str(f.relative_to(ROOT)))
    return found


def pinned():
    pins = {}
    for line in REQUIREMENTS.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.-]+)\s*==\s*([0-9][A-Za-z0-9_.+-]*)", line)
        if not m:
            raise AssertionError(f"requirements.txt line is not an exact pin (name==version): {line!r}")
        pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    return pins


class RequirementsTest(unittest.TestCase):
    def test_every_line_is_an_exact_pin(self):
        self.assertTrue(pinned(), "requirements.txt pins nothing")

    def test_third_party_imports_are_pinned(self):
        pins = pinned()
        missing = {mod: sorted(where) for mod, where in third_party_imports(python_files()).items()
                   if IMPORT_TO_DIST.get(mod, mod).lower() not in pins}
        self.assertEqual(missing, {}, "third-party imports not pinned in requirements.txt")

    def test_no_unused_pins(self):
        used = {IMPORT_TO_DIST.get(m, m).lower() for m in third_party_imports(python_files())}
        self.assertEqual(sorted(set(pinned()) - used), [], "pinned in requirements.txt but never imported")

    def test_venv_is_git_ignored(self):
        ignored = subprocess.run(["git", "check-ignore", "-q", "venv/bin/python"], cwd=ROOT).returncode
        self.assertEqual(ignored, 0, "venv/ must be in .gitignore")


if __name__ == "__main__":
    unittest.main()
