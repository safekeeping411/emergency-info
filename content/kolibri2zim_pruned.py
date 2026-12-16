"""Runs kolibri2zim with a channel database we already pruned (see content/kolibri_zim.py).

Run with the Python of kolibri2zim (inside its pinned podman image):
    python kolibri2zim_pruned.py PRUNED_DB [kolibri2zim args...]

Two changes to kolibri2zim 1.2.1 (KOLIBRI2ZIM_VERSION in kolibri_zim.py), made here and not in its code:
- it normally downloads the whole channel database itself; here that step copies ours instead, so only the
  picked topics end up in the ZIM;
- its one database connection is shared by the main thread (still reading the node list) and the worker
  threads, which crashed a test build now and then ("sqlite3.InterfaceError: bad parameter or other API
  misuse", then a segfault; 1 of 3 runs on 2026-12-10). Every query now holds one lock and reads all its rows.
- its downloads (zimscraperlib 3.3.1 stream_file) ask requests for no timeout, so a connection that stops sending
  waits for ever: DEV's usb512 build on 2026-12-15 wrote 19.2 GB in an hour, then sat for hours at no CPU, no
  new log line, the ZIM still .tmp. Every request now gives up after TIMEOUT without a byte, and kolibri2zim's
  own retries (download_to 5 tries, get_size_and_mime 3) fetch the file again.
"""
import shutil
import sys
import threading

import requests
from kolibri2zim.database import KolibriDB
from kolibri2zim.entrypoint import main
from kolibri2zim.scraper import Kolibri2Zim

PRUNED = sys.argv.pop(1)
LOCK = threading.RLock()
TIMEOUT = (60, 180)          # seconds: to connect, and between two reads of one download


def request(self, method, url, *args, **kwargs):
    if kwargs.get("timeout") is None:
        kwargs["timeout"] = TIMEOUT
    return REQUEST(self, method, url, *args, **kwargs)


REQUEST = requests.Session.request
requests.Session.request = request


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
