"""Scripted fetchers for manifest items with `latest_rule: {type: fetch, files: [...]}`.

Used by stage.py. Each entry in `files` turns into one or more Jobs; a Job makes one file (or, for an
archive, one folder) in the item's store folder downloads/<item-id>/. stage.py runs the Jobs with
resume, checks, and records a sha256 after the first download when no checksum is published.

Entry kinds (one key names the kind; see content/README.md, "Scripted fetchers"):

    get: URL                     a direct file link. save_as: NAME (default: the URL's file name)
    page: URL                    a web page. With pdf: REGEX, the first link on the page matching it is
                                 downloaded; if none matches (or no pdf: is given), the page itself is
                                 printed to PDF. save_as: NAME.pdf
    print: URL                   a web page printed to PDF (headless Chrome/Chromium, else WeasyPrint).
                                 save_as: NAME.pdf
    crawl: URL                   every link on the page whose URL matches pattern: REGEX (and no
                                 exclude: [REGEX, ...]). folders: true keeps the link's parent folder name
                                 as a sub-folder (Hesperian books: one folder per book); into: FOLDER
                                 puts the files in that sub-folder (NPS maps: one folder per park).
    npm: NAME@VERSION            an npm package, checked against the registry's sha512; keep: [paths in
                                 the package] are unpacked into into: FOLDER.
    zip: URL                     a zip archive unpacked into into: FOLDER (strip: 1 drops the top folder).
                                 content_sha256: HASH checks the kept files (see tree_sha256); pin
                                 GitHub zips to a commit, never a branch.
    usgs: REGION.geojson         USGS US Topo GeoPDF quads touching the region, newest edition of each
                                 (The National Map's public TNM Access API).
    pmtiles: SOURCE              `pmtiles extract` of a region (region: FILE.geojson, maxzoom: N) from
                                 SOURCE: `protomaps` (newest daily build) or a .pmtiles URL. save_as: NAME
    organicmaps: [REGEX, ...]    the Organic Maps Android APK (F-Droid) plus the .mwm map files whose
                                 names match, for the map version that APK expects.
    openfda: drug/label          the FDA's drug labels (openFDA bulk download, every part listed in
                                 download.json), built into one medicine reference ZIM by
                                 content/drug_reference.py. save_as: NAME with {date} (the export date);
                                 extras: {conditions|home|herbs: {url, sha256}} pinned JSON files for the
                                 situation pages. The parts wait in <root>/work/openfda/<date>/.
    kolibri: CHANNEL_ID          a ZIM of only some topics of a Kolibri channel (Khan Academy, DEV A1
                                 2026-12-10): keep: [title paths like "Math/Algebra 1"]; save_as: NAME with
                                 {date} (the channel's publish date); name/title/description: ZIM metadata;
                                 use_webm: true re-encodes the videos (default: Khan's own mp4 files).
                                 content/kolibri_zim.py prunes the channel database, then kolibri2zim runs in
                                 its pinned podman image (KOLIBRI_IMAGE). Work files in <root>/work/kolibri/.
    openaddresses: [SOURCE, ...] house numbers for the street map (DEV A1 2026-12-13): the newest finished run
                                 of each OpenAddresses source ("us/nj/statewide"; "us/pa/" = every source
                                 under it), built by content/address_index.py into one folder (save_as:
                                 NAME, default house-numbers). Source files wait in <root>/work/openaddresses/.

Every fetcher only reads public pages and files; none logs in, fills forms or solves a CAPTCHA. Requests
first use the honest User-Agent. A site that refuses it (403, 429, 500, 503) gets one site-friendly retry,
as a browser would ask (DEV, 2026-12-07; see `polite_text`/`polite_download`): only where robots.txt
allows it, after a pause, within the per-site limit, with a browser User-Agent, Accept and Referer
headers and a cookie jar; a page that answers with a JavaScript check is read once with headless Chrome.
If that is refused too, the item fails and `stage.py guide` walks a person through it.
"""
import contextlib
import csv
import html as htmllib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import zipfile
from base64 import b64decode
from datetime import date
from hashlib import sha256, sha512
from pathlib import Path
from urllib import robotparser
from urllib.parse import unquote, urljoin, urlparse

REGIONS = Path(__file__).with_name("regions")
# Every request names itself honestly (not as a browser). Some sites (everyspec.com) refuse curl's default
# User-Agent (any agent containing "curl") but accept this one.
USER_AGENT = "offline-library-builder/1.0 (personal use)"
TNM_API = "https://tnmaccess.nationalmap.gov/api/v1/products"
# Seconds to wait before each retry of a failed API page (so 4 tries in all). DEV, 2026-12-08: at home the API
# answered with a page that was not JSON; retries now back off and the reply's status and start are shown.
TNM_RETRY_WAITS = (10, 30, 60)
# USGS's own list of every current US Topo quad (bounds and file per quad, rebuilt daily; ~10 MB zip):
# the fallback when the API fails. Same files as the API (checked 2026-12-08: 34/34 and 177/177 quads).
TNM_INDEX = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Maps/Metadata/ustopo_current.zip"
TNM_INDEX_MAX_AGE = 24 * 3600        # seconds a downloaded quad list is reused
PROTOMAPS_BUILDS = "https://build-metadata.protomaps.dev/builds.json"
PROTOMAPS_BASE = "https://build.protomaps.com/"
NPM_REGISTRY = "https://registry.npmjs.org/"
FDROID_API = "https://f-droid.org/api/v1/packages/app.organicmaps"
FDROID_REPO = "https://f-droid.org/repo/"
OM_SERVERS = "https://meta.omaps.app/servers"
OPENFDA_INDEX = "https://api.fda.gov/download.json"
# OpenAddresses (house numbers, DEV A1 2026-12-13): the list of finished runs per source, and where a run's
# output file is. No login is needed for either (checked 2026-12-10).
OPENADDRESSES_API = "https://batch.openaddresses.io/api/data"
OPENADDRESSES_FILES = "https://v2.openaddresses.io/batch-prod/job/{job}/source.geojson.gz"
# kolibri2zim 1.2.1 (openZIM, GPLv3), pinned by digest: its image has Python 3.12, ffmpeg and the JS players.
KOLIBRI_IMAGE = ("ghcr.io/openzim/kolibri:1.2.1@sha256:"
                 "5b5f751083bbf9069cedf9f479d2423425939af5a314019b8d593b5e47ef5650")
# Browser-like retry for sites that refuse the honest User-Agent (DEV, 2026-12-07: ncvec.org refused it at home).
# The browser string still ends with our own name, so a site owner can see who is asking.
BROWSER_USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/131.0.0.0 Safari/537.36 offline-library-builder/1.0")
REFUSED_STATUS = (403, 429, 500, 503)  # answers worth one polite retry (500: DEV A1 2026-12-20, nps.gov)
POLITE_WAIT = 5                        # seconds to wait before that retry
PRINTERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")
# Headless Chrome on a Linux desktop asks the desktop's keyring for a password store, which can pop up an
# "Unlock keyring" password window and stop an overnight run until someone types it (DEV 2026-12-11). Our
# throw-away profiles keep no passwords, so Chrome is told to use its plain store and never ask.
CHROME_QUIET = ["--password-store=basic", "--use-mock-keychain", "--no-first-run", "--no-default-browser-check"]
PMTILES_HELP = ("the `pmtiles` program is not installed. Download the Linux x86_64 file from "
                "https://github.com/protomaps/go-pmtiles/releases, unpack it, and put `pmtiles` in "
                "~/.local/bin (or anywhere on PATH); then run download again")


# What a long build is doing now, for stage.py's progress report (every 30 s on screen and in the progress log).
# stage.py sets it to its set_phase for the thread that runs the job; the default does nothing.
PHASE_HOOK = None


def phase(text):
    """Tell stage.py's progress report what this download is doing now (a builder's own messages are held back
    until its file is done, so without this a long build looks stuck; DEV 2026-12-16, Browse Wikisource)."""
    if PHASE_HOOK:
        PHASE_HOOK(text)


