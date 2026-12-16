#!/usr/bin/env python3
"""Offline place-name search for the street map page (`stage.py index`, after `link`).

Reads the names straight out of the street map files on the drive (02-maps/**/*.pmtiles, Protomaps /
OpenStreetMap vector tiles), so the search finds exactly what the map shows and needs no extra
download: towns and neighbourhoods (`places`), hospitals, clinics, police and fire stations, shops and
every other named point (`pois`), parks and other named areas (`landuse`), lakes and rivers (`water`)
and street names (`roads`). House numbers are left out (much bigger, and not in the tiles at every zoom).

Which zoom is read from each file (the map page uses the same roles, content/map-viewer/map.js):
  * the file that covers the biggest area is the "base" (the whole US): read at zoom 13 or its top zoom
    if lower (towns, main roads, the better-known places), so a whole-US zoom 15 file does not take hours;
  * every smaller file is a "detail" region (the Northeast first, then the Southeast, DEV 2026-12-08):
    read at its top zoom, so every street and named place in it is found.

Output, in <staging>/02-maps/search/ (real files, listed in CHECKSUMS.sha256):
  index.json        {"version", "built", "count", "shards": {key: file}, "kinds": {kind: file}, "sources"}
  s-<key>.tsv.gz    rows whose name has a word starting with <key> (2 letters; split to 3 or 4 letters
                    when a shard would be bigger than SHARD_MAX bytes before compression)
  k-<kind>.tsv.gz   every row of one emergency kind (hospital, pharmacy, ...), for "nearest hospital"
Each row: name, kind, lat, lon, nearest town, rank, state (TAB separated, UTF-8, sorted by rank). The
state (two letters, "NJ") of a town comes from the US Census state outlines (content/regions/states.geojson);
every other row takes the state of its nearest town. The page uses it for addresses typed as "12 Main St,
Camden, NJ", "Main St, Camden, NJ" or "Camden, NJ" (DEV 2026-12-10). The page reads the files
with fetch() and the browser's DecompressionStream; nothing runs on the server.

Standard library only. Also holds a tiny PMTiles and vector-tile writer used by the tests and by the
sample content of the test container (phase2/container/make_sample.py).
"""
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import struct
import time
import unicodedata
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

SEARCH_DIR = "02-maps/search"
MAPS_DIR = "02-maps"
ADDRESS_DIR = "02-maps/house-numbers"   # content/address_index.py; not a street map file
BASE_SEARCH_ZOOM = 13
SHARD_MAX = 512_000          # bytes of TSV before gzip; bigger shards are split by one more letter
FORMAT_VERSION = 2          # 2 (2026-12-10): seventh column, the state
STATES_FILE = Path(__file__).resolve().parent / "regions" / "states.geojson"
# Changes to this file or the state outlines make the next `index` rebuild the search (what is read, ranks,
# file format).
CODE_HASH = hashlib.sha256(Path(__file__).read_bytes()
                           + (STATES_FILE.read_bytes() if STATES_FILE.is_file() else b"")).hexdigest()[:16]

# Words skipped as shard keys (still matched inside a shard), so "Main Street" is not filed under "st".
STOP_WORDS = {
    "a", "an", "and", "at", "by", "de", "del", "der", "du", "for", "in", "la", "le", "of", "on", "the", "to",
    "n", "s", "e", "w", "ne", "nw", "se", "sw", "north", "south", "east", "west",
    "st", "street", "rd", "road", "ave", "avenue", "av", "dr", "drive", "ln", "lane", "ct", "court",
    "pl", "place", "blvd", "boulevard", "way", "hwy", "highway", "pike", "ter", "terrace", "cir", "circle",
    "pkwy", "parkway", "route", "rte", "us", "sr", "cr", "co", "county", "state", "mt", "mount",
    # Portugal (DEV A1 2026-12-16): linking words and street types ("Rua das Flores" is filed under "flores").
    "da", "das", "do", "dos", "rua", "r", "avenida", "travessa", "tv", "largo", "lg", "estrada", "estr",
    "praca", "pc", "praceta", "beco", "calcada", "alameda", "caminho", "urbanizacao", "urb", "rotunda",
    "doutor", "doutora", "dra", "engenheiro", "eng", "professor", "prof", "sao", "santa", "santo", "sta", "sto",
    "nossa", "senhora", "sra", "padre", "general", "gen", "comandante", "cmdt", "dom", "d",
}

# What a typed short form may also stand for (names in OpenStreetMap are mostly spelled out). The page
# has the same list (content/map-viewer/search.js, ABBREVIATIONS).
ABBREVIATIONS = {
    "st": ["street", "saint"], "rd": ["road"], "ave": ["avenue"], "av": ["avenue", "avenida"], "dr": ["drive", "doutor"],
    "ln": ["lane"], "ct": ["court"], "pl": ["place"], "blvd": ["boulevard"], "hwy": ["highway"],
    "pkwy": ["parkway"], "tpke": ["turnpike"], "ter": ["terrace"], "cir": ["circle"], "mt": ["mount", "mountain"],
    "ft": ["fort"], "pt": ["point"], "twp": ["township"], "hosp": ["hospital"], "n": ["north", "nossa"], "s": ["south", "sao"],
    "e": ["east"], "w": ["west"], "ste": ["sainte"], "jct": ["junction"], "lk": ["lake"], "cr": ["creek"],
    "trl": ["trail"], "sq": ["square"], "hts": ["heights"], "xing": ["crossing"], "aly": ["alley"],
    "ext": ["extension"], "ne": ["northeast"], "nw": ["northwest"], "se": ["southeast"], "sw": ["southwest"],
    # Portugal (DEV A1 2026-12-16): the short forms on Portuguese signs and in the INE address list.
    "r": ["rua"], "tv": ["travessa"], "trav": ["travessa"], "lg": ["largo"], "estr": ["estrada"],
    "pc": ["praca"], "pca": ["praca"], "urb": ["urbanizacao"], "eng": ["engenheiro"], "prof": ["professor"],
    "sta": ["santa"], "sto": ["santo"], "sra": ["senhora"], "gen": ["general"], "cmdt": ["comandante"],
}

