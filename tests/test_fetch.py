#!/usr/bin/env python3
"""Offline tests for the scripted fetchers (content/fetch.py) and the `manual` / `guide` commands of
content/stage.py. Uses a local web server and fake tools (a fake Chrome, a fake `pmtiles`); nothing is
downloaded from the Internet.

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import base64
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
import fetch  # noqa: E402  pylint: disable=wrong-import-position
import stage  # noqa: E402  pylint: disable=wrong-import-position

PDF = b"%PDF-1.4 fake pdf " * 200
PDF2 = b"%PDF-1.4 another pdf " * 100


class Handler(http.server.SimpleHTTPRequestHandler):
    """Static files with full HTTP Range support (bytes=a-b and bytes=a-), as RangeFile needs."""

    def log_message(self, *args):
        pass

    def do_HEAD(self):  # noqa: N802
        return self.serve(head=True)

    def do_GET(self):  # noqa: N802
        return self.serve()

    def serve(self, head=False):
        path = Path(self.translate_path(self.path.split("?", 1)[0]))
        if path.is_dir():
            path = path / "index.html"
        if not path.is_file():
            return self.send_error(404)
        if path.name == "forbidden.html" or "forbidden" in path.parts:
            return self.send_error(403)
        # "picky" sites refuse the honest User-Agent but answer a browser-like request (ncvec.org at DEV's home);
        # "jscheck" sites answer every program with a JavaScript check page (only headless Chrome gets past).
        if ("picky" in path.parts or "private" in path.parts) and "Mozilla" not in self.headers.get("User-Agent", ""):
            return self.send_error(403)
        # "fussy" sites answer 500 to programs but serve a browser (nps.gov at DEV's home, 2026-12-20)
        if "fussy" in path.parts and "Mozilla" not in self.headers.get("User-Agent", ""):
            return self.send_error(500)
        # "silent" sites take the connection but answer only much later (extension.umaine.edu at DEV's home,
        # 2026-12-21: `plan` waited 3 hours)
        if "silent" in path.parts:
            time.sleep(8)
        if "jscheck" in path.parts:
            body = b"<html><title>Just a moment...</title><script>window._cf_chl_opt={}</script></html>"
            self.send_response(403)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None
        data = path.read_bytes()
        rng = re.match(r"bytes=(\d+)-(\d*)$", self.headers.get("Range", ""))
        if rng:
            start = int(rng.group(1))
            end = int(rng.group(2)) if rng.group(2) else len(data) - 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            data = data[start:end + 1]
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if not head:
            self.wfile.write(data)
        return None


def tgz(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def zipped(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    return buf.getvalue()


def text_pdf(text):
    """A small valid one-page PDF showing text (for pdftotext)."""
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 200] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fetch-test-"))
        self.www = self.tmp / "www"
        self.www.mkdir()
        handler = lambda *a, **k: Handler(*a, directory=str(self.www), **k)  # noqa: E731
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy"):
            os.environ.pop(var, None)
        self.root = self.tmp / "build"
        self.manifest = self.tmp / "manifest.yaml"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.downloads = self.tmp / "Downloads"
        self.downloads.mkdir()
        self.items = []
        patcher = mock.patch.object(fetch, "POLITE_WAIT", 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        fetch._robots.clear()                            # pylint: disable=protected-access

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp)

    # helpers -----------------------------------------------------------------------------------

    def put(self, rel, body):
        p = self.www / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body if isinstance(body, bytes) else body.encode())
        return f"{self.base}/{rel}"

    def item(self, id_, files=None, dest="04-food/pdf/", **extra):
        it = {"id": id_, "category": "food", "name": f"Item {id_}", "tier": "must", "profiles": ["usb128"],
              "format": "PDF", "url": f"{self.base}/", "file_name": "x", "license": "x",
              "size_mb": 1, "size_guess": True, "dest": dest, "viewer": "pdf-shelf", "sha256": ""}
        if files is not None:
            it["latest_rule"] = {"type": "fetch", "files": files}
        it.update(extra)
        self.items.append(it)
        return it

    def write_manifest(self):
        data = {"profiles": {"usb128": {"usb_gb": 128, "info_partition_gb": 96, "usable_gb": 93}},
                "items": self.items}
        if getattr(self, "folders", None):
            data["folders"] = self.folders
        self.manifest.write_text(yaml.safe_dump(data))

    def run_stage(self, *args, answers=None, on_input=None):
        self.write_manifest()
        argv = ["--manifest", str(self.manifest), "--root", str(self.root), *args, "--profile", "usb128"]
        out = io.StringIO()
        replies = list(answers or [])

        def fake_input(prompt=""):
            print(prompt, end="")
            if on_input:
                on_input(len(replies))
            return replies.pop(0) if replies else "q"
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        with contextlib.redirect_stdout(out), mock.patch("builtins.input", fake_input), \
                mock.patch.dict(os.environ, env, clear=True):
            try:
                rc = stage.main(argv)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def store(self, *parts):
        return self.root.joinpath("downloads", *parts)

    def content(self, rel=""):
        return self.root / "staging" / "usb128" / "info_partition" / rel

    def fake_tool(self, name, body):
        p = self.bin / name
        p.write_text("#!/usr/bin/env python3\nimport sys\n" + body)
        p.chmod(0o755)
        return p

    def fake_chrome(self):
        # writes a small PDF to the --print-to-pdf= path, naming the URL inside it
        self.fake_tool("fake-chrome", "out = [a.split('=', 1)[1] for a in sys.argv if a.startswith('--print-to-pdf=')][0]\n"
                                      "open(out, 'wb').write(b'%PDF-1.4 printed ' + sys.argv[-1].encode())\n")
        return mock.patch.object(fetch, "PRINTERS", ("fake-chrome",))

    # direct links, linked PDFs, printed pages ---------------------------------------------------

    def test_get_page_and_print(self):
        self.put("docs/a.pdf", PDF)
        self.put("docs/b.pdf", PDF2)
        self.put("site/index.html", '<a href="/docs/other.txt">x</a> <a href="../docs/b.pdf?x=1&amp;y=2">B</a>')
        self.put("docs/b.pdf?x=1&y=2", PDF2)       # the server ignores the query string anyway
        self.put("plain/index.html", "<p>no pdf here</p>")
        self.item("t-food", [{"get": f"{self.base}/docs/a.pdf", "save_as": "first.pdf"},
                             {"page": f"{self.base}/site/", "pdf": r"b\.pdf", "save_as": "second.pdf"},
                             {"page": f"{self.base}/plain/", "pdf": r"\.pdf$", "save_as": "printed.pdf"},
                             {"print": f"{self.base}/plain/", "save_as": "sub/printed2.pdf"}])
        with self.fake_chrome():
            rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.store("t-food", "first.pdf").read_bytes(), PDF)
        self.assertEqual(self.store("t-food", "second.pdf").read_bytes(), PDF2)
        self.assertIn(b"printed", self.store("t-food", "printed.pdf").read_bytes())
        self.assertTrue(self.store("t-food", "sub", "printed2.pdf").is_file())
        for name in ("first.pdf", "second.pdf", "printed.pdf", "sub/printed2.pdf"):
            self.assertTrue(self.content(f"04-food/pdf/{name}").is_symlink(), name)
        state = json.loads((self.root / "work" / "store.json").read_text())
        self.assertEqual(sorted(state["sets"]["t-food"]), ["first.pdf", "printed.pdf", "second.pdf", "sub/printed2.pdf"])
        self.assertEqual(state["files"]["t-food/first.pdf"]["sha256"], hashlib.sha256(PDF).hexdigest())
        rc, out = self.run_stage("download", "--quiet")               # second run: nothing new
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("  already in the store"), 4, out)

    def test_print_without_any_printer_fails_with_advice(self):
        self.put("plain/index.html", "<p>page</p>")
        self.item("t-print", [{"print": f"{self.base}/plain/", "save_as": "p.pdf"}])
        with mock.patch.object(fetch, "find_printer", return_value=None):
            rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1)
        self.assertIn("needs Google Chrome or Chromium", out)

    def test_failed_print_fallback_says_print_not_download(self):
        # a `page` entry whose page has no PDF falls back to printing; if that fails, the guide step must
        # not say "Download this file" for a page that has nothing to download (DEV, 2026-12-03)
        self.put("plain/index.html", "<p>no pdf here</p>")
        self.item("t-pg", [{"page": f"{self.base}/plain/", "pdf": r"\.pdf$", "save_as": "pg.pdf"}])
        with mock.patch.object(fetch, "find_printer", return_value=None):
            rc, out = self.run_stage("download", "--quiet")
            self.assertEqual(rc, 1, out)
            rc, out = self.run_stage("manual")
        self.assertIn("has no PDF to download. Print it", out)
        self.assertNotIn("Download this file", out)

    def test_refused_page_printed_is_rejected(self):
        if not shutil.which("pdftotext"):
            self.skipTest("pdftotext (poppler-utils) not installed")
        good, bad = self.tmp / "good.pdf", self.tmp / "bad.pdf"
        good.write_bytes(text_pdf("How to make water safe"))
        bad.write_bytes(text_pdf("Access Denied You don't have permission to access this server"))
        self.assertIsNone(fetch.refusal_in_pdf(good))
        self.assertEqual(fetch.refusal_in_pdf(bad), "Access Denied")
        self.assertIsNone(fetch.refusal_in_pdf(self.tmp / "missing.pdf"))

    # link check ----------------------------------------------------------------------------------

    def test_check_report_is_the_same_with_one_or_many_jobs(self):
        # `check --jobs N` checks items at the same time, but the report keeps manifest order and the
        # lines of one item stay together on screen
        for n in range(8):
            self.put(f"docs/{n}.pdf", PDF if n % 3 else "<html>not a pdf</html>")
            self.item(f"t-{n}", [{"get": f"{self.base}/docs/{n}.pdf"}])
        self.put("plain/index.html", "<p>page</p>")
        self.item("t-print", [{"print": f"{self.base}/plain/", "save_as": "p.pdf"}])
        reports = {}
        with self.fake_chrome():
            for jobs in ("1", "5"):
                report = self.tmp / f"report-{jobs}.md"
                rc, out = self.run_stage("check", "--jobs", jobs, "--report", str(report))
                self.assertEqual(rc, 1, out)
                self.assertIn(f"{jobs} at a time", out)
                reports[jobs] = report.read_text().split("\n", 1)[1]   # drop the dated title
        self.assertEqual(reports["1"], reports["5"])
        ids = re.findall(r"^\| (t-\S+) \|", reports["5"].split("## Everything checked")[1], re.M)
        self.assertEqual(ids, [f"t-{n}" for n in range(8)] + ["t-print"])

    def test_print_uses_a_throwaway_chrome_profile(self):
        # two Chrome copies printing at once must not share a profile folder (nor use the person's own)
        self.fake_tool("fake-chrome", "out = [a.split('=', 1)[1] for a in sys.argv if a.startswith('--print-to-pdf=')][0]\n"
                                      "prof = [a for a in sys.argv if a.startswith('--user-data-dir=')]\n"
                                      "open(out, 'wb').write(b'%PDF-1.4 ' + ' '.join(prof).encode())\n")
        page = self.put("plain/index.html", "<p>page</p>")
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        with mock.patch.object(fetch, "PRINTERS", ("fake-chrome",)), mock.patch.dict(os.environ, env, clear=True):
            fetch.print_page(page, self.tmp / "a.pdf")
            fetch.print_page(page, self.tmp / "b.pdf")
        a, b = ((self.tmp / n).read_bytes() for n in ("a.pdf", "b.pdf"))
        self.assertIn(b"--user-data-dir=", a)
        self.assertNotEqual(a, b)                              # a new folder each time

    def test_chrome_never_asks_for_the_keyring_password(self):
        # DEV 2026-12-11: password pop-ups stopped overnight runs. Both Chrome calls (printing a page, reading a
        # JavaScript check page) must use Chrome's plain password store, which never opens the keyring.
        args_file = self.tmp / "chrome-args"
        self.fake_tool("fake-chrome", f"open({str(args_file)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                                      "outs = [a.split('=', 1)[1] for a in sys.argv if a.startswith('--print-to-pdf=')]\n"
                                      "if outs: open(outs[0], 'wb').write(b'%PDF-1.4 x')\n"
                                      "else: print('<html>page</html>')\n")
        page = self.put("plain/index.html", "<p>page</p>")
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        with mock.patch.object(fetch, "PRINTERS", ("fake-chrome",)), mock.patch.dict(os.environ, env, clear=True):
            fetch.print_page(page, self.tmp / "a.pdf")
            fetch.chrome_dom(page)
        calls = args_file.read_text().splitlines()
        self.assertEqual(len(calls), 2, calls)
        for line in calls:
            self.assertIn("--password-store=basic", line.split())

    def test_check_reports_pages_posing_as_pdfs(self):
        self.put("docs/a.pdf", PDF)
        self.put("docs/fake.pdf", "<html>Please sign in</html>")
        self.put("forbidden/a.pdf", PDF)
        self.put("hand/index.html", '<a href="/x/site-banner.pdf">b</a>')
        self.put("hand2/index.html", '<a href="/x/ATP_4-02.11-WEB.pdf">pub</a>')
        self.item("t-get", [{"get": f"{self.base}/docs/a.pdf"}])
        self.item("t-fake", [{"get": f"{self.base}/docs/fake.pdf"}])
        self.item("t-gone", [{"page": f"{self.base}/nothing-here/", "pdf": r"\.pdf$", "save_as": "g.pdf"}])
        self.item("t-fixed", url=f"{self.base}/forbidden/a.pdf", mirror_url=f"{self.base}/docs/a.pdf",
                  latest_rule={"type": "fixed"})
        self.item("t-hand", url=f"{self.base}/hand/", latest_rule={"type": "page"},
                  steps=[{"open": f"{self.base}/hand/", "do": "save it", "pdf": "ATP_4-02"}])
        self.item("t-hand2", url=f"{self.base}/hand2/", latest_rule={"type": "page"},
                  steps=[{"open": f"{self.base}/hand2/", "do": "save it", "pdf": "ATP_4-02"}])
        report = self.tmp / "report.md"
        rc, out = self.run_stage("check", "--report", str(report))
        self.assertEqual(rc, 1, out)
        text = report.read_text()
        problems = text.split("## Everything checked")[0]
        self.assertRegex(problems, r"t-fake \| fake\.pdf \| NOT A PDF")
        self.assertRegex(problems, r"t-gone \| entry page \| PLAN FAILED")
        self.assertRegex(problems, r"t-hand \| hand step.*\| NO PDF LINK")
        self.assertNotIn("t-get", problems)
        self.assertNotIn("t-hand2", problems)
        self.assertRegex(text, r"t-fixed \| a\.pdf \| OK \| main link: HTTP 403; the mirror works")
        self.assertIn("3 problems", text)

    def test_usgs_api_error_is_reported_and_no_prodformats(self):
        seen = []

        def get(url):
            seen.append(url)
            return 200, "application/json", '{"error": "Expecting value: line 1 column 1 (char 0)"}', ""
        net = fetch.Net(None, lambda u: None, lambda u, part, q: 22, self.tmp)
        with mock.patch.object(fetch, "TNM_RETRY_WAITS", (0, 0, 0)), mock.patch.object(fetch, "api_get", get):
            with self.assertRaisesRegex(RuntimeError, r"National Map API gave an error after 4 tries: HTTP 200: "
                                                      r"Expecting value.*quad list did not work either"):
                fetch.usgs_jobs(net, {"usgs": str(self.region()), "index": f"{self.base}/none.zip"})
        self.assertEqual(len(seen), 4)                      # retried
        self.assertNotIn("prodFormats", seen[0])

    def topo_index(self, rows):
        """A miniature of USGS's ustopo_current.zip with the columns usgs_index_quads reads."""
        cols = ["map_name", "westbc", "eastbc", "northbc", "southbc", "publication_date", "original_product",
                "product_filesize", "product_url"]
        lines = [",".join(cols)] + [",".join(str(r[c]) for c in cols) for r in rows]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("ustopo_current_readme.txt", "readme")
            z.writestr("ustopo_current.csv", "\n".join(lines) + "\n")
        return self.put("meta/ustopo_current.zip", buf.getvalue())

    def test_usgs_api_not_json_falls_back_to_quad_list(self):
        # DEV, 2026-12-08: at home the API answered with something that was not JSON ("Expecting value: line 2
        # column 1"), so both topo items failed with no clue what came back. Now the reply's status and start
        # are shown, and the quads come from USGS's own current-quad list instead.
        self.put("tnm/index.html", "\n<html><head><title>Service Unavailable</title></head><body>down</body></html>")
        self.put("topo/PDF/NJ/NJ_A_20230611_TM_geo.pdf", PDF)
        self.put("topo/PDF/NJ/NJ_B_20230611_TM_geo.pdf", PDF)

        def row(name, minx, miny):
            return {"map_name": name, "westbc": minx, "eastbc": minx + 0.125, "southbc": miny,
                    "northbc": miny + 0.125, "publication_date": "2023-06-11",
                    "original_product": f"NJ_{name}_20230611_TM_geo.pdf", "product_filesize": len(PDF),
                    "product_url": f"{self.base}/topo/Current/PDF/NJ/NJ_{name}.pdf"}
        index = self.topo_index([row("A", -74.5, 39.5), row("B", -74.06, 39.94), row("far", -72, 41)])
        self.item("t-topo", [{"usgs": str(self.region()), "api": f"{self.base}/tnm/", "index": index}],
                  dest="02-maps/topo/")
        self.item("t-topo2", [{"usgs": str(self.region()), "api": f"{self.base}/tnm/", "index": index}],
                  dest="02-maps/topo2/")
        asked = []

        def counting_get(url, real=fetch.api_get):
            asked.append(url)
            return real(url)
        with mock.patch.object(fetch, "TNM_RETRY_WAITS", (0, 0, 0)), mock.patch.object(fetch, "api_get", counting_get):
            rc, out = self.run_stage("download", "--quiet", "--jobs", "1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(asked), 4, out)               # asked once per run (4 tries), not again for t-topo2
        reply = self.root / "work" / "usgs" / "api-reply.txt"
        self.assertIn(f"the full reply is saved in {reply}", out)
        self.assertIn("<title>Service Unavailable</title>", reply.read_text())
        self.assertRegex(reply.read_text(), r"--- headers ---\nHTTP/1\.[01] 200")
        self.assertIn("after 4 tries: HTTP 200, page title 'Service Unavailable', it starts: "
                      "'<html><head><title>Service", out)
        self.assertIn("using USGS's list of current US Topo quads instead", out)
        self.assertEqual(sorted(p.name for p in self.store("t-topo").iterdir()),
                         ["NJ_A_20230611_TM_geo.pdf", "NJ_B_20230611_TM_geo.pdf"])   # dated names, as from the API

    def test_usgs_hand_step_gives_the_box_to_enter(self):
        # DEV, 2026-12-08: the guide only opened the TNM Download page; now it says what to click, with the box
        step = fetch.hand_step({"usgs": str(self.region())}, "both failed")
        self.assertEqual(step["open"], "https://apps.nationalmap.gov/downloader/")
        self.assertIn("tick US Topo; click Enter Coords and enter the box west -75.0000, south 39.0000, "
                      "east -74.0000, north 40.0000; click Search Products", step["do"])

    def test_usgs_empty_reply_described(self):
        self.assertEqual(fetch.describe_reply(200, "application/json", "\n"), "HTTP 200, application/json, an empty reply")
        self.assertEqual(fetch.describe_reply(None, "", "Could not resolve host"), "no answer (Could not resolve host)")

    # crawling a listing page -------------------------------------------------------------------

    def test_crawl_skips_files_the_site_links_but_lacks(self):
        # Hesperian's page links en_midw_2026_bm.pdf, but hesperian.org answers 404 (DEV, 2026-12-03): skip it
        # with a note; not a failure, not a guide step, and `check` lists it apart from the problems
        self.put("pdf/en_midw_2026/en_midw_2026_01.pdf", PDF)
        self.put("list/index.html", '<a href="/pdf/en_midw_2026/en_midw_2026_01.pdf">1</a>'
                                    '<a href="/pdf/en_midw_2026/en_midw_2026_bm.pdf">bm</a>')
        self.item("t-midw", [{"crawl": f"{self.base}/list/", "pattern": r"/pdf/en_midw_\d+/[^/]+\.pdf$"}],
                  dest="01-medical/pdf/midw/")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertIn("1 file(s) skipped: the site's own page links them", out)
        self.assertIn("en_midw_2026_bm.pdf", out)
        self.assertTrue(self.content("01-medical/pdf/midw/en_midw_2026_01.pdf").is_symlink())
        state = json.loads((self.root / "work" / "store.json").read_text())
        self.assertEqual(state["sets"]["t-midw"], ["en_midw_2026_01.pdf"])
        self.assertNotIn("t-midw", state.get("failed", {}))
        rc, out = self.run_stage("manual")
        self.assertIn("0 hand steps", out)
        report = self.tmp / "report.md"
        rc, out = self.run_stage("check", "--every-file", "--report", str(report))
        self.assertEqual(rc, 0, out)
        text = report.read_text()
        self.assertIn("0 problems, 1 dead links on source sites", text)
        self.assertRegex(text, r"t-midw \| en_midw_2026_bm\.pdf \| http")

    def test_failed_lookup_uses_last_files_of_an_into_folder(self):
        """DEV 2026-12-20: nps.gov's Appalachian Trail page answered HTTP 500 from home and stopped make-stick at
        step 3, though APPA_Map.pdf from the last download was in the store. An `into:` entry whose files are in
        the item's last set is a NOTE and stays linked; an entry that never got its files still fails."""
        self.put("a/index.html", '<a href="/a/one.pdf">1</a>')
        self.put("a/one.pdf", PDF)
        self.put("b/index.html", '<a href="/b/two.pdf">2</a>')
        self.put("b/two.pdf", PDF)
        self.item("t-np", [{"crawl": f"{self.base}/a/", "pattern": r"one\.pdf$", "into": "aa"},
                           {"crawl": f"{self.base}/b/", "pattern": r"two\.pdf$", "into": "bb"}],
                  dest="02-maps/parks/")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        (self.www / "b" / "index.html").unlink()          # the site's page is gone for a while
        rc, out = self.run_stage("plan")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL t-np", out)
        self.assertIn("NOTE t-np:", out)
        self.assertIn("using the 1 file(s) of bb/ from the last download", out)
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.content("02-maps/parks/bb/two.pdf").is_symlink())
        self.assertTrue(self.content("02-maps/parks/aa/one.pdf").is_symlink())
        # a new entry whose page fails never had files: still a failure
        self.item("t-np2", [{"crawl": f"{self.base}/gone/", "pattern": r"x\.pdf$", "into": "cc"}],
                  dest="02-maps/parks2/")
        rc, out = self.run_stage("plan")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL t-np2", out)

    def test_crawl_folders_exclude_and_new_edition(self):
        for name in ("en_wtnd_2025/en_wtnd_2025_01.pdf", "en_wtnd_2025/en_wtnd_2025_02.pdf",
                     "en_dvc_2025/en_dvc_2025_01.pdf", "en_cgeh_2012/en_cgeh_2012_01.pdf"):
            self.put(f"pdf/{name}", PDF)
        links = "".join(f'<a href="/pdf/{n}">x</a>' for n in
                        ("en_wtnd_2025/en_wtnd_2025_01.pdf", "en_wtnd_2025/en_wtnd_2025_02.pdf",
                         "en_dvc_2025/en_dvc_2025_01.pdf", "en_cgeh_2012/en_cgeh_2012_01.pdf"))
        self.put("list/index.html", links)
        self.item("t-wtnd", [{"crawl": f"{self.base}/list/", "pattern": r"/pdf/en_wtnd_\d+/[^/]+\.pdf$"}],
                  dest="01-medical/pdf/wtnd/")
        self.item("t-other", [{"crawl": f"{self.base}/list/", "pattern": r"/pdf/en_[a-z]+_\d+/[^/]+\.pdf$",
                               "exclude": ["/pdf/en_(wtnd|cgeh)_"], "folders": True}], dest="01-medical/pdf/other/")
        self.item("t-parks", [{"crawl": f"{self.base}/list/", "pattern": r"en_dvc_", "into": "dvc"},
                              {"crawl": f"{self.base}/list/", "pattern": r"en_cgeh_", "into": "cgeh"}],
                  dest="02-maps/parks/")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(p.name for p in self.store("t-wtnd").iterdir()),
                         ["en_wtnd_2025_01.pdf", "en_wtnd_2025_02.pdf"])
        self.assertTrue(self.store("t-other", "en_dvc_2025", "en_dvc_2025_01.pdf").is_file())
        self.assertFalse(self.store("t-other", "en_cgeh_2012").exists())
        self.assertTrue(self.content("01-medical/pdf/other/en_dvc_2025/en_dvc_2025_01.pdf").is_symlink())
        self.assertTrue(self.content("02-maps/parks/dvc/en_dvc_2025_01.pdf").is_symlink())    # into: one folder each
        self.assertTrue(self.content("02-maps/parks/cgeh/en_cgeh_2012_01.pdf").is_symlink())
        self.items.pop()

        # a new edition replaces the old files: the old ones are no longer linked, and cleanup lists them
        self.put("pdf/en_wtnd_2026/en_wtnd_2026_01.pdf", PDF2)
        self.put("list/index.html", '<a href="/pdf/en_wtnd_2026/en_wtnd_2026_01.pdf">x</a>')
        self.items.pop()
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.content("01-medical/pdf/wtnd/en_wtnd_2026_01.pdf").is_symlink())
        self.assertFalse(self.content("01-medical/pdf/wtnd/en_wtnd_2025_01.pdf").exists())
        # a file a person saved into the item's folder is still linked
        self.store("t-wtnd", "extra.pdf").write_bytes(PDF)
        rc, out = self.run_stage("link")
        self.assertTrue(self.content("01-medical/pdf/wtnd/extra.pdf").is_symlink())
        self.write_manifest()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            stage.main(["--manifest", str(self.manifest), "--root", str(self.root), "cleanup"])
        self.assertIn("downloads/t-wtnd/en_wtnd_2025_01.pdf  (not a current file of its item)", out.getvalue())
        self.assertNotIn("extra.pdf", out.getvalue())

    def test_crawl_link_texts_name_the_pdfs(self):
        # DEV A1 2026-12-19 (Q1, Q5): a PDF without a real Title of its own is named by its link's text on the
        # page it came from ("1 Words to midwives" -> "Chapter 1: Words to midwives"), in the page's order; a
        # `folders` crawl names each folder by the heading above its links; a `get` entry by its `title`.
        names = ("en_midw_2026/en_midw_2026_fm.pdf", "en_midw_2026/en_midw_2026_01.pdf",
                 "en_midw_2026/en_midw_2026_02.pdf", "en_dvc_2025/en_dvc_2025_01.pdf", "en_dvc_2025/en_dvc_2025_02.pdf")
        for name in names:
            self.put(f"pdf/{name}", PDF)
        self.put("guide/GUIDE01.pdf", PDF2)
        self.put("list/index.html",
                 '<h2>A Book for Midwives</h2><ul>'
                 '<li><a href="/pdf/en_midw_2026/en_midw_2026_fm.pdf"><img src="c.png"></a>'
                 '<a href="/pdf/en_midw_2026/en_midw_2026_fm.pdf">Front Matter &amp; Contents</a></li>'
                 '<li><a href="/pdf/en_midw_2026/en_midw_2026_02.pdf">2 Treating   health problems</a></li>'
                 '<li><a href="/pdf/en_midw_2026/en_midw_2026_01.pdf">1 Words to <b>midwives</b></a></li></ul>'
                 '<h2>Disabled <i>Village</i> Children</h2>'
                 '<a href="/pdf/en_dvc_2025/en_dvc_2025_01.pdf">1 Introduction</a>'
                 '<a href="/pdf/en_dvc_2025/en_dvc_2025_02.pdf">Download</a>')        # not a name: none kept
        self.folders = {"medical": "01-medical/", "food": "04-food/"}
        self.item("t-midw", [{"crawl": f"{self.base}/list/", "pattern": r"/pdf/en_midw_\d+/[^/]+\.pdf$"}],
                  dest="01-medical/pdf/midw/", category="medical", title="A Book for Midwives")
        self.item("t-other", [{"crawl": f"{self.base}/list/", "pattern": r"/pdf/en_[a-z]+_\d+/[^/]+\.pdf$",
                               "exclude": ["/pdf/en_midw_"], "folders": True}],
                  dest="01-medical/pdf/other/", category="medical", title="More books")
        self.item("t-can", [{"get": f"{self.base}/guide/GUIDE01.pdf", "title": "Guide 1: Principles of home canning"},
                            {"get": f"{self.base}/pdf/en_dvc_2025/en_dvc_2025_01.pdf", "save_as": "intro.pdf",
                             "title": "Introduction"}],
                  dest="04-food/pdf/canning/", title="Home canning")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        med = json.loads(self.content("01-medical/titles.json").read_text())["titles"]
        self.assertEqual(med["01-medical/pdf/midw/en_midw_2026_fm.pdf"], {"title": "Front Matter & Contents",
                                                                          "about": "", "n": 0})
        self.assertEqual(med["01-medical/pdf/midw/en_midw_2026_02.pdf"],
                         {"title": "Chapter 2: Treating health problems", "about": "", "n": 1})
        self.assertEqual(med["01-medical/pdf/midw/en_midw_2026_01.pdf"]["title"], "Chapter 1: Words to midwives")
        self.assertEqual(med["01-medical/pdf/other/en_dvc_2025"], {"title": "Disabled Village Children", "about": ""})
        self.assertEqual(med["01-medical/pdf/other/en_dvc_2025/en_dvc_2025_01.pdf"]["title"],
                         "Chapter 1: Introduction")
        self.assertNotIn("01-medical/pdf/other/en_dvc_2025/en_dvc_2025_02.pdf", med)     # the page shows its file name
        food = json.loads(self.content("04-food/titles.json").read_text())["titles"]
        self.assertEqual(food["04-food/pdf/canning/GUIDE01.pdf"],
                         {"title": "Guide 1: Principles of home canning", "about": "", "n": 0})
        self.assertEqual(food["04-food/pdf/canning/intro.pdf"]["n"], 1)
        state = json.loads((self.root / "work" / "store.json").read_text())
        self.assertEqual(state["labels"]["t-other"]["groups"], {"en_dvc_2025": "Disabled Village Children"})
        # `plan` reads the page again (no download): a renamed chapter is kept in store.json at once.
        self.put("list/index.html", '<a href="/pdf/en_midw_2026/en_midw_2026_01.pdf">1 Kind words</a>')
        rc, out = self.run_stage("plan")
        state = json.loads((self.root / "work" / "store.json").read_text())
        self.assertEqual(state["labels"]["t-midw"]["titles"], {"en_midw_2026_01.pdf": ["1 Kind words", "link"]})

    def test_crawl_with_no_match_fails(self):
        self.put("list/index.html", "<p>nothing</p>")
        self.item("t-crawl", [{"crawl": f"{self.base}/list/", "pattern": r"\.pdf$"}])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1)
        self.assertIn("has the page changed?", out)

    # archives ----------------------------------------------------------------------------------

    def test_npm_package_checked_and_unpacked(self):
        tarball = tgz({"package/dist/lib.js": b"js", "package/dist/lib.css": b"css",
                       "package/src/x.ts": b"src", "package/LICENSE": b"MIT"})
        integrity = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode()
        tar_url = self.put("npm/lib-1.0.0.tgz", tarball)
        self.put("registry/lib/1.0.0", json.dumps({"dist": {"tarball": tar_url, "integrity": integrity}}))
        self.put("registry/@scope/other/2.0.0",          # the server decodes %2f
                 json.dumps({"dist": {"tarball": tar_url, "integrity": "sha512-" + base64.b64encode(b"x" * 64).decode()}}))
        self.item("t-viewer", [{"npm": "lib@1.0.0", "registry": f"{self.base}/registry/", "into": "lib",
                                "keep": ["dist/lib.js", "LICENSE"]}], dest="02-maps/viewer/", format="HTML/JS")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.store("t-viewer", "lib", "dist", "lib.js").read_bytes(), b"js")
        self.assertTrue(self.store("t-viewer", "lib", "LICENSE").is_file())
        self.assertFalse(self.store("t-viewer", "lib", "dist", "lib.css").exists())
        self.assertTrue(self.content("02-maps/viewer/lib/dist/lib.js").is_symlink())
        self.assertIn("02-maps/viewer/lib/LICENSE", self.content("CHECKSUMS.sha256").read_text())

        self.items[0]["latest_rule"]["files"] = [{"npm": "@scope/other@2.0.0", "registry": f"{self.base}/registry/"}]
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1)
        self.assertIn("does not match the registry's published sha512", out)

    def test_zip_strip_and_unsafe_paths(self):
        self.put("a.zip", zipped({"assets-main/fonts/a.pbf": b"font", "assets-main/README.md": b"r",
                                  "assets-main/../evil.txt": b"no", "assets-main/sprites/s.png": b"png"}))
        self.item("t-zip", [{"zip": f"{self.base}/a.zip", "into": "assets", "strip": 1, "keep": ["fonts/", "sprites/"]}],
                  dest="02-maps/viewer/", format="HTML/JS")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.store("t-zip", "assets", "fonts", "a.pbf").read_bytes(), b"font")
        self.assertTrue(self.store("t-zip", "assets", "sprites", "s.png").is_file())
        self.assertFalse(self.store("t-zip", "assets", "README.md").exists())
        self.assertFalse((self.tmp / "evil.txt").exists())
        self.assertFalse(any(p.name == "evil.txt" for p in self.root.rglob("*")))

    def test_zip_content_sha256(self):
        files = {"assets-abc/fonts/a.pbf": b"font", "assets-abc/sprites/s.png": b"png"}
        self.put("p.zip", zipped(files))
        want = hashlib.sha256((f"{hashlib.sha256(b'font').hexdigest()}  fonts/a.pbf\n"
                               f"{hashlib.sha256(b'png').hexdigest()}  sprites/s.png\n").encode()).hexdigest()
        self.item("t-pin", [{"zip": f"{self.base}/p.zip", "into": "assets", "strip": 1, "content_sha256": want}],
                  dest="02-maps/viewer/", format="HTML/JS")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(fetch.tree_sha256(self.store("t-pin", "assets")), want)
        # Upstream changes one font: the pinned hash no longer matches, the download fails and keeps nothing.
        self.put("p.zip", zipped({**files, "assets-abc/fonts/a.pbf": b"changed"}))
        shutil.rmtree(self.store("t-pin"))
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1, out)
        self.assertIn("do not match the pinned content_sha256", out)
        self.assertFalse(self.store("t-pin", "assets", "fonts", "a.pbf").exists())

    # USGS, pmtiles, Organic Maps ---------------------------------------------------------------

    def region(self):
        p = self.tmp / "square.geojson"
        p.write_text(json.dumps({"type": "Feature", "geometry": {
            "type": "Polygon", "coordinates": [[[-75, 39], [-74, 39], [-74, 40], [-75, 40], [-75, 39]]]}}))
        return p

    def test_usgs_newest_quad_inside_region(self):
        for name in ("NJ_A_2014.pdf", "NJ_A_2016.pdf", "NJ_B_2016.pdf", "NJ_far_2016.pdf"):
            self.put(f"topo/{name}", PDF)

        def q(name, date, minx, miny):
            return {"title": name, "publicationDate": date, "downloadURL": f"{self.base}/topo/{name}",
                    "sizeInBytes": len(PDF), "boundingBox": {"minX": minx, "maxX": minx + 0.125,
                                                             "minY": miny, "maxY": miny + 0.125}}
        items = [q("NJ_A_2014.pdf", "2014-01-01", -74.5, 39.5), q("NJ_A_2016.pdf", "2016-10-25", -74.5, 39.5),
                 q("NJ_B_2016.pdf", "2016-10-25", -74.06, 39.94),     # overlaps the corner
                 q("NJ_far_2016.pdf", "2016-10-25", -72, 41)]          # outside the region
        self.put("tnm/index.html", json.dumps({"total": 4, "items": items}))
        self.item("t-topo", [{"usgs": str(self.region()), "api": f"{self.base}/tnm/"}], dest="02-maps/topo/")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(p.name for p in self.store("t-topo").iterdir()), ["NJ_A_2016.pdf", "NJ_B_2016.pdf"])

    def test_region_geometry(self):
        poly = [[[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]]
        self.assertTrue(fetch.rect_touches(poly, 2, 2, 3, 3))           # inside
        self.assertTrue(fetch.rect_touches(poly, -1, -1, 11, 11))       # around
        self.assertTrue(fetch.rect_touches(poly, 9, 4, 12, 5))          # across an edge
        self.assertFalse(fetch.rect_touches(poly, 11, 11, 12, 12))      # outside
        for name in ("camden-burlington", "new-jersey", "northeast", "us"):
            path, polys = fetch.load_region(f"{name}.geojson")
            self.assertTrue(polys, name)
        _, nj = fetch.load_region("camden-burlington.geojson")
        self.assertTrue(fetch.point_in_polys(-75.12, 39.926, nj))        # Camden, NJ
        self.assertFalse(fetch.point_in_polys(-74.2, 40.7, nj))         # Newark

    def test_pmtiles_extract_and_missing_tool(self):
        self.put("builds.json", json.dumps([{"key": "20261130.pmtiles"}, {"key": "20261202.pmtiles"},
                                            {"key": "notes.txt"}]))
        self.item("t-map", [{"pmtiles": "protomaps", "builds": f"{self.base}/builds.json", "base": "https://example.invalid/",
                             "region": str(self.region()), "maxzoom": 15, "save_as": "ne.pmtiles"}],
                  dest="02-maps/streets/", format="PMTiles")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1)
        self.assertIn("`pmtiles` program is not installed", out)
        rc, out = self.run_stage("manual")
        self.assertIn("go-pmtiles/releases", out)                      # the failure shows up as a hand step

        self.fake_tool("pmtiles", "open(sys.argv[3], 'w').write(' '.join(sys.argv[1:]))\n")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        args = self.store("t-map", "ne.pmtiles").read_text()
        self.assertIn("extract https://example.invalid/20261202.pmtiles", args)
        self.assertIn("--maxzoom=15", args)
        self.assertIn(f"--region={self.region()}", args)
        rc, out = self.run_stage("manual")
        self.assertIn("0 hand steps", out)                             # the failure is cleared

    def test_organic_maps_apk_and_maps(self):
        countries = {"v": 261110, "id": "Countries", "g": [
            {"id": "United States", "g": [{"id": "US_New Jersey_North", "s": 3}, {"id": "US_New Jersey_South", "s": 3},
                                          {"id": "US_Ohio", "s": 3}]}]}
        apk = zipped({"assets/countries.json": json.dumps(countries), "classes.dex": os.urandom(5000)})
        self.put("fdroid/api.json", json.dumps({"suggestedVersionCode": 42}))
        self.put("repo/app.organicmaps_42.apk", apk)
        self.put("cdn/maps/261110/US_New Jersey_North.mwm", b"mwm")
        self.put("cdn/maps/261110/US_New Jersey_South.mwm", b"mwm")
        self.item("t-om", [{"organicmaps": ["US_New Jersey_.*"], "fdroid": f"{self.base}/fdroid/api.json",
                            "repo": f"{self.base}/repo/", "servers": [f"{self.base}/cdn/"]}],
                  dest="02-maps/phone/", format="APK + MWM")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.store("t-om", "app.organicmaps_42.apk").read_bytes(), apk)
        self.assertEqual(sorted(p.name for p in self.store("t-om", "maps-261110").iterdir()),
                         ["US_New Jersey_North.mwm", "US_New Jersey_South.mwm"])

    # failures become guided hand steps ---------------------------------------------------------

    def test_failed_entry_becomes_a_guide_step_with_pickup(self):
        self.put("docs/a.pdf", PDF)
        self.put("forbidden/index.html", "no")
        self.item("t-mixed", [{"get": f"{self.base}/docs/a.pdf"},
                              {"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "stacks.pdf",
                               "do": "Click Download on the page."}])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1, out)
        self.assertTrue(self.content("04-food/pdf/a.pdf").is_symlink())   # the good entry still worked
        rc, out = self.run_stage("manual")
        self.assertIn("1 hand steps for usb128 (1 still to do)", out)
        self.assertIn("Click Download on the page.", out)
        self.assertIn(f"save:   {self.store('t-mixed')}/", out)
        self.assertIn("name:   stacks.pdf", out)

        def drop(n_left):                                  # the "browser" saves files while we wait
            if n_left == 2:
                (self.downloads / "cdc_252303_DS1.pdf.crdownload").write_bytes(b"half")
            if n_left == 1:
                (self.downloads / "cdc_252303_DS1.pdf.crdownload").unlink()
                (self.downloads / "cdc_252303_DS1.pdf").write_bytes(PDF2)
        (self.downloads / "old.pdf").write_bytes(PDF)      # was already there: never moved
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open",
                                 answers=["", ""], on_input=drop)
        self.assertEqual(rc, 0, out)
        self.assertIn("still downloading", out)
        self.assertEqual(self.store("t-mixed", "stacks.pdf").read_bytes(), PDF2)
        self.assertTrue((self.downloads / "old.pdf").exists())
        self.assertTrue(self.content("04-food/pdf/stacks.pdf").is_symlink())  # guide links at the end
        rc, out = self.run_stage("manual")
        self.assertIn("(0 still to do)", out)

    def test_guide_takes_a_file_saved_straight_into_the_save_folder(self):
        # DEV (2026-12-08): saved the PDF into the "save:" folder under the browser's name; Enter said "no new
        # file in ~/Downloads/ yet" and a re-run of `guide` asked for the same step again.
        self.put("docs/a.pdf", PDF)
        self.put("forbidden/index.html", "no")
        self.item("t-mixed", [{"get": f"{self.base}/docs/a.pdf"},
                              {"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "stacks.pdf"}])
        self.run_stage("download", "--quiet")
        drop = lambda n: (self.store("t-mixed") / "cdc_252303_DS1.pdf").write_bytes(PDF2)  # noqa: E731
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open",
                                 answers=[""], on_input=drop)
        self.assertEqual(rc, 0, out)
        self.assertIn("found cdc_252303_DS1.pdf in", out)
        self.assertNotIn("no new", out)
        self.assertEqual(self.store("t-mixed", "stacks.pdf").read_bytes(), PDF2)
        self.assertFalse((self.store("t-mixed") / "cdc_252303_DS1.pdf").exists())
        self.assertEqual(self.store("t-mixed", "a.pdf").read_bytes(), PDF)   # downloaded file left alone
        self.assertTrue(self.content("04-food/pdf/stacks.pdf").is_symlink())
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open")
        self.assertIn("Nothing to fetch by hand", out)

    def test_rerun_of_guide_uses_a_file_saved_earlier_under_another_name(self):
        self.put("forbidden/index.html", "no")
        self.item("t-one", [{"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "x.pdf"}])
        self.run_stage("download", "--quiet")
        self.store("t-one").mkdir(parents=True, exist_ok=True)               # `manual` makes it
        (self.store("t-one") / "Some Manual (1).pdf").write_bytes(PDF2)     # saved, then `s` pressed
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open")
        self.assertEqual(rc, 0, out)
        self.assertIn("Found Some Manual (1).pdf saved by hand: renamed to", out)
        self.assertIn("Nothing to fetch by hand", out)
        self.assertEqual(self.store("t-one", "x.pdf").read_bytes(), PDF2)
        # `link` (and so make-stick) picks it up the same way
        self.item("t-two", [{"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "y.pdf"}])
        self.run_stage("download", "--quiet")
        self.store("t-two").mkdir(parents=True, exist_ok=True)
        (self.store("t-two") / "browser-name.pdf").write_bytes(PDF)
        rc, out = self.run_stage("link")
        self.assertEqual(self.store("t-two", "y.pdf").read_bytes(), PDF, out)
        self.assertTrue(self.content("04-food/pdf/y.pdf").is_symlink())
        self.assertFalse(self.content("04-food/pdf/browser-name.pdf").exists())

    def test_guide_does_not_guess_between_two_steps_sharing_a_folder(self):
        self.put("forbidden/index.html", "no")
        self.item("t-two", [{"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "a.pdf"},
                            {"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "b.pdf"}])
        self.run_stage("download", "--quiet")
        self.store("t-two").mkdir(parents=True, exist_ok=True)
        (self.store("t-two") / "old.pdf").write_bytes(PDF)                 # which step is it? unknown
        (self.store("t-two") / "web.pdf").write_bytes(b"<html>login</html>")
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", answers=["", "q"])
        self.assertIn("NOTE t-two: 2 files saved by hand", out)
        self.assertIn("several files in", out)                             # Enter: asks to rename one
        self.assertFalse(self.store("t-two", "a.pdf").exists())
        self.assertFalse(self.store("t-two", "b.pdf").exists())
        (self.store("t-two") / "old.pdf").unlink()
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", answers=["", "q"])
        self.assertIn("web.pdf is not a PDF (a web page?); not used. Try again.", out)

    def refresh_item(self):
        self.put("forbidden/index.html", "no")
        self.item("t-one", [{"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "x.pdf"}])
        self.run_stage("download", "--quiet")
        self.store("t-one").mkdir(parents=True, exist_ok=True)
        self.store("t-one", "x.pdf").write_bytes(PDF)                       # the copy saved earlier

    def replaced(self):
        folder = self.root / "work" / "replaced" / "t-one"
        return sorted(folder.iterdir()) if folder.is_dir() else []

    def test_guide_refresh_keeps_one_copy_of_the_same_file(self):
        # DEV A1 2026-12-08: `guide --refresh` compares a new download byte for byte with the file it has.
        self.refresh_item()
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open")
        self.assertIn("Nothing to fetch by hand", out)                    # without --refresh: done, not shown
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-one",
                                 answers=[""], on_input=lambda n: (self.downloads / "x (1).pdf").write_bytes(PDF))
        self.assertEqual(rc, 0, out)
        self.assertIn("Step 1 of 1", out)
        self.assertIn("the same, byte for byte, as the x.pdf you already have", out)
        self.assertFalse((self.downloads / "x (1).pdf").exists())
        self.assertEqual(self.store("t-one", "x.pdf").read_bytes(), PDF)
        self.assertEqual(self.replaced(), [])
        self.assertEqual(sorted(p.name for p in self.store("t-one").iterdir()), ["x.pdf"])

    def test_guide_refresh_puts_a_newer_file_in_place_and_keeps_the_old_one_off_the_drive(self):
        self.refresh_item()
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-one",
                                 answers=[""], on_input=lambda n: (self.downloads / "new.pdf").write_bytes(PDF2))
        self.assertEqual(rc, 0, out)
        self.assertIn("different from the old x.pdf: the new one is in place", out)
        self.assertEqual(self.store("t-one", "x.pdf").read_bytes(), PDF2)
        old = self.replaced()
        self.assertEqual(len(old), 1, out)
        self.assertEqual(old[0].read_bytes(), PDF)
        self.assertTrue(old[0].name.startswith("x.") and old[0].name.endswith(".pdf"))
        self.assertEqual(os.path.realpath(self.content("04-food/pdf/x.pdf")), str(self.store("t-one", "x.pdf")))
        self.assertFalse(any("replaced" in str(p) for p in self.content().rglob("*")))

    def test_guide_refresh_uses_a_newer_file_already_saved_under_another_name(self):
        # the gap DEV asked about: a newer PDF saved next to the old one under the browser's name
        self.refresh_item()
        (self.store("t-one") / "x-2026-edition.pdf").write_bytes(PDF2)
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-one",
                                 answers=[""])
        self.assertIn("found x-2026-edition.pdf in", out)
        self.assertIn("different from the old x.pdf", out)
        self.assertEqual(self.store("t-one", "x.pdf").read_bytes(), PDF2)
        self.assertEqual(sorted(p.name for p in self.store("t-one").iterdir()), ["x.pdf"])

    def test_guide_refresh_notices_a_file_saved_over_the_old_one(self):
        self.refresh_item()

        def overwrite(n):
            time.sleep(0.01)
            self.store("t-one", "x.pdf").write_bytes(PDF2)
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-one",
                                 answers=[""], on_input=overwrite)
        self.assertIn("found x.pdf saved in", out)
        self.assertIn("(saved over the old one, so it is not kept)", out)

    def test_guide_refresh_of_folder_steps_and_automatic_items(self):
        self.item("t-parks", None, dest="02-maps/parks/", url="https://example.invalid/",
                  latest_rule={"type": "page", "how": "by hand"},
                  steps=[{"open": "https://example.invalid/acad", "do": "Save the PDFs", "into": "acad",
                          "expect": "*.pdf", "label": "Acadia"}])
        self.store("t-parks", "acad").mkdir(parents=True)
        self.store("t-parks", "acad", "map.pdf").write_bytes(PDF)
        self.store("t-parks", "acad", "trails.pdf").write_bytes(PDF2)

        def drop(n):
            (self.downloads / "map.pdf").write_bytes(PDF + b"new")          # a newer map
            (self.downloads / "trails-copy.pdf").write_bytes(PDF2)          # the same trails PDF again
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-parks",
                                 answers=[""], on_input=drop)
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(p.name for p in self.store("t-parks", "acad").iterdir()), ["map.pdf", "trails.pdf"])
        self.assertEqual(self.store("t-parks", "acad", "map.pdf").read_bytes(), PDF + b"new")
        self.assertIn("trails.pdf: the same, byte for byte", out)
        self.assertTrue((self.root / "work" / "replaced" / "t-parks" / "acad").is_dir())
        self.put("docs/a.pdf", PDF)
        self.item("t-auto", [{"get": f"{self.base}/docs/a.pdf"}])
        self.run_stage("download", "--quiet")
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-auto")
        self.assertIn("Download the newest version of a.pdf.", out)     # `download` never refetches a.pdf
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "nope")
        self.assertNotEqual(rc, 0, out)                                  # die(): message on stderr

    # DEV 2026-12-08: a newer PFA guide saved over the old file, or as "pfa_field_operations_guide (1).pdf",
    # was not noticed. The PFA guide is an automatic item, which `--refresh` could not refresh at all.

    def auto_item(self):
        self.put("docs/pfa_field_operations_guide.pdf", PDF)
        self.item("t-pfa", [{"page": f"{self.base}/docs/", "pdf": r"field_operations_guide[^/]*\.pdf$"}])
        self.put("docs/index.html", '<a href="pfa_field_operations_guide.pdf">PFA</a>')
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        return self.store("t-pfa", "pfa_field_operations_guide.pdf")

    def test_refresh_of_an_automatic_item_noticing_a_file_saved_over_the_old_one(self):
        old = self.auto_item()
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-pfa",
                                 answers=[""], on_input=lambda n: old.write_bytes(PDF2))
        self.assertEqual(rc, 0, out)
        self.assertIn("found pfa_field_operations_guide.pdf saved in", out)
        self.assertIn("saved over the old one", out)
        self.assertEqual(old.read_bytes(), PDF2)
        rc, out = self.run_stage("download", "--quiet")                    # keeps DEV's newer copy
        self.assertEqual(rc, 0, out)
        self.assertEqual(old.read_bytes(), PDF2)
        self.assertEqual(self.content("04-food/pdf/pfa_field_operations_guide.pdf").read_bytes(), PDF2)

    def test_refresh_takes_a_browser_numbered_copy_from_downloads(self):
        old = self.auto_item()
        (self.downloads / "pfa_field_operations_guide.pdf").write_bytes(PDF)  # last time's download still there
        drop = lambda n: (self.downloads / "pfa_field_operations_guide (1).pdf").write_bytes(PDF2)  # noqa: E731
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-pfa",
                                 answers=[""], on_input=drop)
        self.assertEqual(rc, 0, out)
        self.assertIn("different from the old pfa_field_operations_guide.pdf", out)
        self.assertEqual(old.read_bytes(), PDF2)
        self.assertEqual(sorted(p.name for p in self.store("t-pfa").iterdir()), ["pfa_field_operations_guide.pdf"])
        replaced = list((self.root / "work" / "replaced" / "t-pfa").iterdir())
        self.assertEqual([p.read_bytes() for p in replaced], [PDF])

    def test_refresh_takes_a_browser_numbered_copy_saved_in_the_store_folder(self):
        old = self.auto_item()
        drop = lambda n: (old.parent / "pfa_field_operations_guide (1).pdf").write_bytes(PDF2)  # noqa: E731
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", "--refresh", "t-pfa",
                                 answers=[""], on_input=drop)
        self.assertEqual(rc, 0, out)
        self.assertIn("found pfa_field_operations_guide (1).pdf", out)
        self.assertEqual(old.read_bytes(), PDF2)
        self.assertEqual(sorted(p.name for p in old.parent.iterdir()), ["pfa_field_operations_guide.pdf"])

    def test_link_folds_a_numbered_copy_into_the_file_it_copies(self):
        old = self.auto_item()
        (old.parent / "pfa_field_operations_guide(1).pdf").write_bytes(PDF)   # Firefox style, the same file
        (old.parent / "pfa_field_operations_guide (2).pdf").write_bytes(PDF2)  # a newer one
        rc, out = self.run_stage("link")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(p.name for p in old.parent.iterdir()), ["pfa_field_operations_guide.pdf"])
        self.assertEqual(old.read_bytes(), PDF2)
        self.assertEqual(sorted(p.name for p in self.content("04-food/pdf").iterdir()),
                         ["pfa_field_operations_guide.pdf"])
        self.assertEqual(stage.base_name("a (12).pdf"), "a.pdf")
        self.assertEqual(stage.base_name("FM 3-05.70 (2002).pdf"), "FM 3-05.70 (2002).pdf")  # a year, not a copy
        self.assertEqual(stage.base_name("plain.pdf"), "plain.pdf")

    def test_refused_page_in_plan_can_be_fetched_by_hand(self):
        # make-stick stops after `plan` when a page is refused (ncvec.org at DEV's home, 2026-12-07). Before the
        # fix `guide` then had no step to show (only `download` saved them), and a file saved by hand did not
        # stop the next `plan` failing, so make-stick could never get past step 3.
        self.put("docs/a.pdf", PDF)
        self.put("forbidden/index.html", "no")
        self.item("t-pool", [{"get": f"{self.base}/docs/a.pdf"},
                             {"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "pool.pdf",
                              "do": "Download the newest pool PDF."}])
        rc, out = self.run_stage("plan")
        self.assertEqual(rc, 1, out)
        self.assertIn("HTTP 403: the site refused this program", out)
        self.assertFalse(self.store().exists())                       # plan downloads nothing
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open",
                                 answers=[""], on_input=lambda n: (self.downloads / "x.pdf").write_bytes(PDF2))
        self.assertEqual(rc, 0, out)
        self.assertIn("Download the newest pool PDF.", out)
        self.assertEqual(self.store("t-pool", "pool.pdf").read_bytes(), PDF2)
        rc, out = self.run_stage("plan")
        self.assertEqual(rc, 0, out)
        self.assertIn("NOTE t-pool:", out)
        self.assertIn("using pool.pdf already in the store", out)
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.content("04-food/pdf/pool.pdf").is_symlink())
        self.assertTrue(self.content("04-food/pdf/a.pdf").is_symlink())

    def test_refused_page_and_file_get_one_browser_like_retry(self):
        # ncvec.org refused the honest User-Agent at DEV's home (2026-12-07); DEV asked for a site-friendly way past.
        self.put("picky/pool.pdf", PDF)
        self.put("picky/index.html", '<a href="pool.pdf">Pool</a>')
        self.put("robots.txt", "User-agent: *\nDisallow: /private/\n")
        self.put("private/index.html", '<a href="x.pdf">x</a>')
        self.item("t-picky", [{"page": f"{self.base}/picky/", "pdf": r"pool\.pdf$", "save_as": "pool.pdf"},
                              {"page": f"{self.base}/private/", "pdf": r"\.pdf$", "save_as": "x.pdf"}])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1, out)                      # the robots.txt-disallowed entry still fails
        self.assertEqual(self.store("t-picky", "pool.pdf").read_bytes(), PDF)
        self.assertIn("asking once more the way a browser does", out)
        self.assertIn("browser-like retry: robots.txt asks programs not to fetch it", out)
        self.assertFalse(self.store("t-picky", "x.pdf").exists())

    def test_server_error_500_gets_the_browser_like_retry_too(self):
        """DEV A1 2026-12-20: nps.gov's Appalachian Trail page answered HTTP 500 to this program at DEV's home but
        opened in a browser; a 500 gets the same one site-friendly retry as 403, 429 and 503."""
        self.put("fussy/maps.htm", '<a href="/upload/APPA_Map.pdf">Map</a>')
        self.put("upload/APPA_Map.pdf", PDF)       # the file itself is served (curl retries a 500 for a minute)
        self.item("t-fussy", [{"crawl": f"{self.base}/fussy/maps.htm", "pattern": r"/APPA_Map\.pdf$",
                               "into": "appa"}], dest="02-maps/parks/")
        with mock.patch.object(fetch, "POLITE_WAIT", 0):
            rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.store("t-fussy", "appa", "APPA_Map.pdf").read_bytes(), PDF)

    def test_a_page_that_never_answers_fails_in_time(self):
        """DEV 2026-12-21: two extension.umaine.edu pages never answered and `plan` (make-stick step 3) waited 3
        hours in silence. A look-up now gives up after stage.PAGE_TIMEOUT and the item is reported."""
        self.put("silent/pubs.htm", '<a href="/docs/a.pdf">A</a>')
        self.put("docs/a.pdf", PDF)
        self.item("t-silent", [{"page": f"{self.base}/silent/pubs.htm", "pdf": r"a\.pdf$", "save_as": "a.pdf"}])
        log = self.tmp / "progress.log"
        start = time.monotonic()
        with mock.patch.object(stage, "PAGE_TIMEOUT", 1), \
                mock.patch.dict(os.environ, {"INFO_PREPPER_PROGRESS_LOG": str(log)}):
            rc, out = self.run_stage("plan")
        self.assertLess(time.monotonic() - start, 7, out)
        self.assertIn("look-up t-silent", log.read_text())     # tail -f shows which item is being looked up
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL t-silent", out)
        self.assertIn("did not answer in time", out)

    def test_javascript_check_page_is_read_with_headless_chrome(self):
        self.put("jscheck/index.html", "never served")
        self.put("docs/b.pdf", PDF2)
        self.fake_tool("fake-chrome", f"print('<html><a href=\"{self.base}/docs/b.pdf\">B</a></html>')\n")
        self.item("t-js", [{"page": f"{self.base}/jscheck/", "pdf": r"b\.pdf$", "save_as": "b.pdf"}])
        with mock.patch.object(fetch, "PRINTERS", ("fake-chrome",)):
            rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.store("t-js", "b.pdf").read_bytes(), PDF2)
        with mock.patch.object(fetch, "PRINTERS", ()):     # no Chrome: says what to install, guide step remains
            rc, out = self.run_stage("plan")
        self.assertIn("install Chrome or Chromium", out)

    def test_captcha_page_is_never_answered(self):
        self.put("jscheck/index.html", "x")
        with mock.patch.object(fetch.subprocess, "run", return_value=mock.Mock(
                returncode=0, stdout='<div class="g-recaptcha"></div>\n403', stderr="")):
            with self.assertRaisesRegex(RuntimeError, "CAPTCHA"):
                fetch.polite_text(f"{self.base}/jscheck/", 403)

    def test_curl_reason_names_the_http_status(self):
        self.assertEqual(stage.curl_reason(22, "curl: (22) The requested URL returned error: 429\n"),
                         "curl exit 22, HTTP 429: the site says too many requests; try again later")
        self.assertEqual(stage.curl_reason(6, "curl: (6) Could not resolve host: x"), "curl exit 6")

    def test_guide_for_manual_steps_into_folders(self):
        self.item("t-parks", None, dest="02-maps/parks/", url="https://example.invalid/",
                  latest_rule={"type": "page", "how": "by hand"},
                  steps=[{"open": "https://example.invalid/acad", "do": "Save the PDFs", "into": "acad",
                          "expect": "*.pdf", "label": "Acadia"},
                         {"open": "https://example.invalid/gett", "do": "Save the PDFs", "into": "gett",
                          "expect": "*.pdf", "label": "Gettysburg"}])
        self.item("t-plain", None, url="https://example.invalid/plain",
                  latest_rule={"type": "page", "how": "save the guide PDF"})

        def drop(n_left):
            if n_left == 3:                                # step 1: a PDF and a stray image
                (self.downloads / "acadia-map.pdf").write_bytes(PDF)
                (self.downloads / "photo.jpg").write_bytes(b"jpg")
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open",
                                 answers=["", "s", "q"], on_input=drop)
        self.assertEqual(rc, 0, out)
        self.assertIn("Step 1 of 3: Acadia", out)
        self.assertTrue(self.store("t-parks", "acad", "acadia-map.pdf").is_file())
        self.assertTrue((self.downloads / "photo.jpg").exists())       # not a *.pdf: left alone
        self.assertIn("skipped", out)
        self.assertIn("Stopped. 1 files moved", out)
        self.assertTrue(self.content("02-maps/parks/acad/acadia-map.pdf").is_symlink())
        rc, out = self.run_stage("manual")
        self.assertIn("3 hand steps for usb128 (2 still to do)", out)
        self.assertIn("[done] Step 1 of 3", out)
        self.assertIn("[todo] Step 2 of 3", out)

    def test_guide_rejects_a_web_page_saved_as_pdf(self):
        self.put("forbidden/index.html", "no")
        self.item("t-one", [{"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "x.pdf"}])
        self.run_stage("download", "--quiet")

        def drop(n_left):
            if n_left == 2:
                (self.downloads / "x.pdf").write_bytes(b"<html>login page</html>")
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open",
                                 answers=["", "q"], on_input=drop)
        self.assertIn("is not a PDF", out)
        self.assertFalse(self.store("t-one", "x.pdf").exists())

    def test_manual_and_guide_create_the_landing_folders(self):
        self.item("t-parks", None, dest="02-maps/parks/", url="https://example.invalid/",
                  latest_rule={"type": "page", "how": "by hand"},
                  steps=[{"open": "https://example.invalid/acad", "do": "Save the PDFs", "into": "acad"},
                         {"open": "https://example.invalid/gett", "do": "Save the PDFs", "into": "sub/gett"}])
        self.put("forbidden/index.html", "no")
        self.item("t-one", [{"page": f"{self.base}/forbidden/", "pdf": r"\.pdf$", "save_as": "deep/x.pdf"}])
        self.run_stage("download", "--quiet")                      # t-one fails and becomes a hand step
        self.assertTrue(self.store("t-parks").is_dir())            # the missing-items list makes it too
        shutil.rmtree(self.store("t-parks"))
        rc, out = self.run_stage("manual")
        self.assertEqual(rc, 0, out)
        for folder in (("t-parks", "acad"), ("t-parks", "sub", "gett"), ("t-one", "deep")):
            self.assertTrue(self.store(*folder).is_dir(), folder)
        self.assertIn("(folder ready)", out)
        shutil.rmtree(self.store("t-parks"))
        rc, out = self.run_stage("guide", "--downloads", str(self.downloads), "--no-open", answers=["q"])
        self.assertTrue(self.store("t-parks", "acad").is_dir())    # step 1 shown: its folder exists
        self.assertFalse(self.store("t-parks", "sub").exists())    # later steps are made when shown
        rc, out = self.run_stage("manual")                         # empty folders are not "done"
        self.assertIn("(3 still to do)", out)

    def test_new_downloads_ignores_old_and_partial_files(self):
        (self.downloads / "before.pdf").write_bytes(PDF)
        snap, started = stage.snapshot(self.downloads), time.time()
        (self.downloads / "new.pdf").write_bytes(PDF)
        (self.downloads / "big.zip.part").write_bytes(b"x")
        found, partial = stage.new_downloads(self.downloads, snap, started, "*.pdf")
        self.assertEqual([p.name for p in found], ["new.pdf"])
        self.assertEqual([p.name for p in partial], ["big.zip.part"])


class LinksTest(unittest.TestCase):
    def test_spaces_in_links_are_encoded(self):
        # ncvec.org links its question pools with literal spaces; curl refuses those (exit 3).
        html = '<a href="/downloads/2026 Pool Feb 19.pdf">x</a> <a href="b%20c.pdf">y</a>'
        self.assertEqual(fetch.links(html, "https://ncvec.org/index.php/p"),
                         ["https://ncvec.org/downloads/2026%20Pool%20Feb%2019.pdf", "https://ncvec.org/index.php/b%20c.pdf"])


class ManifestFetchTest(unittest.TestCase):
    """The real manifest's fetch entries are well formed (no network)."""

    def test_entries(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        for it in data["items"]:
            rule = it["latest_rule"]
            if rule["type"] == "fetch":
                self.assertTrue(rule.get("files"), it["id"])
                for entry in rule["files"]:
                    kind = fetch.entry_kind(entry)
                    if kind in ("print",):
                        self.assertTrue(entry.get("save_as", "").endswith(".pdf"), it["id"])
                    for key in ("pattern", "pdf"):
                        if key in entry:
                            re.compile(entry[key])
                    if kind in ("usgs",):
                        fetch.load_region(entry["usgs"])
                    if kind == "pmtiles":
                        fetch.load_region(entry["region"])
            for step in it.get("steps") or []:
                self.assertTrue(step.get("open") and step.get("do"), it["id"])
            if len(it.get("steps") or []) > 1:
                self.assertTrue(all(s.get("into") for s in it["steps"]), f"{it['id']}: each step needs into:")

    def test_zips_pinned(self):
        """Regression guard (2026-12-06): basemaps-assets came from the moving `main` branch, so an upstream
        change could break the maps. Every zip must be a commit archive with a content_sha256."""
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        zips = [(it["id"], e) for it in data["items"] if it["latest_rule"]["type"] == "fetch"
                for e in it["latest_rule"]["files"] if fetch.entry_kind(e) == "zip"]
        self.assertTrue(zips)
        for item_id, entry in zips:
            self.assertNotIn("/refs/heads/", entry["zip"], item_id)
            if "github.com/" in entry["zip"]:
                self.assertRegex(entry["zip"], r"/archive/[0-9a-f]{40}\.zip$", item_id)
            self.assertRegex(str(entry.get("content_sha256", "")), r"^[0-9a-f]{64}$", item_id)

    def test_few_items_left_by_hand(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        manual = sorted(it["id"] for it in data["items"] if it.get("profiles") and not stage.is_auto(it))
        self.assertEqual(manual, [])            # ATP 4-02.11 became automatic on 2026-12-03


if __name__ == "__main__":
    unittest.main()
