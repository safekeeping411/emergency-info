"""Offline tests of the street map place-name search (content/map_search.py), the sample map files
(content/map_sample.py) and the map page files `stage.py link` writes (write_map_viewer)."""
import contextlib
import gzip
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
import fetch  # noqa: E402  pylint: disable=wrong-import-position
import map_sample  # noqa: E402  pylint: disable=wrong-import-position
import map_search  # noqa: E402  pylint: disable=wrong-import-position
import stage  # noqa: E402  pylint: disable=wrong-import-position


def quiet(*_a, **_k):
    pass


class TileIds(unittest.TestCase):
    def test_round_trip(self):
        for tid in list(range(0, 5000)) + [map_search.zxy_to_tileid(15, 9500, 12400)]:
            self.assertEqual(map_search.zxy_to_tileid(*map_search.tileid_to_zxy(tid)), tid)

    def test_known_values(self):
        # From the PMTiles spec's examples: z0 is 0; zoom 1 starts at 1; zoom 2 at 5.
        self.assertEqual(map_search.zxy_to_tileid(0, 0, 0), 0)
        self.assertEqual(map_search.zxy_to_tileid(1, 0, 0), 1)
        self.assertEqual(map_search.zxy_to_tileid(2, 0, 0), 5)
        self.assertEqual(map_search.tileid_to_zxy(19078479), (12, 3423, 1763))


class VectorTiles(unittest.TestCase):
    def test_encode_decode(self):
        tile = map_search.encode_mvt({
            "places": [({"name": "Sampleton", "kind": "locality", "kind_detail": "town", "population": 1200}, 1, [(10, 20)])],
            "roads": [({"name": "Main Street", "kind": "minor_road"}, 2, [(0, 0), (100, 0), (200, 0)]),
                      ({"kind": "minor_road"}, 2, [(0, 5), (9, 5)])],
            "buildings": [({"name": "Not wanted"}, 3, [(0, 0), (5, 0), (5, 5)])],
        })
        got = map_search.decode_layers(tile, map_search.WANTED_LAYERS)
        self.assertEqual(set(got), {"places", "roads"}, "buildings are skipped, unnamed roads dropped")
        props, pt, extent = got["places"][0]
        self.assertEqual((props["name"], props["population"], pt, extent), ("Sampleton", 1200, (10, 20), 4096))
        self.assertEqual(len(got["roads"]), 1)
        self.assertEqual(got["roads"][0][1], (100, 0), "a line's point is its middle vertex")

    def test_classify(self):
        self.assertEqual(map_search.classify("places", {"kind": "locality", "kind_detail": "city"})[0], "city")
        self.assertEqual(map_search.classify("roads", {"kind": "minor_road"})[0], "street")
        self.assertIsNone(map_search.classify("roads", {"kind": "rail"}))
        self.assertEqual(map_search.classify("pois", {"kind": "hospital"})[0], "hospital")


