#!/usr/bin/env python3
"""Made-up street map files for tests and the test container (no download, nothing real).

    map_sample.py DIR       writes DIR/sample-us-z12.pmtiles, DIR/sample-town-z15.pmtiles and
                            DIR/sample-terrain-z10.pmtiles

"Sampleton" is an invented town of a dozen streets, a hospital, a fire station, a pharmacy, a park and a
lake, drawn in the same vector tile layers as the Protomaps / OpenStreetMap street maps (places, pois,
roads, landuse, water, earth), so the map page and the place-name search (content/map_search.py) can be
tried end to end. Two files, like a real drive:
  sample-us-z12.pmtiles    the "base": a wide area, zoom 0-12, only the town and the main roads
  sample-town-z15.pmtiles  a "detail" region: the town only, zoom 0-15, every street and place
House numbers (write_sample_addresses): made-up OpenAddresses files for the Sampleton streets (NJ, written
the way the county files write them, "N MAIN ST") and the Pennsylvania Sampleton's Mill Road, built into a
house-number folder by content/address_index.py, as the `openaddresses` fetch kind does. Oak Avenue has no
number 14, so the page's "nearest number" note can be tried.
A third, optional file, sample-terrain-z10.pmtiles, is made-up elevation (Terrarium PNG tiles, like the
Mapterhorn terrain file): "Sample Hill" west of the town, for the map page's Terrain background.
Every name starts with "Sample" or is a plain street name, so nobody mistakes it for a real map.
Standard library only.
"""
import argparse
import gzip
import json
import math
import shutil
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import address_index  # noqa: E402  pylint: disable=wrong-import-position
import map_search  # noqa: E402  pylint: disable=wrong-import-position

CENTER = (39.926, -75.12)      # lat, lon: where the map page opens (manifest map_page.start)
TOWN = (-75.145, 39.911, -75.095, 39.941)          # lon0, lat0, lon1, lat1 of the detail region
WIDE = (-75.57, 39.626, -74.67, 40.226)              # the base area
PA_SAMPLETON = (-75.52, 40.036)                     # lon, lat: a village of the same name in Pennsylvania

STREETS_EW = ["Main Street", "Oak Avenue", "Maple Avenue", "Elm Street", "Cedar Lane"]
STREETS_NS = ["First Street", "Second Street", "Third Street", "Park Avenue", "Mill Road", "Church Road"]


