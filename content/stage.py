#!/usr/bin/env python3
"""Download and stage the content for info_partition (Phase 1).

Reads content/manifest.yaml, picks the items of one drive profile (usb64, usb128, usb256, usb512 or usb1tb), finds the newest
Kiwix file names, downloads with resume into one shared download store, verifies checksums, and builds the
profile's staging folder out of symlinks into that store, with a real CHECKSUMS.sha256. Each file is
downloaded once, however many profiles use it. It never partitions, formats or writes to a USB; the `usb`
command only prints the commands to run. See content/README.md ("Download and staging") for the walk-through.

Build folder layout (--root, or INFO_PREPPER_ROOT, or the saved make-stick.py setting):
    <root>/downloads/<item-id>/<file>          the store: the one real copy of every downloaded file
    <root>/staging/<profile>/info_partition/   what goes on the USB: relative symlinks into downloads/,
                                               plus a real CHECKSUMS.sha256 (rsync -L copies real files)
    <root>/work/partial/<item-id>/*.part       unfinished downloads, resumed on the next run (*.part.aria2:
                                               which pieces of a split download have landed;
                                               *.part.lock: held while a download writes it)
    <root>/work/store.json                     resolved URLs, checksums and a hash cache

Commands:
    plan       what would be downloaded, sizes, free-space check (same as download --dry-run; optional)
    download   download what the store lacks, verify, rebuild the profile's links and CHECKSUMS.sha256
               (--profile all: every profile in one run, each shared file downloaded once)
    check      test every download link and hand-step page (downloads nothing); writes a report
    manual     numbered checklist of what a person must fetch by hand: page, what to click, where it goes
    guide      walk through that checklist: opens each page, then moves the file from ~/Downloads into place
    index      make the PDFs searchable: one "PDF text" ZIM per category in the staging folder (after download)
    link       rebuild a profile's links and CHECKSUMS.sha256 from the store (offline; after manual files)
    checksums  rebuild CHECKSUMS.sha256 of a profile's staging folder
    verify     re-hash a folder (staging or the mounted USB) against its CHECKSUMS.sha256
    usb        print the rsync, verify and unmount commands for a mounted USB (changes nothing)
    cleanup    list store files no profile uses any more; delete them only after you confirm
    migrate    move the files of an old single staging folder into the store (dry run unless --yes)

Needs: python3 with PyYAML (requirements.txt, in the repo's venv), curl. Downloads use curl, so proxy settings in the environment apply.
Optional: aria2c (apt aria2) fetches files of 1 GB and up over several connections at once (`download --connections`,
default 4); without it, or if it fails, they come over one connection with curl.
Items of latest_rule type `fetch` use the scripted fetchers in fetch.py (next to this file); printing a web page to
PDF needs Google Chrome/Chromium (or WeasyPrint), and map extracts need the `pmtiles` program.
"""
import argparse
import contextlib
import fcntl
import filecmp
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape as html_unescape
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch  # noqa: E402  pylint: disable=wrong-import-position
import pdf_index  # noqa: E402  pylint: disable=wrong-import-position
import progress_log  # noqa: E402  pylint: disable=wrong-import-position
import map_search  # noqa: E402  pylint: disable=wrong-import-position
import wikisource_browse  # noqa: E402  pylint: disable=wrong-import-position

GB = 1000 ** 3
CHECKSUMS = "CHECKSUMS.sha256"
PERMISSIONS = "PERMISSIONS.txt"
PERMISSIONS_TITLE = "ABOUT PERMISSIONS"          # first line of PERMISSIONS.txt; usb/self_test.py checks it
START_HERE = "START-HERE.pdf"
START_HERE_LIST = "start-here.json"         # per topic folder; read by phase2 build_pages.py
TITLES_LIST = "titles.json"                 # per topic folder: manifest title/about; read by build_pages.py
# The guide's built PDF, committed in the repo (usb/build-start-here.sh); `link` copies it into every
# staging folder (DEV found it missing on his first real stick, 2026-12-06).
START_HERE_SRC = Path(__file__).resolve().parent.parent / "usb" / "start-here" / START_HERE
# Every drive size side by side, generated from this manifest (usb/build_profiles.py; DEV A1 2026-12-06,
# built 2026-12-09); `link` copies it into every staging folder beside START-HERE.pdf.
PROFILES_PDF = "PROFILES.pdf"
PROFILES_SRC = Path(__file__).resolve().parent.parent / "usb" / "profiles" / PROFILES_PDF
# The drive's own icon on Windows and Mac (DEV A3 2026-12-15): `link` copies these from the repo (made by
# graphics/make_icons.py) to the top of every staging folder and writes autorun.inf beside them. Windows only
# reads the icon and name lines of autorun.inf on a USB drive (it never starts a program from it).
DRIVE_ICON_SRC = Path(__file__).resolve().parent.parent / "usb" / "drive-icon"
DRIVE_ICON_FILES = {"autorun.ico": "autorun.ico", ".VolumeIcon.icns": "VolumeIcon.icns"}   # on the drive: in repo
AUTORUN_INF = "autorun.inf"
AUTORUN_TEXT = "[autorun]\r\nicon=autorun.ico\r\nlabel=Emergency Info\r\n"
# The street map page (Phase 2/3): copied from the repo into 02-maps/viewer/ as real files, beside the
# MapLibre / pmtiles.js / style files the map-viewer-files item links there, plus maps.json.
MAP_VIEWER_SRC = Path(__file__).resolve().parent / "map-viewer"
MAP_VIEWER_DEST = "02-maps/viewer"
MAP_VIEWER_FILES = ("index.html", "map.js", "map.css", "search.js")
MAP_VIEWER_NEEDS = ("maplibre-gl/dist/maplibre-gl.mjs", "pmtiles/dist/pmtiles.js", "basemaps/dist/basemaps.js")
# exFAT drive label set by usb/make-usb.sh (exFAT labels are at most 11 characters, so
# not "info_partition", which stays the GPT partition name). DEV chose EMERGENCY.
DRIVE_LABEL = "EMERGENCY"
# Unallocated tail kept for Phase 2, as in usb/make-usb.sh and reserved_tail_gb in manifest.yaml:
# 8 GB on drives under 115 GB ("64 GB" sticks, profile usb64), 32 GB on bigger ones (DEV, 2026-12-02),
# 64 GB on drives of 400 GB and up ("512 GB" sticks, profile usb512; 2026-12-06).
SMALL_DRIVE_GB = 115
HUGE_DRIVE_GB = 400
RESERVE_SMALL_GB = 8
RESERVE_BIG_GB = 32
RESERVE_HUGE_GB = 64
AUTO_TYPES = ("kiwix", "fixed", "fetch")
SAFE_PREFIX = re.compile(r"^[A-Za-z0-9._-]+$")
EXFAT_BAD = re.compile(r'[\x00-\x1f"*:<>?\\|]')
# rsync flags for copying a staging folder to the exFAT drive. -L (--copy-links) copies the file a
# symlink points to, so the drive gets real files; -rt not -a because exFAT has no owners, permissions
# or symlinks; --modify-window=1 because exFAT keeps times to 2 seconds.
RSYNC = "rsync -rtvL --delete --modify-window=1"
RSYNC_PREVIEW = "rsync -rtvnL --delete --modify-window=1"


def phase2_reserve_gb(drive_gb):
    """GB that usb/make-usb.sh leaves unallocated at the end of a drive of drive_gb (decimal) GB."""
    if drive_gb < SMALL_DRIVE_GB:
        return RESERVE_SMALL_GB
    return RESERVE_BIG_GB if drive_gb < HUGE_DRIVE_GB else RESERVE_HUGE_GB


def gb(n):
    if n < GB:
        return f"{n / 1000 ** 2:.1f} MB"
    return f"{n / GB:.1f} GB"


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def config_file():
    """make-stick.py's saved settings: ~/.config/emergency-info/config (XDG_CONFIG_HOME first). Under sudo,
    the file of the user who ran sudo (sudo drops XDG_CONFIG_HOME and may set HOME to /root).
    phase2/config.sh finds the same file for the shell scripts."""
    base = os.environ.get("XDG_CONFIG_HOME")
    if not base:
        home = Path.home()
        sudo_user = os.environ.get("SUDO_USER")
        if os.geteuid() == 0 and sudo_user and sudo_user != "root":
            try:
                import pwd  # pylint: disable=import-outside-toplevel
                home = Path(pwd.getpwnam(sudo_user).pw_dir)
            except (ImportError, KeyError):
                pass
        base = str(home / ".config")
    return Path(base) / "emergency-info" / "config"


def read_config():
    """KEY=VALUE lines of the config file (comments skipped); {} when there is none. Only make-stick.py
    writes it (DEV A1 2026-12-10)."""
    out = {}
    try:
        for line in config_file().read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def pick_root(arg):
    """The build folder and where it came from: --root, then INFO_PREPPER_ROOT, then the config file."""
    if arg:
        return arg, "--root"
    if os.environ.get("INFO_PREPPER_ROOT"):
        return os.environ["INFO_PREPPER_ROOT"], "INFO_PREPPER_ROOT"
    saved = read_config().get("INFO_PREPPER_ROOT")
    if saved:
        return saved, str(config_file())
    return None, None


# ------------------------------------------------------------------------------------------------
# Network helpers (all through curl)


# A look-up gives up after this many seconds (curl --max-time; with its retries at most twice that). DEV
# 2026-12-21: two extension.umaine.edu pages never answered and `plan` waited 3 hours on them.
PAGE_TIMEOUT = 120
# A download that receives nothing for this many seconds is cut and retried (curl --speed-time).
STALL_SECONDS = 300


def curl_text(url):
    with fetch.LIMITS.host(url):
        r = subprocess.run(["curl", "-fsSL", "-A", fetch.USER_AGENT, "--retry", "3", "--connect-timeout", "30",
                            "--max-time", str(PAGE_TIMEOUT), "--retry-max-time", str(2 * PAGE_TIMEOUT), url],
                           capture_output=True, text=True, check=False)
    if r.returncode == 0:
        return r.stdout
    reason = curl_reason(r.returncode, r.stderr)
    status = curl_status(r.stderr)
    if status in fetch.REFUSED_STATUS:
        try:
            return fetch.polite_text(url, status)        # one site-friendly retry (DEV, 2026-12-07)
        except RuntimeError as e:
            reason += f"; browser-like retry: {e}"
    raise RuntimeError(f"could not fetch {url} ({reason})")


def curl_status(stderr):
    """The HTTP status curl -fS gave up on, or None."""
    m = re.search(r"returned error: (\d{3})", stderr or "")
    return int(m.group(1)) if m else None


def curl_reason(rc, stderr):
    """curl's exit code with the HTTP status it gave up on (curl -fS prints "... returned error: 403"),
    and a plain hint when the site refused this program (2026-12-07: ncvec.org refused at DEV's home
    while it answered in the cloud)."""
    code = curl_status(stderr)
    if code is None and rc == 28:
        return "curl exit 28: the site did not answer in time"
    if code is None:
        return f"curl exit {rc}"
    hint = {403: "the site refused this program",
            404: "the page is gone; has the site moved it?",
            429: "the site says too many requests; try again later"}.get(code)
    return f"curl exit {rc}, HTTP {code}" + (f": {hint}" if hint else "")


def remote_size(url):
    """Content-Length of the final response after redirects, or None."""
    with fetch.LIMITS.host(url):
        r = subprocess.run(["curl", "-sIL", "-A", fetch.USER_AGENT, "--connect-timeout", "30",
                            "--max-time", str(PAGE_TIMEOUT), url],
                           capture_output=True, text=True, check=False)
    size = None
    for line in r.stdout.splitlines():
        if line.lower().startswith("http/"):
            size = None                      # new response (redirect hop): forget the old length
        elif line.lower().startswith("content-length:"):
            try:
                size = int(line.split(":", 1)[1].strip())
            except ValueError:
                size = None
    return size if r.returncode == 0 else None


# ------------------------------------------------------------------------------------------------
# One writer per partial file, no downloader left behind, and no file past its size (DEV 2026-12-14: the
# iFixit .part grew to 5.77 GB of 4.26 GB and never finished. Ctrl+C in a --container run reached only
# stage.py, not its curl, so an earlier run's curl went on appending to the same .part as the new run's.)

CHILDREN = set()                             # curl and aria2c processes running now (stopped on Ctrl+C)
CHILDREN_LOCK = threading.Lock()
OVERSIZE = 90                                # download_file's code for "the partial file passed its size"
WATCH_EVERY = 2.0                            # seconds between looks at a running download's file size


class Busy(RuntimeError):
    """Another program is writing this partial file."""