class SampleIndex(unittest.TestCase):
    """The two sample map files (base zoom 0-12, Sampleton detail zoom 0-15) indexed like a drive."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.content = cls.tmp / "info_partition"
        map_sample.write_sample_maps(cls.content / "02-maps" / "streets")
        cls.info = map_search.index_profile(cls.content, log=quiet)
        cls.out = cls.content / map_search.SEARCH_DIR

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_roles(self):
        roles = {Path(p).name: (z, r) for p, z, r in map_search.plan_sources(map_search.map_files(self.content))}
        self.assertEqual(roles, {"sample-us-z12.pmtiles": (12, "base"), "sample-town-z15.pmtiles": (15, "detail")})

    def test_files(self):
        index = json.loads((self.out / "index.json").read_text())
        self.assertEqual(index["version"], map_search.FORMAT_VERSION)
        self.assertEqual(index["count"], self.info["count"])
        for name in list(index["shards"].values()) + list(index["kinds"].values()):
            self.assertTrue((self.out / name).is_file(), name)
        self.assertIn("hospital", index["kinds"])
        self.assertEqual(map_search.shard_keys("Main Street"), ["main"], "'street' is not a shard key")
        self.assertEqual(map_search.shard_keys("The Street"), ["street", "the"], "unless it is all there is")

    def test_finds_town_street_and_places(self):
        def first(q):
            hits = map_search.search(self.out, q)
            return (hits[0][0], hits[0][1]) if hits else None
        self.assertEqual(first("sampleton"), ("Sampleton", "town"))
        self.assertEqual(first("main st"), ("Main Street", "street"))
        self.assertEqual(first("kings hwy"), ("Kings Highway", "street"), "hwy is read as highway")
        self.assertEqual(first("oak ave sampleton"), ("Oak Avenue", "street"), "the nearest town matches too")
        self.assertEqual(first("general hosp"), ("Sample General Hospital", "hospital"))
        self.assertEqual(first("Sample Creek")[1], "river")
        self.assertIsNone(first("nowhereville"))

    def test_one_row_per_street_and_hospital(self):
        hits = map_search.search(self.out, "main street", limit=50)
        self.assertEqual(len([h for h in hits if h[0] == "Main Street"]), 1)
        rows = gzip.decompress((self.out / "k-hospital.tsv.gz").read_bytes()).decode().splitlines()
        self.assertEqual(len(rows), 1, "the hospital's grounds (landuse) do not repeat the hospital (poi)")
        name, kind, lat, lon, near, rank, state = rows[0].split("\t")
        self.assertEqual((name, kind, near, state), ("Sample General Hospital", "hospital", "Sampleton", "NJ"))
        self.assertAlmostEqual(float(lat), map_sample.CENTER[0] - 0.0075, places=3)

    def test_states(self):
        """Every row has a state: towns from the Census outlines, the rest from their nearest town. Two
        roads of the same name near two towns of the same name stay apart when the states differ."""
        rows = [ln.split("\t") for f in (self.out).glob("s-*.tsv.gz")
                for ln in gzip.decompress(f.read_bytes()).decode().splitlines()]
        towns = {(r[0], r[6]) for r in rows if r[1] in ("town", "village")}
        self.assertEqual(towns, {("Sampleton", "NJ"), ("Sampleton", "PA"), ("Sample Mills", "PA")},
                         "Sample Mills sits on the Pennsylvania side of the Delaware")
        mills = {(r[4], r[6]) for r in rows if r[0] == "Mill Road"}
        self.assertEqual(mills, {("Sampleton", "NJ"), ("Sampleton", "PA")})

    def test_state_finder(self):
        sf = map_search.StateFinder()
        for (lat, lon), want in {(39.926, -75.12): "NJ", (39.952, -75.165): "PA", (44.66, -70.15): "ME",
                                 (40.71, -74.01): "NY", (39.0, -73.0): "", (38.9, -77.03): "DC"}.items():
            self.assertEqual(sf.state(lat, lon), want, (lat, lon))
        self.assertEqual(map_search.StateFinder(self.tmp / "missing.geojson").state(40, -75), "",
                         "no outlines file: no states, no crash")

    def test_base_only_streets_not_in_detail(self):
        # Minor streets exist only in the detail file; the base gives the town and main roads.
        base_only = map_search.finish(map_search.collect(
            [s for s in map_search.plan_sources(map_search.map_files(self.content)) if s[2] == "base"], log=quiet))
        names = {r[0] for r in base_only}
        self.assertIn("Kings Highway", names)
        self.assertNotIn("Main Street", names)

    def test_unchanged_is_not_rebuilt(self):
        again = map_search.index_profile(self.content, log=quiet)
        self.assertFalse(again["built"])
        self.assertEqual(again["count"], self.info["count"])


class SkipAndResume(unittest.TestCase):
    """DEV asked 2026-12-08: a second `index` with nothing changed must not read the maps again; a changed
    map file, region or code must; a stopped run goes on where it was."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.content = self.tmp / "info_partition"
        self.cache = self.tmp / "work" / "map-search" / "usb64"
        self.maps = map_sample.write_sample_maps(self.content / "02-maps" / "streets")
        self.read = []
        real = map_search.read_tiles
        self.addCleanup(setattr, map_search, "read_tiles", real)

        def counting(path, chunk):
            self.read.append(Path(path).name)
            return real(path, chunk)
        map_search.read_tiles = counting

    def run_index(self, **kw):
        self.read.clear()
        return map_search.index_profile(self.content, log=quiet, cache=self.cache, **kw)

    def test_unchanged_reads_nothing(self):
        first = self.run_index()
        self.assertTrue(first["built"])
        self.assertTrue(self.read)
        again = self.run_index()
        self.assertFalse(again["built"])
        self.assertEqual(self.read, [], "no map tile read when nothing changed")
        self.assertEqual(again["count"], first["count"])

    def test_force_reads_everything(self):
        self.run_index()
        self.assertTrue(self.run_index(force=True)["built"])
        self.assertEqual(set(self.read), {"sample-us-z12.pmtiles", "sample-town-z15.pmtiles"})

    def test_one_changed_file_reads_only_that_file(self):
        first = self.run_index()
        town = self.maps[1]
        os.utime(town, (town.stat().st_atime, town.stat().st_mtime + 10))     # as a new download would
        again = self.run_index()
        self.assertTrue(again["built"])
        self.assertEqual(set(self.read), {"sample-town-z15.pmtiles"}, "the base file's names come from the cache")
        self.assertEqual(again["count"], first["count"])

    def test_stopped_run_goes_on(self):
        real = map_search.read_tiles

        def stop_on_town(path, chunk):
            if Path(path).name == "sample-town-z15.pmtiles":
                raise KeyboardInterrupt
            return real(path, chunk)
        map_search.read_tiles = stop_on_town
        with self.assertRaises(KeyboardInterrupt):
            map_search.index_profile(self.content, log=quiet, cache=self.cache)
        self.assertFalse((self.content / map_search.SEARCH_DIR / "index.json").exists())
        map_search.read_tiles = real
        self.read.clear()
        counting = []
        map_search.read_tiles = lambda path, chunk: (counting.append(Path(path).name), real(path, chunk))[1]
        self.assertTrue(map_search.index_profile(self.content, log=quiet, cache=self.cache)["built"])
        self.assertEqual(set(counting), {"sample-town-z15.pmtiles"}, "the finished base file is not read again")

    def test_changed_region_or_code_rebuilds(self):
        region = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [
            [[-75.27, 39.776], [-74.97, 39.776], [-74.97, 40.076], [-75.27, 40.076], [-75.27, 39.776]]]}}
        # Regions only matter with a base file that has more zoom levels than it is read at.
        streets = self.content / "02-maps" / "streets"
        for m in self.maps:
            m.unlink()
        map_search.write_pmtiles(streets / "us-z15.pmtiles",
                                 map_sample._tiles(map_sample._features(True), map_sample.TOWN, 15),  # pylint: disable=protected-access
                                 bounds=map_sample.WIDE)
        self.run_index(regions={"r.geojson": region})
        self.assertFalse(self.run_index(regions={"r.geojson": region})["built"])
        moved = json.loads(json.dumps(region))
        moved["geometry"]["coordinates"][0][0] = [-75.37, 39.776]
        moved["geometry"]["coordinates"][0][-1] = [-75.37, 39.776]
        self.assertTrue(self.run_index(regions={"r.geojson": moved})["built"], "same name, new shape")
        old = map_search.CODE_HASH
        self.addCleanup(setattr, map_search, "CODE_HASH", old)
        map_search.CODE_HASH = "changed"
        self.assertTrue(self.run_index(regions={"r.geojson": moved})["built"], "new code")

    def test_cache_keeps_only_current_files(self):
        self.run_index()
        self.assertEqual(len(list(self.cache.iterdir())), 2)
        self.maps[1].unlink()
        self.run_index()
        self.assertEqual(len(list(self.cache.iterdir())), 1, "the removed map file's names are dropped")