class Job:
    """One file (or, if folder=True, one folder) to make in downloads/<item-id>/<name>."""

    def __init__(self, name, make, url=None, size=None, expected=None, folder=False, note=""):
        self.name = name.strip("/")
        self.make = make            # make(part_path, quiet) creates the file/folder at part_path
        self.url = url              # recorded in store.json
        self.size = size            # bytes, or None if unknown
        self.expected = expected    # published sha256, if any
        self.folder = folder
        self.note = note
        self.printed = False        # True if make() prints a web page to PDF (no file to download)
        self.listed = False         # True if the file is a link found on a listing page (`crawl`)
        self.entry = None           # the manifest entry it came from (for a hand step if it fails)
        self.watch = None           # a folder make() fills before the file appears (progress shows its size)
        self.stale = None           # folder jobs: stale(stored folder) -> why it must be built again, or ""
        self.refresh = False        # download --refresh: make it again although the store has it
        self.title = ""             # a person-readable name for the file: the manifest entry's `title`, or the
        self.title_from = ""        # link's text on a `crawl` page ("manifest" / "link"; DEV A1 2026-12-19)
        self.group = ""             # `crawl` with folders: the heading above the link (the book's name)

    @property
    def pdf(self):
        return not self.folder and self.name.lower().endswith(".pdf")


class Net:
    """The curl helpers from stage.py, handed in so this module has no import cycle."""

    def __init__(self, text, size, download, work):
        self.text, self.size, self.download = text, size, download
        self.work = Path(work)      # <root>/work, for caches
        self.tnm_error = None       # set once The National Map API has failed in this run (asked once per run)


def safe_name(name):
    name = unquote(name).replace("/", "_").strip()
    name = re.sub(r'[\x00-\x1f"*:<>?\\|]', "_", name)
    if not name or name in (".", ".."):
        raise RuntimeError(f"bad file name {name!r}")
    return name


def url_name(url):
    return safe_name(Path(urlparse(url).path).name)


def link_labels(page, base):
    """{absolute href: (link text, heading above it)} for every link on a page, in page order. A link that is on
    the page twice (a picture link, then a text link) keeps the first text that has letters. The heading is the
    nearest <h1>-<h4> before the link (Hesperian's PDF page heads each book's list with the book's name)."""
    out = {}
    heading = ""
    anchor = r'<a\b[^>]*?href\s*=\s*["\']([^"\'#]+)["\'][^>]*>(.*?)</a>'

    def add(href, text, above):
        url = urljoin(base, href.replace("&amp;", "&").strip()).replace(" ", "%20")
        text = clean_text(text)
        if url not in out or (not re.search(r"[A-Za-z]", out[url][0]) and re.search(r"[A-Za-z]", text)):
            out[url] = (text, above)
    for m in re.finditer(r'<h[1-4][^>]*>(.*?)</h[1-4]>|' + anchor, page, re.I | re.S):
        if m.group(1) is None:
            add(m.group(2), m.group(3), heading)
            continue
        inside = list(re.finditer(anchor, m.group(1), re.I | re.S))
        for a in inside:                          # a linked heading (gov.uk names each attachment so)
            add(a.group(1), a.group(2), heading)
        if not inside:
            heading = clean_text(m.group(1))
    return out


def clean_text(fragment):
    """Plain text of an HTML fragment: tags dropped, entities read, spaces squeezed."""
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def links(html, base):
    """Absolute href targets on a page, in page order, without duplicates."""
    out, seen = [], set()
    for m in re.finditer(r'href\s*=\s*["\']([^"\'#]+)["\']', html, re.I):
        # Spaces are sent as %20: curl refuses a URL with a literal space (ncvec.org links have them).
        url = urljoin(base, m.group(1).replace("&amp;", "&").strip()).replace(" ", "%20")
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


class Missing(RuntimeError):
    """A file that a site's own page links to, but that is not on the server (HTTP 404/410). Nothing a
    person can fetch either, so `download` skips it with a note instead of failing or making a guide step."""


def http_status(url):
    """The final HTTP status of url after redirects (a 1-byte GET), or None if there was no answer."""
    r = subprocess.run(["curl", "-sL", "-A", USER_AGENT, "--connect-timeout", "30", "--max-time", "60",
                        "-r", "0-0", "-o", os.devnull, "-w", "%{http_code}", url],
                       capture_output=True, text=True, check=False)
    code = r.stdout.strip()[-3:]
    return int(code) if code.isdigit() and code != "000" else None


def dl(net, url, listed=False):
    """A Job.make that downloads url with resume (the partial file is kept if it fails). For a `listed`
    file (a link found on a listing page) a 404/410 raises Missing: the site links a file it does not have."""
    def make(part, quiet):
        rc = net.download(url, part, quiet)
        if rc != 0:
            if listed and http_status(url) in (404, 410):
                part.unlink(missing_ok=True)
                raise Missing(f"the site's page links this file, but the server does not have it (404): {url}")
            raise RuntimeError(f"download failed (curl exit {rc}); partial file kept for resume: {url}")
    return make


def url_job(net, url, name, expected=None, note=""):
    return Job(name, dl(net, url), url=url,
               size=net.size(url), expected=expected, note=note)


# ------------------------------------------------------------------------------------------------
# How much runs at once (stage.py --jobs runs several items in worker threads)


class Limits:
    """Caps shared by every worker thread: at most `per_host` requests to one site at a time (to be polite
    to small servers), and at most `printers` Chrome copies at a time (each one takes a lot of memory).
    A thread that already holds a slot of a site gets in again without a second slot (a download that
    retries itself the way a browser does must not wait for itself). `host(url, whole=True)` takes every
    slot of the site: a split download (several connections of its own) runs alone there (DEV 2026-12-13)."""

    def __init__(self, per_host=2, printers=2):
        self.per_host, self.printers = per_host, printers
        self.lock = threading.Condition()
        self.used = {}                       # site -> slots taken
        self.mine = threading.local()        # site -> slots this thread holds
        self.printer_slots = threading.BoundedSemaphore(printers)

    @contextlib.contextmanager
    def host(self, url, whole=False):
        """A context manager holding one of the url's site slots (all of them with whole=True)."""
        name = (urlparse(url).hostname or "").lower()
        held = getattr(self.mine, "sites", None)
        if held is None:
            held = self.mine.sites = {}
        want = self.per_host if whole else 1
        have = held.get(name, 0)
        extra = max(want - have, 0) if have else want
        if have and not extra:
            yield                            # this thread is already in
            return
        with self.lock:
            if have:                         # holds some, wants all: give its own back while it waits
                self.used[name] -= have
                extra = want
            self.lock.wait_for(lambda: self.used.get(name, 0) + extra <= self.per_host)
            self.used[name] = self.used.get(name, 0) + extra
        held[name] = extra
        try:
            yield
        finally:
            with self.lock:
                self.used[name] -= extra
                if have:                     # back to what it held before (wait for it if need be)
                    self.lock.wait_for(lambda: self.used.get(name, 0) + have <= self.per_host)
                    self.used[name] += have
                self.lock.notify_all()
            if have:
                held[name] = have
            else:
                del held[name]

    def printer(self):
        return self.printer_slots


LIMITS = Limits()


# ------------------------------------------------------------------------------------------------
# Printing a web page to PDF


def find_printer():
    for prog in PRINTERS:
        if shutil.which(prog):
            return prog
    return "weasyprint" if shutil.which("weasyprint") else None


