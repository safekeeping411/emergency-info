#!/usr/bin/env python3
"""Make the PDFs on a staging folder searchable: one small "PDF text" ZIM per category.

Used by `stage.py index` (see docs/search-recommendation.md, approved by DEV 2026-12-04). For every
category folder (01-medical, 02-maps, 03-repair, 04-food) it:

1. extracts the text of every PDF page with `pdftotext` (poppler-utils);
2. runs `tesseract` OCR on pages that have no text (scanned pages), when tesseract is installed;
3. writes one small HTML page per PDF page: title, item name, where the PDF is on the drive and the text,
   with a link to the real PDF at that page (/files/<path>#page=N, served by nginx in Phase 2/3);
4. packs the pages with `zimwriterfs` (apt package zim-tools) into <category>/pdf-text-<name>.zim, which
   carries a full-text index, so the Kiwix readers (Phase 1) and kiwix-serve (Phase 2/3) can search it.

Embedded PDFs (manifest profile `embed_pdfs: true`, tested 2026-12-08): each text category's PDFs are
also put inside its ZIM at "files/<path on the drive>", the same address as the page's /files/ link, so a
Phase 1 Kiwix reader opens the PDF straight from a search result (Kiwix desktop asks "Save or Open file"
and hands it to the computer's PDF app at page 1; docs/search-recommendation.md, "Phase 1"). Phase 2/3
still open the loose file through nginx. Without `embed_pdfs` the ZIM is text only (DEV A1 2026-12-04).
Maps (02-maps: USGS topo quads, NPS park maps) get one name-only entry per PDF and no text or OCR (they are
pictures of maps) and are never embedded.

Extracted text is cached per file checksum in <root>/work/pdf-text/, so a second run only reads new PDFs,
and a category whose PDFs did not change is not packed again.
Standard library only.
"""
import hashlib
import html
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

# Category folders that get a PDF text ZIM, with the words used in the ZIM's title. 00-apps and
# 05-wikipedia hold no PDFs.
CATEGORIES = {
    "medical": "Medical",
    "maps": "Maps",
    "repair": "Repair",
    "food": "Food",
}
NAME_ONLY = {"maps"}               # categories indexed by file name only (no text, no OCR)
ZIM_PREFIX = "pdf-text-"           # 01-medical/pdf-text-medical.zim
FILES_URL = "/files/"              # where nginx serves info_partition in Phase 2/3 (phase2 build_pages.py)
EMBED_DIR = "files"                # embedded PDFs sit at files/<rel> inside the ZIM, so /files/<rel> finds them
MIN_TEXT = 25                      # a page with fewer letters and digits than this counts as scanned
OCR_DPI = 200
CACHE_VERSION = 1
STAMP_VERSION = 4                  # 2: embedded PDFs; 3: item names in shared folders; 4: titles.json names
                                   # (a change rebuilds the ZIMs)


def zim_name(category):
    return f"{ZIM_PREFIX}{category}.zim"


def is_index_zim(rel):
    """Is this path (relative to info_partition) one of our PDF text ZIMs?"""
    name = Path(rel).name
    return name.startswith(ZIM_PREFIX) and name.endswith(".zim")


def tools(ocr=True):
    """Find the programs: {"pdftotext", "pdfinfo", "pdftoppm", "tesseract", "zimwriterfs"} -> path or None."""
    found = {t: shutil.which(t) for t in ("pdftotext", "pdfinfo", "pdftoppm", "zimwriterfs")}
    found["tesseract"] = shutil.which("tesseract") if ocr else None
    return found


# ------------------------------------------------------------------------------------------------
# Text extraction


def letters(text):
    return sum(ch.isalnum() for ch in text)


def pdf_title(path, pdfinfo):
    """The PDF's own Title, if it has a useful one."""
    if not pdfinfo:
        return ""
    try:
        out = subprocess.run([pdfinfo, str(path)], capture_output=True, text=True, timeout=60,
                             errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"^Title:\s*(.+)$", out, re.M)
    title = m.group(1).strip() if m else ""
    if not title or letters(title) < 3 or re.search(r"untitled|^microsoft|\.(docx?|indd|pdf|qxd)$", title, re.I):
        return ""
    return title[:200]


