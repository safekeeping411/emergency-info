#!/usr/bin/env python3
"""Tests for the Phase 2 boot-time page builder (phase2/rootfs/usr/local/lib/emergency-info/build_pages.py).

Offline: a fake drive folder in a temp directory and a fake kiwix-manage. No root needed.

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import hashlib
import html
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
LIB = REPO / "phase2" / "rootfs" / "usr" / "local" / "lib" / "emergency-info"
sys.path.insert(0, str(LIB))
sys.dont_write_bytecode = True
import build_pages  # noqa: E402  pylint: disable=wrong-import-position

# A fake kiwix-manage: "kiwix-manage LIBRARY add ZIM" appends a <book> to LIBRARY. A ZIM whose name
# contains "broken" is refused, like a damaged file.
FAKE_KIWIX_MANAGE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import sys, xml.etree.ElementTree as ET
    from pathlib import Path
    lib, cmd, zim = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    assert cmd == "add"
    if "broken" in zim:
        print("cannot open zim", file=sys.stderr)
        sys.exit(1)
    root = ET.parse(lib).getroot() if lib.exists() else ET.Element("library")
    stem = Path(zim).stem
    title, about = "Title of " + stem, "About " + stem + " & more"
    if stem.startswith("gutenberg_en_lcc-"):    # like the real ones: one title, the subject in the description
        code = stem.split("_")[2][4:]
        title = "Project Gutenberg Library"
        about = {"f": "History of the Americas"}.get(code, "Project Gutenberg books: " + {
            "s": "Agriculture", "r": "Medicine", "t": "Technology", "v": "Naval science"}.get(code, code.upper()))
    ET.SubElement(root, "book", id=stem, path=zim, title=title, description=about,
                  language="mul" if "_mul_" in stem else "eng")
    ET.ElementTree(root).write(lib)
    """)


def snapshot(root):
    snap = {}
    for p in sorted(Path(root).rglob("*")):
        st = p.lstat()
        data = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() and not p.is_symlink() else ""
        snap[str(p)] = (st.st_mode, st.st_size, st.st_mtime_ns, data)
    return snap


class PageBuilderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.content = self.tmp / "info"
        self.out = self.tmp / "run" / "www"
        self.library = self.tmp / "run" / "library.xml"
        self.manage = self.tmp / "kiwix-manage"
        self.manage.write_text(FAKE_KIWIX_MANAGE)
        self.manage.chmod(self.manage.stat().st_mode | stat.S_IXUSR)
        self.logs = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def make(self, rel, data=b"x"):
        path = self.content / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def build(self, **kw):
        return build_pages.build(self.content, self.out, kiwix_manage=self.manage, library=self.library,
                                 log=self.logs.append, **kw)

    def read(self, name):
        return (self.out / name).read_text(encoding="utf-8")

    # -- layout --------------------------------------------------------------------------------------

    def test_folders_match_manifest(self):
        manifest = yaml.safe_load((REPO / "content" / "manifest.yaml").read_text())
        folders = {k: v.rstrip("/") for k, v in manifest["folders"].items()}
        self.assertEqual(folders.pop("apps"), build_pages.APPS_FOLDER)
        self.assertEqual(folders, {key: folder for key, folder, _t, _b in build_pages.SECTIONS})

    def test_sections_in_priority_order(self):
        keys = [key for key, *_ in build_pages.SECTIONS]
        self.assertEqual(keys, ["medical", "maps", "repair", "food", "wikipedia"])
        self.make("01-medical/a.pdf")
        self.build()
        page = self.read("index.html")
        positions = [page.index(f'id="s-{k}"') for k in keys]
        self.assertEqual(positions, sorted(positions))

    def test_home_page_greeting_and_tiles(self):
        for folder in ("01-medical", "02-maps", "03-repair", "04-food", "05-wikipedia"):
            self.make(f"{folder}/a.pdf")
        self.build()
        page = self.read("index.html")
        self.assertIn('<h1 class="name">Emergency Info</h1>', page)              # in the top bar
        self.assertIn("No Internet needed. Everything here runs from the bootable USB flash drive.", page)  # DEV A1 2026-12-15
        self.assertIn('<link rel="icon" type="image/png" href="/icon-96.png">', page)               # DEV A3 2026-12-15
        self.assertIn('<link rel="apple-touch-icon" href="/icon-180.png">', page)
        self.assertIn('<span class="mark"><img src="/icon-96.png" alt=""></span>', page)
        self.assertNotIn("stored on this laptop", page)
        for name in build_pages.ICON_FILES:                                      # the icon files are served too
            self.assertEqual((self.out / name).read_bytes()[:4], b"\x89PNG", name)
        self.assertIn('<a class="card" id="s-medical" href="/medical.html">', page)    # Help now is there
        self.assertIn('<a class="card" id="s-maps" href="/files/02-maps/a.pdf">', page)       # one thing: direct
        self.assertEqual(page.count('<a class="card"'), 4)
        for title in ("Medical help", "Maps", "Repair guides", "Food and gardening"):
            self.assertIn(f'<span class="name">{title}</span>', page)
        # No books, so no Wikis and collections view: the compact card opens the topic's one PDF (DEV A1 2026-12-13).
        self.assertIn('<a class="card compact" id="s-wikipedia" href="/files/05-wikipedia/a.pdf">', page)
        self.assertIn('<span class="name">Encyclopedia and wikis</span>', page)

    def test_home_page_links_permissions(self):
        # PERMISSIONS.txt sits at the top of the drive (stage.py link); the home page links it when present.
        self.make("01-medical/a.pdf")
        self.build()
        self.assertNotIn("About permissions", self.read("index.html"))
        self.make("PERMISSIONS.txt", b"ABOUT PERMISSIONS\n")
        self.build()
        self.assertIn('<a href="/files/PERMISSIONS.txt">About permissions</a>', self.read("index.html"))

    # -- content -------------------------------------------------------------------------------------

    def test_topic_page_lists_books_and_pdfs(self):
        self.make("01-medical/wikipedia_en_medicine_maxi_2026-01.zim")
        self.make("01-medical/hesperian/Where There Is No Doctor.pdf")
        self.build()
        home = self.read("index.html")
        self.assertIn('href="/medical.html"', home)                       # two things: topic page
        self.assertIn("1 book and 1 PDF guide", home)
        topic = self.read("medical.html")
        self.assertIn('href="/kiwix/viewer#wikipedia_en_medicine_maxi_2026-01"', topic)
        self.assertIn("Title of wikipedia_en_medicine_maxi_2026-01", topic)
        self.assertIn("About wikipedia_en_medicine_maxi_2026-01 &amp; more", topic)   # escaped
        self.assertIn('href="/files/01-medical/hesperian/Where%20There%20Is%20No%20Doctor.pdf"', topic)
        self.assertIn('<h3 id="f-hesperian">hesperian</h3>', topic)
        self.assertEqual(topic.count("Back to home"), 1)                 # the bar has Home instead
        self.assertTrue(self.library.is_file())

    def test_start_here_row_on_topic_page(self):
        # start-here.json comes from `stage.py link` (manifest start_here, DEV 2026-12-08). A ZIM opens the
        # Kiwix book, a PDF opens the PDF, a folder jumps to its list; entries not on the drive are left out.
        self.make("01-medical/wikimed_2026-10.zim")
        self.make("01-medical/pdf/first-aid.pdf")
        self.make("01-medical/pdf/wtnd/en_wtnd_2026/ch01.pdf")
        self.make("01-medical/other_2026-01.zim")
        self.make("01-medical/start-here.json", json.dumps({"start_here": [
            {"id": "a", "name": "Where There Is No Doctor", "path": "01-medical/pdf/wtnd"},
            {"id": "b", "name": "First aid manual", "path": "01-medical/pdf/first-aid.pdf"},
            {"id": "c", "name": "WikiMed", "path": "01-medical/wikimed_2026-10.zim"},
            {"id": "d", "name": "Gone", "path": "01-medical/gone.pdf"},
            {"id": "e", "name": "Elsewhere", "path": "03-repair/x.pdf"},
        ]}).encode())
        self.build()
        topic = self.read("medical.html")
        start = topic[topic.index('<section class="start fgroup">'):]
        start = start[:start.index("</section>")]
        self.assertLess(topic.index("Start here"), topic.index("<h2 class=\"part\">Books</h2>"))
        self.assertIn('<a href="/medical.html#f-pdf-wtnd-en-wtnd-2026">Where There Is No Doctor</a>', start)
        self.assertIn('id="f-pdf-wtnd-en-wtnd-2026"', topic)                 # the anchor exists
        self.assertIn('<a href="/files/01-medical/pdf/first-aid.pdf">First aid manual</a>', start)
        self.assertIn('<a href="/kiwix/viewer#wikimed_2026-10">Title of wikimed_2026-10</a>', start)
        self.assertNotIn("Gone", start)
        self.assertNotIn("Elsewhere", start)
        self.assertNotIn("other_2026-01", start)
        self.assertLess(start.index("Where There"), start.index("First aid"))   # the list's order is kept
        self.assertNotIn("Start here", self.read("repair.html"))
        # Second pass (DEV A1 2026-12-13): Start here is a set of cards with a kind and size label; a PDF has Save.
        self.assertIn('<span class="tag t-folder">1 PDF · ', start)
        self.assertIn('<span class="tag t-book">Book · ', start)
        self.assertIn('href="/files/01-medical/pdf/first-aid.pdf?download=1" '
                      'aria-label="Save First aid manual to this device"', start)

    def test_damaged_start_here_list_is_ignored(self):
        self.make("01-medical/a.pdf")
        self.make("01-medical/start-here.json", b"{not json")
        self.build()
        self.assertNotIn("Start here", self.read("medical.html"))
        self.assertIn("a.pdf", self.read("medical.html"))

    def test_tile_opens_single_content_directly(self):
        self.make("05-wikipedia/wikipedia_en_all_nopic_2026-01.zim")
        self.make("04-food/canning_guide.pdf")
        self.build()
        home = self.read("index.html")
        # The encyclopedia's compact card opens the Wikis and collections view instead (DEV A1 2026-12-13).
        self.assertIn('id="s-wikipedia" href="/#by-collection" data-view="collection"', home)
        self.assertIn('id="s-food" href="/files/04-food/canning_guide.pdf"', home)

    def test_every_page_links_home_and_all_links_are_absolute(self):
        self.make("01-medical/a.zim")
        self.make("03-repair/b.pdf")
        self.build(hotspot_ssid="X")
        for name in ("medical.html", "maps.html", "repair.html", "food.html", "wikipedia.html",
                     "pdfs.html", "phone.html"):
            page = self.read(name)
            self.assertIn('<a class="brand" href="/">', page, name)              # the bar's name and Home button
            self.assertRegex(page, r'<a (class="here" )?href="/"( aria-current="page")?><svg', name)
            if name != "phone.html":
                self.assertIn('href="/">&larr; Back to home', page, name)
        for name in (n for n in os.listdir(self.out) if not n.endswith(".png")):
            for href in re.findall(r'href="([^"]*)"', self.read(name)):
                self.assertTrue(href.startswith("/"), f"{name}: relative link {href}")

    def test_missing_folders_share_one_line(self):
        # DEV A1 2026-12-10 (home page item 7): no big grey tiles for topics not on the drive, one short line.
        self.make("01-medical/a.pdf")
        self.make("04-food/empty-folder/.keep")
        self.build()
        page = self.read("index.html")
        self.assertNotIn("tile off", page)
        self.assertEqual(page.count('<a class="card'), 1)
        line = page[page.index('<p class="notondrive">'):]
        line = line[:line.index("</p>")]
        self.assertEqual(line, '<p class="notondrive">Not on this drive: <span id="s-maps">Maps</span>, '
                               '<span id="s-repair">Repair guides</span>, <span id="s-food">Food and gardening'
                               '</span>, <span id="s-wikipedia">Wikipedia</span>.')
        self.assertNotIn('id="no-drive"', page)
        self.assertIn("Not on this drive.", self.read("maps.html"))
        self.make("02-maps/a.pdf")
        self.make("03-repair/a.pdf")
        self.make("04-food/a.pdf")
        self.make("05-wikipedia/a.pdf")
        self.build()
        self.assertNotIn("<p class=\"notondrive\">", self.read("index.html"))

    def test_no_drive_at_all(self):
        build_pages.build(self.tmp / "nothing-mounted", self.out, log=self.logs.append)
        page = self.read("index.html")
        self.assertIn('id="no-drive"', page)
        self.assertIn("The information drive was not found.", page)
        self.assertNotIn('class="cards"', page)
        self.assertEqual(page.count("<span id=\"s-"), 5)
        self.assertIn("Help now", page)                       # the emergency cards need no drive
        self.assertTrue(any("content folder not found" in m for m in self.logs))

    def test_map_page_link_only_when_present(self):
        self.make("02-maps/streets/northeast.pmtiles")
        self.make("02-maps/topo/quad.pdf")
        self.build()
        self.assertIn("Street maps: not on this drive.", self.read("maps.html"))
        self.make(build_pages.MAP_PAGE, b"<html></html>")
        self.build()
        topic = self.read("maps.html")
        self.assertIn('href="/files/02-maps/viewer/index.html"', topic)
        self.assertNotIn("Street maps: not on this drive.", topic)

    # -- home page quick wins (DEV A1 2026-12-10: items 1, 2, 3, 6 and 7) ---------------------------

    def test_help_now_box_starts_the_medical_page_and_opens_each_card(self):
        # DEV A1 2026-12-13 (per his UI concept): the Help now buttons are on the Medical page, first thing under
        # its title; the home page's red banner opens that page.
        self.make("01-medical/wikimed_2026-10.zim")
        self.build()
        home = self.read("index.html")
        self.assertNotIn("/help.html#", home)
        medical = self.read("medical.html")
        cards = build_pages.usable_cards(build_pages.load_ask_data())
        self.assertEqual(len(cards), 9)
        row = medical[medical.index('<section class="helpnow" id="help-now">'):]
        row = row[:row.index("</section>")]
        self.assertIn("Help now</h2>", row)
        self.assertLess(medical.index("<h1>Medical help</h1>"), medical.index('id="help-now"'))
        self.assertLess(medical.index('id="help-now"'), medical.index("Books</h2>"))
        links = re.findall(r'<a href="/help.html#(e-[a-z-]+)"><span class="hi"><svg[^>]*>.*?</svg></span>'
                           r'<span class="bt"><b>([^<]+)</b>', row)
        self.assertEqual([i for i, _l in links], ["e-" + c["id"] for c in cards])     # every card, in order
        self.assertIn(("e-bleeding", "Heavy bleeding"), links)
        self.assertTrue(all(len(label) <= 20 for _i, label in links), "button labels stay short")
        # Under the label, the card's full title when it says more (second pass, DEV A1 2026-12-13).
        self.assertIn("<b>Chest pain</b><small>Chest pain (possible heart attack)</small>", row)
        self.assertIn("<b>Heavy bleeding</b></span>", row)                  # same words: no second line
        self.assertEqual(row.count('<span class="hi"><svg'), 9)                 # an icon on every button
        helppage = self.read("help.html")
        for card in cards:
            self.assertIn(f'<section class="emergency" id="e-{card["id"]}"><h2>', helppage)
            for step in card["steps"]:
                self.assertIn(f"<li>{html.escape(step)}</li>", helppage)
        self.assertIn('<a href="/ask.html?q=bleeding">Read about bleeding in the books</a>', helppage)
        # Portugal, the second region (DEV A1 2026-12-16): its numbers on the sheet by the phone.
        self.assertIn("Call 911 (112 in Portugal) if any phone works.", helppage)
        self.assertIn("<b>In Portugal:</b> emergency 112", helppage)
        self.assertIn("poison line (CIAV): 800 250 250", helppage)
        # Works with scripts off, and prints: the only scripts are the Day / Night and Text size ones (DEV 2026-12-13).
        self.assertEqual(helppage.count("<script"), 3)
        self.assertIn(build_pages.TEXT_SCRIPT, helppage)
        self.assertIn(build_pages.HEAD_SCRIPT, helppage)
        self.assertIn(build_pages.THEME_SCRIPT, helppage)
        self.assertIn('href="/">&larr; Back to home', helppage)

    def test_help_page_without_books_has_no_ask_links(self):
        self.make("01-medical/a.pdf")
        build_pages.build(self.content, self.out, log=self.logs.append)     # no kiwix-manage: no books
        helppage = self.read("help.html")
        self.assertIn('id="e-choking"', helppage)
        self.assertNotIn("/ask.html", helppage)

    def test_medicine_buttons_on_home_and_medical_page(self):
        self.make("01-medical/wikimed_2026-10.zim")
        self.build()
        self.assertNotIn("Compare two medicines", self.read("index.html"))
        self.assertNotIn("Compare two medicines", self.read("medical.html"))
        self.make("01-medical/fda-drug-labels_2026-11-01.zim")
        self.make("01-medical/fda-drug-labels_2026-12-08.zim")      # the newest one wins
        self.build()
        self.assertNotIn("Compare two medicines", self.read("index.html"))    # on the Medical page only now
        medical = self.read("medical.html")
        tools = medical[medical.index('<h2 class="part">Medicines</h2>'):]
        tools = tools[:tools.index("</section>")]
        self.assertEqual(re.findall(r'<a href="([^"]+)">([^<]+)</a><span class="desc">', tools), [
            ("/kiwix/viewer#fda-drug-labels_2026-12-08", "Look up a medicine"),
            ("/kiwix/viewer#fda-drug-labels_2026-12-08/compare.html", "Compare two medicines"),
            ("/kiwix/viewer#fda-drug-labels_2026-12-08/check.html", "Check medicines together")])
        self.assertIn("Two medicine labels side by side.", tools)       # each tool says what it does
        self.assertLess(medical.index("Medicines</h2>"), medical.index("Books</h2>"))

    def test_maps_page_street_map_is_a_button_not_a_book(self):
        # DEV 2026-12-10: the Maps page listed the street map under "Books".
        self.make(build_pages.MAP_PAGE, b"<html></html>")
        self.make("02-maps/topo/quad.pdf")
        self.build()
        topic = self.read("maps.html")
        self.assertIn('<p class="big"><a class="mapopen" href="/files/02-maps/viewer/index.html">'
                      "Open the street map</a></p>", topic)
        self.assertNotIn("Books</h2>", topic)
        self.assertIn("Paper maps and map guides (PDF)</h2>", topic)
        self.assertLess(topic.index("Open the street map"), topic.index("Paper maps"))
        self.assertIn("Street map and 1 PDF guide", self.read("index.html"))
        self.make("02-maps/atlas_2026-01.zim")
        self.build()
        self.assertIn("Street map, 1 book and 1 PDF guide", self.read("index.html"))
        self.assertIn("Books</h2>", self.read("maps.html"))

    def test_rows_are_big_tap_areas_and_save_is_a_button(self):
        css = build_pages.CSS
        self.assertIn("ul.list li > a:first-child::after, .tt > a::after", css)   # the title covers the row
        self.assertRegex(css, r"ul\.list li a\.save, ul\.tiles a\.save \{[^}]*z-index: 1[^}]*border: 2px")
        self.assertRegex(css, r"\.helpnow \.buttons a \{[^}]*min-height: 2\.6em")
        self.assertRegex(css, r"\.search input, \.search button \{ min-height: 2\.4em; \}")

    # -- topic pages, second pass (DEV A1 2026-12-13) -----------------------------------------------

    def test_topic_page_head_has_way_home_size_and_filter(self):
        self.make("03-repair/ifixit_2026-10.zim", b"x" * 2_000_000)
        self.make("03-repair/pdf/small_engines.pdf", b"x" * 3_000_000)
        self.build()
        page = self.read("repair.html")
        self.assertIn('<nav class="crumbs" aria-label="You are here"><a href="/">', page)
        self.assertIn("<h1>Repair guides</h1>", page)
        self.assertRegex(page, r'<p class="lead">[^<]* · 5 MB · 1 book and 1 PDF guide</p>')
        self.assertIn('<input type="search" id="filter"', page)
        self.assertIn('data-show="pdf"', page)                       # books and PDFs: the three buttons
        self.assertIn(build_pages.FILTER_SCRIPT, page)
        self.assertIn('<li class="row" data-kind="book">', page)
        self.assertIn('<span class="tag t-book">Book · 2 MB</span>', page)
        self.assertIn('<li class="row" data-kind="pdf" data-find="Guides">', page)   # folder name, for the filter
        self.assertIn('<span class="tag t-pdf">PDF · 3 MB</span>', page)
        self.assertIn('<p class="missing" id="nomatch" hidden>', page)
        # Every row sits in a group the filter can hide when none of its rows match.
        self.assertEqual(page.count('<section class="fgroup">'), 2)   # Books, PDF guides
        self.assertEqual(page.count('<div class="fgroup">'), 1)       # the one PDF folder

    def test_one_item_topic_has_no_filter(self):
        self.make("04-food/canning_guide.pdf")
        self.build()
        page = self.read("food.html")
        self.assertNotIn('id="filter"', page)
        self.assertNotIn("<script>(function(){var box", page)
        self.assertNotIn('data-show=', page)

    def test_filter_script_hides_rows_and_empty_groups(self):
        # Runs the filter in Node with a tiny stand-in for the page (skipped where Node is not installed).
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = build_pages.FILTER_SCRIPT[len("<script>"):-len("</script>")]
        harness = r"""
function El(kind, text){this.k=kind;this.text=text;this.hidden=false;this.attrs={'data-kind':kind};this.kids=[];
  this.handlers={};}
El.prototype.getAttribute=function(n){return this.attrs[n]};
El.prototype.setAttribute=function(n,v){this.attrs[n]=v};
El.prototype.addEventListener=function(e,f){this.handlers[e]=f};
Object.defineProperty(El.prototype,'textContent',{get:function(){return this.text}});
var r1=new El('book','Where There Is No Doctor village health'),r2=new El('pdf','Chapter 3'),
    r3=new El('pdf','Small engines');
r2.attrs['data-find']='Canning guide jars';
var g1={hidden:false,querySelector:function(){return r1.hidden?null:r1}},
    g2={hidden:false,querySelector:function(){return [r2,r3].filter(function(r){return !r.hidden})[0]||null}};
var box={value:'',handlers:{},addEventListener:function(e,f){this.handlers[e]=f}};
var none={hidden:true};
var fold={open:false,attrs:{},getAttribute:function(n){return this.attrs[n]},setAttribute:function(n,v){this.attrs[n]=v},
  removeAttribute:function(n){delete this.attrs[n]},querySelector:g2.querySelector},
    mine={open:true,attrs:{},getAttribute:fold.getAttribute,setAttribute:fold.setAttribute,
  removeAttribute:fold.removeAttribute,querySelector:function(){return null}};
var pAll=new El('x',''),pBook=new El('x',''),pPdf=new El('x','');
pAll.attrs['data-show']='all';pBook.attrs['data-show']='book';pPdf.attrs['data-show']='pdf';
global.document={getElementById:function(id){return id==='filter'?box:id==='nomatch'?none:null},
  querySelectorAll:function(q){return q==='[data-kind]'?[r1,r2,r3]:q==='.fgroup'?[g1,g2]:q==='details.fold'?[fold,mine]:[pAll,pBook,pPdf]}};
""" + script + r"""
var out=[];
box.value='canning';box.handlers.input();out.push([r1.hidden,r2.hidden,r3.hidden,g1.hidden,g2.hidden,none.hidden]);
out.push([fold.open,mine.open]);
box.value='zzz';box.handlers.input();out.push([g1.hidden,g2.hidden,none.hidden]);
box.value='';box.handlers.input();out.push([fold.open,mine.open]);pPdf.handlers.click.call(pPdf);out.push([r1.hidden,r2.hidden,r3.hidden,g1.hidden,pPdf.attrs['aria-pressed']]);
console.log(JSON.stringify(out));
"""
        result = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            [True, False, True, True, False, True],      # the row in the canning folder; the book group hides
            [True, True],                                # its folded list opens (DEV A1 2026-12-19, Q2)
            [True, True, False],                         # nothing matches: the "Nothing here matches" line
            [False, True],                               # cleared: folded again; one a person opened stays open
            [True, False, False, True, "true"]])         # PDF guides only

    def test_other_pages_get_the_new_head(self):
        # Second pass, rest of the pages (DEV 2026-12-13): every page starts with "Home / <title>" and its icon.
        self.make("01-medical/wikimed_2026-10.zim")
        self.make("01-medical/pdf/a.pdf")
        self.make("04-food/pdf/canning.pdf")
        self.build(hotspot_ssid="Emergency-Info")
        for name, title in (("pdfs.html", "All PDF guides"), ("help.html", "Help now"), ("search.html", "Search"),
                            ("ask.html", "Ask a question"), ("phone.html", "Use this on your phone")):
            page = self.read(name)
            self.assertIn(f' / <span>{title}</span></nav>', page, name)
            self.assertIn(f"<h1>{title}</h1>", page, name)
        shelf = self.read("pdfs.html")
        self.assertIn('id="filter"', shelf)                                   # two PDFs: a filter box
        self.assertIn('<nav class="jumps" aria-label="Topics"><a href="/pdfs.html#s-medical">', shelf)
        self.assertIn('<a href="/pdfs.html#s-food">', shelf)
        helppage = self.read("help.html")
        self.assertIn('<section class="helpnow" id="help-now">', helppage)    # buttons jump to the cards below
        self.assertIn('<a href="/help.html#e-choking">', helppage)
        self.assertIn('<ol class="steps">', helppage)
        self.assertIn('<a href="/help.html#help-now">Back to the list</a>', helppage)
        self.assertIn('<p class="wifi">WiFi name<b>Emergency-Info</b>', self.read("phone.html"))
        self.assertIn('<section class="hero" aria-label="Search"><form class="search"', self.read("search.html"))
        self.assertIn(build_pages.HEAD_SCRIPT, self.read("pdf.html"))          # the reader follows Night too

    # -- ideas 4 and 5 (DEV A1 2026-12-10) -------------------------------------------------------------

    def test_pdfs_show_manifest_titles_not_file_names(self):
        self.make("01-medical/pdf/hesperian-where-there-is-no-doctor/en_wtnd_2026/ch01.pdf")
        self.make("01-medical/pdf/hesperian-where-there-is-no-doctor/en_wtnd_2026/ch02.pdf")
        self.make("01-medical/pdf/pfa_field_operations_guide.pdf")
        self.make("01-medical/pdf/unlisted_file.pdf")
        self.make("01-medical/titles.json", json.dumps({"titles": {
            "01-medical/pdf/hesperian-where-there-is-no-doctor": {
                "title": "Where There Is No Doctor", "about": "The classic village health care handbook."},
            "01-medical/pdf/hesperian-where-there-is-no-doctor/en_wtnd_2026/ch01.pdf": {
                "title": "Chapter 1: Home cures", "about": ""},
            "01-medical/pdf/pfa_field_operations_guide.pdf": {
                "title": "Psychological First Aid", "about": "Calm & support people in shock."},
        }}).encode())
        self.build()
        for name in ("medical.html", "pdfs.html"):
            page = self.read(name)
            self.assertIn('<h3 id="f-pdf-hesperian-where-there-is-no-doctor-en-wtnd-2026">Where There Is No Doctor / '
                          'en wtnd 2026</h3>', page, name)                     # nearest titled folder + the rest
            self.assertIn('<p class="groupabout">The classic village health care handbook.</p>', page)
            self.assertIn('ch01.pdf">Chapter 1: Home cures</a>', page)
            self.assertIn('ch02.pdf">ch02</a>', page)                         # no title: the file name
            self.assertIn('pfa_field_operations_guide.pdf">Psychological First Aid</a>', page)
            self.assertIn('<span class="desc">Calm &amp; support people in shock.</span>', page)
            self.assertIn('aria-label="Save Psychological First Aid to this device"', page)
            self.assertIn('<h3 id="f-pdf">Guides</h3>', page)                   # a topic's plain pdf/ folder
            self.assertIn('unlisted_file.pdf">unlisted file</a>', page)
        page = self.read("medical.html")
        self.assertLess(page.index(">Psychological First Aid<"), page.index(">unlisted file<"))   # by name

    def test_pdf_folders_in_book_order_with_covers_and_folded(self):
        # DEV A1 2026-12-19: chapters in the page's order ("n"), a first-page picture beside the folder heading
        # and each row ("covers"), and a folder of 3 or more PDFs folded under its heading (Q2, Q3, Q5).
        book = "01-medical/pdf/midw"
        for name in ("en_midw_fm.pdf", "en_midw_01.pdf", "en_midw_02.pdf"):
            self.make(f"{book}/{name}")
        self.make("01-medical/pdf/two/a.pdf")
        self.make("01-medical/pdf/two/b.pdf")
        self.make("01-medical/covers/fm.jpg", b"\xff\xd8jpeg")
        self.make("01-medical/covers/c2.jpg", b"\xff\xd8jpeg")
        self.make("01-medical/titles.json", json.dumps({"titles": {
            book: {"title": "A Book for Midwives", "about": "Pregnancy and birth."},
            f"{book}/en_midw_fm.pdf": {"title": "Front matter", "about": "", "n": 0},
            f"{book}/en_midw_01.pdf": {"title": "Chapter 1: Words to midwives", "about": "", "n": 1},
            f"{book}/en_midw_02.pdf": {"title": "Chapter 2: Treating health problems", "about": "", "n": 2},
        }, "covers": {f"{book}/en_midw_fm.pdf": "01-medical/covers/fm.jpg",
                      f"{book}/en_midw_02.pdf": "01-medical/covers/c2.jpg",
                      f"{book}/en_midw_01.pdf": "01-medical/covers/missing.jpg"}}).encode())
        self.build()
        for name in ("medical.html", "pdfs.html"):
            page = self.read(name)
            order = [page.index(f">{t}<") for t in ("Front matter", "Chapter 1: Words to midwives",
                                                     "Chapter 2: Treating health problems")]
            self.assertEqual(order, sorted(order), name)                   # the book's order, not A to Z
            self.assertIn('<div class="ghead"><span class="fi cover"><img src="/files/01-medical/covers/fm.jpg" '
                          'alt="" loading="lazy"></span><div><h3 id="f-pdf-midw">A Book for Midwives</h3>'
                          '<p class="groupabout">Pregnancy and birth.</p></div></div>', page)
            self.assertIn('<span class="fi cover"><img src="/files/01-medical/covers/c2.jpg"', page)
            self.assertEqual(page.count('covers/missing.jpg'), 0)        # a picture not on the drive: plain icon
            self.assertIn('<details class="fold"><summary><span class="sh">Show</span><span class="hd">Hide</span> '
                          'the 3 PDFs</summary><ul class="list">', page)
            self.assertEqual(page.count('<details class="fold">'), 1)     # the folder of two stays open
            self.assertIn('<h3 id="f-pdf-two">two</h3>', page)

    def test_bad_titles_list_is_ignored(self):
        self.make("01-medical/pdf/a_b.pdf")
        self.make("01-medical/titles.json", b"[not json")
        self.build()
        self.assertIn('a_b.pdf">a b</a>', self.read("medical.html"))

    def test_top_bar_on_every_page(self):
        # DEV 2026-12-13 (home page redesign, after DEV's UI concept): every page of ours, home included, starts
        # with the same bar: the name (links home), Home / Medical / Maps / Ask, Day / Night; the search box under
        # it on every page but home, search and ask (they have their own box).
        self.make("01-medical/a.zim")
        self.make("03-repair/b.pdf")
        self.build(hotspot_ssid="X")
        names = ("index.html", "medical.html", "maps.html", "repair.html", "pdfs.html", "help.html", "phone.html",
                 "search.html", "ask.html")
        for name in names:
            page = self.read(name)
            body = re.split(r"<body[^>]*>", page)[1]
            self.assertTrue(body.startswith('\n<header class="topbar"><div class="in"><a class="brand" href="/">'),
                            name)
            self.assertLess(page.index("</header>"), page.index("<main>"), name)
            bar = page[page.index('<header class="topbar">'):page.index("</header>")]
            for href in ('href="/"', 'href="/medical.html"', 'href="/maps.html"', 'href="/ask.html"',
                         'href="/phone.html"', 'id="theme"', 'id="textsize"'):
                self.assertIn(href, bar, name)
            self.assertEqual(('id="bar-q"' in bar), name not in ("index.html", "search.html", "ask.html"), name)
        self.assertIn('<a class="here med" href="/medical.html" aria-current="page">', self.read("medical.html"))
        self.assertIn('<a class="here" href="/" aria-current="page">', self.read("index.html"))
        self.assertEqual(self.read("search.html").count('action="/search.html"'), 1)
        self.assertRegex(build_pages.CSS, r"\.topbar \{ position: sticky; top: 0;")
        self.assertIn("section[id], h3[id], h2[id], a[id] { scroll-margin-top: 5.5em; }", build_pages.CSS)
        # Without the hotspot there is no Phone button; without books no Ask button (nothing to ask).
        shutil.rmtree(self.out)
        build_pages.build(self.content, self.out, log=self.logs.append)
        bar = self.read("medical.html").split("</header>")[0]
        self.assertNotIn('href="/phone.html"', bar)
        self.assertNotIn('href="/ask.html"', bar)

    def test_street_map_page_gets_the_top_bar(self):
        # DEV 2026-12-13 (second pass, Street Map): the map page on the drive is the same file for every boot, so
        # the laptop writes its top bar (map-bar.js, with this boot's Ask / Phone buttons) and the colours
        # (pages.css) at every boot; the page links both (tests/test_map_viewer.py).
        self.make("01-medical/a.zim")
        self.make(build_pages.MAP_PAGE, b"<html></html>")
        self.build(hotspot_ssid="X")
        self.assertEqual(self.read("pages.css"), build_pages.CSS + build_pages.THEME_CSS)
        js = self.read("map-bar.js")
        self.assertTrue(js.startswith("// Written by build_pages.py"))
        self.assertIn("localStorage.getItem('emergency-info-theme')", js.split("window.infoPrepperBar")[0])
        bar = json.loads(re.search(r"slot\.outerHTML=(\".*?(?<!\\)\");", js).group(1).replace("<\\/", "</"))
        self.assertTrue(bar.startswith('<header class="topbar">'))
        self.assertIn('<a class="here" href="/files/02-maps/viewer/index.html" aria-current="page">', bar)
        for part in ('href="/ask.html"', 'href="/phone.html"', 'id="theme"', 'id="textsize"'):
            self.assertIn(part, bar)
        self.assertNotIn('id="bar-q"', bar, "the map has its own search box")
        shutil.rmtree(self.out)
        build_pages.build(self.content, self.out, log=self.logs.append)
        self.assertNotIn("phone.html", self.read("map-bar.js"), "no Phone button without the hotspot")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_street_map_bar_script_runs(self):
        # The two button scripts are joined into one function: without a ";" between them the second "(function"
        # called the first one's result and the bar was dead (found in the screenshots).
        self.make("01-medical/a.zim")
        self.build()
        runner = Path(self.tmp) / "run.js"
        runner.write_text(textwrap.dedent("""\
            const fs = require("fs");
            const attrs = {}, classes = [], listeners = {};
            const button = (id) => ({ id, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
              addEventListener(e, f) { listeners[id] = f; } });
            const buttons = { theme: button("theme"), textsize: button("textsize") };
            const slot = { outerHTML: "" };
            global.localStorage = { store: { "emergency-info-theme": "dark" }, getItem(k) { return this.store[k] || null; },
              setItem(k, v) { this.store[k] = v; }, removeItem(k) { delete this.store[k]; } };
            global.document = { documentElement: { classList: { add: (c) => classes.push(c) },
              setAttribute(k, v) { attrs[k] = v; }, getAttribute(k) { return k in attrs ? attrs[k] : null; },
              removeAttribute(k) { delete attrs[k]; } },
              getElementById: (id) => (id === "topbar" ? slot : buttons[id] || null) };
            global.window = global;
            eval(fs.readFileSync(process.argv[2], "utf8"));
            window.infoPrepperBar();
            listeners.theme();
            console.log(JSON.stringify({ attrs, classes, bar: slot.outerHTML.slice(0, 23), store: localStorage.store,
              pressed: buttons.theme.attrs["aria-pressed"], size: buttons.textsize.attrs["aria-label"] }));
            """))
        r = subprocess.run(["node", str(runner), str(self.out / "map-bar.js")], capture_output=True, text=True,
                           check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["bar"], '<header class="topbar">')
        self.assertEqual(got["classes"], ["js", "has-bar"])
        self.assertNotIn("data-theme", got["attrs"], "the Night page went back to Day on the button")
        self.assertEqual(got["store"], {})
        self.assertEqual(got["pressed"], "false")
        self.assertTrue(got["size"].startswith("Text size: Normal"))

    def test_maps_button_opens_the_street_map_when_there(self):
        self.make("02-maps/topo/quad.pdf")
        self.build()
        self.assertIn('<a href="/maps.html"><svg', self.read("index.html"))
        self.make(build_pages.MAP_PAGE, b"<html></html>")
        self.build()
        self.assertIn('<a href="/files/02-maps/viewer/index.html"><svg', self.read("pdfs.html"))

    def test_day_night_switch(self):
        # DEV 2026-12-13: Day (warm paper) and Night (obsidian and amber); the choice stays in this browser and is
        # set before the page is drawn. With scripts off the button stays hidden and the page is Day.
        self.make("01-medical/a.zim")
        self.build()
        css = build_pages.CSS
        self.assertIn(":root { --page: #f6f5f0;", css)
        self.assertIn(':root[data-theme="dark"] { --page: #121210;', css)
        self.assertIn("--accent: #e5a93c;", css)
        self.assertIn(".js-only { display: none !important; }", css)
        for name in os.listdir(self.out):
            if not name.endswith(".html") or name == "pdf.html":
                continue
            page = self.read(name)
            self.assertLess(page.index(build_pages.HEAD_SCRIPT), page.index("<style>"), name)
            self.assertIn('<button type="button" class="theme js-only" id="theme"', page, name)
            self.assertIn(build_pages.THEME_SCRIPT, page, name)
        self.assertIn("localStorage.setItem('emergency-info-theme','dark')", build_pages.THEME_SCRIPT)
        # No colour is written into the page styles outside the two themes (a Night page with a white box).
        rules = css.split(":root[data-theme=\"dark\"]")[1].split("}", 1)[1]
        self.assertEqual(re.findall(r"background: #(?!fff;)[0-9a-f]{3,6}", rules), [])

    def test_text_size_button(self):
        # DEV A1 2026-12-13: a Text size button in the top bar of every page: Normal, Large, Extra large, kept in
        # this browser like Day / Night and set before the page is drawn. Pages are sized in em, so all text grows.
        self.make("01-medical/a.zim")
        self.make("03-repair/b.pdf")
        self.build(hotspot_ssid="X")
        for name in os.listdir(self.out):
            if not name.endswith(".html") or name == "pdf.html":
                continue
            page = self.read(name)
            bar = page[page.index('<header class="topbar">'):page.index("</header>")]
            self.assertIn('<button type="button" class="textsize js-only" id="textsize"', bar, name)
            self.assertLess(bar.index('id="textsize"'), bar.index('id="theme"'), name)
            self.assertIn(build_pages.TEXT_SCRIPT, page, name)
        head = build_pages.HEAD_SCRIPT
        self.assertIn(f"localStorage.getItem('{build_pages.TEXT_KEY}')", head)
        self.assertIn("setAttribute('data-text',t)", head)
        self.assertIn(f"localStorage.setItem('{build_pages.TEXT_KEY}',v)", build_pages.TEXT_SCRIPT)
        self.assertIn("var s=['','large','xlarge']", build_pages.TEXT_SCRIPT)
        css = build_pages.CSS
        self.assertIn(':root[data-text="large"] body { font-size: 23px; }', css)
        self.assertIn(':root[data-text="xlarge"] body { font-size: 28px; }', css)
        phone = css[css.index("@media (max-width: 40em)"):]
        self.assertIn(':root[data-text="large"] body { font-size: 20px; }', phone)
        self.assertIn(':root[data-text="xlarge"] body { font-size: 24px; }', phone)
        # Nothing on the pages is sized in px but the body text, the icons and borders: em everywhere else.
        sizes = re.findall(r"font-size: ([0-9.]+)px", css)
        self.assertEqual(sorted(set(sizes)), ["17", "19", "20", "23", "24", "28"])
        # DEV VM check 2026-12-16: at Extra large the home search box cut its example text off ("how do I clean");
        # now the buttons wrap under the box, which keeps room for the whole text.
        self.assertIn(".hero .search { flex-wrap: wrap; }", css)
        self.assertIn(".hero .search input { flex: 1 1 26em; }", css)
        # ... and a shorter example that fits a phone's box too.
        self.assertIn('placeholder="Search or ask: how do I clean a cut?"', self.read("index.html"))

    def test_print_layout(self):
        # DEV A1 2026-12-13: a clean print layout: Day colours on white, one text size, no bar or buttons; the Help
        # now page prints every card on one sheet, three across, without the buttons and links.
        self.make("01-medical/a.zim")
        self.build()
        helppage = self.read("help.html")
        self.assertIn('<body class="helpsheet">', helppage)
        self.assertIn('<p class="printit js-only"><button type="button" onclick="window.print()">', helppage)
        self.assertIn(build_pages.PRINT_CSS, helppage)
        self.assertIn("<body>", self.read("medical.html"))
        pcss = build_pages.PRINT_CSS
        self.assertTrue(pcss.strip().startswith("@media print {"))
        day = build_pages.CSS.split(":root {", 1)[1].split("}", 1)[0]
        self.assertIn(':root[data-theme="dark"] {' + day + "}", pcss)        # Night prints as Day
        self.assertIn("body.helpsheet main { max-width: none; padding: 0; display: grid; "
                      "grid-template-columns: repeat(3, minmax(0, 1fr));", pcss)
        self.assertIn("body.helpsheet #help-now, body.helpsheet .emergency .read, body.helpsheet .emergency p.top", pcss)
        self.assertIn(".js-only, html.js .js-only,", pcss)                    # no Text size / Print buttons
        # 9pt, 10 mm margins and tighter steps (DEV VM check 2026-12-16): with the Portugal numbers line the nine cards
        # went onto a second sheet at 9.5pt and 12 mm (Firefox and Chromium, Letter); now one sheet with about 4% spare.
        self.assertIn("body.helpsheet, :root[data-text] body.helpsheet { font-size: 9pt; }", pcss)
        self.assertIn("@page { margin: 10mm; }", pcss)
        self.assertIn("body.helpsheet ol.steps li { padding-left: 1.9em; margin: 0.2em 0; }", pcss)

    def test_home_page_one_box_searches_or_asks(self):
        # DEV 2026-12-13: one box with "Search everything" and "Ask a question" (the concept's search hero).
        self.make("01-medical/a.zim")
        self.build()
        home = self.read("index.html")
        hero = home[home.index('<section class="hero"'):]
        hero = hero[:hero.index("</section>")]
        self.assertIn('<form class="search" action="/search.html" method="get" role="search">', hero)
        self.assertIn('<button type="submit">Search everything</button>', hero)
        self.assertIn('<button type="submit" class="second" formaction="/ask.html">Ask a question</button>', hero)
        self.assertEqual(hero.count('name="q"'), 1)
        self.assertNotIn('class="search ask"', home)

    def test_medical_banner_opens_the_medical_page(self):
        self.make("01-medical/a.zim")
        self.make("01-medical/b.pdf")
        self.build()
        home = self.read("index.html")
        box = home[home.index('<section class="helpnow medbanner" id="medical-help">'):]
        box = box[:box.index("</section>")]
        self.assertIn("Medical help</h2>", box)
        self.assertIn("1 book and 1 PDF guide", box)
        self.assertIn('<a class="cta" href="/medical.html">Open Medical help', box)
        self.assertNotIn('class="buttons"', box)
        self.assertLess(home.index('id="medical-help"'), home.index('class="hero"'))
        # No medical folder: the banner still opens the Medical page, whose Help now cards need no drive.
        shutil.rmtree(self.content / "01-medical")
        self.make("05-wikipedia/w.zim")
        self.build()
        self.assertIn('<a class="cta" href="/medical.html">', self.read("index.html"))
        medical = self.read("medical.html")
        self.assertIn('id="help-now"', medical)
        self.assertIn("Not on this drive.", medical)

    def test_topic_cards_show_size_and_highlights(self):
        self.make("03-repair/wikipedia_en_all_maxi_2026-10.zim", b"x" * 3_000_000)
        self.make("03-repair/wiktionary_en_all_nopic_2026-10.zim", b"x" * 2_000_000)
        self.make("03-repair/wikivoyage_en_all_maxi_2026-10.zim", b"x" * 1_000_000)
        self.make("03-repair/tiny_2026-10.zim", b"x")
        self.make("03-repair/pdf-text-repair.zim", b"x" * 9_000_000)
        self.build()
        home = self.read("index.html")
        card = home[home.index('<a class="card" id="s-repair"'):]
        card = card[:card.index("</a>")]
        self.assertIn('<span class="size">15 MB</span>', card)          # every file of the folder
        self.assertIn('<ul class="hl"><li>Title of wikipedia_en_all_maxi_2026-10</li>'
                      "<li>Title of wiktionary_en_all_nopic_2026-10</li>"
                      "<li>Title of wikivoyage_en_all_maxi_2026-10</li></ul>", card)   # biggest books first
        self.assertIn("4 books", card)                                   # the PDF text ZIM is search only
        self.assertIn('id="drive-status"><span class="dot"></span>4 books \u00b7 15 MB</span>', home)
        self.assertEqual([build_pages.size_text(n) for n in (1, 45_400_000, 2_150_000_000, 127_400_000_000)],
                         ["1 MB", "45 MB", "2.1 GB", "127 GB"])

    def test_need_labels_under_card_titles(self):
        # DEV A1 2026-12-13: a plain "what do you need" line under each home page card's title (words: guess 54).
        self.assertEqual(list(build_pages.NEEDS), [k for k, *_ in build_pages.SECTIONS])
        self.assertTrue(all(0 < len(n) <= 30 for n in build_pages.NEEDS.values()), "short labels")
        for folder, *_ in [("01-medical",), ("02-maps",), ("03-repair",), ("04-food",), ("05-wikipedia",)]:
            self.make(f"{folder}/a.pdf")
        self.build()
        home = self.read("index.html")
        for key, need in build_pages.NEEDS.items():
            card = home[home.index(f'id="s-{key}"'):]
            card = card[:card.index("</a>")]
            self.assertIn(f'</span><span class="need">{html.escape(need)}</span><span class="count">', card, key)

    def test_one_compact_card_opens_wikis_and_collections(self):
        # DEV A1 2026-12-13: one compact "Encyclopedia and wikis" card instead of a big Wikipedia card; it opens the
        # Wikis and collections view (script) or jumps down to it (no script). No highlights, blurb or size on it.
        self.make("05-wikipedia/wikipedia_en_all_maxi_2026-10.zim", b"x" * 3_000_000)
        self.make("05-wikipedia/wiktionary_en_all_nopic_2026-10.zim")
        self.make("03-repair/ifixit_en_all_2025-12.zim")
        self.build()
        home = self.read("index.html")
        self.assertEqual(home.count('class="card compact"'), 1)
        card = home[home.index('<a class="card compact" id="s-wikipedia"'):]
        card = card[:card.index("</a>")]
        self.assertIn('href="/#by-collection" data-view="collection">', card)
        self.assertIn('<span class="name">Encyclopedia and wikis</span>', card)
        self.assertIn('<span class="count">3 books in 2 collections</span>', card)   # every book on the drive
        for gone in ('class="hl"', 'class="what"', 'class="size"', "Title of wikipedia"):
            self.assertNotIn(gone, card)
        self.assertNotIn('<a class="card" id="s-wikipedia"', home)
        self.assertIn('id="by-collection"', home)
        script = build_pages.HOME_VIEW_SCRIPT
        self.assertIn("document.querySelectorAll('a[data-view]')", script)
        self.assertIn("e.preventDefault()", script)
        self.assertIn("location.hash==='#by-collection'", script)   # /#by-collection from another page
        # The Wikipedia folder's own list (sizes, damaged books) is still one tap away, in the collections view.
        panel = home[home.index('id="by-collection"'):]
        self.assertIn('<p class="alllist"><a href="/wikipedia.html">', panel)

    def test_kids_card_and_page(self):
        # TODO later idea (2026-12-15): the children's books sit in 05-wikipedia/ with everything else; a Kids card
        # on the home page gathers them on one page, grouped, wherever their folder is.
        kids = ("05-wikipedia/vikidia_en_all_maxi_2026-01.zim", "05-wikipedia/khanacademy_en_household_2026-12-01.zim",
                "05-wikipedia/ted_mul_kids_2026-02.zim", "05-wikipedia/phet_en_all_2026-03.zim",
                "05-wikipedia/libretexts.org_en_k12_2026-01.zim", "05-wikipedia/booksdash_en_all_2026-01.zim",
                "05-wikipedia/prunelle_en_interactive-books_2026-01.zim", "03-repair/ted_mul_ted-ed_2026-02.zim")
        for rel in kids:
            self.make(rel, b"x" * 2_000_000)
        for rel in ("05-wikipedia/wikipedia_en_all_maxi_2026-10.zim", "05-wikipedia/gutenberg_en_lcc-pz_2026-01.zim",
                    "05-wikipedia/broken_khanacademy_en_all_2026-01.zim", "05-wikipedia/pdf-text-wikipedia.zim",
                    "01-medical/a.pdf"):
            self.make(rel)
        self.build()
        home = self.read("index.html")
        card = home[home.index('<a class="card compact" id="s-kids"'):]
        card = card[:card.index("</a>")]
        self.assertIn('href="/kids.html"', card)
        self.assertIn('<span class="name">Kids</span>', card)
        self.assertIn('<span class="need">Learn, read and play (for children)</span>', card)
        self.assertIn('<span class="count">8 books</span>', card)
        self.assertIn('<span class="badge c-purple">', card)
        # The card comes after the five topic cards, in the By topic view.
        topics = home[home.index('id="by-topic"'):home.index('id="by-collection"')]
        self.assertLess(topics.index('id="s-wikipedia"'), topics.index('id="s-kids"'))
        page = self.read("kids.html")
        self.assertIn('<h1>Kids</h1>', page)
        self.assertIn("16 MB · 8 books</p>", page)       # the lead: size and count of the eight books
        headings = re.findall(r'<h2 class="part">([^<]+)</h2>', page)
        self.assertEqual(headings, ["Read and look things up", "Lessons and videos", "Science and school books"])
        names = re.findall(r'href="/kiwix/viewer#([^"]+)"', page)
        self.assertEqual(sorted(names), sorted(Path(k).stem for k in kids))
        for gone in ("wikipedia_en_all", "gutenberg_en_lcc-pz", "broken_", "pdf-text-"):
            self.assertNotIn(gone, page)
        self.assertIn('id="filter"', page)
        self.assertIn(build_pages.FILTER_SCRIPT, page)
        self.assertIn('<p class="kidsmed"><a href="/medical.html">', page)
        self.assertIn('href="/">&larr; Back to home', page)
        bar = page.split("</header>")[0]
        self.assertIn('id="theme"', bar)          # Day / Night and text size like every page
        self.assertIn('id="textsize"', bar)
        # The books stay where they were too: the Wikipedia list and the collections view.
        self.assertIn("vikidia_en_all_maxi_2026-01", self.read("wikipedia.html"))
        self.assertIn("vikidia_en_all_maxi_2026-01", home[home.index('id="by-collection"'):])

    def test_browse_wikisource_page_and_row(self):
        # TODO later idea (DEV A1 2026-12-10): Browse Wikisource from the category lists on the drive.
        self.make("05-wikipedia/wikipedia_en_all_maxi_2026-10.zim")
        self.make("05-wikipedia/wikisource_en_all_maxi_2026-09.zim")
        self.make("05-wikipedia/wiktionary_en_all_nopic_2026-11.zim")
        self.make("05-wikipedia/wikisource-browse/browse.json", b"{}")
        self.build()
        page = self.read("wikisource.html")
        self.assertIn("<h1>Browse Wikisource</h1>", page)
        config = json.loads(re.search(r'<script id="ws-config" type="application/json">(.*?)</script>', page).group(1))
        self.assertEqual(config, {"data": "/files/05-wikipedia/wikisource-browse/browse.json",
                                  "book": "wikisource_en_all_maxi_2026-09"})
        self.assertIn('<script src="/wikisource.js"></script>', page)
        self.assertIn('id="filter"', page)
        self.assertEqual((self.out / "wikisource.js").read_bytes(), build_pages.WIKISOURCE_JS.read_bytes())
        # The Wikipedia page: the Browse row comes right after the Wikisource book.
        wiki = self.read("wikipedia.html")
        rows = re.findall(r'<li class="row"[^>]*>.*?<a href="([^"]+)"', wiki)
        at = rows.index("/kiwix/viewer#wikisource_en_all_maxi_2026-09")
        self.assertEqual(rows[at + 1], "/wikisource.html")
        # DEV VM check 2026-12-16 (hard to find again): the home page's Wikis card has it right under Wikisource,
        # with a book icon, and it is not counted as a book.
        home = self.read("index.html")
        card = home[home.index('id="k-wikis"'):]
        card = card[:card.index("</section>")]
        links = re.findall(r'<li><a href="([^"]+)"', card)
        self.assertEqual(links[links.index("/kiwix/viewer#wikisource_en_all_maxi_2026-09") + 1], "/wikisource.html")
        self.assertIn(build_pages.BROWSE_LINE, card)
        self.assertIn('<span class="count">3 books</span>', card)
        # Only browse.json (from `stage.py index`, only what is in the book) counts: the raw download shows no row.
        (self.content / "05-wikipedia/wikisource-browse/browse.json").unlink()
        self.make("05-wikipedia/wikisource-browse/categories.json.gz", b"{}")
        self.build()
        self.assertNotIn("/wikisource.html", self.read("wikipedia.html"))
        self.assertNotIn("/wikisource.html", self.read("index.html"))

    def test_start_here_linked_from_home_and_pdf_shelf(self):
        # DEV 2026-12-16 (VM check: no page linked the drive's guide): bottom of the home page, top of the PDF shelf.
        self.make("01-medical/a.zim")
        self.make("03-repair/b.pdf")
        self.build()
        self.assertNotIn(build_pages.START_LINE, self.read("index.html"))     # no guide on the drive: no link
        self.make("START-HERE.pdf")
        self.build()
        link = f'<a href="/files/START-HERE.pdf">'
        home = self.read("index.html")
        self.assertIn(link, home)
        self.assertLess(home.index(build_pages.START_LINE), home.index("<footer>"))
        shelf = self.read("pdfs.html")
        self.assertIn(link, shelf)
        self.assertLess(shelf.index(build_pages.START_LINE), shelf.index('<h2 class="part"'))

    def test_browse_wikisource_needs_lists_and_book(self):
        self.make("05-wikipedia/wikisource_en_all_nopic_2026-09.zim")
        self.build()                               # no lists: no row, the page says so
        self.assertNotIn("/wikisource.html", self.read("wikipedia.html"))
        page = self.read("wikisource.html")
        self.assertIn("Not on this drive.", page)
        self.assertNotIn("ws-config", page)
        shutil.rmtree(self.content / "05-wikipedia")
        self.make("05-wikipedia/wikipedia_en_all_maxi_2026-10.zim")
        self.make("05-wikipedia/wikisource-browse/browse.json", b"{}")
        self.build()                               # lists but no Wikisource book
        self.assertNotIn("/wikisource.html", self.read("wikipedia.html"))
        self.assertIn("Not on this drive.", self.read("wikisource.html"))

    def test_kids_card_opens_a_single_book_and_hides_without_books(self):
        self.make("05-wikipedia/wikipedia_en_all_maxi_2026-10.zim")
        self.build()
        self.assertNotIn('id="s-kids"', self.read("index.html"))
        page = self.read("kids.html")             # still written, so an old link never breaks
        self.assertIn("Not on this drive.", page)
        self.assertNotIn('id="filter"', page)
        self.assertNotIn('class="kidsmed"', page)  # no Medical folder on this drive
        self.make("05-wikipedia/vikidia_en_all_maxi_2026-01.zim")
        shutil.rmtree(self.out)
        self.library.unlink()
        self.build()
        home = self.read("index.html")
        card = home[home.index('id="s-kids"'):]
        card = card[:card.index("</a>")]
        self.assertIn('href="/kiwix/viewer#vikidia_en_all_maxi_2026-01"', card)
        self.assertIn('<span class="count">1 book</span>', card)

    def test_wikis_and_collections(self):
        # DEV TODO.md: the landing page groups all the wikis together, each with its logo, and Stack Exchange
        # with all its sites, wherever their topic folder is.
        for rel in ("01-medical/wikipedia_en_medicine_maxi_2026-10.zim", "01-medical/pets.stackexchange.com_en_all_2026-02.zim",
                    "03-repair/wikihow_en_maxi_2023-03.zim", "03-repair/ifixit_en_all_2025-12.zim",
                    "04-food/cooking.stackexchange.com_en_all_2026-02.zim", "04-food/gutenberg_en_lcc-s_2026-01.zim",
                    "05-wikipedia/khanacademy_en_household_2026-12-01.zim", "05-wikipedia/vikidia_en_all_maxi_2026-01.zim",
                    "05-wikipedia/pdf-text-wikipedia.zim"):
            self.make(rel)
        self.build()
        home = self.read("index.html")
        self.assertIn('data-view="collection" aria-controls="by-collection"', home)
        self.assertIn(build_pages.HOME_VIEW_SCRIPT, home)
        panel = home[home.index('<section class="panel" id="by-collection">'):]

        def card(key):
            part = panel[panel.index(f'<section class="card" id="k-{key}">'):]
            return part[:part.index("</section>")]
        names = lambda key: re.findall(r'href="/kiwix/viewer#([^"]+)"', card(key))   # noqa: E731
        self.assertEqual(sorted(names("wikis")), ["vikidia_en_all_maxi_2026-01", "wikihow_en_maxi_2023-03",
                                                  "wikipedia_en_medicine_maxi_2026-10"])
        self.assertEqual(names("stackexchange"), ["cooking.stackexchange.com_en_all_2026-02",
                                                  "pets.stackexchange.com_en_all_2026-02"])
        self.assertEqual(names("gutenberg"), ["gutenberg_en_lcc-s_2026-01"])
        self.assertEqual(names("learning"), ["khanacademy_en_household_2026-12-01"])
        self.assertEqual(names("other"), ["ifixit_en_all_2025-12"])
        self.assertNotIn("pdf-text-", panel)
        # Each book shows its own picture from kiwix-serve, over its first letter.
        self.assertIn('<span class="logo" data-l="T"><img src="/kiwix/catalog/v2/illustration/'
                      'ifixit_en_all_2025-12?size=48" alt="" loading="lazy" onerror="this.remove()"></span>',
                      card("other"))
        self.assertIn("2 books", card("stackexchange"))

    def test_books_sharing_a_title_show_their_subject(self):
        # DEV 2026-12-13: every Project Gutenberg ZIM is titled "Project Gutenberg Library", so the Gutenberg card
        # listed 9 identical rows. Rows that share a title now show the subject from the book's description.
        for rel in ("04-food/gutenberg_en_lcc-s_2026-01.zim", "01-medical/gutenberg_en_lcc-r_2026-01.zim",
                    "03-repair/gutenberg_en_lcc-t_2026-01.zim", "03-repair/gutenberg_en_lcc-v_2026-01.zim",
                    "05-wikipedia/gutenberg_en_lcc-f_2026-01.zim", "03-repair/ifixit_en_all_2025-12.zim"):
            self.make(rel)
        self.build()
        home = self.read("index.html")
        card = home[home.index('<section class="card" id="k-gutenberg">'):]
        card = card[:card.index("</section>")]
        rows = re.findall(r'href="/kiwix/viewer#([^"]+)"><span class="logo" data-l="(.)">.*?</span>'
                          r'<span>([^<]*)</span>', card)
        self.assertEqual(rows, [("gutenberg_en_lcc-s_2026-01", "A", "Agriculture"),
                                ("gutenberg_en_lcc-f_2026-01", "H", "History of the Americas"),
                                ("gutenberg_en_lcc-r_2026-01", "M", "Medicine"),
                                ("gutenberg_en_lcc-v_2026-01", "N", "Naval science"),
                                ("gutenberg_en_lcc-t_2026-01", "T", "Technology")])
        self.assertNotIn("Project Gutenberg Library", card)
        # A title only one book has is kept.
        self.assertIn("<span>Title of ifixit_en_all_2025-12</span>", home)
        # On a topic page the row says "Technology books (Project Gutenberg)" (DEV b, 2026-12-16 VM check: the
        # Medical page showed "Project Gutenberg Library" over "Project Gutenberg books: Medicine").
        repair = self.read("repair.html")
        self.assertIn('<a href="/kiwix/viewer#gutenberg_en_lcc-t_2026-01">Technology books (Project Gutenberg)</a>',
                      repair)
        self.assertIn('>Naval science books (Project Gutenberg)</a>', repair)
        self.assertNotIn("Project Gutenberg Library", repair)
        medical = self.read("medical.html")      # one Gutenberg book alone on a page: the same name
        self.assertIn(">Medicine books (Project Gutenberg)</a>", medical)
        self.assertNotIn("Project Gutenberg Library", medical)

    def test_help_page_full_screen_tip(self):
        # DEV A1 2026-12-16: one line on the Help page says how to go full screen and back (F11); not printed.
        self.build()
        page = self.read("help.html")
        self.assertIn(build_pages.FULL_SCREEN_TIP, page)
        self.assertIn("F11</kbd> again", page)
        self.assertRegex(page, r"@media print \{[^}]*p\.fstip \{ display: none; \}")
        self.assertNotIn("F11", self.read("index.html"))

    def test_topic_books_most_useful_first(self):
        # DEV 2026-12-16 (VM check d, i): the Medical page's Books list was by file name (Physical Fitness Q&A
        # second); the Wikipedia page's put Biology Q&A and Gutenberg above Wikipedia.
        for rel, size in (("01-medical/fitness.stackexchange.com_en_all_2026-01.zim", 1),
                          ("01-medical/gutenberg_en_lcc-r_2026-01.zim", 1),
                          ("01-medical/medlineplus.gov_en_all_2025-01.zim", 1),
                          ("01-medical/aaa-unknown_en_2026-01.zim", 1),
                          ("01-medical/zimgit-medicine_en_2024-08.zim", 1),
                          ("05-wikipedia/biology.stackexchange.com_en_all_2026-01.zim", 5),
                          ("05-wikipedia/gutenberg_en_lcc-f_2026-01.zim", 5),
                          ("05-wikipedia/wiktionary_en_all_nopic_2026-01.zim", 20),
                          ("05-wikipedia/wikipedia_en_all_maxi_2026-01.zim", 90)):
            self.make(rel, b"x" * size)
        self.build()

        def books(page):
            part = page[page.index('<h2 class="part">Books</h2>'):]
            return re.findall(r'<li class="row" data-kind="book">.*?<a href="[^"]*(?:#|start-)([^"#]+?)(?:\.html)?">',
                              part[:part.index("</section>")])
        self.assertEqual(books(self.read("medical.html")),
                         ["zimgit-medicine_en_2024-08", "medlineplus.gov_en_all_2025-01",
                          "fitness.stackexchange.com_en_all_2026-01", "gutenberg_en_lcc-r_2026-01",
                          "aaa-unknown_en_2026-01"])      # a book not in BOOK_ORDER comes last
        self.assertEqual(books(self.read("wikipedia.html")),
                         ["wikipedia_en_all_maxi_2026-01", "wiktionary_en_all_nopic_2026-01",
                          "gutenberg_en_lcc-f_2026-01", "biology.stackexchange.com_en_all_2026-01"])

    def test_military_medicine_gets_our_icon(self):
        # DEV 2026-12-16 (VM check c): Kiwix's picture for Military Medicine is cut-off text.
        self.make("01-medical/irp.fas.org_en_military-medicine_2026-10.zim")
        self.make("01-medical/medlineplus.gov_en_all_2025-01.zim")
        self.build()
        for page in ("medical.html", "index.html"):
            html = self.read(page)
            row = re.search(r'<span class="logo own" data-l="">(<svg.*?</svg>)</span>', html)
            self.assertTrue(row, page)
            self.assertEqual(row.group(1), build_pages.icon("medical", 22 if page == "medical.html" else 18))
            self.assertNotIn("illustration/irp.fas.org", html)
            self.assertIn("illustration/medlineplus.gov_en_all_2025-01", html)     # other books keep theirs

    def test_wikipedia_opens_our_start_page(self):
        # DEV 2026-12-16 (VM check h): Kiwix's start page of the big Wikipedia says "User:The other Kiwix
        # guy/Landing". Our links open a start page of ours with a search box for that book.
        self.make("05-wikipedia/wikipedia_en_all_maxi_2026-01.zim")
        self.make("01-medical/wikipedia_en_medicine_maxi_2026-01.zim")
        stale = self.out / "start-wikipedia_en_top1m_nopic_2025-01.html"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text("old")
        self.build()
        home, wiki = self.read("index.html"), self.read("wikipedia.html")
        for page in (home, wiki):
            self.assertIn('href="/start-wikipedia_en_all_maxi_2026-01.html"', page)
            self.assertNotIn('href="/kiwix/viewer#wikipedia_en_all_maxi_2026-01"', page)
        self.assertIn('href="/kiwix/viewer#wikipedia_en_medicine_maxi_2026-01"', self.read("medical.html"))
        start = self.read("start-wikipedia_en_all_maxi_2026-01.html")
        self.assertIn('<form class="search" action="/kiwix/search" method="get" role="search">', start)
        self.assertIn('<input type="hidden" name="books.name" value="wikipedia_en_all_maxi_2026-01">', start)
        self.assertIn('name="pattern"', start)
        self.assertIn('href="/kiwix/random?content=wikipedia_en_all_maxi_2026-01"', start)
        self.assertIn('href="/kiwix/viewer#wikipedia_en_all_maxi_2026-01"', start)
        self.assertFalse(stale.exists())
        self.assertFalse((self.out / "start-wikipedia_en_medicine_maxi_2026-01.html").exists())

    def test_tidy_book_names(self):
        # DEV 2026-12-16 (VM check f, j): wikiHow without Kiwix's slogan, Wikisource without the typo; search.js
        # gets Kiwix's own title too, to rename the book on its results.
        tidy = build_pages.tidy_book
        how = tidy({"name": "wikihow_en_maxi_2023-03", "title": "wikiHow: How-to instructions you can trust.",
                    "description": ""})
        self.assertEqual((how["title"], how["description"]), ("wikiHow", "How-to instructions you can trust."))
        ws = tidy({"name": "wikisource_en_all_maxi_2026-09", "title": "Wikisource",
                   "description": "Wikisource is an library of public domain texts"})
        self.assertNotIn("an library", ws["description"])
        self.make("03-repair/wikihow_en_maxi_2023-03.zim")
        self.build()
        data = json.loads(re.search(r'<script id="books" type="application/json">(.*?)</script>',
                                    self.read("search.html"), re.S).group(1))
        book = [b for t in data["topics"] for b in t["books"] if b["name"] == "wikihow_en_maxi_2023-03"][0]
        self.assertEqual(book["kiwixTitle"], "Title of wikihow_en_maxi_2023-03")

    def test_distinct_labels(self):
        label = build_pages.distinct_labels
        self.assertEqual(label([("Wiki", "A", "a_2026-01"), ("Other", "B", "b_2026-01")]), ["Wiki", "Other"])
        # Same title, descriptions that say nothing more (or the same thing): title plus the file name, no date.
        self.assertEqual(label([("Wikipedia", "Wikipedia", "wikipedia_en_all_maxi_2026-10"),
                                ("Wikipedia", "", "wikipedia_en_simple_all_maxi_2026-10")]),
                         ["Wikipedia (wikipedia en all maxi)", "Wikipedia (wikipedia en simple all maxi)"])
        self.assertEqual(label([("T", "Same", "x_2026-01"), ("T", "Same", "y_2026-01a")]),
                         ["T (x)", "T (y)"])
        # A "Something: " start is dropped only when the repeated books share it.
        self.assertEqual(label([("T", "One: a", "x"), ("T", "Two: b", "y")]), ["One: a", "Two: b"])
        self.assertEqual(label([("T", "One: a", "x"), ("T", "One: b", "y")], short=False), ["One: a", "One: b"])

    def test_long_collection_folds_after_eight(self):
        for n in range(11):
            self.make(f"04-food/s{n:02d}.stackexchange.com_en_all_2026-02.zim")
        self.make("04-food/a.pdf")
        self.build()
        home = self.read("index.html")
        part = home[home.index('id="k-stackexchange"'):]
        part = part[:part.index("</section>")]
        shown, folded = part.split("<details>")
        self.assertEqual(shown.count("<li>"), build_pages.SHOW_BOOKS)
        self.assertIn("<summary>Show all 11</summary>", folded)
        self.assertEqual(folded.count("<li>"), 11 - build_pages.SHOW_BOOKS)

    def test_no_view_buttons_without_books(self):
        self.make("01-medical/a.pdf")
        build_pages.build(self.content, self.out, log=self.logs.append)
        home = self.read("index.html")
        self.assertNotIn('class="segmented', home)
        self.assertNotIn('id="by-collection"', home)
        self.assertNotIn(build_pages.HOME_VIEW_SCRIPT, home)

    def test_home_page_map_button_and_search_link(self):
        self.make("05-wikipedia/good.zim")
        self.build()
        self.assertNotIn('class="mapbutton"', self.read("index.html"))
        self.assertIn('"mapPage": null', self.read("search.html"))
        self.make(build_pages.MAP_PAGE, b"<html></html>")
        self.build()
        self.assertIn('<p class="mapbutton"><a href="/files/02-maps/viewer/index.html">', self.read("index.html"))
        self.assertIn('"mapPage": "/files/02-maps/viewer/index.html"', self.read("search.html"))
        script = (Path(build_pages.__file__).parent / "search.js").read_text()
        self.assertIn('data.mapPage + "?q="', script, "the results page links to the map's own search")

    def test_damaged_zim_is_named_not_linked(self):
        self.make("05-wikipedia/good.zim")
        self.make("05-wikipedia/broken.zim")
        self.build()
        topic = self.read("wikipedia.html")
        self.assertIn('href="/kiwix/viewer#good"', topic)
        self.assertNotIn("viewer#broken", topic)
        self.assertIn("broken", topic)
        self.assertIn("Could not be opened", topic)
        self.assertIn('href="/#by-collection"', self.read("index.html"))   # the compact card: the collections view
        self.assertIn('<p class="alllist"><a href="/wikipedia.html">', self.read("index.html"))  # the damaged book
        self.assertTrue(any("could not add" in m for m in self.logs))

    def test_timing_lines_for_the_start_up_log(self):
        # docs/boot-timing.md: one timed line per ZIM (kiwix-manage is the suspected slow step) and a summary.
        self.make("05-wikipedia/good.zim")
        self.make("01-medical/broken.zim")
        self.build()
        per_zim = [m for m in self.logs if m.startswith("timing: kiwix-manage add ")]
        self.assertEqual(sorted(m.split(":")[1].split()[-1] for m in per_zim), ["broken.zim", "good.zim"])
        self.assertTrue(all(re.search(r": [0-9]+\.[0-9] s$", m) for m in per_zim), per_zim)
        self.assertTrue(any(re.fullmatch(r"timing: scan [0-9.]+ s, Kiwix library [0-9.]+ s, pages [0-9.]+ s", m)
                            for m in self.logs), self.logs)

    def test_without_kiwix_manage_zims_are_not_linked(self):
        self.make("05-wikipedia/good.zim")
        build_pages.build(self.content, self.out, log=self.logs.append)
        self.assertNotIn("/kiwix/viewer#", self.read("wikipedia.html"))

    def test_pdf_shelf_lists_every_pdf(self):
        self.make("01-medical/hesperian/a b.pdf")
        self.make("04-food/canning_guide.pdf")
        self.build()
        shelf = self.read("pdfs.html")
        self.assertIn('href="/files/01-medical/hesperian/a%20b.pdf"', shelf)
        self.assertIn(">canning guide</a>", shelf)

    def test_every_pdf_has_a_save_link(self):
        # Phones read a PDF in the PDF.js viewer (nginx, phones' server); "Save" still downloads the file.
        self.make("01-medical/hesperian/a b.pdf")
        self.make("01-medical/c+d.pdf")
        self.build()
        for name in ("pdfs.html", "medical.html"):
            page = self.read(name)
            self.assertIn('class="save" href="/files/01-medical/hesperian/a%20b.pdf?download=1"', page)
            # "+" is escaped, so the viewer's ?file= reads it back as "+", not a space.
            self.assertIn('href="/files/01-medical/c%2Bd.pdf"', page)
            self.assertEqual(page.count(">Save</a>"), 2)

    def test_hidden_files_ignored(self):
        self.make("03-repair/.Trashes/old.pdf")
        self.make("03-repair/._resource.pdf")
        self.make("03-repair/real.pdf")
        self.build()
        shelf = self.read("pdfs.html")
        self.assertIn("real", shelf)
        self.assertNotIn("Trashes", shelf)
        self.assertNotIn("resource", shelf)

    def test_follows_symlinks_like_a_staging_folder(self):
        store = self.tmp / "downloads" / "item"
        store.mkdir(parents=True)
        (store / "guide.pdf").write_bytes(b"%PDF")
        (self.content / "04-food").mkdir(parents=True)
        os.symlink(os.path.relpath(store, self.content / "04-food"), self.content / "04-food" / "item")
        self.build()
        self.assertIn('href="/files/04-food/item/guide.pdf"', self.read("pdfs.html"))

    # -- safety --------------------------------------------------------------------------------------

    def test_never_writes_to_the_content_folder(self):
        self.make("01-medical/a.zim")
        self.make("02-maps/topo/q.pdf")
        before = snapshot(self.content)
        self.build(hotspot_ssid="EMERGENCY-INFO")
        self.assertEqual(before, snapshot(self.content))

    def test_refuses_to_write_inside_content(self):
        self.make("01-medical/a.pdf")
        for bad in (self.content, self.content / "www"):
            with self.assertRaises(ValueError):
                build_pages.build(self.content, bad, log=self.logs.append)
        self.assertEqual(build_pages.main(["--content", str(self.content), "--out",
                                           str(self.content / "x")]), 2)
        self.assertFalse((self.content / "x").exists())

    # -- phone card (DEV A1 2026-12-04: built now, shown only when the hotspot runs) -------------------

    def test_phone_card_hidden_without_hotspot(self):
        self.build()
        self.assertFalse((self.out / "phone.html").exists())
        self.assertNotIn("Use this on your phone", self.read("index.html"))

    def test_phone_card_shown_with_hotspot_and_removed_after(self):
        self.build(hotspot_ssid="Family <Info>")
        card = self.read("phone.html")
        self.assertIn("<b>Family &lt;Info&gt;</b>", card)
        self.assertIn("no password", card)
        home = self.read("index.html")
        self.assertIn("Use this on your phone", home)
        self.assertIn("Join <b>Family &lt;Info&gt;</b>. There is no password.", home)
        self.build()
        self.assertFalse((self.out / "phone.html").exists())
        self.assertFalse((self.out / "phone-online.html").exists())
        self.assertNotIn("Use this on your phone", self.read("index.html"))

    def test_use_my_web_browser_button(self):
        # DEV 2026-12-23: info.lan opened in the sign-in window but not in the phone's own browser.
        self.build(hotspot_ssid="X", hotspot_address="http://info.lan/", hotspot_ip="10.42.0.1")
        home = self.read("index.html")
        self.assertIn('id="use-browser" hidden>', home)      # shown only when /phone-state says so
        self.assertIn('href="/use-browser"', home)
        self.assertLess(home.index('id="use-browser"'), home.index('id="by-topic"') if 'id="by-topic"' in home
                        else len(home))
        online = self.read("phone-online.html")
        self.assertIn("<b>http://10.42.0.1</b> (or <b>http://info.lan</b>)", online)
        card = self.read("phone.html")
        for part in ("Use my web browser", "airplane mode", "Use secure DNS", 'Open http://10.42.0.1/'):
            self.assertIn(part, card)
        self.build()
        self.assertNotIn('id="use-browser"', self.read("index.html"))

    def test_hotspot_problem_notice(self):
        """DEV A5 2026-12-15: when the hotspot could not start, the home page says why, with the adapter hint."""
        self.make("01-medical/a.pdf")
        for status, words in (("no-wifi", "no WiFi that works here"), ("no-ap", "cannot make a hotspot"),
                              ("failed", "did not start")):
            with self.subTest(status=status):
                self.build(hotspot_problem=status)
                home = self.read("index.html")
                self.assertIn(f'id="hotspot-problem" data-status="{status}"', home)
                self.assertIn("Phones cannot connect to this laptop:", home)
                self.assertIn(words, home)
                self.assertIn("USB WiFi adapter", home)
        for status in (None, "off", "running"):       # off is the family's choice; running needs no warning
            with self.subTest(status=status):
                self.build(hotspot_problem=status)
                self.assertNotIn("hotspot-problem", self.read("index.html"))
        self.build(hotspot_ssid="X", hotspot_problem="failed")    # the hotspot runs after all: no warning
        self.assertNotIn("hotspot-problem", self.read("index.html"))
        rc = build_pages.main(["--content", str(self.content), "--out", str(self.out), "--hotspot-problem", "no-ap"])
        self.assertEqual(rc, 0)
        self.assertIn('data-status="no-ap"', self.read("index.html"))
        start = (LIB / "start.sh").read_text()
        self.assertIn('no-wifi|no-ap|failed) args+=(--hotspot-problem "$status")', start)

    def test_wifi_name_is_one_setting(self):
        settings = (LIB.parent.parent.parent.parent / "etc" / "emergency-info" / "settings").read_text()
        self.assertRegex(settings, r'(?m)^HOTSPOT_SSID="Emergency-Info"')
        start = (LIB / "start.sh").read_text()
        self.assertIn(". /etc/emergency-info/settings", start)
        self.assertIn("hotspot-running", start)

    def test_main_cli(self):
        self.make("01-medical/a.zim")
        rc = build_pages.main(["--content", str(self.content), "--out", str(self.out),
                               "--kiwix-manage", str(self.manage), "--library", str(self.library)])
        self.assertEqual(rc, 0)
        self.assertIn("viewer#a", self.read("index.html"))   # one book: the tile opens it

    def test_read_library_relative_paths(self):
        zim = self.make("05-wikipedia/w.zim")
        self.library.parent.mkdir(parents=True)
        rel = os.path.relpath(zim, self.library.parent)
        self.library.write_text(f'<library><book id="1" path="{rel}" title="W"/></library>')
        books = build_pages.read_library(self.library)
        self.assertEqual(books[os.path.realpath(zim)]["name"], "w")

    # -- whole-drive search (docs/search-recommendation.md) ------------------------------------------

    def search_data(self):
        page = self.read("search.html")
        m = re.search(r'<script id="books" type="application/json">\n(.*?)\n</script>', page, re.S)
        self.assertIsNotNone(m)
        return json.loads(m.group(1))

    def test_search_box_on_home_page_when_there_are_books(self):
        self.make("01-medical/wikipedia_en_medicine_maxi_2026-01.zim")
        self.build()
        home = self.read("index.html")
        self.assertIn('<form class="search" action="/search.html" method="get"', home)
        self.assertIn('name="q"', home)
        self.assertLess(home.index('class="search"'), home.index('class="cards"'))   # above the cards

    def test_no_search_box_without_books(self):
        self.make("01-medical/a.pdf")                  # PDFs alone are not searchable without the index ZIM
        self.build()
        self.assertNotIn('class="search"', self.read("index.html"))
        self.assertEqual([t["books"] for t in self.search_data()["topics"]], [[]] * 5)

    def test_search_groups_books_by_topic_in_priority_order(self):
        self.make("05-wikipedia/wikipedia_en_all_nopic_2026-01.zim")
        self.make("05-wikipedia/ted_mul_health_2026-01.zim")
        self.make("01-medical/wikipedia_en_medicine_maxi_2026-01.zim")
        self.make("01-medical/pdf-text-medical.zim")
        self.make("02-maps/pdf-text-maps.zim")
        self.make("04-food/broken_cooking.zim")         # refused by kiwix-manage: not searchable
        self.build()
        topics = self.search_data()["topics"]
        self.assertEqual([t["key"] for t in topics], ["medical", "maps", "repair", "food", "wikipedia"])
        self.assertEqual([t["title"] for t in topics][0], "Medical help")
        by_key = {t["key"]: t for t in topics}
        # The PDF text ZIM comes first in its topic, so its results are not pushed down by big books.
        self.assertEqual([b["name"] for b in by_key["medical"]["books"]],
                         ["pdf-text-medical", "wikipedia_en_medicine_maxi_2026-01"])
        self.assertEqual([b["pdfText"] for b in by_key["medical"]["books"]], [True, False])
        self.assertEqual([b["name"] for b in by_key["maps"]["books"]], ["pdf-text-maps"])
        self.assertEqual(by_key["repair"]["books"], [])
        self.assertEqual(by_key["food"]["books"], [])
        langs = {b["name"]: b["lang"] for b in by_key["wikipedia"]["books"]}
        self.assertEqual(langs, {"ted_mul_health_2026-01": "mul", "wikipedia_en_all_nopic_2026-01": "eng"})

    def test_pdf_text_zims_are_for_search_only(self):
        self.make("01-medical/pdf-text-medical.zim")
        self.make("01-medical/hesperian/wtnd.pdf")
        self.build()
        home = self.read("index.html")
        self.assertNotIn("pdf-text-medical", home)
        self.assertNotIn("pdf-text-medical", self.read("medical.html"))
        self.assertIn('id="s-medical" href="/medical.html"', home)  # one PDF, but Help now is on the page
        self.assertIn('class="search"', home)          # but the search box is there

    def test_search_page_json_cannot_end_the_script(self):
        self.make("01-medical/a.zim")
        # A book title with "</script>" must not break out of the JSON block.
        self.library.parent.mkdir(parents=True, exist_ok=True)
        found = build_pages.scan(self.content)
        books = {os.path.realpath(self.content / "01-medical/a.zim"):
                 {"title": "</script><b>x", "description": "", "name": "a", "language": "eng"}}
        page = build_pages.search_page(found, books)
        self.assertEqual(page.count("</script>"), 5)    # the real script ends only (2 + Day / Night + Text size)

    def test_search_script_is_copied_and_valid(self):
        self.build()
        js = self.read("search.js")
        self.assertEqual(js, (LIB / "search.js").read_text(encoding="utf-8"))
        self.assertIn('"/kiwix/"', js)
        self.assertIn("books.name=", js)
        self.assertIn('src="/search.js"', self.read("search.html"))
        node = shutil.which("node")
        if node:                                       # syntax check where Node.js is installed
            subprocess.run([node, "--check", str(LIB / "search.js")], check=True)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_search_results_tidied(self):
        # DEV 2026-12-16 (VM check g, "tourniquet"): no disambiguation or category pages; a band, film, song...
        # after the rest; the book named as on our pages. Asks for 3x the shown results, so 5 are left.
        code = ("const t=require(process.argv[1]).tidy; const items=JSON.parse(process.argv[2]);"
                "console.log(JSON.stringify(t(items,{'wikiHow: How-to instructions you can trust.':'wikiHow'})))")
        items = [{"title": "Tourniquet (band)", "book": "Wikipedia"},
                 {"title": "Tourniquet (disambiguation)", "book": "Wikipedia"},
                 {"title": "Category:American law by year", "book": "Wikipedia"},
                 {"title": "_categories_partials_Category:American_novels_by_year_subcats_1", "book": "Wikipedia"},
                 {"title": "Tourniquet", "book": "wikiHow: How-to instructions you can trust."},
                 {"title": "Hair tourniquet", "book": "Wikipedia"}]
        out = json.loads(subprocess.run(["node", "-e", code, str(LIB / "search.js"), json.dumps(items)],
                                        check=True, capture_output=True, text=True).stdout)
        self.assertEqual([(i["title"], i["book"]) for i in out],
                         [("Tourniquet", "wikiHow"), ("Hair tourniquet", "Wikipedia"),
                          ("Tourniquet (band)", "Wikipedia")])
        self.assertIn("pageLength=", (LIB / "search.js").read_text())
        self.assertIn("var ASK_FOR = PER_TOPIC * 3;", (LIB / "search.js").read_text())

    def test_pdf_reader_page_and_script(self):
        # Phones are sent to /pdf.html for PDFs (nginx, phones' server), because many phone browsers
        # download PDFs instead of showing them (DEV's real test, 2026-12-06).
        self.build()
        js = self.read("pdf-viewer.js")
        self.assertEqual(js, (LIB / "pdf-viewer.js").read_text(encoding="utf-8"))
        page = self.read("pdf.html")
        self.assertIn('src="/pdfjs/build/pdf.js"', page)          # Ubuntu libjs-pdf, nginx /pdfjs/
        self.assertIn('src="/pdf-viewer.js"', page)
        self.assertIn('"/pdfjs/"', js)
        self.assertIn('build/pdf.worker.js', js)
        # Every element the script looks up is on the page.
        for element in re.findall(r'getElementById\("([^"]+)"\)', js):
            self.assertIn(f'id="{element}"', page)
        # Only PDFs on the drive: a ?file= from another site is refused.
        self.assertIn('/^\\/(files|kiwix\\/content)\\/.+\\.pdf$/i', js)
        node = shutil.which("node")
        if node:
            subprocess.run([node, "--check", str(LIB / "pdf-viewer.js")], check=True)

    def test_nginx_sends_phones_to_the_reader(self):
        # The map that nginx uses must point at the page build_pages writes.
        conf = (REPO / "phase2/rootfs/etc/nginx/conf.d/emergency-info-pdf.conf").read_text()
        self.assertIn('"/pdf.html?file=$pdf"', conf)
        self.assertIn("libjs-pdf", (REPO / "phase2/packages-add.txt").read_text())

    def test_search_script_knows_pdf_text_page_format(self):
        # search.js reads the PDF link off a PDF text page and trims its "where" note; both come from
        # content/pdf_index.py page_html.
        sys.path.insert(0, str(REPO / "content"))
        import pdf_index  # noqa: E402  pylint: disable=import-outside-toplevel
        page = pdf_index.page_html("Book, page 3", "Item", "01-medical/b c.pdf", 3, "words")
        self.assertIn('<a href="/files/01-medical/b%20c.pdf#page=3">', page)
        self.assertIn("otherwise open the file from its folder)", page)
        self.assertIn("otherwise open the file from its folder\\)", (LIB / "search.js").read_text())
        self.assertIn("a[href^=\"/files/\"]", (LIB / "search.js").read_text())
        self.assertEqual(build_pages.PDF_TEXT_PREFIX, pdf_index.ZIM_PREFIX)

    def test_reuse_library_keeps_kiwix_library(self):
        self.make("01-medical/a.zim")
        self.build()
        before = self.library.read_bytes()
        self.manage.write_text("#!/bin/sh\nexit 1\n")   # would break a rebuild
        self.build(reuse_library=True, hotspot_ssid="X")
        self.assertEqual(self.library.read_bytes(), before)
        self.assertIn("viewer#a", self.read("index.html"))
        self.assertTrue((self.out / "phone.html").exists())

    def test_phone_card_shows_address_and_fallback_ip(self):
        self.build(hotspot_ssid="X", hotspot_address="http://info.lan/", hotspot_ip="10.42.0.1")
        self.assertIn("<b>http://10.42.0.1</b> (or <b>http://info.lan</b>)", self.read("phone.html"))
        home = self.read("index.html")
        self.assertIn("go to <b>http://10.42.0.1</b> (or <b>http://info.lan</b>)", home)
        self.assertIn('href="/phone.html"', home)


if __name__ == "__main__":
    unittest.main()
