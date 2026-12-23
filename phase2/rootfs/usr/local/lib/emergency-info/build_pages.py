#!/usr/bin/env python3
"""Boot-time page builder for the emergency-info live system (Phase 2).

Runs on every boot, after info_partition is mounted read-only. It scans the content folders and writes
the pages into a folder in memory (tmpfs). It never writes to the content folder.

Writes into --out:
  index.html     the home page ("Emergency Info", redesigned after DEV's UI concept, DEV 2026-12-13): the
                 top bar (name, drive status, Home / Medical / Maps / Ask, Day / Night), the red Medical
                 help banner (opens medical.html, which starts with the "Help now" emergency buttons:
                 DEV A1 2026-12-13, per his UI concept), one box to search
                 everything or ask a question, then one card per topic, by priority (medical, maps, repair,
                 food, Wikipedia; DEV 2026-12-04), or with the second button every book grouped as Wikis,
                 Stack Exchange, Project Gutenberg, lessons and websites. A topic card opens the content
                 itself when the topic holds just one thing, else the topic page. Topics not on the drive
                 share one short line. Also kiwix-serve's welcome page.
  help.html      the emergency cards (ask-data.json `emergencies`), all on one page, no script needed;
                 each Help now button jumps to its card.
  <topic>.html   medical.html, maps.html, ...: the topic's Kiwix books and PDFs, with Back to home links;
                 medical.html starts with the red Help now box (one button per emergency card)
  pdfs.html      the PDF shelf: every PDF, by folder (Kiwix does not serve loose PDFs)
  search.html    whole-drive search: one results page grouped Medical, Maps, Repair, Food, Wikipedia
  search.js      its script (copied from beside this file): asks kiwix-serve once per topic, in the
                 browser, across every book of the topic, including the "PDF text" ZIMs that
                 `stage.py index` writes (pdf-text-<topic>.zim). The home page has the search box.
  ask.html       "Ask a question" in plain words (docs/ai-assistant.md stages A and B, DEV A1 2026-12-08):
  ask.js         passages copied word for word from the books, with links, emergency cards first; the
                 data (filler words, plain words, emergency cards) comes from ask-data.json beside this
                 file and is put into the page. The home page has the ask box above the search box.
  pages.css      the colours and top bar styles, and map-bar.js, the top bar for this boot: for the street map
  map-bar.js     page (02-maps/viewer/ on the drive), which links both, so it looks like the other pages.
  wikisource.html  "Browse Wikisource": authors and works by era, genre, nationality, subject and type, from
  wikisource.js    05-wikipedia/wikisource-browse/ (content/wikisource_browse.py), each opening the Kiwix
                 Wikisource book; linked under Wikisource on the Wikipedia page.
  pdf.html       the phone PDF reader, and pdf-viewer.js, its script (copied from beside this file): on
                 the phones' WiFi, nginx sends a phone that opens a PDF here, because many phone
                 browsers download PDFs instead of showing them (etc/nginx/conf.d/emergency-info-pdf.conf).
                 It draws the pages with PDF.js from the libjs-pdf package (/pdfjs/).
  phone.html     the phone card (how to join the WiFi hotspot), and the phone strip on the home page,
                 ONLY when --hotspot-ssid is given. Phase 2 has no hotspot, so both stay hidden until
                 Phase 3 runs the hotspot (DEV A1 2026-12-04).
  library.xml    the Kiwix library for kiwix-serve (with --kiwix-manage, when any ZIM is found)

Links point at paths the web server (nginx) serves on one address:
  /files/<path>        the content folder itself (read-only)
  /kiwix/              kiwix-serve, started with --urlRootLocation /kiwix

Missing folders or files show as "not on this drive" instead of broken links, so one live system works
with every drive profile (usb64, usb128, usb256).

Standard library only (it runs on the live system, which has Python 3 but no PyYAML).

Example (what the boot service runs):
  build_pages.py --content /srv/info --out /run/emergency-info/www \\
      --kiwix-manage /opt/kiwix/kiwix-manage --library /run/emergency-info/library.xml
"""
import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qrmake  # noqa: E402  pylint: disable=wrong-import-position  (QR codes for the phone card, beside this file)
from urllib.parse import quote

# Folder layout on info_partition (PLAN.md, decided 2026-12-02). Same names as `folders` in
# content/manifest.yaml; tests/test_build_pages.py checks they match.
SECTIONS = [
    ("medical", "01-medical", "Medical help",
     "First aid, injuries, illness, medicines, pregnancy and children."),
    ("maps", "02-maps", "Maps",
     "Street maps and land maps for New Jersey and the Northeast."),
    ("repair", "03-repair", "Repair guides",
     "Fix tools, engines, water, power and the house."),
    ("food", "04-food", "Food and gardening",
     "Cooking, canning, storing food, growing food, safe water."),
    ("wikipedia", "05-wikipedia", "Wikipedia",
     "The encyclopedia, a dictionary, travel guides and books."),
]
# The need under each home page card's title (DEV A1 2026-12-13: need-based labels; DEV confirmed the words
# 2026-12-13, guess 54): what someone is trying to do, in plain words, so they need not know which topic holds it.
NEEDS = {"medical": "Someone is hurt or sick", "maps": "Find my way", "repair": "Fix something",
         "food": "Feed the family", "wikipedia": "Learn or look something up"}
APPS_FOLDER = "00-apps"
MAP_PAGE = "02-maps/viewer/index.html"   # the street map page (separate TODO); linked only when present
FILES_URL = "/files/"
PERMISSIONS = "PERMISSIONS.txt"       # at the top of the drive; written by content/stage.py link
# The drive's own guide (usb/start-here/), linked at the bottom of the home page and the top of the PDF shelf
# (DEV 2026-12-16: no page linked it, so a phone on the hotspot could not reach it).
START_HERE = "START-HERE.pdf"
START_LINE = "How to use this drive (START-HERE.pdf)"


def start_here_link(content):
    """The "How to use this drive" line, or "" when the drive has no START-HERE.pdf."""
    pdf = Path(content) / START_HERE
    if not pdf.is_file():
        return ""
    return (f'<p class="alllist starthere"><a href="{file_url(pdf, content)}">{icon("doc", 18)}'
            f"{html.escape(START_LINE)}</a></p>")
KIWIX_URL = "/kiwix/"
START_HERE_LIST = "start-here.json"      # per topic folder, from `stage.py link` (manifest `start_here`)
TITLES_LIST = "titles.json"              # per topic folder, from `stage.py link` (manifest `title`, `about`)
PDF_TEXT_PREFIX = "pdf-text-"            # PDF text ZIMs from `stage.py index` (content/pdf_index.py ZIM_PREFIX)
LIB_DIR = Path(__file__).resolve().parent
SEARCH_JS = Path(__file__).resolve().parent / "search.js"
ASK_JS = Path(__file__).resolve().parent / "ask.js"
ASK_DATA = Path(__file__).resolve().parent / "ask-data.json"
PDF_VIEWER_JS = Path(__file__).resolve().parent / "pdf-viewer.js"
WIKISOURCE_JS = Path(__file__).resolve().parent / "wikisource.js"
# "Browse Wikisource" (TODO later idea, DEV A1 2026-12-10): the category lists content/wikisource_browse.py
# writes into the Wikipedia folder. `stage.py index` writes browse.json (the category index, only what is in
# this drive's Wikisource book) and browse-NN.json (each category's pages), which wikisource.js reads.
WIKISOURCE_DIR = "wikisource-browse"
WIKISOURCE_FILES = ("browse.json",)
WIKISOURCE_PREFIX = "wikisource_en_all_"
WIKISOURCE_TITLE = "Browse Wikisource"
WIKISOURCE_LEAD = "Authors and works by era, genre, nationality, subject and type"
BROWSE_LINE = "Browse Wikisource by author or subject"
# The app icon (DEV A3 2026-12-15; made by graphics/make_icons.py): the browser tab icon and the top bar's mark,
# and the icon a phone keeps when the page is added to its home screen. Copied beside the pages at every build.
ICON_FILES = ("icon-96.png", "icon-180.png")
ICON_LINKS = ('<link rel="icon" type="image/png" href="/icon-96.png">\n'
              '<link rel="apple-touch-icon" href="/icon-180.png">\n')


# ---- scanning ------------------------------------------------------------------------------------

def _walk(top):
    """Every file under top (following symlinks, sorted), as paths relative to top's parent.

    Skips hidden files and folders (for example .Trashes or .Spotlight-V100 that a Mac adds).
    """
    found = []
    for dirpath, dirnames, filenames in os.walk(top, followlinks=True):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if not name.startswith("."):
                found.append(Path(dirpath) / name)
    return found


def scan(content):
    """Find ZIMs and PDFs per section. Returns {key: {"present", "zims", "pdfs", "map_page", "bytes"}}."""
    content = Path(content)
    result = {}
    for key, folder, _title, _blurb in SECTIONS:
        top = content / folder
        entry = {"present": top.is_dir(), "zims": [], "pdfs": [], "map_page": False, "bytes": 0}
        if entry["present"]:
            for path in _walk(top):
                try:
                    entry["bytes"] += path.stat().st_size
                except OSError:
                    pass          # a dangling link: not counted
                suffix = path.suffix.lower()
                if suffix == ".zim":
                    entry["zims"].append(path)
                elif suffix == ".pdf":
                    entry["pdfs"].append(path)
        if key == "maps":
            entry["map_page"] = (content / MAP_PAGE).is_file()
        result[key] = entry
    return result


# ---- Kiwix library -------------------------------------------------------------------------------

def build_library(kiwix_manage, library, zims, log):
    """Add each ZIM to a fresh library.xml with kiwix-manage, one at a time.

    One at a time, so a damaged file does not stop the rest. Returns {zim path: book info dict} for the
    ZIMs kiwix-manage accepted (title, description, name used in kiwix-serve URLs).
    """
    library = Path(library)
    if library.exists():
        library.unlink()
    for zim in zims:
        started = time.monotonic()
        try:
            proc = subprocess.run([str(kiwix_manage), str(library), "add", str(zim)],
                                  capture_output=True, text=True, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired) as err:
            log(f"kiwix-manage could not add {zim}: {err}")
            continue
        if proc.returncode != 0:
            log(f"kiwix-manage could not add {zim}: {proc.stderr.strip() or proc.returncode}")
        # One line per ZIM with its time, for the start-up timing log (docs/boot-timing.md).
        log(f"timing: kiwix-manage add {Path(zim).name}: {time.monotonic() - started:.1f} s")
    return read_library(library)


def read_library(library):
    """Read library.xml: {resolved zim path: {"title", "description", "name", "language", "id"}}."""
    books = {}
    library = Path(library)
    if not library.is_file():
        return books
    try:
        root = ET.parse(library).getroot()
    except ET.ParseError:
        return books
    for book in root.iter("book"):
        path = book.get("path")
        if not path:
            continue
        full = Path(path) if os.path.isabs(path) else library.parent / path
        info = {
            "title": book.get("title") or "",
            "description": book.get("description") or "",
            "name": book_name(full),
            "language": book.get("language") or "",
            "id": book.get("id") or "",
        }
        info["kiwix_title"] = info["title"]       # what kiwix-serve's search results call it (search.js)
        books[os.path.realpath(full)] = tidy_book(info)
    return books


# Our own names where Kiwix's read badly (DEV 2026-12-16, usb512 VM check: b, f, j).
GUTENBERG_PREFIX = "gutenberg_en_lcc-"
GUTENBERG_SUFFIX = " books (Project Gutenberg)"


def tidy_book(info):
    """Fix a Kiwix book's title or description in place (and return it): wikiHow without its slogan, Wikisource
    without the "an library" typo, and each Project Gutenberg class as "Medicine books (Project Gutenberg)"
    instead of "Project Gutenberg Library" (its subject was only in the description)."""
    name, title, desc = info["name"], info["title"], info["description"]
    if name.startswith("wikihow_") and title.lower().startswith("wikihow:"):
        info["title"] = "wikiHow"
        if not desc or desc == title:
            info["description"] = title.split(":", 1)[1].strip()
    elif name.startswith("wikisource_"):
        info["description"] = "A library of public domain texts: books, poems, speeches and documents."
    elif name.startswith(GUTENBERG_PREFIX):
        subject = re.sub(r"^Project Gutenberg books:\s*", "", " ".join(desc.split()))
        if subject and title.strip().lower() == "project gutenberg library":
            info["title"] = subject + GUTENBERG_SUFFIX
            info["description"] = f"Free classic books from Project Gutenberg: {subject}."
    return info


# Books whose Kiwix picture reads badly get one of our icons instead (DEV 2026-12-16, usb512 VM check c:
# Military Medicine's picture is cut-off text). Part of the book's name -> icon.
OWN_ICONS = {"_military-medicine_": "medical"}


def own_icon(info):
    name = (info or {}).get("name") or ""
    return next((ico for part, ico in OWN_ICONS.items() if part in name), "")


# The order of the books on a topic page (DEV 2026-12-16, usb512 VM check d and i): the most useful first, by the
# start of the book's name; books not listed follow by title. The Wikipedia page lists its wikis first, biggest
# first (as on the home page's Wikis card), then the rest by title.
BOOK_ORDER = {
    "medical": ["zimgit-medicine_", "medlineplus.gov_", "wikipedia_en_medicine_", "fda-drug-labels_",
                "emergency-info_fda-drug-labels", "nhs.uk_en_medicines_", "irp.fas.org_en_military-medicine_",
                "zimgit-water_", "wwwnc.cdc.gov_", "ted_mul_pregnancy_", "ted_mul_womens-health_",
                "libretexts.org_en_med_", "medicalsciences.stackexchange.com_", "parenting.stackexchange.com_",
                "librepathology_", "wikivet.net_", "pets.stackexchange.com_", "fitness.stackexchange.com_",
                "gutenberg_en_lcc-r_"],
}


def book_rank(key, info, size, label):
    """Sort key for one book on topic page `key` (see BOOK_ORDER)."""
    name = info["name"]
    if key == "wikipedia":
        wiki = collection_of(name) == "wikis"
        return (0 if wiki else 1, -size if wiki else 0, label.lower())
    order = BOOK_ORDER.get(key, [])
    at = next((n for n, p in enumerate(order) if name.startswith(p)), len(order))
    return (at, 0, label.lower())


def book_name(zim_path):
    """The name kiwix-serve uses for a book in its URLs: the ZIM file name without .zim."""
    return Path(zim_path).stem


def pretty_name(path):
    """A readable title from a file name: 'where-there-is-no-doctor_2026.pdf' -> 'where there is no doctor 2026'."""
    stem = Path(path).stem
    return " ".join(stem.replace("_", " ").replace("-", " ").split()) or Path(path).name


def distinct_labels(books, short=True):
    """Labels for a list of Kiwix books shown together, [(title, description, name)] -> [label], so that books
    sharing a title can be told apart (DEV 2026-12-13: every Project Gutenberg ZIM is titled "Project Gutenberg
    Library"; its description names the subject, "Project Gutenberg books: Agriculture"). A book whose title is
    unique keeps it. One whose title repeats is labelled by its description; with short=True a "Something: "
    start that two or more of those descriptions share is dropped ("Agriculture"), for a card whose heading
    already names the collection. Where that is empty, repeats the title or still repeats, the title plus the
    book's name (file name without its date) is used."""
    count = {}
    for title, _d, _n in books:
        count[title.lower()] = count.get(title.lower(), 0) + 1
    starts = {}
    for title, desc, _n in books:
        if count[title.lower()] > 1 and ": " in desc:
            start = (title.lower(), desc.split(": ", 1)[0].lower())
            starts[start] = starts.get(start, 0) + 1
    labels = []
    for title, desc, _n in books:
        label = " ".join(desc.split())
        if count[title.lower()] < 2:
            label = title
        elif short and ": " in label and starts.get((title.lower(), label.split(": ", 1)[0].lower()), 0) > 1:
            label = label.split(": ", 1)[1].strip()
        labels.append(label)
    seen = {}
    for label in labels:
        seen[label.lower()] = seen.get(label.lower(), 0) + 1
    out = []
    for (title, _d, name), label in zip(books, labels):
        if count[title.lower()] > 1 and (not label or label.lower() == title.lower() or seen[label.lower()] > 1):
            plain = name.rsplit("_", 1)[0] if re.fullmatch(r".+_\d{4}-\d{2}[a-z]?(-\d{2})?", name) else name
            label = f"{title} ({pretty_name(plain)})"
        out.append(label)
    return out


# ---- HTML ----------------------------------------------------------------------------------------

