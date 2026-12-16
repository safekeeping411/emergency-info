"""Offline checks of the street map page (content/map-viewer/): its search code (run with Node when
installed), that it matches the Python index builder (content/map_search.py), and that the page only
loads files that are on the drive (no Internet)."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VIEWER = REPO / "content" / "map-viewer"
sys.path.insert(0, str(REPO / "content"))
import map_sample  # noqa: E402  pylint: disable=wrong-import-position
import map_search  # noqa: E402  pylint: disable=wrong-import-position

NODE = shutil.which("node")


def js_list(name):
    """The quoted strings of a JS `const NAME = new Set([...])` or array in search.js."""
    text = (VIEWER / "search.js").read_text()
    m = re.search(rf"export const {name} = (?:new Set\()?\[(.*?)\]\)?;", text, re.S)
    return re.findall(r'"([^"]*)"', m.group(1))


class SameAsPython(unittest.TestCase):
    def test_stop_words(self):
        self.assertEqual(set(js_list("STOP_WORDS")), map_search.STOP_WORDS)

    def test_abbreviations(self):
        text = (VIEWER / "search.js").read_text()
        body = re.search(r"export const ABBREVIATIONS = \{(.*?)\};", text, re.S).group(1)
        got = {k: re.findall(r'"([^"]*)"', v) for k, v in re.findall(r"(\w+): \[([^\]]*)\]", body)}
        self.assertEqual(got, map_search.ABBREVIATIONS)

    def test_kind_words_use_kind_files(self):
        text = (VIEWER / "search.js").read_text()
        kinds = set()
        for _typed, k in re.findall(r"\[\[(.*?)\], \[(.*?)\], \"", text):
            kinds |= set(re.findall(r'"([^"]*)"', k))
        self.assertTrue(kinds)
        self.assertEqual(kinds - set(map_search.KIND_FILES), set(), "every kind the page asks for has a file")
        self.assertEqual(set(map_search.KIND_FILES) - kinds, set(), "every kind file can be asked for")


class Offline(unittest.TestCase):
    def test_no_internet_addresses(self):
        for name in ("index.html", "map.js", "map.css", "search.js"):
            text = (VIEWER / name).read_text()
            # Loads only: scripts, style sheets, imports, fetch(). (The OpenStreetMap credit link is a plain link.)
            loads = re.findall(r"""src=["']((?:https?:)?//[^"']+)""", text)
            loads += re.findall(r"""<link[^>]*href=["']((?:https?:)?//[^"']+)""", text)
            loads += re.findall(r"""(?:import|fetch\()\s*[^;\n]*?["']((?:https?:)?//[^"']+)""", text)
            self.assertEqual(loads, [], f"{name} loads from the Internet")
            self.assertNotIn("cdn", text.lower(), name)

    def test_page_loads_the_pinned_files(self):
        html = (VIEWER / "index.html").read_text()
        js = (VIEWER / "map.js").read_text()
        for path in ("maplibre-gl/dist/maplibre-gl.css", "pmtiles/dist/pmtiles.js", "basemaps/dist/basemaps.js",
                     "map.js", "map.css"):
            self.assertIn(path, html)
        self.assertIn("./maplibre-gl/dist/maplibre-gl.mjs", js)
        self.assertIn("basemaps-assets/fonts/", js)
        self.assertIn('"basemaps-assets/sprites/v4/" + mode.flavor', js)
        manifest = (REPO / "content" / "manifest.yaml").read_text()
        for kept in ("dist/maplibre-gl.mjs", "dist/maplibre-gl-worker.mjs", "dist/maplibre-gl.css",
                     "dist/pmtiles.js", "dist/basemaps.js", "fonts/", "sprites/"):
            self.assertIn(kept, manifest, "the map-viewer-files item keeps what the page loads")

    def test_nginx_sends_mjs_as_javascript(self):
        # Browsers refuse a module script sent as application/octet-stream, which is what Ubuntu 24.04's
        # nginx sends for .mjs without this line (found by serving the page with the real nginx).
        site = (REPO / "phase2" / "rootfs" / "etc" / "nginx" / "snippets" / "emergency-info-site.conf").read_text()
        self.assertRegex(site, r"types \{[^}]*text/javascript mjs;")
        self.assertRegex(site, r"types \{[^}]*application/vnd.pmtiles pmtiles;")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_scripts_parse(self):
        for name in ("map.js", "search.js"):
            with tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / (Path(name).stem + ".mjs")
                copy.write_text((VIEWER / name).read_text())
                r = subprocess.run([NODE, "--check", str(copy)], capture_output=True, text=True, check=False)
                self.assertEqual(r.returncode, 0, r.stderr)


class BackgroundMaps(unittest.TestCase):
    """The background map buttons (DEV 2026-12-10): the page opens on the plain street map (it used to open
    with terrain shading under the streets), Terrain and Night are one press away under the zoom buttons."""

    def setUp(self):
        self.js = (VIEWER / "map.js").read_text()
        m = re.search(r"export const BASEMAPS = \[(.*?)\n\];", self.js, re.S)
        self.modes = {i: (f, h == "true") for i, f, h in re.findall(
            r'id: "(\w+)",.*?flavor: "(\w+)", hills: (true|false)', m.group(1))}

    def test_opens_on_the_street_map_without_terrain(self):
        self.assertIn('export const DEFAULT_BASEMAP = "street";', self.js)
        self.assertEqual(self.modes["street"], ("light", False))
        self.assertIn("const first = basemapForTheme(DEFAULT_BASEMAP, pageIsNight());", self.js)
        self.assertRegex(self.js, r"style: buildStyle\(base, details, terrains, modeById\(first\), houses\)")
        # Terrain layers are added only for a mode that asks for hills.
        self.assertIn("if (terrains.length && mode.hills) {", self.js)

    def test_modes(self):
        self.assertEqual(self.modes, {"street": ("light", False), "terrain": ("light", True), "night": ("dark", False)})
        # Every flavor is a Protomaps color set; its icons come from sprites/, which the manifest keeps whole.
        self.assertTrue(all(f in ("light", "dark", "white", "grayscale", "black") for f, _ in self.modes.values()))
        # Terrain is offered only when the drive has a terrain file.
        # (an empty list is truthy in JavaScript: the length is what counts)
        self.assertIn("BASEMAPS.filter((m) => !m.hills || terrains.length)", self.js)

    def test_buttons_sit_under_the_zoom_buttons(self):
        nav = self.js.index("new maplibregl.NavigationControl(")
        ctl = self.js.index("new BasemapControl(")
        self.assertLess(nav, ctl)
        self.assertIn('map.addControl(control, "top-right");', self.js[ctl:ctl + 400])
        self.assertIn('setAttribute("aria-pressed"', self.js)
        css = (VIEWER / "map.css").read_text()
        self.assertIn('.maplibregl-ctrl-group.basemap button[aria-pressed="true"]', css)

    def test_terrain_above_every_earth_fill(self):
        # Base and detail files each draw an opaque earth; shading under the detail earth was hidden there.
        self.assertIn(r"/(^|-)(earth|landcover)$/.test(l.id)).lastIndexOf(true)", self.js)
        self.assertIn('type: "color-relief"', self.js)

    def test_sample_terrain_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = map_sample.write_sample_terrain(tmp, zmax=3, size=16)
            pm = map_search.PMTiles(path)
            with pm:
                self.assertEqual(pm.tile_type, 2)
                self.assertEqual(pm.max_zoom, 3)
        # Terrarium encoding round trip at the hill top.
        h = map_sample.elevation(map_sample.HILL[0], map_sample.HILL[1])
        self.assertGreater(h, 400)
        self.assertLess(map_sample.elevation(-74.67, 39.626), 40)


NODE_TEST = r"""
import * as S from "%(search)s";
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
const dir = %(dir)s;
const index = JSON.parse(readFileSync(dir + "/index.json", "utf8"));
const rows = (files) => files.flatMap((f) => S.parseRows(gunzipSync(readFileSync(dir + "/" + f)).toString()));
const center = { lat: 39.926, lon: -75.12 };
const out = {};
for (const q of ["sampleton", "main st", "kings hwy", "oak ave sampleton", "general hosp", "nowhereville", "SAMPLE   creek"]) {
  const hits = S.matchRows(rows(S.shardFiles(q, index)), q, center);
  out[q] = hits.slice(0, 3).map((h) => [h.name, h.kind]);
}
const kq = S.kindQuery("nearest hospital");
out.kind = kq;
out.kindRows = S.nearestRows(rows(kq.kinds.map((k) => index.kinds[k]).filter(Boolean)), center).map((h) => h.name);
out.none = S.kindQuery("main street");
out.words = S.words("Saint-Étienne Rd.");
out.dist = S.distanceText(S.distanceKm(39.926, -75.12, 39.926, -75.07), S.direction(39.926, -75.12, 39.926, -75.07));
out.here = S.distanceText(0.01, "north");
out.label = [S.kindLabel("fire_station"), S.kindLabel("street"), S.kindLabel("some_new_kind")];
out.parse = {};
for (const q of ["12 Main St, Camden, NJ", "12, Main St, Camden, NJ", "Main St, Camden, NJ",
                 "Camden, NJ", "Camden, New Jersey", "Main St, Camden NJ 08102", "12A Main St, Camden",
                 "1st Street, Sampleton, PA", "Kings Hwy, nj", "Main St, Port Washington", "main street", "12 Main St, N.J.",
                 "Rua Augusta 12, Lisboa", "Rua Augusta, 12, Lisboa", "Avenida da Liberdade 100, Lisboa, Portugal",
                 "R. Augusta 12A, Lisboa PT", "Route 9, Camden", "Lisboa, Portugal"]) {
  out.parse[q] = S.parseAddress(q);
}
out.addr = {};
const far = { lat: 41.5, lon: -74.0 };   // map moved away: the town in the query decides, not the map
for (const q of ["Mill Rd, Sampleton, NJ", "Mill Rd, Sampleton, PA", "12 Mill Road, Sampleton, PA", "Sampleton, PA",
                 "Sampleton, NJ", "Oak Ave, Sampleton, NJ", "Oak Ave, Sampleton, PA", "Oak Ave, Nowhereville, NJ",
                 "Sample General Hospital, Sampleton, NJ", "Main St, NJ"]) {
  const a = S.parseAddress(q);
  const r = S.addressSearch(rows(S.addressShardFiles(a, index)), a, far);
  out.addr[q] = { title: r.title, note: r.note, first: r.hits.length ? [r.hits[0].name, r.hits[0].kind, S.whereText(r.hits[0])] : null };
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class SearchInNode(unittest.TestCase):
    """The page's search code run by Node against an index built from the sample map files."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        content = cls.tmp / "c"
        map_sample.write_sample_maps(content / "02-maps" / "streets")
        map_search.index_profile(content, log=lambda *_: None)
        script = cls.tmp / "t.mjs"
        script.write_text(NODE_TEST % {"search": (VIEWER / "search.js").as_uri(),
                                       "dir": json.dumps(str(content / map_search.SEARCH_DIR))})
        r = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=False)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_name_search(self):
        o = self.out
        self.assertEqual(o["sampleton"][0], ["Sampleton", "town"])
        self.assertEqual(o["main st"][0], ["Main Street", "street"])
        self.assertEqual(o["kings hwy"][0], ["Kings Highway", "street"])
        self.assertEqual(o["oak ave sampleton"][0], ["Oak Avenue", "street"])
        self.assertEqual(o["general hosp"][0], ["Sample General Hospital", "hospital"])
        self.assertEqual(o["nowhereville"], [])
        self.assertEqual(o["SAMPLE   creek"][0], ["Sample Creek", "river"])

    def test_same_first_results_as_python(self):
        out = self.tmp / "c" / map_search.SEARCH_DIR
        for q in ("sampleton", "main st", "kings hwy", "general hosp"):
            self.assertEqual(self.out[q][0][0], map_search.search(out, q)[0][0], q)

    def test_kind_search(self):
        self.assertEqual(self.out["kind"], {"kinds": ["hospital"], "label": "Hospitals"})
        self.assertEqual(self.out["kindRows"], ["Sample General Hospital"])
        self.assertIsNone(self.out["none"])

    def test_parse_address(self):
        p = self.out["parse"]
        full = {"number": "12", "street": "Main St", "town": "Camden", "place": "", "state": "NJ"}
        self.assertEqual(p["12 Main St, Camden, NJ"], full)
        self.assertEqual(p["12, Main St, Camden, NJ"], full, "the house number as its own part")
        self.assertEqual(p["Main St, Camden, NJ"], {**full, "number": ""})
        self.assertEqual(p["Camden, NJ"], {"number": "", "street": "", "town": "", "place": "Camden", "state": "NJ"})
        self.assertEqual(p["Camden, New Jersey"]["state"], "NJ", "full state name")
        self.assertEqual(p["Main St, Camden NJ 08102"], {**full, "number": ""}, "no comma before the state, ZIP code")
        self.assertEqual(p["12A Main St, Camden"], {**full, "number": "12A", "state": ""})
        self.assertEqual(p["1st Street, Sampleton, PA"]["street"], "1st Street", "1st is a street name, not a number")
        self.assertEqual(p["Kings Hwy, nj"]["place"], "Kings Hwy")
        self.assertEqual(p["Main St, Port Washington"]["town"], "Port Washington", "Washington here is no state")
        self.assertIsNone(p["main street"], "no comma: the plain search")
        self.assertEqual(p["12 Main St, N.J."], {"number": "12", "street": "Main St", "town": "", "place": "", "state": "NJ"})
        # Portugal (DEV A1 2026-12-16): the number after the street, with or without its own comma.
        rua = {"number": "12", "street": "Rua Augusta", "town": "Lisboa", "place": "", "state": ""}
        self.assertEqual(p["Rua Augusta 12, Lisboa"], rua)
        self.assertEqual(p["Rua Augusta, 12, Lisboa"], rua)
        self.assertEqual(p["Avenida da Liberdade 100, Lisboa, Portugal"],
                         {**rua, "number": "100", "street": "Avenida da Liberdade", "state": "PT"})
        self.assertEqual(p["R. Augusta 12A, Lisboa PT"], {**rua, "number": "12A", "street": "R. Augusta", "state": "PT"})
        self.assertEqual(p["Route 9, Camden"]["street"], "Route 9", "a US road number is no house number")
        self.assertEqual(p["Route 9, Camden"]["number"], "")
        self.assertEqual(p["Lisboa, Portugal"], {"number": "", "street": "", "town": "", "place": "Lisboa", "state": "PT"})

    def test_address_search(self):
        a = self.out["addr"]
        self.assertEqual(a["Mill Rd, Sampleton, NJ"]["first"], ["Mill Road", "street", "near Sampleton, NJ"])
        self.assertEqual(a["Mill Rd, Sampleton, PA"]["first"], ["Mill Road", "street", "near Sampleton, PA"],
                         "the same street and town names in another state")
        self.assertEqual(a["Mill Rd, Sampleton, NJ"]["note"], "")
        hn = a["12 Mill Road, Sampleton, PA"]
        self.assertEqual(hn["first"], ["Mill Road", "street", "near Sampleton, PA"])
        self.assertIn("House numbers are not in the offline map", hn["note"])
        self.assertIn("number 12", hn["note"])
        self.assertEqual(a["Sampleton, PA"]["first"], ["Sampleton", "village", "Pennsylvania"])
        self.assertEqual(a["Sampleton, NJ"]["first"], ["Sampleton", "town", "New Jersey"])
        self.assertEqual(a["Oak Ave, Sampleton, NJ"]["first"][:2], ["Oak Avenue", "street"])
        miss = a["Oak Ave, Sampleton, PA"]
        self.assertEqual(miss["first"], ["Sampleton", "village", "Pennsylvania"], "no such street there: the town")
        self.assertIn("No street called", miss["note"])
        self.assertIn("No town called", a["Oak Ave, Nowhereville, NJ"]["note"])
        self.assertEqual(a["Oak Ave, Nowhereville, NJ"]["first"][0], "Oak Avenue")
        self.assertEqual(a["Sample General Hospital, Sampleton, NJ"]["first"][:2], ["Sample General Hospital", "hospital"])
        self.assertEqual(a["Main St, NJ"]["first"][:2], ["Main Street", "street"])

    def test_text(self):
        self.assertEqual(self.out["words"], ["saint", "etienne", "rd"])
        self.assertEqual(self.out["dist"], "2.6 miles east")
        self.assertEqual(self.out["here"], "here")
        self.assertEqual(self.out["label"], ["Fire station", "Street", "Some new kind"])


