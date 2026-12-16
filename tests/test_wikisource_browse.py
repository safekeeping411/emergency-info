#!/usr/bin/env python3
"""Tests for the Browse Wikisource lists (content/wikisource_browse.py), its fetch kind `wikisource`, the
`stage.py index` step and the page script (wikisource.js, with Node where installed).

Offline: a made-up category tree answered by a fake MediaWiki API (a function, and a local web server for the
stage.py download test), and a small ZIM made with zimwriterfs (skipped without zim-tools).

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import argparse
import contextlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
import pdf_index  # noqa: E402  pylint: disable=wrong-import-position
import stage  # noqa: E402  pylint: disable=wrong-import-position
import wikisource_browse as wb  # noqa: E402  pylint: disable=wrong-import-position

JS = REPO / "phase2" / "rootfs" / "usr" / "local" / "lib" / "emergency-info" / "wikisource.js"
NODE = shutil.which("node")
HAVE_ZIM = all(shutil.which(t) for t in ("zimwriterfs", "zimdump"))

ROOTS = [("Authors", ["Authors by era"]), ("Works", ["Works by genre"])]
# A made-up category tree: {category: ([(title, sort key)], [sub-categories])}. "Poetry" and "Odes" point at each
# other (Wikisource has such cycles), and "Deep 3" is one level below the depth limit used in the tests.
TREE = {
    "Authors by era": ([], ["Ancient authors", "Modern authors"]),
    "Ancient authors": ([("Author:Homer", "Homer"), ("Author:Sappho", "Sappho")], []),
    "Modern authors": ([("Author:Mark Twain", "Twain, Mark"), ("Author:Emily Dickinson", "Dickinson, Emily"),
                        ("Author:Not In Zim", "Zim, Not")], ["Deep 1"]),
    "Deep 1": ([], ["Deep 2"]),
    "Deep 2": ([("Author:Deep Two", "")], ["Deep 3"]),
    "Deep 3": ([("Author:Too Deep", "")], []),
    "Works by genre": ([], ["Poetry", "Lost works"]),
    "Poetry": ([("The Raven", ""), ("Leaves of Grass/Book 1", "")], ["Odes"]),
    "Odes": ([("Ode to a Nightingale", "")], ["Poetry"]),
    "Lost works": ([("A Lost Book", "")], []),
}
IN_ZIM = ["Author:Homer", "Author:Sappho", "Author:Mark_Twain", "Author:Emily_Dickinson", "Author:Deep_Two",
          "The_Raven", "Leaves_of_Grass/Book_1", "Ode_to_a_Nightingale"]


def api_reply(query, per_page=2):
    """The fake API's JSON answer to one categorymembers request (per_page members, then cmcontinue)."""
    cat = query["cmtitle"][0][len("Category:"):]
    pages, subs = TREE.get(cat, ([], []))
    rows = [{"ns": 14, "title": f"Category:{s}", "type": "subcat", "sortkeyprefix": ""} for s in subs]
    rows += [{"ns": 0, "title": t, "type": "page", "sortkeyprefix": k} for t, k in pages]
    start = int(query.get("cmcontinue", ["0"])[0])
    reply = {"batchcomplete": True, "query": {"categorymembers": rows[start:start + per_page]}}
    if start + per_page < len(rows):
        reply["continue"] = {"cmcontinue": str(start + per_page), "continue": "-||"}
    return json.dumps(reply)


class FakeApi:
    def __init__(self, busy=0):
        self.urls, self.busy = [], busy

    def __call__(self, url):
        self.urls.append(url)
        if self.busy:
            self.busy -= 1
            return json.dumps({"error": {"code": "maxlag", "info": "Waiting for a database server"}})
        return api_reply(parse_qs(urlparse(url).query))


def crawl(api=None, **kw):
    kw.setdefault("roots", ROOTS)
    kw.setdefault("depth", 2)
    return wb.crawl(api or FakeApi(), api="http://wiki.test/w/api.php", pause=0, log=lambda m: None,
                    sleep=lambda s: None, **kw)


def make_zim(folder, name, paths):
    """A small real ZIM holding one page per path (zimwriterfs keeps a file's name as its path)."""
    site = Path(folder) / ("site-" + name)
    for p in paths:
        f = site / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"<html><head><title>{p}</title></head><body>{p}</body></html>")
    (site / "index.html").write_text("<html><head><title>Home</title></head><body>home</body></html>")
    (site / "illustration.png").write_bytes(pdf_index.png_48())
    out = Path(folder) / name
    subprocess.run(["zimwriterfs", "--welcome=index.html", "--illustration=illustration.png", "--language=eng",
                    "--title=Wikisource", "--description=Test", "--longDescription=A made-up Wikisource",
                    "--creator=test", "--publisher=test", "--name=wikisource_en_all", str(site), str(out)],
                   capture_output=True, check=True)
    shutil.rmtree(site)
    return out


