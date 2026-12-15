"""A trimmed ZIM built from a Kolibri channel: only the topics the household picked (fetch kind `kolibri`).

DEV A1 2026-12-10: usb512 gets Khan Academy K-8 math and reading, high school core and life skills, not the
whole 180 GB Kiwix ZIM. Kiwix has no smaller Khan ZIM, so we build one with kolibri2zim (openZIM, the tool
that made Kiwix's own Khan ZIM) from the official Kolibri channel.

kolibri2zim's own --node-ids keeps only the listed nodes but its topic pages still link every child, so a
trimmed build would be full of dead links. Instead we prune the channel database first (keep the picked
topics, everything under them and the topics above them; drop the rest) and hand kolibri2zim that database
through content/kolibri2zim_pruned.py. Then the menus show only what is in the ZIM.

Picked topics are title paths from the channel's top, for example "Math by grade/3rd grade" or
"Science & Engineering/Biology". A path that no longer matches the channel stops the build with the titles
that are there (Khan renames courses now and then).

Standard library only. kolibri2zim itself runs in its own venv (Python 3.12) under <root>/work/kolibri/.
"""
import shutil
import sqlite3
from pathlib import Path

STUDIO = "https://studio.learningequality.org"
KOLIBRI2ZIM_VERSION = "1.2.1"
WRAPPER = Path(__file__).with_name("kolibri2zim_pruned.py")
# Tables that link two nodes; rows whose either end is dropped go too.
LINK_TABLES = {"content_contentnode_has_prerequisite": ("from_contentnode_id", "to_contentnode_id"),
               "content_contentnode_related": ("from_contentnode_id", "to_contentnode_id"),
               "content_contentnode_tags": ("contentnode_id",),
               "content_assessmentmetadata": ("contentnode_id",)}


class PathError(RuntimeError):
    pass


def db_url(channel_id, studio=STUDIO):
    return f"{studio.rstrip('/')}/content/databases/{channel_id}.sqlite3"


def lookup_url(channel_id, studio=STUDIO):
    return f"{studio.rstrip('/')}/api/public/v1/channels/lookup/{channel_id}"


def root(conn):
    rows = conn.execute("SELECT id, lft, rght, tree_id FROM content_contentnode WHERE parent_id IS NULL").fetchall()
    if len(rows) != 1:
        raise RuntimeError(f"channel database has {len(rows)} top nodes, expected 1")
    return rows[0]


def children(conn, node_id):
    return conn.execute("SELECT id, title, lft, rght, tree_id FROM content_contentnode WHERE parent_id = ? "
                        "ORDER BY sort_order, lft", (node_id,)).fetchall()


def find(conn, path):
    """The node (id, title, lft, rght, tree_id) at a title path like "Math/Algebra 1"."""
    node = root(conn)
    node_id = node[0]
    found = None
    for part in [p.strip() for p in path.split("/") if p.strip()]:
        kids = children(conn, node_id)
        hits = [k for k in kids if k[1].strip() == part]
        if len(hits) != 1:
            have = ", ".join(f'"{k[1]}"' for k in kids)
            what = "matches more than one topic" if hits else "is not in the channel"
            raise PathError(f'Khan topic "{path}": "{part}" {what}. Topics there: {have}')
        found = hits[0]
        node_id = found[0]
    if found is None:
        raise PathError(f'empty topic path "{path}"')
    return found


def subset_stats(conn, ranges):
    """Bytes (each file once), videos and exercises under the given (lft, rght, tree_id) ranges."""
    files, videos, exercises = {}, set(), set()
    for lft, rght, tree in ranges:
        for fid, size in conn.execute(
                "SELECT lf.id, lf.file_size FROM content_contentnode n JOIN content_file f ON f.contentnode_id = n.id "
                "JOIN content_localfile lf ON lf.id = f.local_file_id WHERE n.lft >= ? AND n.rght <= ? AND n.tree_id = ?",
                (lft, rght, tree)):
            files[fid] = size or 0
        for cid, kind in conn.execute("SELECT content_id, kind FROM content_contentnode WHERE lft >= ? AND rght <= ? "
                                      "AND tree_id = ? AND kind IN ('video', 'exercise')", (lft, rght, tree)):
            (videos if kind == "video" else exercises).add(cid)
    return {"bytes": sum(files.values()), "videos": len(videos), "exercises": len(exercises)}


def tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def prune(src, dest, keep, title=None):
    """Copy the channel database src to dest, keeping only the topics in `keep` (title paths), everything
    under them and the topics above them; `title` renames the top page (it shows the channel's name).
    Returns stats of what is left (see subset_stats) plus `topics` (per path: its own stats)."""
    if not keep:
        raise RuntimeError("kolibri entry needs keep: a list of topic paths")
    dest = Path(dest)
    dest.unlink(missing_ok=True)
    shutil.copyfile(src, dest)
    conn = sqlite3.connect(dest)
    try:
        picked = [find(conn, p) for p in keep]
        per_topic = {p: subset_stats(conn, [n[2:5]]) for p, n in zip(keep, picked)}
        conn.execute("CREATE TEMP TABLE keep_ids (id TEXT PRIMARY KEY)")
        for node_id, _title, lft, rght, tree in picked:
            conn.execute("INSERT OR IGNORE INTO keep_ids SELECT id FROM content_contentnode "
                         "WHERE lft >= ? AND rght <= ? AND tree_id = ?", (lft, rght, tree))
            conn.execute("INSERT OR IGNORE INTO keep_ids SELECT id FROM content_contentnode "   # the topics above
                         "WHERE lft < ? AND rght > ? AND tree_id = ?", (lft, rght, tree))
        have = tables(conn)
        conn.execute("DELETE FROM content_contentnode WHERE id NOT IN (SELECT id FROM keep_ids)")
        conn.execute("DELETE FROM content_file WHERE contentnode_id NOT IN (SELECT id FROM keep_ids)")
        conn.execute("DELETE FROM content_localfile WHERE id NOT IN (SELECT local_file_id FROM content_file)")
        for table, cols in LINK_TABLES.items():
            if table in have:
                for col in cols:
                    conn.execute(f"DELETE FROM {table} WHERE {col} NOT IN (SELECT id FROM keep_ids)")
        top = root(conn)
        if title:
            conn.execute("UPDATE content_contentnode SET title = ? WHERE id = ?", (title, top[0]))
        conn.commit()
        stats = subset_stats(conn, [top[1:4]])
        stats["topics"] = per_topic
        stats["nodes"] = conn.execute("SELECT count(*) FROM content_contentnode").fetchone()[0]
    finally:
        conn.close()
    conn = sqlite3.connect(dest)
    conn.execute("VACUUM")
    conn.close()
    return stats


def build_args(entry, channel_id, zim_name, out_dir, tmp_dir):
    """kolibri2zim's command-line arguments for a manifest `kolibri` entry."""
    args = ["--channel-id", channel_id, "--name", str(entry.get("name") or zim_name.rsplit(".", 1)[0]),
            "--output", str(out_dir), "--tmp-dir", str(tmp_dir), "--zim-file", zim_name,
            "--threads", str(int(entry.get("threads") or 4))]
    for key in ("title", "description", "creator", "publisher", "tags"):
        if entry.get(key):
            args += [f"--{key}", str(entry[key])]
    if entry.get("use_webm"):
        # Re-encode to WebM (VP8 128k, 480 wide): plays in every Kiwix app, about 10% bigger than Khan's
        # 854x480 mp4 and roughly 3x real time per process (test 2026-12-10). Without it the mp4 files go in
        # as they are: no --low-quality, which would re-encode a channel that has only low-res files anyway.
        args += ["--use-webm", "--low-quality", "--processes", str(int(entry.get("processes") or 2))]
    return args


def describe(stats):
    return (f"{stats['bytes'] / 1e9:.1f} GB to download, {stats['videos']} videos, {stats['exercises']} exercises "
            f"({stats['nodes']} nodes kept)")


if __name__ == "__main__":                       # sizes of a pick, for choosing topics: kolibri_zim.py DB PATH...
    import sys
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        s = prune(sys.argv[1], Path(tmp) / "pruned.sqlite3", sys.argv[2:])
    for path, t in s["topics"].items():
        print(f"{t['bytes'] / 1e9:7.2f} GB  {t['videos']:5} videos {t['exercises']:5} exercises  {path}")
    print(f"{s['bytes'] / 1e9:7.2f} GB  {s['videos']:5} videos {s['exercises']:5} exercises  in all (shared files once)")
