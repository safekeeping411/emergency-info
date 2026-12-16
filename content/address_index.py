#!/usr/bin/env python3
"""House numbers for the offline street map (DEV A1 2026-12-10/13: NJ, PA, NY and ME first;
CT, DE, MD, MA, NH and VT added 2026-12-15; Portugal (pt/countrywide, state "PT") 2026-12-16; usb128 and up).

Built by the `openaddresses` fetch kind (content/fetch.py) from OpenAddresses' per-source files
(https://openaddresses.io, one gzip GeoJSON line per address: number, street, city, point). Output, one
folder (02-maps/house-numbers/ on the drive):

  addresses.pmtiles   vector tiles at zoom 16, layer "addresses": one point per address with its house
                      number in "n"; the map page draws the numbers from zoom 17 on (content/map-viewer/map.js)
  index.json          {"version", "built", "count", "states", "tiles", "shards": {key: file}, "sources"}
  a-<key>.tsv.gz      the address lookup: one line per street in one town, filed by the state and the
                      first letters of the street's first real word ("nj-ma" for Main Street, NJ; split to
                      more letters when a file would be bigger than SHARD_MAX before compression)

A lookup line (TAB separated, UTF-8):
  street, city, state, lat, lon, numbers
where lat/lon (whole numbers, 1/100000 degree, about 1 m) are the first address's point and numbers is
"number,dlat,dlon;number,dlat,dlon;..." with each point given as the change from the one before (small
numbers, so the files pack well). The page reads them with fetch() and DecompressionStream
(content/map-viewer/search.js, houseSearch); nothing runs on the server.

Street names are written out the way people say them ("N MAPLE ST" becomes "North Maple Street"; in
Portugal "R DR MANUEL LOUZADA" becomes "Rua Doutor Manuel Louzada"), so the page's typed short forms
(ABBREVIATIONS) find them. Standard library only; memory stays small because the
points go through temporary bucket files (one per zoom-9 tile and one per state and first letter).
"""
import gzip
import json
import math
import os
import re
import shutil
import time
import zlib
from pathlib import Path

import map_search
from map_search import STOP_WORDS, words

FORMAT_VERSION = 1
TILES_FILE = "addresses.pmtiles"
INDEX_FILE = "index.json"
LAYER = "addresses"
TILE_ZOOM = 16           # every address is in its zoom 16 tile; the page stretches it for zoom 17-19
BUCKET_ZOOM = 9          # temporary files: the zoom 16 tiles of one zoom 9 tile are next to each other
EXTENT = 4096
SHARD_MAX = 1_000_000    # bytes of TSV before gzip; bigger files are split by one more letter
SCALE = 100_000          # 1/100000 degree in the lookup files

# Word forms in the source files, written out. Direction words only at the start or the end of the name,
# street types only last (or before a closing direction: "Main St N"), "St" first means Saint.
DIRECTIONS = {"n": "North", "s": "South", "e": "East", "w": "West", "ne": "Northeast", "nw": "Northwest",
              "se": "Southeast", "sw": "Southwest"}
