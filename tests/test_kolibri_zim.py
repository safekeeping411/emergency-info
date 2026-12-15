#!/usr/bin/env python3
"""Offline tests for the trimmed Kolibri ZIM (content/kolibri_zim.py, fetch kind `kolibri`, DEV A1 2026-12-10:
a household pick of Khan Academy for usb512). A made-up channel database stands in for Kolibri Studio's and
a fake podman for kolibri2zim; nothing is downloaded.

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
import fetch  # noqa: E402  pylint: disable=wrong-import-position
import kolibri_zim  # noqa: E402  pylint: disable=wrong-import-position

CHANNEL = "c" * 32
# (title, kind, files [(local id, bytes)], children)
TREE = ("Khan Academy (English - US curriculum)", "topic", [], [
    ("Math", "topic", [], [
        ("Algebra 1", "topic", [], [
            ("Slope", "video", [("v-slope", 3000)], []),
            ("Slope practice", "exercise", [("e-slope", 100)], [])]),
        ("Geometry", "topic", [], [
            ("Angles", "video", [("v-angles", 5000)], [])])]),
    ("Arts and humanities", "topic", [], [
        ("Art history", "topic", [], [
            ("Mona Lisa", "video", [("v-mona", 90000)], [])]),
        ("US history", "topic", [], [
            ("Shared video", "video", [("v-shared", 700)], [])])]),
    ("Life skills", "topic", [], [
        ("Personal finance", "topic", [], [
            ("Shared video", "video", [("v-shared", 700)], []),   # the same file as in US history
            ("Budget", "video", [("v-budget", 400)], [])])]),
])


def make_channel(path):
    """A miniature channel database with the tables and columns kolibri2zim and kolibri_zim.py read."""
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE content_contentnode (id TEXT PRIMARY KEY, title TEXT, content_id TEXT, channel_id TEXT,
            kind TEXT, lft INTEGER, rght INTEGER, tree_id INTEGER, level INTEGER, parent_id TEXT, sort_order REAL,
            duration INTEGER);
        CREATE TABLE content_localfile (id TEXT PRIMARY KEY, file_size INTEGER, extension TEXT, available BOOL);
        CREATE TABLE content_file (id TEXT PRIMARY KEY, contentnode_id TEXT, local_file_id TEXT, preset TEXT,
            supplementary BOOL, thumbnail BOOL, priority INTEGER, extension TEXT, checksum TEXT, available BOOL);
        CREATE TABLE content_channelmetadata (id TEXT, name TEXT, root_id TEXT);
        CREATE TABLE content_contentnode_has_prerequisite (id INTEGER PRIMARY KEY, from_contentnode_id TEXT,
            to_contentnode_id TEXT);
        CREATE TABLE content_contentnode_related (id INTEGER PRIMARY KEY, from_contentnode_id TEXT,
            to_contentnode_id TEXT);
    """)
    ids = {}
    counter = [0]

    def add(node, parent, level, lft, order):
        title, kind, files, kids = node
        counter[0] += 1
        nid = f"{counter[0]:032x}"
        ids[title] = nid
        right = lft + 1
        for n, kid in enumerate(kids):
            right = add(kid, nid, level + 1, right, n) + 1
        conn.execute("INSERT INTO content_contentnode VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (nid, title, f"content-{title}", CHANNEL, kind, lft, right, 1, level, parent, order, 60))
        for fid, size in files:
            conn.execute("INSERT OR IGNORE INTO content_localfile VALUES (?,?,?,1)", (fid, size, "mp4"))
            conn.execute("INSERT INTO content_file VALUES (?,?,?,?,0,0,1,'mp4','x',1)",
                         (f"f-{nid}", nid, fid, "low_res_video" if kind == "video" else "exercise"))
        return right
    add(TREE, None, 0, 1, 0)
    conn.execute("INSERT INTO content_channelmetadata VALUES (?,?,?)", (CHANNEL, TREE[0], ids[TREE[0]]))
    conn.execute("INSERT INTO content_contentnode_has_prerequisite (from_contentnode_id, to_contentnode_id) "
                 "VALUES (?,?)", (ids["Slope practice"], ids["Mona Lisa"]))
    conn.execute("INSERT INTO content_contentnode_related (from_contentnode_id, to_contentnode_id) VALUES (?,?)",
                 (ids["Slope"], ids["Angles"]))
    conn.commit()
    conn.close()
    return ids


FAKE_KOLIBRI2ZIM = {
    "requests/__init__.py": "class Session:\n    def request(self, method, url, *args, **kwargs):\n"
                            "        return kwargs.get('timeout')\n",
    "kolibri2zim/__init__.py": "",
    "kolibri2zim/database.py": "class KolibriDB:\n    pass\n",
    "kolibri2zim/entrypoint.py": "def main():\n    return 0\n",
    "kolibri2zim/scraper.py": "class Kolibri2Zim:\n    pass\n",
}


class WrapperTest(unittest.TestCase):
    def test_every_download_has_a_timeout(self):
        """DEV 2026-12-15: the usb512 build hung for hours on a download that stopped sending (zimscraperlib asks
        requests for no timeout). The wrapper gives every request one unless the caller set its own."""
        tmp = Path(tempfile.mkdtemp())
        for rel, text in FAKE_KOLIBRI2ZIM.items():
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_text(text)
        code = ("import runpy, sys; sys.argv = ['wrap.py', 'pruned.sqlite3']; "
                f"runpy.run_path({str(kolibri_zim.WRAPPER)!r}, run_name='wrapped'); import requests; "
                "s = requests.Session(); print(s.request('GET', 'u'), s.request('GET', 'u', timeout=5))")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False,
                             env=dict(os.environ, PYTHONPATH=str(tmp)))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.split(), ["(60,", "180)", "5"])


class PruneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "channel.sqlite3"
        self.ids = make_channel(self.src)
        self.dest = self.tmp / "pruned.sqlite3"

    def titles(self):
        conn = sqlite3.connect(self.dest)
        try:
            return {r[0] for r in conn.execute("SELECT title FROM content_contentnode")}
        finally:
            conn.close()

    def test_keeps_picked_topics_everything_under_them_and_the_topics_above(self):
        stats = kolibri_zim.prune(self.src, self.dest, ["Math/Algebra 1", "Arts and humanities/US history"])
        self.assertEqual(self.titles(), {TREE[0], "Math", "Algebra 1", "Slope", "Slope practice",
                                         "Arts and humanities", "US history", "Shared video"})
        self.assertEqual((stats["bytes"], stats["videos"], stats["exercises"]), (3000 + 100 + 700, 2, 1))
        self.assertEqual(stats["topics"]["Math/Algebra 1"]["bytes"], 3100)
        self.assertEqual(stats["nodes"], 8)

    def test_every_topic_page_links_only_nodes_that_are_kept(self):
        # Regression guard for kolibri2zim's own --node-ids: its topic pages list every child from the database,
        # so leaving dropped nodes in the database gives dead links. The pruned database has no dangling children.
        kolibri_zim.prune(self.src, self.dest, ["Math/Geometry", "Life skills"])
        conn = sqlite3.connect(self.dest)
        ids = {r[0] for r in conn.execute("SELECT id FROM content_contentnode")}
        parents = {r[0] for r in conn.execute("SELECT parent_id FROM content_contentnode WHERE parent_id IS NOT NULL")}
        kids_of_root = [r[0] for r in conn.execute(
            "SELECT title FROM content_contentnode WHERE parent_id = ? ORDER BY sort_order", (self.ids[TREE[0]],))]
        files = {r[0] for r in conn.execute("SELECT contentnode_id FROM content_file")}
        links = conn.execute("SELECT count(*) FROM content_contentnode_has_prerequisite").fetchone()[0]
        related = conn.execute("SELECT count(*) FROM content_contentnode_related").fetchone()[0]
        local = {r[0] for r in conn.execute("SELECT id FROM content_localfile")}
        conn.close()
        self.assertLessEqual(parents, ids)
        self.assertEqual(kids_of_root, ["Math", "Life skills"])
        self.assertLessEqual(files, ids)
        self.assertEqual((links, related), (0, 0))      # both had an end outside the pick
        self.assertEqual(local, {"v-angles", "v-shared", "v-budget"})

    def test_a_shared_file_is_counted_once(self):
        stats = kolibri_zim.prune(self.src, self.dest, ["Arts and humanities/US history", "Life skills"])
        self.assertEqual(stats["bytes"], 700 + 400)

    def test_title_renames_the_top_page(self):
        kolibri_zim.prune(self.src, self.dest, ["Life skills"], title="Khan Academy (household pick)")
        self.assertIn("Khan Academy (household pick)", self.titles())
        self.assertNotIn(TREE[0], self.titles())
        conn = sqlite3.connect(self.src)          # the downloaded database is left as it was
        self.assertEqual(conn.execute("SELECT count(*) FROM content_contentnode").fetchone()[0], 16)
        conn.close()

    def test_unknown_topic_names_the_topics_that_are_there(self):
        with self.assertRaisesRegex(kolibri_zim.PathError, r'"Algebra One" is not in the channel\. Topics there: '
                                                           r'"Algebra 1", "Geometry"'):
            kolibri_zim.prune(self.src, self.dest, ["Math/Algebra One"])

    def test_empty_pick_is_refused(self):
        with self.assertRaises(RuntimeError):
            kolibri_zim.prune(self.src, self.dest, [])

    def test_mp4_build_does_not_reencode(self):
        args = kolibri_zim.build_args({"title": "T"}, CHANNEL, "k_2026-01-23.zim", "/output", "/work")
        self.assertNotIn("--use-webm", args)
        self.assertNotIn("--low-quality", args)      # would re-encode the only (low-res) mp4 of each video
        self.assertEqual(args[args.index("--name") + 1], "k_2026-01-23")
        webm = kolibri_zim.build_args({"use_webm": True}, CHANNEL, "k.zim", "/output", "/work")
        self.assertIn("--use-webm", webm)
        self.assertIn("--low-quality", webm)