def print_page(url, part):
    prog = find_printer()
    if prog is None:
        raise RuntimeError("printing a web page needs Google Chrome or Chromium (sudo apt install chromium) "
                           "or WeasyPrint (sudo apt install weasyprint)")
    part.parent.mkdir(parents=True, exist_ok=True)
    part.unlink(missing_ok=True)
    # Each Chrome copy gets its own throw-away profile folder, so two copies printing at once do not
    # fight over one profile (and the person's own Chrome profile is never touched).
    with LIMITS.printer(), LIMITS.host(url), tempfile.TemporaryDirectory(prefix="print-profile-") as profile:
        if prog == "weasyprint":
            cmd = ["weasyprint", url, str(part)]
        else:
            cmd = [prog, "--headless", *CHROME_QUIET, "--disable-gpu", "--no-pdf-header-footer", "--hide-scrollbars",
                   f"--user-data-dir={profile}", "--virtual-time-budget=10000", f"--print-to-pdf={part}", url]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if not part.is_file() or part.stat().st_size == 0:
        raise RuntimeError(f"could not print {url} to PDF with {prog} (exit {r.returncode})")
    refused = refusal_in_pdf(part)
    if refused:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"the site refused the page ({refused!r} on the printed page): {url}")


# ------------------------------------------------------------------------------------------------
# Site-friendly retry when a site refuses the honest User-Agent (DEV, 2026-12-07)

_robots = {}
_robots_lock = threading.Lock()
COOKIES = Path(tempfile.gettempdir()) / f"emergency-info-cookies-{os.getpid()}.txt"
# Marks of a JavaScript check page (Cloudflare and similar), which only a real browser can pass.
# Not "challenge-platform": Cloudflare adds that script to ordinary pages too (ncvec.org, 2026-12-07).
JS_CHECKS = ("<title>Just a moment...</title>", "cf_chl_opt", "Checking your browser",
             "Enable JavaScript and cookies to continue")
CAPTCHAS = ("g-recaptcha", "h-captcha", "cf-turnstile", "Verify you are human")


def robots_allows(url):
    """Does the site's robots.txt allow fetching url (for us or for any agent)? A missing or unreadable
    robots.txt allows everything, as browsers and search engines treat it."""
    u = urlparse(url)
    site = f"{u.scheme}://{u.netloc}"
    with _robots_lock:
        rp = _robots.get(site)
    if rp is None:
        r = subprocess.run(["curl", "-sL", "-A", USER_AGENT, "--connect-timeout", "30", "--max-time", "60",
                            "-w", "\n%{http_code}", f"{site}/robots.txt"],
                           capture_output=True, text=True, check=False)
        body, _, code = r.stdout.rpartition("\n")
        rp = robotparser.RobotFileParser()
        rp.parse(body.splitlines() if code == "200" else [])
        with _robots_lock:
            _robots[site] = rp
    return rp.can_fetch("offline-library-builder", url)


def browser_args(url, referer=None):
    """curl options that ask the way a browser does: browser User-Agent, Accept headers, a Referer
    (the page the link was on, else the site's home page) and a cookie jar shared by this run."""
    u = urlparse(url)
    return ["-A", BROWSER_USER_AGENT,
            "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf,*/*;q=0.8",
            "-H", "Accept-Language: en-US,en;q=0.9",
            "-e", referer or f"{u.scheme}://{u.netloc}/",
            "-b", str(COOKIES), "-c", str(COOKIES), "--compressed"]


def find_chrome():
    return next((p for p in PRINTERS if shutil.which(p)), None)


def chrome_dom(url):
    """The page as headless Chrome sees it after its scripts ran (for a JavaScript check page), or None."""
    prog = find_chrome()
    if prog is None:
        return None
    with LIMITS.printer(), LIMITS.host(url), tempfile.TemporaryDirectory(prefix="dom-profile-") as profile:
        r = subprocess.run([prog, "--headless", *CHROME_QUIET, "--disable-gpu", f"--user-data-dir={profile}",
                            f"--user-agent={BROWSER_USER_AGENT}", "--virtual-time-budget=15000",
                            "--dump-dom", url], capture_output=True, text=True, timeout=180, check=False)
    return r.stdout if r.returncode == 0 and r.stdout.strip() else None


def polite_text(url, status):
    """One site-friendly retry of a page the site refused with HTTP `status`. Returns its HTML, or raises
    RuntimeError saying why not."""
    if status not in REFUSED_STATUS:
        raise RuntimeError("not a refusal")
    if not robots_allows(url):
        raise RuntimeError("robots.txt asks programs not to fetch it")
    time.sleep(POLITE_WAIT)
    with LIMITS.host(url):
        r = subprocess.run(["curl", "-sSL", *browser_args(url), "--connect-timeout", "30", "--max-time", "120",
                            "-w", "\n%{http_code}", url], capture_output=True, text=True, check=False)
    body, _, code = r.stdout.rpartition("\n")
    if code == "200" and not any(m in body[:20000] for m in JS_CHECKS + CAPTCHAS):
        return body
    if any(m in body for m in CAPTCHAS):
        raise RuntimeError("the site asks for a CAPTCHA (only a person may answer it)")
    if any(m in body for m in JS_CHECKS):
        dom = chrome_dom(url)
        if dom and not any(m in dom[:20000] for m in JS_CHECKS + CAPTCHAS):
            return dom
        raise RuntimeError("the site's browser check did not pass in headless Chrome" if find_chrome()
                           else "the site wants a browser check; install Chrome or Chromium to pass it")
    raise RuntimeError(f"refused again with a browser User-Agent (HTTP {code or 'none'})")


def polite_download(url, part, quiet, referer=None):
    """One site-friendly retry of a download the site refused (resumes the partial file). Returns curl's
    exit code, or None when robots.txt says no."""
    if not robots_allows(url):
        return None
    time.sleep(POLITE_WAIT)
    progress = ["-sS"] if quiet else ["--progress-bar"]
    with LIMITS.host(url):
        return subprocess.run(["curl", "-fL", *browser_args(url, referer), "--retry", "3", "--retry-delay", "10",
                               "--connect-timeout", "30", "--speed-limit", "1", "--speed-time", "300", "-C", "-", "-o", str(part), *progress, url],
                              check=False).returncode


# Text a site shows instead of the page when it blocks a request (Akamai, Cloudflare, plain servers).
REFUSALS = ("Access Denied", "403 Forbidden", "Request blocked", "Just a moment...",
            "Attention Required! | Cloudflare", "Verify you are human", "You don't have permission to access")


def refusal_in_pdf(path):
    """The refusal text on the first page of a printed PDF, or None. Needs pdftotext (poppler-utils);
    without it, or if the file is not a readable PDF, nothing is checked."""
    if not shutil.which("pdftotext"):
        return None
    try:
        r = subprocess.run(["pdftotext", "-l", "1", str(path), "-"], capture_output=True, text=True,
                           timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    text = " ".join(r.stdout.split())
    return next((x for x in REFUSALS if x.lower() in text.lower()[:2000]), None)


def print_job(url, name, note="page printed to PDF"):
    job = Job(name, lambda part, quiet: print_page(url, part), url=url, note=note)
    job.printed = True
    return job


# ------------------------------------------------------------------------------------------------
# Archives (npm packages, zip files), unpacked into a folder


def unpack_tar(data, keep, strip, dest):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile():
                continue
            rel = archive_rel(m.name, strip, keep)
            if rel:
                out = dest / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(tar.extractfile(m).read())


def unpack_zip(data, keep, strip, dest):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = archive_rel(info.filename, strip, keep)
            if rel:
                out = dest / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(info))


def archive_rel(name, strip, keep):
    """Path of an archive member after dropping `strip` leading folders, or None to skip it."""
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if ".." in parts or len(parts) <= strip:
        return None
    parts = parts[strip:]
    rel = "/".join(parts)
    if keep and not any(rel == k.strip("/") or rel.startswith(k.rstrip("/") + "/") for k in keep):
        return None
    if any(re.search(r'[\x00-\x1f"*:<>?\\|]', p) for p in parts):
        return None
    return rel


def tree_sha256(folder):
    """One checksum for every file under folder: the sha256 of `sha256sum` lines ("HASH  PATH\n") for
    each file, sorted by path. The same as, inside the folder:
    find . -type f -printf '%P\\n' | LC_ALL=C sort | xargs -d '\\n' sha256sum | sha256sum
    It checks unpacked files, not the zip, so it holds even if GitHub re-packs an archive."""
    folder = Path(folder)
    files = sorted((p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()),
                   key=lambda r: r.encode())
    lines = "".join(f"{sha256((folder / r).read_bytes()).hexdigest()}  {r}\n" for r in files)
    return sha256(lines.encode()).hexdigest()


