#!/usr/bin/env python3
"""Offline tests of the house numbers for the street map (DEV A1 2026-12-13): content/address_index.py (the
builder and its lookup), the big-file PMTiles writer in content/map_search.py, the `openaddresses` fetch kind
through `stage.py download` (local test web server, made-up OpenAddresses files), the map page's maps.json
entry, and the page's house search (content/map-viewer/search.js, run by Node where installed).

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import contextlib
import gzip
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
sys.path.insert(0, str(REPO / "tests"))
import address_index as A  # noqa: E402  pylint: disable=wrong-import-position
import map_sample  # noqa: E402  pylint: disable=wrong-import-position
import map_search  # noqa: E402  pylint: disable=wrong-import-position
import stage  # noqa: E402  pylint: disable=wrong-import-position
import test_fetch  # noqa: E402  pylint: disable=wrong-import-position

NODE = shutil.which("node")
VIEWER = REPO / "content" / "map-viewer"


def feature(number, street, city, lon, lat):
    return {"type": "Feature", "properties": {"hash": "", "number": number, "street": street, "unit": "",
                                              "city": city, "district": "", "region": "", "postcode": "", "id": ""},
            "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def oa_file(path, feats, junk=False):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        if junk:
            f.write("not json\n{\"type\": \"Feature\", \"properties\": {}}\n")
        for ft in feats:
            f.write(json.dumps(ft) + "\n")
    return path


def decode_points(tile):
    """[(px, py, n)] of the addresses layer of a vector tile (independent of the writer's code paths)."""
    out = []
    for field, _w, v in map_search._fields(tile):          # pylint: disable=protected-access
        if field != 3:
            continue
        values, feats, name = [], [], None
        for f2, _w2, v2 in map_search._fields(tile, *v):    # pylint: disable=protected-access
            if f2 == 1:
                name = bytes(tile[v2[0]:v2[1]]).decode()
            elif f2 == 2:
                feats.append(v2)
            elif f2 == 4:
                values.append(map_search._value(tile, *v2))  # pylint: disable=protected-access
        assert name == A.LAYER
        for fs, fe in feats:
            tags = geom = None
            for f3, _w3, v3 in map_search._fields(tile, fs, fe):  # pylint: disable=protected-access
                if f3 == 2:
                    tags = map_search._packed(tile, *v3)           # pylint: disable=protected-access
                elif f3 == 4:
                    geom = map_search._packed(tile, *v3)           # pylint: disable=protected-access
            out.append((map_search.zigzag(geom[1]), map_search.zigzag(geom[2]), values[tags[1]]))
    return out


class Cleaning(unittest.TestCase):
    def test_street_names_written_out(self):
        self.assertEqual(A.clean_street("N     MAPLE ST"), "North Maple Street")
        self.assertEqual(A.clean_street("ST MARYS RD"), "Saint Marys Road")
        self.assertEqual(A.clean_street("MAIN ST N"), "Main Street North")
        self.assertEqual(A.clean_street("ROUTE 120"), "Route 120")
        self.assertEqual(A.clean_street("1ST AVE"), "1st Avenue")
        self.assertEqual(A.clean_street("Fairview Avenue"), "Fairview Avenue", "already written out: kept")
        self.assertEqual(A.clean_street("N"), "N", "a one-word name is never turned into a direction")
        self.assertEqual(A.clean_street(""), "")

    def test_numbers(self):
        self.assertEqual(A.clean_number(" 12 "), "12")
        self.assertEqual(A.clean_number("12 a"), "12A")
        self.assertEqual(A.clean_number("12 - 14"), "12-14")
        self.assertEqual(A.clean_number("12 1/2"), "12 1/2")
        for bad in ("", None, "N/A", "UNIT 4", "1234567"):
            self.assertEqual(A.clean_number(bad), "", bad)

    def test_city_and_state(self):
        self.assertEqual(A.clean_city("CAMDEN"), "Camden")
        self.assertEqual(A.state_of_source("us/pa/allegheny"), "PA")
        self.assertEqual(A.street_key("North Maple Street"), "maple")
        self.assertEqual(A.street_key("Route 9"), "9")


class PortugalCleaning(unittest.TestCase):
    """Portugal's list (INE through OpenAddresses, DEV A1 2026-12-16): all capitals, short forms, no linking words."""

    def test_street_names_written_out(self):
        self.assertEqual(A.clean_street_pt("R DR MANUEL LOUZADA"), "Rua Doutor Manuel Louzada")
        self.assertEqual(A.clean_street_pt("URB S JOAO"), "Urbanização São Joao")
        self.assertEqual(A.clean_street_pt("AV 25 DE ABRIL"), "Avenida 25 de Abril")
        self.assertEqual(A.clean_street_pt("R N SRA DA PIEDADE"), "Rua Nossa Senhora da Piedade")
        self.assertEqual(A.clean_street_pt("LG D PEDRO V"), "Largo Dom Pedro V")
        self.assertEqual(A.clean_street_pt("R"), "R", "a one-word name is kept")
        # The US rules leave "R" and "S" as they are, which the page's typed "Rua" / "Sao" would not find.
        self.assertEqual(A.clean_street("URB S JOAO"), "Urb S Joao")

    def test_city_state_and_key(self):
        self.assertEqual(A.clean_city_pt("VENTOSA DO BAIRRO"), "Ventosa do Bairro")
        self.assertEqual(A.state_of_source("pt/countrywide"), "PT")
        # Filed under the same word whether typed in full or as on the signs (search.js streetKey).
        for typed in ("Rua das Flores", "R Flores", "R. das Flores"):
            self.assertEqual(A.street_key(typed), "flores", typed)
        self.assertEqual(A.street_key(A.clean_street_pt("R DR NOBREGA ARAUJO")), A.street_key("Rua Dr Nobrega Araujo"))
        self.assertEqual(A.street_key(A.clean_street_pt("URB S JOAO")), A.street_key("Urbanizacao Sao Joao"))

    def test_lookup_without_the_linking_words(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        pt = oa_file(tmp / "pt.geojson.gz", [
            feature("12", "R FLORES", "LISBOA", -9.1393, 38.7105),
            feature("", "R FLORES", "LISBOA", -9.1394, 38.7106),                # no number: left out (1 in 3 rows)
            feature("7", "R DR MANUEL LOUZADA", "MEALHADA", -8.4500, 40.3800),
        ])
        A.build([(pt, "PT", "pt/countrywide")], tmp / "hn", tmp / "work", log=lambda *_: None)
        hit = A.lookup(tmp / "hn", "12", "Rua das Flores", "Lisboa", "PT")
        self.assertEqual(hit[0][:4], ("12", "Rua Flores", "Lisboa", "PT"))
        self.assertEqual(A.lookup(tmp / "hn", "7", "R Dr Manuel Louzada", "Mealhada")[0][1], "Rua Doutor Manuel Louzada")


class Writer(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_big_file_gets_leaf_directories(self):
        """Before PMTilesWriter, write_pmtiles put every entry in the root: past ~16 KB a reader could not
        find the tiles. 20,000 tiles need leaves; every one must read back."""
        path = self.tmp / "big.pmtiles"
        w = map_search.PMTilesWriter(path, bounds=(-75, 39, -74, 40))
        tids = [map_search.zxy_to_tileid(16, 19000 + i % 200, 24000 + i // 200) for i in range(20000)]
        for tid in sorted(tids):
            w.add(tid, gzip.compress(str(tid).encode()))
        w.close()
        with map_search.PMTiles(path) as pm:
            self.assertGreater(pm.leaf_length, 0)
            self.assertLessEqual(map_search.HEADER_LEN + pm.root_length, 16384)
            got = {tid: pm.tile_data(off, ln) for tid, run, off, ln in pm.entries()}
            self.assertEqual(len(got), 20000)
            self.assertEqual(got[tids[1234]], str(tids[1234]).encode())
            self.assertEqual((pm.min_zoom, pm.max_zoom), (16, 16))

    def test_tiles_must_come_in_order(self):
        w = map_search.PMTilesWriter(self.tmp / "x.pmtiles")
        w.add(10, b"a")
        with self.assertRaises(ValueError):
            w.add(5, b"b")
        w.data.close()

    def test_children_of_a_bucket_tile_are_one_run(self):
        """The builder writes one zoom-9 bucket after another: that only gives rising tile ids if every zoom 16
        tile of a zoom 9 tile sits in one run of ids, in the parents' order (Hilbert curve)."""
        spans = {}
        for x in range(0, 64, 3):
            for y in range(0, 64, 5):
                tid = map_search.zxy_to_tileid(7, x, y)
                parent = map_search.zxy_to_tileid(4, x >> 3, y >> 3)
                lo, hi = spans.get(parent, (tid, tid))
                spans[parent] = (min(lo, tid), max(hi, tid))
        order = sorted(spans)
        for a, b in zip(order, order[1:]):
            self.assertLess(spans[a][1], spans[b][0])


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        nj = oa_file(cls.tmp / "nj.geojson.gz", [
            feature("12", "N MAIN ST", "SAMPLETON", -75.12, 39.926),
            feature("12", "N MAIN ST", "SAMPLETON", -75.12, 39.926),         # once per flat: kept once
            feature("14", "N MAIN ST", "Sampleton", -75.1198, 39.926),
            feature("", "N MAIN ST", "Sampleton", -75.1196, 39.926),          # no number: left out
            feature("7", "Oak Avenue", "Sampleton", -75.12, 39.927),
            # far away (another zoom 9 tile, which comes earlier on the curve than the first one)
            feature("3", "Lake Road", "Faraway", -70.2, 44.5),
        ], junk=True)
        pa = oa_file(cls.tmp / "pa.geojson.gz", [feature("12", "MAIN ST", "Sampleton", -75.52, 40.036)])
        cls.out = cls.tmp / "house-numbers"
        cls.info = A.build([(nj, "NJ", "us/nj/statewide"), (pa, "PA", "us/pa/test")], cls.out, cls.tmp / "work",
                           log=lambda *_: None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_summary_and_files(self):
        self.assertEqual(self.info["count"], 6, "the duplicate is counted, the numberless and junk lines are not")
        self.assertEqual(self.info["states"], ["NJ", "PA"])
        idx = json.loads((self.out / "index.json").read_text())
        self.assertEqual(idx["tiles"], "addresses.pmtiles")
        self.assertIn("nj-ma", idx["shards"])
        self.assertIn("pa-ma", idx["shards"])
        self.assertFalse((self.tmp / "work").exists(), "temporary files removed")
        self.assertFalse((self.tmp / "house-numbers.new").exists())

    def test_tiles_hold_the_numbers(self):
        with map_search.PMTiles(self.out / "addresses.pmtiles") as pm:
            self.assertEqual((pm.min_zoom, pm.max_zoom, pm.tile_type), (16, 16, 1))
            points = []
            for tid, _run, off, ln in pm.entries():
                z, x, y = map_search.tileid_to_zxy(tid)
                for px, py, n in decode_points(pm.tile_data(off, ln)):
                    lat, lon = map_search.tile_lonlat(z, x, y, px, py, A.EXTENT)
                    points.append((n, round(lat, 4), round(lon, 4)))
        self.assertEqual(sorted(points), sorted([("12", 39.926, -75.12), ("14", 39.926, -75.1198), ("7", 39.927, -75.12),
                                                 ("3", 44.5, -70.2), ("12", 40.036, -75.52)]))

    def test_lookup(self):
        hit = A.lookup(self.out, "12", "Main St", "Sampleton", "NJ")
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0][:4], ("12", "North Main Street", "Sampleton", "NJ"))
        self.assertAlmostEqual(hit[0][4], 39.926, places=4)
        pa = A.lookup(self.out, "12", "Main St", "Sampleton", "PA")
        self.assertEqual(pa[0][1:4], ("Main Street", "Sampleton", "PA"), "same number and town, other state")
        both = A.lookup(self.out, "12", "Main Street", "Sampleton")
        self.assertEqual(both[0][3], "PA", "no state: the exact street name first")
        self.assertEqual(A.lookup(self.out, "16", "Main St", "Sampleton", "NJ"), [])

    def test_street_lines_keep_one_per_house(self):
        lines = A.street_lines([("Main Street", "T", "NJ", "1", 4000000, -7400000),
                                ("Main Street", "T", "NJ", "1", 4000010, -7400010),   # 20 units away: same house
                                ("Main Street", "T", "NJ", "1", 4100000, -7400000),   # far: another place
                                ("Main Street", "T", "NJ", "3", 4000050, -7400000)])
        self.assertEqual(len(lines), 1)
        street, city, state, pts = A.parse_line(lines[0])
        self.assertEqual([p[0] for p in pts], ["1", "1", "3"])

    def test_empty_sources_fail(self):
        empty = oa_file(self.tmp / "empty.geojson.gz", [], junk=True)
        with self.assertRaises(ValueError):
            A.build([(empty, "NJ", "x")], self.tmp / "none", self.tmp / "w2", log=lambda *_: None)
        self.assertFalse((self.tmp / "none").exists())

    def test_source_without_numbers_leaves_its_state_out(self):
        # us/de/statewide's 2026-12-11 run has no house numbers at all: index.json must not list DE, so the
        # page says "House numbers for Delaware are not on this drive" instead of "number not in the list".
        de = oa_file(self.tmp / "de.geojson.gz", [feature("", "MAIN ST", "Dover", -75.52, 39.158)])
        nj = oa_file(self.tmp / "nj2.geojson.gz", [feature("12", "MAIN ST", "Sampleton", -75.12, 39.926)])
        logged = []
        info = A.build([(nj, "NJ", "us/nj/statewide"), (de, "DE", "us/de/statewide")], self.tmp / "nd",
                       self.tmp / "w3", log=logged.append)
        self.assertEqual(info["states"], ["NJ"])
        self.assertEqual(json.loads((self.tmp / "nd" / "index.json").read_text())["states"], ["NJ"])
        self.assertTrue(any("WARNING: us/de/statewide has no usable address" in m for m in logged), logged)


class ManifestSources(unittest.TestCase):
    def test_ten_states_portugal_and_no_numberless_delaware_file(self):
        import yaml
        data = yaml.safe_load((REPO / "content" / "manifest.yaml").read_text())
        item = next(it for it in data["items"] if it["id"] == "map-house-numbers")
        names = [str(n) for f in item["latest_rule"]["files"] for n in f["openaddresses"]]
        states = {A.state_of_source(n) for n in names}
        self.assertEqual(states, {"NJ", "PA", "NY", "ME", "CT", "DE", "MD", "MA", "NH", "VT", "PT"})
        self.assertIn("pt/countrywide", names)          # Portugal, DEV A1 2026-12-16
        self.assertNotIn("usb64", item["profiles"])     # usb128 and up, like the US (DEV A1 2026-12-16)
        # us/de/statewide's 2026-12-11 run has no house numbers (checked 2026-12-15): the counties instead.
        self.assertNotIn("us/de/statewide", names)
        self.assertEqual(sorted(n for n in names if n.startswith("us/de/")),
                         ["us/de/kent", "us/de/new_castle", "us/de/sussex"])


class MapPageFiles(unittest.TestCase):
    """The house-number folder is drawn over the street map, not taken for one of its map files."""

    def test_maps_json_and_map_files(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        content = tmp / "info_partition"
        map_sample.write_sample_maps(content / "02-maps" / "streets")
        map_sample.write_sample_addresses(content / map_search.ADDRESS_DIR)
        self.assertTrue(all("house-numbers" not in str(p) for p in map_search.map_files(content)))
        self.assertEqual(len(map_search.map_files(content)), 2)
        viewer = content / stage.MAP_VIEWER_DEST
        for need in stage.MAP_VIEWER_NEEDS:
            (viewer / need).parent.mkdir(parents=True, exist_ok=True)
            (viewer / need).write_text("// stub\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stage.write_map_viewer(content, {}), [])
        cfg = json.loads((viewer / "maps.json").read_text())
        self.assertEqual(cfg["addresses"], "../house-numbers/index.json")
        self.assertEqual(len(cfg["maps"]), 2)

    def test_page_draws_numbers_from_zoom_17_under_the_labels(self):
        js = (VIEWER / "map.js").read_text()
        self.assertIn('minzoom: 17', js)
        self.assertIn('"source-layer": "addresses"', js)
        self.assertIn("layers: [...shapes, ...numbers, ...labels]", js)
        self.assertIn("buildStyle(base, details, terrains, modeById(id), houses)", js, "kept when the background changes")
        # loadRows(file, dir, parse) has more arguments since the house files: Array.map would pass the index
        # as the folder ("search file missing: s-ma.tsv.gz", seen in the first screenshot run).
        self.assertNotIn(".map(loadRows)", js)


class OpenAddressesFetch(unittest.TestCase):
    """The `openaddresses` fetch kind through `stage.py download`, against the local test web server. Borrows
    test_fetch.FetchTest's helpers (not the class, so its own tests do not run twice)."""
    setUp = test_fetch.FetchTest.setUp
    tearDown = test_fetch.FetchTest.tearDown
    put = test_fetch.FetchTest.put
    item = test_fetch.FetchTest.item
    write_manifest = test_fetch.FetchTest.write_manifest
    run_stage = test_fetch.FetchTest.run_stage
    store = test_fetch.FetchTest.store
    content = test_fetch.FetchTest.content

    def oa_item(self, names):
        listing = [{"source": "us/nj/statewide", "layer": "addresses", "job": 41, "size": 100},
                   {"source": "us/pa/adams", "layer": "addresses", "job": 42, "size": 100},
                   {"source": "us/pa/berks", "layer": "addresses", "job": None, "size": None},   # never finished
                   {"source": "us/pa/adams", "layer": "buildings", "job": 99, "size": 100},
                   {"source": "us/ny/statewide", "layer": "addresses", "job": 43, "size": 100}]
        self.put("api/data", json.dumps(listing))
        for job, feats in ((41, [feature("12", "MAIN ST", "Sampleton", -75.12, 39.926)]),
                           (42, [feature("5", "Mill Rd", "Gettysburg", -77.23, 39.83)]),
                           (43, [feature("1", "Broadway", "New York", -74.01, 40.70)])):
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb") as g:
                g.write("".join(json.dumps(f) + "\n" for f in feats).encode())
            self.put(f"job/{job}/source.geojson.gz", buf.getvalue())
        self.items = []
        self.item("map-house-numbers", [{"openaddresses": names, "api": f"{self.base}/api/data",
                                         "files": f"{self.base}/job/{{job}}/source.geojson.gz",
                                         "save_as": "house-numbers"}],
                  dest="02-maps/", format="PMTiles", category="maps")

    def test_download_builds_the_folder(self):
        self.oa_item(["us/nj/statewide", "us/pa/"])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        folder = self.store("map-house-numbers", "house-numbers")
        idx = json.loads((folder / "index.json").read_text())
        self.assertEqual(idx["states"], ["NJ", "PA"], "NY is not asked for")
        self.assertEqual([s["source"] for s in idx["sources"]], ["us/nj/statewide", "us/pa/adams"])
        self.assertIn("us/pa/berks has no finished run", out)
        self.assertTrue((self.content("02-maps/house-numbers") / "addresses.pmtiles").is_symlink())
        self.assertTrue((self.root / "work" / "openaddresses" / "us-pa-adams-42.geojson.gz").is_file())
        self.assertNotIn("geojson", (self.content() / stage.CHECKSUMS).read_text(), "sources stay off the drive")
        self.assertIn("house-numbers/index.json", (self.content() / stage.CHECKSUMS).read_text())

    def test_added_state_builds_the_folder_again(self):
        # 2026-12-15: CT, DE, MD, MA, NH and VT joined the item. Before, a house-numbers folder already in
        # the store was kept ("already in the store"), so the new states never reached DEV's drive.
        self.oa_item(["us/nj/statewide"])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        folder = self.store("map-house-numbers", "house-numbers")
        self.assertEqual(json.loads((folder / "index.json").read_text())["states"], ["NJ"])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertIn("already in the store", out, "same sources: not built again")
        self.oa_item(["us/nj/statewide", "us/ny/statewide"])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertIn("build again (new sources: us/ny/statewide)", out)
        idx = json.loads((folder / "index.json").read_text())
        self.assertEqual(idx["states"], ["NJ", "NY"])
        self.assertFalse(folder.with_name("house-numbers.part").exists())

    def test_unknown_source_is_a_guide_step(self):
        self.oa_item(["us/nj/statewide", "us/zz/statewide"])
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1, out)
        self.assertIn("lists no source 'us/zz/statewide'", out)


NODE_TEST = r"""
import * as S from %(search)s;
import fs from "fs";
import zlib from "zlib";
const dir = %(dir)s;
const index = JSON.parse(fs.readFileSync(dir + "/index.json", "utf8"));
const read = (files) => files.flatMap((f) => S.parseHouseRows(zlib.gunzipSync(fs.readFileSync(dir + "/" + f)).toString()));
const center = { lat: 39.926, lon: -75.12 };
const sampleton = [{ name: "Sampleton", kind: "town", lat: 39.926, lon: -75.12, state: "NJ" }];
const out = {};
for (const q of ["12 Main St, Sampleton, NJ", "12 Mill Road, Sampleton, PA", "14 Oak Ave, Sampleton, NJ",
                 "110 First St, Sampleton, NJ", "12 Main St, Nowhere, NJ", "999 Kings Hwy, Sampleton, NJ",
                 "12 main street, sampleton, nj", "12 N Main St, Sampleton, NJ"]) {
  const a = S.parseAddress(q);
  const files = S.houseShardFiles(a, index);
  const h = S.houseSearch(read(files), a, /sampleton, nj/i.test(q) ? sampleton : [], center);
  out[q] = { files, found: h ? h.found : null, name: h ? h.hit.name : null, where: h ? S.whereText(h.hit) : null,
             lat: h ? h.hit.lat : null };
}
// The final notes: the street-only note stays only where the drive has no house numbers.
const street = { title: "t", note: "House numbers are not in the offline map, so the pin is on Kings Highway near Sampleton. Look along that street for number 999.",
                 hits: [{ name: "Kings Highway", kind: "street", near: "Sampleton", state: "NJ", lat: 39.926, lon: -75.12 }] };
const kings = S.parseAddress("999 Kings Hwy, Sampleton, NJ");
out.notes = {
  missing: S.withHouses(street, null, kings, index).note,
  noData: S.withHouses(street, null, kings, null).note,
  otherState: S.withHouses(street, null, S.parseAddress("999 Kings Hwy, Hartford, CT"), index).note,
  nearest: S.withHouses(street, S.houseSearch(read(S.houseShardFiles(S.parseAddress("14 Oak Ave, Sampleton, NJ"), index)),
    S.parseAddress("14 Oak Ave, Sampleton, NJ"), sampleton, center), S.parseAddress("14 Oak Ave, Sampleton, NJ"), index),
  found: S.withHouses(street, S.houseSearch(read(S.houseShardFiles(S.parseAddress("12 Main St, Sampleton, NJ"), index)),
    S.parseAddress("12 Main St, Sampleton, NJ"), sampleton, center), S.parseAddress("12 Main St, Sampleton, NJ"), index),
};
out.label = [S.kindLabel("address"), S.zoomFor("address"), S.houseNumber("12 b")];
console.log(JSON.stringify(out));
"""


PT_NODE_TEST = r"""
import * as S from %(search)s;
import fs from "fs";
import zlib from "zlib";
const dir = %(dir)s;
const index = JSON.parse(fs.readFileSync(dir + "/index.json", "utf8"));
const read = (files) => files.flatMap((f) => S.parseHouseRows(zlib.gunzipSync(fs.readFileSync(dir + "/" + f)).toString()));
const lisboa = [{ name: "Lisboa", kind: "city", lat: 38.7105, lon: -9.1393, state: "PT" }];
const out = {};
for (const q of ["Rua das Flores 12, Lisboa", "R. Flores, 12, Lisboa", "Rua das Flores 12, Lisboa, Portugal",
                 "Rua Doutor Manuel Louzada 7, Mealhada", "R Dr Manuel Louzada 7, Mealhada", "Rua das Flores 14, Lisboa"]) {
  const a = S.parseAddress(q);
  const h = S.houseSearch(read(S.houseShardFiles(a, index)), a, /lisboa/i.test(q) ? lisboa : [], null);
  out[q] = { found: h ? h.found : null, name: h ? h.hit.name : null, where: h ? S.whereText(h.hit) : null };
}
out.states = index.states;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class PortugalHouseSearchInNode(unittest.TestCase):
    """Portuguese addresses on the page (DEV A1 2026-12-16): "Rua das Flores 12, Lisboa" finds INE's "R FLORES" 12."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        pt = oa_file(cls.tmp / "pt.geojson.gz", [
            feature("12", "R FLORES", "LISBOA", -9.1393, 38.7105),
            feature("16", "R FLORES", "LISBOA", -9.1391, 38.7106),
            feature("7", "R DR MANUEL LOUZADA", "MEALHADA", -8.4500, 40.3800),
        ])
        nj = oa_file(cls.tmp / "nj.geojson.gz", [feature("12", "FLORES AVE", "SAMPLETON", -75.12, 39.926)])
        folder = cls.tmp / "hn"
        A.build([(nj, "NJ", "us/nj/statewide"), (pt, "PT", "pt/countrywide")], folder, cls.tmp / "work",
                log=lambda *_: None)
        script = cls.tmp / "t.mjs"
        script.write_text(PT_NODE_TEST % {"search": json.dumps((VIEWER / "search.js").as_uri()),
                                          "dir": json.dumps(str(folder))})
        r = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=False)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_portuguese_addresses(self):
        o = self.out
        self.assertEqual(o["states"], ["NJ", "PT"])
        for q in ("Rua das Flores 12, Lisboa", "R. Flores, 12, Lisboa", "Rua das Flores 12, Lisboa, Portugal"):
            self.assertEqual((o[q]["found"], o[q]["name"], o[q]["where"]), (True, "12 Rua Flores", "Lisboa, PT"), q)
        for q in ("Rua Doutor Manuel Louzada 7, Mealhada", "R Dr Manuel Louzada 7, Mealhada"):
            self.assertEqual(o[q]["name"], "7 Rua Doutor Manuel Louzada", q)
        self.assertFalse(o["Rua das Flores 14, Lisboa"]["found"])
        self.assertIn(o["Rua das Flores 14, Lisboa"]["name"], ("12 Rua Flores", "16 Rua Flores"), "the nearest number")


@unittest.skipUnless(NODE, "node is not installed")
class HouseSearchInNode(unittest.TestCase):
    """The page's house search (search.js) run by Node against the sample house-number folder."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        folder = cls.tmp / "house-numbers"
        map_sample.write_sample_addresses(folder)
        cls.folder = folder
        script = cls.tmp / "t.mjs"
        script.write_text(NODE_TEST % {"search": json.dumps((VIEWER / "search.js").as_uri()),
                                       "dir": json.dumps(str(folder))})
        r = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=False)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_exact_house(self):
        o = self.out["12 Main St, Sampleton, NJ"]
        self.assertTrue(o["found"])
        self.assertEqual(o["name"], "12 Main Street")
        self.assertEqual(o["where"], "Sampleton, NJ")
        self.assertEqual(o["files"], ["a-nj-ma.tsv.gz"])
        py = A.lookup(self.folder, "12", "Main St", "Sampleton", "NJ")[0]
        self.assertAlmostEqual(o["lat"], py[4], places=5, msg="same point as the Python lookup")
        self.assertEqual(self.out["12 main street, sampleton, nj"]["name"], "12 Main Street", "small letters")
        north = self.out["12 N Main St, Sampleton, NJ"]
        self.assertEqual((north["found"], north["name"]), (False, "102 North Main Street"),
                         "North Main Street has no 12: its nearest number, not plain Main Street's 12")

    def test_same_street_in_another_state(self):
        o = self.out["12 Mill Road, Sampleton, PA"]
        self.assertEqual((o["found"], o["name"], o["where"]), (True, "12 Mill Road", "Sampleton, PA"))

    def test_missing_number_gives_the_nearest_on_the_same_side(self):
        o = self.out["14 Oak Ave, Sampleton, NJ"]
        self.assertFalse(o["found"])
        self.assertIn(o["name"], ("12 Oak Avenue", "16 Oak Avenue"), "an even number, the same side")

    def test_no_such_street_or_town(self):
        self.assertIsNone(self.out["999 Kings Hwy, Sampleton, NJ"]["found"], "Kings Highway has no house list")
        self.assertIsNone(self.out["12 Main St, Nowhere, NJ"]["found"])

    def test_notes(self):
        n = self.out["notes"]
        self.assertIn("is not in the address list on this drive", n["missing"])
        self.assertNotIn("House numbers are not in the offline map", n["missing"])
        self.assertIn("House numbers are not in the offline map", n["noData"], "usb64: no house numbers at all")
        self.assertIn("House numbers for Connecticut are not on this drive (only NJ, PA)", n["otherState"])
        self.assertIn("Number 14 is not in the address list for Oak Avenue in Sampleton", n["nearest"]["note"])
        self.assertEqual(n["found"]["note"], "")
        self.assertEqual(n["found"]["hits"][0]["name"], "12 Main Street")
        self.assertEqual(n["found"]["title"], "“12 Main St” in Sampleton, NJ")

    def test_labels(self):
        self.assertEqual(self.out["label"], ["Address", 18, "12B"])


if __name__ == "__main__":
    unittest.main()