class CrawlTest(unittest.TestCase):
    def test_tree_pages_and_requests(self):
        api = FakeApi()
        data = crawl(api)
        self.assertEqual(data["format"], 1)
        self.assertEqual(data["roots"], [{"title": "Authors", "cats": ["Authors by era"]},
                                         {"title": "Works", "cats": ["Works by genre"]}])
        cats = data["cats"]
        self.assertEqual(cats["Authors by era"]["sub"], ["Ancient authors", "Modern authors"])
        # Authors lose the "Author:" prefix and are sorted by Wikisource's sort key (surname first).
        self.assertEqual(cats["Modern authors"]["pages"],
                         [["Author:Emily_Dickinson", "Emily Dickinson"], ["Author:Mark_Twain", "Mark Twain"],
                          ["Author:Not_In_Zim", "Not In Zim"]])
        self.assertEqual(cats["Poetry"]["pages"],
                         [["Leaves_of_Grass/Book_1", "Leaves of Grass/Book 1"], ["The_Raven", "The Raven"]])
        self.assertEqual(cats["Odes"]["sub"], ["Poetry"])            # the cycle is kept as a link, read once
        # Depth 2: "Deep 1" (level 2) is read, but its sub-category "Deep 2" is not followed; "Odes" (level 2)
        # still links "Poetry", which is read anyway.
        self.assertEqual(cats["Deep 1"], {"sub": [], "pages": []})
        self.assertNotIn("Deep 2", cats)
        # One request per page of results (2 members a page here), each with maxlag, nothing read twice.
        read = [parse_qs(urlparse(u).query)["cmtitle"][0] for u in api.urls]
        self.assertEqual(read.count("Category:Modern authors"), 2)
        self.assertEqual(read.count("Category:Poetry"), 2)
        self.assertEqual(len(set(read)), len(cats))
        self.assertTrue(all("maxlag=5" in u and "formatversion=2" in u for u in api.urls))

    def test_progress_lines(self):
        lines = []
        tree = {f"C{n}": ([], []) for n in range(60)}
        roots = [("Authors", sorted(tree))]
        with mock.patch.dict(TREE, tree):
            wb.crawl(FakeApi(), api="http://wiki.test/w/api.php", roots=roots, depth=1, pause=1.0,
                     log=lines.append, sleep=lambda s: None)
        found = [ln for ln in lines if "categories read" in ln]
        self.assertEqual(len(found), 2)          # every 25 categories
        self.assertIn("25 categories read, 35 queued (at most 4000 in all); at least 1 min left", found[0])

    def test_max_cats_and_pause(self):
        waits = []
        data = wb.crawl(FakeApi(), api="http://wiki.test/w/api.php", roots=ROOTS, depth=3, max_cats=4, pause=0.5,
                        log=lambda m: None, sleep=waits.append)
        self.assertEqual(len(data["cats"]), 4)        # breadth first: the two roots and their first children
        self.assertEqual(set(data["cats"]), {"Authors by era", "Works by genre", "Ancient authors", "Modern authors"})
        for c in data["cats"].values():
            self.assertTrue(set(c["sub"]) <= set(data["cats"]))  # no link to a category that was not read
        self.assertTrue(waits and all(w == 0.5 for w in waits))   # a pause before every request

    def test_maxlag_waits_then_goes_on(self):
        waits = []
        data = wb.crawl(FakeApi(busy=2), api="http://wiki.test/w/api.php", roots=ROOTS, depth=2, pause=0,
                        log=lambda m: None, sleep=waits.append)
        self.assertIn("Poetry", data["cats"])
        self.assertIn(5, waits)
        self.assertIn(10, waits)
        with self.assertRaisesRegex(RuntimeError, "busy"):
            crawl(FakeApi(busy=99))

    def test_api_error_stops(self):
        with self.assertRaisesRegex(RuntimeError, "badvalue"):
            crawl(lambda url: json.dumps({"error": {"code": "badvalue", "info": "no"}}))