FAKE_PODMAN = r"""#!/usr/bin/env python3
import json, os, sqlite3, sys
args = sys.argv[1:]
mounts = {}
for i, x in enumerate(args):
    if x == "-v":
        host, inside = args[i + 1].split(":")[:2]
        mounts[inside] = host
log = os.environ["FAKE_PODMAN_LOG"]
db = mounts["/in/pruned.sqlite3"]
titles = sorted(r[0] for r in sqlite3.connect(db).execute("SELECT title FROM content_contentnode"))
json.dump({"args": args, "titles": titles}, open(log, "w"))
name = args[args.index("--zim-file") + 1]
open(os.path.join(mounts["/output"], name), "wb").write(b"ZIM\x04fake")
sys.exit(int(os.environ.get("FAKE_PODMAN_RC", "0")))
"""


class FetchKindTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.channel_db = self.tmp / "studio.sqlite3"
        make_channel(self.channel_db)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        podman = self.bin / "podman"
        podman.write_text(FAKE_PODMAN)
        podman.chmod(podman.stat().st_mode | stat.S_IEXEC)
        self.log = self.tmp / "podman.json"
        self.env = {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "FAKE_PODMAN_LOG": str(self.log)}
        self.downloads = []

    def net(self):
        def text(url):
            self.assertEqual(url, kolibri_zim.lookup_url(CHANNEL))
            return json.dumps([{"id": CHANNEL, "version": 5, "last_published": "2026-01-23T03:28:45Z"}])

        def download(url, part, quiet):
            self.downloads.append(url)
            Path(part).write_bytes(self.channel_db.read_bytes())
            return 0
        return fetch.Net(text, lambda u: None, download, self.tmp / "work")

    def entry(self, **extra):
        return dict({"kolibri": CHANNEL, "save_as": "khan_household_{date}.zim", "title": "Khan (household)",
                     "keep": ["Math/Algebra 1", "Life skills/Personal finance"]}, **extra)

    def run_job(self, entry):
        jobs = fetch.entry_jobs(entry, self.net(), self.tmp / "store")
        self.assertEqual([j.name for j in jobs], ["khan_household_2026-01-23.zim"])
        self.assertEqual(jobs[0].watch, self.tmp / "work" / "kolibri")      # progress: its work folder grows
        part = self.tmp / "store" / "out.part"
        old = dict(os.environ)
        os.environ.update(self.env)
        try:
            jobs[0].make(part, True)
        finally:
            os.environ.clear()
            os.environ.update(old)
        return part

    def test_builds_the_zim_from_the_pruned_database_in_the_pinned_image(self):
        part = self.run_job(self.entry())
        self.assertEqual(part.read_bytes(), b"ZIM\x04fake")
        seen = json.loads(self.log.read_text())
        self.assertEqual(seen["titles"], sorted(["Khan (household)", "Math", "Algebra 1", "Slope", "Slope practice",
                                                 "Life skills", "Personal finance", "Shared video", "Budget"]))
        args = seen["args"]
        self.assertIn(fetch.KOLIBRI_IMAGE, args)
        self.assertIn("@sha256:", fetch.KOLIBRI_IMAGE)
        self.assertEqual(args[args.index(fetch.KOLIBRI_IMAGE) + 1:][:3], ["python", "/in/wrap.py", "/in/pruned.sqlite3"])
        self.assertIn(f"{kolibri_zim.WRAPPER}:/in/wrap.py:ro", args)
        self.assertNotIn("--use-webm", args)
        self.assertEqual(self.downloads, [kolibri_zim.db_url(CHANNEL)])
        self.run_job(self.entry())                  # the channel database of this version is kept and reused
        self.assertEqual(len(self.downloads), 1)

    def test_renamed_topic_stops_with_a_hint(self):
        with self.assertRaisesRegex(RuntimeError, r'"Algebra 9" is not in the channel.*Fix keep: in '
                                                  r'content/manifest\.yaml'):
            self.run_job(self.entry(keep=["Math/Algebra 9"]))

    def test_kolibri2zim_failure_is_reported(self):
        self.env["FAKE_PODMAN_RC"] = "1"
        with self.assertRaisesRegex(RuntimeError, r"kolibri2zim failed \(exit 1\)"):
            self.run_job(self.entry())

    def test_in_the_builder_container_it_uses_your_podman_through_the_socket(self):
        """DEV 2026-12-15: make-stick.py --container stopped at "podman is not installed": stage.py download runs
        in the builder container, which has no podman. There it is podman-remote, through make-stick's socket."""
        (self.bin / "podman").rename(self.bin / "podman-remote")
        self.env.update(INFO_PREPPER_CONTAINER="1", CONTAINER_HOST="unix:///run/emergency-info-podman.sock")
        part = self.run_job(self.entry())
        self.assertEqual(part.read_bytes(), b"ZIM\x04fake")

    def test_in_the_builder_container_without_the_socket_it_says_so(self):
        (self.bin / "podman").rename(self.bin / "podman-remote")
        self.env.update(INFO_PREPPER_CONTAINER="1")
        with mock.patch.dict(os.environ):
            os.environ.pop("CONTAINER_HOST", None)
            with self.assertRaisesRegex(RuntimeError, r"builder container, which cannot reach podman on your "
                                                      r"computer.*Run make-stick\.py again"):
                self.run_job(self.entry())

    def test_bad_channel_id_and_missing_keep(self):
        with self.assertRaisesRegex(RuntimeError, "32-character"):
            fetch.entry_jobs(self.entry(kolibri="khan"), self.net(), self.tmp)
        with self.assertRaisesRegex(RuntimeError, "keep"):
            fetch.entry_jobs(self.entry(keep=[]), self.net(), self.tmp)


