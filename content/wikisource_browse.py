"""Data for the "Browse Wikisource" page (TODO later idea; DEV A1 2026-12-10 "later").

The Kiwix Wikisource ZIM leaves out Category: and Wikisource: pages, so the "Explore Wikisource" links on its
main page (authors and works by era, genre, nationality, type and subject) are plain text there. This module
builds our own list of those categories in two steps:

1. `stage.py download` (fetch kind `wikisource`, item `wiki-wikisource-browse`): `from_dumps` reads the
   Wikimedia SQL dumps (categorylinks, linktarget, page; DEV 2026-12-16 "the dumps plus the cache"), every
   category below the "Explore Wikisource" links, in about 10 minutes, and writes `categories.json.gz`: every
   category with its sub-categories and its pages; rebuilt when 30 days old. Fallback: `crawl` walks the same
   trees with the MediaWiki API (one request at a time, a pause between requests, `maxlag`, capped).
2. `stage.py index`: `index_profile` keeps only the pages that are in the profile's Wikisource ZIM
   (`zimdump list`) and categories that still hold something, and writes the page's files beside it
   (`write_browse`: browse.json, the category index, and browse-00.json to browse-63.json, the pages of each
   category; the full lists are about 72 MB, too much for a phone to load at once).

The page itself (wikisource.html and wikisource.js) is written at every boot by
phase2/rootfs/usr/local/lib/emergency-info/build_pages.py. Standard library only.

Data format (categories.json.gz, and what `crawl`, `from_dumps` and `keep_in_zim` return), version 1:
    {"format": 1, "site": "https://en.wikisource.org", "fetched": "2026-12-15",
     "roots": [{"title": "Authors", "cats": ["Authors by era", ...]}, ...],
     "cats": {"Authors by era": {"sub": ["Ancient authors", ...], "pages": [["Author:Homer", "Homer"], ...]}}}
A page is [path in the ZIM, label]; pages are sorted by Wikisource's own sort key (surname first for authors).
"""
import json
import os
import re
import shutil
import subprocess
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

API = "https://en.wikisource.org/w/api.php"
SITE = "https://en.wikisource.org"
FORMAT = 1
# The links under "Explore Wikisource" on the Wikisource main page (checked 2026-12-15).
ROOTS = [
    ("Authors", ["Authors by era", "Authors by genre", "Authors by nationality", "Authors by type"]),
    ("Works", ["Works by era", "Works by genre", "Works by subject", "Works by type"]),
]
# Levels of sub-categories followed below each "by ..." category, the most categories read in all, and the
# pause between API requests. [GUESS: enough to reach "American poets" or "Poems about war" without reading
# the whole category tree; about an hour at one request a second. Change them in the manifest entry.]
DEPTH = 3
MAX_CATS = 4000
PAUSE = 1.0
MAX_AGE_DAYS = 30                 # the stored lists are built again from newer dumps after this (DEV 2026-12-16)
MAXLAG_TRIES = 5
FOLDER = "wikisource-browse"      # in 05-wikipedia/ on the drive
RAW = "categories.json.gz"        # step 1, from the download (gzip: the full lists are about 72 MB as JSON)
FILTERED = "browse.json"          # step 2, from the index step: the category index the page reads first
SHARD = "browse-{:02d}.json"      # step 2: the pages of each category, spread over SHARDS files
SHARDS = 64                       # about 1 MB each for the full lists; a page loads only the one it shows
BROWSE_FORMAT = 2
ZIM_GLOB = "wikisource_en_all_*.zim"
# Namespace prefixes shown without the prefix (an author's page reads "Mark Twain", not "Author:Mark Twain").
DROP_PREFIX = ("Author:",)


def label_of(title):
    for prefix in DROP_PREFIX:
        if title.startswith(prefix):
            return title[len(prefix):]
    return title


def path_of(title):
    """The path of a page in a Kiwix (mwoffliner) ZIM: the title with underscores for spaces."""
    return title.replace(" ", "_")