# Kinds that get their own file, so typing the kind ("hospital") lists the nearest ones. The words a
# person may type for each are in content/map-viewer/search.js (KIND_WORDS); keep both in step.
KIND_FILES = (
    "hospital", "clinic", "doctors", "dentist", "pharmacy", "police", "fire_station", "shelter",
    "townhall", "post_office", "library", "school", "university", "college", "place_of_worship",
    "supermarket", "convenience", "fuel", "hardware", "drinking_water", "toilets", "parking",
    "campground", "camp_site", "ranger_station", "veterinary",
)

# Rank: lower is shown first when two results match equally well.
PLACE_RANK = {"city": 1, "town": 3, "village": 5, "hamlet": 7, "suburb": 8, "quarter": 8,
              "neighbourhood": 9, "isolated_dwelling": 12, "locality": 10}
KIND_RANK = {"region": 0, "country": 0, "locality": 6, "macrohood": 8, "neighbourhood": 9,
             "hospital": 4, "clinic": 11, "police": 11, "fire_station": 11, "shelter": 11,
             "national_park": 6, "park": 12, "nature_reserve": 10, "forest": 12, "protected_area": 10,
             "highway": 13, "major_road": 14, "minor_road": 16, "path": 17,
             "lake": 12, "water": 13, "river": 13}
DEFAULT_RANK = 15
TOWN_KINDS = {"city", "town", "village", "hamlet", "suburb"}

ROAD_KINDS = {"highway", "major_road", "minor_road", "path"}


# ------------------------------------------------------------------------------------------------
# Small binary helpers

def read_varint(buf, pos):
    result = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if b < 0x80:
            return result, pos
        shift += 7


def write_varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def zigzag(n):
    return (n >> 1) ^ -(n & 1)


def unzigzag(n):
    return (n << 1) ^ (n >> 63)


# ------------------------------------------------------------------------------------------------
# PMTiles v3 (https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md)

HEADER_LEN = 127
COMPRESSION = {0: "unknown", 1: "none", 2: "gzip", 3: "brotli", 4: "zstd"}
TILE_TYPE = {0: "unknown", 1: "mvt", 2: "png", 3: "jpeg", 4: "webp", 5: "avif"}


def _rotate(n, x, y, rx, ry):
    if ry == 0:
        if rx == 1:
            x, y = n - 1 - x, n - 1 - y
        x, y = y, x
    return x, y


def zxy_to_tileid(z, x, y):
    acc = ((1 << (2 * z)) - 1) // 3          # 4^0 + ... + 4^(z-1)
    d = 0
    s = (1 << z) >> 1
    while s > 0:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        x, y = _rotate(s, x, y, rx, ry)
        s >>= 1
    return acc + d