def pages_text(path, pdftotext):
    """Text of each page ("\\f" separates pages in pdftotext output)."""
    proc = subprocess.run([pdftotext, "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip() or f"pdftotext exit {proc.returncode}")
    pages = proc.stdout.decode("utf-8", "replace").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()                      # pdftotext ends the last page with \f too
    return pages


# One tesseract per processor core: several pages are read at once (`index --jobs`, DEV A1 2026-12-13), each
# with one thread (OMP_THREAD_LIMIT=1), which is faster overall than one page at a time on all cores.
OCR_ENV = dict(os.environ, OMP_THREAD_LIMIT="1")


class Slots:
    """At most `jobs` OCR pages at once over every PDF that is being read (PDFs are read in parallel too)."""

    def __init__(self, jobs=1):
        self.jobs = max(1, int(jobs or 1))
        self.sem = threading.BoundedSemaphore(self.jobs)


def ocr_page(path, page, found, workdir, slots=None):
    """OCR one page: pdftoppm renders it, tesseract reads it. Returns the text ("" on failure)."""
    prefix = Path(workdir) / f"page-{page}"
    slots = slots or Slots(1)
    try:
        with slots.sem:
            subprocess.run([found["pdftoppm"], "-r", str(OCR_DPI), "-gray", "-png", "-f", str(page), "-l", str(page),
                            "-singlefile", str(path), str(prefix)], check=True, capture_output=True, timeout=600)
            proc = subprocess.run([found["tesseract"], f"{prefix}.png", "-", "-l", "eng"], capture_output=True,
                                  timeout=600, env=OCR_ENV if slots.jobs > 1 else None)
    except (OSError, subprocess.SubprocessError):
        return ""
    finally:
        Path(f"{prefix}.png").unlink(missing_ok=True)
    return proc.stdout.decode("utf-8", "replace") if proc.returncode == 0 else ""


def extract(path, digest, found, cache_dir, log, slots=None):
    """{"title", "pages": [text...], "ocr": [page numbers]} for one PDF, from the cache when possible.
    slots (Slots): how many OCR pages may run at once, shared with the other PDFs being read."""
    cache = Path(cache_dir) / f"{digest}.json"
    want_ocr = bool(found.get("tesseract") and found.get("pdftoppm"))
    if cache.is_file():
        try:
            hit = json.loads(cache.read_text())
            if hit.get("v") == CACHE_VERSION and (hit.get("ocr_tried") or not want_ocr):
                return hit
        except ValueError:
            pass
    pages = pages_text(path, found["pdftotext"])
    scanned = [n for n, text in enumerate(pages, 1) if letters(text) < MIN_TEXT]
    ocr = []
    if scanned and want_ocr:
        log(f"    OCR: {len(scanned)} page(s) without text in {path.name}")
        slots = slots or Slots(1)
        with tempfile.TemporaryDirectory() as tmp:
            if slots.jobs > 1 and len(scanned) > 1:
                with ThreadPoolExecutor(max_workers=min(slots.jobs, len(scanned))) as pool:
                    texts = list(pool.map(lambda n: ocr_page(path, n, found, tmp, slots), scanned))
            else:
                texts = [ocr_page(path, n, found, tmp, slots) for n in scanned]
            for n, text in zip(scanned, texts):
                if letters(text) >= MIN_TEXT:
                    pages[n - 1] = text
                    ocr.append(n)
    result = {"v": CACHE_VERSION, "title": pdf_title(path, found.get("pdfinfo")), "pages": pages, "ocr": ocr,
              "no_text": [n for n in scanned if n not in ocr], "ocr_tried": want_ocr}
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(result))
    os.replace(tmp, cache)
    return result


# ------------------------------------------------------------------------------------------------
# HTML pages and the ZIM


def pretty(name):
    """File name to a readable title: 'where-there-is-no-doctor_ch03.pdf' -> 'where there is no doctor ch03'."""
    return re.sub(r"\s+", " ", re.sub(r"[_\-.]+", " ", Path(name).stem)).strip() or name


TITLES_LIST = "titles.json"        # per topic folder, from `stage.py link` (stage.TITLES_LIST)


def drive_titles(content, folder):
    """{drive path: title} from <topic folder>/titles.json (the names the laptop's pages show); {} if none."""
    try:
        titles = json.loads((Path(content) / folder / TITLES_LIST).read_text(encoding="utf-8")).get("titles") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(titles, dict):
        return {}
    return {str(k).strip("/"): str(v.get("title") or "") for k, v in titles.items()
            if isinstance(v, dict) and v.get("title")}


def page_title(rel, titles, item_title=""):
    """A PDF's name in the search (DEV A1 2026-12-19, Q4): its own name on the pages, then the book it is part of
    ("Chapter 3: A woman's body in pregnancy · A Book for Midwives"): the nearest titled folder above it, else the
    item's title. "" when titles.json does not name the PDF."""
    own = titles.get(rel, "")
    if not own:
        return ""
    parts = rel.split("/")[:-1]
    book = next((titles[k] for k in ("/".join(parts[:n]) for n in range(len(parts), 0, -1)) if titles.get(k)),
                item_title)
    return f"{own} · {book}" if book and book.lower() != own.lower() else own


def fallback_title(item, rel):
    """Title for a PDF without a useful Title of its own: 'USDA canning guide: guide 1'."""
    short = item.split(" (")[0].strip()
    return f"{short}: {pretty(rel)}" if short else pretty(rel)


def png_48():
    """A plain 48x48 PNG (the ZIM illustration zimwriterfs requires): a red cross on white."""
    rows = []
    for y in range(48):
        row = bytearray([0])             # filter byte
        for x in range(48):
            cross = (18 <= x < 30 and 6 <= y < 42) or (18 <= y < 30 and 6 <= x < 42)
            row += bytes((200, 30, 30) if cross else (255, 255, 255))
        rows.append(bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 48, 48, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font-family:sans-serif;max-width:50em;margin:1em auto;padding:0 1em;line-height:1.4}}