FIRST = {"st": "Saint", "mt": "Mount", "ft": "Fort", "pt": "Point"}
SUFFIXES = {
    "st": "Street", "str": "Street", "ave": "Avenue", "av": "Avenue", "avn": "Avenue", "rd": "Road",
    "dr": "Drive", "ln": "Lane", "ct": "Court", "pl": "Place", "blvd": "Boulevard", "hwy": "Highway",
    "pkwy": "Parkway", "pky": "Parkway", "ter": "Terrace", "terr": "Terrace", "cir": "Circle", "tpke": "Turnpike",
    "tpk": "Turnpike", "trl": "Trail", "sq": "Square", "aly": "Alley", "xing": "Crossing", "pt": "Point",
    "hts": "Heights", "ext": "Extension", "cv": "Cove", "hl": "Hill", "holw": "Hollow", "mdw": "Meadow",
    "mdws": "Meadows", "vw": "View", "vlg": "Village", "crk": "Creek", "lndg": "Landing", "rdg": "Ridge",
    "rte": "Route", "rt": "Route", "expy": "Expressway", "fwy": "Freeway", "plz": "Plaza", "crse": "Course",
    "cres": "Crescent", "est": "Estate", "ests": "Estates", "gdns": "Gardens", "grn": "Green", "grv": "Grove",
    "hbr": "Harbor", "jct": "Junction", "knl": "Knoll", "lk": "Lake", "mnr": "Manor", "orch": "Orchard",
    "pass": "Pass", "pnes": "Pines", "pt.": "Point", "shr": "Shore", "spg": "Spring", "spgs": "Springs",
    "sta": "Station", "trce": "Trace", "vis": "Vista", "wy": "Way", "cswy": "Causeway", "br": "Branch",
}
# Portugal (INE's list, all capitals, short forms, the linking words da/do/... often left out). Street types
# only first; titles and saints anywhere before the last word.
PT_TYPES = {
    "r": "Rua", "rua": "Rua", "av": "Avenida", "avd": "Avenida", "tv": "Travessa", "trav": "Travessa",
    "trv": "Travessa", "lg": "Largo", "estr": "Estrada", "est": "Estrada", "edf": "Edifício", "pc": "Praça",
    "pca": "Praça", "pr": "Praça", "prq": "Parque", "pq": "Parque", "pct": "Praceta", "prct": "Praceta",
    "bc": "Beco", "cc": "Calçada", "calc": "Calçada", "cal": "Calçada", "al": "Alameda", "cam": "Caminho",
    "cmo": "Caminho", "urb": "Urbanização", "br": "Bairro", "bro": "Bairro", "br.": "Bairro", "qta": "Quinta",
    "rot": "Rotunda", "lug": "Lugar", "lgo": "Largo", "esc": "Escadinhas", "azi": "Azinhaga", "az": "Azinhaga",
    "ld": "Ladeira", "zi": "Zona Industrial", "lot": "Loteamento", "sit": "Sítio", "vl": "Vila", "rua.": "Rua",
}
PT_WORDS = {
    "dr": "Doutor", "dra": "Doutora", "eng": "Engenheiro", "prof": "Professor", "s": "São", "sta": "Santa",
    "sto": "Santo", "sra": "Senhora", "n": "Nossa", "gen": "General", "cmdt": "Comandante", "cap": "Capitão",
    "cel": "Coronel", "pe": "Padre", "d": "Dom", "inf": "Infante", "mq": "Marquês", "cde": "Conde",
}
PT_SMALL = {"da", "das", "de", "do", "dos", "e", "em", "a", "o", "os", "as"}
NUMBER = re.compile(r"^\d{1,6}(?:[A-Z]|-\d{1,5}[A-Z]?| 1/2)?$")


def _title(word):
    """'MAPLE' -> 'Maple', '1ST' -> '1st', 'MCDONALD' -> 'Mcdonald', "O'NEIL" -> "O'Neil"."""
    if word[:1].isdigit():
        return word.lower()
    return "'".join(p[:1].upper() + p[1:].lower() for p in word.split("'"))


def clean_street(raw):
    """The street name written out, or "" for an unusable one."""
    parts = str(raw or "").replace(".", " ").split()
    if not parts:
        return ""
    shout = str(raw) == str(raw).upper()       # all capitals in the source: make it Title Case
    out = [_title(p) if shout else p for p in parts]
    low = [p.lower() for p in parts]
    if len(out) > 1 and low[0] in DIRECTIONS:
        out[0] = DIRECTIONS[low[0]]
    elif len(out) > 1 and low[0] in FIRST:
        out[0] = FIRST[low[0]]
    end = len(out) - 1
    if end >= 1 and low[end] in DIRECTIONS:
        out[end] = DIRECTIONS[low[end]]
        end -= 1
    if end >= 1 and low[end] in SUFFIXES:
        out[end] = SUFFIXES[low[end]]
    return " ".join(out)


def clean_city(raw):
    t = " ".join(str(raw or "").split())
    if t and t == t.upper():
        t = " ".join(_title(w) for w in t.split())
    return t


def clean_number(raw):
    """'12', '12A', '12-14', '12 1/2'; "" for anything else (a missing or odd number is left out)."""
    t = " ".join(str(raw or "").upper().split()).replace(" -", "-").replace("- ", "-")
    t = re.sub(r"^(\d+) ([A-Z])$", r"\1\2", t)
    return t if NUMBER.match(t) else ""


def _title_pt(i, word):
    low = word.lower()
    return low if i and low in PT_SMALL else _title(word)


def clean_street_pt(raw):
    """A Portuguese street name written out ("R DR MANUEL LOUZADA" -> "Rua Doutor Manuel Louzada",
    "URB S JOAO" -> "Urbanização São Joao"), or "" for an unusable one."""
    parts = str(raw or "").replace(".", " ").split()
    if not parts:
        return ""
    shout = str(raw) == str(raw).upper()
    out = [_title_pt(i, p) if shout else p for i, p in enumerate(parts)]
    low = [p.lower() for p in parts]
    if len(out) > 1 and low[0] in PT_TYPES:
        out[0] = PT_TYPES[low[0]]
    for i in range(1, len(out) - 1):
        if low[i] in PT_WORDS:
            out[i] = PT_WORDS[low[i]]
    return " ".join(out)