def lock_partial(part):
    """Hold work/partial/<item>/<name>.part.lock for this download; the lock is handed to curl and aria2c too,
    so it stays held while any of them still writes (even if this program is gone). Raises Busy when an
    earlier run's download still holds it."""
    lock = part.with_name(part.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise Busy(f"another download is still writing work/partial/{part.parent.name}/{part.name} (probably "
                   "an earlier run that did not stop: look with `podman ps` and `pgrep -a curl; pgrep -a aria2c`, "
                   "stop it, then run again)") from None
    return fd


def stop_children():
    """Ctrl+C or an error: stop every curl and aria2c this program started (their partial files stay for the
    next run). Needed in the rootless container, where Ctrl+C reaches only this program."""
    with CHILDREN_LOCK:
        procs = list(CHILDREN)
    for proc in procs:
        if proc.poll() is None:
            proc.terminate()
    for proc in procs:
        try:
            proc.wait(timeout=15)            # aria2c saves its control file on SIGTERM
        except subprocess.TimeoutExpired:
            proc.kill()


def run_download(cmd, part, size, lock_fd):
    """Run one curl or aria2c into part; returns its exit code, or OVERSIZE (the program stopped) when the
    file grows past `size` bytes, the size the site gave for it."""
    proc = subprocess.Popen(cmd, pass_fds=(lock_fd,) if lock_fd is not None else ())
    with CHILDREN_LOCK:
        CHILDREN.add(proc)
    try:
        while True:
            try:
                return proc.wait(timeout=WATCH_EVERY)
            except subprocess.TimeoutExpired:
                pass
            if size and oversized(part, size):
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                return OVERSIZE
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        raise
    finally:
        with CHILDREN_LOCK:
            CHILDREN.discard(proc)


def oversized(part, size):
    try:
        return part.stat().st_size > size
    except OSError:
        return False


def curl_download(url, part, quiet, size=None, lock_fd=None):
    progress = ["-sS"] if quiet or not sys.stderr.isatty() else ["--progress-bar"]
    cmd = ["curl", "-fL", "-A", fetch.USER_AGENT, "--retry", "5", "--retry-delay", "10", "--connect-timeout", "30",
           "--speed-limit", "1", "--speed-time", str(STALL_SECONDS), "-C", "-", "-o", str(part), *progress, url]
    rc = run_download(cmd, part, size, lock_fd)
    if rc == 33:                             # server refused the resume: start over
        part.unlink(missing_ok=True)
        cmd[cmd.index("-C"):cmd.index("-C") + 2] = []
        rc = run_download(cmd, part, size, lock_fd)
    if rc == 22 and fetch.http_status(url) in fetch.REFUSED_STATUS:
        print(f"  the site refused this program; asking once more the way a browser does: {url}", flush=True)
        retry = fetch.polite_download(url, part, quiet or not sys.stderr.isatty())
        if retry is not None:
            rc = retry
    return rc


# ------------------------------------------------------------------------------------------------
# Split downloads of big files (aria2c), falling back to curl (DEV, 2026-12-07)

SPLIT_MIN_BYTES = int(os.environ.get("INFO_PREPPER_SPLIT_MIN_BYTES", GB))  # files this big or bigger come in pieces (env: test hook)
DEFAULT_CONNECTIONS = 4                  # [GUESS] pieces at once for one big file; --connections changes it
SPLIT = {"connections": DEFAULT_CONNECTIONS, "warned": False}


def aria2_control(part):
    """aria2c's control file next to a split download: it records which pieces have landed."""
    return part.with_name(part.name + ".aria2")


def aria2_pieces(control):
    """(piece length, total length, [done flags]) from an aria2c control file, or None if unreadable.
    Format (aria2 manual, "Control File"): version (2), extension (4), info hash length (4) + hash,
    piece length (4), total length (8), upload length (8), bitfield length (4) + bitfield; big-endian
    in version 1, the computer's own byte order in version 0."""
    try:
        b = Path(control).read_bytes()
        order = {b"\x00\x01": ">", b"\x00\x00": "<" if sys.byteorder == "little" else ">"}[b[:2]]
        o = 6
        (hash_len,) = struct.unpack(order + "I", b[o:o + 4])
        o += 4 + hash_len
        piece, total, _ = struct.unpack(order + "IQQ", b[o:o + 20])
        o += 20
        (bits_len,) = struct.unpack(order + "I", b[o:o + 4])
        bits = b[o + 4:o + 4 + bits_len]
        if piece <= 0 or len(bits) != bits_len or bits_len * 8 < -(-total // piece):
            return None
    except (OSError, KeyError, struct.error):
        return None
    count = -(-total // piece)
    return piece, total, [bool(bits[i // 8] & (0x80 >> (i % 8))) for i in range(count)]


def partial_bytes(part):
    """Bytes of an unfinished download really on disk: the landed pieces of a split download (its file
    has gaps, so its size says nothing), else the .part file's size."""
    info = aria2_pieces(aria2_control(part)) if aria2_control(part).exists() else None
    if info:
        piece, total, done = info
        return min(sum(done) * piece, total)
    if aria2_control(part).exists():
        return 0
    return part.stat().st_size if part.is_file() else 0


def trim_to_contiguous(part):
    """Turn a split download into one curl can resume: keep only the pieces from the start up to the
    first missing one (later pieces are dropped), and remove the control file."""
    control = aria2_control(part)
    info = aria2_pieces(control)
    keep = 0
    if info and part.is_file():
        piece, total, done = info
        first_gap = done.index(False) if False in done else len(done)
        keep = min(first_gap * piece, total, part.stat().st_size)
    if part.is_file():
        with open(part, "r+b") as f:
            f.truncate(keep)
    control.unlink(missing_ok=True)
    return keep


def split_wanted(size):
    """True if a file of `size` bytes should be fetched in pieces with aria2c."""
    if SPLIT["connections"] <= 1 or not size or size < SPLIT_MIN_BYTES:
        return False
    if shutil.which("aria2c"):
        return True
    if not SPLIT["warned"]:
        SPLIT["warned"] = True
        print("  note: aria2c is not installed, so big files come over one connection (curl). "
              "`bash setup-dev.sh --with fast --install` adds it.", flush=True)
    return False


def aria2_download(url, part, quiet, size=None, lock_fd=None):
    """Fetch url into part over SPLIT["connections"] connections at once; aria2c joins the pieces in
    place and resumes from its control file. Returns aria2c's exit code. Ctrl+C reaches aria2c too (same
    terminal); it is given time to save its control file before this re-raises."""
    n = SPLIT["connections"]
    quiet = quiet or not sys.stderr.isatty()
    # Kiwix's MirrorBrain answers aria2c's default "Accept: ...metalink..." with a Metalink file instead of
    # the ZIM: aria2c then saved that 17 kB file as the .part and the real ZIM under its own name next to it,
    # so every split Kiwix download failed its checksum (DEV's Wikivoyage report, 2026-12-13). Ask for the
    # file itself and never follow a Metalink or torrent.
    cmd = ["aria2c", f"--user-agent={fetch.USER_AGENT}", "--header=Accept: */*",
           "--follow-metalink=false", "--follow-torrent=false", "--continue=true",
           f"--split={n}", f"--max-connection-per-server={n}", "--min-split-size=1M",
           "--file-allocation=none", "--auto-file-renaming=false", "--allow-overwrite=false",
           "--auto-save-interval=10", "--max-tries=5", "--retry-wait=10", "--connect-timeout=30",
           "--summary-interval=0", "--download-result=hide", "--console-log-level=error",
           "--dir", str(part.parent), "--out", part.name]
    if quiet:
        cmd += ["--quiet=true"]
    return run_download(cmd + [url], part, size, lock_fd)


def download_file(url, part, quiet, size=None):
    """Download url into part, resuming. Big files (SPLIT_MIN_BYTES and up) come in pieces over several
    connections with aria2c when it is installed; anything else, or a failed split download, goes
    through curl_download (one connection). Returns 0 or an error code.

    Only one program writes a partial file at a time (lock_partial; Busy if an earlier run still does).
    A partial file bigger than `size` (the site's size for the file) is wrong: it is thrown away and the
    file downloaded from the start once more; past its size again, the download fails (DEV 2026-12-14)."""
    fd = lock_partial(part)
    rc = None
    try:
        for attempt in (1, 2):
            if size and oversized(part, size):
                note = (f"partial file {part.name} is {part.stat().st_size:,} bytes, more than the file's "
                        f"{size:,}: throwing it away and downloading it from the start")
                print(f"  {note}", flush=True)
                progress_log.log("stage.py", f"  {threading.current_thread().name}: {note}")
                part.unlink(missing_ok=True)
                aria2_control(part).unlink(missing_ok=True)
            rc = _download_once(url, part, quiet, size, fd)
            if rc != OVERSIZE and not (rc == 0 and size and oversized(part, size)):
                return rc
            if attempt == 2:
                note = f"{part.name} went past its size ({size:,} bytes) again; giving up on this file"
                print(f"  {note}", flush=True)
                progress_log.log("stage.py", f"  {threading.current_thread().name}: {note}")
        rc = OVERSIZE
        return rc
    finally:
        if rc == 0:                              # done: no lock file left beside the finished download
            part.with_name(part.name + ".lock").unlink(missing_ok=True)
        os.close(fd)


def _download_once(url, part, quiet, size, fd):
    split = split_wanted(size)
    # One of the site's slots (fetch.LIMITS) for the whole download; a split download takes all of them,
    # so its connections are the only ones to that site (DEV 2026-12-13).
    with fetch.LIMITS.host(url, whole=split):
        if split:
            print(f"  split download: {SPLIT['connections']} connections at once (aria2c)", flush=True)
            rc = aria2_download(url, part, quiet, size, fd)
            if rc == 0 and not aria2_control(part).exists():
                return 0
            if rc == OVERSIZE:
                return rc
            kept = trim_to_contiguous(part)
            print(f"  split download failed (aria2c exit {rc}); carrying on with one connection (curl) "
                  f"from {gb(kept)}", flush=True)
        elif aria2_control(part).exists():         # split earlier; aria2c gone or --connections 1 now
            kept = trim_to_contiguous(part)
            print(f"  resuming an earlier split download with one connection from {gb(kept)}", flush=True)
        return curl_download(url, part, quiet, size, fd)


def default_jobs(cores=None):
    """Items looked up, files downloaded, items checked and map regions indexed at once (`--jobs`): every
    processor core this computer reports, at least 1 (DEV 2026-12-13; half the cores before)."""
    cores = os.cpu_count() if cores is None else cores
    return max(1, cores or 1)


DEFAULT_JOBS = default_jobs()


class TextCache:
    """Pages fetched once per run and shared by every item (many Kiwix items read the same folder
    listing). Failures are not kept, so the next item tries again."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pages = {}
        self.url_locks = {}

    def clear(self):
        with self.lock:
            self.pages.clear()

    def get(self, url):
        with self.lock:
            url_lock = self.url_locks.setdefault(url, threading.Lock())
        with url_lock:                       # a second thread asking for the same page waits for the first
            if url not in self.pages:
                self.pages[url] = curl_text(url)
            return self.pages[url]


LISTINGS = TextCache()


def run_parallel(work, tasks, jobs):
    """Run work(task) for every task, at most `jobs` at a time (worker threads; the per-site and Chrome
    caps in fetch.LIMITS still apply). Yields (index, result, error) as each task finishes; error is the
    exception work raised, or None. With jobs <= 1 it runs the tasks one by one, in order, without threads."""
    if jobs <= 1:
        for n, task in enumerate(tasks):
            try:
                yield n, work(task), None
            except Exception as e:           # pylint: disable=broad-except  # handed to the caller
                yield n, None, e
        return
    pool = ThreadPoolExecutor(max_workers=jobs)
    try:
        futures = {pool.submit(work, task): n for n, task in enumerate(tasks)}
        for fut in as_completed(futures):
            err = fut.exception()
            yield futures[fut], (None if err else fut.result()), err
    except BaseException:
        # Ctrl+C (or an error in the caller): stop the running curl and aria2c ourselves (in the rootless
        # container Ctrl+C reaches only this program, DEV 2026-12-14), then drop the tasks not started
        stop_children()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


# ------------------------------------------------------------------------------------------------
# Build folder layout, state and hashing


class Layout:
    """Paths inside the build folder (--root)."""

    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.store = self.root / "downloads"
        self.partial = self.root / "work" / "partial"
        self.state = self.root / "work" / "store.json"
        self.stagings = self.root / "staging"

    def staging(self, profile):
        return self.stagings / profile

    def content(self, profile):
        return self.staging(profile) / "info_partition"


class State:
    """work/store.json: what each store file was downloaded from, and a hash cache.

    files:  {"<item-id>/<file>": {"url", "sha256", "checked_against"}}
    hashes: {"<path relative to root>": [size, mtime_ns, sha256]}, keyed by the real file, so a
            symlink and the store file it points to share one entry.
    """

    def __init__(self, layout):
        self.layout = layout
        self.path = layout.state
        self.data = {"files": {}, "hashes": {}}
        self.lock = threading.RLock()        # parallel downloads share one State
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text()))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with self.lock:
            tmp.write_text(json.dumps(self.data, indent=1, sort_keys=True))
            os.replace(tmp, self.path)

    def key(self, path):
        real = Path(path).resolve()
        try:
            return real.relative_to(self.layout.root).as_posix()
        except ValueError:
            return str(real)

    def cached_hash(self, path):
        st = Path(path).stat()               # follows symlinks
        with self.lock:
            hit = self.data["hashes"].get(self.key(path))
        if hit and hit[0] == st.st_size and hit[1] == st.st_mtime_ns:
            return hit[2]
        return None

    def remember_hash(self, path, digest):
        st = Path(path).stat()
        with self.lock:
            self.data["hashes"][self.key(path)] = [st.st_size, st.st_mtime_ns, digest]

    def downloaded(self, rel):
        """Was downloads/<rel> made by `download` (not saved there by a person)?"""
        files = self.data["files"]
        return rel in files or any(k.endswith("/") and rel.startswith(k) for k in files)

    def prune(self):
        """Forget cached hashes and file records of files that no longer exist."""
        root = self.layout.root
        for key in list(self.data["hashes"]):
            p = Path(key) if os.path.isabs(key) else root / key
            if not p.is_file():
                del self.data["hashes"][key]
        for rel in list(self.data["files"]):
            if not ((self.layout.store / rel).is_dir() if rel.endswith("/") else (self.layout.store / rel).is_file()):
                del self.data["files"][rel]


def sha256_file(path):
    size = path.stat().st_size
    if size > 2 * GB:
        print(f"    hashing {path.name} ({gb(size)}), this can take a few minutes...", flush=True)
    h = hashlib.sha256()
    me = threading.get_ident()
    HASHED[me] = (0, size)                   # bytes read so far, for the progress log's "still running" lines
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
                h.update(block)
                HASHED[me] = (HASHED[me][0] + len(block), size)
    finally:
        HASHED.pop(me, None)
    return h.hexdigest()


def hash_files(paths, jobs=None):
    """sha256_file of every path, in the same order, `jobs` files at once (default: every processor core;
    DEV A1 2026-12-13). hashlib lets go of Python's lock while it hashes, so threads use several cores.
    An unreadable file gives its OSError in place of the digest."""
    jobs = DEFAULT_JOBS if jobs is None else max(1, jobs)

    def one(path):
        try:
            return sha256_file(Path(path))
        except OSError as err:
            return err
    if jobs <= 1 or len(paths) <= 1:
        return [one(p) for p in paths]
    with ThreadPoolExecutor(max_workers=min(jobs, len(paths))) as pool:
        return list(pool.map(one, paths))


def hash_with_cache(state, path):
    digest = state.cached_hash(path)
    if digest is None:
        digest = sha256_file(Path(path))
        state.remember_hash(path, digest)
    return digest


def walk_files(top):
    """Every file and symlink under top (sorted, not following symlinked folders)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames.sort()
        for name in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            out.append(Path(dirpath) / name)
    return sorted(out)


def remove_empty_dirs(top):
    if not top.is_dir():
        return
    for dirpath, _, _ in sorted(os.walk(top), key=lambda w: -len(w[0])):
        if Path(dirpath) != top and not os.listdir(dirpath):
            os.rmdir(dirpath)


# ------------------------------------------------------------------------------------------------
# Manifest and resolving


def load_manifest(path):
    data = yaml.safe_load(Path(path).read_text())
    if not isinstance(data, dict) or "items" not in data or "profiles" not in data:
        die(f"{path} does not look like a content manifest")
    return data


def select_items(data, profile, only):
    if profile not in data["profiles"]:
        die(f"unknown profile {profile!r}; choose from {', '.join(data['profiles'])}")
    items = [it for it in data["items"] if profile in (it.get("profiles") or [])]
    if only:
        wanted = set(only.split(","))
        unknown = wanted - {it["id"] for it in data["items"]}
        if unknown:
            die(f"unknown item id(s): {', '.join(sorted(unknown))}")
        items = [it for it in items if it["id"] in wanted]
    return items


def refresh_ids(text, data, items):
    """download --refresh ITEMS: the ids, all of them automatic items of this run (exit code 2 if not)."""
    ids = {i.strip() for i in (text or "").split(",") if i.strip()}
    unknown = ids - {it["id"] for it in data["items"]}
    if unknown:
        die(f"--refresh: unknown item id(s): {', '.join(sorted(unknown))}", 2)
    outside = ids - {it["id"] for it in items}
    if outside:
        die(f"--refresh: not in this profile (or not in --only): {', '.join(sorted(outside))}", 2)
    by_hand = ids & {it["id"] for it in items if not is_auto(it)}
    if by_hand:
        die(f"--refresh: fetched by hand, use `guide --refresh` for them: {', '.join(sorted(by_hand))}", 2)
    return ids


def is_auto(item):
    rule = item.get("latest_rule") or {}
    kind = rule.get("type")
    if kind == "kiwix":
        return bool(SAFE_PREFIX.match(str(rule.get("prefix", ""))))
    return kind in ("fixed", "fetch")


def rule_type(item):
    return (item.get("latest_rule") or {}).get("type")


def folder_item(item):
    """True if every file in the item's store folder may belong to it (fetch rules and hand-fetched items),
    not only one named file (kiwix, fixed)."""
    return not is_auto(item) or rule_type(item) == "fetch"


def kiwix_listing_url(item):
    url = item["url"]
    return url if url.endswith("/") else url.rsplit("/", 1)[0] + "/"


def kiwix_pattern(item, prefix=None):
    return re.compile(re.escape(prefix or item["latest_rule"]["prefix"]) + r"(\d{4}-\d{2})([a-z]?)\.zim$")


def kiwix_patterns(item):
    """The item's file pattern, then one per `previous_prefixes` entry (old names of a book Kiwix renamed,
    idea from Project NOMAD's previous_ids, 2026-12-08): a build saved under an old name still counts as
    this item's until a build under the new name is in the store."""
    rule = item["latest_rule"]
    return [kiwix_pattern(item)] + [kiwix_pattern(item, p) for p in rule.get("previous_prefixes") or []]


RENAME_SKIP = {"all", "maxi", "nopic", "mini", "zim", "www", "com", "org"}


def renamed_candidates(prefix, html):
    """Prefixes in a Kiwix listing that look like a new name for `prefix` (most of its words, a different
    start): ['irp.fas.org_en_military-medicine_'] for 'fas-military-medicine_en_'."""
    words = [w for w in re.findall(r"[a-z0-9]{3,}", prefix.lower()) if w not in RENAME_SKIP and len(w) > 2]
    if not words:
        return []
    found = {}
    for m in re.finditer(r'href="([^"/]+?_)(\d{4}-\d{2})[a-z]?\.zim"', html):
        cand = m.group(1)
        score = sum(1 for w in words if w in cand.lower())
        if cand != prefix and score >= max(1, len(words) - 1):
            found[cand] = max(found.get(cand, 0), score)
    return sorted(found, key=lambda c: (-found[c], c))[:3]


def resolve_kiwix(item):
    """Return [(url, file_name, expected_sha256)] for the newest build in the Kiwix folder."""
    prefix = item["latest_rule"]["prefix"]
    listing = kiwix_listing_url(item)
    html = LISTINGS.get(listing)
    pat = re.compile(r'href="(' + re.escape(prefix) + r'(\d{4}-\d{2})([a-z]?)\.zim)"')
    found = sorted({(m.group(2), m.group(3), m.group(1)) for m in pat.finditer(html)})
    if not found:
        hint = renamed_candidates(prefix, html)
        if hint:
            raise RuntimeError(f"no {prefix}YYYY-MM.zim in {listing}; Kiwix may have renamed it to "
                               f"{' or '.join(hint)}: set latest_rule.prefix to the new name and add "
                               f"{prefix} to latest_rule.previous_prefixes")
        raise RuntimeError(f"no {prefix}YYYY-MM.zim in {listing}")
    name = found[-1][2]
    url = urljoin(listing, name)
    sha_text = curl_text(url + ".sha256").split()
    if not sha_text or not re.fullmatch(r"[0-9a-f]{64}", sha_text[0]):
        raise RuntimeError(f"bad checksum file {url}.sha256")
    return [(url, name, sha_text[0])]


def resolve_fixed(item):
    urls = [item["url"]] + list(item.get("extra_urls") or [])
    save_as = re.search(r"\(save as ([^)]+)\)", str(item.get("file_name", "")))
    out = []
    for url in urls:
        name = unquote(Path(urlparse(url).path).name)
        if save_as and len(urls) == 1:
            name = save_as.group(1).strip()
        expected = (item.get("sha256") or None) if len(urls) == 1 else None
        out.append((url, name, expected))
    return out


_nets = {}


def make_net(layout):
    """One fetch.Net per build folder for this run, so what it learns (The National Map API failed) is
    shared by every item."""
    work = layout.root / "work"
    if work not in _nets:
        _nets[work] = fetch.Net(curl_text, remote_size, curl_download, work)
    return _nets[work]


def resolve(item, layout):
    """The Jobs (fetch.Job) of an automatic item, one per file (or unpacked folder) in downloads/<id>/,
    and [(entry, error)] for fetch entries that could not be planned. Raises RuntimeError if the
    whole item cannot be resolved."""
    kind = item["latest_rule"]["type"]
    if kind == "fetch":
        return fetch.plan(item, make_net(layout), layout.store / item["id"])
    files = resolve_kiwix(item) if kind == "kiwix" else resolve_fixed(item)
    mirror = item.get("mirror_url") if kind == "fixed" and len(files) == 1 else None
    jobs = []
    for url, name, expected in files:
        job = fetch.Job(name, None, url=url, expected=expected)

        def make(part, quiet, url=url, job=job):  # job.size is filled in by the look-up, after this
            rc = download_file(url, part, quiet, job.size)
            if rc != 0 and mirror:
                print(f"  main link failed (exit {rc}); trying the mirror {mirror}")
                part.unlink(missing_ok=True)
                aria2_control(part).unlink(missing_ok=True)
                rc = download_file(mirror, part, quiet, job.size)
            if rc == OVERSIZE:
                part.unlink(missing_ok=True)
                aria2_control(part).unlink(missing_ok=True)
                raise RuntimeError(f"the download kept growing past the site's size ({job.size:,} bytes), twice; "
                                   "the partial file was deleted. Run again later; if it happens again, tell DEV")
            if rc != 0:
                raise RuntimeError(f"download failed (exit {rc}); partial file kept for resume")
        job.make = make
        jobs.append(job)
    return jobs, []


def dest_of(item):
    return item["dest"].strip("/")


def item_store_files(item, store, state=None):
    """The files of an item in the store that belong on a drive now: [(path under dest, store path)].

    kiwix: the newest build in downloads/<id>/ (older builds wait for `cleanup`); fixed: the
    resolved file names; fetch: the files of the last complete run (store.json "sets"), plus any file a
    person saved there by hand; anything else (fetched by hand): every file in downloads/<id>/, sub-folders kept.
    """
    folder = store / item["id"]
    if not folder.is_dir():
        return []
    kind = (item.get("latest_rule") or {}).get("type")
    if kind == "kiwix" and is_auto(item):
        for pat in kiwix_patterns(item):          # the current name first, then old names
            builds = sorted((m.group(1), m.group(2), p.name) for p in folder.iterdir()
                            if p.is_file() and (m := pat.match(p.name)))
            if builds:
                return [(builds[-1][2], folder / builds[-1][2])]
        return []
    if kind == "fixed":
        return [(name, folder / name) for _, name, _ in resolve_fixed(item) if (folder / name).is_file()]
    out = [(p.relative_to(folder).as_posix(), p) for p in walk_files(folder)
           if p.is_file() and not p.is_symlink() and not p.name.startswith(".")]
    if kind == "fetch" and state is not None:
        current = state.data.get("sets", {}).get(item["id"])
        if current is not None:
            out = [(rel, p) for rel, p in out
                   if in_names(rel, current) or not state.downloaded(f"{item['id']}/{rel}")]
    return out


def kept_into_files(lay, state, it, entry):
    """For a fetch entry with `into:` whose look-up failed: the files of that folder in the item's last complete
    set (store.json "sets") that are still in the store, so a site that is down for a while does not stop a
    build that already has them. [] for an entry that never got its files (a new one still fails)."""
    into = str(entry.get("into") or "").strip("/")
    if not into:
        return []
    names = state.data.get("sets", {}).get(it["id"]) or []
    return [n for n in names if n.startswith(into + "/") and (lay.store / it["id"] / n).is_file()]


def in_names(rel, names):
    """Is rel one of names, or inside one of them (a folder job's name)?"""
    return any(rel == n or rel.startswith(n + "/") for n in names)


def old_kiwix_builds(item, store, keep):
    """Older builds of the same Kiwix item in the store."""
    folder = store / item["id"]
    if item["latest_rule"]["type"] != "kiwix" or not folder.is_dir():
        return []
    pats = kiwix_patterns(item)
    return sorted(p for p in folder.iterdir() if any(pat.match(p.name) for pat in pats) and p.name != keep)


# ------------------------------------------------------------------------------------------------
# Linking a profile's staging folder to the store


def link_profile(layout, data, profile, state):
    """Make <root>/staging/<profile>/info_partition/ hold one relative symlink per store file of the
    profile, remove links that point anywhere else, then rewrite CHECKSUMS.sha256. Returns 0, or 1 if
    something needs a person's attention."""
    content = layout.content(profile)
    content.mkdir(parents=True, exist_ok=True)
    wanted, missing, problems = {}, [], []
    for it in select_items(data, profile, None):
        files = item_store_files(it, layout.store, state)
        if not files:
            missing.append(it)
        for sub, src in files:
            rel = f"{dest_of(it)}/{sub}"
            if rel in wanted:
                problems.append(f"{rel} comes from two items ({wanted[rel][0]} and {it['id']}); kept the first")
                continue
            wanted[rel] = (it["id"], src)

    removed = added = 0
    for path in walk_files(content):
        if not path.is_symlink():
            continue
        rel = path.relative_to(content).as_posix()
        want = wanted.get(rel)
        if want is None or os.readlink(path) != os.path.relpath(want[1], path.parent):
            path.unlink()
            removed += 1
    for rel, (item_id, src) in sorted(wanted.items()):
        link = content / rel
        if link.is_symlink():
            continue
        if link.exists():
            problems.append(f"{rel} is a real file in the staging folder, not a link; move it into "
                            f"{layout.store / item_id}/ and run `link` again")
            continue
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(os.path.relpath(src, link.parent), link)
        added += 1
    remove_empty_dirs(content)

    print(f"\nStaging folder {content}: {len(wanted)} links ({added} new, {removed} removed).")
    if missing:
        print(f"{len(missing)} items have nothing in the store yet:")
        for it in missing:
            if not is_auto(it):
                (layout.store / it["id"]).mkdir(parents=True, exist_ok=True)
                how = f"by hand: run `{full_cmd(layout.root, 'guide', '--profile', profile)}`"
            elif it["id"] in state.data.get("failed", {}):
                how = (f"download failed; run `{full_cmd(layout.root, 'download', '--profile', profile)}` again "
                       f"(or make-stick.py, which does it), or fetch it by hand with "
                       f"`{full_cmd(layout.root, 'guide', '--profile', profile)}`")
            else:
                how = f"run `{full_cmd(layout.root, 'download', '--profile', profile)}`"
            print(f"  {it['id']:<34} {how}")
    write_permissions(content, select_items(data, profile, None))
    write_start_here_lists(content, data, select_items(data, profile, None), layout.store, state)
    write_titles_lists(content, data, select_items(data, profile, None), layout.store, state, layout.root / "work")
    problems += write_map_viewer(content, data.get("map_page") or {})
    if not write_start_here(content):
        problems.append(f"{START_HERE_SRC} is missing, so {START_HERE} is not in the staging folder; "
                        "build it with usb/build-start-here.sh and run `link` again")
    if not write_start_here(content, PROFILES_SRC):
        problems.append(f"{PROFILES_SRC} is missing, so {PROFILES_PDF} is not in the staging folder; "
                        "build it with `python3 usb/build_profiles.py` and run `link` again")
    if not write_drive_icon(content):
        problems.append(f"{DRIVE_ICON_SRC} is missing its icon files, so the drive gets no icon of its own; "
                        "make them with `python3 graphics/make_icons.py` and run `link` again")
    rc = write_checksums(state, content)
    for p in problems:
        print(f"WARNING: {p}")
    return 1 if problems or rc else 0


STATUS_TEXT = {
    "ambiguous": "The publisher does not say whether copies may be made or shared.",
    "copyrighted": "Copyrighted. All rights belong to the publisher.",
    "restricted": "A US government document marked for government use only.",
}


def permissions_text(items):
    """Text of PERMISSIONS.txt: every item that is not clearly free, and whom to ask (DEV 2026-12-06)."""
    listed = [it for it in items if it.get("license_status", "free") != "free"]
    out = [PERMISSIONS_TITLE,
           "",
           "This drive is a private copy for one household, for its own personal and educational use",
           "in an emergency. It is not for sale and not for sharing outside the household.",
           "",
           "Most of what is on it is public domain or under an open licence (for example Creative",
           "Commons). The items below are different: the publisher has not clearly allowed copies.",
           "They were copied for this household's own use. Whoever built this drive is responsible",
           "for using them legally. Before you copy, print, share or post any of them for anyone",
           "else, ask the publisher for permission at the address given.",
           ""]
    if not listed:
        out.append("(Nothing on this drive needs permission.)")
    for it in sorted(listed, key=lambda i: (dest_of(i), i["name"])):
        ask = it.get("permission") or f"Ask the publisher; start at {it['url']}"
        out += [f"* {it['name']}",
                f"  Where:   {dest_of(it)}/",
                f"  Status:  {STATUS_TEXT[it['license_status']]}",
                f"  Licence: {it['license']}",
                f"  Ask:     {ask}",
                ""]
    return "\n".join(out).rstrip("\n") + "\n"


def write_permissions(content, items):
    """Write PERMISSIONS.txt at the top of the staging folder (a real file, so rsync -L copies it and
    CHECKSUMS.sha256 lists it)."""
    path = content / PERMISSIONS
    if path.is_symlink():
        path.unlink()
    path.write_text(permissions_text(items))
    n = sum(1 for it in items if it.get("license_status", "free") != "free")
    print(f"Wrote {path} ({n} items need permission to share).")


def write_start_here(content, src=None):
    """Copy START-HERE.pdf (or src, e.g. PROFILES.pdf) from the repo to the top of the staging folder as a
    real file under the same name (not a link, so the staging folder does not depend on where the repo is).
    Keeps its time, so rsync only copies it again when the PDF changed. Returns False if the repo has no
    built PDF."""
    src = Path(src or START_HERE_SRC)
    dest = content / src.name
    if not src.is_file():
        return False
    if dest.is_symlink():
        dest.unlink()
    if not (dest.is_file() and dest.read_bytes() == src.read_bytes()):
        shutil.copy2(src, dest)
        print(f"Copied {src.name} into {content}.")
    return True


def write_drive_icon(content, src=None):
    """The drive's icon on Windows (autorun.ico named in autorun.inf) and Mac (.VolumeIcon.icns) at the top of
    the staging folder, as real files (like START-HERE.pdf). Returns False if the repo lacks an icon file."""
    src = Path(src or DRIVE_ICON_SRC)
    if not all((src / name).is_file() for name in DRIVE_ICON_FILES.values()):
        return False
    for dest_name, name in DRIVE_ICON_FILES.items():
        dest = content / dest_name
        if dest.is_symlink():
            dest.unlink()
        if not (dest.is_file() and dest.read_bytes() == (src / name).read_bytes()):
            shutil.copy2(src / name, dest)
    inf = content / AUTORUN_INF
    if inf.is_symlink():
        inf.unlink()
    if not (inf.is_file() and inf.read_bytes() == AUTORUN_TEXT.encode()):
        inf.write_bytes(AUTORUN_TEXT.encode())
    return True


def write_map_viewer(content, settings, src=None):
    """Put the street map page into 02-maps/viewer/ (real files copied from content/map-viewer/, so the
    staging folder does not depend on the repo) and write maps.json: the drive's .pmtiles files, the
    house-number folder's index.json when the profile has one, the start view (manifest
    `map_page: start:`) and the region buttons (`map_page: jump:`). With no map file the page is removed, so the home page does
    not link a map that cannot show anything. Returns a list of problems."""
    src = Path(src or MAP_VIEWER_SRC)
    dest = content / MAP_VIEWER_DEST
    maps = map_search.map_files(content)
    missing = [n for n in MAP_VIEWER_NEEDS if not (dest / n).is_file()]
    if not maps or missing:
        for name in MAP_VIEWER_FILES + ("maps.json",):
            if (dest / name).is_file() and not (dest / name).is_symlink():
                (dest / name).unlink()
        remove_empty_dirs(content)
        if maps:
            # A warning, not a failure: the drive is still fine without the map page.
            print(f"WARNING: no street map page: {MAP_VIEWER_DEST}/{missing[0]} is missing (the map-viewer-files "
                  "item is not downloaded yet; run `download`, then `link`).")
        return []
    problems = []
    dest.mkdir(parents=True, exist_ok=True)
    for name in MAP_VIEWER_FILES:
        s, d = src / name, dest / name
        if d.is_symlink():
            d.unlink()
        if not (d.is_file() and d.read_bytes() == s.read_bytes()):
            shutil.copy2(s, d)
    start = settings.get("start") or {}
    config = {"maps": [os.path.relpath(m, dest).replace(os.sep, "/") for m in maps]}
    # House numbers (item map-house-numbers, usb128 and up): drawn over the street map and searched by address.
    numbers = content / map_search.ADDRESS_DIR / "index.json"
    if numbers.is_file():
        config["addresses"] = os.path.relpath(numbers, dest).replace(os.sep, "/")
    if start:
        config["start"] = {"lat": float(start["lat"]), "lon": float(start["lon"]), "zoom": float(start.get("zoom", 9))}
    # Region buttons beside the search box (map_page `jump`, DEV A1 2026-12-16: US and Portugal).
    jump = [{"label": str(j["label"]), "lat": float(j["lat"]), "lon": float(j["lon"]), "zoom": float(j.get("zoom", 9))}
            for j in settings.get("jump") or [] if isinstance(j, dict) and j.get("label")]
    if jump:
        config["jump"] = jump
    text = json.dumps(config, indent=1) + "\n"
    cfg = dest / "maps.json"
    if cfg.is_symlink():
        cfg.unlink()
    if not (cfg.is_file() and cfg.read_text() == text):
        cfg.write_text(text)
    print(f"Wrote the street map page into {dest} ({len(maps)} map files).")
    return problems


def write_start_here_lists(content, data, items, store, state=None):
    """Write <topic folder>/start-here.json for the laptop's topic pages (phase2 build_pages.py): the
    profile's items with `start_here: N` (idea from Project NOMAD's "Essential" tier, DEV 2026-12-08), in
    that order, each with its name and its place on the drive (its one file, else its folder). Items with
    nothing in the store are left out; a topic with none gets no file."""
    folders = {cat: str(f).strip("/") for cat, f in (data.get("folders") or {}).items()}
    lists = {}
    for it in items:
        if not it.get("start_here") or it.get("category") not in folders:
            continue
        files = item_store_files(it, store, state)
        if not files:
            continue
        path = f"{dest_of(it)}/{files[0][0]}" if len(files) == 1 else dest_of(it)
        lists.setdefault(it["category"], []).append((int(it["start_here"]), it.get("title") or it["name"],
                                                     it["id"], path))
    for cat, folder in folders.items():
        target = content / folder / START_HERE_LIST
        if target.is_symlink():
            target.unlink()
        if cat not in lists:
            if target.is_file():
                target.unlink()
            continue
        entries = [{"id": i, "name": n, "path": p} for _, n, i, p in sorted(lists[cat])]
        text = json.dumps({"start_here": entries}, indent=1) + "\n"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not (target.is_file() and target.read_text() == text):
            target.write_text(text)


PDF_TITLE_JUNK = (".doc", ".pdf", ".indd", ".qxd", ".ppt", "microsoft", "untitled", "adobe", "powerpoint",
                  "acrobat", "template", "layout")


def good_pdf_title(text):
    """A PDF's own Title looks like a real title: 2 to 14 words, 4 to 80 characters, not a program's file name
    [GUESS: the rule; many PDFs carry "Microsoft Word - doc1.docx" or nothing]."""
    text = " ".join(str(text or "").split())
    words = text.split()
    return (4 <= len(text) <= 80 and 2 <= len(words) <= 14 and any(ch.isalpha() for ch in text)
            and not any(junk in text.lower() for junk in PDF_TITLE_JUNK))


def pdf_title(path):
    """The Title in a PDF's information (pdfinfo, apt poppler-utils), or "" when missing, unreadable or junk."""
    try:
        proc = subprocess.run(["pdfinfo", "-enc", "UTF-8", str(path)], capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("Title:"):
            title = " ".join(line[6:].split())
            return title if good_pdf_title(title) else ""
    return ""


LINK_TITLE_JUNK = re.compile(r"^(download|pdf|here|click|view|open|read|link|file|more)\b|https?://|\.pdf$", re.I)


def chapter_title(text):
    """A file's title as the pages show it (DEV A1 2026-12-19, Q5): Hesperian's bare chapter number becomes
    "Chapter 3: A woman's body in pregnancy"; gov.uk's "Chapter 1: first aid" gets a capital after the colon."""
    text = " ".join(str(text or "").split())
    text = re.sub(r"^Chap\w*\.?\s+(?=\d)", "Chapter ", text, flags=re.I)       # gov.uk's "Chapeter 11"
    m = re.match(r"^(\d{1,3}(?:\.\d+)?)\s+([A-Za-z].*)$", text)
    if m:
        text = f"Chapter {m.group(1)}: {m.group(2)}"
    m = re.match(r"^(Chapter \d+(?:\.\d+)?):\s*(.+)$", text)
    if m:
        text = f"{m.group(1)}: {m.group(2)[:1].upper()}{m.group(2)[1:]}"
    return text


def good_link_title(text):
    """A link's text on a listing page names the file: 3 to 160 characters with letters, not "Download"."""
    text = " ".join(str(text or "").split())
    return 3 <= len(text) <= 160 and sum(ch.isalpha() for ch in text) >= 3 and not LINK_TITLE_JUNK.search(text)


def first_page_heading(path):
    """The biggest words on a PDF's first page (pdftotext -bbox-layout, poppler-utils), when they stand out from
    the rest of the page, as a title; "" when there are none. The last way to name a PDF (DEV A1 2026-12-19, Q1)."""
    try:
        proc = subprocess.run(["pdftotext", "-f", "1", "-l", "1", "-bbox-layout", str(path), "-"],
                              capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    lines = []
    for m in re.finditer(r'<line xMin="[^"]*" yMin="([^"]+)" xMax="[^"]*" yMax="([^"]+)">(.*?)</line>',
                         proc.stdout.decode("utf-8", "replace"), re.S):
        words = [html_unescape(w) for w in re.findall(r"<word[^>]*>(.*?)</word>", m.group(3), re.S)]
        text = " ".join(" ".join(words).split())
        if sum(ch.isalpha() for ch in text) >= 2:
            lines.append((float(m.group(2)) - float(m.group(1)), text))
    if len(lines) < 2:
        return ""
    sizes = sorted(h for h, _ in lines)
    top, middle = sizes[-1], sizes[len(sizes) // 2]
    if top < middle * 1.3:                       # nothing stands out: no heading to read
        return ""
    big = []
    for h, text in lines:
        if h >= top * 0.9:
            big.append(text)
        elif big:
            break
    title = " ".join(" ".join(big[:2]).split())
    return title if 4 <= len(title) <= 120 and sum(ch.isalpha() for ch in title) >= 4 else ""


def record_labels(state, item, jobs, keep_old=False):
    """Keep the names a `fetch` item's files have on the pages they came from in store.json "labels"
    (DEV A1 2026-12-19): {"titles": {file: [title, "manifest"|"link"]}, "groups": {folder: heading},
    "order": [files in the page's order]}. keep_old: some entries failed, so their old names stay.
    Returns True if anything changed."""
    titles = {j.name: [j.title, j.title_from] for j in jobs if getattr(j, "title", "")}
    groups = {}
    for j in jobs:
        if getattr(j, "group", "") and "/" in j.name:
            groups.setdefault(j.name.split("/")[0], j.group)
    order = [j.name for j in jobs]
    labels = state.data.setdefault("labels", {})
    old = labels.get(item["id"]) or {}
    if keep_old and old:
        titles = {**old.get("titles", {}), **titles}
        groups = {**old.get("groups", {}), **groups}
        order += [n for n in old.get("order", []) if n not in order]
    new = {"titles": titles, "groups": groups, "order": order} if titles or groups else None
    if new == (labels.get(item["id"]) or None):
        return False
    if new:
        labels[item["id"]] = new
    else:
        labels.pop(item["id"], None)
    return True


COVERS = "covers"                            # per topic folder: small first-page pictures (DEV A1 2026-12-19, Q3)
COVER_PX = 96                                # long side; the pages show them at 48 px (sharp on 2x screens)


def write_covers(topic, content, work, jobs=None):
    """A small JPEG of the first page of every PDF under topic (pdftoppm, poppler-utils), in topic/covers/,
    made once per PDF (cached in work/covers/ by real path, size and time). Returns {drive path of the PDF:
    drive path of its picture}; a PDF that cannot be drawn gets none (the page keeps its plain icon)."""
    pdfs = sorted(p for p in walk_files(topic) if p.suffix.lower() == ".pdf" and p.is_file()
                  and COVERS not in p.relative_to(topic).parts)
    out_dir = topic / COVERS
    if not pdfs or not shutil.which("pdftoppm"):
        if out_dir.is_dir() and not out_dir.is_symlink():
            shutil.rmtree(out_dir)
        return {}
    cache = Path(work) / "covers"
    cache.mkdir(parents=True, exist_ok=True)

    def key(pdf):
        real = os.path.realpath(pdf)
        st = os.stat(real)
        return hashlib.sha256(f"{real}|{st.st_size}|{st.st_mtime_ns}|{COVER_PX}".encode()).hexdigest()[:24]

    def draw(pdf):
        name = key(pdf) + ".jpg"
        made = cache / name
        if not made.is_file():
            tmp = cache / f".{name}.part"
            try:
                subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-singlefile", "-jpeg", "-jpegopt", "quality=80",
                                "-scale-to", str(COVER_PX), str(pdf), str(tmp)],
                               capture_output=True, timeout=120, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
            got = Path(str(tmp) + ".jpg")
            if got.is_file() and got.stat().st_size > 0:
                got.replace(made)
            else:
                got.unlink(missing_ok=True)
                (cache / (name + ".none")).touch()       # not drawable: do not try again every link
                return pdf, None
        return pdf, name
    todo = [p for p in pdfs if not (cache / (key(p) + ".jpg")).is_file() and not (cache / (key(p) + ".jpg.none")).is_file()]
    if todo:
        print(f"Drawing {len(todo)} PDF cover picture(s) for {topic.name}/ (once per PDF)...", flush=True)
    with ThreadPoolExecutor(max_workers=max(1, jobs or os.cpu_count() or 1)) as pool:
        drawn = list(pool.map(lambda p: (p, None) if (cache / (key(p) + ".jpg.none")).is_file() else draw(p), pdfs))
    covers, keep = {}, set()
    out_dir.mkdir(exist_ok=True)
    for pdf, name in drawn:
        if not name:
            continue
        target = out_dir / name
        if not (target.is_file() and not target.is_symlink() and filecmp.cmp(target, cache / name, shallow=False)):
            target.unlink(missing_ok=True)
            shutil.copyfile(cache / name, target)
        keep.add(name)
        covers[pdf.relative_to(content).as_posix()] = target.relative_to(content).as_posix()
    for old in out_dir.iterdir():
        if old.name not in keep:
            old.unlink()
    if not keep:
        out_dir.rmdir()
    return covers


def write_titles_lists(content, data, items, store, state=None, work=None):
    """Write <topic folder>/titles.json for the laptop's topic pages (phase2 build_pages.py, DEV A1 2026-12-10,
    home page idea 4): {"titles": {drive path: {"title", "about"[, "n"]}}, "covers": {drive path: picture}}, so
    the pages show "Where There Is No Doctor" instead of a file name. An item with one file is keyed by that
    file; an item with several files by its folder when no other item of the profile uses that folder, and each
    of its PDFs by its own name (DEV A1 2026-12-19): the manifest entry's `title`, else the PDF's own Title where
    it looks real and no other PDF of the item has it (pdfinfo), else its link's text on the page it came from
    (store.json "labels"), else the biggest heading on its first page. "n" keeps the page's order when most of an
    item's names came from the manifest or the page (chapters 1, 2, 3 ...). A `crawl` with folders also names
    each folder by the heading above its links (Hesperian's book names). Shared folders key each file with the
    item's about line. work: where `covers` are cached (default <root>/work); every PDF of the topic gets one."""
    folders = {cat: str(f).strip("/") for cat, f in (data.get("folders") or {}).items()}
    found = [(it, item_store_files(it, store, state)) for it in items
             if it.get("category") in folders and it.get("title")]
    found = [(it, files) for it, files in found if files]
    labels_all = (state.data.get("labels") if state is not None else None) or {}
    users = {}
    for it, _files in found:
        users[dest_of(it)] = users.get(dest_of(it), 0) + 1
    lists = {}
    for it, files in found:
        entry = {"title": it["title"], "about": it.get("about", "")}
        out = lists.setdefault(it["category"], {})
        if len(files) == 1:
            out[f"{dest_of(it)}/{files[0][0]}"] = entry
            continue
        shared = users[dest_of(it)] > 1
        if not shared:
            out[dest_of(it)] = entry
        labels = labels_all.get(it["id"]) or {}
        for folder, heading in (labels.get("groups") or {}).items():
            if good_link_title(heading) and any(sub.startswith(folder + "/") for sub, _ in files):
                out[f"{dest_of(it)}/{folder}"] = {"title": " ".join(heading.split()), "about": ""}
        pdfs = [(sub, src) for sub, src in files if sub.lower().endswith(".pdf")]
        own = {sub: pdf_title(src) for sub, src in pdfs}
        seen = {}
        for t in own.values():
            if t:
                seen[t.lower()] = seen.get(t.lower(), 0) + 1
        named = {}
        for sub, src in pdfs:
            label, how = ((labels.get("titles") or {}).get(sub) or ["", ""])[:2]
            if how == "manifest" and label:
                named[sub] = (label, how)
            elif own[sub] and seen[own[sub].lower()] == 1:
                named[sub] = (own[sub], "pdf")
            elif good_link_title(label):
                named[sub] = (chapter_title(label), "link")
            else:
                heading = first_page_heading(src)
                named[sub] = (heading, "page" if heading else "")
        order = {n: i for i, n in enumerate(labels.get("order") or [])}
        ordered = bool(order) and 2 * sum(how in ("manifest", "link") for _t, how in named.values()) >= len(pdfs)
        for sub, _src in pdfs:
            title, _how = named[sub]
            if not title and not shared:
                continue
            rec = {"title": title, "about": entry["about"] if shared else ""}
            if ordered and sub in order:
                rec["n"] = order[sub]
            out[f"{dest_of(it)}/{sub}"] = rec
    work = Path(work) if work else Path(store).parent / "work"
    for cat, folder in folders.items():
        target = content / folder / TITLES_LIST
        if target.is_symlink():
            target.unlink()
        covers = write_covers(content / folder, content, work) if (content / folder).is_dir() else {}
        if not lists.get(cat) and not covers:
            if target.is_file():
                target.unlink()
            continue
        body = {"titles": dict(sorted((lists.get(cat) or {}).items()))}
        if covers:
            body["covers"] = dict(sorted(covers.items()))
        text = json.dumps(body, indent=1, ensure_ascii=False) + "\n"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not (target.is_file() and target.read_text(encoding="utf-8") == text):
            target.write_text(text, encoding="utf-8")


def write_checksums(state, content, jobs=None):
    """Hash every file under content (through symlinks) and write CHECKSUMS.sha256 (sha256sum -c format).
    Files the hash cache does not know yet are hashed `jobs` at a time (default every core)."""
    problems = []
    lines = []
    files = [p for p in walk_files(content) if p.relative_to(content).as_posix() != CHECKSUMS and p.is_file()]
    todo = [p for p in files if state.cached_hash(p) is None]
    for path, digest in zip(todo, hash_files(todo, jobs)):     # files not hashed before, all cores at once
        if isinstance(digest, OSError):
            raise digest
        state.remember_hash(path, digest)
    for path in walk_files(content):
        rel = path.relative_to(content).as_posix()
        if rel == CHECKSUMS:
            continue
        if path.is_symlink() and not path.exists():
            problems.append(f"broken link (points to a missing file): {rel} -> {os.readlink(path)}")
            continue
        if path.is_dir():
            problems.append(f"link to a folder (link files, not folders): {rel}")
            continue
        if EXFAT_BAD.search(path.name):
            problems.append(f"name not allowed on exFAT: {rel}")
        if path.is_file():
            lines.append(f"{hash_with_cache(state, path)}  {rel}\n")
    sums = content / CHECKSUMS
    if sums.is_symlink():
        sums.unlink()
    sums.write_text("".join(lines))
    print(f"Wrote {sums} ({len(lines)} files).")
    for p in problems:
        print(f"WARNING: {p}")
    return 1 if problems else 0


# ------------------------------------------------------------------------------------------------
# Commands


def cmd_download(args, dry_run):
    SPLIT.update(connections=getattr(args, "connections", DEFAULT_CONNECTIONS), warned=False)
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    profiles = list(data["profiles"]) if args.profile == "all" else [args.profile]
    items = union_items(data, profiles, args.only)       # an item in several profiles is fetched once
    state = State(lay)
    auto = [it for it in items if is_auto(it)]
    manual = [it for it in items if not is_auto(it)]
    refresh = refresh_ids(args.refresh, data, items)

    which = f"All profiles ({', '.join(profiles)})" if args.profile == "all" else f"Profile {args.profile}"
    print(f"{which}: {len(items)} items ({len(auto)} automatic, {len(manual)} by hand)")
    print(f"Build folder: {lay.root}{'  (dry run: nothing is downloaded or linked)' if dry_run else ''}")
    stagings = ", ".join(str(lay.content(p)) for p in profiles)
    print(f"Store: {lay.store}   Staging: {stagings}\n")
    print(f"Resolving file names and sizes ({args.jobs} at a time)...", flush=True)

    def lookup(it):
        # In the progress log (tail -f), so a slow site shows by name (DEV 2026-12-21: 3 silent hours).
        progress_log.log("stage.py", f"  look-up {it['id']}")
        start = time.monotonic()
        try:
            item_jobs, bad_entries = resolve(it, lay)
            for j in item_jobs:
                if j.size is None and j.url and not j.folder and rule_type(it) in ("kiwix", "fixed"):
                    j.size = remote_size(j.url)
        except Exception as e:
            progress_log.log("stage.py", f"  look-up {it['id']} failed after "
                             f"{progress_log.elapsed(time.monotonic() - start)}: {e}")
            raise
        took = time.monotonic() - start
        if took >= 10:
            progress_log.log("stage.py", f"  look-up {it['id']} took {progress_log.elapsed(took)}")
        return item_jobs, bad_entries

    looked_up = [None] * len(auto)                # (result, error) per item, in manifest order
    for n, result, err in run_parallel(lookup, auto, args.jobs):
        if err is not None and not isinstance(err, RuntimeError):
            raise err
        looked_up[n] = (result, err)

    jobs, failures, to_fetch = [], [], 0
    item_size = {}                               # item id -> bytes (real size where known)
    planned = {}                                 # item id -> [job names], for store.json "sets"
    hand = {}                                    # item id -> guide steps for fetch entries that failed
    labels_changed = False                       # store.json "labels": the files' names on their pages
    for it, (result, err) in zip(auto, looked_up):
        if err is not None:
            failures.append((it["id"], str(err)))
            print(f"  FAIL {it['id']}: {err}")
            item_size[it["id"]] = int(it["size_mb"] * 1e6)
            continue
        item_jobs, bad_entries = result
        for entry, err in bad_entries:
            kept = entry.get("save_as") and (lay.store / it["id"] / entry["save_as"]).is_file()
            if kept:                             # fetched earlier, or saved there by hand with `guide`
                print(f"  NOTE {it['id']}: {err}; using {entry['save_as']} already in the store")
                continue
            last = kept_into_files(lay, state, it, entry)
            if last:                             # DEV 2026-12-20: nps.gov answered 500 from home, two runs running
                print(f"  NOTE {it['id']}: {err}; using the {len(last)} file(s) of {entry['into']}/ from the last "
                      f"download, already in the store")
                continue
            failures.append((it["id"], err))
            hand.setdefault(it["id"], []).append(fetch.hand_step(entry, err))
            print(f"  FAIL {it['id']}: {err}")
        if rule_type(it) == "fetch":
            labels_changed = record_labels(state, it, item_jobs, keep_old=bool(bad_entries)) or labels_changed
        names = [j.name for j in item_jobs]
        if bad_entries:                          # keep linking what the failed entries fetched last time
            names += [n for n in state.data.get("sets", {}).get(it["id"], []) if n not in names]
        planned[it["id"]] = names
        known = sum(j.size or 0 for j in item_jobs)
        missing_sizes = [j for j in item_jobs if not j.size]
        guess = max(int(it["size_mb"] * 1e6) - known, 0) // max(len(missing_sizes), 1)
        for job in item_jobs:
            target = lay.store / it["id"] / job.name
            rel = f"{it['id']}/{job.name}" + ("/" if job.folder else "")
            size = job.size or guess
            done = target.is_dir() if job.folder else (target.is_file() and state.cached_hash(target) is not None)
            # A published checksum (Kiwix, npm) already proves the file in the store is this version.
            job.refresh = it["id"] in refresh and target.exists() and not job.expected
            rebuild = folder_stale(job, target)
            again = rebuild or job.refresh
            part = lay.partial / it["id"] / (job.name + ".part")
            have = partial_bytes(part)
            remaining = 0 if target.exists() and not again else max(size - have, 0)
            item_size[it["id"]] = item_size.get(it["id"], 0) + size
            to_fetch += remaining
            status = (f"in store, build again ({rebuild})" if rebuild else
                      "in store, fetch again" if job.refresh else "in store" if done else
                      ("in store, will verify" if target.exists() else (f"resume at {gb(have)}" if have else "download")))
            print(f"  {it['id']:<34} {gb(size):>9}  {status:<22} {dest_of(it)}/{job.name}")
            jobs.append((it, job, target, rel, size, part))
        if rule_type(it) == "kiwix":
            for old in old_kiwix_builds(it, lay.store, item_jobs[0].name):
                print(f"  {'':<34} {'':>9}  {'older build in store':<22} {old.relative_to(lay.store)} "
                      "(`cleanup` removes it once no profile links it)")

    for it in manual:
        item_size[it["id"]] = int(it["size_mb"] * 1e6)
    print()
    for prof in profiles:
        ids = {it["id"] for it in select_items(data, prof, args.only)}
        profile_total = sum(item_size.get(i, 0) for i in ids)
        manual_total = sum(item_size[it["id"]] for it in manual if it["id"] in ids)
        usable = data["profiles"][prof]["usable_gb"] * GB
        label = "Profile total" if len(profiles) == 1 else f"Profile {prof} total"
        print(f"{label}: {gb(profile_total)} (automatic items at real size where known, "
              f"{gb(manual_total)} by hand at manifest estimates) of about {gb(usable)} usable on the USB.")
        if profile_total > usable:
            print("WARNING: this is more than fits on the USB. Drop nice-to-haves before copying.")

    existing = lay.root
    while not existing.exists():
        existing = existing.parent
    free = shutil.disk_usage(existing).free
    need = to_fetch + int(args.reserve_gb * GB)
    print(f"Still to download: {gb(to_fetch)} (files already in the store are not downloaded again). "
          f"Free on the build disk: {gb(free)} (keeping {args.reserve_gb:g} GB spare).")
    if need > free:
        msg = (f"not enough free space on the build disk: need {gb(need)}, have {gb(free)}. "
               "Free up space (try `cleanup`) or use a bigger disk.")
        if dry_run:
            print(f"A real run would stop here: {msg}")
        else:
            die(msg, 2)
    if manual:
        print(f"{len(manual)} items must be fetched by hand; {guide_hint(data, profiles, manual, lay.root)} "
              "walks you through them.")
    if dry_run:
        if hand:
            # Keep the hand steps of entries whose page could not be read, so `guide` can show them even
            # though nothing was downloaded (make-stick stops after `plan`; before 2026-12-07 `guide` then
            # said "nothing to fetch by hand" and DEV was stuck). Only store.json changes.
            fails = state.data.setdefault("failed", {})
            for item_id, steps in hand.items():
                fails[item_id] = {"error": next(err for i, err in failures if i == item_id), "steps": steps}
        if hand or labels_changed:
            state.save()
        return 1 if failures else 0

    total_bytes = sum(j[4] for j in jobs)
    done_bytes = 0
    dead = []                                    # (item id, file, url): linked by the site, not on its server
    started = time.time()
    if args.jobs > 1 and len(jobs) > 1:
        fetch_parallel(state, jobs, args.jobs, planned, failures, hand, dead)
    else:
        for n, (it, job, target, rel, size, part) in enumerate(jobs, 1):
            print(f"\n[{n}/{len(jobs)}] {it['id']}: {job.name} ({gb(size)}; "
                  f"{gb(done_bytes)} of {gb(total_bytes)} done)")
            print(fetch_one(state, it, job, target, rel, part, args.quiet, planned, failures, hand, dead),
                  end="")
            state.save()
            done_bytes += size

    failed_ids = {i for i, _ in failures}
    fails = state.data.setdefault("failed", {})
    for it in auto:
        if it["id"] in failed_ids:
            fails[it["id"]] = {"error": next(err for i, err in failures if i == it["id"]),
                               "steps": hand.get(it["id"])}
        else:
            fails.pop(it["id"], None)
        if rule_type(it) == "fetch" and it["id"] in planned:
            state.data.setdefault("sets", {})[it["id"]] = planned[it["id"]]
    print(f"\nDownloads finished in {(time.time() - started) / 60:.0f} min.")
    rc = 0
    for prof in profiles:
        rc = max(rc, link_profile(lay, data, prof, state))
    state.save()
    if dead:
        print(f"\n{len(dead)} file(s) skipped: the site's own page links them, but its server does not have them "
              "(404).\nNothing to fetch by hand; they come back automatically if the site adds them:")
        for item_id, name, url in dead:
            print(f"  {item_id}: {name}  ({url})")
    if failures:
        print(f"\n{len(failures)} item(s) failed. Run the same command again to retry:")
        for item_id, err in failures:
            print(f"  {item_id}: {err}")
        failed = [it for it in auto if it["id"] in failed_ids]
        print(f"If a site keeps refusing, {guide_hint(data, profiles, failed, lay.root)} shows how to fetch it by hand.")
        return 1
    return rc


class ThreadOutput:
    """Stands in for sys.stdout while files download in parallel: what a worker thread prints goes to its
    own buffer (printed in one block when its file is done), everything else to the real stdout."""

    def __init__(self, real):
        self.real = real
        self.local = threading.local()

    def write(self, text):
        buf = getattr(self.local, "buf", None)
        return (buf if buf is not None else self.real).write(text)

    def flush(self):
        if getattr(self.local, "buf", None) is None:
            self.real.flush()

    def __getattr__(self, name):
        return getattr(self.real, name)

    @contextlib.contextmanager
    def capture(self):
        self.local.buf = io.StringIO()
        try:
            yield self.local.buf
        finally:
            self.local.buf = None


# What each download thread is doing now, for the progress log's "still running" lines (DEV 2026-12-14).
PHASES = {}
HASHED = {}                                  # thread id -> (bytes hashed so far, file size), set by sha256_file


def folder_bytes(folder):
    """Real bytes of every file under folder (0 if it is missing); files that vanish meanwhile count 0."""
    total = 0
    for top, _dirs, files in os.walk(folder):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(top, name)).st_blocks * 512
    return total


def set_phase(text):
    PHASES[threading.get_ident()] = (text, time.monotonic())
    progress_log.log("stage.py", f"  {threading.current_thread().name}: {text}")


fetch.PHASE_HOOK = lambda text: set_phase(f"fetch: {text}")


def fetch_one(state, it, job, target, rel, part, quiet, planned, failures, hand, dead):
    """stage_one for one file, with its failure booked; returns the text it printed (one block)."""
    out = sys.stdout
    with out.capture() if isinstance(out, ThreadOutput) else contextlib.nullcontext(None) as buf:
        try:
            stage_one(state, it, job, target, rel, part, quiet)
        except fetch.Missing as e:
            with state.lock:
                dead.append((it["id"], job.name, job.url))
                if job.name in planned.get(it["id"], []) and not job.refresh:
                    planned[it["id"]].remove(job.name)
            print(f"  SKIPPED: {e}" + ("; the copy in the store is kept" if job.refresh else ""))
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            with state.lock:
                failures.append((it["id"], str(e)))
                if job.entry is not None:
                    hand.setdefault(it["id"], []).append(job_hand_step(job, str(e)))
            print(f"  FAILED: {e}" + ("; the old copy in the store is kept" if job.refresh else ""))
        return buf.getvalue() if buf is not None else ""


def fetch_parallel(state, jobs, workers, planned, failures, hand, dead):
    """Download `workers` files at once (DEV 2026-12-13): no progress bars; a line when each file starts and
    a block with its result when it is done. The per-site caps in fetch.LIMITS still hold; Ctrl+C stops
    every curl and aria2c (same terminal), keeps their partial files and starts nothing new."""
    total_bytes = sum(j[4] for j in jobs)
    width = len(str(len(jobs)))
    print(f"\nDownloading {len(jobs)} files, up to {workers} at once (at most {fetch.LIMITS.per_host} from one "
          "site; a split download has its site to itself).", flush=True)
    real = sys.stdout
    sys.stdout = ThreadOutput(real)
    done_bytes, finished = 0, 0
    running = {}                             # n -> (thread id, start time, rel, size, partial file)
    progress_log.log("stage.py", f"downloads: {len(jobs)} files, {gb(total_bytes)}, up to {workers} at once")

    def work(n):
        it, job, target, rel, size, part = jobs[n]
        threading.current_thread().name = f"file {n + 1}/{len(jobs)}"
        running[n] = (threading.get_ident(), time.monotonic(), rel, size, part)
        progress_log.log("stage.py", f"start {n + 1}/{len(jobs)} {rel} ({gb(size)})"
                         + (": in the store, checksum look only" if target.exists() and not job.refresh
                            else ": to download"))
        if job.refresh or not target.exists():              # files already in the store only get a checksum look
            real.write(f"  started {n + 1:>{width}}/{len(jobs)}  {rel} ({gb(size)})\n")
            real.flush()
        try:
            return fetch_one(state, it, job, target, rel, part, True, planned, failures, hand, dead)
        finally:
            running.pop(n, None)
            PHASES.pop(threading.get_ident(), None)

    seen = {}                                # partial file -> (bytes on disk, time) at the last report

    def report():
        now = time.monotonic()
        pct = 100 * done_bytes / total_bytes if total_bytes else 100
        lines = [f"downloads: {finished} of {len(jobs)} files done, {gb(done_bytes)} of {gb(total_bytes)} "
                 f"({pct:.0f}%); still running {len(running)}:"]
        for n, (tid, start, rel, size, part) in sorted(running.items()):
            phase, since = PHASES.get(tid, ("starting", start))
            line = f"  {n + 1}/{len(jobs)} {rel}: {phase.split(': ', 1)[-1]}; {progress_log.elapsed(now - start)} so far"
            watch = jobs[n][1].watch if " building in " in phase else None
            if "downloading" in phase or watch:
                if watch:                    # kolibri2zim: the bytes in its work folder (DEV 2026-12-15: "0 B")
                    have = folder_bytes(watch)
                    part = watch
                else:
                    try:
                        have = part.stat().st_blocks * 512       # real bytes (aria2c may reserve the full size)
                    except OSError:
                        have = 0
                last = seen.get(part)
                rate = (have - last[0]) / (now - last[1]) if last and now > last[1] else 0
                seen[part] = (have, now)
                line += (f", {progress_log.size(have)}"
                         + (f" of {progress_log.size(size)} ({min(100, 100 * have / size):.0f}%)" if size else "")
                         + (f", {rate / 1e6:.1f} MB/s" if last else ""))
                if last and rate > 0 and size and have < size:
                    line += f", about {progress_log.elapsed((size - have) / rate)} left"
                if last and have == last[0]:
                    line += "  (NO NEW BYTES since the last report)"
            elif tid in HASHED:
                got, total = HASHED[tid]
                line += (f"; checksum read {progress_log.size(got)} of {progress_log.size(total)}"
                         f" ({100 * got / total if total else 100:.0f}%), this part {progress_log.elapsed(now - since)}")
            else:
                line += f" (this part {progress_log.elapsed(now - since)})"
            lines.append(line)
        return lines

    beat = progress_log.Heartbeat("stage.py", report).start()
    try:
        for n, text, err in run_parallel(work, range(len(jobs)), workers):
            if err is not None:
                raise err
            it, job, _, _, size, _ = jobs[n]
            finished += 1
            done_bytes += size
            real.write(f"\n[{finished}/{len(jobs)} done] {it['id']}: {job.name} ({gb(size)}; "
                       f"{gb(done_bytes)} of {gb(total_bytes)} done)\n{text}")
            real.flush()
            result = " ".join(text.split())[:200]
            progress_log.log("stage.py", f"done  {n + 1}/{len(jobs)} ({finished} of {len(jobs)} finished) "
                             f"{jobs[n][3]}: {result}")
            state.save()
    finally:
        beat.stop()
        sys.stdout = real
        # the lists at the end in manifest order, as one at a time would give them
        place = {(j[0]["id"], j[1].name): n for n, j in enumerate(jobs)}
        first = {}
        for (item_id, _), n in place.items():
            first.setdefault(item_id, n)
        failures.sort(key=lambda f: first.get(f[0], -1))
        dead.sort(key=lambda d: place.get((d[0], d[1]), -1))
        state.save()


def union_items(data, profiles, only):
    """The items of every profile in `profiles`, each once, in manifest order."""
    wanted = set()
    for prof in profiles:
        wanted.update(it["id"] for it in select_items(data, prof, only))
    return [it for it in data["items"] if it["id"] in wanted]


def full_cmd(root, *rest):
    """A stage.py command line to copy and paste as it is (DEV 2026-12-15: "`download` again" was not enough)."""
    return shlex.join(["python3", str(Path(__file__).resolve()), "--root", str(root), *rest])


def guide_hint(data, profiles, items, root):
    """The `guide --profile P` command for each profile that holds one of `items` (guide takes one profile)."""
    ids = {it["id"] for it in items}
    hit = [p for p in profiles if ids & {it["id"] for it in select_items(data, p, None)}] or profiles[:1]
    return " then ".join(f"`{full_cmd(root, 'guide', '--profile', p)}`" for p in hit)


def job_hand_step(job, error):
    """A `guide` step for one file that `download` could not make."""
    step = fetch.hand_step(job.entry, error)
    if job.folder:
        return step
    step["save_as"] = job.name
    kind = fetch.entry_kind(job.entry)
    if job.printed and not job.entry.get("do"):
        # a page with no PDF to download (or a `print` entry): there is nothing to "download", only to print
        step["open"] = job.entry.get("open") or job.url or step["open"]
        step["do"] = (f"This page has no PDF to download. Print it: press Ctrl+P, choose Save as PDF, "
                      f"and save it as {Path(job.name).name}.")
    elif not job.entry.get("do") and kind not in ("print", "pmtiles"):
        step["open"] = job.entry.get("open") or job.url or step["open"]
        step["do"] = f"Download this file (save it as {Path(job.name).name})."
    return step


def folder_stale(job, target):
    """Why a folder already in the store must be built again (--refresh, or its job's `stale` check), or ""."""
    if job.folder and job.refresh and target.is_dir():
        return "--refresh"
    if not (job.folder and job.stale and target.is_dir()):
        return ""
    return job.stale(target) or ""


def stage_one(state, it, job, target, rel, part, quiet):
    """Make one Job's file (or folder) in the store: download/print/extract into work/partial/, check it,
    then move it into downloads/<id>/."""
    if job.folder:
        rebuild = folder_stale(job, target)
        if target.is_dir() and not rebuild:
            print("  already in the store")
        else:
            if rebuild:
                print(f"  in the store, building it again: {rebuild}")
            set_phase(f"{rel}: building" + (f" ({job.note})" if job.note else ""))
            job.make(part, quiet)
            target.parent.mkdir(parents=True, exist_ok=True)
            if rebuild:                       # the new folder is complete; only now drop the old one
                shutil.rmtree(target)
            os.replace(part, target)
            print(f"  unpacked into downloads/{rel}" + (f" ({job.note})" if job.note else ""))
        with state.lock:
            entry = {"url": job.url, "sha256": None, "checked_against": job.note or "none"}
            if rebuild:
                state.data["files"][rel] = entry
            else:
                state.data["files"].setdefault(rel, entry)
        return
    expected = job.expected
    fresh = job.refresh or not target.exists()
    if not fresh:
        set_phase(f"{rel}: in the store; reading it for its checksum ({progress_log.size(target.stat().st_size)}; "
                  "quick when the saved checksum still fits)")
        digest = hash_with_cache(state, target)
        if expected and digest != expected:
            raise RuntimeError(f"downloads/{rel} is in the store but its checksum does not match the "
                               "published one; delete it and run again")
        print("  already in the store, checksum OK" if expected else "  already in the store")
    else:
        part.parent.mkdir(parents=True, exist_ok=True)
        if part.exists() and job.size and part.stat().st_size == job.size and not aria2_control(part).exists():
            print("  partial file is complete, skipping download")
        else:
            if job.note:
                print(f"  {job.note}")
            if job.watch:                    # built in its own work folder; the .part file comes at the end
                set_phase(f"{rel}: building in {job.watch} (the files it fetches land there; the finished file "
                          "comes at the end)")
            else:
                set_phase(f"{rel}: downloading into work/partial/{part.name}"
                          + (f" ({progress_log.size(job.size)})" if job.size else ""))
            job.make(part, quiet)
        if (job.pdf if rule_type(it) == "fetch" else it.get("format") == "PDF"):
            with open(part, "rb") as f:
                if not f.read(1024).lstrip().startswith(b"%PDF"):
                    part.unlink()
                    raise RuntimeError(f"{job.url} did not return a PDF (probably a web page); "
                                       "fetch it by hand")
        set_phase(f"{rel}: downloaded; reading it for its checksum ({progress_log.size(part.stat().st_size)})")
        digest = sha256_file(part)
        if expected and digest != expected:
            got = part.stat().st_size
            part.unlink()
            aria2_control(part).unlink(missing_ok=True)
            size = f"{got:,} bytes" + (f", expected {job.size:,}" if job.size else "")
            raise RuntimeError(f"checksum mismatch after download; the bad file was deleted\n"
                               f"      file URL: {job.url}\n"
                               f"      expected sha256: {expected} (published .sha256)\n"
                               f"      actual sha256:   {digest} ({size})")
        target.parent.mkdir(parents=True, exist_ok=True)
        same = job.refresh and hash_with_cache(state, target) == digest
        if same:                             # keep the old file and its time: nothing to copy to a stick
            part.unlink()
            print("  fetched again: the same as the copy in the store")
        else:
            os.replace(part, target)         # in one step: the old copy is there until the new one is complete
        state.remember_hash(target, digest)
        print("  checksum OK (matches the published .sha256)" if expected
              else "  done; checksum recorded (no published checksum to compare)")
    with state.lock:
        record = state.data["files"].get(rel, {})
        if expected or fresh or not record:
            record = {"url": job.url, "sha256": digest,
                      "checked_against": "published .sha256" if expected else "none"}
        state.data["files"][rel] = record


def cmd_link(args):
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    state = State(lay)
    adopt_saved(lay, select_items(data, args.profile, None), state)
    rc = link_profile(lay, data, args.profile, state)
    state.save()
    return rc


def cmd_checksums(args):
    lay = Layout(args.root)
    content = lay.content(args.profile)
    if not content.is_dir():
        die(f"{content} does not exist yet; run download first")
    state = State(lay)
    rc = write_checksums(state, content)
    state.save()
    return rc


def cmd_index(args):
    """Build the PDF text ZIMs (content/pdf_index.py) in each profile's staging folder, then rewrite
    CHECKSUMS.sha256 so they are checked like every other file."""
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    profiles = list(data["profiles"]) if args.profile == "all" else [args.profile]
    for profile in profiles:
        if profile not in data["profiles"]:
            die(f"unknown profile {profile!r}; choose from {', '.join(data['profiles'])}")
    found = pdf_index.tools(ocr=not args.no_ocr)
    missing = [t for t in ("pdftotext", "pdfinfo", "zimwriterfs") if not found[t]]
    if missing:
        die(f"missing program(s): {', '.join(missing)} (sudo apt install poppler-utils zim-tools)")
    if not args.no_ocr and not (found["tesseract"] and found["pdftoppm"]):
        print("NOTE: tesseract is not installed, so scanned pages stay unsearchable "
              "(sudo apt install tesseract-ocr, or pass --no-ocr to hide this note).")
    state = State(lay)
    rc = 0
    for profile in profiles:
        content = lay.content(profile)
        if not content.is_dir():
            print(f"\n{profile}: {content} does not exist yet; run download first")
            rc = 1
            continue
        print(f"\nIndexing the PDFs of {profile} ({content})")
        progress_log.log("stage.py", f"index {profile}: PDF text ZIMs (step 1 of 4)")
        try:
            summary = pdf_index.index_profile(content, data.get("folders") or {}, select_items(data, profile, None),
                                              lay.root / "work", lambda p: hash_with_cache(state, p), found,
                                              say, force=args.force,
                                              embed=bool(data["profiles"][profile].get("embed_pdfs")),
                                              jobs=args.jobs)
        finally:
            state.save()
        for cat, info in summary.items():
            extra = ""
            if info["pages"]:
                extra = f", {info['pages']} pages ({info['ocr']} read by OCR, {info['no_text']} with no text)"
            if info.get("embedded"):
                extra += ", PDFs inside"
            print(f"  {info['zim'].relative_to(content)}: {info['pdfs']} PDFs{extra}, "
                  f"{info['size'] / 1e6:.1f} MB{' (unchanged)' if not info['built'] else ''}")
        total = sum(i["size"] for i in summary.values())
        print(f"  Total PDF text ZIMs for {profile}: {total / 1e6:.1f} MB")
        if not args.no_maps:
            progress_log.log("stage.py", f"index {profile}: street map search (step 2 of 4)")
            rc |= index_maps(content, args, profile, data["profiles"][profile].get("street_search") or [],
                             lay.root / "work" / "map-search" / profile)
        progress_log.log("stage.py", f"index {profile}: Browse Wikisource list (step 3 of 4)")
        rc |= index_wikisource(content, args, profile,
                               str((data.get("folders") or {}).get("wikipedia") or "05-wikipedia/").strip("/"))
        progress_log.log("stage.py", f"index {profile}: CHECKSUMS.sha256 (step 4 of 4)")
        rc |= write_checksums(state, content, args.jobs)
        state.save()
        progress_log.log("stage.py", f"index {profile}: done")
    return rc


def say(message):
    """Print a progress message and copy it into the progress log (make-stick's `tail -f` file), if one is set."""
    print(message, flush=True)
    progress_log.log("stage.py", message)


def index_maps(content, args, profile, street_search, cache):
    """Street map place-name search for one profile (content/map_search.py). street_search: the region
    files (content/regions/) where every street is searchable (manifest profile `street_search`). cache:
    each map file's names once read (<root>/work/map-search/<profile>/), so a stopped run goes on."""
    print(f"\nMaking the street map searchable for {profile} ({args.jobs} at a time)")
    try:
        regions = {name: json.loads((fetch.REGIONS / name).read_text()) for name in street_search}
        info = map_search.index_profile(content, jobs=args.jobs, log=say,
                                        force=args.force, regions=regions, cache=cache)
    except (OSError, ValueError) as e:
        print(f"WARNING: street map search not built: {e}")
        return 1
    if info is None:
        print("  No street map file in this profile; no map search.")
        return 0
    print(f"  {map_search.SEARCH_DIR}/: {info['count']} names in {info['files']} files, "
          f"{info['size'] / 1e6:.1f} MB{'' if info['built'] else ' (unchanged)'}")
    return 0


def index_wikisource(content, args, profile, folder):
    """The Browse Wikisource list for one profile (content/wikisource_browse.py): only the authors and works in
    this profile's Wikisource ZIM. Nothing to do without the item or the ZIM."""
    try:
        info = wikisource_browse.index_profile(content, folder, log=say, force=args.force)
    except (OSError, ValueError, RuntimeError) as e:
        print(f"WARNING: Browse Wikisource list not built for {profile}: {e}")
        return 1
    if info is None:
        return 0
    print(f"  {folder}/{wikisource_browse.FOLDER}/{wikisource_browse.FILTERED}: {info['cats']} of {info['all_cats']} "
          f"categories, {info['pages']} of {info['all_pages']} authors and works are in {info['zim']}"
          f"{'' if info['built'] else ' (unchanged)'}")
    return 0


VERIFY_EVERY = 30          # seconds between whole-job progress lines while verify_folder hashes (DEV 2026-12-15)


class VerifyProgress:
    """Whole-job progress while verify_folder hashes (DEV 2026-12-15): every VERIFY_EVERY seconds one line on
    the terminal and in the progress log with files done of total, GB done of total with a percent, the speed
    over the last interval, the time so far and an estimate of the time left (from the average speed so far).
    Bytes count finished files plus how far each file being read has got (HASHED)."""

    def __init__(self, files, total, out=True, every=None):
        self.files, self.total, self.out = files, total, out
        self.every = VERIFY_EVERY if every is None else every
        self.done_files = self.done_bytes = 0
        self.lock = threading.Lock()
        self.start = self.last_time = time.monotonic()
        self.last_bytes = 0
        self.stop_event = threading.Event()
        self.thread = None

    def file_done(self, size):
        with self.lock:
            self.done_files += 1
            self.done_bytes += size

    def bytes_read(self):
        with self.lock:
            done = self.done_bytes
        return min(self.total, done + sum(got for got, _ in list(HASHED.values())))

    def line(self, now=None, final=False):
        now = time.monotonic() if now is None else now
        got = self.total if final else self.bytes_read()
        took = now - self.start
        share = 100 * got / self.total if self.total else 100
        text = (f"progress: {self.done_files} of {self.files} files, {progress_log.size(got)} of "
                f"{progress_log.size(self.total)} ({share:.0f}%)")
        if final:
            rate = got / took if took > 0 else 0
            return text + f", {progress_log.size(rate)}/s on average, took {progress_log.elapsed(took)}"
        span = now - self.last_time
        rate_now = (got - self.last_bytes) / span if span > 0 else 0
        self.last_time, self.last_bytes = now, got
        text += f", {progress_log.size(rate_now)}/s now, {progress_log.elapsed(took)} so far"
        average = got / took if took > 0 else 0
        if average > 0 and got < self.total:
            text += f", about {progress_log.elapsed((self.total - got) / average)} left"
        return text

    def say(self, text):
        if self.out:
            print(f"  {text}", flush=True)
        progress_log.log("stage.py", f"  checksums {text}")

    def _run(self):
        while not self.stop_event.wait(self.every):
            try:
                self.say(self.line())
            except Exception as e:             # pylint: disable=broad-except  # progress must never stop a check
                progress_log.log("stage.py", f"  (checksum progress failed: {e})")

    def __enter__(self):
        self.say(f"{self.files} files, {progress_log.size(self.total)} to read; a progress line every "
                 f"{self.every:g} seconds (files, GB, speed, time so far and left)")
        self.thread = threading.Thread(target=self._run, name="verify-progress", daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop_event.set()
        self.thread.join(timeout=5)
        if exc[0] is None:
            self.say(self.line(final=True))


def verify_folder(root, progress=True, only=None, jobs=None):
    """Re-hash every file listed in root/CHECKSUMS.sha256 (no cache; follows symlinks). Read-only.

    Returns (count, bad, extra): number of listed files, a list of "missing: ..." /
    "checksum mismatch: ..." problems, and files on disk that the list does not mention.
    With only (a set of relative paths), every listed file must still be there, but only those in
    the set are re-hashed (make-stick --practice on a kept image: the files rsync copied).
    jobs: files hashed at once (default every processor core, DEV A1 2026-12-13; 1 = one by one).
    progress: print a whole-job progress line every VERIFY_EVERY seconds (VerifyProgress); the progress log
    gets the lines either way when it is on.
    Used by `verify` here and by usb/self_test.py.
    """
    listing = root / CHECKSUMS
    bad, listed = [], set()
    entries = [ln.rstrip("\n").split("  ", 1) for ln in listing.read_text().splitlines() if ln]
    jobs = DEFAULT_JOBS if jobs is None else max(1, jobs)
    to_hash = [(n, entry[1]) for n, entry in enumerate(entries, 1) if len(entry) == 2
               and (only is None or entry[1] in only) and (root / entry[1]).is_file()]
    sizes = {}
    for n, rel in to_hash:
        try:
            sizes[n] = (root / rel).stat().st_size
        except OSError:
            sizes[n] = 0
    digests = {}

    def one(task):
        try:
            return task[0], sha256_file(root / task[1])
        except OSError as err:
            return task[0], err
    meter = VerifyProgress(len(to_hash), sum(sizes.values()), out=progress)
    pool = ThreadPoolExecutor(max_workers=min(jobs, len(to_hash))) if jobs > 1 and len(to_hash) > 1 else None
    try:
        with meter:
            # as_completed, not map: a finished file counts at once, even behind a big one still being read
            for n, digest in (f.result() for f in as_completed([pool.submit(one, t) for t in to_hash])) \
                    if pool else map(one, to_hash):
                digests[n] = digest
                meter.file_done(sizes[n])
    finally:
        if pool:
            pool.shutdown(wait=True, cancel_futures=True)
    for n, entry in enumerate(entries, 1):
        if len(entry) != 2:
            bad.append(f"unreadable line {n} in {CHECKSUMS}")
            continue
        digest, rel = entry
        listed.add(rel)
        if not (root / rel).is_file():
            bad.append(f"missing: {rel}")
        elif n in digests and digests[n] != digest:
            bad.append(f"unreadable: {rel} ({digests[n]})" if isinstance(digests[n], OSError)
                       else f"checksum mismatch: {rel}")
    extra = [p.relative_to(root).as_posix() for p in walk_files(root)
             if p.is_file() and p.relative_to(root).as_posix() not in listed | {CHECKSUMS}
             and not p.relative_to(root).parts[0].startswith((".", "System Volume Information"))]
    return len(entries), bad, extra


def cmd_verify(args):
    if args.folder:
        root = Path(args.folder).expanduser()
    else:
        root = Layout(args.root).content(args.profile)
    if not (root / CHECKSUMS).is_file():
        die(f"no {CHECKSUMS} in {root}")
    print(f"Verifying the files in {root} (full re-read, no cache)...")
    count, bad, extra = verify_folder(root, jobs=args.jobs)
    for rel in extra:
        print(f"  note: not in {CHECKSUMS}: {rel}")
    if bad:
        print("FAILED:\n  " + "\n  ".join(bad))
        return 1
    print(f"OK: all {count} files match.")
    return 0


# ------------------------------------------------------------------------------------------------
# Hand-fetched items: numbered checklist (`manual`) and guided pickup from ~/Downloads (`guide`)

PARTIAL_SUFFIXES = (".crdownload", ".part", ".download", ".tmp", ".partial")


def item_steps(it):
    """The hand steps of an item: the manifest's `steps` list, else one step from url and latest_rule.how.

    Each step: {open: URL, do: what to click or save, into: sub-folder of downloads/<id>/ (optional),
    expect: file pattern such as "*.pdf" (optional), label: short name (optional), pdf: regex the right
    PDF link on the page matches (optional; used by `check`)}."""
    steps = it.get("steps")
    if steps:
        return [dict(s) for s in steps]
    rule = it.get("latest_rule") or {}
    what = rule.get("how") or f"Download {it.get('file_name')}"
    return [{"open": it.get("url") or "", "do": what}]


def step_folder(lay, it, step):
    folder = lay.store / it["id"]
    if step.get("save_as"):
        return (folder / step["save_as"]).parent
    return folder / step["into"] if step.get("into") else folder


def step_done(lay, it, step, state):
    """Has a person (or `download`) put this step's file(s) in the store?"""
    if step.get("save_as"):
        return (lay.store / it["id"] / step["save_as"]).is_file()
    folder = step_folder(lay, it, step)
    if not folder.is_dir():
        return False
    files = [p for p in walk_files(folder) if p.is_file() and not p.name.startswith(".")]
    if step.get("expect"):
        files = [p for p in files if Path(p.name.lower()).match(step["expect"].lower())]
    if is_auto(it):                      # a failed automatic item: only files a person added (or saved over) count
        files = [p for p in files if not state.downloaded(p.relative_to(lay.store).as_posix())
                 or saved_over(lay, state, p)]
    return bool(files)


def saved_over(lay, state, path):
    """Is path a file `download` made that a person has since saved over (its SHA-256 no longer matches)?"""
    rec = state.data["files"].get(path.relative_to(lay.store).as_posix())
    return bool(rec and rec.get("sha256")) and hash_with_cache(state, path) != rec["sha256"]


def forget_download(lay, state, path):
    """A person's file now sits where `download` put one: stop treating it as downloaded."""
    if state is not None:
        state.data["files"].pop(path.relative_to(lay.store).as_posix(), None)


# Browsers save a second copy as "name (1).pdf" (Chrome, Edge) or "name(1).pdf" (Firefox). DEV 2026-12-08.
NUMBERED = re.compile(r"^(?P<stem>.+?) ?\((?P<n>\d{1,3})\)(?P<ext>\.[^.\s]+)?$")


def base_name(name):
    """"guide (1).pdf" -> "guide.pdf"; other names unchanged."""
    m = NUMBERED.match(name)
    return f"{m.group('stem')}{m.group('ext') or ''}" if m else name


def merge_numbered(lay, folder, state):
    """A browser-numbered copy ("x (1).pdf") saved next to "x.pdf" in a store folder is a newer download of
    x.pdf: put it in x.pdf's place (byte-for-byte compare, the old one to work/replaced/).
    Returns [(copy name, target, how, old)]."""
    out = []
    if not folder.is_dir():
        return out
    files = [p for p in walk_files(folder) if p.is_file()]
    for p in sorted(files, key=lambda q: (q.stat().st_mtime_ns, q.name)):     # oldest first: the newest copy wins
        if (p.is_symlink() or p.name.startswith(".") or p.name.lower().endswith(PARTIAL_SUFFIXES)
                or base_name(p.name) == p.name or state.downloaded(p.relative_to(lay.store).as_posix())):
            continue
        target = p.with_name(base_name(p.name))
        if not target.is_file() or not_a_pdf(p, target):
            continue
        out.append((p.name, target, *put_in_place(lay, p, target, state)))
    return out


def tree_snapshot(folder):
    """{path under folder: (size, mtime_ns)} of every file, sub-folders included."""
    if not folder.is_dir():
        return {}
    return {q.relative_to(folder).as_posix(): (q.stat().st_size, q.stat().st_mtime_ns)
            for q in walk_files(folder) if q.is_file() and not q.is_symlink()}


def failed_steps(it, state):
    info = state.data.get("failed", {}).get(it["id"])
    if info is None:
        return None
    if isinstance(info, str):            # store.json from an earlier version of this script
        info = {"error": info, "steps": None}
    steps = info.get("steps") or [dict(s, why=info.get("error")) for s in item_steps(it)]
    return steps


def checklist(lay, items, state):
    """[(item, step, done)] in manifest order: every step of a hand-fetched item, plus the steps of
    automatic items (or of their entries) whose last download failed."""
    out = []
    for it in items:
        steps = item_steps(it) if not is_auto(it) else failed_steps(it, state)
        for step in steps or []:
            out.append((it, step, step_done(lay, it, step, state)))
    return out


def print_step(n, total, it, step, lay, state):
    print(f"Step {n} of {total}: {step.get('label') or it['name']}")
    print(f"    item:   {it['id']} ({it['tier']}, about {it['size_mb'] / 1000:.2f} GB)")
    if step.get("why"):
        print(f"    why:    the automatic download failed: {step['why']}")
    print(f"    open:   {step['open']}")
    print(f"    do:     {step['do']}")
    if step.get("expect"):
        print(f"    files:  {step['expect']}")
    folder = step_folder(lay, it, step)
    folder.mkdir(parents=True, exist_ok=True)     # so the browser's "Save as" can go straight there
    if step.get("save_as"):
        print(f"    save:   {folder}/   (folder ready)")
        print(f"    name:   {Path(step['save_as']).name}   (any name is fine: a file saved in that folder is renamed)")
    else:
        print(f"    save:   {folder}/   (folder ready)")


def stray_files(lay, it, step, state):
    """Files a person saved into a `save_as` step's folder under another name (the browser's own name):
    finished files with the same extension that no step of the item names and `download` did not make."""
    if not step.get("save_as"):
        return []
    folder = step_folder(lay, it, step)
    if not folder.is_dir():
        return []
    steps = item_steps(it) if not is_auto(it) else (failed_steps(it, state) or [])
    named = {(lay.store / it["id"] / s["save_as"]).resolve() for s in steps if s.get("save_as")}
    suffix = Path(step["save_as"]).suffix.lower()
    out = []
    for p in sorted(folder.iterdir()):
        if (not p.is_file() or p.name.startswith(".") or p.name.lower().endswith(PARTIAL_SUFFIXES)
                or p.resolve() in named or p.suffix.lower() != suffix
                or state.downloaded(p.relative_to(lay.store).as_posix())):
            continue
        out.append(p)
    return out


def put_in_place(lay, new, target, state=None):
    """Move `new` to `target` in the store. A target already there that is byte for byte the same is kept and
    `new` is deleted; a different one is first moved to <root>/work/replaced/ (off the drive), so nothing is
    lost. Returns ("moved" | "same" | "replaced", where the old file went or None).
    DEV A1 2026-12-08: `guide --refresh` compares byte for byte."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file():
        shutil.move(str(new), str(target))
        forget_download(lay, state, target)
        return "moved", None
    if filecmp.cmp(new, target, shallow=False):
        new.unlink()
        return "same", None
    forget_download(lay, state, target)
    rel = target.relative_to(lay.store)
    old = lay.root / "work" / "replaced" / rel.parent / f"{target.stem}.{time.strftime('%Y%m%d-%H%M%S')}{target.suffix}"
    old.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(target), str(old))
    shutil.move(str(new), str(target))
    return "replaced", old


def not_a_pdf(path, target):
    """Error text when target wants a PDF and path is not one (a saved web page), else None."""
    if target.suffix.lower() == ".pdf":
        with open(path, "rb") as f:
            if not f.read(1024).lstrip().startswith(b"%PDF"):
                return f"{path.name} is not a PDF (a web page?)"
    return None


def placed_text(how, old, name):
    if how == "same":
        return f"the same, byte for byte, as the {name} you already have; kept that one"
    if how == "replaced":
        return f"different from the old {name}: the new one is in place, the old one is in {old}"
    return None


def adopt(lay, it, step, path, state=None):
    """Put a file saved by hand in place under the step's save_as name.
    Returns (error text or None, "moved" | "same" | "replaced", old file or None)."""
    target = lay.store / it["id"] / step["save_as"]
    err = not_a_pdf(path, target)
    if err:
        return err, None, None
    how, old = put_in_place(lay, path, target, state)
    return None, how, old


def adopt_saved(lay, items, state):
    """Before listing hand steps: a file saved by hand into a step's folder under another name finishes
    that step when it is the only such file and the only open step that saves into that folder.
    DEV saved a PDF into the shown folder with the browser's name and `guide` kept asking (2026-12-08)."""
    for it in items:
        for name, target, how, old in merge_numbered(lay, lay.store / it["id"], state):
            print(f"Found {name} next to {target.name} ({target.parent}/): {placed_text(how, old, target.name) or 'moved'}")
    open_steps = [(it, step) for it, step, done in checklist(lay, items, state) if not done and step.get("save_as")]
    for it, step in open_steps:
        folder = step_folder(lay, it, step)
        sharing = [s for i, s in open_steps if i is it and step_folder(lay, i, s) == folder]
        strays = stray_files(lay, it, step, state)
        if len(sharing) != 1 or len(strays) != 1:
            if strays:
                print(f"NOTE {it['id']}: {len(strays)} files saved by hand in {folder}/ "
                      f"({', '.join(p.name for p in strays)}); the step needs {step['save_as']}.")
            continue
        err, *_ = adopt(lay, it, step, strays[0], state)
        if err:
            print(f"NOTE {it['id']}: {err}; not used for {step['save_as']}.")
        else:
            print(f"Found {strays[0].name} saved by hand: renamed to {lay.store / it['id'] / step['save_as']}")


def default_downloads():
    try:
        r = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, check=False)
        if r.returncode == 0 and r.stdout.strip() and Path(r.stdout.strip()) != Path.home():
            return Path(r.stdout.strip())
    except OSError:
        pass
    return Path.home() / "Downloads"


def cmd_manual(args):
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    state = State(lay)
    items = select_items(data, args.profile, args.only)
    adopt_saved(lay, items, state)
    steps = checklist(lay, items, state)
    todo = sum(1 for *_, done in steps if not done)
    print(f"{len(steps)} hand steps for {args.profile} ({todo} still to do). Easiest: run\n"
          f"    python3 {sys.argv[0]} guide --profile {args.profile}\n"
          "which opens each page and moves what you download from your Downloads folder into place.\n"
          f"Or save each file yourself into the folder shown, then run `link --profile {args.profile}`.\n"
          "The store is shared, so a file saved once is used by every profile.\n")
    for n, (it, step, done) in enumerate(steps, 1):
        print(("[done] " if done else "[todo] "), end="")
        print_step(n, len(steps), it, step, lay, state)
        print()
    return 0


def new_downloads(folder, before, started, pattern):
    """Files in folder that appeared or changed since `before` (a snapshot), finished downloads only."""
    found, partial = [], []
    if not folder.is_dir():
        return found, partial
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        st = p.stat()
        if before.get(p.name) == (st.st_size, st.st_mtime_ns) and st.st_mtime < started:
            continue
        if p.name.lower().endswith(PARTIAL_SUFFIXES):
            partial.append(p)
        elif not pattern or Path(p.name.lower()).match(pattern.lower()):
            found.append(p)
    return found, partial


def snapshot(folder):
    if not folder.is_dir():
        return {}
    return {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in folder.iterdir() if p.is_file()}


def open_in_browser(url):
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or not shutil.which("xdg-open"):
        return False
    subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # pylint: disable=consider-using-with
    return True


def move_into(files, dest, lay, state=None):
    """Move files from the Downloads folder into dest. A browser-numbered name ("x (1).pdf") goes in as
    "x.pdf". A file byte for byte the same as one already in dest is not added (deleted); a different file of
    the same name takes the old one's place, and the old one goes to <root>/work/replaced/.
    Returns [(path, how, old)]."""
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for p in files:
        same = next((q for q in sorted(dest.iterdir()) if q.is_file() and q.stat().st_size == p.stat().st_size
                     and filecmp.cmp(p, q, shallow=False)), None)
        if same is not None:
            p.unlink()
            out.append((same, "same", None))
            continue
        target = dest / base_name(p.name)
        out.append((target, *put_in_place(lay, p, target, state)))
    return out


def refresh_steps(lay, data, items, wanted, state):
    """guide --refresh ITEMS: every step of those items, done or not. Automatic items have no hand steps
    unless their last download failed: `download` already gets their newest version."""
    ids = [w for w in wanted.split(",") if w]
    known = {it["id"]: it for it in data["items"]}
    unknown = [i for i in ids if i not in known]
    if unknown:
        die(f"unknown item id(s): {', '.join(unknown)}")
    steps = []
    by_id = {it["id"]: it for it in items}
    for i in ids:
        it = by_id.get(i)
        if it is None:
            print(f"{i} is not in this profile; nothing to refresh.")
            continue
        its = item_steps(it) if not is_auto(it) else (failed_steps(it, state) or auto_refresh_steps(lay, it, state))
        if not its:
            print(f"{i} has no files in the store yet: run `download` first.")
        steps += [(it, s) for s in its]
    return steps


def auto_refresh_steps(lay, it, state):
    """--refresh of an automatic item: `download` never fetches a file it already has, so a newer version
    under the same name comes by hand. One file: a step with that name (any saved name is renamed);
    several (or a Kiwix ZIM): one step for the item's folder."""
    files = item_store_files(it, lay.store, state)
    if not files:
        return []
    page = it.get("url") or ""
    if len(files) == 1:
        return [{"open": page, "do": f"Download the newest version of {Path(files[0][0]).name}.",
                 "save_as": files[0][0]}]
    return [{"open": page, "do": "Download the newer files of this item; each replaces the file of the same name."}]


def cmd_guide(args):
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    state = State(lay)
    downloads = Path(args.downloads).expanduser() if args.downloads else default_downloads()
    items = select_items(data, args.profile, args.only)
    refresh = bool(args.refresh)
    if refresh:
        steps = refresh_steps(lay, data, items, args.refresh, state)
        if not steps:
            return 0
    else:
        adopt_saved(lay, items, state)
        steps = [(it, step) for it, step, done in checklist(lay, items, state) if not done]
    if not steps:
        print(f"Nothing to fetch by hand for {args.profile}: every hand step has files in the store.")
        return 0
    if refresh:
        print("Refresh: each step is shown even though it has a file. A new file that is byte for byte the "
              "same as the one\nyou have is not kept twice; a different one takes its place, and the old one "
              f"goes to {lay.root / 'work' / 'replaced'}/.\n")
    print(f"{len(steps)} hand steps to do for {args.profile}. For each one: the page opens in your browser "
          "(or copy the link),\nyou download what it says, then press Enter here. New files in "
          f"{downloads}/\nare moved into the right store folder for you; a file you save straight into the "
          "folder shown\nis used too, whatever its name (saving over the old file, or a \"name (1).pdf\" copy, is fine). You can stop at any time (q) "
          "and run this again later;\nfinished steps are skipped.\n")
    moved_total, skipped = 0, 0
    for n, (it, step) in enumerate(steps, 1):
        print_step(n, len(steps), it, step, lay, state)
        before, started = snapshot(downloads), time.time()
        folder_before = tree_snapshot(step_folder(lay, it, step))
        if not args.no_open and open_in_browser(step["open"]):
            print("    (opened in your browser)")
        while True:
            ans = confirm("    Press Enter when the download has finished (s = skip, q = quit): ").lower()
            if ans == "q":
                print(f"\nStopped. {moved_total} files moved; run `guide --profile {args.profile}` again to go on.")
                if moved_total:
                    link_profile(lay, data, args.profile, state)
                    state.save()
                return 0
            if ans == "s":
                skipped += 1
                print("    skipped\n")
                break
            found, partial = new_downloads(downloads, before, started, step.get("expect"))
            if found and step.get("save_as"):
                newest = max(found, key=lambda p: p.stat().st_mtime)
                err, how, old = adopt(lay, it, step, newest, state)
                if err:
                    print(f"    {err}; not moved. Try again.")
                    continue
                target = lay.store / it["id"] / step["save_as"]
                print(f"    {newest.name}: {placed_text(how, old, target.name)}" if how != "moved"
                      else f"    moved {newest.name}  ->  {target}")
                moved_total += how != "same"
                for p in found:
                    if p != newest:
                        print(f"    (left {p.name} in {downloads}/: this step needs one file)")
                print()
                break
            folder = step_folder(lay, it, step)
            if found:
                for m, how, old in move_into(found, folder, lay, state):
                    print(f"    {m.name}: {placed_text(how, old, m.name)}" if how != "moved"
                          else f"    moved {m.name}  ->  {m.parent}/")
                    moved_total += how != "same"
                print()
                break
            merged = merge_numbered(lay, folder, state)
            for name, tgt, how, old in merged:
                print(f"    found {name} next to {tgt.name}: {placed_text(how, old, tgt.name) or 'moved'}")
                moved_total += how != "same"
            if merged:
                print()
                break
            target = lay.store / it["id"] / step["save_as"] if step.get("save_as") else None
            changed = [rel for rel, sig in tree_snapshot(folder).items()
                       if folder_before.get(rel) != sig and not rel.lower().endswith(PARTIAL_SUFFIXES)
                       and not Path(rel).name.startswith(".")
                       and (target is not None and folder / rel == target
                            or target is None and (not step.get("expect")
                                                   or Path(rel.lower()).match(step["expect"].lower())))]
            if changed:                    # saved over the old file (same name), or a new file in the folder
                for rel in changed:
                    forget_download(lay, state, folder / rel)
                print(f"    found {', '.join(changed)} saved in {folder}/; done"
                      + (" (saved over the old one, so it is not kept)" if any(r in folder_before for r in changed)
                         else "") + "\n")
                moved_total += len(changed)
                break
            if not refresh and step_done(lay, it, step, state):
                print("    found files already saved in the store folder; done\n")
                break
            strays = stray_files(lay, it, step, state)
            fresh = [p for p in strays
                     if folder_before.get(p.name) != (p.stat().st_size, p.stat().st_mtime_ns)]
            if len(strays) == 1 or fresh:
                pick = max(fresh or strays, key=lambda p: p.stat().st_mtime)
                err, how, old = adopt(lay, it, step, pick, state)
                if err:
                    print(f"    {err}; not used. Try again.")
                    continue
                moved_total += how != "same"
                print(f"    found {pick.name} in {folder}/: " + (placed_text(how, old, step["save_as"]) if how != "moved"
                      else f"renamed to {step['save_as']}") + "\n")
                break
            _, folder_partial = new_downloads(folder, folder_before, started, None)
            partial += folder_partial
            if partial:
                print(f"    still downloading ({', '.join(p.name for p in partial)}); wait for it to finish.")
            elif strays:
                print(f"    several files in {folder}/ ({', '.join(p.name for p in strays)}); rename the "
                      f"right one to {Path(step['save_as']).name}, then press Enter.")
            else:
                print(f"    no new {step.get('expect') or 'file'} in {downloads}/ or in {folder}/ yet. "
                      "Download it into either one.")
    print(f"Done: {moved_total} files moved, {skipped} steps skipped.")
    rc = link_profile(lay, data, args.profile, state)
    state.save()
    return rc


# ------------------------------------------------------------------------------------------------
# Link check: does every source still give a real file? (`check`)

PROBE_BYTES = 4096


def probe(url, timeout=60):
    """GET the first bytes of url (following redirects) without downloading the whole file.
    Returns {status, type, final, head (bytes), error}."""
    import tempfile                                  # pylint: disable=import-outside-toplevel
    with tempfile.NamedTemporaryFile(prefix="probe-", suffix=".hdr") as hdr:
        cmd = ["curl", "-sSL", "-A", fetch.USER_AGENT, "--connect-timeout", "30", "--max-time", str(timeout),
               "-r", f"0-{PROBE_BYTES - 1}", "-D", hdr.name, "-o", "-", url]
        with fetch.LIMITS.host(url), subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            head = proc.stdout.read(PROBE_BYTES)
            proc.kill()
            err = proc.stderr.read().decode(errors="replace").strip()
            rc = proc.wait()
        status, ctype, final = None, "", url
        for line in Path(hdr.name).read_text(errors="replace").splitlines():
            low = line.lower()
            if low.startswith("http/"):
                parts = line.split()
                status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
                ctype = ""
            elif low.startswith("content-type:"):
                ctype = line.split(":", 1)[1].strip().split(";")[0]
            elif low.startswith("location:") and status in (301, 302, 303, 307, 308):
                final = urljoin(final, line.split(":", 1)[1].strip())
    error = None
    if status is None:
        error = err or f"curl exit {rc}"
    return {"status": status, "type": ctype, "final": final, "head": head, "error": error}


def judge(res, want_pdf):
    """OK / problem text for a probe result."""
    if res["error"]:
        return "NO ANSWER", res["error"]
    st = res["status"]
    if st not in (200, 206):
        return f"HTTP {st}", f"the server answered {st}"
    if want_pdf and not res["head"].lstrip().startswith(b"%PDF"):
        return "NOT A PDF", f"got {res['type'] or 'unknown type'} instead of a PDF (a web page?)"
    return "OK", ""


def check_print(url):
    """Print a page to a temporary PDF the way `download` does. (verdict, detail)."""
    import tempfile                                  # pylint: disable=import-outside-toplevel
    with tempfile.TemporaryDirectory(prefix="check-print-") as tmp:
        try:
            fetch.print_page(url, Path(tmp) / "page.pdf")
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            return "PRINT FAILED", str(e)
    return "OK", "printed to PDF"


def pdf_links(url):
    """PDF links found on a web page (for hand steps), or None if the page could not be read."""
    try:
        html = curl_text(url)
    except RuntimeError:
        return None
    return [u for u in fetch.links(html, url) if re.search(r"\.pdf($|[?#])", u, re.I)]


def cmd_check(args):
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    profiles = list(data["profiles"]) if args.profile == "all" else [args.profile]
    items = union_items(data, profiles, args.only)
    if not args.include_kiwix:
        skipped = [it for it in items if rule_type(it) == "kiwix"]
        items = [it for it in items if rule_type(it) != "kiwix"]
    else:
        skipped = []

    def check_item(it):
        """Check one item; returns its rows (item id, file or step, verdict, detail, url)."""
        rows = []

        def add(it, what, verdict, detail, url):
            rows.append((it["id"], what, verdict, detail, url))

        if not is_auto(it):
            for step in item_steps(it):
                url = step["open"]
                res = probe(url)
                verdict, detail = judge(res, want_pdf=False)
                if verdict == "OK":
                    found = pdf_links(url)
                    if found is not None and step.get("pdf"):
                        found = [u for u in found if re.search(step["pdf"], u)]
                    if found is None:
                        verdict, detail = "UNREADABLE", "page answered but could not be read as text"
                    elif not found and not res["head"].lstrip().startswith(b"%PDF"):
                        verdict, detail = "NO PDF LINK", ("no .pdf link matching " + step["pdf"] if step.get("pdf")
                                                          else "no .pdf link on the page")
                    else:
                        detail = f"{len(found)} .pdf link(s) on the page" if found else "is a PDF"
                add(it, f"hand step: {step.get('label') or it['name']}", verdict, detail, url)
            return rows
        try:
            jobs, bad = resolve(it, lay)
        except RuntimeError as e:
            add(it, "(whole item)", "PLAN FAILED", str(e), it.get("url", ""))
            return rows
        for entry, err in bad:
            step = fetch.hand_step(entry, err)
            add(it, f"entry {fetch.entry_kind(entry)}", "PLAN FAILED", err, step["open"])
        by_entry = {}
        for job in jobs:
            key = id(job.entry)
            by_entry[key] = by_entry.get(key, 0) + 1
            if job.url is None:
                continue
            if by_entry[key] > args.sample and not args.every_file:
                continue
            if job.printed:
                what = f"{job.name} (page printed to PDF; no PDF to download)"
                if printer:
                    verdict, detail = check_print(job.url)
                else:
                    verdict, detail = "NO PRINTER", "install chromium (or weasyprint) so pages can be printed"
                add(it, what, verdict, detail, job.url)
                continue
            res = probe(job.url)
            verdict, detail = judge(res, want_pdf=job.pdf)
            if job.listed and res["status"] in (404, 410):
                add(it, job.name, "SITE DEAD LINK", "the site's page links it, but its server does not have it; "
                    "download skips it", job.url)
                continue
            mirror = it.get("mirror_url") if rule_type(it) == "fixed" and len(jobs) == 1 else None
            if verdict != "OK" and mirror:
                verdict2, detail2 = judge(probe(mirror), want_pdf=job.pdf)
                if verdict2 == "OK":
                    add(it, job.name, "OK", f"main link: {verdict}; the mirror works and download uses it", mirror)
                    continue
                detail += f"; mirror {mirror}: {verdict2}"
            add(it, job.name, verdict, detail, job.url)
        for key, n in by_entry.items():
            if n > args.sample and not args.every_file:
                rows.append((it["id"], f"({n - args.sample} more files from the same source not probed; "
                             "--every-file probes all)", "SKIPPED", "", ""))
        return rows

    printer = fetch.find_printer()
    print(f"Page printer: {printer or 'NONE FOUND (sudo apt install chromium); every printed page will fail'}")
    print(f"Checking {len(items)} items for {args.profile}, {args.jobs} at a time"
          + (f" ({len(skipped)} Kiwix items skipped; add --include-kiwix)" if skipped else "") + "...\n", flush=True)
    by_item = [None] * len(items)
    for n, item_rows, err in run_parallel(check_item, items, args.jobs):
        if err is not None:
            raise err
        by_item[n] = item_rows
        for _, what, verdict, detail, url in item_rows:   # an item's lines stay together
            if verdict == "SKIPPED":
                continue
            mark = "  ok " if verdict == "OK" else ("  -- " if verdict == "SITE DEAD LINK" else "  !! ")
            print(f"{mark}{items[n]['id']:<32} {verdict:<10} {what}" + (f"  ({detail})" if detail else ""), flush=True)
            if verdict != "OK":
                print(f"       {url}", flush=True)
    rows = [r for item_rows in by_item for r in item_rows]   # the report keeps manifest order
    problems = [r for r in rows if r[2] not in ("OK", "SKIPPED", "SITE DEAD LINK")]
    dead = [r for r in rows if r[2] == "SITE DEAD LINK"]
    report = Path(args.report) if args.report else lay.root / "work" / f"check-{args.profile}.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M")
    lines = [f"# Link check, {args.profile}, {stamp}", "",
             f"{len(items)} items, {len(rows)} rows, {len(problems)} problems, {len(dead)} dead links on source sites. "
             f"Page printer: {printer or 'none found'}.", ""]
    if problems:
        lines += ["## Problems", "", "| item | file or step | result | detail | link |", "|---|---|---|---|---|"]
        lines += [f"| {a} | {b} | {c} | {d} | {e} |" for a, b, c, d, e in problems]
        lines.append("")
    if dead:
        lines += ["## Dead links on the source sites (nothing to do; `download` skips them)", "",
                  "| item | file | link |", "|---|---|---|"]
        lines += [f"| {a} | {b} | {e} |" for a, b, _, _, e in dead]
        lines.append("")
    lines += ["## Everything checked", "", "| item | file or step | result | detail | link |", "|---|---|---|---|---|"]
    lines += [f"| {a} | {b} | {c} | {d} | {e} |" for a, b, c, d, e in rows]
    report.write_text("\n".join(lines) + "\n")
    print(f"\n{len(problems)} problem(s) in {len(rows)} checks"
          + (f"; {len(dead)} dead link(s) on the source sites, skipped by download (nothing to do)" if dead else "")
          + f". Report: {report}")
    if problems:
        print("Paste the Problems table (or the whole report) into the project thread so the sources can be fixed.")
    return 1 if problems else 0


def cmd_usb(args):
    lay = Layout(args.root)
    content = lay.content(args.profile)
    mount = Path(args.mount)
    me = Path(sys.argv[0])
    print("USB layout (made by usb/make-usb.sh; this script never partitions):")
    print("  GPT partition table")
    print(f"  partition 1: exFAT, GPT name info_partition, drive label {DRIVE_LABEL}, everything except the tail")
    print(f"  tail: the last {RESERVE_BIG_GB} GB ({RESERVE_SMALL_GB} GB on a drive under {SMALL_DRIVE_GB} GB, "
          f"profile usb64; {RESERVE_HUGE_GB} GB on a drive of {HUGE_DRIVE_GB} GB or more, profiles usb512 and usb1tb), "
          "left unallocated for the Phase 2 boot and Linux partitions\n")
    # --mountpoint, not --target: --target reports whatever file system holds the folder, so an
    # empty /media/<user>/EMERGENCY folder left behind on the system disk would look "mounted".
    r = (subprocess.run(["findmnt", "-no", "FSTYPE,LABEL,SOURCE", "--mountpoint", str(mount)],
                        capture_output=True, text=True, check=False)
         if mount.is_dir() else None)
    if r is not None and r.returncode == 0 and r.stdout.strip():
        info = r.stdout.split()
        print(f"Mounted at {mount}: {' '.join(info)}")
        if info and info[0] != "exfat":
            print("WARNING: this is not an exFAT file system.")
        if len(info) > 1 and info[1] != DRIVE_LABEL:
            print(f"WARNING: the drive label is not {DRIVE_LABEL}. Is this the right drive?")
        if content.is_dir():
            used = sum(p.stat().st_size for p in walk_files(content) if p.is_file())
            total = shutil.disk_usage(mount).total
            print(f"Staging folder holds {gb(used)}; the partition is {gb(total)}.")
            if used > total:
                print("WARNING: the staging folder does not fit on this partition.")
        print()
    elif mount.is_dir():
        print(f"WARNING: {mount} is a folder, but no drive is mounted there. Do not run the rsync "
              "commands until the USB is mounted at that exact path, or they will fill the system "
              "disk instead.\n")
    else:
        print(f"(Nothing is mounted at {mount} right now; commands shown for when it is.)\n")
    lacking = [n for n in (PERMISSIONS, START_HERE, PROFILES_PDF, CHECKSUMS) if not (content / n).is_file()]
    if lacking:
        # DEV's first real stick had no PERMISSIONS.txt (2026-12-06): its staging folder predated `link`
        # writing it. Copying such a folder gives a drive the self-test fails.
        print(f"WARNING: the staging folder {content} has no {', '.join(lacking)}. Run\n"
              f"  python3 '{me}' --root '{lay.root}' link --profile {args.profile}\n"
              "before copying, or the drive will lack them too.\n")
    src = f"{content}/"
    print("Run these yourself, in order:\n")
    print("# 1. Preview what will change (nothing is written):")
    print(f"{RSYNC_PREVIEW} '{src}' '{mount}/'\n")
    print("# 2. Copy. -L copies the files the links point to, so the drive gets real files.")
    print("#    --delete removes files on the USB that are not in the staging folder.")
    print(f"{RSYNC} '{src}' '{mount}/'\n")
    print("# 3. Check every file on the USB against CHECKSUMS.sha256:")
    print(f"python3 '{me}' verify '{mount}'")
    print(f"#    (or, without this script:  cd '{mount}' && sha256sum -c --quiet {CHECKSUMS})\n")
    print("# 4. Flush and unmount before unplugging:")
    print(f"sync && umount '{mount}'")
    return 0


def staging_links(lay):
    """{store file (resolved): [profile, ...]} for every symlink in every staging folder."""
    used = {}
    if not lay.stagings.is_dir():
        return used
    for prof in sorted(p for p in lay.stagings.iterdir() if p.is_dir()):
        for path in walk_files(prof / "info_partition"):
            if path.is_symlink() and path.exists():
                used.setdefault(path.resolve(), []).append(prof.name)
    return used


def confirm(question):
    try:
        return input(question).strip()
    except EOFError:
        return ""


def cmd_cleanup(args):
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    if not lay.store.is_dir():
        print(f"No store at {lay.store}; nothing to clean up.")
        return 0
    by_id = {it["id"]: it for it in data["items"]}
    state = State(lay)
    current, in_profiles = set(), set()
    for it in data["items"]:
        if it.get("profiles"):
            in_profiles.add(it["id"])
            current.update(p.resolve() for _, p in item_store_files(it, lay.store, state))
    linked = staging_links(lay)

    unused, still_linked = [], []
    for path in walk_files(lay.store):
        if not path.is_file() or path.is_symlink() or path.resolve() in current:
            continue
        item_id = path.relative_to(lay.store).parts[0]
        if item_id not in by_id:
            why = "not in the manifest"
        elif item_id not in in_profiles:
            why = "item is in no profile"
        elif (by_id[item_id].get("latest_rule") or {}).get("type") == "kiwix":
            why = "older build"
        else:
            why = "not a current file of its item"
        if path.resolve() in linked:
            still_linked.append((path, why, linked[path.resolve()]))
        else:
            unused.append((path, why))
    for part in walk_files(lay.partial) if lay.partial.is_dir() else []:
        if part.is_file() and part.relative_to(lay.partial).parts[0] not in in_profiles:
            unused.append((part, "unfinished download of an item in no profile"))

    for path, why, profs in still_linked:
        print(f"  kept  {path.relative_to(lay.root)}  ({why}, but still linked from "
              f"{', '.join(profs)}; run `link --profile {profs[0]}` to drop the link)")
    if not unused:
        print("Nothing to clean up: every file in the store is used by a profile.")
        return 0
    total = sum(p.stat().st_size for p, _ in unused)
    print(f"{len(unused)} files ({gb(total)}) are not used by any profile:")
    for path, why in unused:
        print(f"  {gb(path.stat().st_size):>9}  {path.relative_to(lay.root)}  ({why})")
    if not args.delete:
        print("\nNothing was deleted. To delete these files, run `cleanup --delete` and confirm.")
        return 0
    if confirm(f"\nType DELETE to delete these {len(unused)} files ({gb(total)}): ") != "DELETE":
        print("Not confirmed; nothing was deleted.")
        return 1
    for path, _ in unused:
        path.unlink()
    remove_empty_dirs(lay.store)
    remove_empty_dirs(lay.partial)
    state.prune()
    state.save()
    print(f"Deleted {len(unused)} files ({gb(total)}).")
    return 0


# ------------------------------------------------------------------------------------------------
# Migrating an old single staging folder (<old>/info_partition/ with real files) into the store


def read_checksum_file(path):
    out = {}
    if path.is_file():
        for ln in path.read_text().splitlines():
            parts = ln.split("  ", 1)
            if len(parts) == 2:
                out[parts[1]] = parts[0]
    return out


def match_old_file(rel, data, old_items):
    """Which manifest item an old staging file (path relative to info_partition) belongs to.

    Returns (item, path under the item's store folder) or (None, reason)."""
    by_id = {it["id"]: it for it in data["items"]}
    if rel in old_items and old_items[rel] in by_id:      # recorded by the old stage.py
        it = by_id[old_items[rel]]
        return it, rel[len(dest_of(it)) + 1:] if rel.startswith(dest_of(it) + "/") else Path(rel).name
    folder, name = (rel.rsplit("/", 1) + [""])[:2] if "/" in rel else ("", rel)
    for it in data["items"]:                               # automatic items: by folder and file name
        if dest_of(it) != folder or not is_auto(it):
            continue
        if it["latest_rule"]["type"] == "kiwix" and kiwix_pattern(it).match(name):
            return it, name
        if it["latest_rule"]["type"] == "fixed" and name in {n for _, n, _ in resolve_fixed(it)}:
            return it, name
    # items fetched by hand: the item whose folder holds the file (deepest folder wins)
    best = None
    for it in data["items"]:
        d = dest_of(it)
        if folder_item(it) and rel.startswith(d + "/") and (best is None or len(d) > len(best)):
            best = d
    if best is None:
        return None, "no manifest item uses this folder"
    owners = [it for it in data["items"] if folder_item(it) and dest_of(it) == best]
    if len(owners) > 1:
        return None, (f"{len(owners)} hand-fetched items share {best}/ "
                      f"({', '.join(it['id'] for it in owners)}); move it by hand into the right "
                      "downloads/<item-id>/ folder")
    return owners[0], rel[len(best) + 1:]


def same_disk(a, b):
    while not b.exists():
        b = b.parent
    return a.stat().st_dev == b.stat().st_dev


def cmd_migrate(args):
    data = load_manifest(args.manifest)
    lay = Layout(args.root)
    old = Path(args.old).expanduser().resolve()
    old_content = old / "info_partition"
    if not old_content.is_dir():
        die(f"{old_content} does not exist; give the old staging folder (the one that holds info_partition/)")
    for inside in (lay.store, lay.stagings):
        if old == inside or inside in old.parents:
            die(f"{old} is inside the new build folder's {inside.name}/; give the old staging folder")
    old_state_path = old / "work" / "state.json"
    old_state = json.loads(old_state_path.read_text()) if old_state_path.is_file() else {}
    old_items, old_sums = {}, read_checksum_file(old_content / CHECKSUMS)
    for item_id, info in (old_state.get("items") or {}).items():
        for rel, rec in (info.get("files") or {}).items():
            old_items[rel] = item_id
            if rec.get("checked_against") == "published .sha256":
                old_sums[rel] = rec["sha256"]           # checked against Kiwix's own checksum
    old_urls = {rel: rec.get("url") for info in (old_state.get("items") or {}).values()
                for rel, rec in (info.get("files") or {}).items()}
    dry = not args.yes
    state = State(lay)

    print(f"Migrating {old_content}\n     into {lay.store}"
          f"{'  (dry run: nothing is moved)' if dry else ''}\n")
    moves, left = [], []
    for path in walk_files(old_content):
        rel = path.relative_to(old_content).as_posix()
        if rel == CHECKSUMS:
            continue
        if path.is_symlink() or not path.is_file():
            left.append((rel, "not a regular file"))
            continue
        it, sub = match_old_file(rel, data, old_items)
        if it is None:
            left.append((rel, sub))
            continue
        target = lay.store / it["id"] / sub
        if target.exists():
            same = target.stat().st_size == path.stat().st_size
            left.append((rel, f"downloads/{it['id']}/{sub} already exists"
                              f"{' (same size: probably a duplicate you can delete)' if same else ''}"))
            continue
        if not same_disk(path, lay.store):
            left.append((rel, "on a different disk from the build folder, so it cannot be moved "
                              "without copying; put --root on the same disk"))
            continue
        moves.append((path, rel, it, sub, target))

    parts = []
    old_partial = old / "work" / "partial"
    if old_partial.is_dir():
        for part in sorted(old_partial.glob("*.part")):
            name = part.name[:-len(".part")]
            owner = next((it for it in data["items"] if is_auto(it) and (
                (it["latest_rule"]["type"] == "kiwix" and kiwix_pattern(it).match(name))
                or (it["latest_rule"]["type"] == "fixed" and name in {n for _, n, _ in resolve_fixed(it)}))),
                None)
            dest = lay.partial / owner["id"] / part.name if owner else None
            if owner and not dest.exists() and not (lay.store / owner["id"] / name).exists() \
                    and same_disk(part, lay.partial):
                parts.append((part, dest))
            else:
                left.append((f"(partial) {part.name}", "no matching item, already in the store, or another disk"))

    total = sum(p.stat().st_size for p, *_ in moves)
    for path, rel, it, sub, target in moves:
        print(f"  move  {gb(path.stat().st_size):>9}  {rel}  ->  downloads/{it['id']}/{sub}")
    for part, dest in parts:
        print(f"  move  {gb(part.stat().st_size):>9}  (partial) {part.name}  ->  {dest.relative_to(lay.root)}")
    for rel, why in left:
        print(f"  left  {rel}  ({why})")
    print(f"\n{len(moves)} files ({gb(total)}) and {len(parts)} unfinished downloads to move; "
          f"{len(left)} left where they are.")
    if dry:
        print("Dry run: nothing was moved. Each file is moved, not copied, so it needs no extra space. "
              "The real run first re-reads every file to check its checksum (about a minute per 10 GB "
              "[GUESS]).\nRun the same command with --yes to do it. It is safe to run again if it stops.")
        return 0

    bad = 0
    for n, (path, rel, it, sub, target) in enumerate(moves, 1):
        print(f"[{n}/{len(moves)}] checking {rel} ...", flush=True)
        digest = sha256_file(path)
        want = old_sums.get(rel)
        if want and digest != want:
            print(f"  NOT MOVED: checksum does not match the old {CHECKSUMS} (damaged?); "
                  "delete it and let `download` fetch it again")
            bad += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        os.rename(path, target)                       # same disk: a move, never a copy
        state.remember_hash(target, digest)
        store_rel = f"{it['id']}/{sub}"
        state.data["files"][store_rel] = {
            "url": old_urls.get(rel) or it["url"], "sha256": digest,
            "checked_against": "published .sha256" if (old_state.get("items") or {}).get(it["id"], {})
            .get("files", {}).get(rel, {}).get("checked_against") == "published .sha256" else "none"}
        state.save()                                  # after every file, so an interruption loses nothing
        print(f"  moved to downloads/{store_rel}" + (" (checksum OK)" if want else
                                                       " (no old checksum to compare; recorded)"))
    for part, dest in parts:
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.rename(part, dest)
    print(f"\nMoved {len(moves) - bad} files and {len(parts)} unfinished downloads; {bad} failed the check.")
    print(f"Next: `download --profile <profile>` (or `link --profile <profile>` offline) builds each "
          f"profile's links. When `left` above lists nothing you need, you can delete {old} yourself.")
    return 1 if bad else 0


# ------------------------------------------------------------------------------------------------


def positive_int(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="Run '%(prog)s COMMAND -h' for each command's options.")
    ap.add_argument("--manifest", default=str(Path(__file__).with_name("manifest.yaml")),
                    help="content manifest (default: manifest.yaml next to this script)")
    ap.add_argument("--root", help="build folder holding downloads/, staging/ and work/ (default: "
                    "INFO_PREPPER_ROOT, then the setting make-stick.py saved in ~/.config/emergency-info/config)")
    sub = ap.add_subparsers(dest="command", required=True)

    def jobs_opt(p, what):
        p.add_argument("--jobs", type=positive_int, default=DEFAULT_JOBS,
                       help=f"{what} at a time (default {DEFAULT_JOBS}: all this computer's processor cores; never more than "
                            f"{fetch.LIMITS.per_host} on one site or {fetch.LIMITS.printers} Chrome copies at once)")

    def profile_opts(p, only=True, all_ok=False):
        p.add_argument("--profile", required=True,
                       help="usb64, usb128, usb256, usb512, usb1tb" + (" or all (every profile; shared items once)" if all_ok else ""))
        if only:
            p.add_argument("--only", help="comma-separated item ids (for testing or a single refresh)")

    def refresh_opt(p):
        p.add_argument("--refresh", metavar="ITEMS", help="comma-separated item ids: fetch their files again even "
                       "though the store has files of the same name (street maps, PDFs, printed pages, a changed "
                       "link or map area); the old copy stays until the new one is complete")

    p = sub.add_parser("plan", help="show what would be downloaded (same as download --dry-run)")
    profile_opts(p, all_ok=True)
    refresh_opt(p)
    p.add_argument("--reserve-gb", type=float, default=2.0, help="spare space to keep (default 2)")
    jobs_opt(p, "items looked up")
    p = sub.add_parser("download", help="download into the store, verify, link the profile(s), write checksums")
    profile_opts(p, all_ok=True)
    p.add_argument("--dry-run", action="store_true", help="resolve and report only; write nothing")
    refresh_opt(p)
    p.add_argument("--reserve-gb", type=float, default=2.0, help="spare space to keep (default 2)")
    p.add_argument("--quiet", action="store_true", help="no curl progress bars")
    p.add_argument("--connections", type=positive_int, default=DEFAULT_CONNECTIONS,
                   help=f"connections at once for one file of {SPLIT_MIN_BYTES // GB} GB or more, with aria2c if "
                        f"installed (default {DEFAULT_CONNECTIONS}; 1 = always one connection with curl)")
    jobs_opt(p, "items looked up and files downloaded")
    p = sub.add_parser("manual", help="numbered checklist of what to fetch by hand, and where it goes")
    profile_opts(p)
    p = sub.add_parser("guide", help="walk through the hand steps, moving each download from ~/Downloads into place")
    profile_opts(p)
    p.add_argument("--downloads", help="where your browser saves files (default: your Downloads folder)")
    p.add_argument("--no-open", action="store_true", help="do not open pages in the browser; just print the links")
    p.add_argument("--refresh", metavar="ITEMS", help="comma-separated item ids: show their steps again even "
                   "though they have files, to fetch a newer version (compared byte for byte with the old one)")
    p = sub.add_parser("check", help="test every download link and hand-step page; write a report (downloads nothing)")
    p.add_argument("--profile", required=True, help="usb64, usb128, usb256, usb512, usb1tb or all")
    p.add_argument("--only", help="comma-separated item ids")
    p.add_argument("--include-kiwix", action="store_true", help="also check Kiwix ZIM items (skipped by default)")
    p.add_argument("--sample", type=int, default=3, help="files probed per source when it has many (default 3)")
    p.add_argument("--every-file", action="store_true", help="probe every file (slow for USGS quads)")
    p.add_argument("--report", help="report file (default <root>/work/check-PROFILE.md)")
    jobs_opt(p, "items checked")
    p = sub.add_parser("index", help="make the PDFs searchable (a PDF text ZIM per category) and the street map (place names); after download")
    p.add_argument("--profile", required=True, help="usb64, usb128, usb256, usb512, usb1tb or all")
    p.add_argument("--no-ocr", action="store_true", help="do not OCR scanned pages (faster; they stay unsearchable)")
    p.add_argument("--force", action="store_true", help="rebuild every ZIM, the map search and the Wikisource list even if nothing changed")
    p.add_argument("--no-maps", action="store_true", help="skip the street map place-name search")
    jobs_opt(p, "PDFs read, OCR pages and map files")
    p = sub.add_parser("link", help="rebuild a profile's links and CHECKSUMS.sha256 from the store (offline)")
    profile_opts(p, only=False)
    p = sub.add_parser("checksums", help="rebuild CHECKSUMS.sha256 in a profile's staging folder")
    profile_opts(p, only=False)
    p = sub.add_parser("verify", help="check a folder against its CHECKSUMS.sha256")
    p.add_argument("folder", nargs="?", help="folder to check (default: the profile's staging info_partition)")
    p.add_argument("--profile", help="usb64, usb128, usb256, usb512 or usb1tb (when no folder is given)")
    p.add_argument("--jobs", type=positive_int, default=DEFAULT_JOBS,
                   help=f"files hashed at once (default {DEFAULT_JOBS}: every processor core; 1 = one by one, "
                        "which can be faster on a slow USB stick)")
    p = sub.add_parser("usb", help="print rsync/verify/unmount commands for a mounted USB")
    profile_opts(p, only=False)
    p.add_argument("--mount", required=True, help="where info_partition is mounted")
    p = sub.add_parser("cleanup", help="list store files no profile uses; --delete removes them after you confirm")
    p.add_argument("--delete", action="store_true", help="delete the listed files (asks you to type DELETE)")
    p = sub.add_parser("migrate", help="move an old single staging folder's files into the store")
    p.add_argument("--from", dest="old", required=True, help="old staging folder (holds info_partition/)")
    p.add_argument("--yes", action="store_true", help="really move the files (default: dry run)")

    args = ap.parse_args(argv)
    LISTINGS.clear()                     # a new run reads the listings afresh
    if args.command != "verify" or not args.folder:
        args.root, source = pick_root(args.root)
        if not args.root:
            die(f"give --root DIR (or set INFO_PREPPER_ROOT, or save it in {config_file()} by running make-stick.py once)")
        print(f"Build folder in use (INFO_PREPPER_ROOT): {args.root}   (from {source})", file=sys.stderr)
    if args.command == "verify" and not args.folder and not args.profile:
        die("give a folder to verify, or --profile")
    if args.command in ("plan", "download", "check") and not shutil.which("curl"):
        die("curl is not installed (sudo apt install curl)")
    progress_log.log("stage.py", f"stage.py {' '.join(argv if argv is not None else sys.argv[1:])}")
    if args.command == "plan":
        return cmd_download(args, dry_run=True)
    if args.command == "download":
        return cmd_download(args, dry_run=args.dry_run)
    return {"check": cmd_check, "index": cmd_index, "manual": cmd_manual, "guide": cmd_guide, "link": cmd_link, "checksums": cmd_checksums, "verify": cmd_verify,
            "usb": cmd_usb, "cleanup": cmd_cleanup, "migrate": cmd_migrate}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