def tileid_to_zxy(tid):
    z = 0
    acc = 0
    while acc + (1 << (2 * z)) <= tid:
        acc += 1 << (2 * z)
        z += 1
    t = tid - acc
    n = 1 << z
    x = y = 0
    s = 1
    while s < n:
        rx = 1 & (t // 2)
        ry = 1 & (t ^ rx)
        x, y = _rotate(s, x, y, rx, ry)
        x += s * rx
        y += s * ry
        t //= 4
        s *= 2
    return z, x, y


def decompress(data, how):
    if how in (0, 1):
        return data
    if how == 2:
        return gzip.decompress(data)
    raise ValueError(f"PMTiles compression {COMPRESSION.get(how, how)} is not supported here (only none and gzip)")


class PMTiles:
    """Read-only PMTiles v3 file: header, directories and tiles (gzip or uncompressed)."""

    def __init__(self, path):
        self.path = Path(path)
        self.f = open(self.path, "rb")
        h = self.f.read(HEADER_LEN)
        if len(h) < HEADER_LEN or h[:7] != b"PMTiles" or h[7] != 3:
            self.f.close()
            raise ValueError(f"{self.path} is not a PMTiles version 3 file")
        (self.root_offset, self.root_length, self.meta_offset, self.meta_length, self.leaf_offset,
         self.leaf_length, self.data_offset, self.data_length, self.addressed, self.entries_count,
         self.contents_count) = struct.unpack_from("<11Q", h, 8)
        (self.clustered, self.internal_compression, self.tile_compression, self.tile_type, self.min_zoom,
         self.max_zoom) = struct.unpack_from("<6B", h, 96)
        lon0, lat0, lon1, lat1 = struct.unpack_from("<4i", h, 102)
        self.bounds = (lon0 / 1e7, lat0 / 1e7, lon1 / 1e7, lat1 / 1e7)

    def close(self):
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _read(self, offset, length):
        self.f.seek(offset)
        return self.f.read(length)

    def _directory(self, offset, length):
        buf = decompress(self._read(offset, length), self.internal_compression)
        n, pos = read_varint(buf, 0)
        ids, runs, lens, offs = [], [], [], []
        last = 0
        for _ in range(n):
            v, pos = read_varint(buf, pos)
            last += v
            ids.append(last)
        for _ in range(n):
            v, pos = read_varint(buf, pos)
            runs.append(v)
        for _ in range(n):
            v, pos = read_varint(buf, pos)
            lens.append(v)
        for i in range(n):
            v, pos = read_varint(buf, pos)
            offs.append(offs[i - 1] + lens[i - 1] if v == 0 and i > 0 else v - 1)
        return list(zip(ids, runs, offs, lens))

    def entries(self):
        """Yield (first tile id, run length, offset into tile data, length) for every tile entry."""
        stack = [(self.root_offset, self.root_length)]
        while stack:
            offset, length = stack.pop()
            leaves = []
            for tid, run, off, ln in self._directory(offset, length):
                if run == 0:
                    leaves.append((self.leaf_offset + off, ln))
                else:
                    yield tid, run, off, ln
            stack.extend(reversed(leaves))

    def tile_data(self, offset, length):
        return decompress(self._read(self.data_offset + offset, length), self.tile_compression)

    def tiles_at(self, zoom):
        """Yield (first tile id, count, offset, length) for every stored entry at one zoom; a run of
        identical tiles (open ocean) comes once, with its count."""
        lo, hi = zxy_to_tileid(zoom, 0, 0), zxy_to_tileid(zoom + 1, 0, 0)
        for tid, run, off, ln in self.entries():
            if tid + run <= lo or tid >= hi:
                continue
            first, last = max(tid, lo), min(tid + run, hi)
            yield first, last - first, off, ln

    def area(self):
        lon0, lat0, lon1, lat1 = self.bounds
        return max(0.0, lon1 - lon0) * max(0.0, lat1 - lat0)


def write_pmtiles(path, tiles, tile_type=1, compress_tiles=True, metadata=None, bounds=None):
    """Write a small PMTiles v3 file (one root directory, no leaves): tiles = {(z, x, y): bytes}.
    For tests and sample content only (real maps come from `pmtiles extract`)."""
    items = sorted((zxy_to_tileid(*k), v) for k, v in tiles.items())
    data = bytearray()
    entries = []
    seen = {}
    for tid, raw in items:
        blob = gzip.compress(raw, mtime=0) if compress_tiles else raw
        if blob in seen:
            off = seen[blob]
        else:
            off = len(data)
            seen[blob] = off
            data += blob
        if entries and entries[-1][2] == off and entries[-1][0] + entries[-1][1] == tid:
            entries[-1][1] += 1
        else:
            entries.append([tid, 1, off, len(blob)])
    d = bytearray(write_varint(len(entries)))
    last = 0
    for e in entries:
        d += write_varint(e[0] - last)
        last = e[0]
    for e in entries:
        d += write_varint(e[1])
    for e in entries:
        d += write_varint(e[3])
    for e in entries:
        d += write_varint(e[2] + 1)
    root = gzip.compress(bytes(d), mtime=0)
    meta = gzip.compress(json.dumps(metadata or {}).encode(), mtime=0)
    zooms = [k[0] for k in tiles] or [0]
    lon0, lat0, lon1, lat1 = bounds or (-180, -85, 180, 85)
    root_off = HEADER_LEN
    meta_off = root_off + len(root)
    data_off = meta_off + len(meta)
    header = b"PMTiles" + bytes([3]) + struct.pack(
        "<11Q", root_off, len(root), meta_off, len(meta), data_off, 0, data_off, len(data),
        len(items), len(entries), len(seen))
    header += struct.pack("<6B", 1, 2, 2 if compress_tiles else 1, tile_type, min(zooms), max(zooms))
    header += struct.pack("<4i", int(lon0 * 1e7), int(lat0 * 1e7), int(lon1 * 1e7), int(lat1 * 1e7))
    header += struct.pack("<B2i", min(zooms), int((lon0 + lon1) / 2 * 1e7), int((lat0 + lat1) / 2 * 1e7))
    assert len(header) == HEADER_LEN
    Path(path).write_bytes(header + root + meta + bytes(data))


ROOT_MAX = 16384 - HEADER_LEN     # a reader fetches the first 16 KB: header and root directory must fit


def _directory_bytes(entries):
    """A gzip-compressed PMTiles directory of entries [(tile id, run length, offset, length)]."""
    d = bytearray(write_varint(len(entries)))
    last = 0
    for e in entries:
        d += write_varint(e[0] - last)
        last = e[0]
    for e in entries:
        d += write_varint(e[1])
    for e in entries:
        d += write_varint(e[3])
    for e in entries:
        d += write_varint(e[2] + 1)
    return gzip.compress(bytes(d), mtime=0)


def build_directories(entries):
    """(root directory, leaf directories) bytes for entries sorted by tile id. One root when it fits in the
    first 16 KB; otherwise leaves of 4096 entries (more if the root still does not fit), as go-pmtiles does."""
    root = _directory_bytes(entries)
    if len(root) <= ROOT_MAX:
        return root, b""
    leaf_size = 4096
    while True:
        leaves = bytearray()
        root_entries = []
        for i in range(0, len(entries), leaf_size):
            chunk = entries[i:i + leaf_size]
            blob = _directory_bytes(chunk)
            root_entries.append((chunk[0][0], 0, len(leaves), len(blob)))
            leaves += blob
        root = _directory_bytes(root_entries)
        if len(root) <= ROOT_MAX:
            return root, bytes(leaves)
        leaf_size = int(leaf_size * 1.5)


class PMTilesWriter:
    """Write a PMTiles v3 vector file of any size: add(tile id, gzip-compressed tile) in rising tile id
    order (the tile data goes to a temporary file as it comes), then close(). Leaf directories are made
    when the root would not fit in the first 16 KB. Used for the house-number map (content/address_index.py)."""

    def __init__(self, path, metadata=None, bounds=None):
        self.path = Path(path)
        self.data_path = self.path.with_name(self.path.name + ".data")
        self.data = open(self.data_path, "wb")
        self.entries = []
        self.size = 0
        self.metadata = metadata or {}
        self.bounds = bounds or (-180, -85, 180, 85)
        self.zooms = set()

    def add(self, tid, blob):
        if self.entries and tid <= self.entries[-1][0]:
            raise ValueError("tiles must be added in rising tile id order")
        self.data.write(blob)
        self.entries.append((tid, 1, self.size, len(blob)))
        self.size += len(blob)
        self.zooms.add(tileid_to_zxy(tid)[0])

    def close(self):
        self.data.close()
        root, leaves = build_directories(self.entries)
        meta = gzip.compress(json.dumps(self.metadata).encode(), mtime=0)
        zooms = sorted(self.zooms) or [0]
        lon0, lat0, lon1, lat1 = self.bounds
        root_off = HEADER_LEN
        meta_off = root_off + len(root)
        leaf_off = meta_off + len(meta)
        data_off = leaf_off + len(leaves)
        header = b"PMTiles" + bytes([3]) + struct.pack(
            "<11Q", root_off, len(root), meta_off, len(meta), leaf_off, len(leaves), data_off, self.size,
            len(self.entries), len(self.entries), len(self.entries))
        header += struct.pack("<6B", 1, 2, 2, 1, zooms[0], zooms[-1])
        header += struct.pack("<4i", int(lon0 * 1e7), int(lat0 * 1e7), int(lon1 * 1e7), int(lat1 * 1e7))
        header += struct.pack("<B2i", zooms[-1], int((lon0 + lon1) / 2 * 1e7), int((lat0 + lat1) / 2 * 1e7))
        tmp = self.path.with_name(self.path.name + ".part")
        with open(tmp, "wb") as out, open(self.data_path, "rb") as data:
            out.write(header + root + meta + leaves)
            shutil.copyfileobj(data, out, 1 << 20)
        self.data_path.unlink()
        os.replace(tmp, self.path)
        return self.path


# ------------------------------------------------------------------------------------------------
# Mapbox Vector Tiles (protobuf), decoding only the parts the search needs

def _fields(buf, start=0, end=None):
    """Yield (field number, wire type, value or (start, end) slice) for a protobuf message."""
    pos = start
    end = len(buf) if end is None else end
    while pos < end:
        key, pos = read_varint(buf, pos)
        field, wire = key >> 3, key & 7
        if wire == 0:
            v, pos = read_varint(buf, pos)
            yield field, wire, v
        elif wire == 2:
            ln, pos = read_varint(buf, pos)
            yield field, wire, (pos, pos + ln)
            pos += ln
        elif wire == 5:
            yield field, wire, buf[pos:pos + 4]
            pos += 4
        elif wire == 1:
            yield field, wire, buf[pos:pos + 8]
            pos += 8
        else:
            raise ValueError(f"unsupported protobuf wire type {wire}")


def _packed(buf, s, e):
    out = []
    while s < e:
        v, s = read_varint(buf, s)
        out.append(v)
    return out


def _value(buf, s, e):
    for field, wire, v in _fields(buf, s, e):
        if field == 1:
            return bytes(buf[v[0]:v[1]]).decode("utf-8", "replace")
        if field == 2:
            return struct.unpack("<f", v)[0]
        if field == 3:
            return struct.unpack("<d", v)[0]
        if field in (4, 5):
            return v
        if field == 6:
            return zigzag(v)
        if field == 7:
            return bool(v)
    return None


def _point(geom, gtype):
    """A representative point (tile units) of a feature: the point, the middle vertex of the first
    line, or the middle of the first ring's bounding box."""
    x = y = 0
    pts = []
    i = 0
    while i < len(geom):
        cmd, count = geom[i] & 7, geom[i] >> 3
        i += 1
        if cmd == 7:              # ClosePath
            if gtype == 3:
                break
            continue
        if cmd == 1 and pts and gtype != 1:
            break                  # second part of a multi-line or multi-polygon: one part is enough
        for _ in range(count):
            x += zigzag(geom[i])
            y += zigzag(geom[i + 1])
            i += 2
            pts.append((x, y))
            if gtype == 1:
                return pts[0]
    if not pts:
        return None
    if gtype == 3:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return pts[len(pts) // 2]


def decode_layers(tile, wanted):
    """{layer name: [(props dict, (px, py), extent)]} for the wanted layers; other layers are skipped
    without decoding. Only named features are returned."""
    out = {}
    for field, wire, v in _fields(tile):
        if field != 3 or wire != 2:
            continue
        ls, le = v
        name = None
        feats, keys, values = [], [], []
        extent = 4096
        for f2, w2, v2 in _fields(tile, ls, le):
            if f2 == 1:
                name = bytes(tile[v2[0]:v2[1]]).decode()
                if name not in wanted:
                    break
            elif f2 == 2:
                feats.append(v2)
            elif f2 == 3:
                keys.append(bytes(tile[v2[0]:v2[1]]).decode("utf-8", "replace"))
            elif f2 == 4:
                values.append(v2)
            elif f2 == 5:
                extent = v2
        if name not in wanted or not feats:
            continue
        try:
            name_key = keys.index("name")
        except ValueError:
            continue
        cache = {}
        rows = out.setdefault(name, [])
        for fs, fe in feats:
            tags, geom, gtype = [], [], 0
            for f3, w3, v3 in _fields(tile, fs, fe):
                if f3 == 2:
                    tags = _packed(tile, *v3)
                elif f3 == 3:
                    gtype = v3
                elif f3 == 4:
                    geom = _packed(tile, *v3)
            if name_key not in tags[0::2]:
                continue
            props = {}
            for k, vi in zip(tags[0::2], tags[1::2]):
                if vi not in cache:
                    cache[vi] = _value(tile, *values[vi])
                props[keys[k]] = cache[vi]
            pt = _point(geom, gtype)
            if pt is not None and props.get("name"):
                rows.append((props, pt, extent))
    return out


def encode_mvt(layers, extent=4096):
    """Encode {layer: [(props, geometry type 1|2|3, [(x, y), ...])]} as a vector tile (tests and samples).
    Lines and polygons are one part; polygons are closed for you."""
    def field(n, wire, payload):
        if wire == 0:
            return write_varint(n << 3) + write_varint(payload)
        return write_varint((n << 3) | 2) + write_varint(len(payload)) + payload

    def string(s):
        return s.encode()

    tile = b""
    for lname, feats in layers.items():
        keys, values = [], []
        body = field(15, 0, 2) + field(1, 2, string(lname))
        fbytes = b""
        for props, gtype, pts in feats:
            tags = []
            for k, v in props.items():
                if k not in keys:
                    keys.append(k)
                if v not in values:
                    values.append(v)
                tags += [keys.index(k), values.index(v)]
            geom = []
            x = y = 0
            for i, (px, py) in enumerate(pts):
                if i == 0:
                    geom.append((1 << 3) | 1)
                elif i == 1:
                    geom.append(((len(pts) - 1) << 3) | 2)
                geom += [unzigzag(px - x) & 0xFFFFFFFF, unzigzag(py - y) & 0xFFFFFFFF]
                x, y = px, py
            if gtype == 3:
                geom.append((1 << 3) | 7)
            feat = field(2, 2, b"".join(write_varint(t) for t in tags)) + field(3, 0, gtype)
            feat += field(4, 2, b"".join(write_varint(g) for g in geom))
            fbytes += field(2, 2, feat)
        body += fbytes
        for k in keys:
            body += field(3, 2, string(k))
        for v in values:
            if isinstance(v, bool):
                vb = field(7, 0, int(v))
            elif isinstance(v, int):
                vb = field(4, 0, v) if v >= 0 else field(6, 0, unzigzag(v))
            elif isinstance(v, float):
                vb = write_varint((3 << 3) | 1) + struct.pack("<d", v)
            else:
                vb = field(1, 2, string(str(v)))
            body += field(4, 2, vb)
        body += field(5, 0, extent)
        tile += field(3, 2, body)
    return tile


# ------------------------------------------------------------------------------------------------
# Index building

def tile_lonlat(z, x, y, px, py, extent):
    n = 1 << z
    lon = (x + px / extent) / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py / extent) / n))))
    return lat, lon