def clean_city_pt(raw):
    t = " ".join(str(raw or "").split())
    if t and t == t.upper():
        t = " ".join(_title_pt(i, w) for i, w in enumerate(t.split()))
    return t


def street_key(street):
    """The word a street is filed under: its first word that is not a direction or a street type
    ("North Maple Street" -> "maple", "Route 9" -> "9")."""
    ws = words(street)
    keyed = [w for w in ws if w not in STOP_WORDS]
    return (keyed or ws or [""])[0]


def state_of_source(source):
    """'us/nj/statewide' -> 'NJ'; Portugal, a country of its own, 'pt/countrywide' -> 'PT' (DEV A1 2026-12-16)."""
    parts = str(source).strip("/").split("/")
    if parts and parts[0] == "pt":
        return "PT"
    return parts[1].upper() if len(parts) > 1 and parts[0] == "us" else ""


def read_source(path, state=""):
    """Yield (number, street, city, lon, lat) for every usable address of one OpenAddresses file (gzip
    GeoJSON, one Feature per line). Lines that are not JSON, or have no number, street or point, are skipped.
    state "PT": Portuguese street and town names (clean_street_pt)."""
    street_of, city_of = (clean_street_pt, clean_city_pt) if state == "PT" else (clean_street, clean_city)
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip().rstrip(",")
            if not line.startswith("{"):
                continue
            try:
                feat = json.loads(line)
                props = feat.get("properties") or {}
                lon, lat = feat["geometry"]["coordinates"][:2]
                lon, lat = float(lon), float(lat)
            except (ValueError, KeyError, TypeError, IndexError, AttributeError):
                continue
            if not (-180 <= lon <= 180 and -85 <= lat <= 85) or (lon == 0 and lat == 0):
                continue
            number = clean_number(props.get("number"))
            street = street_of(props.get("street"))
            if number and street:
                yield number, street, city_of(props.get("city")), lon, lat


# ------------------------------------------------------------------------------------------------
# Building

def _pixel(lon, lat):
    """Global pixel of a point at TILE_ZOOM: (tile x, tile y, x in tile, y in tile)."""
    n = 1 << TILE_ZOOM
    fx = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(max(-85.0511, min(85.0511, lat)))
    fy = (1 - math.asinh(math.tan(lat_r)) / math.pi) / 2 * n
    x, y = min(int(fx), n - 1), min(int(fy), n - 1)
    return x, y, min(int((fx - x) * EXTENT), EXTENT - 1), min(int((fy - y) * EXTENT), EXTENT - 1)


def encode_points(points):
    """A vector tile with one layer, LAYER: a point per (px, py, number), the number in property "n"."""
    w = map_search.write_varint
    values = {}
    feats = bytearray()
    for px, py, num in points:
        vi = values.setdefault(num, len(values))
        tags = w(0) + w(vi)
        geom = w(9) + w(map_search.unzigzag(px)) + w(map_search.unzigzag(py))
        body = b"\x12" + w(len(tags)) + tags + b"\x18\x01" + b"\x22" + w(len(geom)) + geom
        feats += b"\x12" + w(len(body)) + body
    layer = bytearray(b"\x78\x02")                        # version 2
    name = LAYER.encode()
    layer += b"\x0a" + w(len(name)) + name
    layer += feats
    layer += b"\x1a\x01n"                                 # the one key
    for num in values:                                    # dicts keep insertion order = value index
        s = num.encode()
        val = b"\x0a" + w(len(s)) + s
        layer += b"\x22" + w(len(val)) + val
    layer += b"\x28" + w(EXTENT)
    return b"\x1a" + w(len(layer)) + bytes(layer)