def archive_job(net, url, name, kind, keep, strip, integrity=None, note="", content_sha256=None):
    def make(part, quiet):
        tmp = net.work / "archives" / url_name(url)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        rc = net.download(url, tmp, quiet)
        if rc != 0:
            raise RuntimeError(f"download failed (curl exit {rc}): {url}")
        data = tmp.read_bytes()
        if integrity:
            algo, _, b64 = integrity.partition("-")
            if algo != "sha512" or sha512(data).digest() != b64decode(b64):
                tmp.unlink()
                raise RuntimeError(f"{url} does not match the registry's published sha512; deleted")
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        try:
            (unpack_tar if kind == "tgz" else unpack_zip)(data, keep, strip, part)
        except (tarfile.TarError, zipfile.BadZipFile, OSError) as e:
            raise RuntimeError(f"could not unpack {url}: {e}") from e
        if not any(part.rglob("*")):
            raise RuntimeError(f"nothing to keep in {url} (check keep:)")
        if content_sha256 and tree_sha256(part) != content_sha256.lower():
            tmp.unlink()
            shutil.rmtree(part, ignore_errors=True)
            raise RuntimeError(f"{url}: the unpacked files do not match the pinned content_sha256 "
                               "(upstream changed?); deleted")
        tmp.unlink()
    return Job(name, make, url=url, folder=True, note=note)


def npm_jobs(net, entry):
    spec = entry["npm"]
    pkg, _, version = spec.rpartition("@")
    if not pkg or not version:
        raise RuntimeError(f"npm: give NAME@VERSION, not {spec!r}")
    registry = entry.get("registry", NPM_REGISTRY)
    meta = json.loads(net.text(urljoin(registry, pkg.replace("/", "%2f") + "/" + version)))
    dist = meta.get("dist") or {}
    if not dist.get("tarball") or not dist.get("integrity"):
        raise RuntimeError(f"npm registry has no tarball or checksum for {spec}")
    into = entry.get("into") or f"{pkg.split('/')[-1]}-{version}"
    return [archive_job(net, dist["tarball"], into, "tgz", entry.get("keep"), 1, dist["integrity"],
                        note=f"npm {spec}, checked against the registry's sha512")]


def zip_jobs(net, entry):
    url = entry["zip"]
    into = entry.get("into") or url_name(url).rsplit(".", 1)[0]
    pinned = entry.get("content_sha256")
    return [archive_job(net, url, into, "zip", entry.get("keep"), int(entry.get("strip", 0)),
                        note="zip, checked against the pinned content_sha256" if pinned else "",
                        content_sha256=pinned)]


# ------------------------------------------------------------------------------------------------
# Regions (GeoJSON in content/regions/)


def load_region(name):
    path = Path(name) if Path(name).is_absolute() else REGIONS / name
    if not path.is_file():
        raise RuntimeError(f"region file {path} not found")
    geo = json.loads(path.read_text())
    if geo.get("type") == "FeatureCollection":
        geoms = [f["geometry"] for f in geo["features"]]
    elif geo.get("type") == "Feature":
        geoms = [geo["geometry"]]
    else:
        geoms = [geo]
    polys = []
    for g in geoms:
        polys += [g["coordinates"]] if g["type"] == "Polygon" else list(g["coordinates"])
    return path, polys


