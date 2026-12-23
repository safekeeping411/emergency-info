#!/usr/bin/env python3
"""Offline tests for content/stage.py, using a tiny fake manifest and a local web server.

Run from the repo root:  python3 -m unittest discover -s tests -v
Needs PyYAML (requirements.txt, in the repo's venv) and curl. Downloads nothing from the Internet.
"""
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
import stage  # noqa: E402  pylint: disable=wrong-import-position

ZIM_OLD = b"old zim build " * 1000
ZIM_NEW = b"new zim build " * 5000
PDF = b"%PDF-1.4 fake pdf " * 300


def two_size_pdf(heading, lines):
    """A real one-page PDF: heading in 28 pt (None: no heading), then lines in 11 pt."""
    ops = []
    if heading:
        ops.append(f"BT /F1 28 Tf 72 700 Td ({heading}) Tj ET")
    for n, line in enumerate(lines):
        ops.append(f"BT /F1 11 Tf 72 {640 - 20 * n} Td ({line}) Tj ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> "
            b"/Contents 5 0 R >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % num + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)
HTML = b"<html>this is a web page, not a PDF</html>"


class RangeHandler(http.server.SimpleHTTPRequestHandler):
    """Static files with HTTP Range support (needed to test resume)."""

    requests = []                        # every GET path, for tests that count requests
    ranges = []                          # (path, Range header or None) of every GET
    delay = 0.0                          # seconds to wait after each 64 kB sent (slow server)
    busy = [0, 0]                        # [requests being answered now, most at once]
    busy_lock = threading.Lock()
    metalink = False                     # answer "Accept: ...metalink..." with a Metalink file, as Kiwix's

    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802
        with RangeHandler.busy_lock:
            RangeHandler.busy[0] += 1
            RangeHandler.busy[1] = max(RangeHandler.busy)
        try:
            return self.answer_get()
        finally:
            with RangeHandler.busy_lock:
                RangeHandler.busy[0] -= 1

    def answer_get(self):
        RangeHandler.requests.append(self.path)
        RangeHandler.ranges.append((self.path, self.headers.get("Range")))
        path = Path(self.translate_path(self.path))
        if path.is_dir():
            return super().do_GET()
        if not path.is_file():
            return self.send_error(404)
        data = path.read_bytes()
        if RangeHandler.metalink and "metalink" in self.headers.get("Accept", ""):
            url = f"http://{self.headers['Host']}{self.path}"
            data = (f'<?xml version="1.0" encoding="UTF-8"?>\n<metalink xmlns="urn:ietf:params:xml:ns:metalink">\n'
                    f'  <file name="{path.name}">\n    <size>{len(data)}</size>\n'
                    f'    <hash type="sha-256">{hashlib.sha256(data).hexdigest()}</hash>\n'
                    f'    <url priority="1">{url}</url>\n  </file>\n</metalink>\n').encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/metalink4+xml")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return None
        rng = re.match(r"bytes=(\d+)-(\d*)$", self.headers.get("Range", ""))
        if rng:
            start = int(rng.group(1))
            end = min(int(rng.group(2)), len(data) - 1) if rng.group(2) else len(data) - 1
            if start >= len(data):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(data)}")
                self.end_headers()
                return None
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            data = data[start:end + 1]
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        try:
            for i in range(0, len(data), 65536):
                self.wfile.write(data[i:i + 65536])
                if RangeHandler.delay and i + 65536 < len(data):   # not after the last block: the client
                    # has it all and may ask again, which would count as two requests at once
                    time.sleep(RangeHandler.delay)
        except (BrokenPipeError, ConnectionResetError):
            pass                         # the client was stopped (interrupted-download tests)
        return None


def sha(b):
    return hashlib.sha256(b).hexdigest()


class StageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="stage-test-"))
        self.www = self.tmp / "www"
        kiwix = self.www / "zim" / "other"
        kiwix.mkdir(parents=True)
        for name, body in [("fake_en_all_2026-04.zim", ZIM_OLD), ("fake_en_all_2026-10.zim", ZIM_NEW)]:
            (kiwix / name).write_bytes(body)
            (kiwix / (name + ".sha256")).write_text(f"{sha(body)}  {name}\n")
        (kiwix / "fake_en_allx_2027-01.zim").write_bytes(b"different item, same start")
        (self.www / "docs").mkdir()
        (self.www / "docs" / "Guide%20One.pdf").write_bytes(PDF)  # stored URL-encoded on disk
        (self.www / "docs" / "page.pdf").write_bytes(HTML)

        RangeHandler.ranges.clear()
        RangeHandler.delay = 0.0
        RangeHandler.busy[:] = [0, 0]
        RangeHandler.metalink = False
        handler = lambda *a, **k: RangeHandler(*a, directory=str(self.www), **k)  # noqa: E731
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.server.server_port}"
        for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy"):
            os.environ.pop(var, None)

        self.root = self.tmp / "build"
        self.manifest = self.tmp / "manifest.yaml"
        self.items = [
            {"id": "t-zim", "category": "medical", "name": "Fake ZIM", "tier": "must",
             "profiles": ["usb128", "usb256"], "format": "ZIM",
             "url": f"{base}/zim/other/fake_en_all_2026-04.zim",
             "file_name": "fake_en_all_2026-04.zim",
             "latest_rule": {"type": "kiwix", "dir": "other", "prefix": "fake_en_all_"},
             "size_mb": 0.07, "dest": "01-medical/", "viewer": "kiwix", "sha256": ""},
            {"id": "t-pdf", "category": "repair", "name": "Fake PDF", "tier": "must",
             "profiles": ["usb128", "usb256"], "format": "PDF",
             "url": f"{base}/docs/Guide%2520One.pdf",
             "file_name": "Guide One.pdf (save as guide-one.pdf)",
             "latest_rule": {"type": "fixed"},
             "size_mb": 0.005, "dest": "03-repair/pdf/", "viewer": "pdf-shelf", "sha256": ""},
            {"id": "t-manual", "category": "maps", "name": "Fake manual item", "tier": "nice",
             "profiles": ["usb128"], "format": "PDF", "url": f"{base}/somewhere",
             "file_name": "rule - by hand",
             "latest_rule": {"type": "page", "how": "save the PDFs from the page"},
             "size_mb": 1, "dest": "02-maps/pdf/", "viewer": "pdf-shelf", "sha256": ""},
            {"id": "t-big", "category": "wikipedia", "name": "Only on usb256", "tier": "must",
             "profiles": ["usb256"], "format": "PDF", "url": f"{base}/docs/page.pdf",
             "file_name": "x", "latest_rule": {"type": "fixed"},
             "size_mb": 1, "dest": "05-wikipedia/", "viewer": "pdf-shelf", "sha256": ""},
        ]
        self.write_manifest()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp)

    def write_manifest(self):
        data = {"profiles": {"usb128": {"usb_gb": 128, "info_partition_gb": 96, "usable_gb": 93},
                             "usb256": {"usb_gb": 256, "info_partition_gb": 224, "usable_gb": 219}},
                "items": self.items}
        self.manifest.write_text(yaml.safe_dump(data))

    def run_stage(self, *args, profile="usb128", answer=""):
        argv = ["--manifest", str(self.manifest), "--root", str(self.root), *args]
        if profile:
            argv += ["--profile", profile]
        out, self.stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(self.stderr), \
                mock.patch("builtins.input", return_value=answer):
            try:
                rc = stage.main(argv)
            except SystemExit as e:  # die() exits
                rc = e.code
        sys.stderr.write("".join(ln for ln in self.stderr.getvalue().splitlines(True)
                                 if not ln.startswith("Build folder in use")))
        return rc, out.getvalue()

    def content(self, profile="usb128"):
        return self.root / "staging" / profile / "info_partition"

    @property
    def store(self):
        return self.root / "downloads"

    def assert_link(self, link, target):
        """link is a relative symlink that resolves to target."""
        self.assertTrue(link.is_symlink(), link)
        self.assertFalse(os.path.isabs(os.readlink(link)), os.readlink(link))
        self.assertEqual(link.resolve(), target.resolve())

    def test_refresh_fetches_a_same_name_file_again(self):
        """DEV 2026-12-23: a file whose name stays the same was never downloaded again, without a word."""
        self.assertEqual(self.run_stage("download")[0], 0)
        stored = self.root / "downloads" / "t-pdf" / "guide-one.pdf"
        source = self.www / "docs" / "Guide%20One.pdf"
        new = PDF + b"\n% newer edition\n"
        source.write_bytes(new)
        rc, out = self.run_stage("download")
        self.assertEqual((rc, stored.read_bytes()), (0, PDF), out)          # as before: never fetched again
        rc, out = self.run_stage("plan", "--refresh", "t-pdf")
        self.assertIn("in store, fetch again", out)
        self.assertEqual(stored.read_bytes(), PDF)
        for jobs in ("1", "4"):
            stored.write_bytes(PDF)
            rc, out = self.run_stage("download", "--refresh", "t-pdf", "--jobs", jobs)
            self.assertEqual((rc, stored.read_bytes()), (0, new), out)
        saved = json.loads((self.root / "work" / "store.json").read_text())
        self.assertEqual(saved["files"]["t-pdf/guide-one.pdf"]["sha256"], sha(new))
        sums = (self.root / "staging/usb128/info_partition/CHECKSUMS.sha256").read_text()
        self.assertIn(f"{sha(new)}  03-repair/pdf/guide-one.pdf", sums)
        before = stored.stat().st_mtime_ns                                  # the same again: nothing to copy later
        rc, out = self.run_stage("download", "--refresh", "t-pdf")
        self.assertIn("the same as the copy in the store", out)
        self.assertEqual((rc, stored.stat().st_mtime_ns), (0, before))

    def test_failed_refresh_keeps_the_old_file(self):
        self.assertEqual(self.run_stage("download")[0], 0)
        stored = self.root / "downloads" / "t-pdf" / "guide-one.pdf"
        (self.www / "docs" / "Guide%20One.pdf").write_bytes(HTML)           # the site now answers a web page
        rc, out = self.run_stage("download", "--refresh", "t-pdf")
        self.assertEqual((rc, stored.read_bytes()), (1, PDF), out)
        self.assertIn("the old copy in the store is kept", out)
        self.assertTrue((self.root / "staging/usb128/info_partition/03-repair/pdf/guide-one.pdf").is_file())

    def test_refresh_leaves_checked_kiwix_builds_alone_and_names_wrong_ids(self):
        self.assertEqual(self.run_stage("download")[0], 0)
        rc, out = self.run_stage("download", "--refresh", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("fetch again", out)
        for ids, why in (("nope", "unknown item"), ("t-big", "not in this profile"), ("t-manual", "guide --refresh")):
            rc, _ = self.run_stage("download", "--refresh", ids)
            self.assertEqual(rc, 2)
            self.assertIn(why, self.stderr.getvalue())

    def test_refresh_builds_a_folder_again(self):
        job = stage.fetch.Job("house", lambda part, quiet: (part.mkdir(parents=True), (part / "new").write_text("n")),
                              folder=True)
        lay = stage.Layout(self.root)
        target = lay.store / "t-map" / "house"
        target.mkdir(parents=True)
        (target / "old").write_text("o")
        state, part = stage.State(lay), lay.partial / "t-map" / "house.part"
        with contextlib.redirect_stdout(io.StringIO()):
            stage.stage_one(state, {"id": "t-map"}, job, target, "t-map/house/", part, True)
            self.assertTrue((target / "old").exists())
            job.refresh = True
            stage.stage_one(state, {"id": "t-map"}, job, target, "t-map/house/", part, True)
        self.assertEqual([p.name for p in target.iterdir()], ["new"])

    def test_dry_run_writes_nothing(self):
        rc, out = self.run_stage("download", "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertIn("fake_en_all_2026-10.zim", out)        # newest build, not the manifest name
        self.assertNotIn("fake_en_allx", out)
        self.assertIn("guide-one.pdf", out)                  # "(save as ...)" honoured
        self.assertIn("1 items must be fetched by hand", out)
        self.assertNotIn("t-big", out)                       # other profile
        self.assertFalse(self.root.exists())

    def test_download_links_verify_and_rerun(self):
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        stored = self.store / "t-zim" / "fake_en_all_2026-10.zim"
        self.assertEqual(stored.read_bytes(), ZIM_NEW)
        self.assertEqual((self.store / "t-pdf/guide-one.pdf").read_bytes(), PDF)
        zim = self.content() / "01-medical" / "fake_en_all_2026-10.zim"
        self.assert_link(zim, stored)
        self.assertEqual(os.readlink(zim), "../../../../downloads/t-zim/fake_en_all_2026-10.zim")
        self.assert_link(self.content() / "03-repair/pdf/guide-one.pdf", self.store / "t-pdf/guide-one.pdf")
        self.assertIn("matches the published .sha256", out)
        sums = self.content() / "CHECKSUMS.sha256"
        self.assertFalse(sums.is_symlink())
        self.assertIn(f"{sha(ZIM_NEW)}  01-medical/fake_en_all_2026-10.zim", sums.read_text())
        self.assertIn(f"{sha(PDF)}  03-repair/pdf/guide-one.pdf", sums.read_text())

        rc, out = self.run_stage("download", "--quiet")      # second run: nothing to do
        self.assertEqual(rc, 0, out)
        self.assertIn("already in the store", out)
        self.assertIn("Still to download: 0.0 MB", out)

        rc, out = self.run_stage("verify")                   # follows the links
        self.assertEqual(rc, 0, out)
        self.assertIn("OK: all 8 files match", out)   # 2 links + PERMISSIONS.txt + START-HERE.pdf + PROFILES.pdf + 3 icon files
        stored.write_bytes(ZIM_NEW[:-1] + b"X")               # corrupt the store copy
        rc, out = self.run_stage("verify")
        self.assertEqual(rc, 1)
        self.assertIn("checksum mismatch: 01-medical/fake_en_all_2026-10.zim", out)

    def test_link_writes_permissions_file(self):
        # DEV 2026-12-06: every item that is not clearly free is listed on the drive with whom to ask.
        self.items[0]["license_status"] = "free"
        self.items[1].update(license_status="copyrighted", license="All rights reserved",
                             permission="Write to the Fake Press.")
        self.items[2].update(license_status="ambiguous", license="Not stated")
        self.write_manifest()
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)                         # the hand item is only listed as missing
        perm = self.content() / "PERMISSIONS.txt"
        self.assertTrue(perm.is_file() and not perm.is_symlink())
        text = perm.read_text()
        self.assertIn("for one household", text)
        self.assertIn("* Fake PDF\n  Where:   03-repair/pdf/\n  Status:  Copyrighted.", text)
        self.assertIn("Ask:     Write to the Fake Press.", text)
        self.assertIn("* Fake manual item", text)
        self.assertIn("Ask:     Ask the publisher; start at ", text)   # no permission: the item's page
        self.assertNotIn("Fake ZIM", text)                    # free items are not listed
        self.assertIn("2 items need permission to share", out)
        sums = (self.content() / "CHECKSUMS.sha256").read_text()
        self.assertIn(f"{sha(text.encode())}  PERMISSIONS.txt", sums)
        self.assertNotIn("Fake manual item", stage.permissions_text(self.items[:1]))

    def test_link_copies_start_here_pdf(self):
        # DEV 2026-12-06: his first real stick had no START-HERE.pdf; every staging folder gets the repo's.
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        for prof in ("usb128",):
            pdf = self.content(prof) / "START-HERE.pdf"
            self.assertTrue(pdf.is_file() and not pdf.is_symlink(), pdf)
            self.assertEqual(pdf.read_bytes(), stage.START_HERE_SRC.read_bytes())
            sums = (self.content(prof) / "CHECKSUMS.sha256").read_text()
            self.assertIn(f"{sha(pdf.read_bytes())}  START-HERE.pdf", sums)
        mtime = pdf.stat().st_mtime_ns
        rc, out = self.run_stage("link")                     # unchanged: not copied again
        self.assertEqual(rc, 0, out)
        self.assertNotIn("Copied START-HERE.pdf", out)
        self.assertEqual(pdf.stat().st_mtime_ns, mtime)

    def test_link_copies_profiles_pdf(self):
        # DEV A1 2026-12-06 / 2026-12-09: every staging folder gets PROFILES.pdf (all drive sizes compared).
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        pdf = self.content("usb128") / "PROFILES.pdf"
        self.assertTrue(pdf.is_file() and not pdf.is_symlink(), pdf)
        self.assertEqual(pdf.read_bytes(), stage.PROFILES_SRC.read_bytes())
        sums = (self.content("usb128") / "CHECKSUMS.sha256").read_text()
        self.assertIn(f"{sha(pdf.read_bytes())}  PROFILES.pdf", sums)

    def test_start_here_missing_in_repo_is_reported(self):
        content = self.root / "c"
        content.mkdir(parents=True)
        self.assertFalse(stage.write_start_here(content, src=self.root / "none.pdf"))
        self.assertFalse((content / "START-HERE.pdf").exists())

    def test_second_profile_reuses_the_store(self):
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        stored = self.store / "t-zim" / "fake_en_all_2026-10.zim"
        inode = stored.stat().st_ino
        self.items[3]["format"] = "HTML"                      # let t-big download in this test
        self.write_manifest()
        rc, out = self.run_stage("download", "--quiet", profile="usb256")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("  already in the store"), 2, out)   # t-zim and t-pdf not fetched again
        self.assertEqual(stored.stat().st_ino, inode)
        self.assert_link(self.content("usb256") / "01-medical/fake_en_all_2026-10.zim", stored)
        self.assert_link(self.content("usb256") / "05-wikipedia/page.pdf", self.store / "t-big/page.pdf")
        self.assertFalse((self.content("usb128") / "05-wikipedia").exists())

    def test_download_all_profiles_fetches_shared_items_once(self):
        self.items[3]["format"] = "HTML"                      # let t-big download in this test
        self.write_manifest()
        rc, out = self.run_stage("download", "--quiet", profile="all")
        self.assertEqual(rc, 0, out)
        self.assertIn("All profiles (usb128, usb256): 4 items (3 automatic, 1 by hand)", out)
        self.assertEqual(out.count("t-zim: fake_en_all_2026-10.zim"), 1, out)   # shared item, one download
        self.assertEqual(out.count("t-pdf: guide-one.pdf"), 1, out)
        self.assertRegex(out, r"\[\d/3 done\] t-big: page.pdf")               # files download side by side
        self.assertIn("Profile usb128 total:", out)
        self.assertIn("Profile usb256 total:", out)
        self.assertIn(" guide --profile usb128`", out)                       # t-manual is only on usb128
        self.assertNotIn("`guide --profile usb256`", out)
        stored = self.store / "t-zim" / "fake_en_all_2026-10.zim"
        for prof in ("usb128", "usb256"):
            self.assert_link(self.content(prof) / "01-medical/fake_en_all_2026-10.zim", stored)
            self.assertTrue((self.content(prof) / "CHECKSUMS.sha256").is_file())
        self.assert_link(self.content("usb256") / "05-wikipedia/page.pdf", self.store / "t-big/page.pdf")
        self.assertFalse((self.content("usb128") / "05-wikipedia").exists())

        rc, out = self.run_stage("download", "--quiet", profile="all")       # refresh: nothing new
        self.assertEqual(rc, 0, out)
        self.assertIn("Still to download: 0.0 MB", out)

    def test_plan_all_profiles_writes_nothing(self):
        rc, out = self.run_stage("plan", profile="all")
        self.assertIn("All profiles (usb128, usb256)", out)
        self.assertEqual(out.count("  t-zim "), 1, out)
        self.assertIn("Profile usb128 total:", out)
        self.assertIn("Profile usb256 total:", out)
        self.assertFalse(self.root.exists())
        rc, out = self.run_stage("link", profile="all")                      # link still takes one profile
        self.assertNotEqual(rc, 0)

    def test_resume_partial_download(self):
        part = self.root / "work" / "partial" / "t-zim" / "fake_en_all_2026-10.zim.part"
        part.parent.mkdir(parents=True)
        part.write_bytes(ZIM_NEW[:20000])
        rc, out = self.run_stage("plan")
        self.assertIn("resume at", out)
        rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.store / "t-zim/fake_en_all_2026-10.zim").read_bytes(), ZIM_NEW)
        self.assertFalse(part.exists())

    def test_newer_build_relinks_and_cleanup_removes_older(self):
        old = self.store / "t-zim" / "fake_en_all_2026-04.zim"
        old.parent.mkdir(parents=True)
        old.write_bytes(ZIM_OLD)
        rc, out = self.run_stage("link")                     # offline: links the only build there is
        self.assert_link(self.content() / "01-medical/fake_en_all_2026-04.zim", old)
        rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertIn("older build in store", out)
        self.assertTrue(old.exists())                        # kept until cleanup
        self.assertFalse((self.content() / "01-medical/fake_en_all_2026-04.zim").is_symlink())
        self.assert_link(self.content() / "01-medical/fake_en_all_2026-10.zim",
                         self.store / "t-zim/fake_en_all_2026-10.zim")

        rc, out = self.run_stage("cleanup", profile=None)    # lists only
        self.assertEqual(rc, 0, out)
        self.assertIn("downloads/t-zim/fake_en_all_2026-04.zim  (older build)", out)
        self.assertNotIn("2026-10", out)
        self.assertIn("Nothing was deleted", out)
        rc, out = self.run_stage("cleanup", "--delete", profile=None, answer="no")
        self.assertEqual(rc, 1, out)
        self.assertTrue(old.exists())
        rc, out = self.run_stage("cleanup", "--delete", profile=None, answer="DELETE")
        self.assertEqual(rc, 0, out)
        self.assertFalse(old.exists())
        self.assertTrue((self.store / "t-zim/fake_en_all_2026-10.zim").exists())
        rc, out = self.run_stage("cleanup", profile=None)
        self.assertIn("Nothing to clean up", out)

    def test_renamed_kiwix_book_keeps_old_build_until_new_one_arrives(self):
        # Kiwix renamed a book (Project NOMAD hit fas-military-medicine -> irp.fas.org_en_military-medicine):
        # with the old name in previous_prefixes, the build saved under it stays linked until the new one lands.
        old = self.store / "t-zim" / "oldname_en_all_2026-01.zim"
        old.parent.mkdir(parents=True)
        old.write_bytes(ZIM_OLD)
        self.items[0]["latest_rule"]["previous_prefixes"] = ["oldname_en_all_"]
        self.write_manifest()
        self.run_stage("link")
        self.assert_link(self.content() / "01-medical/oldname_en_all_2026-01.zim", old)
        rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertIn("older build in store", out)
        self.assertFalse((self.content() / "01-medical/oldname_en_all_2026-01.zim").is_symlink())
        self.assert_link(self.content() / "01-medical/fake_en_all_2026-10.zim",
                         self.store / "t-zim/fake_en_all_2026-10.zim")
        rc, out = self.run_stage("cleanup", profile=None)
        self.assertIn("downloads/t-zim/oldname_en_all_2026-01.zim", out)
        # Without previous_prefixes the old-name build would not count as the item's.
        del self.items[0]["latest_rule"]["previous_prefixes"]
        self.assertEqual(stage.old_kiwix_builds(self.items[0], self.store, "fake_en_all_2026-10.zim"), [])

    def test_missing_kiwix_book_suggests_a_new_name(self):
        self.items[0]["latest_rule"]["prefix"] = "fake-en-allx_"        # gone; fake_en_allx_ looks like it
        self.write_manifest()
        rc, out = self.run_stage("plan", "--only", "t-zim")
        self.assertIn("Kiwix may have renamed it to fake_en_allx_", out)
        self.assertIn("previous_prefixes", out)
        html = '<a href="irp.fas.org_en_military-medicine_2026-10.zim">x</a><a href="other_en_all_2026-01.zim">'
        self.assertEqual(stage.renamed_candidates("fas-military-medicine_en_", html),
                         ["irp.fas.org_en_military-medicine_"])
        self.assertEqual(stage.renamed_candidates("nothing-alike_en_", html), [])

    def test_link_writes_start_here_lists(self):
        # Manifest start_here: N -> <topic folder>/start-here.json for the laptop's topic pages (DEV 2026-12-08).
        self.items[0]["start_here"] = 2
        self.items[1]["start_here"] = 1
        self.items[2]["start_here"] = 1                                  # hand item, nothing saved yet
        self.write_manifest()
        folders = {"medical": "01-medical/", "maps": "02-maps/", "repair": "03-repair/", "wikipedia": "05-wikipedia/"}
        data = yaml.safe_load(self.manifest.read_text())
        data["folders"] = folders
        self.manifest.write_text(yaml.safe_dump(data))
        rc, out = self.run_stage("download", "--quiet")
        self.assertTrue((self.content() / "01-medical" / "start-here.json").is_file(), out)
        med = json.loads((self.content() / "01-medical" / "start-here.json").read_text())
        self.assertEqual(med, {"start_here": [{"id": "t-zim", "name": "Fake ZIM",
                                               "path": "01-medical/fake_en_all_2026-10.zim"}]})
        rep = json.loads((self.content() / "03-repair" / "start-here.json").read_text())
        self.assertEqual(rep["start_here"][0]["path"], "03-repair/pdf/guide-one.pdf")
        self.assertFalse((self.content() / "02-maps" / "start-here.json").exists())   # nothing in the store
        self.assertIn("  01-medical/start-here.json\n", (self.content() / stage.CHECKSUMS).read_text())
        # A folder of files gives the folder; dropping start_here removes the list.
        (self.store / "t-manual").mkdir(parents=True, exist_ok=True)
        for n in ("a.pdf", "b.pdf"):
            (self.store / "t-manual" / n).write_bytes(PDF)
        del data["items"][1]["start_here"]
        data["items"][0]["start_here"] = 1
        self.manifest.write_text(yaml.safe_dump(data))
        self.run_stage("link")
        maps = json.loads((self.content() / "02-maps" / "start-here.json").read_text())
        self.assertEqual(maps["start_here"][0]["path"], "02-maps/pdf")
        self.assertFalse((self.content() / "03-repair" / "start-here.json").exists())

    def test_link_writes_titles_lists(self):
        # Manifest title/about -> <topic folder>/titles.json, so the laptop's pages show real names instead of
        # file names (DEV A1 2026-12-10, home page idea 4).
        self.items[1]["title"] = "Guide one"
        self.items[1]["about"] = "How to do the first thing."
        self.write_manifest()
        data = yaml.safe_load(self.manifest.read_text())
        data["folders"] = {"medical": "01-medical/", "maps": "02-maps/", "repair": "03-repair/"}
        self.manifest.write_text(yaml.safe_dump(data))
        rc, out = self.run_stage("download", "--quiet")
        rep = json.loads((self.content() / "03-repair" / "titles.json").read_text())
        self.assertEqual(rep, {"titles": {"03-repair/pdf/guide-one.pdf": {"title": "Guide one",
                                                                          "about": "How to do the first thing."}}})
        self.assertFalse((self.content() / "01-medical" / "titles.json").exists())       # no title there
        self.assertIn("  03-repair/titles.json\n", (self.content() / stage.CHECKSUMS).read_text())
        # A folder item: keyed by its folder, and each PDF by its own title where it looks real.
        (self.store / "t-manual").mkdir(parents=True, exist_ok=True)
        for n in ("a.pdf", "b.pdf"):
            (self.store / "t-manual" / n).write_bytes(PDF)
        data["items"][2]["title"] = "Paper maps"
        data["items"][2]["about"] = "Printable maps."
        self.manifest.write_text(yaml.safe_dump(data))
        with mock.patch.object(stage, "pdf_title", lambda path: "Map of Alpha Town" if path.name == "a.pdf" else ""):
            self.run_stage("link")
        maps = json.loads((self.content() / "02-maps" / "titles.json").read_text())
        self.assertEqual(maps["titles"], {"02-maps/pdf": {"title": "Paper maps", "about": "Printable maps."},
                                          "02-maps/pdf/a.pdf": {"title": "Map of Alpha Town", "about": ""}})
        del data["items"][1]["title"]
        self.manifest.write_text(yaml.safe_dump(data))
        self.run_stage("link")
        self.assertFalse((self.content() / "03-repair" / "titles.json").exists())       # title dropped

    def test_pdf_own_title_rule(self):
        good = ("Where There Is No Doctor", "Chapter 3: Bleeding and Wounds", "NJ Camden 2023 Topo Map")
        bad = ("", "Untitled", "Microsoft Word - doc1.docx", "chapter3.pdf", "Layout 1", "x", "Wound",
               "A " * 30)
        for t in good:
            self.assertTrue(stage.good_pdf_title(t), t)
        for t in bad:
            self.assertFalse(stage.good_pdf_title(t), t)

    def test_pdf_names_from_page_order_and_covers(self):
        # DEV A1 2026-12-19: two PDFs of an item with the same Title of their own are not named by it (it names
        # the book, not the chapter); link texts from store.json "labels" name them, in the page's order.
        (self.store / "t-manual" / "sub").mkdir(parents=True, exist_ok=True)
        for n in ("a.pdf", "b.pdf", "sub/c.pdf"):
            (self.store / "t-manual" / n).write_bytes(PDF)
        self.items[2]["title"] = "Paper maps"
        self.write_manifest()
        data = yaml.safe_load(self.manifest.read_text())
        data["folders"] = {"maps": "02-maps/"}
        self.manifest.write_text(yaml.safe_dump(data))
        state = json.loads((self.root / "work" / "store.json").read_text()) if (self.root / "work" / "store.json").is_file() else {}
        state["labels"] = {self.items[2]["id"]: {"titles": {"b.pdf": ["3 Big map", "link"], "a.pdf": ["Download", "link"]},
                                                 "groups": {"sub": "The sub book"},
                                                 "order": ["b.pdf", "a.pdf", "sub/c.pdf"]}}
        (self.root / "work").mkdir(parents=True, exist_ok=True)
        (self.root / "work" / "store.json").write_text(json.dumps(state))
        with mock.patch.object(stage, "pdf_title", lambda path: "Paper Maps Book"), \
                mock.patch.object(stage, "first_page_heading", lambda path: "Map of C" if path.name == "c.pdf" else ""):
            self.run_stage("link")
        maps = json.loads((self.content() / "02-maps" / "titles.json").read_text())["titles"]
        self.assertEqual(maps["02-maps/pdf/b.pdf"], {"title": "Chapter 3: Big map", "about": ""})   # 1 of 3: A to Z
        self.assertNotIn("02-maps/pdf/a.pdf", maps)               # "Download" names nothing; same Title as b
        self.assertEqual(maps["02-maps/pdf/sub/c.pdf"]["title"], "Map of C")      # its first page's heading
        self.assertEqual(maps["02-maps/pdf/sub"], {"title": "The sub book", "about": ""})

    def test_chapter_titles_and_link_texts(self):
        self.assertEqual(stage.chapter_title("3 A woman's body  in pregnancy"), "Chapter 3: A woman's body in pregnancy")
        self.assertEqual(stage.chapter_title("Chapeter 11: survivors"), "Chapter 11: Survivors")
        self.assertEqual(stage.chapter_title("Chapter 6.1: sexually transmitted diseases"),
                         "Chapter 6.1: Sexually transmitted diseases")
        self.assertEqual(stage.chapter_title("Medicines (green pages)"), "Medicines (green pages)")
        self.assertEqual(stage.chapter_title("2015 edition"), "2015 edition")       # a year, not a chapter
        for good in ("Index (yellow pages)", "1 Words to midwives", "Annex I: anatomy"):
            self.assertTrue(stage.good_link_title(good), good)
        for bad in ("", "x", "Download", "PDF", "here", "https://a.org/x.pdf", "en_midw_2026_01.pdf", "12"):
            self.assertFalse(stage.good_link_title(bad), bad)

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdftoppm"), "needs poppler-utils")
    def test_first_page_heading_and_cover_pictures(self):
        pdf = self.tmp / "t" / "01-medical" / "pdf" / "wounds.pdf"
        pdf.parent.mkdir(parents=True)
        pdf.write_bytes(two_size_pdf("Treating Wounds", ["Wash the wound with clean water.", "Cover it."]))
        self.assertEqual(stage.first_page_heading(pdf), "Treating Wounds")
        flat = pdf.with_name("flat.pdf")
        flat.write_bytes(two_size_pdf(None, ["One line of text here.", "Another line of text."]))
        self.assertEqual(stage.first_page_heading(flat), "")                       # nothing stands out
        (pdf.parent / "junk.pdf").write_bytes(PDF)                                   # cannot be drawn
        content, work = self.tmp / "t", self.tmp / "w"
        covers = stage.write_covers(content / "01-medical", content, work)
        self.assertEqual(sorted(covers), ["01-medical/pdf/flat.pdf", "01-medical/pdf/wounds.pdf"])
        pic = content / covers["01-medical/pdf/wounds.pdf"]
        self.assertTrue(pic.read_bytes().startswith(b"\xff\xd8"))                   # a JPEG
        self.assertLess(pic.stat().st_size, 20000)
        self.assertEqual(pic.parent, content / "01-medical" / "covers")
        flat.unlink()                                                                # a gone PDF's picture goes too
        again = stage.write_covers(content / "01-medical", content, work)
        self.assertEqual(sorted(again), ["01-medical/pdf/wounds.pdf"])
        self.assertEqual(len(list((content / "01-medical" / "covers").iterdir())), 1)

    def test_cleanup_keeps_files_another_profile_still_links(self):
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.items[1]["profiles"] = []                        # t-pdf dropped from every profile
        self.write_manifest()
        rc, out = self.run_stage("cleanup", "--delete", profile=None, answer="DELETE")
        self.assertIn("still linked from usb128", out)
        self.assertTrue((self.store / "t-pdf/guide-one.pdf").exists())
        self.run_stage("link")                               # drops the link
        self.assertFalse((self.content() / "03-repair/pdf/guide-one.pdf").exists())
        rc, out = self.run_stage("cleanup", "--delete", profile=None, answer="DELETE")
        self.assertIn("(item is in no profile)", out)
        self.assertFalse((self.store / "t-pdf/guide-one.pdf").exists())

    def test_bad_checksum_rejected(self):
        name = "fake_en_all_2026-10.zim.sha256"
        (self.www / "zim/other" / name).write_text("0" * 64 + "  x\n")
        rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 1)
        self.assertIn("checksum mismatch", out)
        self.assertIn("file URL: http://127.0.0.1:", out)            # what was fetched, and both hashes
        self.assertIn("/zim/other/fake_en_all_2026-10.zim", out)
        self.assertIn(f"expected sha256: {'0' * 64}", out)
        self.assertIn(f"actual sha256:   {sha(ZIM_NEW)} ({len(ZIM_NEW):,} bytes", out)
        self.assertFalse((self.store / "t-zim/fake_en_all_2026-10.zim").exists())

    def test_web_page_instead_of_pdf_rejected(self):
        self.items[3]["profiles"] = ["usb128"]
        self.write_manifest()
        rc, out = self.run_stage("download", "--quiet", "--only", "t-big")
        self.assertEqual(rc, 1)
        self.assertIn("did not return a PDF", out)

    def test_refuses_without_free_space(self):
        rc, out = self.run_stage("download", "--quiet", "--reserve-gb", "1000000")
        self.assertEqual(rc, 2)
        self.assertFalse(self.root.exists())
        rc, out = self.run_stage("plan", "--reserve-gb", "1000000")
        self.assertIn("A real run would stop here", out)

    def test_manual_items_link_and_warnings(self):
        rc, out = self.run_stage("manual")
        self.assertEqual(rc, 0)
        self.assertIn("t-manual", out)
        self.assertIn("save the PDFs from the page", out)
        self.assertIn(str(self.store / "t-manual"), out)
        saved = self.store / "t-manual" / "sub" / "quad.pdf"
        saved.parent.mkdir(parents=True)
        saved.write_bytes(PDF)
        rc, out = self.run_stage("link")
        self.assert_link(self.content() / "02-maps/pdf/sub/quad.pdf", saved)
        self.assertIn("02-maps/pdf/sub/quad.pdf", (self.content() / "CHECKSUMS.sha256").read_text())
        self.assertIn("t-zim", out)                          # not downloaded yet: listed
        # a real file where a link belongs, and a broken link, are both reported
        (self.content() / "02-maps/pdf/sub/quad.pdf").unlink()
        (self.content() / "02-maps/pdf/sub/quad.pdf").write_bytes(PDF)
        os.symlink("../nowhere.pdf", self.content() / "02-maps/pdf/broken.pdf")
        rc, out = self.run_stage("checksums")
        self.assertEqual(rc, 1)
        self.assertIn("broken link", out)
        rc, out = self.run_stage("link")
        self.assertEqual(rc, 1)
        self.assertIn("is a real file in the staging folder", out)
        self.assertFalse((self.content() / "02-maps/pdf/broken.pdf").is_symlink())   # stale link removed

    @unittest.skipUnless(shutil.which("rsync"), "rsync not installed")
    def test_rsync_copy_links_gives_real_files(self):
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        drive = self.tmp / "drive"
        drive.mkdir()
        cmd = stage.RSYNC.split() + [f"{self.content()}/", f"{drive}/"]
        subprocess.run(cmd, check=True, capture_output=True)
        copied = drive / "01-medical" / "fake_en_all_2026-10.zim"
        self.assertFalse(copied.is_symlink())
        for top in ("PERMISSIONS.txt", "START-HERE.pdf", "CHECKSUMS.sha256"):   # top-level real files
            self.assertTrue((drive / top).is_file(), f"{top} did not reach the drive")
        self.assertTrue((drive / "PERMISSIONS.txt").read_text().startswith(stage.PERMISSIONS_TITLE))
        self.assertEqual(copied.read_bytes(), ZIM_NEW)
        rc, out = self.run_stage("verify", str(drive), profile=None)
        self.assertEqual(rc, 0, out)

    def test_usb_prints_commands_only(self):
        rc, out = self.run_stage("usb", "--mount", str(self.tmp / "not-mounted"))
        self.assertEqual(rc, 0)
        self.assertIn("rsync -rtvL --delete --modify-window=1", out)
        self.assertIn(str(self.content()), out)
        self.assertIn("32 GB", out)
        self.assertFalse((self.tmp / "not-mounted").exists())

    def test_usb_warns_when_staging_lacks_permissions(self):
        # DEV's first real stick (2026-12-06) lacked PERMISSIONS.txt: its staging folder was older than
        # `link` writing it. `usb` must say so before the copy commands.
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        rc, out = self.run_stage("usb", "--mount", str(self.tmp / "not-mounted"))
        self.assertNotIn("WARNING: the staging folder", out)
        (self.content() / "PERMISSIONS.txt").unlink()
        rc, out = self.run_stage("usb", "--mount", str(self.tmp / "not-mounted"))
        self.assertEqual(rc, 0)
        self.assertIn("has no PERMISSIONS.txt", out)
        self.assertIn("link --profile", out)
        self.assertLess(out.index("has no PERMISSIONS.txt"), out.index("rsync -rtvL"))

    def test_usb_warns_about_empty_mount_folder(self):
        # A leftover folder with no drive mounted on it must not look like the USB.
        folder = self.tmp / "EMERGENCY"
        folder.mkdir()
        rc, out = self.run_stage("usb", "--mount", str(folder))
        self.assertEqual(rc, 0)
        self.assertIn("no drive is mounted there", out)
        self.assertNotIn("Mounted at", out)

    def make_old_staging(self):
        """An old single staging folder, as the previous stage.py left it."""
        old = self.tmp / "old-staging"
        c = old / "info_partition"
        files = {"01-medical/fake_en_all_2026-10.zim": ZIM_NEW,
                 "01-medical/fake_en_all_2026-04.zim": ZIM_OLD,      # older build, no state record
                 "03-repair/pdf/guide-one.pdf": PDF,
                 "02-maps/pdf/quad.pdf": PDF + b"manual",           # fetched by hand
                 "05-wikipedia/unknown.zim": b"not in the manifest",
                 "START-HERE.pdf": PDF}
        for rel, body in files.items():
            (c / rel).parent.mkdir(parents=True, exist_ok=True)
            (c / rel).write_bytes(body)
        (c / "CHECKSUMS.sha256").write_text("".join(f"{sha(b)}  {r}\n" for r, b in sorted(files.items())))
        rel = "01-medical/fake_en_all_2026-10.zim"
        state = {"items": {"t-zim": {"files": {rel: {"url": "http://x/zim", "sha256": sha(ZIM_NEW),
                                                     "checked_against": "published .sha256"}}}},
                 "hashes": {}}
        (old / "work" / "partial").mkdir(parents=True)
        (old / "work" / "state.json").write_text(json.dumps(state))
        (old / "work" / "partial" / "fake_en_allx_2027-01.zim.part").write_bytes(b"x")
        return old, files

    def test_migrate_dry_run_then_move_then_rerun(self):
        old, _ = self.make_old_staging()
        c = old / "info_partition"
        ino = (c / "01-medical/fake_en_all_2026-10.zim").stat().st_ino
        rc, out = self.run_stage("migrate", "--from", str(old), profile=None)
        self.assertEqual(rc, 0, out)
        self.assertIn("Dry run: nothing was moved", out)
        self.assertIn("01-medical/fake_en_all_2026-10.zim  ->  downloads/t-zim/fake_en_all_2026-10.zim", out)
        self.assertIn("02-maps/pdf/quad.pdf  ->  downloads/t-manual/quad.pdf", out)
        self.assertIn("left  05-wikipedia/unknown.zim", out)
        self.assertIn("left  START-HERE.pdf", out)
        self.assertFalse(self.store.exists())
        self.assertTrue((c / "01-medical/fake_en_all_2026-10.zim").exists())

        rc, out = self.run_stage("migrate", "--from", str(old), "--yes", profile=None)
        self.assertEqual(rc, 0, out)
        moved = self.store / "t-zim" / "fake_en_all_2026-10.zim"
        self.assertEqual(moved.stat().st_ino, ino)             # moved, not copied
        self.assertFalse((c / "01-medical/fake_en_all_2026-10.zim").exists())
        self.assertTrue((self.store / "t-zim/fake_en_all_2026-04.zim").exists())
        self.assertTrue((self.store / "t-pdf/guide-one.pdf").exists())
        self.assertTrue((self.store / "t-manual/quad.pdf").exists())
        self.assertTrue((c / "05-wikipedia/unknown.zim").exists())   # left where it was
        state = json.loads((self.root / "work" / "store.json").read_text())
        self.assertEqual(state["files"]["t-zim/fake_en_all_2026-10.zim"]["checked_against"],
                         "published .sha256")

        rc, out = self.run_stage("migrate", "--from", str(old), "--yes", profile=None)   # safe to re-run
        self.assertEqual(rc, 0, out)
        self.assertIn("0 files (0.0 MB)", out)

        # the store now builds the staging folder offline, without downloading anything
        rc, out = self.run_stage("link")
        self.assert_link(self.content() / "01-medical/fake_en_all_2026-10.zim", moved)
        self.assert_link(self.content() / "02-maps/pdf/quad.pdf", self.store / "t-manual/quad.pdf")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertIn("Still to download: 0.0 MB", out)
        self.assertIn("downloads/t-zim/fake_en_all_2026-04.zim  (older build)",
                      self.run_stage("cleanup", profile=None)[1])

    def test_migrate_leaves_damaged_and_ambiguous_files(self):
        old, _ = self.make_old_staging()
        c = old / "info_partition"
        (c / "03-repair/pdf/guide-one.pdf").write_bytes(b"%PDF damaged")
        self.items.append(dict(self.items[2], id="t-manual-2"))  # second hand-fetched item in 02-maps/pdf/
        self.write_manifest()
        rc, out = self.run_stage("migrate", "--from", str(old), "--yes", profile=None)
        self.assertEqual(rc, 1, out)
        self.assertIn("NOT MOVED: checksum does not match", out)
        self.assertTrue((c / "03-repair/pdf/guide-one.pdf").exists())
        self.assertFalse((self.store / "t-pdf/guide-one.pdf").exists())
        self.assertIn("2 hand-fetched items share 02-maps/pdf/", out)
        self.assertTrue((c / "02-maps/pdf/quad.pdf").exists())

    def test_migrate_moves_partial_downloads(self):
        old, _ = self.make_old_staging()
        part = old / "work" / "partial" / "fake_en_all_2026-11.zim.part"
        part.write_bytes(ZIM_NEW[:100])
        rc, out = self.run_stage("migrate", "--from", str(old), "--yes", profile=None)
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.root / "work/partial/t-zim/fake_en_all_2026-11.zim.part").exists())
        self.assertFalse(part.exists())
        self.assertIn("left  (partial) fake_en_allx_2027-01.zim.part", out)

    def test_migrate_in_place(self):
        # The build folder may be the old staging folder itself: old and new files do not collide.
        old, _ = self.make_old_staging()
        self.root = old
        rc, out = self.run_stage("migrate", "--from", str(old), "--yes", profile=None)
        self.assertEqual(rc, 0, out)
        self.assertTrue((old / "downloads/t-zim/fake_en_all_2026-10.zim").exists())
        self.assertTrue((old / "work/state.json").exists())    # the old state is left alone
        rc, out = self.run_stage("link")
        self.assert_link(self.content() / "01-medical/fake_en_all_2026-10.zim",
                         old / "downloads/t-zim/fake_en_all_2026-10.zim")

    def test_migrate_refuses_folder_inside_the_store(self):
        (self.store / "x" / "info_partition").mkdir(parents=True)
        rc, out = self.run_stage("migrate", "--from", str(self.store / "x"), profile=None)
        self.assertEqual(rc, 1)

    def test_plan_is_the_same_with_one_or_many_jobs(self):
        def plan(jobs):
            rc, out = self.run_stage("plan", "--jobs", jobs, profile="usb256")
            self.assertEqual(rc, 0, out)
            self.assertIn(f"({jobs} at a time)", out)
            return out.replace(f"({jobs} at a time)", "")
        self.assertEqual(plan("1"), plan("4"))

    def test_kiwix_listing_fetched_once_per_run(self):
        # many Kiwix items live in one folder; its listing is read once per run, not once per item
        extra = dict(self.items[0], id="t-zim2", dest="05-wikipedia/")
        self.items.append(extra)
        self.write_manifest()
        RangeHandler.requests.clear()
        rc, out = self.run_stage("plan", "--jobs", "4")
        self.assertEqual(rc, 0, out)
        self.assertEqual(RangeHandler.requests.count("/zim/other/"), 1, RangeHandler.requests)
        self.assertIn("t-zim2", out)
        rc, out = self.run_stage("plan", "--jobs", "4")                  # the next run reads it again
        self.assertEqual(RangeHandler.requests.count("/zim/other/"), 2, RangeHandler.requests)

    def add_pdf_items(self, count, missing=()):
        """`count` more PDF items on the test site (numbers in `missing` are not on the server)."""
        base = self.items[1]["url"].rsplit("/", 1)[0]
        for n in range(count):
            body = PDF + b"%" + str(n).encode() * 70000             # two 64 kB blocks: slow with delay
            if n not in missing:
                (self.www / "docs" / f"many-{n}.pdf").write_bytes(body)
            self.items.append({"id": f"t-many-{n}", "category": "repair", "name": f"PDF {n}", "tier": "must",
                               "profiles": ["usb128"], "format": "PDF", "url": f"{base}/many-{n}.pdf",
                               "file_name": f"many-{n}.pdf", "latest_rule": {"type": "fixed"},
                               "size_mb": 0.14, "dest": "03-repair/pdf/", "viewer": "pdf-shelf",
                               "sha256": ""})
        self.write_manifest()

    def test_parallel_downloads_two_at_a_time_from_one_site(self):
        # DEV 2026-12-13: files download side by side (one at a time before: at most 1 request at once),
        # never more than fetch.LIMITS.per_host (2) from one site however big --jobs is
        self.add_pdf_items(6)
        RangeHandler.delay = 0.2
        rc, out = self.run_stage("download", "--quiet", "--jobs", "8")
        self.assertEqual(rc, 0, out)
        self.assertEqual(RangeHandler.busy[1], 2, out)
        self.assertIn("up to 8 at once", out)
        for n in range(6):
            self.assertEqual(out.count(f"t-many-{n}: many-{n}.pdf ("), 1, out)
            self.assert_link(self.content() / f"03-repair/pdf/many-{n}.pdf", self.store / f"t-many-{n}/many-{n}.pdf")
        # each file's lines stay together under its own heading
        blocks = re.findall(r"\[\d+/\d+ done\] (\S+): \S+ \([^)]*\)\n((?:  .*\n)+)", out)
        self.assertEqual(len(blocks), 8, out)                                  # t-zim, t-pdf and the six
        self.assertTrue(all("checksum" in text for _, text in blocks), blocks)
        files = json.loads((self.root / "work" / "store.json").read_text())["files"]
        self.assertTrue(all(f"t-many-{n}/many-{n}.pdf" in files for n in range(6)), files)

    def test_progress_log_shows_each_file_and_what_still_runs(self):
        """DEV 2026-12-14: a run that looked stuck after "[866/867 done]" (the last file printed nothing while it
        ran). The progress log names each file as it starts and ends, and every HEARTBEAT seconds what is still
        running, with its phase, bytes and percent."""
        self.add_pdf_items(3)
        RangeHandler.delay = 0.6
        log = self.root / "progress.log"
        with mock.patch.dict(os.environ, {"INFO_PREPPER_PROGRESS_LOG": str(log)}), \
                mock.patch.object(stage.progress_log, "HEARTBEAT", 0.25):
            rc, out = self.run_stage("download", "--quiet", "--jobs", "4")
        self.assertEqual(rc, 0, out)
        text = log.read_text()
        self.assertRegex(text, r"(?m)^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \+ *\d+:\d\d stage\.py +stage\.py .*download")
        self.assertIn("downloads: 5 files", text)
        for n in range(3):
            self.assertRegex(text, rf"start \d/5 t-many-{n}/many-{n}\.pdf .*: to download")
            self.assertRegex(text, rf"done  \d/5 \(\d of 5 finished\) t-many-{n}/many-{n}\.pdf: .*checksum")
        self.assertRegex(text, r"downloads: \d of 5 files done, .*%\); still running \d:")
        self.assertRegex(text, r"t-many-\d/many-\d\.pdf: downloading into work/partial/.*so far")
        rc, out = self.run_stage("download", "--quiet", "--jobs", "4")        # no variable: nothing written
        self.assertEqual(text, log.read_text())

    def test_progress_log_counts_a_built_file_by_its_work_folder(self):
        """DEV 2026-12-15: Khan Academy showed "0 B of 19.60 GB ... NO NEW BYTES" for 3 hours: kolibri2zim fills
        work/kolibri/ and the .part file comes only at the end. A job with `watch` is reported by that folder."""
        base = self.items[1]["url"].rsplit("/", 1)[0]
        self.items.append({"id": "t-built", "category": "wikipedia", "name": "Built", "tier": "nice",
                           "profiles": ["usb128"], "format": "ZIM", "url": f"{base}/x",
                           "latest_rule": {"type": "fetch", "files": [{"get": f"{base}/built.zim"}]},
                           "size_mb": 0.3, "dest": "05-wikipedia/", "viewer": "kiwix", "sha256": ""})
        self.add_pdf_items(1)                             # two files: the parallel path, with its heartbeat
        watch = self.root / "work" / "kolibri"

        def make(part, quiet):
            (watch / "build").mkdir(parents=True, exist_ok=True)
            for n in range(4):                            # files land in the work folder while it runs
                (watch / "build" / f"v{n}.mp4").write_bytes(b"v" * 100_000)
                time.sleep(0.3)
            Path(part).write_bytes(b"ZIM\x04built")

        def jobs(entry, net, store):
            job = stage.fetch.Job("built.zim", make, url=entry["get"], size=300_000)
            job.watch = watch
            return [job]
        log = self.root / "progress.log"
        with mock.patch.dict(os.environ, {"INFO_PREPPER_PROGRESS_LOG": str(log)}), \
                mock.patch.object(stage.progress_log, "HEARTBEAT", 0.25), \
                mock.patch.object(stage.fetch, "entry_jobs", jobs):
            rc, out = self.run_stage("download", "--quiet", "--jobs", "4", "--only", "t-built,t-many-0")
        self.assertEqual(rc, 0, out)
        text = log.read_text()
        self.assertIn(f"t-built/built.zim: building in {watch}", text)
        self.assertRegex(text, r"t-built/built\.zim: building in .*so far, (?!0 B)[\d.]+ [kM]B of ")
        self.assertNotIn("downloading into work/partial/built.zim", text)

    def test_jobs_1_downloads_one_at_a_time(self):
        self.add_pdf_items(3)
        RangeHandler.delay = 0.05
        rc, out = self.run_stage("download", "--quiet", "--jobs", "1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(RangeHandler.busy[1], 1, out)
        self.assertIn("[5/5] t-many-2: many-2.pdf", out)                        # the old numbered list

    def test_parallel_download_failure_is_listed_and_the_rest_kept(self):
        self.add_pdf_items(4, missing={1})
        rc, out = self.run_stage("download", "--quiet", "--jobs", "4")
        self.assertEqual(rc, 1, out)
        self.assertIn("1 item(s) failed. Run the same command again to retry:\n  t-many-1:", out)
        # DEV 2026-12-15: the hints are whole commands to copy and paste, not "`download` again"
        root = re.escape(str(stage.Layout(self.root).root))
        self.assertRegex(out, r"t-many-1 +download failed; run `python3 \S+/content/stage\.py --root " + root
                         + r" download --profile \w+` again .*`python3 \S+/content/stage\.py --root " + root
                         + r" guide --profile \w+`")
        self.assertRegex(out, r"If a site keeps refusing, `python3 \S+/content/stage\.py --root " + root
                         + r" guide --profile \w+` shows how")
        for n in (0, 2, 3):
            self.assertTrue((self.store / f"t-many-{n}" / f"many-{n}.pdf").is_file(), out)
        state = json.loads((self.root / "work" / "store.json").read_text())
        self.assertEqual(list(state["failed"]), ["t-many-1"])

    def test_jobs_must_be_positive(self):
        rc, _ = self.run_stage("plan", "--jobs", "0")
        self.assertEqual(rc, 2)

    def test_real_manifest_parses(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        for profile in ("usb64", "usb128", "usb256"):
            items = stage.select_items(data, profile, None)
            auto = [it for it in items if stage.is_auto(it)]
            self.assertTrue(auto, profile)
            for it in auto:
                if it["latest_rule"]["type"] == "fixed":
                    self.assertTrue(stage.resolve_fixed(it))
        ids = [it["id"] for it in data["items"]]
        self.assertEqual(len(ids), len(set(ids)))             # store folders are named by id

    # ---- split downloads of big files (aria2c, falling back to curl) ---------------------------

    BIG = bytes(range(256)) * 32000      # 8,192,000 bytes: "big" once the split threshold is 1 MB

    def add_big_build(self):
        """A newer Kiwix build of t-zim that counts as big (threshold lowered to 1 MB), and its paths."""
        name = "fake_en_all_2026-11.zim"
        kiwix = self.www / "zim" / "other"
        (kiwix / name).write_bytes(self.BIG)
        (kiwix / (name + ".sha256")).write_text(f"{sha(self.BIG)}  {name}\n")
        part = self.root / "work" / "partial" / "t-zim" / (name + ".part")
        return f"/zim/other/{name}", part, self.store / "t-zim" / name

    def split_ranges(self, path):
        """Range requests for path that ask for a piece with an end (curl only asks for "N-")."""
        return [r for p, r in RangeHandler.ranges if p == path and r and re.fullmatch(r"bytes=\d+-\d+", r)]

    @staticmethod
    def make_control(part, piece, total, done):
        """Write an aria2c control file (version 1) saying which pieces of part have landed."""
        bits = bytearray(-(-len(done) // 8))
        for i, d in enumerate(done):
            if d:
                bits[i // 8] |= 0x80 >> (i % 8)
        body = (b"\x00\x01" + b"\x00" * 4 + struct.pack(">I", 0) + struct.pack(">IQQ", piece, total, 0)
                + struct.pack(">I", len(bits)) + bytes(bits) + struct.pack(">I", 0))
        stage.aria2_control(part).write_bytes(body)

    @unittest.skipUnless(shutil.which("aria2c"), "aria2c not installed (apt install aria2)")
    def test_big_file_comes_in_pieces_and_is_verified(self):
        path, part, target = self.add_big_build()
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 1_000_000):
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertIn("split download: 4 connections", out)
        self.assertEqual(target.read_bytes(), self.BIG)
        self.assertIn("checksum OK", out)
        self.assertGreaterEqual(len(self.split_ranges(path)), 2, RangeHandler.ranges)
        self.assertFalse(part.exists() or stage.aria2_control(part).exists())

    @unittest.skipUnless(shutil.which("aria2c"), "aria2c not installed (apt install aria2)")
    def test_split_download_ignores_metalink_answer(self):
        """download.kiwix.org answers aria2c's default Accept header with a Metalink file: aria2c saved
        that as the .part (checksum mismatch every time) and the real ZIM next to it under its own name
        (DEV's Wikivoyage report, 2026-12-13)."""
        RangeHandler.metalink = True
        path, part, target = self.add_big_build()
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 1_000_000):
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertIn("split download: 4 connections", out)
        self.assertEqual(target.read_bytes(), self.BIG)
        self.assertGreaterEqual(len(self.split_ranges(path)), 2, RangeHandler.ranges)
        self.assertEqual(sorted(p.name for p in part.parent.iterdir()) if part.parent.exists() else [], [])

    def test_small_file_and_connections_1_use_curl(self):
        path, part, target = self.add_big_build()
        rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")      # 3 MB is under 1 GB
        self.assertEqual(rc, 0, out)
        self.assertNotIn("split download", out)
        self.assertEqual(self.split_ranges(path), [])
        target.unlink()
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 1_000_000):
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim", "--connections", "1")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("split download", out)
        self.assertEqual(self.split_ranges(path), [])

    def test_without_aria2c_big_file_uses_curl(self):
        path, part, target = self.add_big_build()
        real_which = shutil.which
        no_aria = lambda cmd, *a, **k: None if cmd == "aria2c" else real_which(cmd, *a, **k)  # noqa: E731
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 1_000_000), mock.patch.object(stage.shutil, "which", no_aria):
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertIn("aria2c is not installed", out)
        self.assertEqual(target.read_bytes(), self.BIG)
        self.assertEqual(self.split_ranges(path), [])

    def test_failed_split_download_falls_back_to_curl_keeping_the_start(self):
        """aria2c fails with pieces 0 and 2 landed and piece 1 missing: curl must resume after piece 0
        only (piece 2's bytes are dropped), and the result must match the published checksum."""
        path, part, target = self.add_big_build()
        piece = 1_048_576
        fake = self.tmp / "bin"
        fake.mkdir()
        script = fake / "aria2c"
        script.write_text(f"""#!{sys.executable}
import struct, sys
from pathlib import Path
args = sys.argv[1:]
d, o = args[args.index("--dir") + 1], args[args.index("--out") + 1]
part = Path(d) / o
part.parent.mkdir(parents=True, exist_ok=True)
data = bytearray(Path({str(self.www / 'zim/other/fake_en_all_2026-11.zim')!r}).read_bytes())
landed = bytearray(len(data))
landed[0:{piece}] = data[0:{piece}]
landed[{2 * piece}:{3 * piece}] = b"x" * {piece}      # damaged, but the control file says landed
part.write_bytes(bytes(landed))
bits = bytes([0b10100000])
ctl = Path(str(part) + ".aria2")
ctl.write_bytes(b"\\x00\\x01" + b"\\x00" * 4 + struct.pack(">I", 0) + struct.pack(">IQQ", {piece}, len(data), 0)
                + struct.pack(">I", 1) + bits + struct.pack(">I", 0))
sys.exit(6)
""")
        script.chmod(0o755)
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 1_000_000), \
                mock.patch.dict(os.environ, {"PATH": f"{fake}:{os.environ['PATH']}"}):
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertIn("split download failed (aria2c exit 6)", out)
        self.assertIn(f"from {stage.gb(piece)}", out)
        self.assertEqual(target.read_bytes(), self.BIG)
        self.assertIn((path, f"bytes={piece}-"), RangeHandler.ranges)

    def test_split_partial_is_not_mistaken_for_complete(self):
        """A split download's file can already have its full size while pieces are missing; the plan must
        count only landed pieces, and the download must not skip it as complete."""
        path, part, target = self.add_big_build()
        part.parent.mkdir(parents=True)
        part.write_bytes(self.BIG[:1_048_576] + b"\0" * (len(self.BIG) - 1_048_576))
        self.make_control(part, 1_048_576, len(self.BIG), [True] + [False] * 7)
        self.assertEqual(stage.partial_bytes(part), 1_048_576)
        rc, out = self.run_stage("plan", "--only", "t-zim")
        self.assertIn(f"resume at {stage.gb(1_048_576)}", out)
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 10 * stage.GB):        # curl resumes it
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("partial file is complete", out)
        self.assertIn("resuming an earlier split download", out)
        self.assertEqual(target.read_bytes(), self.BIG)

    @unittest.skipUnless(shutil.which("aria2c"), "aria2c not installed (apt install aria2)")
    def test_interrupted_split_download_resumes(self):
        """Ctrl+C in the middle of a split download, then the same command again: it resumes from the
        landed pieces (fewer bytes asked for than the file holds) and the file is correct."""
        path, part, target = self.add_big_build()
        RangeHandler.delay = 0.1                  # about 650 kB/s per connection: about 3 s in all
        env = dict(os.environ, INFO_PREPPER_SPLIT_MIN_BYTES="1000000")
        cmd = [sys.executable, str(REPO / "content" / "stage.py"), "--manifest", str(self.manifest),
               "--root", str(self.root), "download", "--profile", "usb128", "--only", "t-zim", "--quiet"]
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True)
        deadline = time.time() + 30
        while time.time() < deadline and not stage.aria2_control(part).exists():
            time.sleep(0.05)
        time.sleep(2.0)                           # some pieces landed, not all
        os.killpg(proc.pid, signal.SIGINT)        # what Ctrl+C in a terminal does
        out = proc.communicate(timeout=30)[0].decode()
        self.assertNotEqual(proc.returncode, 0, out)
        self.assertTrue(stage.aria2_control(part).exists(), out)
        self.assertFalse(target.exists())
        self.assertLess(stage.partial_bytes(part), len(self.BIG))

        RangeHandler.delay = 0.0
        RangeHandler.ranges.clear()
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 1_000_000):
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertEqual(target.read_bytes(), self.BIG)
        asked = 0
        for p, r in RangeHandler.ranges:
            if p == path and r:
                a, b = r[len("bytes="):].split("-")
                asked += (int(b) if b else len(self.BIG) - 1) - int(a) + 1
        self.assertLess(asked, len(self.BIG), RangeHandler.ranges)

    def test_aria2_control_file_parsing(self):
        part = self.tmp / "x.part"
        self.make_control(part, 1000, 2500, [True, False, True])
        self.assertEqual(stage.aria2_pieces(stage.aria2_control(part)), (1000, 2500, [True, False, True]))
        self.assertEqual(stage.partial_bytes(part), 2000)
        stage.aria2_control(part).write_bytes(b"\x00\x01garbage")
        self.assertIsNone(stage.aria2_pieces(stage.aria2_control(part)))
        self.assertEqual(stage.partial_bytes(part), 0)       # unreadable: count nothing as landed


    def test_partial_file_past_its_size_is_thrown_away_and_downloaded_again(self):
        """DEV 2026-12-14: the iFixit .part was 5.77 GB of 4.26 GB (an earlier run's curl appending to it too).
        A partial file bigger than the site's size is deleted and the file downloaded from the start."""
        path, part, target = self.add_big_build()
        part.parent.mkdir(parents=True)
        part.write_bytes(self.BIG + self.BIG[:500_000])          # more bytes than the whole file
        with mock.patch.object(stage, "SPLIT_MIN_BYTES", 10 * stage.GB):
            rc, out = self.run_stage("download", "--quiet", "--only", "t-zim")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"more than the file's {len(self.BIG):,}: throwing it away", out)
        self.assertEqual(target.read_bytes(), self.BIG)
        self.assertFalse(part.with_name(part.name + ".lock").exists())    # no lock file left once done

    def fake_curl_that_never_stops(self):
        """A curl that appends to its -o file forever (what two writers on one file look like)."""
        fake = self.tmp / "bin"
        fake.mkdir(exist_ok=True)
        script = fake / "curl"
        script.write_text(f"""#!{sys.executable}
import sys, time
args = sys.argv[1:]
if "-I" in args or "-sIL" in args:
    sys.exit(1)
out = args[args.index("-o") + 1]
while True:
    with open(out, "ab") as f:
        f.write(b"x" * 200_000)
    time.sleep(0.05)
""")
        script.chmod(0o755)
        return fake

    def test_download_that_grows_past_its_size_is_stopped_twice_then_fails(self):
        part = self.tmp / "p" / "big.zim.part"
        fake = self.fake_curl_that_never_stops()
        with mock.patch.object(stage, "WATCH_EVERY", 0.1), \
                mock.patch.dict(os.environ, {"PATH": f"{fake}:{os.environ['PATH']}"}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            start = time.monotonic()
            rc = stage.download_file("http://127.0.0.1:9/big.zim", part, True, size=1_000_000)
        self.assertEqual(rc, stage.OVERSIZE, out.getvalue())
        self.assertLess(time.monotonic() - start, 20)
        self.assertIn("throwing it away", out.getvalue())
        self.assertIn("went past its size (1,000,000 bytes) again", out.getvalue())
        self.assertEqual(stage.CHILDREN, set())                   # the fake curl was stopped

    def test_a_second_writer_on_the_same_partial_file_is_refused(self):
        part = self.tmp / "p" / "big.zim.part"
        fd = stage.lock_partial(part)                             # an earlier run's download still writing
        try:
            with self.assertRaises(stage.Busy) as e:
                stage.download_file("http://127.0.0.1:9/big.zim", part, True, size=1_000_000)
            self.assertIn("podman ps", str(e.exception))
        finally:
            os.close(fd)
        os.close(stage.lock_partial(part))                       # free again once the first one is gone

    def test_lock_stays_held_while_the_downloader_lives(self):
        """The lock is handed to curl: if stage.py dies, its curl still holds it, so a new run cannot write too."""
        part = self.tmp / "p" / "big.zim.part"
        fd = stage.lock_partial(part)
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], pass_fds=(fd,))
        try:
            os.close(fd)                                          # this program is "gone"
            with self.assertRaises(stage.Busy):
                stage.lock_partial(part)
        finally:
            proc.kill()
            proc.wait()
        os.close(stage.lock_partial(part))

    def test_stop_children_ends_running_downloads(self):
        """Ctrl+C in the rootless container reaches only stage.py: it must stop its curl itself."""
        part = self.tmp / "p" / "big.zim.part"
        fake = self.fake_curl_that_never_stops()
        result = {}
        with mock.patch.dict(os.environ, {"PATH": f"{fake}:{os.environ['PATH']}"}), \
                contextlib.redirect_stdout(io.StringIO()):
            t = threading.Thread(target=lambda: result.setdefault(
                "rc", stage.download_file("http://127.0.0.1:9/big.zim", part, True, size=None)))
            t.start()
            deadline = time.monotonic() + 10
            while not stage.CHILDREN and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(stage.CHILDREN)
            stage.stop_children()
            t.join(timeout=20)
        self.assertFalse(t.is_alive())
        self.assertNotEqual(result.get("rc"), 0)
        self.assertEqual(stage.CHILDREN, set())