.where{{background:#f3f3f3;padding:.6em;border-radius:6px}} pre{{white-space:pre-wrap;font-family:inherit}}</style>
</head><body>
<h1>{title}</h1>
<p class="where">{item}<br>File on the drive: <b>{rel}</b>{page_part}<br>
<a href="{href}">Open the PDF{at_page}</a> ({how}otherwise open the file from its folder)</p>
{body}
</body></html>
"""


HOW_TEXT = "works on the bootable laptop; "
# Embedded: Kiwix desktop asks "Save or Open file" and opens the PDF in the computer's PDF app at page 1.
HOW_EMBEDDED = "on the bootable laptop it opens at that page; in a Kiwix app choose Open file{go}; "


def page_html(title, item, rel, page, text, ocr=False, embedded=False):
    href = FILES_URL + "/".join(_quote(p) for p in rel.split("/")) + (f"#page={page}" if page else "")
    note = "<p><i>This text was read from a scanned page by a computer and may contain mistakes.</i></p>\n" if ocr else ""
    body = note + (f"<pre>{html.escape(text.strip())}</pre>" if text.strip() else "")
    return PAGE.format(title=html.escape(title), item=html.escape(item), rel=html.escape(rel),
                       page_part=f", page {page}" if page else "", href=html.escape(href),
                       at_page=f" at page {page}" if page else "", body=body,
                       how=HOW_EMBEDDED.format(go=f", then go to page {page}" if page and page > 1 else "")
                       if embedded else HOW_TEXT)


def _quote(part):
    return quote(part, safe="")


def write_site(site, category, docs, content=None):
    """Write the HTML folder for one category. docs: [{"rel", "item", "title", "pages", "ocr"}]. Returns entry count.

    With content (the info_partition folder), each text PDF is embedded too, at files/<rel>: a hard link to the
    real file in the download store (zimwriterfs turns symlinks into redirects or skips them), or a copy when
    the build folder spans two disks.
    """
    site.mkdir(parents=True)
    embed = content is not None and category not in NAME_ONLY
    (site / "illustration.png").write_bytes(png_48())
    count = 0
    index = []
    for d_num, doc in enumerate(docs, 1):
        title = doc["title"]
        if doc["pages"] is None:                     # name only (maps)
            name = f"d{d_num:04d}.html"
            (site / name).write_text(page_html(title, doc["item"], doc["rel"], None, ""))
            index.append((name, title, doc["rel"]))
            count += 1
            continue
        first = None
        for p_num, text in enumerate(doc["pages"], 1):
            if letters(text) == 0:
                continue                             # nothing to find on a blank page
            name = f"d{d_num:04d}-p{p_num:04d}.html"
            first = first or name
            (site / name).write_text(page_html(f"{title}, page {p_num}", doc["item"], doc["rel"], p_num, text,
                                               ocr=p_num in doc["ocr"], embedded=embed))
            count += 1
        if first and embed:
            target = site / EMBED_DIR / doc["rel"]
            target.parent.mkdir(parents=True, exist_ok=True)
            source = (Path(content) / doc["rel"]).resolve()
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
        if first:
            index.append((first, title, doc["rel"]))
    links = "\n".join(f'<li><a href="{n}">{html.escape(t)}</a> <small>({html.escape(r)})</small></li>'
                      for n, t, r in sorted(index, key=lambda x: x[1].lower()))
    (site / "index.html").write_text(
        f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>{CATEGORIES[category]} PDFs</title>'
        f'</head><body><h1>{CATEGORIES[category]} PDFs on this drive</h1>\n<p>Use the search box to find a word in '
        f'any of these PDFs.</p>\n<ul>\n{links}\n</ul></body></html>\n')
    return count


def build_zim(zimwriterfs, site, category, out, embedded=False):
    label = CATEGORIES[category]
    tail = ("The PDFs themselves are inside too: a result's Open the PDF link opens them." if embedded
            else "Open the PDF itself from its folder.")
    cmd = [zimwriterfs, "--welcome=index.html", "--illustration=illustration.png", "--language=eng",
           f"--title={label} PDFs (search)",
           f"--description=Text of the {label.lower()} PDFs on this drive, for searching",
           f"--longDescription=Every page of the {label.lower()} PDFs on this drive as text, so a search finds the "
           f"book and page. {tail}",
           "--creator=emergency-info", "--publisher=emergency-info", f"--name=emergency-info_pdf-text_{category}",
           f"--tags=_category:{category};emergency-info;pdf-text", str(site), str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"zimwriterfs failed: {(proc.stderr or proc.stdout).strip()[-800:]}")


# ------------------------------------------------------------------------------------------------
# Whole staging folder


def find_pdfs(content, folder):
    """PDFs under content/folder, following symlinks: sorted [path relative to content]."""
    out = []
    top = content / folder
    for dirpath, dirnames, filenames in os.walk(top, followlinks=True):
        dirnames.sort()
        for name in filenames:
            if name.lower().endswith(".pdf"):
                out.append((Path(dirpath) / name).relative_to(content).as_posix())
    return sorted(out)


def item_for(rel, items, content=None):
    """The manifest item whose dest holds rel (longest dest wins). Several items often share one dest (all the
    loose PDFs in 01-medical/pdf/, for example): then the staging link names the item, since it points into
    downloads/<item id>/ (DEV VM check 2026-12-16: the Red Cross manual was filed under Psychological First Aid,
    the first item with that dest)."""
    best = []
    for it in items:
        dest = it["dest"].strip("/") + "/"
        if not rel.startswith(dest):
            continue
        if not best or len(dest) > len(best[0]["dest"].strip("/")) + 1:
            best = [it]
        elif len(dest) == len(best[0]["dest"].strip("/")) + 1:
            best.append(it)
    if len(best) > 1 and content is not None:
        try:
            parts = Path(os.path.realpath(Path(content) / rel)).parts
        except OSError:
            parts = ()
        for it in best:
            if it.get("id") and it["id"] in parts:
                return it
    return best[0] if best else None


def read_pdfs(content, pdfs, digests, found, work, log, jobs=1):
    """extract() every PDF once per checksum (the same PDF in two items is read once), `jobs` PDFs at a time.
    Returns {digest: result, or the exception that reading it raised}."""
    first = {}
    for rel, digest in zip(pdfs, digests):
        first.setdefault(digest, rel)
    slots = Slots(jobs)

    def one(digest):
        try:
            return extract(content / first[digest], digest, found, work / "pdf-text", log, slots)
        except (RuntimeError, OSError, subprocess.SubprocessError) as err:
            return err
    if slots.jobs > 1 and len(first) > 1:
        with ThreadPoolExecutor(max_workers=min(slots.jobs, len(first))) as pool:
            return dict(zip(first, pool.map(one, first)))
    return {digest: one(digest) for digest in first}


def index_profile(content, folders, items, work, hasher, found, log, force=False, embed=False, jobs=1):
    """Build or refresh the PDF text ZIM of every category in one staging folder.

    content: <root>/staging/<profile>/info_partition; folders: manifest "folders" ({category: "01-medical/"});
    items: the profile's manifest items; work: <root>/work; hasher(path) -> sha256.
    embed: put the text PDFs inside the ZIMs too (manifest profile `embed_pdfs`).
    jobs: PDFs read, and OCR pages run, at once (DEV A1 2026-12-13: every core by default in `stage.py index`).
    Returns a summary dict per category: {"pdfs", "pages", "ocr", "no_text", "zim", "size", "built", "embedded"}.
    """
    summary = {}
    work.mkdir(parents=True, exist_ok=True)
    for category in CATEGORIES:
        folder = str(folders.get(category, "")).strip("/")
        if not folder:
            continue
        out = content / folder / zim_name(category)
        pdfs = find_pdfs(content, folder)
        if not pdfs:
            if out.is_file() and not out.is_symlink():
                out.unlink()
                log(f"  {folder}: no PDFs; removed the old {out.name}")
            continue
        digests = [hasher(content / rel) for rel in pdfs]
        embedded = bool(embed) and category not in NAME_ONLY
        titles = drive_titles(content, folder)
        stamp = hashlib.sha256(json.dumps([CACHE_VERSION, STAMP_VERSION, category in NAME_ONLY,
                                           bool(found.get("tesseract")), embedded,
                                           list(zip(pdfs, digests)), sorted(titles.items())]).encode()).hexdigest()
        stamp_file = work / "pdf-index" / f"{content.parent.name}-{category}.stamp"
        info = {"pdfs": len(pdfs), "pages": 0, "ocr": 0, "no_text": 0, "zim": out, "built": False,
                "embedded": embedded}
        if not force and out.is_file() and stamp_file.is_file() and stamp_file.read_text() == stamp:
            info["size"] = out.stat().st_size
            info["note"] = "unchanged"
            summary[category] = info
            log(f"  {folder}: {len(pdfs)} PDFs unchanged; kept {out.name}")
            continue
        log(f"  {folder}: {len(pdfs)} PDFs")
        got_text = {} if category in NAME_ONLY else read_pdfs(content, pdfs, digests, found, work, log, jobs)
        docs = []
        for rel, digest in zip(pdfs, digests):
            it = item_for(rel, items, content)
            item = it["name"] if it else ""
            named = page_title(rel, titles, str(it.get("title") or "") if it else "")
            if category in NAME_ONLY:
                docs.append({"rel": rel, "item": item, "title": named or fallback_title(item, rel), "pages": None,
                             "ocr": []})
                continue
            got = got_text.get(digest)
            if isinstance(got, Exception):
                log(f"    WARNING: could not read {rel}: {got}")
                continue
            docs.append({"rel": rel, "item": item, "title": named or got["title"] or fallback_title(item, rel),
                         "pages": got["pages"], "ocr": got["ocr"]})
            info["pages"] += len(got["pages"])
            info["ocr"] += len(got["ocr"])
            info["no_text"] += len(got["no_text"])
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            site = Path(tmp) / "site"
            entries = write_site(site, category, docs, content if embedded else None)
            part = Path(tmp) / out.name
            build_zim(found["zimwriterfs"], site, category, part, embedded)
            if out.is_symlink():
                out.unlink()
            shutil.move(str(part), str(out))
        stamp_file.parent.mkdir(parents=True, exist_ok=True)
        stamp_file.write_text(stamp)
        info.update(built=True, size=out.stat().st_size, entries=entries)
        summary[category] = info
    return summary