def lonlat_tile(z, lat, lon):
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(max(-85.0511, min(85.0511, lat)))
    y = int((1 - math.asinh(math.tan(lat_r)) / math.pi) / 2 * n)
    return z, min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def words(text):
    """Lower-case words without accents: 'Saint-Étienne Rd.' -> ['saint', 'etienne', 'rd']."""
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return [w for w in re.split(r"[^0-9a-z]+", t.replace("'", "").replace("’", "")) if w]


def classify(layer, props):
    """(kind shown and searched, rank) of a named feature, or None to leave it out."""
    kind = str(props.get("kind") or layer)
    detail = str(props.get("kind_detail") or "")
    if layer == "places":
        if kind == "locality":
            k = detail if detail in PLACE_RANK else "locality"
            pop_rank = props.get("population_rank")
            rank = PLACE_RANK.get(k, 10)
            if isinstance(pop_rank, (int, float)):
                rank = max(0, rank - int(pop_rank) // 3)
            return k, rank
        if kind in ("country", "region", "macrohood", "neighbourhood"):
            return kind, KIND_RANK.get(kind, DEFAULT_RANK)
        return kind, DEFAULT_RANK
    if layer == "roads":
        if kind not in ROAD_KINDS:
            return None
        return ("path" if kind == "path" else "street"), KIND_RANK.get(kind, DEFAULT_RANK)
    if layer == "water":
        k = detail if detail in ("river", "stream", "canal") else ("lake" if kind in ("lake", "water") else kind)
        if kind == "ocean":
            k = "ocean"
        return k, KIND_RANK.get(k, 13)
    return kind, KIND_RANK.get(kind, DEFAULT_RANK)


WANTED_LAYERS = {"places", "pois", "roads", "landuse", "water"}
# Lines and areas (a street, a river, a state forest) run across many tiles: one row per name per town.
SPREAD_LAYERS = {"roads", "landuse", "water"}


def read_tiles(path, offsets):
    """Worker: decode the tiles at the given (offset, length, first tile id, count) of one file; return
    rows (name, kind, rank, lat, lon, population, spread). A tile with no named feature costs one decode however
    many places share its bytes."""
    rows = []
    with PMTiles(path) as pm:
        for off, ln, first, count in offsets:
            layers = decode_layers(pm.tile_data(off, ln), WANTED_LAYERS)
            if not layers:
                continue
            for z, x, y in (tileid_to_zxy(t) for t in range(first, first + count)):
                seen = set()
                for lname, feats in layers.items():
                    for props, (px, py), extent in feats:
                        c = classify(lname, props)
                        if c is None:
                            continue
                        name = str(props["name"]).strip()
                        key = (name, c[0])
                        if lname == "roads" and key in seen:
                            continue      # one point per street per tile is plenty
                        seen.add(key)
                        lat, lon = tile_lonlat(z, x, y, px, py, extent)
                        pop = props.get("population") if lname == "places" else None
                        row = (name, c[0], c[1], round(lat, 5), round(lon, 5),
                               int(pop) if isinstance(pop, (int, float)) else 0, lname in SPREAD_LAYERS)
                        rows.append(row)
                        # A town or country with an English name of its own ("Lisbon" for Lisboa, DEV A1
                        # 2026-12-16): found by that name too, as the map shows it.
                        en = english_name(lname, props)
                        if en:
                            rows.append((en,) + row[1:])
    return rows


def english_name(layer, props):
    """The English name of a place (layer "places": towns, regions, countries) when it is not just the local
    name with or without accents ("Lisbon" for "Lisboa"; "" for "Porto" / "Porto" or "Évora" / "Evora")."""
    if layer != "places":
        return ""
    en = str(props.get("name:en") or "").strip()
    return en if en and words(en) != words(str(props.get("name") or "")) else ""


def plan_sources(files):
    """[(path, zoom, role)] for the vector PMTiles files: the biggest area is the base (read at zoom 13
    or lower), every other file is a detail region (read at its top zoom). Raster files (terrain) are
    left out."""
    infos = []
    for f in files:
        try:
            with PMTiles(f) as pm:
                if pm.tile_type != 1:
                    continue
                infos.append((pm.area(), f, pm.min_zoom, pm.max_zoom))
        except (OSError, ValueError):
            continue
    if not infos:
        return []
    infos.sort(key=lambda i: (-i[0], str(i[1])))
    out = []
    for i, (_, f, zmin, zmax) in enumerate(infos):
        if i == 0:
            out.append((f, max(zmin, min(zmax, BASE_SEARCH_ZOOM)), "base"))
        else:
            out.append((f, zmax, "detail"))
    return out


class TownFinder:
    """Nearest town (city, town, village, hamlet, suburb) to a point, with a 0.25-degree grid. towns:
    (name, lat, lon, state); nearest() returns (name, state), or ("", "") with no town near."""
    CELL = 0.25

    def __init__(self, towns):
        self.grid = {}
        for name, lat, lon, state in towns:
            self.grid.setdefault((int(lat // self.CELL), int(lon // self.CELL)), []).append((name, lat, lon, state))

    def nearest(self, lat, lon, max_rings=2):
        ci, cj = int(lat // self.CELL), int(lon // self.CELL)
        best, best_d = ("", ""), None
        coslat = math.cos(math.radians(lat))
        for r in range(max_rings + 1):
            for i in range(ci - r, ci + r + 1):
                for j in range(cj - r, cj + r + 1):
                    if max(abs(i - ci), abs(j - cj)) != r:
                        continue
                    for name, tlat, tlon, state in self.grid.get((i, j), ()):
                        d = (tlat - lat) ** 2 + ((tlon - lon) * coslat) ** 2
                        if best_d is None or d < best_d:
                            best, best_d = (name, state), d
            if best_d is not None and r >= 1:
                break
        return best


class StateFinder:
    """US state (two letters) of a point, from the Census state outlines (content/regions/states.geojson,
    simplified to about 1 km, so a town right on a state line may get the neighbour). Points outside
    every outline (offshore, outside the US) get ""."""
    CELL = 0.5

    def __init__(self, path=STATES_FILE):
        self.rings = []              # (state, (lon0, lat0, lon1, lat1), ring)
        self.cells = {}
        self.cache = {}
        try:
            data = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            return
        for f in data.get("features", []):
            abbr = str(f.get("properties", {}).get("abbr", ""))
            for ring in _rings(f):
                lons = [p[0] for p in ring]
                lats = [p[1] for p in ring]
                self.rings.append((abbr, (min(lons), min(lats), max(lons), max(lats)), ring))

    def _candidates(self, lat, lon):
        key = (math.floor(lat / self.CELL), math.floor(lon / self.CELL))
        got = self.cells.get(key)
        if got is None:
            la0, lo0 = key[0] * self.CELL, key[1] * self.CELL
            got = [r for r in self.rings
                   if r[1][0] <= lo0 + self.CELL and r[1][2] >= lo0 and r[1][1] <= la0 + self.CELL and r[1][3] >= la0]
            self.cells[key] = got
        return got

    def state(self, lat, lon):
        key = (round(lat, 2), round(lon, 2))
        if key not in self.cache:
            found = ""
            for abbr, (x0, y0, x1, y1), ring in self._candidates(lat, lon):
                if x0 <= lon <= x1 and y0 <= lat <= y1 and _inside(lon, lat, ring):
                    found = abbr
                    break
            self.cache[key] = found
        return self.cache[key]


REGION_ZOOM = 10     # street-search regions are matched by their zoom 10 tiles (~30 km): coarse, and fast


def _rings(geojson):
    geom = geojson.get("geometry", geojson) if isinstance(geojson, dict) else geojson
    if geojson.get("type") == "FeatureCollection":
        return [r for f in geojson["features"] for r in _rings(f)]
    coords = geom["coordinates"]
    polys = coords if geom["type"] == "MultiPolygon" else [coords]
    return [poly[0] for poly in polys]          # outer rings; holes do not matter at this grain


def _inside(lon, lat, ring):
    hit = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def region_tiles(regions, zoom=REGION_ZOOM):
    """The set of (x, y) zoom-10 tiles whose middle is inside any of the regions (GeoJSON dicts), or
    which hold one of the regions' corners (so a thin region is not missed)."""
    out = set()
    for ring in (r for g in regions for r in _rings(g)):
        lons = [p[0] for p in ring]
        lats = [p[1] for p in ring]
        _, x0, y0 = lonlat_tile(zoom, max(lats), min(lons))
        _, x1, y1 = lonlat_tile(zoom, min(lats), max(lons))
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                if (x, y) in out:
                    continue
                lat, lon = tile_lonlat(zoom, x, y, 0.5, 0.5, 1)
                if _inside(lon, lat, ring):
                    out.add((x, y))
        for lon, lat in ring:
            out.add(lonlat_tile(zoom, lat, lon)[1:])
    return out


def _in_regions(tid, zoom, tiles):
    _, x, y = tileid_to_zxy(tid)
    shift = zoom - REGION_ZOOM
    return (x >> shift, y >> shift) in tiles if shift >= 0 else True


def plan_region_pass(sources, regions):
    """With street-search regions (manifest profile `street_search`): when the base file has more zoom
    levels than it is read at (a whole-US zoom 15 file), read its top zoom too, but only inside the
    regions. Returns (path, zoom, role, region tiles) to add, or None."""
    if not regions:
        return None
    base = next((s for s in sources if s[2] == "base"), None)
    if base is None:
        return None
    with PMTiles(base[0]) as pm:
        top = pm.max_zoom
    if top <= base[1]:
        return None
    return (base[0], top, "base, street-search regions only", region_tiles(regions))


def _source_key(src):
    """Fingerprint of one source read: the file (name, size, time), zoom, role, region tiles and this code."""
    path, zoom, role = src[:3]
    st = Path(path).stat()
    only = sorted(src[3]) if len(src) > 3 else None
    text = json.dumps([Path(path).name, st.st_size, int(st.st_mtime), zoom, role, only, CODE_HASH])
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def collect(sources, jobs=1, log=print, batch=400, cache=None):
    """Read every source file at its zoom; return the merged rows, one per (name, kind, ~1 km cell). A
    source may carry a fourth item, a set of zoom-10 tiles: then only tiles inside them are read.
    cache: a folder where each finished source's rows are kept (by _source_key), so a run that was
    stopped, or one where only some map files changed, reads only what is new."""
    merged = {}
    for src in sources:
        path, zoom, role = src[:3]
        only = src[3] if len(src) > 3 else None
        started = time.monotonic()
        saved = Path(cache) / f"{_source_key(src)}.json.gz" if cache else None
        if saved and saved.is_file():
            try:
                rows = [tuple(r) for r in json.loads(gzip.decompress(saved.read_bytes()))]
                _merge(merged, rows)
                log(f"  {Path(path).name}: zoom {zoom} ({role}), already read ({len(rows)} names kept from before)")
                continue
            except (OSError, ValueError, EOFError):
                saved.unlink()
        mine = {} if saved else merged
        with PMTiles(path) as pm:
            work = [(off, ln, first, count) for first, count, off, ln in pm.tiles_at(zoom)
                    if only is None or count > 1 or _in_regions(first, zoom, only)]
        chunks = [work[i:i + batch] for i in range(0, len(work), batch)]
        log(f"  {Path(path).name}: zoom {zoom} ({role}), {len(work)} tiles")
        if jobs > 1 and len(chunks) > 1:
            with ProcessPoolExecutor(max_workers=jobs) as ex:
                results = ex.map(read_tiles, [str(path)] * len(chunks), chunks)
                rows_iter = (r for rows in results for r in rows)
                _merge(mine, rows_iter)
        else:
            for ch in chunks:
                _merge(mine, read_tiles(str(path), ch))
        if saved:
            saved.parent.mkdir(parents=True, exist_ok=True)
            tmp = saved.with_suffix(".part")
            tmp.write_bytes(gzip.compress(json.dumps(list(mine.values())).encode(), compresslevel=3, mtime=0))
            os.replace(tmp, saved)
            _merge(merged, mine.values())
        log(f"    {len(merged)} names so far ({time.monotonic() - started:.0f} s)")
    return list(merged.values())


def _merge(merged, rows):
    for row in rows:
        key = (row[0], row[1], round(row[3], 2), round(row[4], 2), row[6])   # a point never hides behind an area
        old = merged.get(key)
        if old is None or row[5] > old[5]:
            merged[key] = row


def finish(rows, states=None):
    """Lines and areas (streets, rivers, parks): one row per name per nearest town (and its state);
    points: one per name, kind and ~1 km. Everything gets its nearest town and a state: towns from the
    state outlines, the rest from the nearest town (from the outlines when no town is near). Returns rows
    (name, kind, lat, lon, near, rank, state)."""
    states = states if states is not None else StateFinder()
    towns = [(r[0], r[3], r[4], states.state(r[3], r[4])) for r in rows if r[1] in TOWN_KINDS]
    finder = TownFinder(towns)
    out = {}
    named = set()
    for name, kind, rank, lat, lon, _pop, spread in sorted(rows, key=lambda r: r[6]):   # points first
        if kind in TOWN_KINDS or kind in ("region", "country"):
            near, state = "", ("" if kind == "country" else states.state(lat, lon))
        else:
            near, state = finder.nearest(lat, lon)
            if not near:
                state = states.state(lat, lon)
        if near == name:
            near = ""
        key = (name, kind, near, state) if spread else (name, kind, round(lat, 2), round(lon, 2))
        if key in out or (spread and (name, kind, near, state) in named):
            continue      # an area with the same name as a point near it (a hospital's grounds): keep the point
        named.add((name, kind, near, state))
        out[key] = (name, kind, lat, lon, near, rank, state)
    return sorted(out.values(), key=lambda r: (r[5], r[0]))


def row_line(r):
    clean = [str(v).replace("\t", " ").replace("\n", " ") for v in r]
    return "\t".join(clean) + "\n"


def shard_keys(name, near=""):
    """The shard keys (first letters of each word) a row is filed under."""
    ws = words(name)
    keys = [w for w in ws if w not in STOP_WORDS] or ws
    return sorted(set(keys))


def split_shards(rows, max_bytes=SHARD_MAX, start=2, limit=4):
    """{key: [lines]}: rows filed by each word's first `start` letters; a too-big shard is split by one
    more letter (words shorter than the longer key stay in the short key's shard)."""
    pending = {}
    for r in rows:
        line = row_line(r)
        for w in shard_keys(r[0]):
            pending.setdefault(w, []).append(line)
    return split_prefixes(pending, max_bytes, start, limit)


def split_prefixes(pending, max_bytes=SHARD_MAX, start=2, limit=4):
    """{key: [lines]} from {word: [lines]}: lines filed by the word's first `start` letters; a group bigger
    than max_bytes is split by one more letter, up to `limit` letters (words no longer than the key stay in
    the short key's group). Also used for the house-number files (content/address_index.py)."""
    shards = {}

    def place(prefix_len, items):
        groups = {}
        for w, lines in items:
            groups.setdefault(w[:prefix_len], []).extend((w, ln) for ln in lines)
        for key, entries in groups.items():
            size = sum(len(ln.encode()) for _, ln in entries)
            if size > max_bytes and prefix_len < limit:
                short = [(w, ln) for w, ln in entries if len(w) <= prefix_len]
                longer = {}
                for w, ln in entries:
                    if len(w) > prefix_len:
                        longer.setdefault(w, []).append(ln)
                if short:
                    shards[key] = _dedupe([ln for _, ln in short])
                place(prefix_len + 1, longer.items())
            else:
                shards[key] = _dedupe([ln for _, ln in entries])

    place(start, pending.items())
    return shards


def _dedupe(lines):
    seen = set()
    out = []
    for ln in lines:
        if ln not in seen:
            seen.add(ln)
            out.append(ln)
    return out


def write_index(out_dir, rows, sources, log=print):
    """Write index.json and the shard and kind files into out_dir (replaced as a whole). Returns
    (number of files, total bytes)."""
    out_dir = Path(out_dir)
    tmp = out_dir.with_name(out_dir.name + ".new")
    if tmp.exists():
        for p in tmp.iterdir():
            p.unlink()
    tmp.mkdir(parents=True, exist_ok=True)
    shards = split_shards(rows)
    index = {"version": FORMAT_VERSION, "built": time.strftime("%Y-%m-%d"), "count": len(rows),
             "shards": {}, "kinds": {}, "sources": sources}
    for key in sorted(shards):
        name = f"s-{key}.tsv.gz"
        (tmp / name).write_bytes(gzip.compress("".join(shards[key]).encode(), compresslevel=9, mtime=0))
        index["shards"][key] = name
    by_kind = {}
    for r in rows:
        if r[1] in KIND_FILES:
            by_kind.setdefault(r[1], []).append(row_line(r))
    for kind in sorted(by_kind):
        name = f"k-{kind}.tsv.gz"
        (tmp / name).write_bytes(gzip.compress("".join(by_kind[kind]).encode(), compresslevel=9, mtime=0))
        index["kinds"][kind] = name
    (tmp / "index.json").write_text(json.dumps(index, indent=1, sort_keys=True) + "\n")
    if out_dir.is_symlink():
        out_dir.unlink()
    if out_dir.exists():
        for p in out_dir.iterdir():
            if p.is_file() or p.is_symlink():
                p.unlink()
        out_dir.rmdir()
    os.replace(tmp, out_dir)
    files = list(out_dir.iterdir())
    return len(files), sum(p.stat().st_size for p in files)


def map_files(content):
    """Every street map .pmtiles file under <content>/02-maps/ (through the staging symlinks); the
    house-number map (ADDRESS_DIR) is not one of them."""
    top = Path(content) / MAPS_DIR
    if not top.is_dir():
        return []
    found = []
    skip = Path(content) / ADDRESS_DIR
    for dirpath, _dirs, names in os.walk(top, followlinks=True):
        if Path(dirpath) == skip or skip in Path(dirpath).parents:
            continue          # the house-number map is drawn over the street map, not one of its files
        for n in names:
            if n.endswith(".pmtiles"):
                found.append(Path(dirpath) / n)
    return sorted(found)


def source_stamp(sources):
    out = []
    for path, zoom, role in sources:
        st = Path(path).stat()
        out.append({"file": Path(path).relative_to(Path(path).parents[1]).as_posix()
                    if len(Path(path).parents) > 1 else Path(path).name,
                    "zoom": zoom, "role": role, "size": st.st_size, "mtime": int(st.st_mtime)})
    return out


def index_profile(content, jobs=1, log=print, force=False, regions=None, cache=None):
    """Build <content>/02-maps/search/ from the profile's map files. regions: {name: GeoJSON} where every
    street is searchable even when only the whole-US file has them (manifest profile `street_search`).
    Skipped when nothing changed: the map files (name, size, time), the zoom read from each, the regions
    (their contents) and this code all match what index.json says it was built from. cache: folder for
    each map file's names (see collect), so a stopped run goes on where it was. force: read everything
    again. Returns a summary dict, or None when the profile has no vector map file."""
    content = Path(content)
    sources = plan_sources(map_files(content))
    if not sources:
        return None
    out_dir = content / SEARCH_DIR
    stamp = source_stamp(sources)
    extra = plan_region_pass(sources, list((regions or {}).values()))
    if extra:
        sources.append(extra)
        stamp.append({"street_search": {name: hashlib.sha256(json.dumps(g, sort_keys=True).encode()).hexdigest()[:16]
                                        for name, g in sorted(regions.items())}})
    stamp.append({"code": CODE_HASH})
    idx = out_dir / "index.json"
    if not force and idx.is_file():
        try:
            old = json.loads(idx.read_text())
            if old.get("sources") == stamp and old.get("version") == FORMAT_VERSION:
                files = list(out_dir.iterdir())
                return {"count": old.get("count", 0), "files": len(files), "built": False,
                        "size": sum(p.stat().st_size for p in files)}
        except (OSError, ValueError):
            pass
    if force and cache and Path(cache).is_dir():
        shutil.rmtree(cache)
    rows = finish(collect(sources, jobs=jobs, log=log, cache=cache))
    n, size = write_index(out_dir, rows, stamp, log=log)
    if cache and Path(cache).is_dir():
        keep = {f"{_source_key(s)}.json.gz" for s in sources}
        for p in Path(cache).iterdir():
            if p.name not in keep:
                p.unlink()      # map files that are gone or changed
    return {"count": len(rows), "files": n, "size": size, "built": True}


def word_matches(q, ws):
    """True when a query word is the start of one of the words (or a typed short form of one)."""
    forms = [q] + ABBREVIATIONS.get(q, [])
    return any(w.startswith(f) for w in ws for f in forms)


def search(out_dir, query, limit=10):
    """Python twin of the page's search (content/map-viewer/search.js), for tests and quick checks:
    rows whose words (name and nearest town) start with every query word. Every query word's shard is
    read, because a word may match the nearest town rather than the name."""
    out_dir = Path(out_dir)
    index = json.loads((out_dir / "index.json").read_text())
    qwords = words(query)
    if not qwords:
        return []
    keyed = [w for w in qwords if w not in STOP_WORDS] or qwords
    lines = set()
    for q in keyed:
        for form in [q] + ABBREVIATIONS.get(q, []):
            key = next((form[:n] for n in range(min(len(form), 4), 0, -1) if form[:n] in index["shards"]), None)
            if key is None:
                continue
            raw = (out_dir / index["shards"][key]).read_bytes()
            lines.update(zlib.decompress(raw, 16 + zlib.MAX_WBITS).decode().splitlines())
    hits = []
    for line in lines:
        name, kind, lat, lon, near, rank, state = (line.split("\t") + [""])[:7]
        ws = words(name + " " + near)
        if all(word_matches(q, ws) for q in qwords):
            hits.append((name, kind, float(lat), float(lon), near, int(rank), state))
    hits.sort(key=lambda h: (0 if words(h[0]) == qwords else 1, h[5], h[0]))
    return hits[:limit]
