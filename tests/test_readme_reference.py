"""README.md's command reference lists every option each command really has (DEV 2026-12-11).

Each command's --help is run (offline, changes nothing) and every long option it prints must appear in
that command's README entry, so a new option without README text fails here. Every tracked script with a
command line must also have an entry.
"""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = REPO / "README.md"
LIB = "phase2/rootfs/usr/local/lib/emergency-info"

# README heading (without "(N)") -> command that prints the help.
MAIN = {
    "make-stick.py": [sys.executable, "make-stick.py", "--help"],
    "setup-dev.sh": ["bash", "setup-dev.sh", "--help"],
    "content/totals.py": [sys.executable, "content/totals.py", "--help"],
    "usb/make-usb.sh": ["bash", "usb/make-usb.sh", "--help"],
    "usb/self_test.py": [sys.executable, "usb/self_test.py", "--help"],
    "usb/write_image.py": [sys.executable, "usb/write_image.py", "--help"],
    "usb/probe_drive.py": [sys.executable, "usb/probe_drive.py", "--help"],
    "usb/build_profiles.py": [sys.executable, "usb/build_profiles.py", "--help"],
    "phase2/build-mint.sh": ["bash", "phase2/build-mint.sh", "--help"],
    "phase2/write-tail.sh": ["bash", "phase2/write-tail.sh", "--help"],
    "phase2/vm-test.sh": ["bash", "phase2/vm-test.sh", "--help"],
    "phase2/test-container.sh": ["bash", "phase2/test-container.sh", "--help"],
    "build_pages.py": [sys.executable, f"{LIB}/build_pages.py", "--help"],
}
# Commands with subcommands: every subcommand's --help (their options are not in the main --help).
SUBCOMMANDS = {
    "usb/archive_image.py": [[sys.executable, "usb/archive_image.py", "pack", "--help"]],   # verify, restore: as
    "usb/restore_image.py": [[sys.executable, "usb/restore_image.py", "verify", "--help"],
                             [sys.executable, "usb/restore_image.py", "restore", "--help"]],
}
STAGE_COMMANDS = ["plan", "download", "manual", "guide", "check", "index", "link", "checksums",
                  "verify", "usb", "cleanup", "migrate"]
# Scripts that are only imported or sourced, with no command line of their own.
NO_CLI = {"content/fetch.py", "content/drug_reference.py", "content/pdf_index.py", "content/map_search.py",
          "content/address_index.py", "content/wikisource_browse.py", "content/progress_log.py",
          "phase2/rootfs/usr/local/lib/emergency-info/qrmake.py", "phase2/config.sh"}


def long_options(text):
    """Options a help text defines: those that start an indented line (argparse and our shell usage())."""
    return set(re.findall(r"(?m)^\s+(?:-\w, )?(--[a-z][a-z0-9-]*)", text)) - {"--help"}


def run_help(cmd):
    env = dict(os.environ, XDG_CONFIG_HOME="/nonexistent-emergency-info-test")
    out = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, env=env, timeout=60)
    return out.stdout + out.stderr


class ReadmeReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = README.read_text(encoding="utf-8")

    def entry(self, name):
        """The README text under '### name(N)' or '#### name(N)', up to the next heading."""
        m = re.search(r"^#{3,4} " + re.escape(name) + r"\(\d\)[^\n]*\n(.*?)(?=^#{2,4} )", self.text, re.M | re.S)
        self.assertIsNotNone(m, f"README.md has no command reference entry for {name}")
        return m.group(1)

    def test_every_option_of_every_command(self):
        for name, cmd in MAIN.items():
            with self.subTest(command=name):
                opts = long_options(run_help(cmd))
                self.assertTrue(opts or name == "setup-dev.sh", f"no options found in {name} --help")
                missing = sorted(o for o in opts if o not in self.entry(name))
                self.assertEqual(missing, [], f"{name}: options missing from README.md")

    def test_every_subcommand_option(self):
        for name, cmds in SUBCOMMANDS.items():
            for cmd in cmds:
                with self.subTest(command=name, sub=cmd[2]):
                    self.assertRegex(self.entry(name), r"\b" + cmd[2] + r"\b")
                    opts = long_options(run_help(cmd))
                    self.assertTrue(opts, f"no options found in {cmd}")
                    missing = sorted(o for o in opts if o not in self.entry(name))
                    self.assertEqual(missing, [], f"{name} {cmd[2]}: options missing from README.md")

    def test_every_stage_subcommand_and_option(self):
        entry = self.entry("content/stage.py")
        for sub in STAGE_COMMANDS:
            with self.subTest(subcommand=sub):
                self.assertRegex(entry, r"\n    " + sub + r"\b", f"stage.py {sub} has no README entry")
                missing = sorted(o for o in long_options(run_help([sys.executable, "content/stage.py", sub, "-h"]))
                                 if o not in entry)
                self.assertEqual(missing, [], f"stage.py {sub}: options missing from README.md")

    def test_every_profile_named_in_stage_help(self):
        out = run_help([sys.executable, "content/stage.py", "download", "-h"])
        for prof in ("usb512", "usb1tb"):          # the help said usb64, usb128, usb256 only before 2026-12-11
            self.assertIn(prof, out)

    def test_every_script_with_a_command_line_has_an_entry(self):
        files = subprocess.run(["git", "ls-files", "*.sh", "*.py"], cwd=REPO, capture_output=True,
                               text=True, check=True).stdout.split()
        for f in files:
            if f.startswith("tests/") or f in NO_CLI:
                continue
            with self.subTest(script=f):
                name = re.escape(Path(f).name)
                found = re.search(r"(?m)^(#{3,4} .*[ /]" + name + r"\(\d\)|#{3,4} " + name + r"\(\d\)|\| `\S*/" + name + "`)",
                                  self.text)
                self.assertTrue(found, f"{f} has no entry in README.md's command reference")


if __name__ == "__main__":
    unittest.main()