class ManifestTest(unittest.TestCase):
    def test_household_khan_pick_matches_ed_a1(self):
        # DEV A1 2026-12-10: K-8 math and reading, high school core, life skills; no art history, no college/AP.
        data = yaml.safe_load((REPO / "content" / "manifest.yaml").read_text())
        item = next(it for it in data["items"] if it["id"] == "wiki-kids-khan-household")
        self.assertEqual(item["profiles"], ["usb512"])
        keep = item["latest_rule"]["files"][0]["keep"]
        self.assertEqual(len(keep), len(set(keep)))
        for want in ("Math by grade/Kindergarten", "Math by grade/8th grade", "English Language Arts/Grammar",
                     "Math/Algebra 1", "Science & Engineering/Biology", "Arts and humanities/US history",
                     "Life skills/Personal finance"):
            self.assertIn(want, keep)
        for not_wanted in ("Art", "AP", "Calculus", "Organic", "Linear algebra", "Electrical"):
            self.assertFalse([k for k in keep if not_wanted in k.split("/", 1)[1]], not_wanted)
        ids = {it["id"]: it["profiles"] for it in data["items"]}
        self.assertEqual(ids["wiki-kids-ted-ed"], ["usb1tb"])      # DEV A1 (c) 2026-12-10: room for Khan
        self.assertEqual(ids["wiki-kids-bookdash"], ["usb1tb"])


if __name__ == "__main__":
    unittest.main()