def _features(detail):
    """[(layer, props, geometry type, [(lon, lat), ...])] for the sample area."""
    lat0, lon0 = CENTER
    out = []
    w, s, e, n = WIDE
    out.append(("earth", {"kind": "earth"}, 3, [(w - 1, s - 1), (e + 1, s - 1), (e + 1, n + 1), (w - 1, n + 1)]))
    out.append(("water", {"kind": "water", "kind_detail": "lake", "name": "Sample Lake"}, 3,
                [(lon0 + 0.012, lat0 + 0.004), (lon0 + 0.022, lat0 + 0.004), (lon0 + 0.022, lat0 + 0.010),
                 (lon0 + 0.012, lat0 + 0.010)]))
    out.append(("water", {"kind": "water", "kind_detail": "river", "name": "Sample Creek"}, 2,
                [(w, lat0 - 0.03), (lon0, lat0 - 0.012), (e, lat0 + 0.02)]))
    out.append(("roads", {"kind": "highway", "kind_detail": "motorway", "name": "Sample Turnpike", "ref": "S 1"}, 2,
                [(w, lat0 + 0.05), (lon0, lat0 + 0.02), (e, lat0 - 0.04)]))
    out.append(("roads", {"kind": "major_road", "kind_detail": "primary", "name": "Kings Highway"}, 2,
                [(lon0 - 0.3, lat0 - 0.2), (lon0, lat0), (lon0 + 0.3, lat0 + 0.2)]))
    out.append(("places", {"kind": "locality", "kind_detail": "town", "name": "Sampleton", "population": 12000,
                           "min_zoom": 8}, 1, [(lon0, lat0)]))
    out.append(("places", {"kind": "locality", "kind_detail": "village", "name": "Sample Mills", "population": 900,
                           "min_zoom": 10}, 1, [(lon0 - 0.18, lat0 + 0.11)]))
    # Across the river in Pennsylvania: a second Sampleton with its own Mill Road, so the address search
    # has to tell "Mill Rd, Sampleton, NJ" from "Mill Rd, Sampleton, PA".
    out.append(("places", {"kind": "locality", "kind_detail": "village", "name": "Sampleton", "population": 700,
                           "min_zoom": 10}, 1, [PA_SAMPLETON]))
    out.append(("roads", {"kind": "major_road", "kind_detail": "secondary", "name": "Mill Road"}, 2,
                [(PA_SAMPLETON[0] - 0.02, PA_SAMPLETON[1] + 0.004), (PA_SAMPLETON[0] + 0.02, PA_SAMPLETON[1] + 0.004)]))
    if not detail:
        return out
    for i, name in enumerate(STREETS_EW):
        lat = lat0 - 0.010 + i * 0.005
        out.append(("roads", {"kind": "minor_road", "kind_detail": "residential", "name": name}, 2,
                    [(TOWN[0], lat), (TOWN[2], lat)]))
    for i, name in enumerate(STREETS_NS):
        lon = lon0 - 0.015 + i * 0.006
        out.append(("roads", {"kind": "minor_road", "kind_detail": "residential", "name": name}, 2,
                    [(lon, TOWN[1]), (lon, TOWN[3])]))
    out.append(("landuse", {"kind": "park", "name": "Sample Memorial Park"}, 3,
                [(lon0 - 0.009, lat0 + 0.0005), (lon0 - 0.003, lat0 + 0.0005), (lon0 - 0.003, lat0 + 0.0045),
                 (lon0 - 0.009, lat0 + 0.0045)]))
    out.append(("landuse", {"kind": "hospital", "name": "Sample General Hospital"}, 3,
                [(lon0 + 0.003, lat0 - 0.0095), (lon0 + 0.0085, lat0 - 0.0095), (lon0 + 0.0085, lat0 - 0.0055),
                 (lon0 + 0.003, lat0 - 0.0055)]))
    for name, kind, dlon, dlat in [("Sample General Hospital", "hospital", 0.0058, -0.0075),
                                   ("Sampleton Fire Station", "fire_station", -0.0062, -0.0025),
                                   ("Sampleton Police", "police", -0.0005, 0.0026),
                                   ("Sample Pharmacy", "pharmacy", 0.0028, 0.0007),
                                   ("Sampleton Public Library", "library", -0.0118, 0.0063),
                                   ("Sample Market", "supermarket", 0.0088, 0.0077)]:
        out.append(("pois", {"kind": kind, "name": name, "min_zoom": 14}, 1, [(lon0 + dlon, lat0 + dlat)]))
    out.append(("places", {"kind": "neighbourhood", "kind_detail": "neighbourhood", "name": "Sample Heights"}, 1,
                [(lon0 + 0.015, lat0 + 0.013)]))
    return out


def _px(z, x, y, lon, lat, extent=4096):
    n = 1 << z
    fx = (lon + 180.0) / 360.0 * n
    fy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return int(round((fx - x) * extent)), int(round((fy - y) * extent))


def _clamp(v, lo=-512, hi=4096 + 512):
    return max(lo, min(hi, v))