CSS = """
/* Colours (DEV 2026-12-13, home page redesign): Day is warm paper with white cards, Night is obsidian with
   amber. The Night button in the top bar switches them; the choice is kept in this browser (localStorage). */
:root { --page: #f6f5f0; --card: #ffffff; --subtle: #edeae2; --hover: #e4e0d6; --text: #182026;
        --text2: #43505c; --muted: #5d6b79; --line: #e2e0d8; --line2: #c5c1b5;
        --accent: #1d4e89; --accent-hover: #153a66; --accent-soft: #eaf1fb; --accent-line: #bfdbfe; --on-accent: #fff;
        --red: #b91c1c; --red-hover: #991b1b; --red-soft: #fef2f2; --red-line: #fca5a5;
        --amber: #b45309; --amber-soft: #fffbeb; --amber-line: #fcd34d;
        --green: #15803d; --green-soft: #ecfdf5; --green-line: #a7f3d0;
        --purple: #6d28d9; --purple-soft: #f5f3ff; --purple-line: #ddd6fe;
        --shadow: 0 1px 2px rgba(24, 32, 38, 0.06); --shadow2: 0 4px 14px rgba(24, 32, 38, 0.10);
        --focus: #f5b400; color-scheme: light; }
:root[data-theme="dark"] { --page: #121210; --card: #1c1c18; --subtle: #252520; --hover: #2f2f28; --text: #f3f2ec;
        --text2: #c9c7bc; --muted: #a3a195; --line: #2e2e28; --line2: #46463d;
        --accent: #e5a93c; --accent-hover: #d4962a; --accent-soft: #2b2313; --accent-line: #664c1a; --on-accent: #121210;
        --red: #dc2626; --red-hover: #b91c1c; --red-soft: #2a1414; --red-line: #7f1d1d;
        --amber: #e5a93c; --amber-soft: #2b2313; --amber-line: #664c1a;
        --green: #4ade80; --green-soft: #11261a; --green-line: #166534;
        --purple: #c084fc; --purple-soft: #241933; --purple-line: #581c87;
        --shadow: 0 1px 3px rgba(0, 0, 0, 0.45); --shadow2: 0 4px 16px rgba(0, 0, 0, 0.55);
        --focus: #fde68a; color-scheme: dark; }
* { box-sizing: border-box; }
body { font-family: "DejaVu Sans", Verdana, sans-serif; font-size: 19px; line-height: 1.45;
       margin: 0; color: var(--text); background: var(--page); }
/* Text size (DEV A1 2026-12-13): the Text size button in the top bar picks Normal, Large or Extra large; every size
   on the pages is in em, so all of it grows with the body. Phones: see the max-width rule near the end. */
:root[data-text="large"] body { font-size: 23px; }
:root[data-text="xlarge"] body { font-size: 28px; }
main { max-width: 62em; margin: 0 auto; padding: 0.8em 1em 1em; }
a { color: var(--accent); }
h1 { font-size: 2em; margin: 0.2em 0 0.1em; }
p.lead { font-size: 1.1em; margin: 0 0 1em; color: var(--text2); }
svg.ico { display: inline-block; vertical-align: middle; flex-shrink: 0; }
a:focus-visible, button:focus-visible, input:focus-visible, summary:focus-visible { outline: 4px solid var(--focus);
       outline-offset: 2px; }
.js-only { display: none !important; }
html.js .js-only { display: inline-flex !important; }

/* Top bar on every page (DEV 2026-12-13): name, drive status (laptop), Home / Medical / Maps / Ask, Day-Night. */
.topbar { position: sticky; top: 0; z-index: 5; background: var(--card); border-bottom: 1px solid var(--line);
          box-shadow: var(--shadow); }
.topbar .in { max-width: 62em; margin: 0 auto; padding: 0.4em 1em; display: flex; flex-wrap: wrap;
              align-items: center; gap: 0.4em 0.8em; }
.brand { display: flex; align-items: center; gap: 0.5em; color: var(--text); text-decoration: none; margin-right: auto; }
.brand .mark { width: 2.4em; height: 2.4em; display: flex; align-items: center; justify-content: center; }
.brand .mark img { width: 100%; height: 100%; display: block; }
.brand .name { display: block; font-weight: bold; font-size: 1.05em; line-height: 1.1; margin: 0; }
.brand .sub { display: block; font-size: 0.7em; color: var(--muted); }
.status { display: inline-flex; align-items: center; gap: 0.4em; padding: 0.2em 0.8em; border-radius: 999px;
          background: var(--subtle); border: 1px solid var(--line); color: var(--text2); font-size: 0.72em; }
.status .dot { width: 0.6em; height: 0.6em; border-radius: 50%; background: var(--green); }
.nav { display: flex; flex-wrap: wrap; gap: 0.3em; }
.nav a, .nav button { display: inline-flex; align-items: center; gap: 0.35em; min-height: 2.3em; padding: 0.2em 0.7em;
          border-radius: 8px; border: 1px solid transparent; background: none; color: var(--text2); font: inherit;
          font-size: 0.85em; font-weight: bold; text-decoration: none; cursor: pointer; }
.nav a:hover, .nav button:hover { background: var(--subtle); color: var(--text); }
.nav a.here { background: var(--accent-soft); color: var(--accent); border-color: var(--accent-line); }
.nav a.med { color: var(--red); }
.nav a.med.here { background: var(--red-soft); border-color: var(--red-line); }
.nav button.theme, .nav button.textsize { background: var(--subtle); border-color: var(--line); }
.tsz { display: inline-flex; align-items: baseline; gap: 0.1em; font-family: Georgia, "DejaVu Serif", serif; }
.tsz i { font-style: normal; color: var(--muted); }
.tsz i:nth-child(1) { font-size: 0.75em; } .tsz i:nth-child(2) { font-size: 0.95em; } .tsz i:nth-child(3) { font-size: 1.15em; }
:root:not([data-text]) .tsz i:nth-child(1), :root[data-text="large"] .tsz i:nth-child(2),
:root[data-text="xlarge"] .tsz i:nth-child(3) { color: var(--accent); text-decoration: underline 2px; }
.topbar .search { flex: 1 1 100%; margin: 0; }
.topbar .search input, .topbar .search button { font-size: 0.9em; min-height: 2.2em; }
.back { display: inline-block; font-size: 1.1em; font-weight: bold; padding: 0.4em 0.9em; margin: 0.4em 0;
        border-radius: 10px; background: var(--accent); color: var(--on-accent); text-decoration: none; }
section[id], h3[id], h2[id], a[id] { scroll-margin-top: 5.5em; }   /* a jump to a card is not hidden under the bar */
@media print { .topbar { display: none; } }

/* Search box (and Ask, one box with two buttons on the home page) */
.search { display: flex; gap: 0.4em; margin: 0 0 1em; }
.search input { flex: 1; min-width: 0; font-size: 1.05em; padding: 0.4em 0.6em; border: 2px solid var(--line2);
                border-radius: 10px; background: var(--card); color: var(--text); }
.search input:focus { border-color: var(--accent); }
.search button { font-size: 1.05em; font-weight: bold; padding: 0.4em 0.9em; border: 1px solid transparent;
                 border-radius: 10px; background: var(--accent); color: var(--on-accent); cursor: pointer; }
.search button:hover { background: var(--accent-hover); }
.search button.second { background: var(--subtle); color: var(--text); border-color: var(--line2); }
.search button.second:hover { background: var(--hover); }
.search input, .search button { min-height: 2.4em; }
/* The home page's box keeps its whole example text: at Large / Extra large (and on phones) the buttons move under
   it instead of cutting the text off (DEV VM check 2026-12-16). */
.hero .search { flex-wrap: wrap; }
.hero .search input { flex: 1 1 26em; }
.hero { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 0.8em;
        margin: 0.4em 0 1em; box-shadow: var(--shadow); }
.hero .search { margin: 0; }
.hero p.alt { margin: 0.6em 0 0; }
.hero p.alt a { display: inline-flex; align-items: center; gap: 0.35em; min-height: 2.2em; font-weight: bold; }
#results h2.part, #answers h2.part { margin-top: 1.3em; }
li.answer { box-shadow: var(--shadow); }
p.notice { border: 1px solid var(--line); border-left: 8px solid var(--red); }
.hero p.mapbutton { margin: 0.6em 0 0; }
.hero p.mapbutton a { display: inline-flex; align-items: center; gap: 0.35em; min-height: 2.2em; font-weight: bold; }
.ask input { border-color: var(--red-line); }
.ask button { background: var(--red); color: #fff; }

/* Medical help banner with the Help now buttons (red) */
.helpnow { margin: 0 0 1em; padding: 0.7em 1em 0.9em; border-radius: 14px; background: var(--red-soft);
           border: 1px solid var(--red-line); border-left: 6px solid var(--red); }
.helpnow h2 { margin: 0.1em 0 0.4em; color: var(--red); font-size: 1.3em; }
.medhead { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.5em 1em;
           margin-bottom: 0.6em; }
.medhead h2 { display: flex; align-items: center; gap: 0.4em; margin: 0; }
.medhead p { margin: 0.1em 0 0; color: var(--text2); font-size: 0.85em; }
a.cta { display: inline-flex; align-items: center; gap: 0.3em; min-height: 2.4em; padding: 0.3em 1em;
        border-radius: 10px; background: var(--red); color: #fff; font-weight: bold; text-decoration: none; }
a.cta:hover { background: var(--red-hover); }
.medbanner .medhead { margin-bottom: 0; }
.helpnow h3 { margin: 0.2em 0 0.4em; font-size: 0.8em; text-transform: uppercase; letter-spacing: 0.05em; color: var(--red); }
.helpnow .buttons { display: grid; grid-template-columns: repeat(auto-fill, minmax(9.5em, 1fr)); gap: 0.5em; }
.helpnow .buttons a { display: flex; align-items: center; gap: 0.6em; text-align: left;
                      min-height: 2.6em; padding: 0.45em 0.7em; border-radius: 10px; background: var(--red);
                      color: #fff; font-weight: bold; text-decoration: none; }
.helpnow .buttons .hi { width: 2.1em; height: 2.1em; border-radius: 50%; flex-shrink: 0; display: flex;
                        align-items: center; justify-content: center; background: rgba(255, 255, 255, 0.18); }
.helpnow .buttons .bt { min-width: 0; }
.helpnow .buttons b { display: block; }
.helpnow .buttons small { display: block; font-weight: normal; font-size: 0.75em; opacity: 0.92; }
#help-now .buttons { grid-template-columns: repeat(auto-fill, minmax(15em, 1fr)); }
#help-now .medhead h2 { margin: 0; }
.helpnow .buttons a:hover, .helpnow .buttons a:focus { background: var(--red-hover); }
.helpnow p.meds { display: flex; flex-wrap: wrap; gap: 0.5em; margin: 0.7em 0 0; }

/* Topic and collection cards */
.switch { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.5em; margin: 0 0 0.7em; }
.segmented { display: inline-flex; gap: 0.2em; padding: 0.2em; border-radius: 10px; background: var(--subtle);
             border: 1px solid var(--line); }
.segmented button { font: inherit; font-size: 0.85em; font-weight: bold; min-height: 2.2em; padding: 0.2em 0.9em;
                    border: 0; border-radius: 8px; background: none; color: var(--text2); cursor: pointer; }
.segmented button[aria-selected="true"] { background: var(--card); color: var(--accent); box-shadow: var(--shadow); }
.switch .meta { color: var(--muted); font-size: 0.75em; }
html.js .panel h2.part { display: none; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(16em, 1fr)); gap: 0.8em; }
.cards > * { min-width: 0; }
.card { display: block; padding: 0.8em 1em; border-radius: 14px; background: var(--card); border: 1px solid var(--line);
        color: var(--text); text-decoration: none; box-shadow: var(--shadow); }
a.card:hover { border-color: var(--line2); box-shadow: var(--shadow2); }
.card .top { display: flex; align-items: flex-start; gap: 0.6em; }
.card .titles { flex: 1; min-width: 0; }
.card .name { display: block; font-size: 1.05em; font-weight: bold; color: var(--text); }
.card .count { display: block; color: var(--muted); font-size: 0.72em; }
.card .need { display: block; color: var(--text2); font-size: 0.85em; font-weight: bold; }
.card.compact { display: flex; align-items: center; gap: 0.6em; align-self: start; }
.card.compact .go { flex-shrink: 0; color: var(--accent); }
.kidsmed a { display: inline-flex; align-items: center; gap: 0.4em; color: var(--red); font-weight: 600; }
p.alllist { margin: 0.8em 0 0; }
p.alllist a { display: inline-flex; align-items: center; gap: 0.35em; min-height: 2.2em; font-weight: bold; }
.card .size { flex-shrink: 0; font-size: 0.68em; font-weight: bold; padding: 0.15em 0.6em; border-radius: 999px;
              background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-line); }
.card .what { display: block; margin: 0.4em 0 0; color: var(--text2); font-size: 0.82em; }
.card ul.hl { margin: 0.4em 0 0; padding: 0; list-style: none; font-size: 0.8em; color: var(--text2); }
.card ul.hl li { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.card ul.hl li::before { content: "\\2022  "; color: var(--muted); }
.badge { width: 2.2em; height: 2.2em; border-radius: 10px; display: flex; align-items: center; justify-content: center;
         flex-shrink: 0; border: 1px solid; }
.c-red { background: var(--red-soft); color: var(--red); border-color: var(--red-line); }
.c-green { background: var(--green-soft); color: var(--green); border-color: var(--green-line); }
.c-amber { background: var(--amber-soft); color: var(--amber); border-color: var(--amber-line); }
.c-blue { background: var(--accent-soft); color: var(--accent); border-color: var(--accent-line); }
.c-purple { background: var(--purple-soft); color: var(--purple); border-color: var(--purple-line); }
ul.books { list-style: none; margin: 0.5em 0 0; padding: 0; }
ul.books li { margin: 0; }
ul.books a { display: flex; align-items: center; gap: 0.5em; min-height: 2.3em; padding: 0.2em 0.3em; border-radius: 8px;
             color: var(--text); text-decoration: none; font-size: 0.85em; }
ul.books a:hover { background: var(--subtle); }
.logo { position: relative; width: 1.7em; height: 1.7em; flex-shrink: 0; border-radius: 6px; overflow: hidden;
        background: var(--subtle); border: 1px solid var(--line); }
.logo::before { content: attr(data-l); position: absolute; inset: 0; display: flex; align-items: center;
                justify-content: center; font-weight: bold; font-size: 0.85em; color: var(--text2); }
.logo.own { display: flex; align-items: center; justify-content: center; color: var(--text2); }
.logo img { position: relative; display: block; width: 100%; height: 100%; object-fit: contain; background: #fff; }
.card details summary { cursor: pointer; font-size: 0.8em; font-weight: bold; color: var(--accent); padding: 0.3em; }

/* Topic pages (second pass, DEV A1 2026-12-13): way home, title with size, filter box, cards and rows */
[hidden] { display: none !important; }
.crumbs { margin: 0.2em 0 0.4em; font-size: 0.8em; color: var(--muted); }
.crumbs a { display: inline-flex; align-items: center; gap: 0.3em; min-height: 2.2em; font-weight: bold;
            text-decoration: none; }
.pagehead { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 0.6em 1.2em;
            margin: 0 0 1em; }
.pagehead .ph { display: flex; align-items: center; gap: 0.7em; min-width: 0; }
.pagehead h1 { margin: 0; font-size: 1.8em; line-height: 1.15; }
.pagehead p.lead { margin: 0.15em 0 0; font-size: 0.9em; }
.badge.big { width: 2.8em; height: 2.8em; border-radius: 12px; }
.filter { flex-direction: column; gap: 0.4em; min-width: 16em; }
.fbox { display: flex; align-items: center; gap: 0.4em; padding: 0 0.7em; border: 2px solid var(--line2);
        border-radius: 10px; background: var(--card); color: var(--muted); }
.fbox:focus-within { border-color: var(--accent); }
.fbox input { flex: 1; min-width: 0; min-height: 2.3em; border: 0; outline: 0; background: none; color: var(--text);
              font: inherit; font-size: 0.95em; }
.pills { display: flex; gap: 0.3em; }
.pills button { font: inherit; font-size: 0.75em; font-weight: bold; min-height: 2.2em; padding: 0.1em 0.8em;
                border-radius: 999px; border: 1px solid var(--line2); background: var(--card); color: var(--text2);
                cursor: pointer; }
.pills button[aria-pressed="true"] { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
.start h2 { display: flex; align-items: center; gap: 0.4em; color: var(--amber); }
ul.tiles { list-style: none; margin: 0.4em 0 0.2em; padding: 0; display: grid; gap: 0.6em;
           grid-template-columns: repeat(auto-fill, minmax(22em, 1fr)); }
ul.tiles.three { grid-template-columns: repeat(auto-fill, minmax(15em, 1fr)); }
ul.tiles > li, ul.list li.row { position: relative; display: flex; align-items: center; gap: 0.7em; min-width: 0;
           margin: 0; padding: 0.6em 0.8em; background: var(--card); border: 1px solid var(--line); border-radius: 12px;
           box-shadow: var(--shadow); }
ul.list li.row { margin: 0.45em 0; }
ul.tiles > li:hover, ul.list li.row:hover { border-color: var(--line2); box-shadow: var(--shadow2); }
.tt { flex: 1; min-width: 0; }
.tt > a { font-weight: bold; text-decoration: none; }
.tt > a:hover { text-decoration: underline; }
.end { display: flex; align-items: center; gap: 0.5em; flex-shrink: 0; }
.tag { font-size: 0.65em; font-weight: bold; white-space: nowrap; padding: 0.2em 0.7em; border-radius: 999px;
       border: 1px solid var(--line2); color: var(--text2); background: var(--subtle); }
.tag.t-pdf, .tag.t-folder { background: var(--red-soft); color: var(--red); border-color: var(--red-line); }
.tag.t-book { background: var(--green-soft); color: var(--green); border-color: var(--green-line); }
.fi { width: 2.2em; height: 2.2em; border-radius: 10px; flex-shrink: 0; display: flex; align-items: center;
      justify-content: center; background: var(--subtle); color: var(--muted); border: 1px solid var(--line); }
li.row .logo, li.tile .logo { width: 2.2em; height: 2.2em; border-radius: 10px; }
li.row.missing { box-shadow: none; }
h2.part .badge { display: inline-flex; width: 1.6em; height: 1.6em; margin-right: 0.4em; vertical-align: middle;
                 border-radius: 8px; }
.jumps { display: flex; flex-wrap: wrap; gap: 0.4em; margin: 0 0 0.6em; }
.jumps a { display: inline-flex; align-items: center; gap: 0.35em; min-height: 2.2em; padding: 0.15em 0.8em;
           border-radius: 999px; border: 1px solid var(--line2); background: var(--card); color: var(--text2);
           font-size: 0.8em; font-weight: bold; text-decoration: none; }
.jumps a:hover { border-color: var(--accent); color: var(--accent); }

/* Lists, PDF shelf (the next steps of the second pass restyle these) */
.phone { margin-top: 1.2em; padding: 0.8em 1.2em; border-radius: 14px; background: var(--amber-soft);
         border: 1px solid var(--amber-line); border-left: 6px solid var(--amber); }
.phone[hidden] { display: none; }
#use-browser { margin: 0 0 1.2em; }
.phone .go a { display: inline-block; padding: 0.5em 1.1em; border-radius: 10px; background: var(--accent);
  color: var(--on-accent); font-weight: bold; text-decoration: none; }
.phone h2 { margin: 0 0 0.3em; font-size: 1.3em; }
.phone ol { margin: 0; padding-left: 1.4em; }
h2.part { font-size: 1.3em; margin: 1.1em 0 0.3em; border-bottom: 2px solid var(--accent); }
h3 { font-size: 1.1em; margin: 0.9em 0 0.2em; }
ul.list { list-style: none; padding: 0; margin: 0.2em 0; }
ul.list li { margin: 0.4em 0; padding: 0.5em 0.8em; background: var(--card); border: 1px solid var(--line);
             border-radius: 10px; }
ul.list a { font-weight: bold; }
.desc { color: var(--text2); font-size: 0.85em; display: block; font-weight: normal; }
.missing { color: var(--muted); font-style: italic; }
footer { margin-top: 2em; color: var(--muted); font-size: 0.8em; }
.start { margin: 0.6em 0 1em; padding: 0.4em 1em 0.8em; border-radius: 14px; background: var(--amber-soft);
         border: 1px solid var(--amber-line); }
.start h2 { margin: 0.2em 0; font-size: 1.3em; }
.start ul.list a { font-size: 1.1em; }
.book { display: block; color: var(--green); font-size: 0.8em; font-weight: normal; }
a.pdf, a.more { display: inline-block; margin-top: 0.3em; font-weight: bold; }
a.more { margin: 0.3em 0 0.6em; }
a.save { margin-left: 0.6em; font-size: 0.8em; color: var(--text2); white-space: nowrap; }
.notice { padding: 0.5em 0.9em; border-radius: 10px; background: var(--card); border-left: 8px solid var(--red); }
.emergency { margin: 0.8em 0; padding: 0.5em 1.1em 0.7em; border-radius: 14px; background: var(--red-soft);
             border: 1px solid var(--red-line); border-left: 6px solid var(--red); }
.emergency h2 { margin: 0.2em 0; color: var(--red); font-size: 1.4em; }
.emergency ol { margin: 0.3em 0; padding-left: 1.3em; font-size: 1.1em; }
.emergency li { margin: 0.3em 0; }
ul.answers { list-style: none; padding: 0; margin: 0.3em 0; }
li.answer { margin: 0.6em 0; padding: 0.6em 0.9em; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
li.answer blockquote { margin: 0 0 0.4em; padding-left: 0.7em; border-left: 5px solid var(--accent); }
p.source { margin: 0; font-size: 0.9em; }
p.source a { font-weight: bold; margin-right: 0.6em; }
#status { font-size: 1.05em; }
#meaning { color: var(--muted); font-size: 0.85em; }
p.groupabout { margin: 0 0 0.3em; color: var(--text2); font-size: 0.9em; }
/* PDF covers and folded lists (DEV A1 2026-12-19): a small first-page picture beside each folder heading and PDF
   row, and folders of 3 or more PDFs folded under their heading until opened (or the filter finds something). */
.ghead { display: flex; align-items: center; gap: 0.7em; margin: 0.9em 0 0.2em; }
.ghead h3 { margin: 0; }
.ghead p.groupabout { margin: 0.1em 0 0; }
.fi.cover { padding: 0; overflow: hidden; background: #fff; }
.fi.cover img { display: block; width: 100%; height: 100%; object-fit: cover; object-position: top; }
.ghead .fi.cover { width: 2.8em; height: 3.6em; border-radius: 6px; }
details.fold > summary { display: inline-flex; align-items: center; gap: 0.4em; min-height: 2.2em; margin: 0.2em 0;
                         padding: 0.15em 0.9em; border-radius: 999px; border: 1px solid var(--line2);
                         background: var(--card); color: var(--text2); font-size: 0.9em; font-weight: bold;
                         cursor: pointer; list-style: none; }
details.fold > summary::-webkit-details-marker { display: none; }
details.fold > summary::before { content: "\\25B8"; }
details.fold[open] > summary::before { content: "\\25BE"; }
details.fold > summary:hover { border-color: var(--accent); color: var(--accent); }
details.fold > summary .hd, details.fold[open] > summary .sh { display: none; }
details.fold[open] > summary .hd { display: inline; }
.big { display: flex; flex-wrap: wrap; gap: 0.5em; margin: 0.4em 0 1em; }
.big a, .helpnow p.meds a { display: inline-flex; align-items: center; gap: 0.35em; min-height: 2.4em; padding: 0.3em 0.9em;
                            border-radius: 10px; background: var(--accent); color: var(--on-accent); font-weight: bold;
                            text-decoration: none; }
.big a:hover, .helpnow p.meds a:hover { background: var(--accent-hover); }
.big a.mapopen { font-size: 1.3em; min-height: 2.6em; }
.notondrive { margin: 0.8em 0 0; color: var(--muted); }
.hotspotwarn { padding: 0.6em 1em; border-radius: 14px; background: var(--amber-soft); color: var(--text);
               border: 1px solid var(--amber-line); border-left: 6px solid var(--amber); margin: 0.8em 0; }
.nodrive { padding: 0.6em 1em; border-radius: 14px; background: var(--card); border: 1px solid var(--red-line);
           border-left: 6px solid var(--red); font-size: 1.1em; }
.emergency .read a { display: inline-block; padding: 0.3em 0; }
/* help.html (second pass): numbered steps in circles, the card's icon in the corner */
p.call { display: flex; align-items: center; gap: 0.5em; margin: 0 0 0.8em; padding: 0.5em 0.9em; border-radius: 12px;
         background: var(--red); color: #fff; font-size: 1.15em; }
.emergency { position: relative; background: var(--card); box-shadow: var(--shadow); }
.emergency h2 { padding-right: 2.4em; }
.emergency .eico { position: absolute; top: 0.6em; right: 0.7em; width: 2.4em; height: 2.4em; border-radius: 50%;
                   display: flex; align-items: center; justify-content: center; background: var(--red-soft);
                   color: var(--red); border: 1px solid var(--red-line); }
ol.steps { list-style: none; counter-reset: step; padding-left: 0; }
ol.steps li { counter-increment: step; position: relative; padding-left: 2.3em; margin: 0.5em 0; min-height: 1.8em; }
ol.steps li::before { content: counter(step); position: absolute; left: 0; top: -0.05em; width: 1.7em; height: 1.7em;
                      border-radius: 50%; background: var(--red); color: #fff; font-weight: bold; font-size: 0.9em;
                      display: flex; align-items: center; justify-content: center; }
.emergency p.top { margin: 0.2em 0 0; font-size: 0.8em; }
.emergency p.top a { display: inline-block; padding: 0.3em 0; }
@media print { .emergency p.top, p.call svg { display: none; } }
p.printit { margin: 0 0 0.8em; }
p.printit button { display: inline-flex; align-items: center; gap: 0.4em; font: inherit; font-size: 0.9em; font-weight: bold;
                   min-height: 2.4em; padding: 0.2em 0.9em; border-radius: 10px; border: 1px solid var(--line2);
                   background: var(--subtle); color: var(--text); cursor: pointer; }
p.printit button:hover { background: var(--hover); }
ol.steps.blue li::before { background: var(--accent); color: var(--on-accent); }
ol.steps.blue { font-size: 1.1em; }
.qrs h2 { font-size: 1.2em; margin: 1.2em 0 0.2em; }
.qrrow { display: flex; flex-wrap: wrap; gap: 1.5em; }
.qrrow figure { margin: 0; text-align: center; }
.qrrow svg.qr { display: block; width: 180px; height: 180px; background: #fff; border-radius: 8px; }
p.wifi { display: flex; flex-direction: column; align-items: flex-start; gap: 0.1em; margin: 0 0 1em;
         padding: 0.7em 1em; border-radius: 14px; background: var(--amber-soft); border: 1px solid var(--amber-line);
         border-left: 6px solid var(--amber); color: var(--text2); font-size: 0.9em; }
p.wifi b { font-size: 1.8em; color: var(--text); overflow-wrap: anywhere; }
/* Phones: every list row is one big tap area (the title link covers the row), Save is a real button. */
ul.list li { position: relative; min-height: 2.6em; }
ul.list li > a:first-child::after, .tt > a::after { content: ""; position: absolute; inset: 0; }
ul.list li a.save, ul.tiles a.save { position: relative; z-index: 1; display: inline-flex; align-items: center;
                    gap: 0.3em; margin: 0; min-height: 2.2em; padding: 0.15em 0.8em; border: 2px solid var(--accent-line);
                    border-radius: 8px; background: var(--accent-soft); color: var(--accent); font-weight: bold;
                    text-decoration: none; }
footer a { display: inline-block; padding: 0.4em 0; }
@media (max-width: 40em) {
  body { font-size: 17px; }
  :root[data-text="large"] body { font-size: 20px; }
  :root[data-text="xlarge"] body { font-size: 24px; }
  main { padding: 0.6em 0.7em 1em; }
  .topbar .in { padding: 0.35em 0.6em; gap: 0.3em; }
  .brand .sub, .status { display: none; }
  .nav { width: 100%; gap: 0.2em; }
  .nav a, .nav button { padding: 0.15em 0.5em; min-height: 2.2em; white-space: nowrap; }
  .hero { padding: 0.6em; }
  .hero .search { flex-wrap: wrap; }
  .hero .search input { flex: 1 1 100%; }
  .hero .search button { flex: 1 1 40%; }
  .cards { grid-template-columns: minmax(0, 1fr); }
  .helpnow { padding: 0.5em 0.6em 0.7em; }
  .helpnow .buttons { grid-template-columns: 1fr 1fr; gap: 0.4em; }
  .helpnow .buttons a { font-size: 0.9em; min-height: 2.8em; padding: 0.35em 0.5em; gap: 0.4em; }
  .helpnow .buttons small { display: none; }
  .helpnow .buttons .hi { width: 1.8em; height: 1.8em; }
  #help-now .buttons { grid-template-columns: 1fr 1fr; }
  .pagehead h1 { font-size: 1.5em; }
  .filter { width: 100%; min-width: 0; }
  ul.tiles, ul.tiles.three { grid-template-columns: minmax(0, 1fr); }
  ul.tiles > li, ul.list li.row { flex-wrap: wrap; padding: 0.5em 0.6em; gap: 0.3em 0.6em; }
  .tt { flex-basis: calc(100% - 3em); }
  .end { margin-left: 2.8em; }
  a.cta { width: 100%; justify-content: center; } }
p.fstip { color: var(--text2); font-size: 0.9em; margin: 1.2em 0 0.6em; }
p.fstip kbd { font: inherit; font-weight: bold; padding: 0 0.35em; border: 1px solid var(--line2); border-radius: 5px;
              background: var(--subtle); }
@media print { .helpnow .buttons, .search, .back, .big, .segmented, p.fstip { display: none; } body { background: #fff; } }
"""

