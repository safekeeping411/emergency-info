"""Guards for usb/start-here/START-HERE.md, the family-facing guide on every drive."""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
GUIDE = REPO / "usb" / "start-here" / "START-HERE.md"
CHECKLIST = REPO / "docs" / "real-stick-test.md"


def section(text, heading):
    start = text.index(heading)
    nxt = re.search(r"^## ", text[start + len(heading):], re.M)
    return text[start:start + len(heading) + nxt.start()] if nxt else text[start:]


class StartHereBooting(unittest.TestCase):
    def setUp(self):
        self.boot = section(GUIDE.read_text(encoding="utf-8"), "## 4. Starting a laptop from this drive")

    def test_booting_no_longer_marked_as_not_working(self):
        # A real laptop booted the drive on 2026-12-06 (DECISIONS.md).
        self.assertNotIn("does not work yet", self.boot)

    def test_silent_skip_checklist(self):
        # DEV's Acer Aspire 5349 (2011, Secure Boot off) skipped the drive with no message (2026-12-06):
        # the guide must say what to check, on older laptops and on newer ones.
        for words in ("skips the drive", "Secure Boot", "UEFI", "Fast Boot", "USB boot",
                      "another laptop", "Windows 7", "list of devices"):
            self.assertIn(words, self.boot)

    def test_older_laptops_can_start_the_drive(self):
        # Legacy BIOS boot was added 2026-12-06: the guide must no longer send older laptops away, nor ask
        # for UEFI boot mode, and must say how to pick the drive on a device-list-only Boot page.
        self.assertNotIn("too old", self.boot)
        self.assertNotIn('not "Legacy only"', self.boot)
        self.assertIn("USB HDD", self.boot)
        self.assertIn("to the top of that list", self.boot)

    def test_real_stick_checklist_has_the_same_steps(self):
        text = CHECKLIST.read_text(encoding="utf-8")
        for words in ("skips the stick", "Secure Boot", "Legacy only", "Fast Boot", "UEFI:", "Windows 7", "list of devices",
                      "13a. Older laptops (legacy BIOS)", "--bios-boot-flag", "--no-bios", "Acer Aspire 5349"):
            self.assertIn(words, text)
        self.assertNotIn("cannot start this UEFI-only stick", text)


class StartHerePermissions(unittest.TestCase):
    def test_permissions_file_named(self):
        # DEV 2026-12-06: START-HERE points the family at PERMISSIONS.txt (what not to share).
        text = section(GUIDE.read_text(encoding="utf-8"), "## 1. Open the drive")
        self.assertIn("`PERMISSIONS.txt`", text)
        self.assertIn("household only", text)

    def test_profiles_pdf_named(self):
        # DEV A1 2026-12-06 / 2026-12-09: a one-line pointer to PROFILES.pdf (every drive size compared).
        text = section(GUIDE.read_text(encoding="utf-8"), "## 1. Open the drive")
        self.assertIn("`PROFILES.pdf`", text)

    def test_pdf_has_the_link_and_three_pages(self):
        pdf = REPO / "usb" / "start-here" / "START-HERE.pdf"
        if not shutil.which("pdftotext"):
            self.skipTest("pdftotext (poppler-utils) not installed")
        text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
        self.assertIn("PERMISSIONS.txt", text, "rebuild the PDF: usb/build-start-here.sh")
        self.assertIn("PROFILES.pdf", text, "rebuild the PDF: usb/build-start-here.sh")
        info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True).stdout
        self.assertRegex(info, r"Pages:\s+3\b")


class StartHereUpToDate(unittest.TestCase):
    """build-start-here.sh --check (CI): the PDF's Keywords carry the hash of the Markdown and CSS."""

    def setUp(self):
        if not shutil.which("pdfinfo"):
            self.skipTest("pdfinfo (poppler-utils) not installed")

    def check(self, usb_dir):
        return subprocess.run(["bash", str(usb_dir / "build-start-here.sh"), "--check"],
                              capture_output=True, text=True, check=False)

    def test_committed_pdf_is_up_to_date(self):
        res = self.check(REPO / "usb")
        self.assertEqual(res.returncode, 0, res.stderr + "\nRebuild: bash usb/build-start-here.sh")

    def test_same_hash_as_profiles_pdf(self):
        # One stamp format for both PDFs: build_profiles.source_hash over the same Markdown and CSS.
        sys.path.insert(0, str(REPO / "usb"))
        import build_profiles
        md = GUIDE.read_text(encoding="utf-8")
        css = (GUIDE.parent / "style.css").read_text(encoding="utf-8")
        pdf = GUIDE.parent / "START-HERE.pdf"
        self.assertEqual(build_profiles.pdf_stamp(pdf), build_profiles.source_hash(md, css))

    def test_edit_without_rebuild_fails(self):
        # The guard: before this check, an edit to START-HERE.md or style.css without a rebuild passed CI.
        for name in ("START-HERE.md", "style.css"):
            with tempfile.TemporaryDirectory() as tmp:
                usb = pathlib.Path(tmp) / "usb"
                (usb / "start-here").mkdir(parents=True)
                shutil.copy(REPO / "usb" / "build-start-here.sh", usb)
                for f in ("START-HERE.md", "style.css", "START-HERE.pdf"):
                    shutil.copy(GUIDE.parent / f, usb / "start-here")
                self.assertEqual(self.check(usb).returncode, 0)
                with open(usb / "start-here" / name, "a", encoding="utf-8") as fh:
                    fh.write("\n")
                res = self.check(usb)
                self.assertEqual(res.returncode, 1, name)
                self.assertIn("OUT OF DATE", res.stderr)
                (usb / "start-here" / "START-HERE.pdf").unlink()
                self.assertEqual(self.check(usb).returncode, 1, "missing PDF")


if __name__ == "__main__":
    unittest.main()