def bbox_of(polys):
    xs = [p[0] for poly in polys for ring in poly for p in ring]
    ys = [p[1] for poly in polys for ring in poly for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def point_in_ring(x, y, ring):
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def point_in_polys(x, y, polys):
    return any(point_in_ring(x, y, poly[0]) and not any(point_in_ring(x, y, h) for h in poly[1:])
               for poly in polys)


def segments_cross(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (orient(a, b, c) * orient(a, b, d) < 0) and (orient(c, d, a) * orient(c, d, b) < 0)


def rect_touches(polys, minx, miny, maxx, maxy):
    """Does the rectangle overlap the (multi)polygon?"""
    corners = [(minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy)]
    if any(point_in_polys(x, y, polys) for x, y in corners):
        return True
    edges = list(zip(corners, corners[1:] + corners[:1]))
    for poly in polys:
        for ring in poly:
            if any(minx <= x <= maxx and miny <= y <= maxy for x, y in ring):
                return True
            for p, q in zip(ring, ring[1:] + ring[:1]):
                if any(segments_cross(p, q, a, b) for a, b in edges):
                    return True
    return False


# ------------------------------------------------------------------------------------------------
# USGS US Topo quads


def api_get(url):
    """GET url with the honest User-Agent: (HTTP status or None, Content-Type, body text, response headers)."""
    with tempfile.NamedTemporaryFile("r", suffix=".headers") as hdr:
        with LIMITS.host(url):
            r = subprocess.run(["curl", "-sSL", "-A", USER_AGENT, "--connect-timeout", "30", "--max-time", "180",
                                "-D", hdr.name, "-w", "\n%{http_code} %{content_type}", url],
                               capture_output=True, text=True, errors="replace", check=False)
        headers = hdr.read()
    body, _, tail = r.stdout.rpartition("\n")
    code, _, ctype = tail.partition(" ")
    status = int(code) if code.isdigit() and code != "000" else None
    if status is None:
        body = (r.stderr or "").strip() or f"curl exit {r.returncode}"
    return status, ctype.strip(), body, headers


def save_reply(folder, url, status, headers, body):
    """Write a failed API reply (headers and the start of the body) to folder/api-reply.txt, for a person
    to look at or paste into a bug report. Returns the path, or None if it could not be written."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "api-reply.txt"
        path.write_text(f"Asked: {url}\nAt: {time.strftime('%Y-%m-%d %H:%M:%S %z')}\nUser-Agent: {USER_AGENT}\n"
                        f"HTTP status: {status}\n\n--- headers ---\n{headers}\n--- body (first 64 KB) ---\n"
                        f"{body[:65536]}\n")
        return path
    except OSError:
        return None


def describe_reply(status, ctype, body):
    """A short, readable account of an API reply that was not the JSON asked for."""
    if status is None:
        return f"no answer ({body[:200]})"
    head = f"HTTP {status}" + (f", {ctype}" if ctype else "")
    text = " ".join(body.split())
    if not text:
        return f"{head}, an empty reply"
    title = re.search(r"<title[^>]*>([^<]{1,120})", body, re.I)
    return head + (f", page title {title.group(1).strip()!r}" if title else "") + f", it starts: {text[:160]!r}"


def tnm_query(url, save_to=None):
    """One page of The National Map API. Retries with growing waits (TNM_RETRY_WAITS); a refusal
    (403/429/500/503) gets the one site-friendly retry. Raises with what the API actually sent, and saves the
    last reply in the folder save_to (if given)."""
    err, status, headers, body = None, None, "", ""
    for n in range(len(TNM_RETRY_WAITS) + 1):
        if n:
            time.sleep(TNM_RETRY_WAITS[n - 1])
        status, ctype, body, headers = api_get(url)
        data = None
        if status == 200:
            try:
                data = json.loads(body)
            except ValueError:
                pass
        if isinstance(data, dict) and "items" in data:
            return data
        if isinstance(data, dict):
            err = f"HTTP {status}: " + str(data.get("error") or data.get("message") or data)[:200]
        else:
            err = describe_reply(status, ctype, body)
    tries = len(TNM_RETRY_WAITS) + 1
    if status in REFUSED_STATUS:
        try:
            data = json.loads(polite_text(url, status))
            if isinstance(data, dict) and "items" in data:
                return data
            err += "; browser-like retry: no quad list in the reply"
        except (RuntimeError, ValueError) as e:
            err += f"; browser-like retry: {e}"
    saved = save_reply(save_to, url, status, headers, body) if save_to else None
    raise RuntimeError(f"The National Map API gave an error after {tries} tries: {err} ({url})"
                       + (f"; the full reply is saved in {saved}" if saved else ""))


def usgs_api_quads(entry, polys, dataset, save_to=None):
    """{quad bounds: (url, size, date)}, the newest edition of each quad touching the region, from the API."""
    minx, miny, maxx, maxy = bbox_of(polys)
    api = entry.get("api", TNM_API)
    newest, offset = {}, 0
    while True:
        # No prodFormats=GeoPDF: since late 2026 the API fails ("Expecting value") when it is combined with
        # bbox, and newer quads are listed as "Geospatial PDF" anyway. The .pdf check below does the filtering.
        q = (f"{api}?datasets={dataset.replace(' ', '%20')}"
             f"&bbox={minx:.4f},{miny:.4f},{maxx:.4f},{maxy:.4f}&max=500&offset={offset}")
        data = tnm_query(q, save_to)
        items = data.get("items") or []
        for it in items:
            bb = it.get("boundingBox") or {}
            url = it.get("downloadURL") or ""
            if not url.lower().endswith(".pdf") or not bb:
                continue
            box = (bb["minX"], bb["minY"], bb["maxX"], bb["maxY"])
            if not rect_touches(polys, *box):
                continue
            key = tuple(round(v, 4) for v in box)
            date = it.get("publicationDate", "")
            if key not in newest or date > newest[key][2]:
                newest[key] = (url, it.get("sizeInBytes"), date)
        offset += len(items)
        if not items or offset >= int(data.get("total") or 0):
            break
    return newest


_index_lock = threading.Lock()


def usgs_index_file(net, url):
    """USGS's current-quad list (a zip), downloaded into work/usgs/ and reused for TNM_INDEX_MAX_AGE."""
    folder = net.work / "usgs"
    local = folder / url_name(url)
    with _index_lock:
        if not local.exists() or time.time() - local.stat().st_mtime > TNM_INDEX_MAX_AGE:
            folder.mkdir(parents=True, exist_ok=True)
            part = local.with_name(local.name + ".part")
            part.unlink(missing_ok=True)
            rc = net.download(url, part, True)
            if rc != 0:
                part.unlink(missing_ok=True)
                raise RuntimeError(f"could not download it (curl exit {rc}): {url}")
            part.replace(local)
    return local


def usgs_index_quads(net, entry, polys):
    """The same answer as usgs_api_quads, from USGS's current-quad list (US Topo only). Its product_url is an
    undated copy (.../Current/PDF/NJ/NJ_Allentown.pdf); the dated file the API lists has the same bytes and
    is used instead (.../PDF/NJ/NJ_Allentown_20230611_TM_geo.pdf), so file names match an API run."""
    local = usgs_index_file(net, entry.get("index", TNM_INDEX))
    newest = {}
    try:
        with zipfile.ZipFile(local) as z:
            name = next((n for n in z.namelist() if n.endswith(".csv")), None)
            if not name:
                raise RuntimeError("no .csv file in it")
            with z.open(name) as raw:
                for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", newline="")):
                    url, dated = row.get("product_url") or "", row.get("original_product") or ""
                    if not url.lower().endswith(".pdf"):
                        continue
                    if "/Current/PDF/" in url and dated.lower().endswith(".pdf"):
                        url = url.replace("/Current/PDF/", "/PDF/").rsplit("/", 1)[0] + "/" + dated
                    box = tuple(float(row[k]) for k in ("westbc", "southbc", "eastbc", "northbc"))
                    if not rect_touches(polys, *box):
                        continue
                    key = tuple(round(v, 4) for v in box)
                    size = int(row["product_filesize"]) if (row.get("product_filesize") or "").isdigit() else None
                    date = row.get("publication_date") or ""
                    if key not in newest or date > newest[key][2]:
                        newest[key] = (url, size, date)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as e:
        local.unlink(missing_ok=True)       # fetched again next time
        raise RuntimeError(f"could not read the quad list: {e}") from e
    return newest


def usgs_jobs(net, entry):
    _, polys = load_region(entry["usgs"])
    dataset = entry.get("dataset", "US Topo")
    try:
        if net.tnm_error and dataset == "US Topo":
            # Asked once per run: a second item would only wait through the same retries again.
            raise RuntimeError(f"The National Map API failed earlier in this run ({net.tnm_error})")
        newest = usgs_api_quads(entry, polys, dataset, net.work / "usgs")
    except RuntimeError as e:
        if dataset != "US Topo":
            raise
        if not net.tnm_error:
            net.tnm_error = str(e).split(" (http", 1)[0]
            print(f"  {e}", flush=True)
        print(f"  {entry['usgs']}: using USGS's list of current US Topo quads instead "
              f"({entry.get('index', TNM_INDEX)}).", flush=True)
        try:
            newest = usgs_index_quads(net, entry, polys)
        except RuntimeError as e2:
            raise RuntimeError(f"{e}; USGS's quad list did not work either: {e2}") from e2
    if not newest:
        raise RuntimeError(f"USGS lists no {dataset} quads for {entry['usgs']}")
    return [Job(url_name(url), dl(net, url), url=url, size=size)
            for url, size, _ in sorted(newest.values())]


# ------------------------------------------------------------------------------------------------
# PMTiles extracts


def pmtiles_source(net, entry):
    src = entry["pmtiles"]
    if src == "protomaps":
        builds = json.loads(net.text(entry.get("builds", PROTOMAPS_BUILDS)))
        keys = sorted(b["key"] for b in builds if re.fullmatch(r"\d{8}\.pmtiles", b.get("key", "")))
        if not keys:
            raise RuntimeError("no daily build listed in the Protomaps build list")
        return urljoin(entry.get("base", PROTOMAPS_BASE), keys[-1])
    return src


def pmtiles_jobs(net, entry):
    src = pmtiles_source(net, entry)
    region, _ = load_region(entry["region"])
    name = entry.get("save_as") or url_name(src)
    maxzoom = entry.get("maxzoom")

    def make(part, quiet):
        prog = shutil.which("pmtiles")
        if prog is None:
            raise RuntimeError(PMTILES_HELP)
        part.parent.mkdir(parents=True, exist_ok=True)
        part.unlink(missing_ok=True)
        cmd = [prog, "extract", src, str(part), f"--region={region}"]
        if maxzoom is not None:
            cmd.append(f"--maxzoom={int(maxzoom)}")
        print(f"    {' '.join(cmd)}", flush=True)
        rc = subprocess.run(cmd, check=False).returncode
        if rc != 0 or not part.is_file():
            raise RuntimeError(f"pmtiles extract failed (exit {rc}); run download again to retry")
    return [Job(name, make, url=src, note=f"extract from {src} (region {region.name}, maxzoom {maxzoom})")]


# ------------------------------------------------------------------------------------------------
# Organic Maps (Android APK + .mwm map files)


class RangeFile(io.RawIOBase):
    """A read-only, seekable file over HTTP Range requests, so zipfile can read one member of a
    remote APK without downloading all of it."""

    def __init__(self, net, url, size):
        super().__init__()
        self.net, self.url, self.size, self.pos = net, url, size, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = [offset, self.pos + offset, self.size + offset][whence]
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size or not len(b):
            return 0
        end = min(self.pos + len(b), self.size) - 1
        with LIMITS.host(self.url):
            r = subprocess.run(["curl", "-fsSL", "-A", USER_AGENT, "--retry", "3", "--connect-timeout", "30",
                                "--max-time", "300", "-r", f"{self.pos}-{end}",
                                self.url], capture_output=True, check=False)
        if r.returncode != 0:
            raise OSError(f"range read of {self.url} failed (curl exit {r.returncode})")
        data = r.stdout[:len(b)]
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def mwm_list(countries):
    """{map id: size} for every leaf of Organic Maps' countries.json tree."""
    out = {}

    def walk(node):
        if node.get("g"):
            for child in node["g"]:
                walk(child)
        elif "id" in node:
            out[node["id"]] = node.get("s")
    walk(countries)
    return out


def organicmaps_jobs(net, entry, store_folder):
    api = json.loads(net.text(entry.get("fdroid", FDROID_API)))
    code = api.get("suggestedVersionCode")
    if not code:
        raise RuntimeError("F-Droid lists no suggested version of Organic Maps")
    apk_name = f"app.organicmaps_{code}.apk"
    apk_url = urljoin(entry.get("repo", FDROID_REPO), apk_name)
    jobs = [url_job(net, apk_url, apk_name, note="Organic Maps Android app (F-Droid build)")]
    local = Path(store_folder) / apk_name
    try:
        if local.is_file():
            countries = json.loads(zipfile.ZipFile(local).read("assets/countries.json"))
        else:
            size = net.size(apk_url)
            if not size:
                raise OSError("unknown APK size")
            with zipfile.ZipFile(io.BufferedReader(RangeFile(net, apk_url, size), 1 << 20)) as z:
                countries = json.loads(z.read("assets/countries.json"))
    except (OSError, KeyError, zipfile.BadZipFile, ValueError) as e:
        raise RuntimeError(f"could not read the map list from the Organic Maps APK: {e}") from e
    version = countries.get("v")
    servers = entry.get("servers")
    if not servers:
        servers = json.loads(net.text(OM_SERVERS))
    base = urljoin(servers[0], f"maps/{version}/")
    patterns = [re.compile(p) for p in entry["organicmaps"]]
    maps = {k: v for k, v in mwm_list(countries).items() if any(p.fullmatch(k) for p in patterns)}
    if not maps:
        raise RuntimeError(f"no Organic Maps map matches {entry['organicmaps']}")
    for map_id, size in sorted(maps.items()):
        url = base + map_id.replace(" ", "%20") + ".mwm"
        jobs.append(Job(f"maps-{version}/{safe_name(map_id)}.mwm",
                        dl(net, url), url=url, size=size))
    return jobs


# ------------------------------------------------------------------------------------------------


def page_jobs(net, entry):
    url = entry["page"]
    name = entry.get("save_as")
    pattern = entry.get("pdf")
    if pattern:
        rx = re.compile(pattern)
        hit = next((u for u in links(net.text(url), url) if rx.search(u)), None)
        if hit:
            return [url_job(net, hit, name or url_name(hit), note=f"linked from {url}")]
    if not name:
        raise RuntimeError(f"page {url}: give save_as for the printed PDF")
    return [print_job(url, name)]


def crawl_jobs(net, entry):
    url = entry["crawl"]
    rx = re.compile(entry["pattern"])
    excludes = [re.compile(x) for x in entry.get("exclude") or []]
    jobs, names = [], set()
    page = net.text(url)
    labels = link_labels(page, url)
    for link in links(page, url):
        if not rx.search(link) or any(x.search(link) for x in excludes):
            continue
        name = url_name(link)
        if entry.get("folders"):
            name = f"{safe_name(Path(urlparse(link).path).parent.name)}/{name}"
        if entry.get("into"):
            name = f"{entry['into'].strip('/')}/{name}"
        if name in names:
            continue
        names.add(name)
        job = Job(name, dl(net, link, listed=True), url=link)
        job.listed = True
        text, heading = labels.get(link, ("", ""))
        if text:
            job.title, job.title_from = text, "link"
        if entry.get("folders"):
            job.group = heading
        jobs.append(job)
    if not jobs:
        raise RuntimeError(f"no link on {url} matches {entry['pattern']} (has the page changed?)")
    return jobs


def openfda_jobs(net, entry):
    """One Job: the medicine reference ZIM built from every part of an openFDA endpoint (drug/label)."""
    endpoint = entry["openfda"].strip("/")
    index = json.loads(net.text(entry.get("index", OPENFDA_INDEX)))
    node = index.get("results") or {}
    for part in endpoint.split("/"):
        node = node.get(part) or {}
    parts = node.get("partitions") or []
    date = str(node.get("export_date") or "")
    if not parts or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise RuntimeError(f"openFDA download list has no parts or no export date for {endpoint}")
    name = safe_name(str(entry.get("save_as") or "fda-drug-labels_{date}.zim").replace("{date}", date))
    extras = entry.get("extras") or {}
    for key, spec in extras.items():
        if not (isinstance(spec, dict) and spec.get("url") and re.fullmatch(r"[0-9a-f]{64}", str(spec.get("sha256")))):
            raise RuntimeError(f"openfda extras.{key} needs url and a pinned sha256")
    total_mb = sum(float(p.get("size_mb") or 0) for p in parts)

    def make(part, quiet):
        import drug_reference                     # only needed when the ZIM is built
        zimwriterfs = shutil.which("zimwriterfs")
        if not zimwriterfs:
            raise RuntimeError("zimwriterfs is not installed (sudo apt install zim-tools); run download again")
        top = net.work / "openfda"
        folder = top / date
        folder.mkdir(parents=True, exist_ok=True)
        zips = []
        for n, p in enumerate(parts, 1):
            url = p["file"]
            dest = folder / url_name(url)
            if not dest.is_file():
                print(f"    part {n} of {len(parts)}: {url} ({p.get('size_mb', '?')} MB)", flush=True)
                tmp = dest.with_name(dest.name + ".part")
                rc = net.download(url, tmp, quiet)
                if rc != 0 or not zipfile.is_zipfile(tmp):
                    raise RuntimeError(f"download failed (curl exit {rc}); run download again to resume: {url}")
                os.replace(tmp, dest)
            zips.append(dest)
        got = {}
        for key, spec in extras.items():
            dest = folder / f"extra-{safe_name(key)}.json"
            if not dest.is_file() or sha256(dest.read_bytes()).hexdigest() != spec["sha256"]:
                dest.unlink(missing_ok=True)
                rc = net.download(spec["url"], dest, quiet)
                if rc != 0 or sha256(dest.read_bytes()).hexdigest() != spec["sha256"]:
                    dest.unlink(missing_ok=True)
                    raise RuntimeError(f"{spec['url']} failed or does not match its pinned sha256 (upstream changed?)")
            got[key] = dest
        part.parent.mkdir(parents=True, exist_ok=True)
        part.unlink(missing_ok=True)
        info = drug_reference.build(zips, got, part, date, zimwriterfs, work=net.work, log=print)
        print(f"    {info['medicines']} medicines ({info['otc']} over the counter), {info['pages']} pages", flush=True)
        for old in top.iterdir():                 # older exports are not needed any more
            if old.is_dir() and old.name != date:
                shutil.rmtree(old, ignore_errors=True)
    return [Job(name, make, url=entry.get("index", OPENFDA_INDEX),
                note=f"openFDA {endpoint}, export {date}: {len(parts)} parts, {total_mb:.0f} MB to download "
                     "(kept in work/openfda/), built into one ZIM")]


def kolibri_podman():
    """The podman that runs kolibri2zim. In make-stick.py --container's builder container (no podman of its
    own) it is podman-remote, talking to your own podman through the socket step 3 gives it (CONTAINER_HOST)."""
    if os.environ.get("INFO_PREPPER_CONTAINER"):
        remote = shutil.which("podman-remote")
        if remote and os.environ.get("CONTAINER_HOST"):
            return remote
        raise RuntimeError("this runs in the builder container, which cannot reach podman on your computer "
                           "(make-stick.py --container connects it during step 3; a builder image from before "
                           "2026-12-15 lacks podman-remote and is rebuilt by the next make-stick run). Run "
                           "make-stick.py again")
    podman = shutil.which("podman")
    if not podman:
        raise RuntimeError("podman is not installed (sudo apt install podman, or bash setup-dev.sh "
                           "--with container); it runs kolibri2zim. Then run download again")
    return podman


def kolibri_jobs(net, entry):
    """One Job: a ZIM of the picked topics of a Kolibri channel (content/kolibri_zim.py)."""
    import kolibri_zim
    channel = str(entry["kolibri"]).strip()
    if not re.fullmatch(r"[0-9a-f]{32}", channel):
        raise RuntimeError(f"kolibri: {channel!r} is not a 32-character channel id")
    keep = entry.get("keep") or []
    if not keep or not all(isinstance(k, str) and k.strip() for k in keep):
        raise RuntimeError("kolibri entry needs keep: a list of topic paths")
    studio = entry.get("studio", kolibri_zim.STUDIO)
    info = json.loads(net.text(kolibri_zim.lookup_url(channel, studio)))
    info = info[0] if isinstance(info, list) and info else info
    date = str((info or {}).get("last_published") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise RuntimeError(f"Kolibri Studio gave no publish date for channel {channel}")
    name = safe_name(str(entry.get("save_as") or f"kolibri_{channel}_{{date}}.zim").replace("{date}", date))
    version = info.get("version")

    def make(part, quiet):
        podman = kolibri_podman()
        top = net.work / "kolibri"
        top.mkdir(parents=True, exist_ok=True)
        db = top / f"{channel}-v{version}.sqlite3"
        if not db.is_file():
            tmp = db.with_name(db.name + ".part")
            rc = net.download(kolibri_zim.db_url(channel, studio), tmp, quiet)
            if rc != 0:
                raise RuntimeError(f"channel database download failed (curl exit {rc}); run download again")
            os.replace(tmp, db)
        pruned = top / f"{channel}-pruned.sqlite3"
        try:
            stats = kolibri_zim.prune(db, pruned, keep, entry.get("title"))
        except kolibri_zim.PathError as e:
            raise RuntimeError(f"{e}. Fix keep: in content/manifest.yaml") from None
        print(f"    {kolibri_zim.describe(stats)}", flush=True)
        out = top / "out"
        build = top / "build"
        for d in (out, build):
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir()
        args = kolibri_zim.build_args(entry, channel, name, "/output", "/work")
        cmd = [podman, "run", "--rm",
               "-v", f"{pruned}:/in/pruned.sqlite3:ro", "-v", f"{kolibri_zim.WRAPPER}:/in/wrap.py:ro",
               "-v", f"{out}:/output", "-v", f"{build}:/work",
               entry.get("image") or KOLIBRI_IMAGE, "python", "/in/wrap.py", "/in/pruned.sqlite3"] + args
        rc = subprocess.run(cmd, check=False).returncode
        made = out / name
        if rc != 0 or not made.is_file():
            raise RuntimeError(f"kolibri2zim failed (exit {rc}); its messages are above. Run download again")
        part.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(made), str(part))
        shutil.rmtree(build, ignore_errors=True)
    job = Job(name, make, url=kolibri_zim.lookup_url(channel, studio),
              note=f"Kolibri channel {channel} v{version} ({date}): {len(keep)} picked topics, built into one "
                   "ZIM by kolibri2zim (podman)")
    job.watch = net.work / "kolibri"     # kolibri2zim fetches into build/, writes out/; the .part comes last
    return [job]


def openaddresses_sources(net, entry):
    """[(source id, run id, gzip size or None)] of the newest finished run of every OpenAddresses source an
    entry names. A name ending in "/" (us/pa/) means every source under it (PA has no statewide file: one per
    county). Sources with no finished run are left out with a note."""
    api = entry.get("api", OPENADDRESSES_API)
    found = {}
    for name in entry["openaddresses"]:
        name = str(name)
        prefix = name.rstrip("/")
        listing = json.loads(net.text(f"{api}?source={prefix}&layer=addresses"))
        hits = 0
        for row in listing:
            src = str(row.get("source") or "")
            if not (src == prefix if not name.endswith("/") else src.startswith(prefix + "/")):
                continue
            if str(row.get("layer") or "addresses") != "addresses":
                continue
            hits += 1
            if not row.get("job"):
                print(f"    NOTE: OpenAddresses {src} has no finished run; left out", flush=True)
                continue
            found[src] = (int(row["job"]), row.get("size"))
        if not hits:
            raise RuntimeError(f"OpenAddresses lists no source {name!r} (renamed or removed?)")
    return [(src, job, size) for src, (job, size) in sorted(found.items())]


def openaddresses_jobs(net, entry):
    """One folder Job: the house-number map and address lookup (content/address_index.py) built from the
    OpenAddresses files of every listed source. The source files are kept in work/openaddresses/ (one per
    source and run), so a stopped build only downloads what is missing."""
    import address_index                          # standard library only; imported here like the other builders
    sources = openaddresses_sources(net, entry)
    if not sources:
        raise RuntimeError("no OpenAddresses source with a finished run")
    url_of = entry.get("files", OPENADDRESSES_FILES)
    name = entry.get("save_as") or "house-numbers"
    total = sum(s or 0 for _, _, s in sources)
    states = sorted({address_index.state_of_source(src) for src, _, _ in sources} - {""})

    def make(part, quiet):
        top = net.work / "openaddresses"
        top.mkdir(parents=True, exist_ok=True)
        files = []
        for n, (src, job, size) in enumerate(sources, 1):
            stem = safe_name(src.replace("/", "-"))
            dest = top / f"{stem}-{job}.geojson.gz"
            if not dest.is_file():
                url = url_of.format(job=job)
                print(f"    {n} of {len(sources)}: {src} ({(size or 0) / 1e6:.1f} MB)", flush=True)
                tmp = dest.with_name(dest.name + ".part")
                rc = net.download(url, tmp, quiet)
                if rc != 0:
                    raise RuntimeError(f"download failed (curl exit {rc}); run download again to resume: {url}")
                with open(tmp, "rb") as f:
                    if f.read(2) != b"\x1f\x8b":
                        tmp.unlink()
                        raise RuntimeError(f"{url} is not a gzip file; run download again later")
                os.replace(tmp, dest)
                for old in top.glob(f"{stem}-*.geojson.gz"):      # an older run of the same source
                    if old != dest and re.fullmatch(re.escape(stem) + r"-\d+\.geojson\.gz", old.name):
                        old.unlink()
            files.append((dest, address_index.state_of_source(src), src))
        part.parent.mkdir(parents=True, exist_ok=True)
        address_index.build(files, part, net.work / "address-build", log=lambda m: print(m, flush=True))
    def stale(folder):
        # A source added to (or taken from) the manifest builds the folder again (2026-12-15: CT, DE, MD, MA,
        # NH and VT joined NJ, PA, NY and ME). A newer run of the same sources does not: that needs a refresh.
        try:
            built = {str(r["source"]) for r in json.loads((Path(folder) / "index.json").read_text())["sources"]}
        except (OSError, ValueError, KeyError, TypeError):
            return "no readable index.json"
        listed = {src for src, _, _ in sources}
        added, gone = sorted(listed - built), sorted(built - listed)
        return "; ".join(x for x in (added and f"new sources: {', '.join(added)}",
                                     gone and f"sources no longer listed: {', '.join(gone)}") if x)

    job = Job(name, make, url=entry.get("api", OPENADDRESSES_API), folder=True,
              note=f"OpenAddresses: {len(sources)} sources ({', '.join(states)}), {total / 1e6:.0f} MB to download "
                   "(kept in work/openaddresses/), built into house numbers for the street map")
    job.stale = stale
    return [job]


def wikisource_jobs(net, entry):
    """One folder Job: categories.json.gz for the "Browse Wikisource" page (content/wikisource_browse.py).
    `wikisource:` is the Wikimedia dumps folder (DEV 2026-12-16: three SQL dumps, about 320 MB, kept in
    work/wikisource-dumps/<dump date>/ and read locally, every category below the Explore Wikisource lists) or,
    as a fallback, a MediaWiki API address ending in api.php (one request a second; `depth`, `max_cats`, `pause`).
    The stored folder is built again once it is `max_age_days` old (default 30), from the newest dumps."""
    import wikisource_browse                      # standard library only; imported here like the other builders
    url = entry["wikisource"]
    name = entry.get("save_as") or wikisource_browse.FOLDER
    max_age = int(entry.get("max_age_days", wikisource_browse.MAX_AGE_DAYS))

    def log(message):
        print(message, flush=True)
        phase(f"Wikisource category lists: {message.strip()}")

    if url.rstrip("/").endswith("api.php"):
        depth = int(entry.get("depth", wikisource_browse.DEPTH))
        max_cats = int(entry.get("max_cats", wikisource_browse.MAX_CATS))
        pause = float(entry.get("pause", wikisource_browse.PAUSE))

        def build(part):
            log(f"    reading Wikisource's category lists from its API ({depth} levels, at most {max_cats} "
                f"categories, one request every {pause:g} s)")
            return wikisource_browse.crawl(net.text, api=url, depth=depth, max_cats=max_cats, pause=pause, log=log)
        how = "the Wikisource API"
    else:
        depth = int(entry["depth"]) if entry.get("depth") is not None else None
        folder = url if url.endswith("/") else url + "/"
        listing = net.text(folder)
        dates = {t: wikisource_browse.dump_date(listing, t) for t in wikisource_browse.DUMP_TABLES}
        if not all(dates.values()):
            raise RuntimeError(f"{folder} does not list every dump file ({', '.join(wikisource_browse.DUMP_TABLES)})")
        stamp = max(dates.values())

        def build(part):
            top = net.work / "wikisource-dumps"
            here = top / stamp
            here.mkdir(parents=True, exist_ok=True)
            files = {}
            for n, table in enumerate(wikisource_browse.DUMP_TABLES, 1):
                fname = wikisource_browse.DUMP_FILE.format(table=table)
                dest = here / fname
                if not dest.is_file():
                    log(f"    {n} of {len(wikisource_browse.DUMP_TABLES)}: downloading {fname}")
                    tmp = dest.with_name(fname + ".part")
                    rc = net.download(folder + fname, tmp, True)
                    with open(tmp, "rb") as f:
                        ok = rc == 0 and f.read(2) == b"\x1f\x8b"
                    if not ok:
                        raise RuntimeError(f"download of {folder + fname} failed (curl exit {rc}); run download again")
                    os.replace(tmp, dest)
                files[table] = dest
            for old in top.iterdir():             # older dumps are not needed any more
                if old.is_dir() and old.name != stamp:
                    shutil.rmtree(old, ignore_errors=True)
            return wikisource_browse.from_dumps(files, depth=depth, log=log, fetched=stamp)
        how = f"the Wikimedia dumps of {stamp}"

    def make(part, quiet):
        phase(f"Wikisource category lists: started, from {how}")
        data = build(part)
        cats, pages = wikisource_browse.count(data)
        if not pages:
            raise RuntimeError(f"no pages found under the Explore Wikisource categories in {how}")
        log(f"    {cats} categories, {pages} authors and works")
        part.mkdir(parents=True, exist_ok=True)
        wikisource_browse.write_json(data, part / wikisource_browse.RAW)

    def stale(folder):
        try:
            made = wikisource_browse.read_json(Path(folder) / wikisource_browse.RAW)["fetched"]
            age = (date.today() - date.fromisoformat(made)).days
        except (OSError, ValueError, KeyError, TypeError):
            return f"no readable {wikisource_browse.RAW}"
        return f"its lists are {age} days old (more than {max_age})" if age > max_age else ""

    job = Job(name, make, url=url, folder=True,
              note=f"Wikisource category lists (Authors and Works by era, genre, nationality, subject and type) "
                   f"for the Browse Wikisource page, from {how}")
    job.stale = stale
    return [job]


KINDS = ("get", "page", "print", "crawl", "npm", "zip", "usgs", "pmtiles", "organicmaps", "openfda", "kolibri",
         "openaddresses", "wikisource")


def entry_kind(entry):
    found = [k for k in KINDS if k in entry]
    if len(found) != 1:
        raise RuntimeError(f"fetch entry needs exactly one of {', '.join(KINDS)}: {entry}")
    return found[0]


def entry_jobs(entry, net, store_folder):
    kind = entry_kind(entry)
    if kind in ("get", "print"):
        job = (url_job(net, entry["get"], entry.get("save_as") or url_name(entry["get"]), entry.get("sha256") or None)
               if kind == "get" else print_job(entry["print"], entry["save_as"]))
        if entry.get("title"):                    # the file's own name on the pages (DEV A1 2026-12-19)
            job.title, job.title_from = str(entry["title"]), "manifest"
        return [job]
    if kind == "organicmaps":
        return organicmaps_jobs(net, entry, store_folder)
    return {"page": page_jobs, "crawl": crawl_jobs, "npm": npm_jobs, "zip": zip_jobs,
            "usgs": usgs_jobs, "pmtiles": pmtiles_jobs, "openfda": openfda_jobs,
            "kolibri": kolibri_jobs, "openaddresses": openaddresses_jobs, "wikisource": wikisource_jobs}[kind](net, entry)


DEFAULT_OPEN = {
    "usgs": "https://apps.nationalmap.gov/downloader/",
    "openfda": "https://open.fda.gov/data/downloads/",
    "kolibri": "https://studio.learningequality.org/",
    "openaddresses": "https://batch.openaddresses.io/data",
    "wikisource": "https://en.wikisource.org/wiki/Main_Page",
}

DEFAULT_DO = {
    "get": "Download the file from this link.",
    "page": "Download the PDF linked on this page. If there is none, print the page to PDF "
            "(Ctrl+P, then Save as PDF).",
    "print": "Print this page to PDF: press Ctrl+P, choose Save as PDF, and save it.",
    "crawl": "Download every PDF on this page that belongs to this item.",
    "usgs": "The USGS map service failed; run `download` again later (it is often back within hours).",
    "openfda": "The openFDA download list could not be read; run `download` again later.",
    "kolibri": "Kolibri Studio could not be read, or kolibri2zim failed; read the message and run `download` again.",
    "openaddresses": "OpenAddresses could not be read; run `download` again later (nothing to do by hand).",
    "wikisource": "Wikisource's category lists could not be read; run `download` again later (nothing to do by "
                  "hand; the Browse Wikisource page is left out until then).",
}


def usgs_hand_do(entry):
    """What to click on the TNM Download page for a `usgs` entry, with the region's own box."""
    try:
        minx, miny, maxx, maxy = bbox_of(load_region(entry["usgs"])[1])
    except (OSError, ValueError, KeyError, RuntimeError):
        return DEFAULT_DO["usgs"]
    return (f"{DEFAULT_DO['usgs']} By hand on this page: under Map tick US Topo; click Enter Coords and enter "
            f"the box west {minx:.4f}, south {miny:.4f}, east {maxx:.4f}, north {maxy:.4f}; click Search "
            "Products; on the Products tab download the newest Geospatial PDF of each quad.")


def hand_step(entry, error=None):
    """A `guide` step for a fetch entry that could not be done automatically. The entry may give
    open: (page for a person; default its own URL) and do: (what to click)."""
    kind = entry_kind(entry)
    url = entry[kind] if isinstance(entry[kind], str) and entry[kind].startswith("http") else None
    step = {"open": entry.get("open") or url or DEFAULT_OPEN.get(kind) or "content/README.md (Scripted fetchers)",
            "do": entry.get("do") or (usgs_hand_do(entry) if kind == "usgs" else
                                      DEFAULT_DO.get(kind, "See content/README.md, 'Scripted fetchers'."))}
    if entry.get("save_as"):
        step["save_as"] = entry["save_as"]
    if entry.get("expect"):
        step["expect"] = entry["expect"]
    if error:
        step["why"] = error
    return step


def plan(item, net, store_folder):
    """The Jobs of a `fetch` item, and [(entry, error)] for entries whose page or API could not be read.
    One failing entry does not stop the others."""
    jobs, failed = [], []
    for entry in item["latest_rule"].get("files") or []:
        try:
            got = entry_jobs(entry, net, store_folder)
        except (RuntimeError, OSError, ValueError, KeyError) as e:
            failed.append((entry, f"{type(e).__name__}: {e}" if not isinstance(e, RuntimeError) else str(e)))
            continue
        for j in got:
            j.entry = entry
        jobs += got
    seen = set()
    for j in jobs:
        if j.name in seen:
            raise RuntimeError(f"two files of {item['id']} would both be saved as {j.name}")
        seen.add(j.name)
    if not jobs and not failed:
        raise RuntimeError(f"{item['id']}: latest_rule.files is empty")
    return jobs, failed