# Printing (DEV A1 2026-12-13: a clean print layout): always the Day colours on white paper, one fixed text size
# whatever Text size is picked, no top bar or buttons. The Help now page (body class "helpsheet") prints all its
# cards on one sheet, three across, without the buttons and links (tests/test_build_pages.py checks the rules).
_DAY_COLOURS = CSS.split(":root {", 1)[1].split("}", 1)[0]
PRINT_CSS = ("""
@media print {
  :root[data-theme="dark"] {""" + _DAY_COLOURS + """}
  @page { margin: 10mm; }
  html body, :root[data-text] body { font-size: 12pt; background: #fff; }
  * { box-shadow: none !important; }
  .crumbs, .filter, .js-only, html.js .js-only, footer, .back { display: none !important; }
  .card, .helpnow, .emergency, ul.tiles > li, ul.list li { break-inside: avoid; }
  body.helpsheet, :root[data-text] body.helpsheet { font-size: 9pt; }
  body.helpsheet main { max-width: none; padding: 0; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
                    gap: 2.5mm; align-items: start; }
  body.helpsheet main > :not(.emergency) { grid-column: 1 / -1; }
  body.helpsheet #help-now, body.helpsheet .emergency .read, body.helpsheet .emergency p.top, body.helpsheet .eico { display: none; }
  body.helpsheet .pagehead { margin: 0; }
  body.helpsheet .pagehead h1 { font-size: 1.7em; }
  body.helpsheet .badge.big { width: 2.2em; height: 2.2em; }
  body.helpsheet p.call { margin: 0; padding: 0.25em 0.8em; font-size: 1.1em; }
  body.helpsheet .emergency { margin: 0; padding: 0.3em 0.7em 0.4em; border: 1px solid #999; border-left: 4px solid var(--red); }
  body.helpsheet .emergency h2 { font-size: 1.2em; padding-right: 0; margin: 0.1em 0 0.2em; }
  body.helpsheet ol.steps { margin: 0; }
  body.helpsheet ol.steps li { padding-left: 1.9em; margin: 0.2em 0; }
  body.helpsheet ol.steps li::before { width: 1.45em; height: 1.45em; }
  .helpnow, p.call, ol.steps li::before, .badge { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
""")

HOME = "/"   # every link is absolute: the same home page is also kiwix-serve's welcome page (/kiwix/)