def _clip_line(coords, lo=-256, hi=4096 + 256):
    """The part of a line inside the tile plus a small buffer (first inside stretch only; enough for the
    straight sample roads). Keeps vector tile coordinates small, as real tiles have them."""
    out = []
    for (x0, y0), (x1, y1) in zip(coords, coords[1:]):
        t0, t1 = 0.0, 1.0
        dx, dy = x1 - x0, y1 - y0
        ok = True
        for p, q in ((-dx, x0 - lo), (dx, hi - x0), (-dy, y0 - lo), (dy, hi - y0)):
            if p == 0:
                if q < 0:
                    ok = False
                    break
                continue
            r = q / p
            if p < 0:
                t0 = max(t0, r)
            else:
                t1 = min(t1, r)
        if not ok or t0 > t1:
            if out:
                break
            continue
        a = (int(round(x0 + t0 * dx)), int(round(y0 + t0 * dy)))
        b = (int(round(x0 + t1 * dx)), int(round(y0 + t1 * dy)))
        if not out:
            out.append(a)
        if out[-1] != b:
            out.append(b)
    return out


def _tile(feats, z, x, y):
    layers = {}
    for layer, props, gtype, pts in feats:
        if z < props.get("min_zoom", 0):
            continue
        p = {"min_zoom": 0, "sort_rank": 400, **props}
        if layer == "places":
            p.setdefault("population_rank", 8 if p.get("population", 0) > 5000 else 4)
        coords = [_px(z, x, y, lon, lat) for lon, lat in pts]
        if gtype == 1:
            px, py = coords[0]
            if not (0 <= px < 4096 and 0 <= py < 4096):
                continue
        else:
            xs = [c[0] for c in coords]
            ys = [c[1] for c in coords]
            if max(xs) < -64 or min(xs) > 4160 or max(ys) < -64 or min(ys) > 4160:
                continue
            if gtype == 3:
                coords = [(_clamp(cx), _clamp(cy)) for cx, cy in coords]
            else:
                coords = _clip_line(coords)
                if len(coords) < 2:
                    continue
        layers.setdefault(layer, []).append((p, gtype, coords))
    return map_search.encode_mvt(layers) if layers else None


def _tiles(feats, bbox, zmax):
    tiles = {}
    for z in range(zmax + 1):
        _, x0, y0 = map_search.lonlat_tile(z, bbox[3], bbox[0])
        _, x1, y1 = map_search.lonlat_tile(z, bbox[1], bbox[2])
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                t = _tile(feats, z, x, y)
                if t:
                    tiles[(z, x, y)] = t
    return tiles


def write_sample_maps(folder):
    """Write the two sample map files into folder; return their paths."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    base = folder / "sample-us-z12.pmtiles"
    town = folder / "sample-town-z15.pmtiles"
    meta = {"name": "Sample map (made up)", "attribution": "Sample data, not a real place"}
    map_search.write_pmtiles(base, _tiles(_features(False), WIDE, 12), metadata=meta, bounds=WIDE)
    map_search.write_pmtiles(town, _tiles(_features(True), TOWN, 15), metadata=meta, bounds=TOWN)
    return [base, town]


HILL = (-75.22, 39.956, 450.0, 0.06)      # lon, lat, height in meters, spread in degrees: "Sample Hill"
RIDGE = (-75.37, 40.076, 250.0, 0.10)


def elevation(lon, lat):
    """Made-up height in meters: two round hills on flat land 20 m above the sea."""
    h = 20.0
    for x, y, top, spread in (HILL, RIDGE):
        h += top * math.exp(-((lon - x) ** 2 + (lat - y) ** 2) / (2 * spread ** 2))
    return h


def _png(rows, size):
    """A plain RGB PNG from size rows of size*3 bytes."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _terrain_tile(z, x, y, size):
    n = 2 ** z
    rows = []
    for py in range(size):
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + (py + 0.5) / size) / n))))
        row = bytearray()
        for px in range(size):
            lon = (x + (px + 0.5) / size) / n * 360 - 180
            v = int((elevation(lon, lat) + 32768) * 256)       # Terrarium: (R*256 + G + B/256) - 32768
            row += bytes(((v >> 16) & 255, (v >> 8) & 255, v & 255))
        rows.append(row)
    return _png(rows, size)


