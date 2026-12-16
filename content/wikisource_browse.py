"""Data for the "Browse Wikisource" page (TODO later idea; DEV A1 2026-12-10 "later").

The Kiwix Wikisource ZIM leaves out Category: and Wikisource: pages, so the "Explore Wikisource" links on its
main page (authors and works by era, genre, nationality, type and subject) are plain text there. This module
builds our own list of those categories in two steps:

1. `stage.py download` (fetch kind `wikisource`, item `wiki-wikisource-browse`): `crawl` walks the category
   trees below the "Explore Wikisource" links with the MediaWiki API (one request at a time, a pause between
   requests, `maxlag`), and writes `categories.json`: every category with its sub-categories and its pages.
2. `stage.py index`: `index_profile` keeps only the pages that are in the profile's Wikisource ZIM
   (`zimdump list`) and categories that still hold something, and writes `browse.json` beside it. The page
   reads `browse.json`, or `categories.json` when the index step has not run (some links may then not open).

The page itself (wikisource.html and wikisource.js) is written at every boot by
phase2/rootfs/usr/local/lib/emergency-info/build_pages.py. Standard library only.

File format (both files), version 1:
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
MAXLAG_TRIES = 5
FOLDER = "wikisource-browse"      # in 05-wikipedia/ on the drive
RAW = "categories.json"           # step 1, from the download
FILTERED = "browse.json"          # step 2, from the index step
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
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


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
    """Step 2 for one staging folder: write <folder>/wikisource-browse/browse.json from categories.json and
    the Wikisource ZIM. Returns None when there is nothing to do (no categories.json or no Wikisource ZIM),
    else {"cats", "pages", "all_cats", "all_pages", "zim", "built"}."""
    top = Path(content) / folder
    raw, out = top / FOLDER / RAW, top / FOLDER / FILTERED
    if not raw.is_file():
        return None
    zims = sorted(top.glob(ZIM_GLOB))
    if not zims:
        return None
    zim = zims[-1]
    data = json.loads(raw.read_text(encoding="utf-8"))
    stamp = f"{zim.name} {zim.stat().st_size} {data.get('fetched')}"
    if out.is_file() and not force:
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
            if old.get("zim") == stamp and old.get("format") == FORMAT:
                c, p = count(old)
                return {"cats": c, "pages": p, "all_cats": len(data["cats"]), "all_pages": count(data)[1],
                        "zim": zim.name, "built": False}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    log(f"  Listing the pages of {zim.name} (zimdump)")
    kept = keep_in_zim(data, zim_paths(zim, zimdump))
    kept["zim"] = stamp
    if out.is_symlink():
        out.unlink()
    write_json(kept, out)
    c, p = count(kept)
    return {"cats": c, "pages": p, "all_cats": len(data["cats"]), "all_pages": count(data)[1],
            "zim": zim.name, "built": True}