# Line icons for the top bar, the cards and the banner (24x24, drawn with the text colour), from DEV's UI concept
# (2026-12-13). Inline SVG: no files to fetch, works offline and in both colour themes.
ICONS = {
    "home": '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
    "medical": '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'
               '<path d="M12 11v6M9 14h6"/>',
    "maps": '<polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"/><line x1="8" y1="2" x2="8" y2="18"/>'
            '<line x1="16" y1="6" x2="16" y2="22"/>',
    "repair": '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.7-3.7a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 '
              '0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9l-3.7 3.7z"/>',
    "food": '<path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/>'
            '<path d="M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3v7"/>',
    "wikipedia": '<path d="M3 6l3.5 12L10 8l4 10L17.5 6"/><path d="M2 6h3M16 6h3M8.5 8h3"/>',
    "ask": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'
           '<path d="M9.5 9a2.5 2.5 0 0 1 5 0c0 1.5-2.5 2-2.5 3.5"/><line x1="12" y1="15.5" x2="12.01" y2="15.5"/>',
    "book": '<path d="M2 4h6a4 4 0 0 1 4 4v12a3 3 0 0 0-3-3H2z"/><path d="M22 4h-6a4 4 0 0 0-4 4v12a3 3 0 0 1 3-3h7z"/>',
    "video": '<circle cx="12" cy="12" r="10"/><polygon points="10 8 16 12 10 16 10 8"/>',
    "site": '<circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/>',
    "phone": '<rect x="5" y="2" width="14" height="20" rx="2" ry="2"/><line x1="12" y1="18" x2="12.01" y2="18"/>',
    "moon": '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
    "sun": '<circle cx="12" cy="12" r="5"/><path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2'
           'M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/>',
    "chevron": '<polyline points="9 18 15 12 9 6"/>',
    "pill": '<rect x="6" y="7" width="12" height="14" rx="2"/><path d="M8 4h8v3H8z"/><path d="M12 11v6M9 14h6"/>',
    # Help now cards and the topic pages (second pass, DEV A1 2026-12-13)
    "lungs": '<path d="M12 3v7"/><path d="M12 10c-2 0-3-1-4-1-3 0-5 3-5 7 0 2.5 1.5 4 3.5 4 2 0 3.5-1.5 3.5-4v-6"/>'
             '<path d="M12 10c2 0 3-1 4-1 3 0 5 3 5 7 0 2.5-1.5 4-3.5 4-2 0-3.5-1.5-3.5-4v-6"/>',
    "droplet": '<path d="M12 2.7l5.6 5.6a8 8 0 1 1-11.2 0z"/>',
    "choking": '<circle cx="10" cy="7" r="3.5"/><path d="M10 10.5v3.5l-3 2v4"/><path d="M10 14h4"/>'
               '<path d="M16 9l3-2m-3 4h4m-4 2l3 2"/>',
    "heart": '<path d="M19.5 12.6L12 20l-7.5-7.4a5 5 0 0 1 7.5-6.6 5 5 0 0 1 7.5 6.6z"/>'
             '<path d="M5 12h3.5l1.5-3 2.5 6 1.5-3H19"/>',
    "brain": '<path d="M12 4.5a3.5 3.5 0 0 0-6.5 1.8 3.5 3.5 0 0 0-1.5 6.2A3.5 3.5 0 0 0 7.5 19a3.5 3.5 0 0 0 '
             '4.5-1.5"/><path d="M12 4.5a3.5 3.5 0 0 1 6.5 1.8 3.5 3.5 0 0 1 1.5 6.2 3.5 3.5 0 0 1-3.5 6.5 3.5 3.5 '
             '0 0 1-4.5-1.5"/><path d="M12 4.5v13"/>',
    "skull": '<circle cx="12" cy="10" r="6"/><circle cx="9.8" cy="9.5" r="1" fill="currentColor"/>'
             '<circle cx="14.2" cy="9.5" r="1" fill="currentColor"/><path d="M9 16v3h6v-3"/><path d="M11 19v-2m2 2v-2"/>',
    "alert": '<path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>'
             '<line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    "flame": '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5c1.5 2 3.5 3.8 3.5 6.3a3.5 3.5 0 1 1-7 0c0-1.5.8-2.8 '
             '1.5-3.8.3 1 .9 1.5 1.5 1.5 0-1.5.5-2.8.5-4z"/>',
    "bolt": '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
    "star": '<polygon points="12 2 15.1 8.3 22 9.3 17 14.1 18.2 21 12 17.8 5.8 21 7 14.1 2 9.3 8.9 8.3 12 2"/>',
    "scales": '<line x1="12" y1="3" x2="12" y2="21"/><line x1="5" y1="21" x2="19" y2="21"/>'
              '<line x1="4" y1="7" x2="20" y2="7"/><path d="M4 7l-2 6h4zM20 7l-2 6h4z"/>',
    "interact": '<path d="M21 12a9 9 0 0 0-9-9 9 9 0 0 0-6.4 2.6L3 8"/><path d="M3 3v5h5"/>'
                '<path d="M3 12a9 9 0 0 0 9 9 9 9 0 0 0 6.4-2.6L21 16"/><path d="M21 21v-5h-5"/>',
    "doc": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>'
           '<line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="14" y2="17"/>',
    "folder": '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/>'
                '<line x1="12" y1="15" x2="12" y2="3"/>',
    "filter": '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
    "back": '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/>',
    "kids": '<circle cx="12" cy="5" r="2.5"/><path d="M12 9v6"/><path d="M7 10.5l5-1.5 5 1.5"/>'
            '<path d="M9.5 21l2.5-6 2.5 6"/>',
}


def icon(name, size=20):
    return (f'<svg class="ico" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f"{ICONS[name]}</svg>")


# Day / Night (DEV 2026-12-13). The first script runs before the page is drawn, so a Night choice never flashes
# white; the choice is kept in this browser only. Pages work the same with scripts off (always Day, no button).
THEME_KEY = "emergency-info-theme"
HEAD_SCRIPT = ("<script>try{if(localStorage.getItem('" + THEME_KEY + "')==='dark')"
               "document.documentElement.setAttribute('data-theme','dark')}catch(e){}"
               "document.documentElement.classList.add('js');"
               "try{var t=localStorage.getItem('emergency-info-text');if(t==='large'||t==='xlarge')"
               "document.documentElement.setAttribute('data-text',t)}catch(e){}</script>")
THEME_SCRIPT = ("<script>(function(){var r=document.documentElement,b=document.getElementById('theme');if(!b)return;"
                "b.addEventListener('click',function(){var d=r.getAttribute('data-theme')!=='dark';"
                "if(d){r.setAttribute('data-theme','dark')}else{r.removeAttribute('data-theme')}"
                "b.setAttribute('aria-pressed',d?'true':'false');"
                "try{if(d){localStorage.setItem('" + THEME_KEY + "','dark')}else{localStorage.removeItem('"
                + THEME_KEY + "')}}catch(e){}});"
                "b.setAttribute('aria-pressed',r.getAttribute('data-theme')==='dark'?'true':'false')})()</script>")
# Text size (DEV A1 2026-12-13): each press of the top bar's Text size button goes Normal -> Large -> Extra large ->
# Normal; kept in this browser like Day / Night (HEAD_SCRIPT sets it before the page is drawn). Sizes in CSS.
TEXT_KEY = "emergency-info-text"
TEXT_SCRIPT = ("<script>(function(){var r=document.documentElement,b=document.getElementById('textsize');if(!b)return;"
               "var s=['','large','xlarge'],n=['Normal','Large','Extra large'];"
               "function at(){var i=s.indexOf(r.getAttribute('data-text')||'');return i<0?0:i}"
               "function label(){var i=at();b.setAttribute('aria-label','Text size: '+n[i]+'. Press for '+n[(i+1)%3]+'.');"
               "b.title='Text size: '+n[i]}"
               "b.addEventListener('click',function(){var v=s[(at()+1)%3];"
               "if(v){r.setAttribute('data-text',v)}else{r.removeAttribute('data-text')}"
               "try{if(v){localStorage.setItem('" + TEXT_KEY + "',v)}else{localStorage.removeItem('" + TEXT_KEY + "')}}"
               "catch(e){}label()});label()})()</script>")
THEME_CSS = """
.theme .night-label, :root[data-theme="dark"] .theme .day-label { display: inline-flex; align-items: center; gap: 0.35em; }
.theme .day-label, :root[data-theme="dark"] .theme .night-label { display: none; }
"""

# What the top bar links to, set by build() for this boot: the street map page (when on the drive) and the phone
# card (only while the hotspot runs), and Ask only when Kiwix books are there to ask.
_BAR = {"map": None, "phone": False, "ask": True}


def page(title, body, bar="", cls=""):
    """A whole page: the top bar (full width, outside <main>), then the body. cls: the body's class ("helpsheet" on
    the Help now page, for its one-sheet print layout)."""
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{html.escape(title)}</title>\n{ICON_LINKS}{HEAD_SCRIPT}\n<style>{CSS}{THEME_CSS}{PRINT_CSS}</style>\n</head>\n"
            + (f'<body class="{cls}">' if cls else "<body>") + f"\n{bar}\n<main>\n{body}\n</main>\n{THEME_SCRIPT + TEXT_SCRIPT if bar else ''}\n</body>\n</html>\n")


def file_url(path, content):
    rel = Path(path).relative_to(content).as_posix()
    return FILES_URL + quote(rel)


def kiwix_url(name):
    return f"{KIWIX_URL}viewer#{quote(name)}"


# Wikipedia books whose own start page is Kiwix's "User:The other Kiwix guy/Landing" open our start page instead:
# a search box for that book, a random article and a link to Kiwix's page (DEV 2026-12-16, usb512 VM check h;
# seen on the full English Wikipedia; the top 1M and Simple English books [GUESS] have the same page).
WIKI_START = ("wikipedia_en_all_", "wikipedia_en_top1m_", "wikipedia_en-simple_all_")


def wiki_start_file(name):
    return f"start-{name}.html"


def book_url(name):
    """The link that opens a book from our pages: Kiwix's viewer, or our start page for a WIKI_START book."""
    if name.startswith(WIKI_START):
        return "/" + quote(wiki_start_file(name))
    return kiwix_url(name)


def wiki_start_page(zim, info):
    """Our start page for a big Wikipedia book (WIKI_START)."""
    esc, name = html.escape, info["name"]
    title = info["title"] or pretty_name(zim)
    lead = " · ".join(x for x in (info["description"].rstrip("."), size_text(file_size(zim))) if x)
    body = [page_head(title, lead, "wikipedia", "c-blue"),
            f'<form class="search" action="{KIWIX_URL}search" method="get" role="search">'
            f'<input type="hidden" name="books.name" value="{esc(name)}">'
            f'<input type="search" id="wq" name="pattern" placeholder="Search {esc(title)} (for example: water purification)" '
            f'aria-label="Search {esc(title)}" autofocus>'
            '<button type="submit">Search</button></form>',
            '<ul class="list wikistart">'
            f'<li class="row"><span class="badge c-blue">{icon("star")}</span><span class="tt">'
            f'<a href="{KIWIX_URL}random?content={quote(name)}">Open a random article</a>'
            '<span class="desc">Something to read, picked by chance.</span></span></li>'
            f'<li class="row"><span class="badge c-blue">{icon("book")}</span><span class="tt">'
            f'<a href="{kiwix_url(name)}">Open the book\'s own start page</a>'
            '<span class="desc">The Kiwix start page, with links to the most read articles.</span></span></li></ul>',
            BACK]
    return page(title, "\n".join(body), topbar(here="wikipedia"))


def section_id(key):
    return f"s-{key}"


def topic_url(key):
    return f"/{key}.html"


BACK = f'<a class="back" href="{HOME}">&larr; Back to home</a>'


def topbar(search=True, here=None, home=False, status=""):
    """The bar at the top of every page of ours (DEV 2026-12-13, home page redesign; before that, DEV A1
    2026-12-10 idea 5: Back to home and search): the name (it links home), the drive status on the home page
    (laptops only), Home / Medical / Maps / Ask buttons, Phone while the hotspot runs, and the Day / Night button.
    Every page but home, search and ask (they have their own box) adds the search box under them. The bar stays
    at the top of the screen while the page scrolls."""
    esc = html.escape
    name_tag = "h1" if home else "span"
    brand = (f'<a class="brand" href="{HOME}"><span class="mark"><img src="/icon-96.png" alt=""></span><span>'
             f'<{name_tag} class="name">Emergency Info</{name_tag}>'
             '<span class="sub">No Internet needed. Everything here runs from the bootable USB flash drive.</span></span></a>')
    pill = (f'<span class="status" id="drive-status"><span class="dot"></span>{esc(status)}</span>'
            if status else "")
    links = [("home", HOME, "Home", ""), ("medical", topic_url("medical"), "Medical", "med"),
             ("maps", _BAR["map"] or topic_url("maps"), "Maps", "")]
    if _BAR["ask"]:
        links.append(("ask", "/ask.html", "Ask", ""))
    if _BAR["phone"]:
        links.append(("phone", "/phone.html", "Phone", ""))
    nav = []
    for key, url, label, extra in links:
        cls = " ".join(c for c in ("here" if key == here else "", extra.strip()) if c)
        attr = f' class="{cls}"' if cls else ""
        current = ' aria-current="page"' if key == here else ""
        nav.append(f'<a{attr} href="{url}"{current}>{icon(key, 18)}<span>{label}</span></a>')
    nav = "".join(nav)
    size = ('<button type="button" class="textsize js-only" id="textsize" aria-label="Text size">'
            '<span class="tsz" aria-hidden="true"><i>A</i><i>A</i><i>A</i></span><span>Text size</span></button>')
    theme = ('<button type="button" class="theme js-only" id="theme" aria-label="Switch Day / Night colours">'
             f'<span class="night-label">{icon("moon", 18)}Night</span>'
             f'<span class="day-label">{icon("sun", 18)}Day</span></button>')
    box = search_form(compact=True) if search else ""
    return (f'<header class="topbar"><div class="in">{brand}{pill}'
            f'<nav class="nav" aria-label="Main pages">{nav}{size}{theme}</nav>{box}</div></header>')


def topic_items(key, entry, content, books):
    """What a topic holds, in display order: [(kind, url or None, label, description)]."""
    items = []
    if key == "maps" and entry["map_page"]:
        items.append(("map", file_url(content / MAP_PAGE, content), "Street map",
                      "Find a town, street or hospital, and zoom in on the streets."))
    zims = [z for z in entry["zims"] if not Path(z).name.startswith(PDF_TEXT_PREFIX)]
    # (PDF text ZIMs are only for the search; the PDFs themselves are listed below.)
    zims.sort(key=lambda z: (float("inf"), 0, "") if not books.get(os.path.realpath(z)) else book_rank(
        key, books[os.path.realpath(z)], file_size(z), books[os.path.realpath(z)]["title"] or pretty_name(z)))
    known = [(books[os.path.realpath(z)]["title"] or pretty_name(z), books[os.path.realpath(z)]["description"],
              books[os.path.realpath(z)]["name"]) for z in zims if books.get(os.path.realpath(z))]
    labels = iter(distinct_labels(known, short=False))
    for zim in zims:
        info = books.get(os.path.realpath(zim))
        if info:
            items.append(("kiwix", book_url(info["name"]), next(labels), info["description"]))
        else:
            items.append(("broken", None, pretty_name(zim), "Could not be opened (the file may be damaged)."))
    for pdf in entry["pdfs"]:
        items.append(("pdf", file_url(pdf, content), pretty_name(pdf), ""))
    return items


def tile_target(key, items):
    """A tile opens the content itself when the topic holds just one thing, else the topic's list page
    (DEV A1 2026-12-04: tiles open the content directly, with a Back to home link on each page)."""
    usable = [i for i in items if i[1]]
    if len(usable) == 1 and len(items) == 1:
        return usable[0][1]
    return topic_url(key)


def count_text(items):
    books = sum(1 for i in items if i[0] == "kiwix")
    pdfs = sum(1 for i in items if i[0] == "pdf")
    parts = ["Street map"] if any(i[0] == "map" for i in items) else []
    if books:
        parts.append(f"{books} book" + ("" if books == 1 else "s"))
    if pdfs:
        parts.append(f"{pdfs} PDF guide" + ("" if pdfs == 1 else "s"))
    if len(parts) > 2:
        return ", ".join(parts[:-1]) + " and " + parts[-1]
    return " and ".join(parts)


def phone_address(address, ip=None):
    """What a phone's browser is told to open: the number first, because on DEV's phone the number opened and the
    name did not (2026-12-23). A browser set to its own "secure DNS" never asks this laptop for the name."""
    name = html.escape(address.rstrip("/"))
    return f"<b>http://{html.escape(ip)}</b> (or <b>{name}</b>)" if ip else f"<b>{name}</b>"


def phone_strip(ssid, address="http://info.lan/", ip=None):
    esc = html.escape
    return (f'<section class="phone" id="phone"><h2>Use this on your phone</h2><ol>'
            f"<li>Open the phone's <b>WiFi settings</b>.</li>"
            f"<li>Join <b>{esc(ssid)}</b>. There is no password.</li>"
            f"<li>Open the web browser and go to {phone_address(address, ip)}.</li></ol>"
            f'<p><a href="/phone.html">More help for phones</a></p></section>')


def browser_strip(address, ip=None):
    """Top of the home page, on a phone in its "Sign in to network" window only: the phones' nginx server says so
    (/phone-state, hotspot.sh); the laptop has no such address, so it stays hidden there. The button makes the
    phone's Internet check pass, so its own browser uses this WiFi and finds info.lan."""
    return ('<section class="phone" id="use-browser" hidden><h2>On a phone? Use your own web browser</h2>'
            "<p>Tap the button. This window closes, or shows <b>Done</b> for you to tap. Then open your web browser "
            f"and go to {phone_address(address, ip)}.</p>"
            '<p class="go"><a href="/use-browser">Use my web browser</a></p></section>'
            "<script>fetch('/phone-state',{cache:'no-store'}).then(function(r){return r.status===200?r.text():''})"
            ".then(function(t){if(t==='new')document.getElementById('use-browser').hidden=false})"
            ".catch(function(){})</script>")


def phone_online_page(address, ip=None):
    """phone-online.html: shown after "Use my web browser", if the phone's sign-in window stays open."""
    body = f"""{page_head("Your phone is ready", "Now use your own web browser.", "phone", "c-amber")}
<ol class="steps blue">
<li>If this window has a <b>Done</b> button, tap it. If not, go back to your phone's home screen.</li>
<li>Stay on this WiFi. If the phone says &ldquo;no Internet&rdquo;, choose <b>stay connected</b> or <b>use anyway</b>.</li>
<li>Open your web browser and go to {phone_address(address, ip)}.</li>
</ol>
{BACK}"""
    return page("Your phone is ready", body, topbar(here="phone"))


def search_form(value="", compact=False):
    """The search box: a plain form, so it works before the page's script has loaded. The compact one (in the
    top bar) has a shorter hint and its own id, so it never clashes with a page's main box."""
    box_id, hint = ("bar-q", "Search everything") if compact else ("q", "Search everything (for example: burn)")
    return ('<form class="search" action="/search.html" method="get" role="search">'
            f'<input type="search" id="{box_id}" name="q" placeholder="{hint}" '
            f'aria-label="Search everything" value="{html.escape(value)}">'
            '<button type="submit">Search</button></form>')


def ask_form(value="", box_id="ask-q"):
    """The "Ask a question" box: a plain form to ask.html (DEV A1 2026-12-08, docs/ai-assistant.md stage A)."""
    return ('<form class="search ask" action="/ask.html" method="get">'
            f'<input type="search" id="{box_id}" name="q" '
            'placeholder="Ask a question (for example: how do I clean a cut?)" '
            f'aria-label="Ask a question in your own words" value="{html.escape(value)}">'
            '<button type="submit">Ask</button></form>')