def members(get_text, api, cat, pause, sleep, log):
    """Every page and sub-category of one category: ([(sort key, title)], [sub-category names])."""
    pages, subs, cont = [], [], None
    while True:
        params = {"action": "query", "list": "categorymembers", "cmtitle": f"Category:{cat}",
                  "cmprop": "title|sortkeyprefix|type", "cmtype": "page|subcat", "cmlimit": "max",
                  "format": "json", "formatversion": "2", "maxlag": "5"}
        if cont:
            params["cmcontinue"] = cont
        url = f"{api}?{urlencode(params)}"
        for attempt in range(MAXLAG_TRIES):
            sleep(pause)
            reply = json.loads(get_text(url))
            err = reply.get("error") or {}
            if err.get("code") != "maxlag":
                break
            log(f"    Wikisource is busy (maxlag); waiting {5 * (attempt + 1)} s")
            sleep(5 * (attempt + 1))
        else:
            raise RuntimeError(f"Wikisource stayed busy (maxlag) for Category:{cat}; run download again later")
        if err:
            raise RuntimeError(f"Wikisource API error for Category:{cat}: {err.get('code')}: {err.get('info')}")
        for m in (reply.get("query") or {}).get("categorymembers") or []:
            title = str(m.get("title") or "")
            if m.get("type") == "subcat" and title.startswith("Category:"):
                subs.append(title[len("Category:"):])
            elif m.get("type") == "page" and title:
                pages.append((str(m.get("sortkeyprefix") or "") or label_of(title), title))
        cont = (reply.get("continue") or {}).get("cmcontinue")
        if not cont:
            return pages, subs


def crawl(get_text, api=API, roots=None, depth=DEPTH, max_cats=MAX_CATS, pause=PAUSE, log=print,
          sleep=time.sleep):
    """Walk the category trees (breadth first, so a cap on categories keeps the top levels whole) and return
    the data dict (format above). Sub-categories below `depth`, or past `max_cats`, are left out."""
    roots = roots or ROOTS
    cats, queue, seen = {}, [], set()
    for _title, names in roots:
        for name in names:
            if name not in seen:
                seen.add(name)
                queue.append((name, 0))
    capped = 0
    while queue:
        name, level = queue.pop(0)
        pages, subs = members(get_text, api, name, pause, sleep, log)
        pages.sort(key=lambda p: (p[0].lower(), p[1].lower()))
        follow = []
        for sub in sorted(set(subs), key=str.lower):
            if sub not in seen:            # a category already on the list is linked at any level
                if level >= depth:
                    continue
                if len(seen) >= max_cats:
                    capped += 1
                    continue
                seen.add(sub)
                queue.append((sub, level + 1))
            follow.append(sub)
        cats[name] = {"sub": follow, "pages": [[path_of(t), label_of(t)] for _k, t in pages]}
        if len(cats) % 25 == 0:
            # Categories found later join the queue (up to max_cats in all), so this is the least left to do.
            log(f"    {len(cats)} categories read, {len(queue)} queued (at most {max_cats} in all); at least "
                f"{len(queue) * max(pause, 0.3) / 60:.0f} min left")
    if capped:
        log(f"    NOTE: {capped} more categories left out (more than {max_cats})")
    for c in cats.values():                     # a sub-category that was never read (capped) is not listed
        c["sub"] = [s for s in c["sub"] if s in cats]
    return {"format": FORMAT, "site": SITE, "fetched": date.today().isoformat(),
            "roots": [{"title": t, "cats": [n for n in names if n in cats]} for t, names in roots],
            "cats": cats}


def count(data):
    """(categories, distinct pages) in a data dict."""
    return len(data["cats"]), len({p[0] for c in data["cats"].values() for p in c["pages"]})


def write_json(data, path):
    """Write data as compact JSON (gzip-compressed when the name ends in .gz), atomically."""
    import gzip
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp.write_bytes(gzip.compress(text, mtime=0) if path.name.endswith(".gz") else text)
    os.replace(tmp, path)


def read_json(path):
    import gzip
    raw = Path(path).read_bytes()
    return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)


def shard_of(name, shards=SHARDS):
    import zlib
    return zlib.crc32(name.encode("utf-8")) % shards