class LimitsTest(unittest.TestCase):
    """fetch.Limits: never more than per_host requests to one site, or `printers` Chrome copies, at once."""

    def busiest(self, slot_for, tasks):
        lock, now, peak = threading.Lock(), [0], [0]

        def work(task):
            with slot_for(task):
                with lock:
                    now[0] += 1
                    peak[0] = max(peak[0], now[0])
                time.sleep(0.05)
                with lock:
                    now[0] -= 1
        list(stage.run_parallel(work, tasks, 8))
        return peak[0]

    def test_two_per_site(self):
        lim = stage.fetch.Limits(per_host=2, printers=2)
        self.assertEqual(self.busiest(lim.host, ["https://one.example/a"] * 8), 2)
        mixed = ["https://one.example/a", "https://Two.example/b", "http://three.example/c"] * 3
        self.assertGreater(self.busiest(lim.host, mixed), 2)          # other sites go on meanwhile

    def test_split_download_has_its_site_to_itself(self):
        # DEV A2 2026-12-13: a split download (whole=True) runs alone on its site; other sites go on
        lim = stage.fetch.Limits(per_host=2, printers=2)
        lock, now, seen = threading.Lock(), {}, []

        def work(task):
            url, whole = task[1]
            with lim.host(url, whole=whole):
                with lock:
                    now[task] = now.get(task, 0) + 1
                    seen.append(dict(now))
                time.sleep(0.03)
                with lock:
                    now[task] -= 1
        site = "https://kiwix.example/"
        tasks = [(site + "big", True), (site + "a", False), (site + "b", False), (site + "big2", True),
                 (site + "c", False), ("https://other.example/x", False)] * 2
        list(stage.run_parallel(work, list(enumerate(tasks)), 8))
        for snap in seen:
            on_site = [t[1] for t, k in snap.items() if k and t[1][0].startswith(site)]
            self.assertLessEqual(len(on_site), 2, snap)
            if any(whole for _, whole in on_site):
                self.assertEqual(len(on_site), 1, snap)

    def test_same_thread_gets_in_again(self):
        # a download holding its site's slot that retries the way a browser does (polite_download takes
        # the slot again) must not wait for itself; before 2026-12-13 a second take blocked when both were in use
        lim = stage.fetch.Limits(per_host=2, printers=2)
        done = []

        def nested():
            with lim.host("https://one.example/a", whole=True):
                with lim.host("https://one.example/b"):
                    with lim.host("https://one.example/c", whole=True):
                        done.append(True)
        t = threading.Thread(target=nested, daemon=True)
        t.start()
        t.join(5)
        self.assertEqual(done, [True])
        self.assertEqual(lim.used.get("one.example"), 0)

    def test_two_chrome_copies(self):
        lim = stage.fetch.Limits(per_host=2, printers=2)
        self.assertEqual(self.busiest(lambda _: lim.printer(), range(8)), 2)

    def test_default_jobs_is_every_core(self):
        # DEV 2026-12-13: all cores (half before), so 8 cores -> 8, not 4
        self.assertEqual([stage.default_jobs(c) for c in (1, 2, 3, 8, 16)], [1, 2, 3, 8, 16])
        self.assertEqual(stage.default_jobs(0), 1)
        with mock.patch.object(stage.os, "cpu_count", return_value=None):  # unknown: one at a time
            self.assertEqual(stage.default_jobs(), 1)
        with mock.patch.object(stage.os, "cpu_count", return_value=12):
            self.assertEqual(stage.default_jobs(), 12)

    def test_run_parallel_reports_errors_and_keeps_going(self):
        def work(n):
            if n == 3:
                raise RuntimeError("boom")
            return n * 10
        for jobs in (1, 4):
            got = sorted((n, r, str(e) if e else None) for n, r, e in stage.run_parallel(work, range(6), jobs))
            self.assertEqual(got, [(0, 0, None), (1, 10, None), (2, 20, None), (3, None, "boom"),
                                   (4, 40, None), (5, 50, None)])