class StreetRegions(unittest.TestCase):
    """A whole-area zoom 15 file (as on usb256 and up): read at zoom 13 everywhere and at 15 only inside
    the profile's street-search regions."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.content = self.tmp / "c"
        streets = self.content / "02-maps" / "streets"
        streets.mkdir(parents=True)
        feats = map_sample._features(True)      # pylint: disable=protected-access
        # As in the real tiles, minor streets only from zoom 14.
        feats = [(layer, {**props, "min_zoom": 14} if props.get("kind") == "minor_road" else props, g, pts)
                 for layer, props, g, pts in feats]
        map_search.write_pmtiles(streets / "us-z15.pmtiles", map_sample._tiles(feats, map_sample.TOWN, 15),  # pylint: disable=protected-access
                                 bounds=map_sample.WIDE)

    def region(self, lon0, lat0, lon1, lat1):
        return {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [
            [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]]}}

    def names(self, regions):
        shutil.rmtree(self.content / map_search.SEARCH_DIR, ignore_errors=True)
        map_search.index_profile(self.content, log=quiet, regions=regions)
        out = self.content / map_search.SEARCH_DIR
        return {h[0] for q in ("main", "oak", "kings") for h in map_search.search(out, q, limit=100)}

    def test_streets_only_inside_regions(self):
        none = self.names(None)
        far = self.names({"far.geojson": self.region(-100, 30, -99, 31)})
        near = self.names({"town.geojson": self.region(-75.27, 39.776, -74.97, 40.076)})
        self.assertEqual(none, {"Kings Highway"}, "zoom 13 only: the main road, not the minor streets")
        self.assertEqual(far, none, "a region far away adds nothing")
        self.assertEqual(near, {"Kings Highway", "Main Street", "Oak Avenue"})

    def test_region_tiles(self):
        tiles = map_search.region_tiles([self.region(-75.27, 39.776, -74.97, 40.076)])
        _, x, y = map_search.lonlat_tile(map_search.REGION_ZOOM, 39.926, -75.12)
        self.assertIn((x, y), tiles)
        _, x, y = map_search.lonlat_tile(map_search.REGION_ZOOM, 30.5, -99.5)
        self.assertNotIn((x, y), tiles)

    def test_real_region_files_parse(self):
        for name in ("northeast.geojson", "southeast.geojson", "midwest.geojson", "us.geojson"):
            g = json.loads((REPO / "content" / "regions" / name).read_text())
            self.assertTrue(map_search._rings(g), name)  # pylint: disable=protected-access
        ne = map_search.region_tiles([json.loads((REPO / "content" / "regions" / "northeast.geojson").read_text())])
        _, x, y = map_search.lonlat_tile(map_search.REGION_ZOOM, 39.926, -75.12)     # Camden, NJ
        self.assertIn((x, y), ne)
        _, x, y = map_search.lonlat_tile(map_search.REGION_ZOOM, 33.75, -84.39)     # Atlanta: Southeast
        self.assertNotIn((x, y), ne)
        se = map_search.region_tiles([json.loads((REPO / "content" / "regions" / "southeast.geojson").read_text())])
        self.assertIn((x, y), se)


class ManifestRegions(unittest.TestCase):
    """DEV 2026-12-08: street detail nested Northeast, then Southeast, then west, as drives get bigger."""

    def test_street_search_nested(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        order = ["usb64", "usb128", "usb256", "usb512", "usb1tb"]
        regions = [data["profiles"][p]["street_search"] for p in order]
        self.assertEqual(regions[0], ["northeast.geojson"])
        self.assertEqual(regions[1][:2], ["northeast.geojson", "southeast.geojson"])
        for small, big in zip(regions, regions[1:]):
            self.assertTrue(set(small) <= set(big) or big == ["us.geojson"], (small, big))
        for rs in regions:
            for name in rs:
                self.assertTrue((REPO / "content" / "regions" / name).is_file(), name)

    def test_every_profile_has_street_maps_and_viewer(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        for p in data["profiles"]:
            items = stage.select_items(data, p, None)
            ids = {it["id"] for it in items}
            self.assertIn("map-viewer-files", ids, p)
            streets = [it for it in items if it.get("viewer") == "map-page" and it.get("format") == "PMTiles"
                       and "streets" in it["id"]]
            self.assertTrue(any("-us-" in it["id"] for it in streets), f"{p} has a whole-US street map")


class PortugalRegion(unittest.TestCase):
    """DEV A1 2026-12-16: Portugal (mainland, Madeira and the Azores) next to the US on every profile."""

    def test_every_profile_has_portugal_streets_and_terrain(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        for p in data["profiles"]:
            ids = {it["id"] for it in stage.select_items(data, p, None)}
            self.assertIn("map-streets-portugal-z15", ids, p)
            self.assertIn("map-terrain-portugal", ids, p)
            self.assertIn("rep-portugal-safety", ids, p)

    def test_region_covers_the_islands(self):
        _path, polys = fetch.load_region("portugal.geojson")
        x0, y0, x1, y1 = fetch.bbox_of(polys)
        self.assertLess(x0, -31.0, "the Azores (Flores, about 31.2 W)")
        self.assertLess(y0, 32.7, "Madeira (Funchal, 32.65 N)")
        self.assertGreater(x1, -6.3, "the mainland's east border")
        for lat, lon, where in ((38.7223, -9.1393, "Lisbon"), (32.6669, -16.9241, "Funchal"),
                                (37.7412, -25.6756, "Ponta Delgada")):
            self.assertTrue(any(fetch.point_in_ring(lon, lat, poly[0]) for poly in polys), where)

    def test_towns_get_pt_as_their_state(self):
        finder = map_search.StateFinder()
        self.assertEqual(finder.state(38.7223, -9.1393), "PT")
        self.assertEqual(finder.state(37.7412, -25.6756), "PT", "Azores")
        self.assertEqual(finder.state(39.926, -75.12), "NJ")
        self.assertEqual(finder.state(40.4168, -3.7038), "", "Madrid is not in Portugal")

    def test_english_place_names(self):
        self.assertEqual(map_search.english_name("places", {"name": "Lisboa", "name:en": "Lisbon"}), "Lisbon")
        self.assertEqual(map_search.english_name("places", {"name": "Évora", "name:en": "Evora"}), "", "accents only")
        self.assertEqual(map_search.english_name("places", {"name": "Porto", "name:en": "Porto"}), "")
        self.assertEqual(map_search.english_name("roads", {"name": "Rua Augusta", "name:en": "Augusta St"}), "",
                         "streets keep their Portuguese names, as on the signs")

    def test_jump_buttons_in_maps_json(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        labels = [j["label"] for j in data["map_page"]["jump"]]
        self.assertEqual(labels, ["US", "Portugal"])
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        content = tmp / "info_partition"
        map_sample.write_sample_maps(content / "02-maps" / "streets")
        viewer = content / stage.MAP_VIEWER_DEST
        for need in stage.MAP_VIEWER_NEEDS:
            (viewer / need).parent.mkdir(parents=True, exist_ok=True)
            (viewer / need).write_text("// stub\n")
        self.assertEqual(stage.write_map_viewer(content, data["map_page"]), [])
        cfg = json.loads((viewer / "maps.json").read_text())
        self.assertEqual([j["label"] for j in cfg["jump"]], ["US", "Portugal"])
        self.assertEqual(cfg["jump"][1], {"label": "Portugal", "lat": 39.6, "lon": -8.0, "zoom": 6.3})

    def test_page_takes_detail_files_at_the_base_zoom(self):
        # On usb256 and up the US base is zoom 15 too: Portugal (zoom 15, outside the US) must still be drawn.
        js = (stage.MAP_VIEWER_SRC / "map.js").read_text()
        self.assertIn("filter((a) => a.header.maxZoom >= base.header.maxZoom)", js)
        self.assertIn("const terrains = archives.filter((a) => a.header.tileType !== 1);", js)
        self.assertIn("addJumpButtons(map, config.jump);", js)


class MapViewerFiles(unittest.TestCase):
    """stage.write_map_viewer: page files copied as real files, maps.json, removal with no maps."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.content = self.tmp / "info_partition"
        self.viewer = self.content / stage.MAP_VIEWER_DEST

    def test_written_with_maps(self):
        map_sample.write_sample_maps(self.content / "02-maps" / "streets")
        for need in stage.MAP_VIEWER_NEEDS:
            (self.viewer / need).parent.mkdir(parents=True, exist_ok=True)
            (self.viewer / need).write_text("// stub\n")
        problems = stage.write_map_viewer(self.content, {"start": {"lat": 40, "lon": -75, "zoom": 8}})
        self.assertEqual(problems, [])
        for name in stage.MAP_VIEWER_FILES:
            path = self.viewer / name
            self.assertTrue(path.is_file() and not path.is_symlink(), name)
            self.assertEqual(path.read_bytes(), (stage.MAP_VIEWER_SRC / name).read_bytes())
        cfg = json.loads((self.viewer / "maps.json").read_text())
        self.assertEqual(sorted(cfg["maps"]), ["../streets/sample-town-z15.pmtiles", "../streets/sample-us-z12.pmtiles"])
        self.assertEqual(cfg["start"], {"lat": 40.0, "lon": -75.0, "zoom": 8.0})

    def test_no_page_without_viewer_libraries(self):
        map_sample.write_sample_maps(self.content / "02-maps" / "streets")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(stage.write_map_viewer(self.content, {}), [])
        self.assertFalse((self.viewer / "index.html").exists(), "no page the home page would link")
        self.assertIn("map-viewer-files", out.getvalue())

    def test_removed_without_maps(self):
        self.viewer.mkdir(parents=True)
        (self.viewer / "index.html").write_text("old")
        (self.viewer / "maps.json").write_text("{}")
        self.assertEqual(stage.write_map_viewer(self.content, {}), [])
        self.assertFalse((self.viewer / "index.html").exists())
        self.assertFalse((self.viewer / "maps.json").exists())


if __name__ == "__main__":
    unittest.main()