class KeepInZimTest(unittest.TestCase):
    def test_only_pages_in_the_book_and_categories_that_hold_some(self):
        data = crawl(depth=3)
        kept = wb.keep_in_zim(data, set(IN_ZIM))
        cats = kept["cats"]
        self.assertEqual([p[0] for p in cats["Modern authors"]["pages"]], ["Author:Emily_Dickinson", "Author:Mark_Twain"])
        self.assertNotIn("Lost works", cats)          # its only work is not in the book
        self.assertEqual(cats["Works by genre"]["sub"], ["Poetry"])
        self.assertNotIn("Deep 3", cats)              # only "Too Deep", not in the book
        self.assertEqual(cats["Deep 1"]["sub"], ["Deep 2"])   # empty itself, but holds Deep 2's author
        self.assertEqual(cats["Odes"]["sub"], ["Poetry"])     # the cycle survives and does not loop
        self.assertEqual(wb.count(kept), (len(cats), len(IN_ZIM)))
        empty = wb.keep_in_zim(data, set())
        self.assertEqual(empty["cats"], {})
        self.assertEqual(empty["roots"], [{"title": "Authors", "cats": []}, {"title": "Works", "cats": []}])


@unittest.skipUnless(HAVE_ZIM, "needs zim-tools (zimwriterfs, zimdump)")
class IndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wsbrowse-"))
        self.content = self.tmp / "info"
        self.top = self.content / "05-wikipedia"
        (self.top / wb.FOLDER).mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_zim_paths(self):
        zim = make_zim(self.tmp, "t.zim", IN_ZIM)
        paths = wb.zim_paths(zim)
        self.assertTrue(set(IN_ZIM) <= paths)
        self.assertNotIn("Author:Not_In_Zim", paths)
        with self.assertRaises(RuntimeError):
            wb.zim_paths(self.tmp / "missing.zim")

    def test_index_profile_and_stage_step(self):
        self.assertIsNone(wb.index_profile(self.content))           # nothing downloaded yet
        raw = self.top / wb.FOLDER / wb.RAW
        wb.write_json(crawl(depth=3), raw)
        self.assertIsNone(wb.index_profile(self.content))           # no Wikisource book
        make_zim(self.top, "wikisource_en_all_maxi_2026-09.zim", IN_ZIM)
        info = wb.index_profile(self.content, log=lambda m: None)
        self.assertTrue(info["built"])
        self.assertEqual((info["pages"], info["all_pages"]), (8, 10))
        out = json.loads((self.top / wb.FOLDER / wb.FILTERED).read_text())
        self.assertEqual(out["format"], 2)
        self.assertNotIn("Lost works", out["cats"])
        self.assertIn("wikisource_en_all_maxi_2026-09.zim", out["zim"])
        # The index holds [sub-categories, page count, shard]; the pages are in browse-NN.json (64 files).
        subs, n, shard = out["cats"]["Modern authors"]
        self.assertEqual((subs, n), (["Deep 1"], 2))
        part = json.loads((self.top / wb.FOLDER / wb.SHARD.format(shard)).read_text())
        self.assertEqual(part["Modern authors"], [["Author:Emily_Dickinson", "Emily Dickinson"],
                                                  ["Author:Mark_Twain", "Mark Twain"]])
        self.assertEqual(len(list((self.top / wb.FOLDER).glob("browse-*.json"))), wb.SHARDS)
        self.assertFalse(wb.index_profile(self.content, log=lambda m: None)["built"])   # unchanged: not again
        self.assertTrue(wb.index_profile(self.content, log=lambda m: None, force=True)["built"])
        # stage.py index's step: one line with the counts, and it never fails the run for a missing item.
        args = argparse.Namespace(force=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(stage.index_wikisource(self.content, args, "usb64", "05-wikipedia"), 0)
            self.assertEqual(stage.index_wikisource(self.tmp / "none", args, "usb64", "05-wikipedia"), 0)
        self.assertIn("8 of 10 authors and works are in wikisource_en_all_maxi_2026-09.zim (unchanged)",
                      buf.getvalue())


class Api(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802
        body = api_reply(parse_qs(urlparse(self.path).query), per_page=500).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class DownloadTest(unittest.TestCase):
    """The `wikisource` fetch kind's API fallback through stage.py download and link, with a local fake API."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wsfetch-"))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = f"http://127.0.0.1:{self.server.server_port}/w/api.php"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp)

    def test_download_and_link(self):
        item = {"id": "wiki-wikisource-browse", "category": "wikipedia", "name": "Browse Wikisource", "tier": "nice",
                "profiles": ["usb128"], "format": "JSON", "url": "https://en.wikisource.org/", "file_name": "x",
                "license": "x", "size_mb": 1, "size_guess": True, "dest": "05-wikipedia/", "viewer": "web",
                "sha256": "", "latest_rule": {"type": "fetch", "files": [{"wikisource": self.api, "depth": 3,
                                                                          "pause": 0}]}}
        manifest = self.tmp / "manifest.yaml"
        manifest.write_text(yaml.safe_dump({"profiles": {"usb128": {"usb_gb": 128, "info_partition_gb": 96,
                                                                    "usable_gb": 93}}, "items": [item]}))
        root = self.tmp / "build"
        env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
        env["INFO_PREPPER_PROGRESS_LOG"] = str(self.tmp / "progress.log")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(wb, "ROOTS", ROOTS):
            rc = stage.main(["--manifest", str(manifest), "--root", str(root), "download", "--quiet",
                             "--profile", "usb128"])
        self.assertEqual(rc, 0, buf.getvalue())
        # DEV 2026-12-16: the build's own lines are held back until it ends, so it says what it is doing in
        # the progress report (and log) while it runs; before, the report said only "starting" for ~1 hour.
        log = (self.tmp / "progress.log").read_text()
        self.assertIn("wikisource-browse/: building (Wikisource category lists", log)
        self.assertIn("fetch: Wikisource category lists: started", log)
        stored = root / "downloads" / "wiki-wikisource-browse" / "wikisource-browse" / "categories.json.gz"
        data = wb.read_json(stored)
        self.assertEqual(wb.count(data), (len(TREE) - 1, 10))   # "Deep 3" is below depth 3
        link = root / "staging" / "usb128" / "info_partition" / "05-wikipedia" / "wikisource-browse" / "categories.json.gz"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), stored.resolve())


def sql_quote(text):
    if text is None:
        return "NULL"
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def write_dumps(folder, one_row_per_line=True):
    """Made-up enwikisource dumps (categorylinks, linktarget, page) holding TREE, plus a redirect, a Page: page
    and a title with a quote; and the dumps folder's listing page. Returns the three paths."""
    import gzip
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cats = sorted(set(TREE) | {c for _p, subs in TREE.values() for c in subs} | {"Unrelated"})
    page_rows, lt_rows, cl_rows = [], [], []
    ids = {}
    for n, c in enumerate(cats, 1):
        ids[("cat", c)] = 1000 + n
        page_rows.append((1000 + n, 14, c.replace(" ", "_"), 0))
        lt_rows.append((5000 + n, 14, c.replace(" ", "_")))
    lt_rows.append((9999, 0, "Not_a_category"))
    ns = {"Author:": 102}
    extra = {"Poetry": [("O'Neill's Ode", "", 0), ("Page:Scan.djvu/1", "", 0), ("Old Raven", "", 1)]}
    pid = 1
    for cat, (pages, subs) in TREE.items():
        for title, key, redirect in [(t, k, 0) for t, k in pages] + extra.get(cat, []):
            if title.startswith("Page:"):
                space, bare = 104, title[5:]
            else:
                space = next((v for k, v in ns.items() if title.startswith(k)), 0)
                bare = title.split(":", 1)[1] if space else title
            if (space, bare) not in ids:
                ids[(space, bare)] = pid
                page_rows.append((pid, space, bare.replace(" ", "_"), redirect))
                pid += 1
            cl_rows.append((ids[(space, bare)], key.upper(), key, "page", 5001 + cats.index(cat)))
        for sub in subs:
            cl_rows.append((ids[("cat", sub)], "", "", "subcat", 5001 + cats.index(cat)))
    cl_rows.append((ids[("cat", "Unrelated")], "", "", "subcat", 9999))

    def dump(table, cols, rows):
        values = ["(" + ",".join(str(v) if isinstance(v, int) else sql_quote(v) for v in r) + ")" for r in rows]
        body = (",\n".join(values) if one_row_per_line else ",".join(values))
        text = (f"-- MySQL dump\nCREATE TABLE `{table}` (\n  `x` int\n);\n"
                f"INSERT INTO `{table}` VALUES" + ("\n" if one_row_per_line else " ") + body + ";\n")
        path = folder / f"enwikisource-latest-{table}.sql.gz"
        path.write_bytes(gzip.compress(text.encode()))
        return path
    paths = {
        "page": dump("page", None, [(i, space, t, red, 0, "0.5", "20260101000000", None, 1, 10, "wikitext", None)
                                    for i, space, t, red in page_rows]),
        "linktarget": dump("linktarget", None, lt_rows),
        "categorylinks": dump("categorylinks", None, [(f, sk, "2025-01-01 00:00:00", pre, kind, 1, tgt)
                                                      for f, sk, pre, kind, tgt in cl_rows]),
    }
    (folder / "index.html").write_text("".join(
        f'<a href="enwikisource-latest-{t}.sql.gz">enwikisource-latest-{t}.sql.gz</a>   01-Dec-2026 18:26   123\n'
        for t in wb.DUMP_TABLES))
    return paths


class DumpsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wsdumps-"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_from_dumps(self):
        for one_per_line in (True, False):
            paths = write_dumps(self.tmp / str(one_per_line), one_per_line)
            data = wb.from_dumps(paths, roots=ROOTS, log=lambda m: None, fetched="2026-12-01")
            cats = data["cats"]
            self.assertEqual(data["fetched"], "2026-12-01")
            self.assertNotIn("Unrelated", cats)                     # not below the roots
            self.assertIn("Deep 3", cats)                           # every level (no depth given)
            self.assertEqual(cats["Modern authors"]["sub"], ["Deep 1"])
            self.assertEqual(cats["Modern authors"]["pages"],
                             [["Author:Emily_Dickinson", "Emily Dickinson"], ["Author:Mark_Twain", "Mark Twain"],
                              ["Author:Not_In_Zim", "Not In Zim"]])
            # The quote survives; Page: pages and redirects are left out.
            self.assertEqual([p[1] for p in cats["Poetry"]["pages"]],
                             ["Leaves of Grass/Book 1", "O'Neill's Ode", "The Raven"])
            self.assertEqual(cats["Odes"]["sub"], ["Poetry"])       # the cycle is kept as a link
            self.assertEqual(wb.count(data), (len(TREE), 12))
            shallow = wb.from_dumps(paths, roots=ROOTS, depth=2, log=lambda m: None)
            self.assertNotIn("Deep 2", shallow["cats"])

    def test_dump_date(self):
        html = (self.tmp / "x").write_text("") or ('<a href="enwikisource-latest-page.sql.gz">'
                                                  'enwikisource-latest-page.sql.gz</a>   01-Dec-2026 18:28   141415906')
        self.assertEqual(wb.dump_date(html, "page"), "2026-12-01")
        self.assertIsNone(wb.dump_date(html, "linktarget"))

    def test_download_cache_and_refresh(self):
        www = self.tmp / "www" / "enwikisource" / "latest"
        write_dumps(www)
        requests = []

        class Files(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):  # noqa: N802
                requests.append(self.path)
                return super().do_GET()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                 lambda *a, **k: Files(*a, directory=str(self.tmp / "www"), **k))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/enwikisource/latest/"
        item = {"id": "wiki-wikisource-browse", "category": "wikipedia", "name": "Browse Wikisource", "tier": "nice",
                "profiles": ["usb128"], "format": "JSON", "url": "https://en.wikisource.org/", "file_name": "x",
                "license": "x", "size_mb": 1, "size_guess": True, "dest": "05-wikipedia/", "viewer": "kiwix",
                "sha256": "", "latest_rule": {"type": "fetch", "files": [{"wikisource": url}]}}
        manifest = self.tmp / "manifest.yaml"
        manifest.write_text(yaml.safe_dump({"profiles": {"usb128": {"usb_gb": 128, "info_partition_gb": 96,
                                                                    "usable_gb": 93}}, "items": [item]}))
        root = self.tmp / "build"
        env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}

        def download():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(wb, "ROOTS", ROOTS):
                rc = stage.main(["--manifest", str(manifest), "--root", str(root), "download", "--quiet",
                                 "--profile", "usb128"])
            self.assertEqual(rc, 0, buf.getvalue())
            return buf.getvalue()
        out = download()
        stored = root / "downloads" / "wiki-wikisource-browse" / "wikisource-browse" / wb.RAW
        data = wb.read_json(stored)
        self.assertEqual((data["source"], data["fetched"]), ("dumps", "2026-12-01"))
        self.assertEqual(wb.count(data), (len(TREE), 12))
        cached = root / "work" / "wikisource-dumps" / "2026-12-01"
        self.assertEqual(sorted(p.name for p in cached.iterdir()),
                         sorted(wb.DUMP_FILE.format(table=t) for t in wb.DUMP_TABLES))
        self.assertIn("the Wikimedia dumps of 2026-12-01", out)
        # A second run keeps the stored lists (the cache); only the listing page is read.
        requests.clear()
        self.assertIn("already in the store", download())
        self.assertFalse([r for r in requests if r.endswith(".sql.gz")])
        # Once the lists are more than 30 days old they are built again, from the dumps kept in work/.
        wb.write_json(dict(data, fetched="2026-01-01"), stored)
        out = download()
        self.assertRegex(out, r"building it again: its lists are \d+ days old \(more than 30\)")
        self.assertFalse([r for r in requests if r.endswith(".sql.gz")])   # the dumps were not fetched again
        self.assertEqual(wb.read_json(stored)["fetched"], "2026-12-01")


