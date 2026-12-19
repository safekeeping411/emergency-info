#!/usr/bin/env python3
"""Offline tests for `stage.py index` (content/pdf_index.py): PDF text ZIMs per category.

Run from the repo root:  python3 -m unittest discover -s tests -v
The ZIM tests need poppler-utils and zim-tools (zimwriterfs, zimsearch); the OCR test also needs
tesseract-ocr. Tests that lack a program are skipped. The PDFs are made here, so nothing is downloaded.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
import pdf_index  # noqa: E402  pylint: disable=wrong-import-position
import stage  # noqa: E402  pylint: disable=wrong-import-position

HAVE_ZIM = all(shutil.which(t) for t in ("pdftotext", "pdfinfo", "zimwriterfs", "zimsearch"))
HAVE_KIWIX_SERVE = HAVE_ZIM and bool(shutil.which("kiwix-serve")) and bool(shutil.which("zimdump"))
HAVE_OCR = HAVE_ZIM and all(shutil.which(t) for t in ("tesseract", "pdftoppm"))


def make_pdf(pages, title=None, images=None):
    """A minimal valid PDF. pages: list of text strings (one line each, Helvetica), or None for an image page
    taken from images (list of (width, height, gray bytes))."""
    objs = []                                   # object bodies, numbered from 1

    def add(body):
        objs.append(body)
        return len(objs)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pages_id = add(b"")                         # filled in below
    kids = []
    images = list(images or [])
    for text in pages:
        if text is None:
            w, h, gray = images.pop(0)
            data = zlib.compress(gray)
            img = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
                      b"/BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n" % (w, h, len(data))
                      + data + b"\nendstream")
            stream = b"q 612 0 0 %d 0 %d cm /Im1 Do Q" % (int(612 * h / w), 792 - int(612 * h / w))
            res = b"<< /XObject << /Im1 %d 0 R >> >>" % img
        else:
            safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1")
            stream = b"BT /F1 14 Tf 72 720 Td (" + safe + b") Tj ET"
            res = b"<< /Font << /F1 %d 0 R >> >>" % font
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Resources %s /Contents %d 0 R >>"
                        % (pages_id, res, content)))
    objs[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    info = add(b"<< /Title (%s) >>" % title.encode("latin-1")) if title else None

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % num + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    trailer = b"<< /Size %d /Root %d 0 R" % (len(objs) + 1, catalog) + (b" /Info %d 0 R" % info if info else b"")
    out += b"trailer\n" + trailer + b" >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


def scanned_pdf(text, tmp):
    """A PDF whose only page is a picture of text (no text layer), made by rendering a text PDF."""
    src = Path(tmp) / "src.pdf"
    src.write_bytes(make_pdf([text]))
    subprocess.run(["pdftoppm", "-r", "150", "-gray", "-singlefile", str(src), str(Path(tmp) / "img")], check=True)
    pgm = (Path(tmp) / "img.pgm").read_bytes()
    parts = pgm.split(maxsplit=4)              # P5 width height maxval data
    w, h = int(parts[1]), int(parts[2])
    return make_pdf([None], images=[(w, h, parts[4][: w * h])])


MANIFEST = {
    "schema_version": 1,
    "profiles": {"usb128": {"drive_gb": 128}},
    "folders": {"apps": "00-apps/", "medical": "01-medical/", "maps": "02-maps/", "repair": "03-repair/",
                "food": "04-food/", "wikipedia": "05-wikipedia/"},
    "items": [
        {"id": "med-book", "category": "medical", "name": "Hesperian: Where There Is No Doctor",
         "profiles": ["usb128"], "latest_rule": {"type": "page"}, "dest": "01-medical/pdf/hesperian/",
         "viewer": "pdf-shelf", "size_mb": 1},
        {"id": "map-topo", "category": "maps", "name": "USGS topo quads", "profiles": ["usb128"],
         "latest_rule": {"type": "page"}, "dest": "02-maps/topo/", "viewer": "pdf-shelf", "size_mb": 1},
        {"id": "food-canning", "category": "food", "name": "USDA canning guide", "profiles": ["usb128"],
         "latest_rule": {"type": "page"}, "dest": "04-food/canning/", "viewer": "pdf-shelf", "size_mb": 1},
    ],
}


def zimsearch(zim, word):
    return subprocess.run(["zimsearch", str(zim), word], capture_output=True, text=True).stdout


class PureHelpers(unittest.TestCase):
    def test_png_is_48x48(self):
        png = pdf_index.png_48()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(png[16:24], (48).to_bytes(4, "big") * 2)

    def test_page_html_links_pdf_page_and_escapes(self):
        page = pdf_index.page_html("Burns <care>", "Item & co", "01-medical/a b.pdf", 7, "Cool the burn")
        self.assertIn('href="/files/01-medical/a%20b.pdf#page=7"', page)
        self.assertIn("Burns &lt;care&gt;", page)
        self.assertIn("File on the drive: <b>01-medical/a b.pdf</b>, page 7", page)

    def test_embedded_page_keeps_the_link_and_the_note_search_js_trims(self):
        # Same /files/ link (Phase 2/3 nginx; inside the ZIM it finds the embedded copy) and the same note
        # ending that search.js's PDF_NOTE trims, plus how to open it in a Kiwix app.
        page = pdf_index.page_html("Burns", "Item", "01-medical/a b.pdf", 7, "Cool the burn", embedded=True)
        self.assertIn('href="/files/01-medical/a%20b.pdf#page=7"', page)
        self.assertIn("in a Kiwix app choose Open file, then go to page 7; otherwise open the file from its folder)",
                      page)
        self.assertNotIn("then go to page", pdf_index.page_html("B", "I", "x.pdf", 1, "t", embedded=True))
        self.assertNotIn("Kiwix app", pdf_index.page_html("B", "I", "x.pdf", 7, "t"))

    def test_item_for_picks_longest_dest(self):
        items = [{"dest": "01-medical/"}, {"dest": "01-medical/pdf/hesperian/"}]
        self.assertIs(pdf_index.item_for("01-medical/pdf/hesperian/x.pdf", items), items[1])
        self.assertIsNone(pdf_index.item_for("03-repair/x.pdf", items))

    def test_item_for_shared_dest_follows_the_link(self):
        # DEV VM check 2026-12-16: two items share 01-medical/pdf/; the Red Cross manual was named after the first
        # one (Psychological First Aid). The staging link points into downloads/<item id>/, which names the item.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "downloads" / "med-redcross-fa-manual"
            store.mkdir(parents=True)
            (store / "redcross.pdf").write_bytes(b"%PDF")
            content = root / "staging" / "usb64" / "info_partition"
            (content / "01-medical" / "pdf").mkdir(parents=True)
            os.symlink(os.path.relpath(store / "redcross.pdf", content / "01-medical" / "pdf"),
                       content / "01-medical" / "pdf" / "redcross.pdf")
            items = [{"id": "med-psych-first-aid", "dest": "01-medical/pdf/"},
                     {"id": "med-redcross-fa-manual", "dest": "01-medical/pdf/"}]
            self.assertIs(pdf_index.item_for("01-medical/pdf/redcross.pdf", items, content), items[1])
            self.assertIs(pdf_index.item_for("01-medical/pdf/redcross.pdf", items), items[0])   # no folder: first

    def test_page_title_names_chapter_then_book(self):
        titles = {"01-medical/pdf/midw": "A Book for Midwives",
                  "01-medical/pdf/midw/ch03.pdf": "Chapter 3: A woman's body in pregnancy",
                  "01-medical/pdf/pfa.pdf": "Psychological First Aid"}
        self.assertEqual(pdf_index.page_title("01-medical/pdf/midw/ch03.pdf", titles),
                         "Chapter 3: A woman's body in pregnancy · A Book for Midwives")
        self.assertEqual(pdf_index.page_title("01-medical/pdf/pfa.pdf", titles, "Psychological First Aid"),
                         "Psychological First Aid")                      # the book's own name only once
        self.assertEqual(pdf_index.page_title("01-medical/pdf/x.pdf", titles, "Item"), "")   # not named there

    def test_pretty_name(self):
        self.assertEqual(pdf_index.pretty("01-medical/where-there-is_no_doctor.pdf"), "where there is no doctor")
        self.assertEqual(pdf_index.fallback_title("USDA canning (8 PDFs)", "04-food/guide-1.pdf"),
                         "USDA canning: guide 1")


@unittest.skipUnless(HAVE_ZIM, "needs poppler-utils and zim-tools (zimwriterfs, zimsearch)")
class IndexCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pdfindex-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = self.tmp / "build"
        self.manifest = self.tmp / "manifest.yaml"
        self.manifest.write_text(yaml.safe_dump(MANIFEST))
        store = self.root / "downloads"
        (store / "med-book").mkdir(parents=True)
        (store / "med-book" / "wtnd-ch10.pdf").write_bytes(
            make_pdf(["Chapter 10 Burns: cool the burn with clean water", "", "Fractures: splint the broken bone"],
                     title="Where There Is No Doctor, Chapter 10"))
        (store / "map-topo").mkdir()
        (store / "map-topo" / "NJ_Medford_20230101_TM_geo.pdf").write_bytes(make_pdf(["Pinelands contour lines"]))
        (store / "food-canning").mkdir()
        (store / "food-canning" / "guide-1.pdf").write_bytes(make_pdf(["Pressure canning low acid vegetables"]))
        self.content = self.root / "staging" / "usb128" / "info_partition"

    def run_stage(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = stage.main(["--manifest", str(self.manifest), "--root", str(self.root), *args])
        return rc, out.getvalue()

    def test_index_builds_searchable_zims_and_checksums(self):
        self.assertEqual(self.run_stage("link", "--profile", "usb128")[0], 0)
        rc, out = self.run_stage("index", "--profile", "usb128", "--no-ocr")
        self.assertEqual(rc, 0, out)
        med = self.content / "01-medical" / "pdf-text-medical.zim"
        self.assertTrue(med.is_file() and not med.is_symlink())
        # A word on page 3 finds that page, titled from the PDF's own Title.
        hits = zimsearch(med, "splint")
        self.assertIn("Where There Is No Doctor, Chapter 10, page 3", hits)
        self.assertNotIn("page 2", hits)            # blank page 2 gets no entry
        self.assertIn("Chapter 10, page 1", zimsearch(med, "burn"))
        # Maps are name only: the file name is searchable, the text on the map is not.
        maps = self.content / "02-maps" / "pdf-text-maps.zim"
        self.assertIn("USGS topo quads: NJ Medford", zimsearch(maps, "medford"))
        self.assertNotIn("Medford", zimsearch(maps, "contour"))
        self.assertIn("USDA canning guide: guide 1, page 1",
                      zimsearch(self.content / "04-food" / "pdf-text-food.zim", "pressure"))
        # No PDFs in 03-repair: no ZIM there.
        self.assertFalse((self.content / "03-repair").exists())
        # The ZIMs are in CHECKSUMS.sha256 and the folder verifies.
        sums = (self.content / stage.CHECKSUMS).read_text()
        for rel in ("01-medical/pdf-text-medical.zim", "02-maps/pdf-text-maps.zim", "04-food/pdf-text-food.zim"):
            self.assertIn(f"  {rel}\n", sums)
        count, bad, extra = stage.verify_folder(self.content, progress=False)
        self.assertIn(f"  {stage.PERMISSIONS}\n", sums)       # written by link; checked like every file
        # 3 PDFs + 3 ZIMs + PERMISSIONS.txt + START-HERE.pdf + PROFILES.pdf + 3 icon files, + 3 titles.json and
        # 3 first-page pictures (DEV A1 2026-12-19) where pdftoppm is installed
        self.assertEqual((count, bad, extra), (18 if shutil.which("pdftoppm") else 15, [], []))
        self.assertIn("Total PDF text ZIMs for usb128", out)

    def test_search_uses_the_pages_names(self):
        # DEV A1 2026-12-19 (Q4): a PDF hit reads "<its name on the pages> · <its book>, page N", and a new name
        # in titles.json rebuilds the ZIM.
        self.run_stage("link", "--profile", "usb128")
        self.run_stage("index", "--profile", "usb128", "--no-ocr")
        (self.content / "04-food" / "titles.json").write_text(json.dumps({"titles": {
            "04-food/canning": {"title": "Home canning", "about": ""},
            "04-food/canning/guide-1.pdf": {"title": "Guide 1: Principles of home canning", "about": "", "n": 0}}}))
        rc, out = self.run_stage("index", "--profile", "usb128", "--no-ocr")
        self.assertEqual(rc, 0, out)
        self.assertIn("Guide 1: Principles of home canning · Home canning, page 1",
                      zimsearch(self.content / "04-food" / "pdf-text-food.zim", "pressure"))

    def test_second_run_keeps_unchanged_and_link_keeps_zims(self):
        self.run_stage("link", "--profile", "usb128")
        self.run_stage("index", "--profile", "usb128", "--no-ocr")
        med = self.content / "01-medical" / "pdf-text-medical.zim"
        before = med.stat().st_mtime_ns
        rc, out = self.run_stage("index", "--profile", "usb128", "--no-ocr")
        self.assertEqual(rc, 0)
        self.assertIn("unchanged", out)
        self.assertEqual(med.stat().st_mtime_ns, before)
        # `link` (run again by every download) must not delete the real ZIM files.
        self.assertEqual(self.run_stage("link", "--profile", "usb128")[0], 0)
        self.assertTrue(med.is_file())
        self.assertIn("pdf-text-medical.zim", (self.content / stage.CHECKSUMS).read_text())
        # A new PDF rebuilds the medical ZIM and makes it findable.
        (self.root / "downloads" / "med-book" / "dentist.pdf").write_bytes(make_pdf(["Toothache and abscess"]))
        self.run_stage("link", "--profile", "usb128")
        rc, out = self.run_stage("index", "--profile", "usb128", "--no-ocr")
        self.assertIn("dentist", zimsearch(med, "abscess"))

    def zim_entry(self, zim, path):
        """The bytes of one entry of a ZIM (zimdump), or None if it is not there."""
        proc = subprocess.run(["zimdump", "show", f"--url={path}", str(zim)], capture_output=True)
        return proc.stdout if proc.returncode == 0 and proc.stdout else None

    def set_embed(self, value):
        data = yaml.safe_load(self.manifest.read_text())
        data["profiles"]["usb128"]["embed_pdfs"] = value
        self.manifest.write_text(yaml.safe_dump(data))

    @unittest.skipUnless(shutil.which("zimdump"), "needs zimdump (zim-tools)")
    def test_embed_pdfs_puts_text_pdfs_inside_at_the_link_address(self):
        # Before embed_pdfs the ZIM held text only, so a Kiwix reader's "Open the PDF" link (/files/...) found
        # nothing (Kiwix desktop 2.5.1: "Your file couldn't be accessed"). Now the PDF sits at files/<rel>.
        self.set_embed(True)
        self.run_stage("link", "--profile", "usb128")
        rc, out = self.run_stage("index", "--profile", "usb128", "--no-ocr")
        self.assertEqual(rc, 0, out)
        self.assertIn("PDFs inside", out)
        med = self.content / "01-medical" / "pdf-text-medical.zim"
        pdf = (self.root / "downloads" / "med-book" / "wtnd-ch10.pdf").read_bytes()
        self.assertEqual(self.zim_entry(med, "files/01-medical/pdf/hesperian/wtnd-ch10.pdf"), pdf)
        page = self.zim_entry(med, "d0001-p0003.html").decode()
        self.assertIn('href="/files/01-medical/pdf/hesperian/wtnd-ch10.pdf#page=3"', page)
        self.assertIn("choose Open file, then go to page 3", page)
        self.assertIn("Chapter 10, page 3", zimsearch(med, "splint"))     # search still works
        food = self.content / "04-food" / "pdf-text-food.zim"
        self.assertIsNotNone(self.zim_entry(food, "files/04-food/canning/guide-1.pdf"))
        maps = self.content / "02-maps" / "pdf-text-maps.zim"
        self.assertIsNone(self.zim_entry(maps, "files/02-maps/topo/NJ_Medford_20230101_TM_geo.pdf"),
                          "maps are never embedded")
        # The download store is untouched (hard link or copy, never a move).
        self.assertTrue((self.root / "downloads" / "med-book" / "wtnd-ch10.pdf").is_file())
        # Turning embed_pdfs off rebuilds the ZIM without the PDF (the switch is part of the stamp).
        self.set_embed(False)
        rc, out = self.run_stage("index", "--profile", "usb128", "--no-ocr")
        self.assertNotIn("unchanged", out.split("01-medical")[1].split("\n")[0])
        self.assertIsNone(self.zim_entry(med, "files/01-medical/pdf/hesperian/wtnd-ch10.pdf"))

    @unittest.skipUnless(HAVE_KIWIX_SERVE, "needs kiwix-serve (kiwix-tools) and zimdump")
    def test_kiwix_serve_serves_the_embedded_pdf(self):
        # Phase 2/3's kiwix-serve (and any Kiwix reader) gets the PDF from the ZIM as application/pdf.
        import socket  # pylint: disable=import-outside-toplevel
        import time  # pylint: disable=import-outside-toplevel
        import urllib.request  # pylint: disable=import-outside-toplevel
        self.set_embed(True)
        self.run_stage("link", "--profile", "usb128")
        self.run_stage("index", "--profile", "usb128", "--no-ocr")
        med = self.content / "01-medical" / "pdf-text-medical.zim"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        proc = subprocess.Popen(["kiwix-serve", "--address=127.0.0.1", f"--port={port}", str(med)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        url = f"http://127.0.0.1:{port}/content/{med.stem}/files/01-medical/pdf/hesperian/wtnd-ch10.pdf"
        for _ in range(50):
            try:
                with urllib.request.urlopen(url, timeout=2) as resp:
                    self.assertEqual(resp.headers.get_content_type(), "application/pdf")
                    self.assertEqual(resp.read(),
                                     (self.root / "downloads" / "med-book" / "wtnd-ch10.pdf").read_bytes())
                    return
            except OSError:
                time.sleep(0.2)
        self.fail(f"kiwix-serve did not serve {url}")

    def test_missing_staging_folder_fails(self):
        rc, out = self.run_stage("index", "--profile", "usb128", "--no-ocr")
        self.assertEqual(rc, 1)
        self.assertIn("run download first", out)

    @unittest.skipUnless(HAVE_OCR, "needs tesseract-ocr")
    def test_scanned_page_is_read_by_ocr(self):
        (self.root / "downloads" / "food-canning" / "scan.pdf").write_bytes(
            scanned_pdf("BOIL WATER FOR ONE MINUTE BEFORE DRINKING", self.tmp))
        self.run_stage("link", "--profile", "usb128")
        rc, out = self.run_stage("index", "--profile", "usb128")
        self.assertEqual(rc, 0, out)
        self.assertIn("1 read by OCR", out)
        self.assertIn("scan", zimsearch(self.content / "04-food" / "pdf-text-food.zim", "drinking"))

    @unittest.skipUnless(HAVE_OCR, "needs tesseract-ocr")
    def test_two_scanned_pdfs_read_at_once(self):
        folder = self.root / "downloads" / "food-canning"
        folder.joinpath("scan.pdf").write_bytes(scanned_pdf("BOIL WATER FOR ONE MINUTE BEFORE DRINKING", self.tmp))
        folder.joinpath("scan2.pdf").write_bytes(scanned_pdf("STORE CANNED FOOD IN A COOL DARK PLACE", self.tmp))
        self.run_stage("link", "--profile", "usb128")
        rc, out = self.run_stage("index", "--profile", "usb128", "--jobs", "4")
        self.assertEqual(rc, 0, out)
        self.assertIn("2 read by OCR", out)
        zim = self.content / "04-food" / "pdf-text-food.zim"
        self.assertIn("scan", zimsearch(zim, "drinking"))
        self.assertIn("scan2", zimsearch(zim, "cool"))


class ParallelOcr(unittest.TestCase):
    """`index` reads several PDFs and OCRs several pages at once, never more than `jobs` programs in all
    (DEV A1 2026-12-13: every core by default). Fake pdftoppm/tesseract: nothing is installed or read."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pdf-ocr-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.lock, self.now, self.peak, self.envs = threading.Lock(), 0, 0, []
        self.found = {"pdftotext": "pdftotext", "pdfinfo": None, "pdftoppm": "pdftoppm", "tesseract": "tesseract",
                      "zimwriterfs": "zimwriterfs"}

    def fake_run(self, cmd, **kwargs):
        if cmd[0] == "tesseract":
            self.envs.append((kwargs.get("env") or {}).get("OMP_THREAD_LIMIT"))
            return subprocess.CompletedProcess(cmd, 0, f"page text from {cmd[1]} ".encode() * 3, b"")
        with self.lock:                       # pdftoppm: count programs running at once
            self.now += 1
            self.peak = max(self.peak, self.now)
        time.sleep(0.05)
        with self.lock:
            self.now -= 1
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def read(self, jobs, pdfs=3, pages=4):
        rels = [f"01-medical/scan{n}.pdf" for n in range(pdfs)]
        with mock.patch.object(pdf_index, "pages_text", lambda path, prog: [""] * pages), \
                mock.patch.object(pdf_index.subprocess, "run", self.fake_run):
            got = pdf_index.read_pdfs(self.tmp, rels, [f"d{n}" for n in range(pdfs)], self.found, self.tmp,
                                      lambda m: None, jobs)
        return got

    def test_pages_of_several_pdfs_at_once_capped_by_jobs(self):
        got = self.read(3)
        self.assertEqual(sorted(got), ["d0", "d1", "d2"])
        self.assertTrue(all(g["ocr"] == [1, 2, 3, 4] for g in got.values()), got)
        self.assertGreater(self.peak, 1)         # one page at a time before 2026-12-13
        self.assertLessEqual(self.peak, 3)
        self.assertEqual(set(self.envs), {"1"})  # one thread per tesseract when several run

    def test_jobs_1_reads_one_page_at_a_time(self):
        got = self.read(1)
        self.assertEqual(len(got), 3)
        self.assertEqual(self.peak, 1)
        self.assertEqual(set(self.envs), {None})

    def test_same_pdf_twice_is_read_once(self):
        calls = []
        with mock.patch.object(pdf_index, "extract", lambda *a, **k: calls.append(a[1]) or {"pages": []}):
            got = pdf_index.read_pdfs(self.tmp, ["a/x.pdf", "b/x.pdf", "c/y.pdf"], ["same", "same", "other"],
                                      self.found, self.tmp, lambda m: None, 4)
        self.assertEqual(sorted(calls), ["other", "same"])
        self.assertEqual(sorted(got), ["other", "same"])


if __name__ == "__main__":
    unittest.main()
