#!/usr/bin/env python3
"""Write a small sample of drive content for the emergency-info test container.

    make_sample.py DIR

DIR gets the same folder layout as info_partition (PLAN.md): START-HERE.pdf, 00-apps/, 01-medical/ ..
05-wikipedia/ and CHECKSUMS.sha256, with tiny made-up PDFs and, when zimwriterfs (apt zim-tools) is
installed, tiny real ZIM files that kiwix-serve can open. Nothing is downloaded; every file is written
here. It is not real medical or other advice: each page says "Sample".

The mix is chosen to show every kind of tile and page the page builder makes:
  medical    a ZIM and PDFs in two folders  -> topic page with Kiwix books and PDFs
  maps       one PDF, the street map page    -> topic page with the street map and the PDF
  repair     PDFs in a subfolder             -> topic page and PDF shelf groups
  food       a ZIM and PDFs                  -> topic page
  wikipedia  a ZIM                           -> tile opens the book in Kiwix directly

Medical and repair also get a small "PDF text" ZIM (pdf-text-<topic>.zim) like the ones `stage.py index`
makes (content/pdf_index.py), so the whole-drive search finds words inside the sample PDFs and offers
"Open the PDF at page N".

Maps also get the street map page (content/map-viewer/, copied as `stage.py link` does) with two made-up
map files of an invented town, "Sampleton" (content/map_sample.py), its house numbers
(content/address_index.py) and its place-name search index (content/map_search.py), so the page's files, HTTP Range on .pmtiles and the search files can be tested.
MapLibre and the other map libraries are downloaded by `stage.py`, not here, so in the container the map
page loads but draws no map (the screenshots in the PR come from a staged folder).

Standard library only (it runs in the container and in the offline tests).
"""
import argparse
import hashlib
import html
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from urllib.parse import quote

# map_search.py, map_sample.py, address_index.py and map-viewer/ sit beside this file in the container
# (Containerfile) and in content/ in the repo.
HERE = Path(__file__).resolve().parent
CONTENT_SRC = HERE if (HERE / "map_search.py").is_file() else HERE.parent.parent / "content"
sys.path.insert(0, str(CONTENT_SRC))
import map_sample  # noqa: E402  pylint: disable=wrong-import-position
import map_search  # noqa: E402  pylint: disable=wrong-import-position

MAP_VIEWER_FILES = ("index.html", "map.js", "map.css", "search.js")    # as content/stage.py

PDFS = {
    "START-HERE.pdf": "START HERE (sample). The real guide goes here.",
    "01-medical/hesperian/sample-where-there-is-no-doctor.pdf": "Sample book: Where There Is No Doctor",
    "01-medical/army/sample-first-aid-manual.pdf": "Sample manual: first aid",
    "02-maps/topo/sample-camden-county-topo.pdf": "Sample topo map: Camden County",
    "03-repair/engines/sample-small-engine-repair.pdf": "Sample guide: small engine repair",
    "03-repair/water/sample-water-filter.pdf": "Sample guide: build a water filter",
    "04-food/canning/sample-home-canning-guide.pdf": "Sample guide: home canning",
    "04-food/gardening/sample-rutgers-vegetable-planting.pdf": "Sample fact sheet: vegetable planting",
}

# (path, title, description, {article file: (title, text)})
ZIMS = [
    ("01-medical/sample_medicine_2026-12.zim", "Sample medicine", "Sample first-aid articles",
     {"index.html": ("Sample medicine", "Sample articles. Open one below."),
      "Bleeding.html": ("Bleeding", "Sample text: press firmly on the wound with a clean cloth."),
      "Burns.html": ("Burns", "Sample text: cool the burn with clean running water.")}),
    ("04-food/sample_cooking_2026-12.zim", "Sample cooking", "Sample cooking questions and answers",
     {"index.html": ("Sample cooking", "Sample articles. Open one below."),
      "Rice.html": ("Cooking rice", "Sample text: one part rice, two parts water.")}),
    ("05-wikipedia/sample_wikipedia_2026-12.zim", "Sample Wikipedia", "A few sample encyclopedia articles",
     {"index.html": ("Sample Wikipedia", "Sample articles. Open one below."),
      "New_Jersey.html": ("New Jersey", "Sample text: a state in the northeastern United States."),
      "Maine.html": ("Maine", "Sample text: the northernmost state in New England.")}),
]

