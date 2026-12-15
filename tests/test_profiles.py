"""Guards for PROFILES.pdf (usb/build_profiles.py): every drive size compared, generated from the manifest.

DEV A1 - B 2026-12-06 (built 2026-12-09): a landscape table of usb64 .. usb1tb on every drive, generated from
content/manifest.yaml so it cannot go stale, with the same numbers as content/totals.py.
"""
import copy
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "usb"))
sys.path.insert(0, str(REPO / "content"))
import build_profiles  # noqa: E402  pylint: disable=wrong-import-position
import totals  # noqa: E402  pylint: disable=wrong-import-position

DATA = yaml.safe_load((REPO / "content" / "manifest.yaml").read_text(encoding="utf-8"))


class Generated(unittest.TestCase):
    def setUp(self):
        self.md = build_profiles.generate(DATA)

    def test_committed_markdown_matches_the_manifest(self):
        self.assertEqual(build_profiles.MD.read_text(encoding="utf-8"), self.md,
                         "run: python3 usb/build_profiles.py (and commit usb/profiles/)")

    def test_every_profile_is_a_column(self):
        for p in DATA["profiles"].values():
            self.assertIn(build_profiles.label(None, p), self.md.splitlines()[next(
                i for i, ln in enumerate(self.md.splitlines()) if ln.startswith("## 1."))+4])
        self.assertIn("| 64 GB | 128 GB | 256 GB | 512 GB | 1 TB |", self.md)

    def test_used_and_free_match_totals(self):
        for pname, p in DATA["profiles"].items():
            used = totals.profile_total_mb(DATA, pname)
            free = p["usable_gb"] * 1000 - used
            self.assertIn(f"**{used / 1000:,.1f}**", self.md, pname)
            self.assertIn(f"**{free / 1000:,.1f} ({free / (p['usable_gb'] * 1000):.0%})**", self.md, pname)

    def test_every_item_in_a_profile_is_listed_with_its_size(self):
        for it in DATA["items"]:
            line = next((ln for ln in self.md.splitlines()
                         if ln.startswith("| " + build_profiles.cell(it["name"]) + " |")), None)
            if not it["profiles"]:
                self.assertIsNone(line, it["id"])         # optional items in no profile are left out
                continue
            self.assertIsNotNone(line, it["id"])
            self.assertIn(build_profiles.size_cell(it), line)
            self.assertEqual(line.count("✓"), len(it["profiles"]), it["id"])

    def test_estimates_are_marked(self):
        guessed = next(it for it in DATA["items"] if it["profiles"] and it["size_guess"])
        self.assertTrue(build_profiles.size_cell(guessed).startswith("~"))
        self.assertIn("A ~ in front of a size means it is an estimate", self.md)

    def test_tail_sizes_shown(self):
        row = next(ln for ln in self.md.splitlines() if ln.startswith("| Kept for starting a laptop"))
        self.assertIn("| 8 GB | 32 GB | 32 GB | 64 GB | 64 GB |", row)

    def test_a_manifest_change_changes_the_file(self):
        # The guard that makes CI fail when the manifest changes and PROFILES.md is not rebuilt.
        data = copy.deepcopy(DATA)
        it = next(i for i in data["items"] if i["profiles"] == ["usb512", "usb1tb"])
        it["profiles"] = ["usb256", "usb512", "usb1tb"]
        md = build_profiles.generate(data)
        self.assertNotEqual(md, self.md)
        adds = next(ln for ln in md.splitlines() if ln.startswith("| **256 GB** over 128 GB"))
        self.assertIn(it["name"], adds)

    def test_what_each_bigger_drive_adds(self):
        adds = next(ln for ln in self.md.splitlines() if ln.startswith("| **1 TB** over 512 GB"))
        self.assertIn("Khan Academy", adds)
        self.assertNotIn("Wikisource", adds)       # usb128 and up all have Wikisource with pictures (DEV A1 2026-12-10)
        adds = next(ln for ln in self.md.splitlines() if ln.startswith("| **128 GB** over 64 GB"))
        self.assertIn("Wikisource (with pictures)", adds)     # replaces the no-pictures build of usb64


class Pdf(unittest.TestCase):
    def setUp(self):
        if not shutil.which("pdfinfo"):
            self.skipTest("pdfinfo (poppler-utils) not installed")

    def test_check_passes_on_the_committed_pdf(self):
        self.assertEqual(build_profiles.main(["--check"]), 0, "run: python3 usb/build_profiles.py")

    def test_check_fails_when_the_manifest_changes(self):
        import tempfile  # pylint: disable=import-outside-toplevel
        data = copy.deepcopy(DATA)
        data["items"][0]["size_mb"] += 1000
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.yaml"
            path.write_text(yaml.safe_dump(data), encoding="utf-8")
            r = subprocess.run([sys.executable, str(REPO / "usb" / "build_profiles.py"), "--check",
                                "--manifest", str(path)], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("OUT OF DATE", r.stderr)

    def test_pdf_is_landscape_and_small(self):
        info = subprocess.run(["pdfinfo", str(build_profiles.PDF)], capture_output=True, text=True,
                              check=True).stdout
        size = next(ln for ln in info.splitlines() if ln.startswith("Page size:"))
        w, h = (float(x) for x in size.split(":")[1].split("pts")[0].split(" x "))
        self.assertGreater(w, h, "PROFILES.pdf must be landscape")
        # Both guide PDFs together stay well inside totals.TOP_FILES_MB (with CHECKSUMS and PERMISSIONS).
        both = build_profiles.PDF.stat().st_size + (REPO / "usb" / "start-here" / "START-HERE.pdf").stat().st_size
        self.assertLess(both / 1e6, totals.TOP_FILES_MB / 2)

    def test_pdf_shows_the_totals(self):
        if not shutil.which("pdftotext"):
            self.skipTest("pdftotext not installed")
        text = subprocess.run(["pdftotext", "-layout", str(build_profiles.PDF), "-"], capture_output=True,
                              text=True, check=True).stdout
        self.assertIn("What each drive size holds", text)
        self.assertIn(f"{totals.profile_total_mb(DATA, 'usb1tb') / 1000:,.1f}", text)


if __name__ == "__main__":
    unittest.main()