def load_ask_data(log=None):
    """ask-data.json (beside this file): filler words, plain words and emergency cards. {} if unreadable."""
    try:
        data = json.loads(ASK_DATA.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as err:
        if log:
            log(f"ask data not readable ({ASK_DATA}): {err}")
        return {}


def ask_page(content, found, books, log=None):
    """The "Ask a question" page. ask.js does the work in the browser; this page carries its data."""
    data = load_ask_data(log)
    medical_folder = next(f for k, f, *_ in SECTIONS if k == "medical")
    start = (start_here_items("medical", medical_folder, found["medical"], Path(content), books)
             if found["medical"]["present"] else [])
    payload = {
        "topics": search_topics(found, books),
        "stopWords": data.get("stopWords", []),
        "plainWords": data.get("plainWords", {}),
        "emergencies": data.get("emergencies", []),
        "medicalStart": [{"url": u, "label": label} for u, label, _desc in start],
    }
    text = json.dumps(payload, indent=1).replace("</", "<\\/")
    head = page_head("Ask a question", "Type a question in your own words. The answers are copied word for word "
                     "from the books on this drive, each with a link to the page it came from.", "ask", "c-purple")
    body = f"""{head}
<section class="hero" aria-label="Ask">{ask_form(box_id="q")}</section>
<p class="notice"><b>This is not a doctor.</b> It shows what the books on this drive say. Always read the page an
answer came from.</p>
<div id="emergency"></div>
<p id="status" aria-live="polite"></p>
<p id="meaning" hidden></p>
<div id="answers"></div>
<noscript><p class="missing">This page needs JavaScript, which is switched off in this browser.</p></noscript>
<script id="ask-data" type="application/json">
{text}
</script>
<script src="/ask.js"></script>
{BACK}"""
    return page("Ask a question", body, topbar(search=False, here="ask"))


MEDICINE_BOOK = "fda-drug-labels"     # the FDA medicine labels ZIM (content/drug_reference.py), name + date
MEDICINE_TOOLS = [                   # pages inside that ZIM (drug_reference.py writes them)
    ("", "Look up a medicine", "What a medicine is for, how much to take, and its warnings."),
    ("compare.html", "Compare two medicines", "Two medicine labels side by side."),
    ("check.html", "Check medicines together", "What the labels say about taking them together."),
]


def medicine_links(found, books):
    """Buttons into the FDA medicine labels book (DEV A1 2026-12-10, home page item 3): [(url, label, desc)].

    Empty when that book is not on the drive or kiwix-manage could not open it. The newest one wins when
    there are several (the file name ends in the export date)."""
    names = sorted(info["name"] for zim in found.get("medical", {}).get("zims", [])
                   if Path(zim).name.startswith(MEDICINE_BOOK)
                   for info in [books.get(os.path.realpath(zim))] if info)
    if not names:
        return []
    base = kiwix_url(names[-1])
    return [(base + ("/" + path if path else ""), label, desc) for path, label, desc in MEDICINE_TOOLS]


def emergency_id(card):
    return "e-" + "".join(ch if ch.isalnum() else "-" for ch in str(card.get("id", "")).lower())


def usable_cards(data):
    """The emergency cards from ask-data.json that have a title and steps, in the file's order."""
    return [c for c in data.get("emergencies", []) if isinstance(c, dict) and c.get("id") and c.get("title")
            and isinstance(c.get("steps"), list) and c["steps"]]


# An icon per emergency card (ask-data.json id); a card added later gets the warning sign.
CARD_ICONS = {"not-breathing": "lungs", "bleeding": "droplet", "choking": "choking", "chest-pain": "heart",
              "stroke": "brain", "poisoning": "skull", "allergic": "alert", "burn": "flame", "seizure": "bolt"}


def help_now(cards, medicines=(), title="Help now",
             note="First steps for emergencies. Call 911 (112 in Portugal) if any phone works."):
    """The red "Help now" box at the top of the Medical page (DEV A1 2026-12-13, after his UI concept; on the home
    page until then): one red button per emergency card (all of them, in ask-data.json's order; DEV A1
    2026-12-10), opening its card on help.html, and the medicine buttons when given. Each button has the card's
    icon, its short label, and under it the card's full title when that says more (laptops only)."""
    esc = html.escape
    if not cards and not medicines:
        return ""
    out = [f'<section class="helpnow" id="help-now"><div class="medhead"><h2>{icon("alert", 22)}{esc(title)}</h2>'
           + (f"<p>{esc(note)}</p>" if note else "") + "</div>"]
    if cards:
        buttons = []
        for c in cards:
            label = str(c.get("button") or c["title"])
            sub = str(c["title"]) if str(c["title"]).lower() != label.lower() else ""
            buttons.append(f'<a href="/help.html#{emergency_id(c)}"><span class="hi">'
                           f'{icon(CARD_ICONS.get(str(c["id"]), "alert"), 22)}</span><span class="bt">'
                           f'<b>{esc(label)}</b>' + (f"<small>{esc(sub)}</small>" if sub else "") + "</span></a>")
        out.append('<div class="buttons">' + "".join(buttons) + "</div>")
    if medicines:
        out.append('<p class="meds">' + " ".join(f'<a href="{url}">{icon("pill", 18)}{esc(label)}</a>'
                                                for url, label, _d in medicines) + "</p>")
    out.append("</section>")
    return "\n".join(out)


def medical_banner(summary):
    """The home page's red Medical help banner (DEV 2026-12-13, UI concept): one line on what is there and a big
    "Open Medical help" button. The Help now buttons are on the Medical page (DEV A1 2026-12-13)."""
    esc = html.escape
    return (f'<section class="helpnow medbanner" id="medical-help"><div class="medhead"><div>'
            f'<h2>{icon("medical", 22)}Medical help</h2><p>{esc(summary)}</p></div>'
            f'<a class="cta" href="{topic_url("medical")}">Open Medical help{icon("chevron", 18)}</a>'
            "</div></section>")


# One line on the Help now page (DEV A1 2026-12-16): the browser stays a normal window, full screen is one key away.
FULL_SCREEN_TIP = ('<p class="fstip">On the laptop: press <kbd>F11</kbd> for full screen, and <kbd>F11</kbd> again '
                   "to go back.</p>")


def help_page(cards, books, medical_start):
    """help.html: every emergency card, plain HTML (works with scripts off, prints well). Second pass (DEV A1
    2026-12-13): the Help now buttons on top jump to each card; each card has its icon and numbered steps."""
    esc = html.escape
    parts = [page_head("Help now", "First steps only. Then read more in the books on this drive.", "alert", "c-red"),
             f'<p class="call">{icon("phone", 22)}<b>Call 911 (112 in Portugal) if any phone works.</b></p>',
             # The second region (DEV A1 2026-12-16): Portugal's numbers, checked 2026-12-16.
             f'<p class="call portugal">{icon("phone", 22)}<span><b>In Portugal:</b> emergency 112 &middot; '
             'health advice line SNS 24: 808 24 24 24 &middot; poison line (CIAV): 800 250 250</span></p>']
    if cards:   # all the cards on one sheet, to keep by the phone (DEV A1 2026-12-13, PRINT_CSS)
        parts.append('<p class="printit js-only"><button type="button" onclick="window.print()">'
                     f'{icon("doc", 18)}Print these cards (one sheet)</button></p>')
    if not cards:
        parts.append('<p class="missing">No emergency cards on this system.</p>')
    else:
        parts.append(help_now(cards, title="What happened?", note=""))   # each button jumps to its card below
    for card in cards:
        steps = "".join(f"<li>{esc(str(step))}</li>" for step in card["steps"])
        links = []
        if books and card.get("search"):
            links.append(f'<a href="/ask.html?q={quote(str(card["search"]))}">'
                         f'Read about {esc(str(card["search"]))} in the books</a>')
        links += [f'<a href="{url}">{esc(label)}</a>' for url, label, _d in medical_start[:2]]
        more = f'<p class="read">{" &middot; ".join(links)}</p>' if links else ""
        ico = icon(CARD_ICONS.get(str(card["id"]), "alert"), 24)
        parts.append(f'<section class="emergency" id="{emergency_id(card)}"><h2>{esc(str(card["title"]))}</h2>'
                     f'<span class="eico" aria-hidden="true">{ico}</span>'
                     f'<ol class="steps">{steps}</ol>{more}<p class="top"><a href="/help.html#help-now">Back to the list</a></p>'
                     "</section>")
    parts.append(FULL_SCREEN_TIP)
    parts.append(BACK)
    return page("Help now", "\n".join(parts), topbar(here="medical"), cls="helpsheet")


def search_topics(found, books):
    """The books to search per topic, in priority order, for search.js.

    [{"key", "title", "books": [{"name", "title", "lang", "pdfText"}]}]. Only books kiwix-manage accepted
    (in library.xml) are listed, because kiwix-serve knows only those. A topic's PDF text ZIM comes
    first in its list, so its results are not pushed below the big books (the order is kept by search.js
    within one language).
    """
    topics = []
    for key, _folder, title, _blurb in SECTIONS:
        listed = []
        for zim in found[key]["zims"]:
            info = books.get(os.path.realpath(zim))
            if not info:
                continue
            listed.append({"name": info["name"], "title": info["title"] or pretty_name(zim),
                           "kiwixTitle": info.get("kiwix_title", ""),
                           "lang": info.get("language", ""),
                           "pdfText": Path(zim).name.startswith(PDF_TEXT_PREFIX)})
        listed.sort(key=lambda b: not b["pdfText"])
        topics.append({"key": key, "title": title, "books": listed})
    return topics


def search_page(found, books):
    # The street map has its own place-name search (02-maps/search/): the results page links to it.
    map_page = FILES_URL + MAP_PAGE if found.get("maps", {}).get("map_page") else None
    data = json.dumps({"topics": search_topics(found, books), "mapPage": map_page}, indent=1)
    # "</" inside the JSON would end the script element early; JSON allows "<\/" for it.
    data = data.replace("</", "<\\/")
    head = page_head("Search", "Every book and PDF guide on this drive, by topic.", "filter", "c-blue")
    ask = (f'<p class="alt"><a href="/ask.html">{icon("ask", 18)}Ask a question in your own words instead</a></p>'
           if books else "")
    body = f"""{head}
<section class="hero" aria-label="Search">{search_form()}{ask}</section>
<div id="results" aria-live="polite"></div>
<noscript><p class="missing">The search needs JavaScript, which is switched off in this browser.</p></noscript>
<script id="books" type="application/json">
{data}
</script>
<script src="/search.js"></script>
{BACK}"""
    return page("Search", body, topbar(search=False))


# The home page's cards (DEV 2026-12-13, home page redesign): one per topic, in priority order.
TOPIC_LOOK = {"medical": ("medical", "c-red"), "maps": ("maps", "c-green"), "repair": ("repair", "c-amber"),
              "food": ("food", "c-green"), "wikipedia": ("wikipedia", "c-blue")}

# "Wikis and collections" (DEV TODO.md: the landing page groups all the wikis together, each with its logo, and
# Stack Exchange with all its sites): every Kiwix book on the drive, by the name kiwix-serve gives it (the file
# name without .zim), whatever topic folder it is in. The first group that matches wins; the rest are "Websites
# and guides". (key, title, what, icon, colour, name prefixes, words anywhere in the name)
COLLECTIONS = [
    ("wikis", "Wikis", "Wikipedia, its sister wikis and other wikis.", "wikipedia", "c-blue",
     ("wikipedia_", "wiktionary_", "wikisource_", "wikivoyage_", "wikibooks_", "wikiquote_", "wikispecies_",
      "wikinews_", "wikiversity_", "wikihow_", "wikiciv_", "wikivet", "wikem", "vikidia_", "appropedia_",
      "energypedia_", "librepathology_"), ()),
    ("stackexchange", "Stack Exchange", "Questions and answers from people who know the subject.", "ask",
     "c-purple", ("stackoverflow.com_", "superuser.com_", "askubuntu.com_", "serverfault.com_", "mathoverflow.net_"),
     (".stackexchange.com_",)),
    ("gutenberg", "Project Gutenberg", "Free classic books, by subject.", "book", "c-amber", ("gutenberg_",), ()),
    ("learning", "Lessons and videos", "Khan Academy, TED, textbooks, science activities and how-to videos.",
     "video", "c-red",
     ("khanacademy_", "ted_", "crashcourse_", "phet_", "libretexts.org_", "prunelle_", "booksdash_",
      "canadian-prepper_", "urban-prepper_", "s2underground_", "lrnselfreliance_"), ()),
    ("other", "Websites and guides", "Whole websites and guide libraries saved for reading offline.", "site",
     "c-green", ("",), ()),
]
SHOW_BOOKS = 8         # books listed on a collection card before "Show all"

# The Kids tile and page (TODO later idea, 2026-12-15): the children's books (usb512 and usb1tb) live in
# 05-wikipedia/ with everything else (DEV 2026-12-08: no new top-level folder), so the home page gathers them by
# the name kiwix-serve gives each book, like COLLECTIONS. They stay in the Wikipedia list and the collections too.
# Gutenberg "Fiction and children's books" is left out on purpose (mostly fiction for adults) **[GUESS]**.
# (key, heading on the Kids page, name prefixes)
KIDS_GROUPS = [
    ("read", "Read and look things up", ("vikidia_", "booksdash_", "prunelle_")),
    ("lessons", "Lessons and videos", ("khanacademy_", "ted_mul_kids_", "ted_mul_ted-ed_")),
    ("science", "Science and school books", ("phet_", "libretexts.org_en_k12_")),
]
KIDS_TITLE = "Kids"
KIDS_NEED = "Learn, read and play (for children)"
KIDS_BLURB = "Encyclopedia, picture books, lessons, videos and science activities for children."
KIDS_LOOK = ("kids", "c-purple")


def size_text(size):
    """Decimal sizes, like the USB label and the manifest: 2.1 GB, 140 GB, 45 MB."""
    if size >= 100e9:
        return f"{size / 1e9:.0f} GB"
    if size >= 1e9:
        return f"{size / 1e9:.1f} GB"
    return f"{max(1, round(size / 1e6))} MB"


def file_size(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


def collection_of(name):
    low = name.lower()
    for key, _t, _w, _i, _c, prefixes, words in COLLECTIONS:
        if any(low.startswith(p) for p in prefixes) or any(w in low for w in words):
            return key
    return "other"


def collections(found, books, browse=False):
    """[(key, title, what, icon, colour, [(url, title, logo url, letter, size)], total size)], only groups with
    books. Wikis are listed biggest first (Wikipedia on top); the others by title. browse: the drive has Browse
    Wikisource, which gets its own line right under the Wikisource book (DEV VM check 2026-12-16: it was only
    on the Wikipedia page, hard to find again)."""
    groups = {key: [] for key, *_ in COLLECTIONS}
    for key, *_ in SECTIONS:
        for zim in found[key]["zims"]:
            info = books.get(os.path.realpath(zim))
            if not info or Path(zim).name.startswith(PDF_TEXT_PREFIX):
                continue
            groups[collection_of(info["name"])].append((zim, info))
    out = []
    for key, title, what, ico, colour, _p, _w in COLLECTIONS:
        if not groups[key]:
            continue
        # Books in one card that share a title (every Project Gutenberg ZIM) are named by their subject.
        labels = distinct_labels([(info["title"] or pretty_name(zim), info["description"], info["name"])
                                  for zim, info in groups[key]])
        listed = []
        for (zim, info), label in zip(groups[key], labels):
            if key == "gutenberg":         # the card's heading already says Project Gutenberg: "Medicine"
                label = label.removesuffix(GUTENBERG_SUFFIX)
            logo = f"{KIWIX_URL}catalog/v2/illustration/{quote(info['id'])}?size=48" if info.get("id") else ""
            if own_icon(info):
                logo = "icon:" + own_icon(info)
            letter = next((ch for ch in label if ch.isalnum()), "?").upper()
            listed.append((book_url(info["name"]), label, logo, letter, file_size(zim)))
        if key == "wikis":
            listed.sort(key=lambda b: (-b[4], b[1].lower()))
            ws = next((i for i, b in enumerate(listed) if b[0].startswith(kiwix_url(WIKISOURCE_PREFIX))), None)
            if browse and ws is not None:
                listed.insert(ws + 1, ("/wikisource.html", BROWSE_LINE, "", "", 0, "extra"))
        else:
            listed.sort(key=lambda b: b[1].lower())
        out.append((key, title, what, ico, colour, listed, sum(b[4] for b in listed)))
    return out


def book_row(url, title, logo, letter):
    """One book on a collection card: its logo from kiwix-serve (the book's own 48x48 picture), over its first
    letter, which shows when the book has no picture."""
    esc = html.escape
    img = f'<img src="{logo}" alt="" loading="lazy" onerror="this.remove()">' if logo else ""
    cls = "logo"
    if not logo and not letter:      # a page of ours, not a book (Browse Wikisource): a book icon
        img = icon("book", 18)
    elif logo.startswith("icon:"):   # our own icon instead of Kiwix's picture (OWN_ICONS)
        img, letter, cls = icon(logo[5:], 18), "", "logo own"
    return (f'<li><a href="{url}"><span class="{cls}" data-l="{esc(letter)}">{img}</span>'
            f"<span>{esc(title)}</span></a></li>")


def collection_card(key, title, what, ico, colour, listed, total):
    esc = html.escape
    books_n = sum(1 for b in listed if len(b) == 5)      # not the Browse Wikisource line
    count = f"{books_n} book" + ("" if books_n == 1 else "s")
    rows = [book_row(*b[:4]) for b in listed]
    more = ""
    if len(rows) > SHOW_BOOKS:
        more = (f'<details><summary>Show all {len(rows)}</summary><ul class="books">'
                + "".join(rows[SHOW_BOOKS:]) + "</ul></details>")
        rows = rows[:SHOW_BOOKS]
    return (f'<section class="card" id="k-{key}"><div class="top"><span class="badge {colour}">{icon(ico)}</span>'
            f'<span class="titles"><span class="name">{esc(title)}</span><span class="count">{count}</span></span>'
            f'<span class="size">{size_text(total)}</span></div><span class="what">{esc(what)}</span>'
            f'<ul class="books">{"".join(rows)}</ul>{more}</section>')


def highlights(key, folder, entry, content, books, items):
    """Up to three names on a topic card: the topic's "Start here" picks first, then its biggest books."""
    names = [label for _u, label, _d in start_here_items(key, folder, entry, content, books)]
    names += [i[2] for i in items if i[0] == "map"]
    zims = sorted((z for z in entry["zims"] if not Path(z).name.startswith(PDF_TEXT_PREFIX)
                   and books.get(os.path.realpath(z))), key=lambda z: -file_size(z))
    names += [books[os.path.realpath(z)]["title"] or pretty_name(z) for z in zims]
    if entry["pdfs"]:
        names.append(count_text([i for i in items if i[0] == "pdf"]))
    seen, out = set(), []
    for name in names:
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out[:3]


HOME_VIEW_KEY = "emergency-info-home-view"
# The two views of the home page's cards (DEV 2026-12-13): with scripts on, the buttons show one at a time
# (the choice is kept in this browser); with scripts off, both lists show, one under the other.
# The compact "Encyclopedia and wikis" card (DEV A1 2026-12-13) is a link with data-view="collection": it opens the
# Wikis and collections view like the second button (and with scripts off, jumps down to that list).
HOME_VIEW_SCRIPT = ("<script>(function(){var t=document.querySelectorAll('.segmented button');if(!t.length)return;"
                    "function show(v){for(var i=0;i<t.length;i++){var on=t[i].getAttribute('data-view')===v;"
                    "t[i].setAttribute('aria-selected',on?'true':'false');"
                    "document.getElementById(t[i].getAttribute('aria-controls')).hidden=!on}}"
                    "function pick(v){show(v);try{localStorage.setItem('" + HOME_VIEW_KEY + "',v)}catch(e){}}"
                    "for(var i=0;i<t.length;i++){t[i].addEventListener('click',function(){pick(this.getAttribute("
                    "'data-view'))})}"
                    "var a=document.querySelectorAll('a[data-view]');for(var j=0;j<a.length;j++){a[j].addEventListener("
                    "'click',function(e){e.preventDefault();pick(this.getAttribute('data-view'));"
                    "var w=document.querySelector('.switch'),h=document.querySelector('.topbar');"
                    "window.scrollTo(0,w.getBoundingClientRect().top+window.pageYOffset-(h?h.offsetHeight:0)-8);"
                    "t[1].focus({preventScroll:true})})}"
                    "var v='topic';try{v=localStorage.getItem('" + HOME_VIEW_KEY + "')||'topic'}catch(e){}"
                    "if(location.hash==='#by-collection')v='collection';"
                    "show(v==='collection'?'collection':'topic')})()</script>")
WIKI_CARD = "Encyclopedia and wikis"   # the compact card's name on the home page (DEV A1 2026-12-13)


def kids_books(found, books):
    """The children's books on this drive, grouped for the Kids page: [(heading, [(zim, info, label)])], only
    groups with books, books by title within a group. Damaged ones (no library entry) are left out."""
    groups = {key: [] for key, _h, _p in KIDS_GROUPS}
    for key, *_ in SECTIONS:
        for zim in found[key]["zims"]:
            info = books.get(os.path.realpath(zim))
            if not info or Path(zim).name.startswith(PDF_TEXT_PREFIX):
                continue
            low = info["name"].lower()
            group = next((g for g, _h, prefixes in KIDS_GROUPS if any(low.startswith(p) for p in prefixes)), None)
            if group:
                groups[group].append((zim, info))
    out = []
    for key, heading, _p in KIDS_GROUPS:
        if not groups[key]:
            continue
        labels = distinct_labels([(info["title"] or pretty_name(zim), info["description"], info["name"])
                                  for zim, info in groups[key]], short=False)
        listed = sorted(((zim, info, label) for (zim, info), label in zip(groups[key], labels)),
                        key=lambda b: b[2].lower())
        out.append((heading, listed))
    return out


def kids_card(kids):
    """The Kids card on the home page (a compact card like "Encyclopedia and wikis"): it opens the Kids page, or
    the book itself when there is only one."""
    esc = html.escape
    listed = [b for _h, group in kids for b in group]
    target = kiwix_url(listed[0][1]["name"]) if len(listed) == 1 else "/kids.html"
    count = f"{len(listed)} book" + ("" if len(listed) == 1 else "s")
    ico, colour = KIDS_LOOK
    return (f'<a class="card compact" id="s-kids" href="{target}">'
            f'<span class="badge {colour}">{icon(ico)}</span><span class="titles"><span class="name">'
            f'{esc(KIDS_TITLE)}</span><span class="need">{esc(KIDS_NEED)}</span>'
            f'<span class="count">{esc(count)}</span></span><span class="go">{icon("chevron", 22)}</span></a>')


def kids_page(found, books):
    """The Kids page: every children's book on the drive, grouped (KIDS_GROUPS), each row with its logo, the
    book's own description and size, and the filter box like a topic page. A line on top sends a sick or hurt
    child's family to the Medical page."""
    esc = html.escape
    kids = kids_books(found, books)
    nbooks = sum(len(g) for _h, g in kids)
    total = sum(file_size(zim) for _h, g in kids for zim, _i, _l in g)
    lead = [KIDS_BLURB.rstrip(".")]
    if nbooks:
        lead += [size_text(total), f"{nbooks} book" + ("" if nbooks == 1 else "s")]
    ico, colour = KIDS_LOOK
    parts = [page_head(KIDS_TITLE, " · ".join(lead), ico, colour, filter_box=nbooks > 1)]
    if found["medical"]["present"]:
        parts.append(f'<p class="kidsmed"><a href="{topic_url("medical")}">{icon("medical", 18)}'
                     "A child is hurt or sick? Open Medical help</a></p>")
    for heading, group in kids:
        lis = []
        for zim, info, label in group:
            desc = info["description"]
            d = f'<span class="desc">{esc(desc)}</span>' if desc and desc.lower() != label.lower() else ""
            lis.append(f'<li class="row" data-kind="book">{book_logo(info, label)}<span class="tt">'
                       f'<a href="{book_url(info["name"])}">{esc(label)}</a>{d}</span><span class="end">'
                       f'{kind_tag("book", file_size(zim))}</span></li>')
        parts.append(f'<section class="fgroup"><h2 class="part">{esc(heading)}</h2><ul class="list">'
                     + "\n".join(lis) + "</ul></section>")
    if not nbooks:
        parts.append('<p class="missing">Not on this drive. The children\'s books come on the 512 GB and 1 TB '
                     "drives.</p>")
    elif nbooks > 1:
        parts.append(NOMATCH)
        parts.append(FILTER_SCRIPT)
    parts.append(BACK)
    return page(KIDS_TITLE, "\n".join(parts), topbar())


def wikisource_browse(content, found, books):
    """(data URL, Wikisource book info) when the drive has the Browse Wikisource lists and the Wikisource book
    opens in Kiwix, else None."""
    folder = next(f for k, f, *_ in SECTIONS if k == "wikipedia")
    data = next((Path(content) / folder / WIKISOURCE_DIR / n for n in WIKISOURCE_FILES
                 if (Path(content) / folder / WIKISOURCE_DIR / n).is_file()), None)
    if data is None:
        return None
    for zim in sorted(found["wikipedia"]["zims"], reverse=True):
        info = books.get(os.path.realpath(zim))
        if info and info["name"].startswith(WIKISOURCE_PREFIX):
            return file_url(data, content), info
    return None


def wikisource_row(browse):
    """The row under Wikisource on the Wikipedia page that opens Browse Wikisource."""
    return (f'<li class="row" data-kind="book" data-find="wikisource authors works poems"><span class="badge c-blue">'
            f'{icon("book")}</span><span class="tt"><a href="/wikisource.html">{html.escape(WIKISOURCE_TITLE)}</a>'
            f'<span class="desc">{html.escape(WIKISOURCE_LEAD)}, in the Wikisource book.</span></span></li>')


def wikisource_page(content, found, books):
    """Browse Wikisource: the page shell; wikisource.js draws the lists from the JSON file on the drive."""
    browse = wikisource_browse(content, found, books)
    head = page_head(WIKISOURCE_TITLE, WIKISOURCE_LEAD + ".", "book", "c-blue", filter_box=bool(browse))
    if not browse:
        body = (f'{head}\n<p class="missing">Not on this drive. Open Wikisource itself from the '
                f'<a href="{topic_url("wikipedia")}">Wikipedia page</a>.</p>\n{BACK}')
        return page(WIKISOURCE_TITLE, body, topbar(here="wikipedia"))
    url, info = browse
    data = json.dumps({"data": url, "book": info["name"]}).replace("</", "<\\/")
    body = f"""{head}
<p class="crumbs" id="ws-here" hidden><a href="/wikisource.html">{icon("back", 16)}{html.escape(WIKISOURCE_TITLE)}</a> / <span></span></p>
<div id="ws" aria-live="polite"><p>Loading the lists...</p></div>
{NOMATCH}
<noscript><p class="missing">This page needs JavaScript, which is switched off in this browser.</p></noscript>
<script id="ws-config" type="application/json">{data}</script>
<script src="/wikisource.js"></script>
{BACK}"""
    return page(WIKISOURCE_TITLE, body, topbar(here="wikipedia"))


def drive_status(found, books):
    """The status line in the home page's top bar (laptops): "98 books · 412 PDF guides · 184 GB"."""
    nbooks = sum(1 for key, *_ in SECTIONS for z in found[key]["zims"]
                 if books.get(os.path.realpath(z)) and not Path(z).name.startswith(PDF_TEXT_PREFIX))
    npdfs = sum(len(found[key]["pdfs"]) for key, *_ in SECTIONS)
    total = sum(found[key].get("bytes", 0) for key, *_ in SECTIONS)
    if not total:
        return ""
    parts = []
    if nbooks:
        parts.append(f"{nbooks} book" + ("" if nbooks == 1 else "s"))
    if npdfs:
        parts.append(f"{npdfs} PDF guide" + ("" if npdfs == 1 else "s"))
    parts.append(size_text(total))
    return " · ".join(parts)


# Phase 3: why phones cannot connect, by hotspot.sh's /run/emergency-info/hotspot-status (DEV A5 2026-12-15). Shown
# on the home page only then; the laptop is the only screen that sees it, since no phone can connect.
ADAPTER_HINT = ("A USB WiFi adapter that can make a hotspot (\"AP mode\") may fix this: plug one in and restart "
                "the laptop.")
HOTSPOT_PROBLEMS = {
    "no-wifi": "this laptop has no WiFi that works here. " + ADAPTER_HINT,
    "no-ap": "this laptop's WiFi cannot make a hotspot. " + ADAPTER_HINT,
    "failed": ("the WiFi hotspot did not start. Restart the laptop to try again. If it fails again, a USB WiFi "
               "adapter that can make a hotspot (\"AP mode\") may help."),
}


def hotspot_notice(problem):
    """The yellow box on the home page when the hotspot could not start (no-wifi, no-ap or failed)."""
    why = HOTSPOT_PROBLEMS.get(problem)
    if not why:
        return ""
    return (f'<p class="hotspotwarn" id="hotspot-problem" data-status="{html.escape(problem)}"><b>Phones cannot '
            f"connect to this laptop:</b> {html.escape(why)} Everything else here works as usual.</p>")


def home_page(content, found, books, hotspot_ssid=None, hotspot_address="http://info.lan/", cards=(),
              hotspot_problem=None, hotspot_ip=None):
    """The home page (DEV 2026-12-13 redesign, after DEV's UI concept): top bar; the red Medical help banner
    (its Help now buttons are on the Medical page, DEV A1 2026-12-13); one search box with "Search everything" and "Ask a question"; then the topic
    cards, or (second button) the books grouped as Wikis, Stack Exchange, Gutenberg, lessons and websites."""
    esc = html.escape
    content = Path(content)
    parts = []
    if not any(found[key]["present"] for key, *_ in SECTIONS):
        parts.append('<p class="nodrive" id="no-drive"><b>The information drive was not found.</b> Shut down '
                     "this laptop, check that the USB drive is pushed in all the way, and start it again.</p>")
    if hotspot_problem and not hotspot_ssid:
        parts.append(hotspot_notice(hotspot_problem))
    if hotspot_ssid:
        parts.append(browser_strip(hotspot_address, hotspot_ip))
    med = found["medical"]
    items = topic_items("medical", med, content, books) if med["present"] else []
    if cards or items:
        summary = "Help now for emergencies, first aid, illness, medicines, pregnancy and children"
        parts.append(medical_banner(summary + (": " + count_text(items) if items else ".")))
    mapline = ""
    if found["maps"]["map_page"]:
        mapline = (f'<p class="mapbutton"><a href="{file_url(content / MAP_PAGE, content)}">'
                   f'{icon("maps", 18)}Street map: find a town, street or hospital</a></p>')
    if not books and mapline:
        parts.append(mapline)      # no box to search with, but the street map has its own search
    if books:
        parts.append('<section class="hero" aria-label="Search and ask">'
                     '<form class="search" action="/search.html" method="get" role="search">'
                     '<input type="search" id="q" name="q" placeholder="Search or ask: how do I clean a cut?" aria-label="Search everything, or ask a question">'
                     '<button type="submit">Search everything</button>'
                     '<button type="submit" class="second" formaction="/ask.html">Ask a question</button>'
                     f"</form>{mapline}</section>")
    # Topics with nothing on this drive share one short line under the cards instead of empty cards
    # (DEV A1 2026-12-10, home page item 7).
    groups = collections(found, books, browse=bool(wikisource_browse(content, found, books)))
    cards_html, missing = [], []
    for key, folder, title, blurb in SECTIONS:
        entry = found[key]
        items = topic_items(key, entry, content, books) if entry["present"] else []
        if not items:
            missing.append(f'<span id="{section_id(key)}">{esc(title)}</span>')
            continue
        ico, colour = TOPIC_LOOK[key]
        need = f'<span class="need">{esc(NEEDS[key])}</span>'
        if key == "wikipedia":
            # One compact card instead of a big Wikipedia card (DEV A1 2026-12-13): it opens the Wikis and
            # collections view, which lists every book on the drive by kind, Wikipedia first.
            if groups:
                nbooks = sum(len(g[5]) for g in groups)
                target, view = "/#by-collection", ' data-view="collection"'
                count = (f"{nbooks} book" + ("" if nbooks == 1 else "s") + f" in {len(groups)} collection"
                         + ("" if len(groups) == 1 else "s"))
            else:
                target, view, count = tile_target(key, items), "", count_text(items)
            cards_html.append(
                f'<a class="card compact" id="{section_id(key)}" href="{target}"{view}>'
                f'<span class="badge {colour}">{icon(ico)}</span><span class="titles"><span class="name">'
                f'{esc(WIKI_CARD)}</span>{need}<span class="count">{esc(count)}</span></span>'
                f'<span class="go">{icon("chevron", 22)}</span></a>')
            continue
        # Medical always opens its page: the Help now buttons are there (DEV A1 2026-12-13).
        target = topic_url(key) if key == "medical" else tile_target(key, items)
        hl = highlights(key, folder, entry, content, books, items)
        hl_html = ('<ul class="hl">' + "".join(f"<li>{esc(h)}</li>" for h in hl) + "</ul>") if hl else ""
        size = f'<span class="size">{size_text(entry["bytes"])}</span>' if entry.get("bytes") else ""
        cards_html.append(
            f'<a class="card" id="{section_id(key)}" href="{target}"><span class="top">'
            f'<span class="badge {colour}">{icon(ico)}</span><span class="titles"><span class="name">{esc(title)}'
            f'</span>{need}<span class="count">{esc(count_text(items))}</span></span>{size}</span>'
            f'<span class="what">{esc(blurb)}</span>{hl_html}</a>')
    kids = kids_books(found, books)
    if kids:
        cards_html.append(kids_card(kids))    # last: kids' books come after the five topics (content priority)
    if cards_html:
        if groups:
            parts.append('<div class="switch"><div class="segmented js-only" role="tablist" '
                         'aria-label="Show the books">'
                         '<button type="button" role="tab" data-view="topic" aria-controls="by-topic" '
                         'aria-selected="true">By topic</button>'
                         '<button type="button" role="tab" data-view="collection" aria-controls="by-collection" '
                         'aria-selected="false">Wikis and collections</button></div></div>')
        parts.append('<section class="panel" id="by-topic"><h2 class="part">By topic</h2>'
                     '<div class="cards">' + "\n".join(cards_html) + "</div></section>")
    if groups:
        parts.append('<section class="panel" id="by-collection"><h2 class="part">Wikis and collections</h2>'
                     '<div class="cards">' + "\n".join(collection_card(*g) for g in groups) + "</div>"
                     + (f'<p class="alllist"><a href="{topic_url("wikipedia")}">{icon("book", 18)}{esc(WIKI_CARD)}: '
                        "one list with sizes</a></p>" if found["wikipedia"]["present"] else "")
                     + "</section>")
    if missing:
        parts.append('<p class="notondrive">Not on this drive: ' + ", ".join(missing) + ".</p>")
    if hotspot_ssid:
        parts.append(phone_strip(hotspot_ssid, hotspot_address, hotspot_ip))
    # PERMISSIONS.txt (stage.py link) lists what may not be shared outside the household (DEV 2026-12-06).
    permissions = (f' &middot; <a href="{FILES_URL}{PERMISSIONS}">About permissions</a>'
                   if (content / PERMISSIONS).is_file() else "")
    parts.append(start_here_link(content))
    parts.append(f'<footer><p><a href="{FILES_URL}">Every file on the drive</a> &middot; '
                 f'<a href="/pdfs.html">All PDF guides</a>{permissions}</p>'
                 f"<p>Page made {esc(time.strftime('%Y-%m-%d %H:%M'))} from what is on this drive.</p>"
                 "</footer>")
    if cards_html and groups:
        parts.append(HOME_VIEW_SCRIPT)
    return page("Emergency Info", "\n".join(parts),
                topbar(search=False, here="home", home=True, status=drive_status(found, books)))


# The filter box on the topic pages (DEV A1 2026-12-13, second pass): typing hides the rows whose name and
# description do not have every word typed; the buttons show only books or only PDFs. Headings whose rows are all
# hidden hide too. Without scripts the box is not shown and every row is listed.
FILTER_SCRIPT = ("<script>(function(){var box=document.getElementById('filter');if(!box)return;"
                 "var pills=document.querySelectorAll('.pills button'),kind='all',none=document.getElementById('nomatch');"
                 "function run(){var words=box.value.toLowerCase().split(/\\s+/).filter(Boolean),shown=0;"
                 "var rows=document.querySelectorAll('[data-kind]');for(var i=0;i<rows.length;i++){var r=rows[i],"
                 "t=(r.textContent+' '+(r.getAttribute('data-find')||'')).toLowerCase(),ok=kind==='all'||r.getAttribute('data-kind')===kind;"
                 "for(var j=0;ok&&j<words.length;j++){if(t.indexOf(words[j])<0)ok=false}r.hidden=!ok;if(ok)shown++}"
                 "var groups=document.querySelectorAll('.fgroup');for(var k=groups.length-1;k>=0;k--){"
                 "groups[k].hidden=!groups[k].querySelector('[data-kind]:not([hidden])')}"
                 "var folds=document.querySelectorAll('details.fold');for(var f=0;f<folds.length;f++){var d=folds[f];"
                 "if(words.length&&!d.open&&d.querySelector('[data-kind]:not([hidden])')){d.open=true;"
                 "d.setAttribute('data-auto','1')}else if(!words.length&&d.getAttribute('data-auto')){d.open=false;"
                 "d.removeAttribute('data-auto')}}"
                 "if(none)none.hidden=shown>0;var l=document.getElementById('nomatch-q');"
                 "if(l)l.href='/search.html?q='+encodeURIComponent(box.value)}"
                 "box.addEventListener('input',run);for(var i=0;i<pills.length;i++){pills[i].addEventListener('click',"
                 "function(){kind=this.getAttribute('data-show');for(var j=0;j<pills.length;j++){pills[j]."
                 "setAttribute('aria-pressed',pills[j]===this?'true':'false')}run()})}run()})()</script>")


def kind_tag(kind, size=0, count=0):
    """The small label on a row: "PDF · 13 MB", "Book · 1.9 GB", "12 PDFs · 230 MB"."""
    words = {"pdf": "PDF", "book": "Book", "folder": f"{count} PDF" + ("" if count == 1 else "s"),
             "tool": "Tool", "map": "Map"}[kind]
    return f'<span class="tag t-{kind}">{words}' + (f" · {size_text(size)}" if size else "") + "</span>"


def book_logo(info, title):
    if own_icon(info):
        return f'<span class="logo own" data-l="">{icon(own_icon(info), 22)}</span>'
    letter = next((ch for ch in title if ch.isalnum()), "?").upper()
    img = ""
    if info and info.get("id"):
        img = (f'<img src="{KIWIX_URL}catalog/v2/illustration/{quote(info["id"])}?size=48" alt="" loading="lazy" '
               'onerror="this.remove()">')
    return f'<span class="logo" data-l="{html.escape(letter)}">{img}</span>'


def page_head(title, lead, ico, colour, filter_box=False, pills=False):
    """The top of a page in the second pass (DEV A1 2026-12-13): "Home / <title>", the page's icon and title with
    one line under it, and (scripts on) the filter box, with All / Books / PDF guides buttons when asked."""
    esc = html.escape
    out = [f'<nav class="crumbs" aria-label="You are here"><a href="{HOME}">{icon("back", 16)}Home</a>'
           f' / <span>{esc(title)}</span></nav>',
           f'<div class="pagehead"><div class="ph"><span class="badge big {colour}">{icon(ico, 26)}</span>'
           f'<div><h1>{esc(title)}</h1>' + (f'<p class="lead">{esc(lead)}</p>' if lead else "") + "</div></div>"]
    if filter_box:
        buttons = ""
        if pills:
            buttons = ('<div class="pills" role="group" aria-label="Show">'
                       '<button type="button" data-show="all" aria-pressed="true">All</button>'
                       '<button type="button" data-show="book" aria-pressed="false">Books</button>'
                       '<button type="button" data-show="pdf" aria-pressed="false">PDF guides</button></div>')
        out.append(f'<div class="filter js-only"><label class="fbox">{icon("filter", 18)}'
                   f'<input type="search" id="filter" placeholder="Filter {esc(title)}" '
                   f'aria-label="Filter {esc(title)}: type a word" autocomplete="off"></label>{buttons}</div>')
    out.append("</div>")
    return "\n".join(out)


NOMATCH = ('<p class="missing" id="nomatch" hidden>Nothing here matches. Try another word, or '
           '<a id="nomatch-q" href="/search.html">search everything</a>.</p>')


def topic_page(key, folder, title, blurb, entry, content, books, cards=()):
    """A topic's page (DEV A1 2026-12-13, second pass after DEV's UI concept): a way back home, the topic's
    icon and title with its size and counts, a filter box; on the Medical page the red Help now box; the amber
    Start here cards; the medicine tools; then every book and PDF as a row with its size, PDFs with Save."""
    esc = html.escape
    ico, colour = TOPIC_LOOK[key]
    items = topic_items(key, entry, content, books) if entry["present"] else []
    lead = [blurb.rstrip(".")]
    if entry.get("bytes"):
        lead.append(size_text(entry["bytes"]))
    if items:
        lead.append(count_text(items))
    readers = [i for i in items if i[0] not in ("pdf", "map")]
    parts = [page_head(title, " · ".join(lead), ico, colour, filter_box=len(items) > 1,
                       pills=bool(readers and entry["pdfs"]))]
    if key == "medical" and cards:
        parts.append(help_now(cards))     # first on the Medical page (DEV A1 2026-12-13)
    start = start_here_items(key, folder, entry, content, books, detail=True) if entry["present"] else []
    if start:
        tiles = []
        for url, label, desc, d in start:
            kind = d["kind"]
            if kind == "book":
                info = {"id": d.get("id"), "name": d.get("name", "")}
                lead_ico = book_logo(info, label)
            else:
                lead_ico = f'<span class="badge {colour}">{icon("folder" if kind == "folder" else "doc")}</span>'
                desc = d.get("about") or ""
            save = (f'<a class="save" href="{url}?download=1" aria-label="Save {esc(label)} to this device">'
                    f'{icon("download", 16)}Save</a>') if kind == "pdf" else ""
            tiles.append(f'<li class="tile" data-kind="{"book" if kind == "book" else "pdf"}">{lead_ico}'
                         f'<span class="tt"><a href="{url}">{esc(label)}</a>'
                         + (f'<span class="desc">{esc(desc)}</span>' if desc else "")
                         + f'</span><span class="end">{kind_tag(kind, d["size"], d.get("count", 0))}{save}</span></li>')
        parts.append(f'<section class="start fgroup"><h2>{icon("star", 20)}Start here</h2>'
                     '<ul class="tiles">' + "\n".join(tiles) + "</ul></section>")
    if key == "maps" and entry["present"]:
        # The street map is a big button of its own, not a "book" (DEV 2026-12-10, home page item 2).
        maps = [i for i in items if i[0] == "map"]
        if maps:
            parts.append('<p class="big"><a class="mapopen" href="' + maps[0][1] + '">Open the street map</a></p>'
                         f'<p>{esc(maps[0][3])}</p>')
        else:
            parts.append('<p class="missing">Street maps: not on this drive.</p>')
    if key == "medical":
        medicines = medicine_links({"medical": entry}, books) if entry["present"] else []
        if medicines:
            tool_icons = ["pill", "scales", "interact"]
            parts.append('<section class="fgroup"><h2 class="part">Medicines</h2><ul class="tiles three">' + "".join(
                f'<li class="tile tool" data-kind="book"><span class="badge c-blue">{icon(tool_icons[n % 3])}</span>'
                f'<span class="tt"><a href="{url}">{esc(label)}</a><span class="desc">{esc(desc)}</span></span></li>'
                for n, (url, label, desc) in enumerate(medicines)) + "</ul></section>")
    if readers:
        lis = []
        for kind, url, label, desc in readers:
            # A Kiwix description that only repeats the title says nothing more.
            d = f'<span class="desc">{esc(desc)}</span>' if desc and desc.lower() != label.lower() else ""
            zim = next((z for z in entry["zims"] if url and books.get(os.path.realpath(z))
                        and book_url(books[os.path.realpath(z)]["name"]) == url), None)
            info = books.get(os.path.realpath(zim)) if zim else None
            if url:
                lis.append(f'<li class="row" data-kind="book">{book_logo(info, label)}<span class="tt">'
                           f'<a href="{url}">{esc(label)}</a>{d}</span><span class="end">'
                           f'{kind_tag("book", file_size(zim) if zim else 0)}</span></li>')
            else:
                lis.append(f'<li class="row missing" data-kind="book">{book_logo(None, label)}<span class="tt">'
                           f"{esc(label)}{d}</span></li>")
        browse = wikisource_browse(content, {"wikipedia": entry}, books) if key == "wikipedia" else None
        if browse:
            at = next((n for n, (_k, url, *_r) in enumerate(readers) if url == kiwix_url(browse[1]["name"])), None)
            lis.insert(len(lis) if at is None else at + 1, wikisource_row(browse))
        parts.append('<section class="fgroup"><h2 class="part">Books</h2><ul class="list">'
                     + "\n".join(lis) + "</ul></section>")
    if entry["pdfs"]:
        heading = "Paper maps and map guides (PDF)" if key == "maps" else "PDF guides"
        parts.append(f'<section class="fgroup"><h2 class="part">{heading}</h2>'
                     + pdf_groups(entry["pdfs"], content, content / folder, load_titles(content, folder),
                                    load_covers(content, folder))
                     + "</section>")
    if not items:
        parts.append('<p class="missing">' + ("Not on this drive." if not entry["present"]
                                               else "Nothing here yet.") + "</p>")
    elif len(items) > 1:
        parts.append(NOMATCH)
        parts.append(FILTER_SCRIPT)
    parts.append(BACK)
    return page(title, "\n".join(parts), topbar(here=key))


def group_id(sub):
    """The anchor of one PDF sub-folder on a topic page: 'pdf/hesperian-x' -> 'f-pdf-hesperian-x'."""
    return "f-" + "".join(ch if ch.isalnum() else "-" for ch in sub.lower()).strip("-")


def start_here_items(key, folder, entry, content, books, detail=False):
    """The topic's "Start here" row (start-here.json written by `stage.py link`): [(url, label, desc)].

    Each entry's path is a ZIM (opens the Kiwix book), a PDF (opens the PDF) or a folder of PDFs (jumps to
    that folder's list on the topic page). Entries not on this drive, or unreadable, are left out."""
    try:
        data = json.loads((Path(content) / folder / START_HERE_LIST).read_text())
        entries = data.get("start_here") or []
    except (OSError, ValueError, AttributeError):
        return []
    top = Path(content) / folder
    groups = sorted({p.parent.relative_to(top).as_posix() for p in entry["pdfs"]})
    titles = load_titles(content, folder) if detail else {}
    out = []
    for e in entries:
        if not isinstance(e, dict) or not str(e.get("path", "")).startswith(folder + "/"):
            continue
        path = Path(content) / e["path"]
        name = str(e.get("name") or pretty_name(path))
        if path.suffix.lower() == ".zim" and path.is_file():
            info = books.get(os.path.realpath(path))
            if info:
                out.append((book_url(info["name"]), info["title"] or name, info["description"],
                            {"kind": "book", "size": file_size(path), "name": info["name"], "id": info.get("id")}))
        elif path.suffix.lower() == ".pdf" and path.is_file():
            about = pdf_label(path, content, titles)[1] if detail else ""
            out.append((file_url(path, content), name, "PDF guide",
                        {"kind": "pdf", "size": file_size(path), "about": about}))
        elif path.is_dir():
            sub = path.relative_to(top).as_posix()
            hit = next((g for g in groups if g == sub or g.startswith(sub + "/")), None)
            if hit:
                inside = [p for p in entry["pdfs"] if Path(p).is_relative_to(path)]
                about = group_label(sub, top, content, titles)[1] if detail else ""
                out.append((f"{topic_url(key)}#{group_id(hit)}", name, "PDF guides",
                            {"kind": "folder", "size": sum(file_size(p) for p in inside), "count": len(inside),
                             "about": about}))
    return out if detail else [o[:3] for o in out]


def load_titles(content, folder):
    """<topic folder>/titles.json from `stage.py link`: {drive path: {"title", "about"}}; {} if missing or bad."""
    try:
        data = json.loads((Path(content) / folder / TITLES_LIST).read_text(encoding="utf-8"))
        titles = data.get("titles") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(k).strip("/"): v for k, v in titles.items() if isinstance(v, dict)} if isinstance(titles, dict) else {}


def load_covers(content, folder):
    """<topic folder>/titles.json "covers": {drive path of a PDF: drive path of its first-page picture}."""
    try:
        covers = json.loads((Path(content) / folder / TITLES_LIST).read_text(encoding="utf-8")).get("covers") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(k).strip("/"): str(v).strip("/") for k, v in covers.items()
            if isinstance(v, str) and (Path(content) / str(v).strip("/")).is_file()} if isinstance(covers, dict) else {}