@unittest.skipUnless(NODE, "node is not installed")
class ScriptTest(unittest.TestCase):
    def test_helpers(self):
        index = {"roots": [], "cats": {"Ancient authors": [[], 2, 5], "Modern authors": [["Deep 1"], 3, 7],
                                       "Deep 1": [["Deep 2"], 0, 1], "Poetry": [[], 1, 3],
                                       "African-American authors": [[], 90, 2], "Native American authors": [[], 5, 2],
                                       "American poets": [[], 3, 2], "American authors": [["American poets"], 40, 2]}}
        script = f"""
const ws = require({json.dumps(str(JS))});
const index = {json.dumps(index)};
console.log(JSON.stringify({{
  link: ws.kiwixLink("wikisource_en_all_maxi_2026-09", "Leaves_of_Grass/Book_1"),
  author: ws.kiwixLink("wikisource_en_all_maxi_2026-09", "Author:Mark_Twain"),
  search: ws.kiwixSearch("wikisource_en_all_maxi_2026-09", "mark twain"),
  shard: ws.shardUrl("/files/05-wikipedia/wikisource-browse/browse.json", 7),
  shard2: ws.shardUrl("/files/05-wikipedia/wikisource-browse/browse.json", 42),
  summary: ws.catSummary(index.cats["Modern authors"]),
  one: ws.catSummary(index.cats["Deep 1"]),
  cats: ws.searchCats(index, "AUTHORS"),
  first: ws.searchCats(index, "authors", 1),
  none: ws.searchCats(index, "  "),
  american: ws.searchCats(index, "american")
}}));
"""
        out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["link"], "/kiwix/content/wikisource_en_all_maxi_2026-09/Leaves_of_Grass/Book_1")
        self.assertEqual(out["author"], "/kiwix/content/wikisource_en_all_maxi_2026-09/Author%3AMark_Twain")
        self.assertEqual(out["search"], "/kiwix/search?books.name=wikisource_en_all_maxi_2026-09&pattern=mark%20twain")
        self.assertEqual(out["shard"], "/files/05-wikipedia/wikisource-browse/browse-07.json")
        self.assertEqual(out["shard2"], "/files/05-wikipedia/wikisource-browse/browse-42.json")
        self.assertEqual(out["summary"], "1 group \u00b7 3 titles")
        self.assertEqual(out["one"], "1 group")
        # Biggest first when the word fits every name alike, then names starting with the word first (DEV
        # 2026-12-16, VM check k: "american" listed "African-American ..." on top, alphabetically).
        self.assertEqual(out["cats"][:3], ["African-American authors", "American authors", "Native American authors"])
        self.assertEqual(out["first"], ["African-American authors"])
        self.assertEqual(out["none"], [])
        self.assertEqual(out["american"], ["American authors", "American poets", "Native American authors",
                                           "African-American authors"])

    def test_shard_names_match(self):
        # The page builds browse-NN.json names itself; they must be the ones write_browse writes.
        self.assertEqual(wb.SHARD.format(7), "browse-07.json")
        self.assertEqual(wb.SHARDS, 64)


class ManifestTest(unittest.TestCase):
    def test_item_on_every_profile_with_wikisource(self):
        data = yaml.safe_load((REPO / "content" / "manifest.yaml").read_text())
        items = {it["id"]: it for it in data["items"]}
        browse = items["wiki-wikisource-browse"]
        self.assertEqual(browse["latest_rule"]["files"][0]["wikisource"], wb.DUMPS)
        self.assertEqual(browse["dest"], "05-wikipedia/")
        have = set(items["wiki-wikisource-nopic"]["profiles"]) | set(items["wiki-wikisource-maxi"]["profiles"])
        self.assertEqual(set(browse["profiles"]), have)


if __name__ == "__main__":
    unittest.main()