class ConfigFallbackTest(unittest.TestCase):
    """The build folder: --root, then INFO_PREPPER_ROOT, then make-stick.py's saved config (DEV A1 2026-12-10)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="stage-config-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.manifest = self.tmp / "manifest.yaml"
        self.manifest.write_text(yaml.safe_dump({"profiles": {"usb128": {"usb_gb": 128, "info_partition_gb": 96,
                                                                         "usable_gb": 93}}, "items": []}))
        env = {"XDG_CONFIG_HOME": str(self.tmp / "config"), "HOME": str(self.tmp / "home")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("INFO_PREPPER_ROOT", None)
        self.saved = self.tmp / "saved-root"

    def save(self, text):
        f = self.tmp / "config" / "emergency-info" / "config"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def run_stage(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = stage.main(["--manifest", str(self.manifest), *args, "cleanup"])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def test_saved_config_is_used_and_named(self):
        f = self.save(f"# written by make-stick.py\nINFO_PREPPER_ROOT={self.saved}\nINFO_PREPPER_OUT=/x\n")
        rc, _, err = self.run_stage()
        self.assertEqual(rc, 0, err)
        self.assertIn(f"Build folder in use (INFO_PREPPER_ROOT): {self.saved}   (from {f})", err)

    def test_environment_beats_config_and_root_beats_both(self):
        self.save(f"INFO_PREPPER_ROOT={self.saved}\n")
        env_root, arg_root = self.tmp / "env-root", self.tmp / "arg-root"
        with mock.patch.dict(os.environ, {"INFO_PREPPER_ROOT": str(env_root)}):
            _, _, err = self.run_stage()
            self.assertIn(f"{env_root}   (from INFO_PREPPER_ROOT)", err)
            _, _, err = self.run_stage("--root", str(arg_root))
            self.assertIn(f"{arg_root}   (from --root)", err)

    def test_commented_setting_is_ignored_and_nothing_set_is_refused(self):
        f = self.save(f"# INFO_PREPPER_ROOT={self.saved}\n")
        rc, _, err = self.run_stage()
        self.assertEqual(rc, 1)
        self.assertIn("give --root DIR", err)
        self.assertIn(str(f), err)                      # says where the saved setting would be

    def test_under_sudo_reads_the_callers_config(self):
        caller_home = self.tmp / "ed-home"
        f = caller_home / ".config" / "emergency-info" / "config"
        f.parent.mkdir(parents=True)
        f.write_text(f"INFO_PREPPER_ROOT={self.saved}\n")
        os.environ.pop("XDG_CONFIG_HOME")              # sudo drops it
        fake = mock.Mock(pw_dir=str(caller_home))
        with mock.patch.dict(os.environ, {"SUDO_USER": "ed", "HOME": "/root"}), \
                mock.patch("os.geteuid", return_value=0), mock.patch("pwd.getpwnam", return_value=fake):
            self.assertEqual(stage.config_file(), f)
            self.assertEqual(stage.pick_root(None), (str(self.saved), str(f)))



class Peak:
    """Counts how many calls of a wrapped function run at the same time."""

    def __init__(self, func, pause=0.05):
        self.func, self.pause = func, pause
        self.lock, self.now, self.peak = threading.Lock(), 0, 0

    def __call__(self, *args, **kwargs):
        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
        try:
            time.sleep(self.pause)
            return self.func(*args, **kwargs)
        finally:
            with self.lock:
                self.now -= 1


class VerifyProgressLines(unittest.TestCase):
    """verify_folder shows progress against the whole job (DEV 2026-12-15): files and GB done of total with a
    percent, the speed now, time so far and time left; before, only a "hashing X" line per big file."""

    def test_line_counts_finished_and_partly_read_files(self):
        meter = stage.VerifyProgress(10, 10 * 10**9, out=False, every=30)
        meter.start = meter.last_time = 1000.0
        meter.file_done(2 * 10**9)
        meter.file_done(2 * 10**9)
        with mock.patch.dict(stage.HASHED, {1: (10**9, 3 * 10**9)}, clear=True):
            line = meter.line(now=1100.0)            # 5 GB in 100 s: 50 MB/s, 5 GB left: about 100 s
        self.assertEqual(line, "progress: 2 of 10 files, 5.00 GB of 10.00 GB (50%), 50.0 MB/s now, "
                               "1:40 so far, about 1:40 left")
        with mock.patch.dict(stage.HASHED, {1: (2 * 10**9, 3 * 10**9)}, clear=True):
            line = meter.line(now=1110.0)            # 1 GB more in the last 10 s
        self.assertIn("6.00 GB of 10.00 GB (60%), 100.0 MB/s now, 1:50 so far", line)
        self.assertEqual(meter.line(now=1200.0, final=True),
                         "progress: 2 of 10 files, 10.00 GB of 10.00 GB (100%), 50.0 MB/s on average, took 3:20")

    def test_verify_prints_whole_job_lines_and_logs_them(self):
        tmp = Path(tempfile.mkdtemp(prefix="stage-vprog-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        root = tmp / "info_partition"
        root.mkdir()
        lines = []
        for n in range(3):
            data = bytes(1000 * (n + 1))
            (root / f"f{n}.bin").write_bytes(data)
            lines.append(f"{hashlib.sha256(data).hexdigest()}  f{n}.bin\n")
        (root / stage.CHECKSUMS).write_text("".join(lines))
        slow = stage.sha256_file

        def sha(path):
            time.sleep(0.15)
            return slow(path)
        log = tmp / "progress.log"
        out = io.StringIO()
        with mock.patch.object(stage, "VERIFY_EVERY", 0.05), mock.patch.object(stage, "sha256_file", sha), \
                mock.patch.dict(os.environ, {stage.progress_log.ENV: str(log)}), contextlib.redirect_stdout(out):
            self.assertEqual(stage.verify_folder(root, jobs=1), (3, [], []))
        text = out.getvalue()
        self.assertIn("3 files, 6.0 kB to read", text)
        self.assertRegex(text, r"progress: \d of 3 files, [\d.]+ kB of 6.0 kB \(\d+%\), [\d.]+ k?B/s now, "
                               r"0:00 so far")
        self.assertIn("progress: 3 of 3 files, 6.0 kB of 6.0 kB (100%)", text)
        self.assertIn("checksums progress: 3 of 3 files", log.read_text())

    def test_quiet_verify_prints_nothing(self):
        tmp = Path(tempfile.mkdtemp(prefix="stage-vprog-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        (tmp / "a.txt").write_text("a")
        (tmp / stage.CHECKSUMS).write_text(f"{hashlib.sha256(b'a').hexdigest()}  a.txt\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {stage.progress_log.ENV: ""}):
            self.assertEqual(stage.verify_folder(tmp, progress=False), (1, [], []))
        self.assertEqual(out.getvalue(), "")


class ParallelHashing(unittest.TestCase):
    """verify_folder and write_checksums hash several files at once (DEV A1 2026-12-13: every core)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="stage-hash-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "info_partition"
        (self.root / "01-medical").mkdir(parents=True)
        lines = []
        for n in range(8):
            rel = f"01-medical/f{n}.txt"
            data = f"file {n}\n".encode()
            (self.root / rel).write_bytes(data)
            lines.append(f"{hashlib.sha256(data).hexdigest()}  {rel}\n")
        (self.root / stage.CHECKSUMS).write_text("".join(lines))

    def verify(self, jobs):
        peak = Peak(stage.sha256_file)
        with mock.patch.object(stage, "sha256_file", peak):
            count, bad, extra = stage.verify_folder(self.root, progress=False, jobs=jobs)
        return peak.peak, count, bad, extra

    def test_verify_reads_several_files_at_once(self):
        peak, count, bad, extra = self.verify(4)
        self.assertEqual((count, bad, extra), (8, [], []))
        self.assertGreater(peak, 1)            # one at a time before 2026-12-13
        self.assertLessEqual(peak, 4)

    def test_verify_one_at_a_time_with_jobs_1(self):
        self.assertEqual(self.verify(1)[0], 1)

    def test_verify_finds_the_same_problems_in_list_order(self):
        (self.root / "01-medical" / "f2.txt").write_text("damaged")
        (self.root / "01-medical" / "f6.txt").unlink()
        (self.root / "01-medical" / "f5.txt").write_text("damaged too")
        (self.root / "01-medical" / "new.txt").write_text("not listed")
        expect = ["checksum mismatch: 01-medical/f2.txt", "checksum mismatch: 01-medical/f5.txt",
                  "missing: 01-medical/f6.txt"]
        for jobs in (1, 4):
            _, count, bad, extra = self.verify(jobs)
            self.assertEqual((count, bad, extra), (8, expect, ["01-medical/new.txt"]), jobs)

    def test_verify_only_rehashes_the_listed_files(self):
        peak = Peak(stage.sha256_file, pause=0)
        calls = []
        with mock.patch.object(stage, "sha256_file", lambda f: calls.append(f.name) or peak(f)):
            stage.verify_folder(self.root, progress=False, only={"01-medical/f3.txt"}, jobs=4)
        self.assertEqual(calls, ["f3.txt"])

    def test_write_checksums_hashes_new_files_at_once_and_matches(self):
        state = mock.Mock()
        state.cached_hash.return_value = None
        remembered = {}
        state.remember_hash.side_effect = lambda path, digest: remembered.__setitem__(Path(path).name, digest)
        state.cached_hash.side_effect = lambda path: remembered.get(Path(path).name)
        before = (self.root / stage.CHECKSUMS).read_text()
        peak = Peak(stage.sha256_file)
        with mock.patch.object(stage, "sha256_file", peak), contextlib.redirect_stdout(io.StringIO()):
            rc = stage.write_checksums(state, self.root, jobs=4)
        self.assertEqual(rc, 0)
        self.assertEqual((self.root / stage.CHECKSUMS).read_text(), before)
        self.assertGreater(peak.peak, 1)
        self.assertEqual(len(remembered), 8)

    def test_verify_command_takes_jobs(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = stage.main(["--root", str(self.tmp), "verify", str(self.root), "--jobs", "3"])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("all 8 files match", out.getvalue())


if __name__ == "__main__":
    unittest.main()