def pdf_label(pdf, content, titles):
    """(title, about) for one PDF: the manifest's words where `stage.py link` wrote them, else the file name."""
    entry = titles.get(Path(pdf).relative_to(content).as_posix()) or {}
    return str(entry.get("title") or pretty_name(pdf)), str(entry.get("about") or "")


def pdf_order(pdf, content, titles):
    """Sort key of a PDF in its folder: the page's order where `stage.py link` kept one ("n": chapters 1, 2, 3 ...,
    DEV A1 2026-12-19 Q5), else A to Z by title."""
    n = (titles.get(Path(pdf).relative_to(content).as_posix()) or {}).get("n")
    return (n if isinstance(n, int) and not isinstance(n, bool) else 10 ** 9, pdf_label(pdf, content, titles)[0].lower())


def pdf_icon(pdf, content, covers):
    """The row's lead: the PDF's first-page picture when `stage.py link` drew one, else the plain document icon."""
    cover = (covers or {}).get(Path(pdf).relative_to(content).as_posix())
    if not cover:
        return f'<span class="fi">{icon("doc")}</span>'
    return f'<span class="fi cover"><img src="{file_url(Path(content) / cover, content)}" alt="" loading="lazy"></span>'


FOLD_AT = 3                                   # a folder of this many PDFs or more is folded (DEV 2026-12-19)