# PDF text ZIMs, in the page format of content/pdf_index.py (tests/test_make_sample.py checks the link
# matches): (path, topic title, [(PDF on the drive, page, text)]).
PDF_TEXT_ZIMS = [
    ("01-medical/pdf-text-medical.zim", "Medical",
     [("01-medical/hesperian/sample-where-there-is-no-doctor.pdf", 1,
       "Sample page: a burn that blisters needs clean water and a loose clean cloth. Watch the wound."),
      ("01-medical/army/sample-first-aid-manual.pdf", 1,
       "Sample page: stop bleeding by pressing on the wound.")]),
    ("03-repair/pdf-text-repair.zim", "Repair",
     [("03-repair/engines/sample-small-engine-repair.pdf", 1,
       "Sample page: check the spark plug and the fuel before taking the engine apart.")]),
]

MARKER = ".emergency-info-sample"
APPS_NOTE = "Sample: the real drive has the Kiwix reader installers here.\n"


def pdf_bytes(text):
    """A minimal valid one-page PDF showing text (ASCII only)."""
    text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 18 Tf 50 720 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def png_48():
    """A plain 48x48 PNG: the illustration every ZIM must have."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\x00" + b"\x1b\x5e\x9e" * 48 for _ in range(48))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 48, 48, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def article(title, text, links):
    items = "".join(f'<li><a href="{href}">{name}</a></li>' for href, name in links)
    return (f"<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>{title}</title></head>"
            f"<body><h1>{title}</h1><p>{text}</p><ul>{items}</ul></body></html>\n")


def make_zim(zimwriterfs, dest, title, description, pages):
    with tempfile.TemporaryDirectory(prefix="sample-zim-") as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        links = [(name, t) for name, (t, _x) in pages.items() if name != "index.html"]
        for name, (t, text) in pages.items():
            (src / name).write_text(article(t, text, links if name == "index.html" else
                                            [("index.html", "Back to the list")]), encoding="utf-8")
        (src / "illustration.png").write_bytes(png_48())
        cmd = [zimwriterfs, "--welcome=index.html", "--illustration=illustration.png",
               "--language=eng", f"--title={title}", f"--description={description}",
               f"--longDescription={description}. Made-up sample content for testing, not real advice.",
               "--creator=emergency-info sample", "--publisher=emergency-info sample",
               f"--name={dest.stem}", str(src), str(dest)]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


PDF_TEXT_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title></head><body>
<h1>{title}</h1>
<p class="where">Sample item<br>File on the drive: <b>{rel}</b>, page {page}<br>
<a href="{href}">Open the PDF at page {page}</a> (works on the bootable laptop; otherwise open the file from its folder)</p>
<pre>{text}</pre>
</body></html>
"""


def pdf_text_href(rel, page):
    """Same link as content/pdf_index.py page_html: /files/<path>#page=N."""
    return "/files/" + "/".join(quote(p, safe="") for p in rel.split("/")) + f"#page={page}"


