"""Runs kolibri2zim with a channel database we already pruned (see content/kolibri_zim.py).

Run with the Python of kolibri2zim (inside its pinned podman image):
    python kolibri2zim_pruned.py PRUNED_DB [kolibri2zim args...]

Two changes to kolibri2zim 1.2.1 (KOLIBRI2ZIM_VERSION in kolibri_zim.py), made here and not in its code:
- it normally downloads the whole channel database itself; here that step copies ours instead, so only the
  picked topics end up in the ZIM;
- its one database connection is shared by the main thread (still reading the node list) and the worker
  threads, which crashed a test build now and then ("sqlite3.InterfaceError: bad parameter or other API
  misuse", then a segfault; 1 of 3 runs on 2026-12-10). Every query now holds one lock and reads all its rows.
"""
import shutil
import sys
import threading

from kolibri2zim.database import KolibriDB
from kolibri2zim.entrypoint import main
from kolibri2zim.scraper import Kolibri2Zim

PRUNED = sys.argv.pop(1)
LOCK = threading.RLock()


def get_row(self, query, *args, **kwargs):
    with LOCK:
        return self.conn.execute(query, *args, **kwargs).fetchone()


def get_rows(self, query, *args, **kwargs):
    with LOCK:
        rows = self.conn.execute(query, *args, **kwargs).fetchall()
    yield from rows


def download_db(self):
    fpath = self.build_dir.joinpath("db.sqlite3")
    shutil.copyfile(PRUNED, fpath)
    self.db = KolibriDB(fpath, self.root_id)
    self.root_id = self.db.root_id


KolibriDB.get_row = get_row
KolibriDB.get_rows = get_rows
Kolibri2Zim.download_db = download_db

if __name__ == "__main__":
    sys.exit(main())