def group_label(sub, top, content, titles):
    """(heading, about) for a folder of PDFs: the item's title for its folder (or the nearest titled folder
    above it, plus the rest of the path), else the folder name. A topic's plain "pdf" folder is "Guides"."""
    parts = sub.split("/")
    for cut in range(len(parts), 0, -1):
        key = (Path(top) / "/".join(parts[:cut])).relative_to(content).as_posix()
        entry = titles.get(key)
        if entry and entry.get("title"):
            rest = " / ".join(pretty_name(p) for p in parts[cut:])
            return str(entry["title"]) + (f" / {rest}" if rest else ""), str(entry.get("about") or "")
    if parts == ["pdf"]:
        return "Guides", ""
    return pretty_name(sub.replace("/", " / ")), ""


def pdf_groups(pdfs, content, top, titles=None, covers=None):
    """PDFs listed by sub-folder. The title opens the PDF in the browser (on the phones' WiFi, nginx
    sends it to the PDF.js viewer; see etc/nginx/conf.d/emergency-info-pdf.conf); "Save" downloads it.
    Names and one-line descriptions come from titles.json (manifest `title`, `about`) where present, with each
    PDF's first-page picture ("covers"); a folder of FOLD_AT PDFs or more is folded under its heading."""
    esc = html.escape
    titles = titles or {}
    groups = {}
    for pdf in pdfs:
        groups.setdefault(pdf.parent.relative_to(top).as_posix(), []).append(pdf)
    out = []
    for sub in sorted(groups, key=lambda g: (g != ".", group_label(g, top, content, titles)[0].lower())):
        block, find = [], ""
        ordered = sorted(groups[sub], key=lambda p: pdf_order(p, content, titles))
        if sub != ".":
            heading, about = group_label(sub, top, content, titles)
            find = f' data-find="{esc(heading)}"'      # the filter also matches the folder's name
            text = f'<h3 id="{group_id(sub)}">{esc(heading)}</h3>' + (
                f'<p class="groupabout">{esc(about)}</p>' if about else "")
            block.append(f'<div class="ghead">{pdf_icon(ordered[0], content, covers)}<div>{text}</div></div>')
        rows = []
        for pdf in ordered:
            label, about = pdf_label(pdf, content, titles)
            desc = f'<span class="desc">{esc(about)}</span>' if about else ""
            rows.append(f'<li class="row" data-kind="pdf"{find}>{pdf_icon(pdf, content, covers)}<span class="tt">'
                        f'<a href="{file_url(pdf, content)}">{esc(label)}</a>{desc}</span><span class="end">'
                        f'{kind_tag("pdf", file_size(pdf))}<a class="save" href="{file_url(pdf, content)}?download=1" '
                        f'aria-label="Save {esc(label)} to this device">{icon("download", 16)}Save</a></span></li>')
        listing = '<ul class="list">' + "\n".join(rows) + "</ul>"
        if len(rows) >= FOLD_AT:
            listing = (f'<details class="fold"><summary><span class="sh">Show</span><span class="hd">Hide</span> '
                       f'the {len(rows)} PDFs</summary>{listing}</details>')
        block.append(listing)
        out.append('<div class="fgroup">' + "\n".join(block) + "</div>")
    return "\n".join(out)