def make_pdf_text_zim(zimwriterfs, dest, label, pages):
    with tempfile.TemporaryDirectory(prefix="sample-zim-") as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        links = []
        for num, (rel, page, text) in enumerate(pages, 1):
            name = f"d{num:04d}-p{page:04d}.html"
            title = f"{Path(rel).stem.replace('-', ' ')}, page {page}"
            (src / name).write_text(PDF_TEXT_PAGE.format(
                title=html.escape(title), rel=html.escape(rel), page=page,
                href=html.escape(pdf_text_href(rel, page)), text=html.escape(text)), encoding="utf-8")
            links.append(f'<li><a href="{name}">{html.escape(title)}</a></li>')
        (src / "index.html").write_text(
            f"<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>{label} PDFs</title></head><body>"
            f"<h1>{label} PDFs on this drive</h1><ul>{''.join(links)}</ul></body></html>\n", encoding="utf-8")
        (src / "illustration.png").write_bytes(png_48())
        cmd = [zimwriterfs, "--welcome=index.html", "--illustration=illustration.png", "--language=eng",
               f"--title={label} PDFs (search)", f"--description=Text of the {label.lower()} PDFs (sample)",
               f"--longDescription=Every page of the sample {label.lower()} PDFs as text, for searching.",
               "--creator=emergency-info", "--publisher=emergency-info",
               # The real ones use this name too; kiwix-serve still names the book after the file.
               f"--name=emergency-info_pdf-text_{label.lower()}", str(src), str(dest)]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def write_checksums(root):
    lines = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name not in ("CHECKSUMS.sha256", MARKER)):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(root).as_posix()}\n")
    (root / "CHECKSUMS.sha256").write_text("".join(lines), encoding="utf-8")


def make_sample(root, zimwriterfs=None, log=print):
    """Write the sample into root (created if missing). Returns the number of ZIMs written."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    # Marks the folder as a sample, so test-container.sh may delete and rewrite it. Hidden files are
    # skipped by the page builder.
    (root / MARKER).write_text("made by phase2/container/make_sample.py\n", encoding="utf-8")
    for rel, text in PDFS.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pdf_bytes(text))
    (root / "00-apps").mkdir(exist_ok=True)
    (root / "00-apps" / "README.txt").write_text(APPS_NOTE, encoding="utf-8")
    make_sample_maps(root)
    zims = 0
    if zimwriterfs is None:
        zimwriterfs = shutil.which("zimwriterfs")
    if zimwriterfs:
        for rel, title, description, pages in ZIMS:
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                dest.unlink()
            make_zim(zimwriterfs, dest, title, description, pages)
            zims += 1
        for rel, label, pages in PDF_TEXT_ZIMS:
            dest = root / rel
            if dest.exists():
                dest.unlink()
            make_pdf_text_zim(zimwriterfs, dest, label, pages)
            zims += 1
    else:
        for rel, *_rest in ZIMS:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
        log("make_sample: zimwriterfs not found (apt zim-tools), so no sample ZIM files")
    write_checksums(root)
    return zims


def make_sample_maps(root):
    """Sample street maps, house numbers, the map page and its search index, laid out as `stage.py link` and
    `index` do."""
    maps = map_sample.write_sample_maps(root / "02-maps" / "streets")
    maps.append(map_sample.write_sample_terrain(root / "02-maps" / "streets"))   # for the Terrain button
    viewer = root / "02-maps" / "viewer"
    viewer.mkdir(parents=True, exist_ok=True)
    for name in MAP_VIEWER_FILES:
        shutil.copyfile(CONTENT_SRC / "map-viewer" / name, viewer / name)
    lat, lon = map_sample.CENTER
    map_sample.write_sample_addresses(root / map_search.ADDRESS_DIR)              # house numbers (usb128 and up)
    config = {"maps": [f"../streets/{m.name}" for m in sorted(maps)], "start": {"lat": lat, "lon": lon, "zoom": 13.0},
              "addresses": "../house-numbers/index.json"}
    (viewer / "maps.json").write_text(json.dumps(config, indent=1) + "\n", encoding="utf-8")
    map_search.index_profile(root, log=lambda *_: None, force=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dir", help="folder to write the sample content into")
    args = ap.parse_args(argv)
    zims = make_sample(args.dir)
    print(f"make_sample: wrote {len(PDFS)} PDFs and {zims} ZIM files into {args.dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
