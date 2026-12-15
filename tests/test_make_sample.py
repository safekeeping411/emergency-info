#!/usr/bin/env python3
"""Tests for the Podman test container's sample content and image recipe (phase2/container/).

Offline, no podman, no root. The real container run is in tests/test_podman_container.sh (opt-in).

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONTAINER = REPO / "phase2" / "container"
ROOTFS = REPO / "phase2" / "rootfs"
sys.path.insert(0, str(CONTAINER))
sys.path.insert(0, str(ROOTFS / "usr" / "local" / "lib" / "emergency-info"))
sys.dont_write_bytecode = True
import build_pages  # noqa: E402  pylint: disable=wrong-import-position
import make_sample  # noqa: E402  pylint: disable=wrong-import-position


class SampleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sample-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = self.tmp / "sample"
        # No ZIMs here (zimwriterfs runs inside the container); the PDF and folder layout is tested.
        self.zims = make_sample.make_sample(self.root, zimwriterfs="", log=lambda *_: None)

    def test_drive_layout(self):
        self.assertEqual(self.zims, 0)
        self.assertTrue((self.root / "START-HERE.pdf").is_file())
        self.assertTrue((self.root / "CHECKSUMS.sha256").is_file())
        for folder in ["00-apps"] + [s[1] for s in build_pages.SECTIONS]:
            self.assertTrue((self.root / folder).is_dir(), folder)

    def test_pdfs_are_valid(self):
        for rel, text in make_sample.PDFS.items():
            data = (self.root / rel).read_bytes()
            self.assertTrue(data.startswith(b"%PDF-1.4"), rel)
            self.assertTrue(data.rstrip().endswith(b"%%EOF"), rel)
            if shutil.which("pdftotext"):   # poppler-utils, installed on the workstation and in CI
                out = subprocess.run(["pdftotext", str(self.root / rel), "-"], capture_output=True,
                                     text=True, check=True).stdout
                self.assertIn(text.split(":")[0], out, rel)

    def test_checksums_cover_every_file_but_the_marker(self):
        lines = (self.root / "CHECKSUMS.sha256").read_text(encoding="utf-8").splitlines()
        listed = {}
        for line in lines:
            digest, rel = line.split("  ", 1)
            listed[rel] = digest
        files = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(set(listed), files - {"CHECKSUMS.sha256", make_sample.MARKER})
        for rel, digest in listed.items():
            self.assertEqual(hashlib.sha256((self.root / rel).read_bytes()).hexdigest(), digest, rel)

    def test_marker_lets_the_script_rewrite_it(self):
        self.assertTrue((self.root / make_sample.MARKER).is_file())
        self.assertTrue(make_sample.MARKER.startswith("."), "must be hidden from the page builder")
        script = (REPO / "phase2" / "test-container.sh").read_text(encoding="utf-8")
        self.assertIn(make_sample.MARKER, script)

    def test_page_builder_shows_every_sample_pdf(self):
        out = self.tmp / "www"
        build_pages.build(self.root, out, log=lambda *_: None)
        home = (out / "index.html").read_text(encoding="utf-8")
        for _key, _folder, title, _blurb in build_pages.SECTIONS:
            self.assertIn(title, home)
        shelf = (out / "pdfs.html").read_text(encoding="utf-8")
        in_sections = [rel for rel in make_sample.PDFS if "/" in rel]
        self.assertEqual(len(in_sections), 7)
        for rel in in_sections:
            self.assertIn("/files/" + rel, shelf)
        self.assertNotIn(make_sample.MARKER, shelf)

    def test_street_map_sample(self):
        viewer = self.root / "02-maps" / "viewer"
        for name in make_sample.MAP_VIEWER_FILES:
            self.assertEqual((viewer / name).read_bytes(), (REPO / "content" / "map-viewer" / name).read_bytes(), name)
        cfg = json.loads((viewer / "maps.json").read_text())
        for rel in cfg["maps"]:
            self.assertTrue((viewer / rel).is_file(), rel)
        index = json.loads((self.root / "02-maps" / "search" / "index.json").read_text())
        self.assertGreater(index["count"], 10)
        out = self.tmp / "www-maps"
        build_pages.build(self.root, out, log=lambda *_: None)
        self.assertIn('class="mapbutton"', (out / "index.html").read_text(encoding="utf-8"))

    def test_png_illustration_is_48x48(self):
        png = make_sample.png_48()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(png[16:24], (48).to_bytes(4, "big") * 2)


class ContainerfileTest(unittest.TestCase):
    """The image copies the laptop's own files and changes only nginx's listen line, on a copy."""

    def setUp(self):
        self.text = (CONTAINER / "Containerfile").read_text(encoding="utf-8")

    def test_copied_rootfs_paths_exist(self):
        copies = [line.split()[1] for line in self.text.splitlines()
                  if line.startswith("COPY ") and "--from" not in line]
        self.assertTrue(copies)
        for src in copies:
            self.assertTrue((REPO / src).exists(), src)

    def test_nginx_listen_line_still_matches_the_laptop(self):
        # The Containerfile's sed rewrites this exact line; if the laptop's nginx site changes it, the
        # container would silently listen on 127.0.0.1 only and podman could not publish it.
        site = (ROOTFS / "etc" / "nginx" / "sites-available" / "emergency-info").read_text(encoding="utf-8")
        line = "listen 127.0.0.1:80 default_server;"
        self.assertEqual(site.count(line), 1)
        self.assertIn(line, self.text)

    def test_kiwix_version_comes_from_build_mint(self):
        script = (REPO / "phase2" / "test-container.sh").read_text(encoding="utf-8")
        self.assertIn("kiwix_setting KIWIX_VERSION", script)
        self.assertIn("kiwix_setting KIWIX_PINNED_SHA256", script)
        build = (REPO / "phase2" / "build-mint.sh").read_text(encoding="utf-8")
        self.assertRegex(build, r'(?m)^KIWIX_VERSION="[0-9.]+"$')
        self.assertRegex(build, r'(?m)^KIWIX_PINNED_SHA256="[0-9a-f]{64}"$')


if __name__ == "__main__":
    unittest.main()