class _Buckets:
    """Lines appended to many temporary text files, with only a few open at a time."""

    def __init__(self, folder, keep_open=64):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.open = {}
        self.keep_open = keep_open
        self.names = set()

    def add(self, name, line):
        f = self.open.get(name)
        if f is None:
            if len(self.open) >= self.keep_open:
                for old in list(self.open)[: self.keep_open // 2]:
                    self.open.pop(old).close()
            f = self.open[name] = open(self.folder / name, "a", encoding="utf-8")
            self.names.add(name)
        f.write(line)

    def close(self):
        for f in self.open.values():
            f.close()
        self.open = {}

    def lines(self, name):
        with open(self.folder / name, encoding="utf-8") as f:
            for line in f:
                yield line.rstrip("\n").split("\t")


def _write_tiles(buckets, path, bounds, log):
    """addresses.pmtiles from the zoom-9 bucket files (named by their zoom-9 tile id, so the zoom 16 tiles
    come out in rising tile id order). Returns the number of tiles."""
    writer = map_search.PMTilesWriter(path, metadata={
        "name": "House numbers (OpenAddresses)", "attribution": "OpenAddresses and its sources",
        "vector_layers": [{"id": LAYER, "fields": {"n": "String"}, "minzoom": TILE_ZOOM, "maxzoom": TILE_ZOOM}]},
        bounds=bounds)
    count = 0
    for name in sorted(buckets.names, key=lambda n: int(n.split(".")[0])):
        tiles = {}
        seen = set()
        for x, y, px, py, num in buckets.lines(name):
            key = (x, y, px, py, num)
            if key in seen:
                continue          # the same address twice (two sources, or one per flat)
            seen.add(key)
            tiles.setdefault((int(x), int(y)), []).append((int(px), int(py), num))
        for tid, pts in sorted((map_search.zxy_to_tileid(TILE_ZOOM, x, y), pts) for (x, y), pts in tiles.items()):
            writer.add(tid, gzip.compress(encode_points(pts), compresslevel=9, mtime=0))
            count += 1
    writer.close()
    log(f"    {TILES_FILE}: {count} tiles")
    return count


def street_lines(rows):
    """Lookup lines from rows (street, city, state, number, lat as int, lon as int): one per street and
    city; the same number twice within about 100 m is kept once."""
    groups = {}
    for street, city, state, number, lat, lon in rows:
        groups.setdefault((street, city, state), {}).setdefault(number, []).append((lat, lon))
    out = []
    for (street, city, state), numbers in groups.items():
        pts = []
        for number, places in numbers.items():
            kept = []
            for lat, lon in places:
                if all(abs(lat - a) + abs(lon - b) > 100 for a, b in kept):
                    kept.append((lat, lon))
            pts.extend((number, lat, lon) for lat, lon in kept)
        pts.sort(key=lambda p: (_num_value(p[0]), p[0], p[1], p[2]))
        lat0, lon0 = pts[0][1], pts[0][2]
        parts = []
        plat, plon = lat0, lon0
        for number, lat, lon in pts:
            parts.append(f"{number},{lat - plat},{lon - plon}")
            plat, plon = lat, lon
        out.append(f"{street}\t{city}\t{state}\t{lat0}\t{lon0}\t{';'.join(parts)}\n")
    return out


def _num_value(number):
    m = re.match(r"\d+", number)
    return int(m.group()) if m else 0


def _write_lookup(buckets, out_dir, log):
    """The a-<key>.tsv.gz files from the per-state, per-letter bucket files. Returns {key: file}."""
    shards = {}
    for name in sorted(buckets.names):
        state = name.split("-")[0]
        lines = street_lines((r[0], r[1], r[2], r[3], int(r[4]), int(r[5])) for r in buckets.lines(name))
        pending = {}
        for line in lines:
            pending.setdefault(street_key(line.split("\t", 1)[0]), []).append(line)
        for key, group in map_search.split_prefixes(pending, SHARD_MAX, start=2, limit=5).items():
            full = f"{state}-{key}"
            fname = f"a-{full}.tsv.gz"
            (out_dir / fname).write_bytes(gzip.compress("".join(sorted(group)).encode(), compresslevel=9, mtime=0))
            shards[full] = fname
    log(f"    lookup: {len(shards)} files")
    return shards


def build(sources, out_dir, work, log=print):
    """Build the house-number folder out_dir (replaced as a whole) from sources [(path, state, label)].
    work: a folder for temporary files (removed afterwards). Returns a summary dict."""
    out_dir, work = Path(out_dir), Path(work)
    started = time.monotonic()
    tmp = out_dir.with_name(out_dir.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    tmp.mkdir(parents=True)
    tiles = _Buckets(work / "tiles")
    look = _Buckets(work / "lookup")
    shift = TILE_ZOOM - BUCKET_ZOOM
    bucket_name = {}
    count = 0
    lon0 = lat0 = 180.0
    lon1 = lat1 = -180.0
    per_source = []
    for path, state, label in sources:
        n = 0
        st = state.lower()
        for number, street, city, lon, lat in read_source(path, state):
            x, y, px, py = _pixel(lon, lat)
            b = (x >> shift, y >> shift)
            name = bucket_name.get(b)
            if name is None:
                name = bucket_name[b] = f"{map_search.zxy_to_tileid(BUCKET_ZOOM, *b)}.tsv"
            tiles.add(name, f"{x}\t{y}\t{px}\t{py}\t{number}\n")
            first = (street_key(street)[:1] or "_")
            look.add(f"{st}-{first}.tsv", f"{street}\t{city}\t{state}\t{number}\t{round(lat * SCALE)}\t{round(lon * SCALE)}\n")
            lon0, lat0, lon1, lat1 = min(lon0, lon), min(lat0, lat), max(lon1, lon), max(lat1, lat)
            n += 1
        log(f"    {label}: {n} addresses")
        if not n:
            # A run can finish with every number missing (us/de/statewide, 2026-12-11): say so, and leave
            # the state out of index.json unless another source has it, so the page says "not on this drive".
            log(f"    WARNING: {label} has no usable address (no house numbers in this OpenAddresses run)")
        per_source.append({"source": label, "state": state, "addresses": n})
        count += n
    tiles.close()
    look.close()
    if not count:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
        raise ValueError("no usable address in the source files")
    ntiles = _write_tiles(tiles, tmp / TILES_FILE, (lon0, lat0, lon1, lat1), log)
    shards = _write_lookup(look, tmp, log)
    states = sorted({r["state"] for r in per_source if r["state"] and r["addresses"]})
    index = {"version": FORMAT_VERSION, "built": time.strftime("%Y-%m-%d"), "count": count, "states": states,
             "tiles": TILES_FILE, "shards": dict(sorted(shards.items())), "sources": per_source}
    (tmp / INDEX_FILE).write_text(json.dumps(index, indent=1) + "\n")
    shutil.rmtree(work, ignore_errors=True)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    os.replace(tmp, out_dir)
    size = sum(p.stat().st_size for p in out_dir.iterdir())
    log(f"    {count} addresses, {ntiles} tiles, {len(shards)} lookup files, {size / 1e6:.1f} MB "
        f"({time.monotonic() - started:.0f} s)")
    return {"count": count, "tiles": ntiles, "files": len(shards) + 2, "size": size, "states": states}


# ------------------------------------------------------------------------------------------------
# Lookup (the Python twin of the page's houseSearch in content/map-viewer/search.js, for tests)

def parse_line(line):
    """(street, city, state, [(number, lat, lon)]) of one lookup line."""
    street, city, state, lat, lon, nums = line.rstrip("\n").split("\t")
    lat, lon = int(lat), int(lon)
    out = []
    for part in nums.split(";"):
        number, dlat, dlon = part.rsplit(",", 2)
        lat += int(dlat)
        lon += int(dlon)
        out.append((number, lat / SCALE, lon / SCALE))
    return street, city, state, out


def shard_files(index, street, state=""):
    """The lookup files to read for a street (in one state, or every state of the drive)."""
    keys = [street_key(street)]
    keys += map_search.ABBREVIATIONS.get(keys[0], [])
    files = []
    for st in ([state.lower()] if state else [s.lower() for s in index["states"]]):
        for k in keys:
            for n in range(min(len(k), 5), 0, -1):
                f = index["shards"].get(f"{st}-{k[:n]}")
                if f:
                    files.append(f)
                    break
    return sorted(set(files))


# Words Portuguese street names have or leave out ("Rua das Flores" is "R FLORES" in INE's list); search.js
# has the same list (LINK_WORDS).
LINK_WORDS = {"da", "das", "do", "dos", "de"}


def key_words(text):
    ws = words(text)
    return [w for w in ws if w not in LINK_WORDS] or ws


def street_matches(query, street):
    qs, ws = key_words(query), words(street)
    return bool(qs) and all(map_search.word_matches(q, ws) for q in qs)


def lookup(out_dir, number, street, town="", state=""):
    """[(number, street, city, state, lat, lon)] for an exact house number, best first: the town's own
    street, then streets whose name is exactly the one typed."""
    out_dir = Path(out_dir)
    index = json.loads((out_dir / INDEX_FILE).read_text())
    want = clean_number(number)
    hits = []
    for f in shard_files(index, street, state):
        text = zlib.decompress((out_dir / f).read_bytes(), 16 + zlib.MAX_WBITS).decode()
        for line in text.splitlines():
            s, city, st, pts = parse_line(line)
            if not street_matches(street, s):
                continue
            for num, lat, lon in pts:
                if num == want:
                    exact = key_words(s) in (key_words(clean_street(street)), key_words(street))
                    in_town = bool(town) and words(city) == words(town)
                    hits.append(((0 if in_town else 1, 0 if exact else 1), (num, s, city, st, lat, lon)))
    hits.sort(key=lambda h: h[0])
    return [h[1] for h in hits]