def pdf_shelf(content, found):
    """pdfs.html: every PDF on the drive by topic (second pass, DEV A1 2026-12-13): the same rows as the topic
    pages, a filter box, and a jump list to each topic."""
    esc = html.escape
    count = sum(len(found[key]["pdfs"]) for key, *_ in SECTIONS)
    size = sum(file_size(p) for key, *_ in SECTIONS for p in found[key]["pdfs"])
    lead = f"{count} PDF guide" + ("" if count == 1 else "s") + (f" · {size_text(size)}" if size else "")
    lead += ". Open one to read it here; Save keeps a copy on this device."
    parts = [page_head("All PDF guides", lead, "doc", "c-red", filter_box=count > 1), start_here_link(content)]
    jumps = [f'<a href="/pdfs.html#{section_id(key)}">{icon(TOPIC_LOOK[key][0], 16)}{esc(title)}</a>'
             for key, _f, title, _b in SECTIONS if found[key]["pdfs"]]
    if len(jumps) > 1:
        parts.append('<nav class="jumps" aria-label="Topics">' + "".join(jumps) + "</nav>")
    for key, folder, title, _blurb in SECTIONS:
        entry = found[key]
        head = (f'<h2 class="part" id="{section_id(key)}"><span class="badge {TOPIC_LOOK[key][1]}">'
                f'{icon(TOPIC_LOOK[key][0], 18)}</span>{esc(title)}</h2>')
        if not entry["present"]:
            parts.append(head + '<p class="missing">Not on this drive.</p>')
        elif not entry["pdfs"]:
            parts.append(head + '<p class="missing">No PDFs in this folder.</p>')
        else:
            parts.append('<section class="fgroup">' + head
                         + pdf_groups(entry["pdfs"], content, content / folder, load_titles(content, folder),
                                    load_covers(content, folder))
                         + "</section>")
    if count > 1:
        parts += [NOMATCH, FILTER_SCRIPT]
    parts.append(BACK)
    return page("All PDF guides", "\n".join(parts), topbar())


PDF_VIEWER_CSS = """
/* The phone PDF reader (second pass, DEV A1 2026-12-13): the same Day / Night colours as every page. */
body { margin: 0; background: var(--subtle); }
.bar { position: sticky; top: 0; z-index: 1; display: flex; flex-wrap: wrap; align-items: center; gap: 0.4em;
       padding: 0.4em 0.5em; background: var(--card); color: var(--text); border-bottom: 1px solid var(--line);
       box-shadow: var(--shadow); }
.bar a, .bar button { font: inherit; font-weight: bold; font-size: 0.95em; min-height: 2.3em; padding: 0.3em 0.8em;
                      border: 1px solid var(--line2); border-radius: 8px; background: var(--subtle); color: var(--text);
                      text-decoration: none; }
.bar #save { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
.bar button:disabled { opacity: 0.4; }
.bar .name { flex: 1 1 100%; order: -1; font-weight: bold; overflow: hidden; text-overflow: ellipsis;
             white-space: nowrap; }
.bar .where { flex: 1; text-align: center; white-space: nowrap; color: var(--text2); }
#status { margin: 2em 1em; font-size: 1.1em; }
#pages { padding: 8px 0; }
.pdf-page { margin: 0 auto 8px; background: #fff; box-shadow: var(--shadow2); }
.pdf-page canvas { display: block; width: 100%; height: 100%; }
.pdf-page[data-error]::before { content: attr(data-error); display: block; padding: 1em; color: var(--red); }
"""


# The street map page (content/map-viewer/, on the drive, the same file for every boot) gets the same top bar and
# colours as our pages (DEV 2026-12-13, second pass): it links /pages.css and loads /map-bar.js, both written here
# at every boot, so its Phone and Ask buttons match this boot. Without them (a drive opened on another computer)
# the page keeps its own plain "Home" link.
MAP_BAR_JS = "map-bar.js"
PAGES_CSS = "pages.css"


def _script_body(tag):
    return tag[len("<script>"):-len("</script>")]


def map_bar_script():
    """map-bar.js: run in the map page's <head> it sets Day / Night and Text size before the page is drawn (as
    HEAD_SCRIPT does); infoPrepperBar(), called right after the page's <div id="topbar">, puts the top bar there
    (Maps marked, no whole-drive search box: the map has its own) and wires its two buttons."""
    bar = topbar(search=False, here="maps")
    return ("// Written by build_pages.py at every boot: the street map page's top bar (02-maps/viewer/index.html).\n"
            + _script_body(HEAD_SCRIPT) + "\n"
            + "window.infoPrepperBar=function(){var slot=document.getElementById('topbar');if(!slot)return;"
            + "slot.outerHTML=" + json.dumps(bar).replace("</", "<\\/") + ";"
            + "document.documentElement.classList.add('has-bar');\n"
            + _script_body(THEME_SCRIPT) + ";\n" + _script_body(TEXT_SCRIPT) + ";\n};\n")


def pdf_viewer_page():
    """The phone PDF reader: a bar with Back, page number, Smaller, Bigger and Save; pdf-viewer.js draws
    the pages. The PDF comes from ?file=/files/....pdf (or /kiwix/content/....pdf, inside a library), and #page=N opens
    that page."""
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>PDF guide</title>\n{ICON_LINKS}{HEAD_SCRIPT}\n<style>{CSS}{PDF_VIEWER_CSS}</style>\n</head>\n<body>\n"
            '<div class="bar"><span class="name" id="title">PDF guide</span>'
            f'<a id="back" href="{HOME}">{icon("back", 16)} Back</a>'
            '<span class="where" id="page-now"></span>'
            '<button type="button" id="smaller" disabled aria-label="Smaller">&minus;</button>'
            '<button type="button" id="bigger" aria-label="Bigger">+</button>'
            '<a id="save" href="/pdfs.html">Save</a></div>\n'
            '<p id="status" hidden></p>\n<div id="pages"></div>\n'
            '<script src="/pdfjs/build/pdf.js"></script>\n<script src="/pdf-viewer.js"></script>\n'
            "</body>\n</html>\n")


def phone_card(ssid, address, ip=None):
    """phone.html (Phase 3 hotspot): how to reach these pages from a phone. Second pass (DEV A1 2026-12-13): the
    WiFi name in a big box, numbered steps."""
    esc = html.escape
    name_help = (f" If <b>http://{esc(ip)}</b> opens but the name does not, just use the number. (In Chrome, "
                 "<b>Settings, Privacy and security, Use secure DNS</b> set to Off lets the name work too.)") if ip else ""
    head = page_head("Use this on your phone", "The phone sees the same pages as this laptop.", "phone", "c-amber")
    body = f"""{head}
<p class="wifi">WiFi name<b>{esc(ssid)}</b><span>No password</span></p>
<ol class="steps blue">
<li>Open the phone's <b>WiFi settings</b>.</li>
<li>Join the WiFi named <b>{esc(ssid)}</b>. There is no password.</li>
<li>If a <b>Sign in to network</b> window opens, tap <b>Use my web browser</b> in it.</li>
<li>If the phone says &ldquo;no Internet&rdquo;, choose <b>stay connected</b> or <b>use anyway</b>.</li>
<li>Open the web browser and go to {phone_address(address, ip)}.</li>
</ol>
{phone_qr_codes(ssid, f"http://{ip}/" if ip else address)}
<p><b>&ldquo;This site can&rsquo;t be reached&rdquo;?</b> The phone is probably using mobile data instead of this WiFi.
Turn on <b>airplane mode</b>, then turn <b>WiFi</b> back on and try again. Type the address with <b>http://</b> in front.{name_help}</p>
<p class="notice">Keep this laptop switched on and plugged in.</p>
{BACK}"""
    return page("Use this on your phone", body, topbar(here="phone"))


def phone_qr_codes(ssid, address):
    """Two QR codes for the phone's camera (DEV A6 2026-12-15, phone card only): join the WiFi, then open the home
    page. Black on white in Day and Night, so they scan and print the same; drawn at boot by qrmake.py."""
    esc = html.escape
    try:
        join = qrmake.svg(qrmake.wifi_text(ssid), label=f"Join the WiFi {ssid}")
        open_page = qrmake.svg(address, label=f"Open {address}")
    except ValueError:
        return ""
    return (f'<section class="qrs" aria-label="Scan with the phone\'s camera"><h2>Or scan with the phone&rsquo;s '
            "camera</h2><p>Point the phone&rsquo;s camera at each square in turn and tap the note that appears.</p>"
            f'<div class="qrrow"><figure>{join}<figcaption>1. Join the WiFi <b>{esc(ssid)}</b></figcaption></figure>'
            f'<figure>{open_page}<figcaption>2. Open the home page</figcaption></figure></div></section>')


# ---- main ----------------------------------------------------------------------------------------

def write_atomic(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def build(content, out, kiwix_manage=None, library=None, hotspot_ssid=None,
          hotspot_address="http://info.lan/", log=None, reuse_library=False, hotspot_ip=None, hotspot_problem=None):
    log = log or (lambda msg: print(msg, file=sys.stderr))
    content = Path(content)
    out = Path(out)
    if os.path.realpath(out).startswith(os.path.realpath(content) + os.sep) or \
            os.path.realpath(out) == os.path.realpath(content):
        raise ValueError(f"refusing to write pages inside the content folder: {out}")
    out.mkdir(parents=True, exist_ok=True)
    t_start = time.monotonic()
    found = scan(content) if content.is_dir() else {
        key: {"present": False, "zims": [], "pdfs": [], "map_page": False, "bytes": 0} for key, *_ in SECTIONS}
    if not content.is_dir():
        log(f"content folder not found: {content}")
    zims = [z for key, *_ in SECTIONS for z in found[key]["zims"]]
    t_scanned = time.monotonic()
    books = {}
    if zims and library and reuse_library and Path(library).is_file():
        # Pages rebuilt while kiwix-serve already runs (the hotspot came up): keep its library.
        books = read_library(library)
    elif zims and kiwix_manage and library:
        books = build_library(kiwix_manage, library, zims, log)
    t_library = time.monotonic()
    cards = usable_cards(load_ask_data(log))
    medical_folder = next(f for k, f, *_ in SECTIONS if k == "medical")
    medical_start = (start_here_items("medical", medical_folder, found["medical"], content, books)
                     if found["medical"]["present"] else [])
    _BAR["map"] = FILES_URL + MAP_PAGE if found["maps"]["map_page"] else None
    _BAR["phone"] = bool(hotspot_ssid)
    _BAR["ask"] = bool(books)
    write_atomic(out / "index.html", home_page(content, found, books, hotspot_ssid, hotspot_address, cards,
                                                  hotspot_problem, hotspot_ip))
    write_atomic(out / "help.html", help_page(cards, books, medical_start))
    for key, folder, title, blurb in SECTIONS:
        write_atomic(out / f"{key}.html", topic_page(key, folder, title, blurb, found[key], content, books, cards))
    write_atomic(out / "pdfs.html", pdf_shelf(content, found))
    write_atomic(out / "kids.html", kids_page(found, books))
    write_atomic(out / "wikisource.html", wikisource_page(content, found, books))
    for old in out.glob(wiki_start_file("*")):      # pages for books no longer on the drive
        old.unlink()
    for zim in found["wikipedia"]["zims"]:
        info = books.get(os.path.realpath(zim))
        if info and info["name"].startswith(WIKI_START):
            write_atomic(out / wiki_start_file(info["name"]), wiki_start_page(zim, info))
    if WIKISOURCE_JS.is_file():
        shutil.copyfile(WIKISOURCE_JS, out / "wikisource.js")
    else:
        log(f"Wikisource script not found: {WIKISOURCE_JS}")
    write_atomic(out / "search.html", search_page(found, books))
    if SEARCH_JS.is_file():
        shutil.copyfile(SEARCH_JS, out / "search.js")
    else:
        log(f"search script not found: {SEARCH_JS}")
    write_atomic(out / "ask.html", ask_page(content, found, books, log))
    if ASK_JS.is_file():
        shutil.copyfile(ASK_JS, out / "ask.js")
    else:
        log(f"ask script not found: {ASK_JS}")
    write_atomic(out / PAGES_CSS, CSS + THEME_CSS)
    for name in ICON_FILES:
        if (LIB_DIR / name).is_file():
            shutil.copyfile(LIB_DIR / name, out / name)
        else:
            log(f"app icon not found: {LIB_DIR / name}")
    write_atomic(out / MAP_BAR_JS, map_bar_script())
    write_atomic(out / "pdf.html", pdf_viewer_page())
    if PDF_VIEWER_JS.is_file():
        shutil.copyfile(PDF_VIEWER_JS, out / "pdf-viewer.js")
    else:
        log(f"PDF viewer script not found: {PDF_VIEWER_JS}")
    phone, online = out / "phone.html", out / "phone-online.html"
    if hotspot_ssid:
        write_atomic(online, phone_online_page(hotspot_address, hotspot_ip))
        write_atomic(phone, phone_card(hotspot_ssid, hotspot_address, hotspot_ip))
    else:
        phone.unlink(missing_ok=True)
        online.unlink(missing_ok=True)
    pdf_count = sum(len(found[key]["pdfs"]) for key, *_ in SECTIONS)
    log(f"pages written to {out}: {len(zims)} ZIM files ({len(books)} opened), {pdf_count} PDFs")
    log(f"timing: scan {t_scanned - t_start:.1f} s, Kiwix library {t_library - t_scanned:.1f} s, "
        f"pages {time.monotonic() - t_library:.1f} s")
    return found, books


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the home page, PDF shelf and Kiwix library at boot.")
    ap.add_argument("--content", required=True, help="where info_partition is mounted (read-only)")
    ap.add_argument("--out", required=True, help="folder for the pages (in memory, e.g. /run/...)")
    ap.add_argument("--kiwix-manage", help="path to kiwix-manage, to build the Kiwix library")
    ap.add_argument("--library", help="library.xml to write (needs --kiwix-manage)")
    ap.add_argument("--reuse-library", action="store_true",
                    help="read the existing --library instead of building it again (pages-only rebuild)")
    ap.add_argument("--hotspot-ssid", help="Phase 3: WiFi name; writes phone.html and links it")
    ap.add_argument("--hotspot-address", default="http://info.lan/",
                    help="Phase 3: address phones open (default %(default)s) [GUESS]")
    ap.add_argument("--hotspot-ip", help="Phase 3: the laptop's address on the hotspot, shown as a fallback")
    ap.add_argument("--hotspot-problem", choices=sorted(HOTSPOT_PROBLEMS),
                    help="Phase 3: why the hotspot could not start (hotspot.sh's status); the home page says so")
    args = ap.parse_args(argv)
    try:
        build(args.content, args.out, args.kiwix_manage, args.library,
              args.hotspot_ssid, args.hotspot_address, reuse_library=args.reuse_library, hotspot_ip=args.hotspot_ip,
              hotspot_problem=args.hotspot_problem)
    except ValueError as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