def write_browse(data, folder, shards=SHARDS):
    """The page's files (format 2): browse.json, the category index (roots; per category its sub-categories,
    its page count and its shard), and browse-NN.json, {category: [[path, label], ...]} for the categories of
    shard NN. Old shard files are removed first."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("browse-*.json"):
        old.unlink()
    parts = [{} for _ in range(shards)]
    index = {}
    for name, c in data["cats"].items():
        n = shard_of(name, shards)
        index[name] = [c["sub"], len(c["pages"]), n]
        if c["pages"]:
            parts[n][name] = c["pages"]
    for n, part in enumerate(parts):
        write_json(part, folder / SHARD.format(n))
    cats, pages = count(data)
    head = {k: v for k, v in data.items() if k != "cats"}
    write_json(dict(head, format=BROWSE_FORMAT, shards=shards, count=[cats, pages], cats=index), folder / FILTERED)


def zim_paths(zim, zimdump=None):
    """Every entry path in a ZIM (`zimdump list`, zim-tools). Old-style ZIMs print a namespace ("A/Foo"):
    both forms are returned."""
    zimdump = zimdump or shutil.which("zimdump")
    if not zimdump:
        raise RuntimeError("zimdump is not installed (sudo apt install zim-tools)")
    paths = set()
    with subprocess.Popen([zimdump, "list", str(zim)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors="replace") as proc:
        for line in proc.stdout:
            p = line.rstrip("\n")
            if p:
                paths.add(p)
                if re.match(r"^[AC]/", p):
                    paths.add(p[2:])
        err = proc.stderr.read()
    if proc.returncode != 0:
        raise RuntimeError(f"zimdump list {zim} failed: {err.strip()[-400:]}")
    return paths


def keep_in_zim(data, paths):
    """A copy of data with only the pages in `paths`, and only categories that still hold a page (directly or
    below). Cycles in the category tree count as empty on the way round."""
    cats = data["cats"]
    pages = {n: [p for p in c["pages"] if p[0] in paths] for n, c in cats.items()}
    alive = {}

    def holds(name, stack):
        if name in alive:
            return alive[name]
        if name in stack or name not in cats:
            return False
        stack.add(name)
        result = bool(pages[name])
        for sub in cats[name]["sub"]:
            result = holds(sub, stack) or result
        stack.discard(name)
        alive[name] = result
        return result

    for root in data["roots"]:
        for name in root["cats"]:
            holds(name, set())
    out = {n: {"sub": [s for s in c["sub"] if alive.get(s)], "pages": pages[n]}
           for n, c in cats.items() if alive.get(n)}
    return dict(data, roots=[{"title": r["title"], "cats": [n for n in r["cats"] if n in out]}
                             for r in data["roots"]], cats=out, zim=None)


def index_profile(content, folder="05-wikipedia", zimdump=None, log=print, force=False):
    """Step 2 for one staging folder: write <folder>/wikisource-browse/browse.json (+ shards) from categories.json.gz
    and the Wikisource ZIM. Returns None when there is nothing to do (no categories.json.gz or no Wikisource ZIM),
    else {"cats", "pages", "all_cats", "all_pages", "zim", "built"}."""
    top = Path(content) / folder
    raw, out = top / FOLDER / RAW, top / FOLDER / FILTERED
    if not raw.is_file():
        return None
    zims = sorted(top.glob(ZIM_GLOB))
    if not zims:
        return None
    zim = zims[-1]
    raw_stat = raw.stat()
    stamp = f"{zim.name} {zim.stat().st_size} {raw_stat.st_size} {int(raw_stat.st_mtime)}"
    if out.is_file() and not force:
        try:
            old = read_json(out)
            if old.get("zim") == stamp and old.get("format") == BROWSE_FORMAT:
                return {"cats": old["count"][0], "pages": old["count"][1], "all_cats": old["all"][0],
                        "all_pages": old["all"][1], "zim": zim.name, "built": False}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            pass
    data = read_json(raw)
    log(f"  Listing the pages of {zim.name} (zimdump)")
    kept = keep_in_zim(data, zim_paths(zim, zimdump))
    all_cats, all_pages = count(data)
    kept["zim"] = stamp
    kept["all"] = [all_cats, all_pages]
    write_browse(kept, top / FOLDER)
    c, p = count(kept)
    return {"cats": c, "pages": p, "all_cats": all_cats, "all_pages": all_pages, "zim": zim.name, "built": True}


# ---- from the Wikimedia SQL dumps (DEV 2026-12-16: "the dumps plus the cache") ---------------------------------
# Three files from dumps.wikimedia.org/enwikisource/latest/ (2026-12-01 run: 86 + 93 + 141 MB), read as streams.
# Since 2025 categorylinks names its category through linktarget (cl_target_id -> lt_namespace, lt_title).
DUMPS = "https://dumps.wikimedia.org/enwikisource/latest/"
DUMP_TABLES = ("categorylinks", "linktarget", "page")
DUMP_FILE = "enwikisource-latest-{table}.sql.gz"
# Namespaces of enwikisource whose pages can be in a category list, and their title prefixes.
NAMESPACES = {0: "", 100: "Portal:", 102: "Author:", 114: "Translation:"}
CATEGORY_NS = 14
_ROW = re.compile(rb"\(((?:[^()']|'(?:[^'\\]|\\.)*')*)\)")
_FIELD = re.compile(rb"'((?:[^'\\]|\\.)*)'|(NULL)|([^,]+)")
_ESCAPES = {b"0": b"\0", b"n": b"\n", b"r": b"\r", b"t": b"\t", b"Z": b"\x1a"}


def _unescape(raw):
    return re.sub(rb"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), raw)


def sql_rows(path, table):
    """Every row of `INSERT INTO table VALUES (...),(...);` lines in a gzip MySQL dump, as lists of bytes (strings
    unescaped) or None (NULL). Numbers stay bytes; the caller converts the columns it uses."""
    import gzip
    head = f"INSERT INTO `{table}` VALUES".encode()
    inside = False                                # newer dumps put each row on a line of its own
    with gzip.open(path, "rb") as f:
        for line in f:
            start = 0
            if line.startswith(head):
                inside, start = True, len(head)
            elif not inside:
                continue
            if line.rstrip().endswith(b";"):
                inside = False
            for row in _ROW.finditer(line, start):
                out = []
                for m in _FIELD.finditer(row.group(1)):
                    if m.group(1) is not None:
                        out.append(_unescape(m.group(1)))
                    elif m.group(2):
                        out.append(None)
                    else:
                        out.append(m.group(3).strip())
                yield out


def _text(raw):
    return raw.decode("utf-8", "replace").replace("_", " ")


def from_dumps(files, roots=None, depth=None, log=print, fetched=None):
    """The data dict (format above) from the three dump files ({"categorylinks": path, "linktarget": ...,
    "page": ...}): every category below the roots (all levels unless `depth` is given), with its sub-categories
    and its pages, sorted by Wikisource's sort key. Pages in other namespaces (Page:, Index:, File:) are left
    out. Five passes over the files, holding only category names and the pages that are listed."""
    roots = roots or ROOTS
    log("    reading category names (linktarget)")
    target = {}                                   # lt_id -> category name
    for r in sql_rows(files["linktarget"], "linktarget"):
        if int(r[1]) == CATEGORY_NS:
            target[int(r[0])] = _text(r[2])
    log(f"    {len(target)} category names; reading category pages (page)")
    cat_page = {}                                 # page_id of a Category: page -> its name
    for r in sql_rows(files["page"], "page"):
        if int(r[1]) == CATEGORY_NS:
            cat_page[int(r[0])] = _text(r[2])
    log("    reading sub-categories (categorylinks)")
    subs = {}
    for r in sql_rows(files["categorylinks"], "categorylinks"):
        if r[4] == b"subcat":
            parent, child = target.get(int(r[6])), cat_page.get(int(r[0]))
            if parent and child:
                subs.setdefault(parent, set()).add(child)
    level = {}
    queue = []
    for _t, names in roots:
        for name in names:
            if name not in level:
                level[name] = 0
                queue.append(name)
    while queue:                                  # breadth first; a cycle meets a name already seen
        name = queue.pop(0)
        if depth is not None and level[name] >= depth:
            continue
        for child in subs.get(name, ()):
            if child not in level:
                level[child] = level[name] + 1
                queue.append(child)
    wanted = {cid: name for cid, name in target.items() if name in level}
    log(f"    {len(level)} categories below the Explore Wikisource lists; reading their pages (categorylinks)")
    members = {}                                  # page_id -> [(category, sort key prefix)]
    for r in sql_rows(files["categorylinks"], "categorylinks"):
        if r[4] == b"page":
            cat = wanted.get(int(r[6]))
            if cat:
                members.setdefault(int(r[0]), []).append((cat, r[3].decode("utf-8", "replace")))
    log(f"    {len(members)} pages listed; reading their titles (page)")
    cats = {name: {"sub": sorted((c for c in subs.get(name, ()) if c in level), key=str.lower), "pages": []}
            for name in level}
    for r in sql_rows(files["page"], "page"):
        pid = int(r[0])
        if pid not in members:
            continue
        prefix = NAMESPACES.get(int(r[1]))
        if prefix is None or r[3] == b"1":       # another namespace, or a redirect
            continue
        title = prefix + _text(r[2])
        for cat, key in members[pid]:
            cats[cat]["pages"].append((key.strip() or label_of(title), title))
    for c in cats.values():
        c["pages"] = [[path_of(t), label_of(t)] for _k, t in sorted(c["pages"], key=lambda p: (p[0].lower(), p[1].lower()))]
    return {"format": FORMAT, "site": SITE, "fetched": fetched or date.today().isoformat(), "source": "dumps",
            "roots": [{"title": t, "cats": [n for n in names if n in cats]} for t, names in roots],
            "cats": cats}


def dump_date(listing_html, table):
    """The date of a dump file on the dumps listing page ("01-Dec-2026 18:26"), as 2026-12-01, or None."""
    from datetime import datetime
    m = re.search(re.escape(DUMP_FILE.format(table=table)) + r"</a>\s+(\d{2}-[A-Za-z]{3}-\d{4})", listing_html)
    return datetime.strptime(m.group(1), "%d-%b-%Y").date().isoformat() if m else None