if __name__ == "__main__":
    unittest.main()


class PageLook(unittest.TestCase):
    """The street map page looks like the other pages (DEV 2026-12-13, second pass): the top bar and colours the
    laptop writes at every boot (build_pages.py map-bar.js and pages.css), Day / Night colours on the search box,
    the results card and MapLibre's own buttons, and the map's Street / Night background following the page's
    Day / Night (DEV A1 2026-12-13)."""

    def setUp(self):
        self.html = (VIEWER / "index.html").read_text()
        self.css = (VIEWER / "map.css").read_text()
        self.js = (VIEWER / "map.js").read_text()

    def test_top_bar_and_colours_from_the_laptop(self):
        head = self.html.split("</head>")[0]
        self.assertLess(head.index('href="/pages.css"'), head.index('href="map.css"'), "map.css changes pages.css")
        self.assertIn('<script src="/map-bar.js"></script>', head, "Day / Night set before the page is drawn")
        body = self.html.split("<body", 1)[1]
        self.assertLess(body.index('<div id="topbar"><a class="home" href="/">'),
                        body.index("<script>if (window.infoPrepperBar) window.infoPrepperBar();</script>"))
        self.assertIn('<form id="search" class="search"', body)
        # <main> is the pages' centred column; the map is a full-width box.
        self.assertNotIn("<main", body)

    def test_colours_are_the_page_colours(self):
        # The old page's own navy and yellow are gone; every colour is a pages.css variable, with Day values under
        # :where(html) (no weight) for a drive opened without the laptop's pages.css.
        rules = self.css.split("}", 1)[1]
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,6}\b", rules), [])
        self.assertIn(":where(html) { --page: #f6f5f0;", self.css)
        for part in ("#results {", ".results-head {", ".maplibregl-ctrl-group {", ".maplibregl-popup-content {",
                     '.maplibregl-ctrl-group.basemap button[aria-pressed="true"] { background: var(--accent);'):
            self.assertIn(part, self.css)
        self.assertIn(':root[data-theme="dark"] .maplibregl-ctrl-icon { filter: invert(1)', self.css)

    def test_phone_bar_keeps_every_button(self):
        phone = self.css[self.css.index("@media (max-width: 40em)"):]
        self.assertIn(".mappage .brand .name { display: none; }", phone)
        self.assertNotIn("overflow-x", phone, "no button hidden off the side of the screen")

    def test_map_follows_the_page_night(self):
        self.assertIn("new MutationObserver(() => control.pick(basemapForTheme(control.current, pageIsNight())))",
                      self.js)
        self.assertIn('attributeFilter: ["data-theme"]', self.js)
        self.assertIn('new ResizeObserver(() => map.resize()).observe($("mapwrap"))', self.js)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_basemap_for_theme(self):
        m = re.search(r"(export const DEFAULT_BASEMAP.*?\nexport function basemapForTheme.*?\n\})", self.js, re.S)
        code = m.group(1).replace("export ", "") + """
const out = [];
for (const [cur, night] of [["street", true], ["night", false], ["street", false], ["night", true],
                            ["terrain", true], ["terrain", false]]) out.push(basemapForTheme(cur, night));
out.push(pageIsNight({ getAttribute: () => "dark" }), pageIsNight({ getAttribute: () => null }));
console.log(JSON.stringify(out));
"""
        r = subprocess.run([NODE, "-e", code], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["night", "street", "street", "night", "terrain", "terrain", True, False])