def write_sample_terrain(folder, zmax=10, size=256):
    """Write sample-terrain-z10.pmtiles (made-up elevation over the base area) into folder; return its path."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    tiles = {}
    for z in range(zmax + 1):
        _, x0, y0 = map_search.lonlat_tile(z, WIDE[3], WIDE[0])
        _, x1, y1 = map_search.lonlat_tile(z, WIDE[1], WIDE[2])
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                tiles[(z, x, y)] = _terrain_tile(z, x, y, size)
    path = folder / "sample-terrain-z10.pmtiles"
    map_search.write_pmtiles(path, tiles, tile_type=2, compress_tiles=False, bounds=WIDE,
                             metadata={"name": "Sample terrain (made up)", "attribution": "Sample data, not a real place"})
    return path


def sample_addresses():
    """{state: [OpenAddresses-style features]}: houses every 40 m along both sides of the Sampleton streets."""
    lat0, lon0 = CENTER
    out = {"NJ": [], "PA": []}

    def feat(number, street, city, lon, lat):
        return {"type": "Feature", "properties": {"hash": "", "number": number, "street": street, "unit": "",
                                                  "city": city, "district": "", "region": "", "postcode": "",
                                                  "id": ""},
                "geometry": {"type": "Point", "coordinates": [round(lon, 7), round(lat, 7)]}}
    for i, name in enumerate(STREETS_EW):
        lat = lat0 - 0.010 + i * 0.005
        shout = name.upper().replace("STREET", "ST").replace("AVENUE", "AVE").replace("LANE", "LN")
        for k in range(1, 60):
            lon = TOWN[0] + 0.0008 + k * 0.00047
            for side, dlat in ((0, 0.00012), (1, -0.00012)):
                number = 2 * k + side
                if name == "Oak Avenue" and number == 14:
                    continue          # a house missing from the list
                street = ("N " if i == 0 and k > 50 else "") + (shout if k % 2 else name)
                out["NJ"].append(feat(str(number), street, "SAMPLETON" if k % 3 else "Sampleton", lon, lat + dlat))
    for i, name in enumerate(STREETS_NS):
        lon = lon0 - 0.015 + i * 0.006
        for k in range(1, 50):
            lat = TOWN[1] + 0.0008 + k * 0.0005
            for side, dlon in ((0, 0.00015), (1, -0.00015)):
                out["NJ"].append(feat(str(100 + 2 * k + side), name, "Sampleton", lon + dlon, lat))
    for k in range(1, 40):
        lon = PA_SAMPLETON[0] - 0.019 + k * 0.0009
        out["PA"].append(feat(str(2 * k), "MILL RD", "Sampleton", lon, PA_SAMPLETON[1] + 0.0042))
    return out


def write_sample_addresses(folder, work=None):
    """Write made-up OpenAddresses files into work (default: folder.parent/.sample-addresses, removed
    afterwards) and build the house-number folder (addresses.pmtiles, index.json, lookup files) in folder; return its index.json path."""
    folder = Path(folder)
    work = Path(work) if work else folder.parent / ".sample-addresses"
    work.mkdir(parents=True, exist_ok=True)
    sources = []
    for state, feats in sample_addresses().items():
        path = work / f"us-{state.lower()}-sample.geojson.gz"
        with gzip.open(path, "wt", encoding="utf-8", compresslevel=6) as f:
            for feat in feats:
                f.write(json.dumps(feat) + "\n")
        sources.append((path, state, f"us/{state.lower()}/sample"))
    address_index.build(sources, folder, work / "build", log=lambda *_: None)
    for p, _, _ in sources:
        p.unlink()
    shutil.rmtree(work, ignore_errors=True)
    return folder / address_index.INDEX_FILE


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dir")
    args = ap.parse_args(argv)
    for p in write_sample_maps(args.dir) + [write_sample_terrain(args.dir)]:
        print(f"{p} ({p.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
