// The offline street map page (02-maps/viewer/index.html on the drive). Served by the laptop's web
// server (nginx, which answers the HTTP Range requests PMTiles needs) at /files/02-maps/viewer/, on the
// laptop itself and, in Phase 3, to phones on the WiFi. No Internet: every file is on the drive.
//
// Map files: maps.json (written by `stage.py link`) lists the .pmtiles files of this drive. Vector files
// are combined: the one covering the biggest area is the "base" (the whole US, zoom 0-13 on the smaller
// drives); smaller files with at least as many zoom levels are "detail" regions (the Northeast first, then
// the Southeast, DEV 2026-12-08; Portugal, DEV A1 2026-12-16, which the US base does not cover even at the
// same zoom). Where a detail region has a tile, the base leaves it empty, so nothing is
// drawn twice; past the base's last zoom level the base is stretched (fewer streets) outside the detail
// regions. Raster files (terrain elevation, one per region: the Northeast and Portugal) give the "Terrain"
// background: height colors and hill shading.
//
// Region buttons (DEV A1 2026-12-16): maps.json "jump" ([{label, lat, lon, zoom}], manifest map_page: jump:)
// puts "US" and "Portugal" buttons beside the search box; each one flies the map to its region.
//
// Background maps (DEV 2026-12-10): "Street" (the default, plain street map), "Terrain" (the street map
// with height colors and hill shading, only where the drive has a terrain file) and "Night" (dark street
// map). The buttons sit under the zoom buttons; each one rebuilds the map style from the same files.
// The page has the other pages' top bar and Day / Night colours (DEV 2026-12-13): see index.html and
// basemapForTheme below.
//
// Search: ../search/ (made by `stage.py index`, content/map_search.py); see search.js.
//
// House numbers (DEV A1 2026-12-13; usb128 and up; NJ, PA, NY, ME, CT, DE, MD, MA, NH, VT and Portugal): maps.json "addresses" names the
// house-number folder's index.json (content/address_index.py). Its addresses.pmtiles is drawn over every
// background from zoom 17, and its lookup files put the pin on the house for "12 Main St, Camden, NJ".

import * as maplibregl from "./maplibre-gl/dist/maplibre-gl.mjs";
import * as S from "./search.js";

const $ = (id) => document.getElementById(id);
const here = location.href.replace(/[?#].*$/, "").replace(/[^/]*$/, "");
const ATTRIBUTION = '<a href="https://www.openstreetmap.org/copyright">&copy; OpenStreetMap</a> contributors, Protomaps';
const DEFAULT_START = { lon: -74.9, lat: 39.92, zoom: 8 };

function say(text, kind = "info") {
  const box = $("status");
  box.textContent = text;
  box.className = text ? kind : "";
}

// ---- map files -------------------------------------------------------------------------------------

function tileBounds(z, x, y) {
  const n = 2 ** z;
  const lon = (v) => (v / n) * 360 - 180;
  const lat = (v) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * v) / n))) * 180) / Math.PI;
  return [lon(x), lat(y + 1), lon(x + 1), lat(y)];
}

function overlaps(a, h) {
  return a[0] <= h.maxLon && a[2] >= h.minLon && a[1] <= h.maxLat && a[3] >= h.minLat;
}

const tileCache = new Map();
function getTile(arc, z, x, y, signal) {
  const key = `${arc.url}/${z}/${x}/${y}`;
  if (tileCache.has(key)) return tileCache.get(key);
  const p = arc.pm.getZxy(z, x, y, signal).then((r) => (r ? new Uint8Array(r.data) : null)).catch((e) => {
    tileCache.delete(key);
    throw e;
  });
  tileCache.set(key, p);
  if (tileCache.size > 400) tileCache.delete(tileCache.keys().next().value);
  return p;
}

async function detailTile(details, z, x, y, signal) {
  const bb = tileBounds(z, x, y);
  for (const arc of details) {
    const h = arc.header;
    if (z < h.minZoom || z > h.maxZoom || !overlaps(bb, h)) continue;
    const t = await getTile(arc, z, x, y, signal);
    if (t) return t;
  }
  return null;
}

async function openArchives(list) {
  const out = [];
  for (const file of list) {
    const url = new URL(file, here).href;
    try {
      const pm = new pmtiles.PMTiles(url);
      const header = await pm.getHeader();
      const area = Math.max(0, header.maxLon - header.minLon) * Math.max(0, header.maxLat - header.minLat);
      out.push({ url, file, pm, header, area });
    } catch (e) {
      console.warn("map file not readable", file, e);
    }
  }
  return out;
}

// ---- style -----------------------------------------------------------------------------------------

// The background maps. flavor = Protomaps color set (its icons are basemaps-assets/sprites/v4/<flavor>),
// hills = height colors and hill shading from the terrain file.
export const BASEMAPS = [
  { id: "street", label: "Street", title: "Street map", flavor: "light", hills: false },
  { id: "terrain", label: "Terrain", title: "Street map with hills and heights (Northeast and Portugal)", flavor: "light", hills: true },
  { id: "night", label: "Night", title: "Dark street map, easier on the eyes at night", flavor: "dark", hills: false },
];
export const DEFAULT_BASEMAP = "street";
export const NIGHT_BASEMAP = "night";

// The page's own Day / Night colours (the top bar's button, kept in this browser; DEV 2026-12-13) and the
// background map go together (DEV A1 2026-12-13): a page in Night colours opens on the Night map, and pressing the top
// bar's Day / Night button swaps Street and Night. Terrain, once picked, stays (it has no dark version); the
// Street / Terrain / Night buttons under the zoom still pick any background, whatever the page colours.
export const pageIsNight = (root = document.documentElement) => root.getAttribute("data-theme") === "dark";
export function basemapForTheme(current, night) {
  if (current === DEFAULT_BASEMAP || current === NIGHT_BASEMAP) return night ? NIGHT_BASEMAP : DEFAULT_BASEMAP;
  return current;
}

// Height colors (meters): green lowlands to tan hills to pale mountain tops (Mount Washington is 1,917 m).
const RELIEF_COLORS = ["interpolate", ["linear"], ["elevation"],
  0, "#c9e4b4", 150, "#e3ecba", 350, "#f0e4ae", 650, "#e3c995", 1000, "#cfae86", 1500, "#bfa392", 1900, "#f4f4f4"];

// House numbers: small grey-brown numbers with a halo in the background's color, placed after the street
// names and other labels (so those win when there is no room for both).
export function houseLayer(mode) {
  const night = mode.flavor === "dark";
  return {
    id: "house-numbers", type: "symbol", source: "houses", "source-layer": "addresses", minzoom: 17,
    layout: {
      "text-field": ["get", "n"], "text-font": ["Noto Sans Regular"],
      "text-size": ["interpolate", ["linear"], ["zoom"], 17, 10, 19, 13], "text-padding": 1,
    },
    paint: {
      "text-color": night ? "#bdb6aa" : "#6e5d4b",
      "text-halo-color": night ? "#2b2b2b" : "#ffffff", "text-halo-width": 1.2,
    },
  };
}

function buildStyle(base, details, terrains, mode = BASEMAPS[0], houses = null) {
  const flavor = basemaps.namedFlavor(mode.flavor);
  const sources = {
    base: { type: "vector", tiles: ["drive://base/{z}/{x}/{y}"], minzoom: base.header.minZoom,
            maxzoom: base.header.maxZoom, attribution: ATTRIBUTION },
  };
  const sets = [basemaps.layers("base", flavor, { lang: "en" })];
  if (details.length) {
    sources.detail = { type: "vector", tiles: ["drive://detail/{z}/{x}/{y}"],
                       minzoom: Math.min(...details.map((d) => d.header.minZoom)),
                       maxzoom: Math.max(...details.map((d) => d.header.maxZoom)) };
    // The background layer has no source; one is enough.
    sets.push(basemaps.layers("detail", flavor, { lang: "en" }).filter((l) => l.source)
      .map((l) => ({ ...l, id: "detail-" + l.id })));
  }
  const shapes = sets.flatMap((s) => s.filter((l) => l.type !== "symbol"));
  const labels = sets.flatMap((s) => s.filter((l) => l.type === "symbol"));
  if (terrains.length && mode.hills) {
    // Height colors and shading just above the last land fill (base and detail files both draw an opaque
    // "earth"), so parks, water, streets and names stay on top and a detail region does not hide them.
    // One source per terrain file (a region each), limited to its bounds, so no file is asked for tiles
    // outside its region.
    const land = shapes.map((l) => /(^|-)(earth|landcover)$/.test(l.id)).lastIndexOf(true);
    const shading = [];
    terrains.forEach((t, i) => {
      const id = i ? "hills" + i : "hills";
      const h = t.header;
      sources[id] = { type: "raster-dem", url: "pmtiles://" + t.url, encoding: "terrarium",
                      bounds: [h.minLon, h.minLat, h.maxLon, h.maxLat] };
      shading.push({
        id: i ? "relief" + i : "relief", type: "color-relief", source: id,
        paint: { "color-relief-color": RELIEF_COLORS, "color-relief-opacity": 0.6 },
      }, {
        id: id, type: "hillshade", source: id,
        paint: { "hillshade-exaggeration": 0.4, "hillshade-shadow-color": "#5a5a5a" },
      });
    });
    shapes.splice(land + 1, 0, ...shading);
  }
  const numbers = [];
  if (houses) {
    sources.houses = { type: "vector", url: "pmtiles://" + houses.url,
                       attribution: "House numbers: OpenAddresses; Portugal: INE (CC BY 4.0)" };
    numbers.push(houseLayer(mode));
  }
  return {
    version: 8,
    glyphs: here + "basemaps-assets/fonts/{fontstack}/{range}.pbf",
    sprite: here + "basemaps-assets/sprites/v4/" + mode.flavor,
    sources,
    // Labels later in the list win the space: house numbers go before the street and place names.
    layers: [...shapes, ...numbers, ...labels],
  };
}

// The background map buttons, under the zoom buttons. Each press rebuilds the style; the tiles already
// read stay in tileCache, so the switch is quick. The red search marker is not part of the style and stays.
class BasemapControl {
  constructor(modes, current, onPick) {
    this.modes = modes;
    this.current = current;
    this.onPick = onPick;
  }

  onAdd() {
    const box = document.createElement("div");
    box.className = "maplibregl-ctrl maplibregl-ctrl-group basemap";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Background map");
    this.buttons = this.modes.map((m) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = m.label;
      b.title = m.title;
      b.dataset.basemap = m.id;
      b.onclick = () => this.pick(m.id);
      box.appendChild(b);
      return b;
    });
    this.mark();
    this.box = box;
    return box;
  }

  onRemove() { this.box.remove(); }

  mark() {
    for (const b of this.buttons) b.setAttribute("aria-pressed", String(b.dataset.basemap === this.current));
  }

  pick(id) {
    if (id === this.current) return;
    this.current = id;
    this.mark();
    this.onPick(id);
  }
}

// ---- search ----------------------------------------------------------------------------------------

let searchIndex = null;
let houseIndex = null;           // the house-number folder's index.json, when the drive has one
let houseDir = "";
const shardCache = new Map();
let marker = null;

async function gunzipText(resp) {
  const buf = new Uint8Array(await resp.arrayBuffer());
  if (buf[0] !== 0x1f || buf[1] !== 0x8b) return new TextDecoder().decode(buf);   // a server unpacked it
  if (typeof DecompressionStream === "undefined") throw new Error("This browser is too old for the search.");
  const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
  return await new Response(stream).text();
}

async function loadRows(file, dir = "../search/", parse = S.parseRows) {
  const url = dir + file;
  if (!shardCache.has(url)) {
    shardCache.set(url, fetch(url).then((r) => {
      if (!r.ok) throw new Error("search file missing: " + file);
      return gunzipText(r);
    }).then(parse).catch((e) => { shardCache.delete(url); throw e; }));
  }
  return shardCache.get(url);
}

const loadHouseRows = (file) => loadRows(file, houseDir, S.parseHouseRows);

async function loadIndex() {
  try {
    const r = await fetch("../search/index.json", { cache: "no-cache" });
    if (r.ok) searchIndex = await r.json();
  } catch (e) { /* no search on this drive */ }
  if (!searchIndex) {
    $("q").placeholder = "Search is not on this drive";
    $("q").disabled = true;
    $("go").disabled = true;
  }
}

function showResults(title, hits, center, note = "") {
  const list = $("results");
  list.innerHTML = "";
  const head = document.createElement("div");
  head.className = "results-head";
  head.innerHTML = `<span></span><button type="button" class="close" aria-label="Close the list">Close</button>`;
  head.querySelector("span").textContent = title;
  head.querySelector("button").onclick = () => { list.hidden = true; };
  list.appendChild(head);
  if (note) {
    const p = document.createElement("p");
    p.className = "note";
    p.textContent = note;
    list.appendChild(p);
  }
  if (!hits.length) {
    const p = document.createElement("p");
    p.className = "none";
    p.textContent = "Nothing found. Check the spelling, or try just the first word of the name.";
    list.appendChild(p);
  }
  const ol = document.createElement("ol");
  for (const h of hits) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    const where = [S.kindLabel(h.kind)];
    const near = S.whereText(h);
    if (near) where.push(near);
    where.push(S.distanceText(h.km, S.direction(center.lat, center.lon, h.lat, h.lon)));
    b.innerHTML = "<strong></strong><span></span>";
    b.querySelector("strong").textContent = h.name;
    b.querySelector("span").textContent = where.join(" · ");
    b.onclick = () => goTo(h);
    li.appendChild(b);
    ol.appendChild(li);
  }
  list.appendChild(ol);
  list.hidden = false;
}

function goTo(h, keepList = false) {
  if (marker) marker.remove();
  const popup = new maplibregl.Popup({ offset: 30, closeButton: false });
  const div = document.createElement("div");
  div.innerHTML = "<strong></strong><br><span></span>";
  div.querySelector("strong").textContent = h.name;
  const near = S.whereText(h);
  div.querySelector("span").textContent = S.kindLabel(h.kind) + (near ? " " + near : "");
  popup.setDOMContent(div);
  marker = new maplibregl.Marker({ color: "#c62828" }).setLngLat([h.lon, h.lat]).setPopup(popup).addTo(window.map);
  window.map.flyTo({ center: [h.lon, h.lat], zoom: Math.min(S.zoomFor(h.kind), window.map.getMaxZoom()), speed: 2 });
  marker.togglePopup();
  if (!keepList && window.matchMedia("(max-width: 40em)").matches) $("results").hidden = true;
}

async function runSearch(query) {
  if (!searchIndex || !query.trim()) return;
  const c = window.map.getCenter();
  const center = { lat: c.lat, lon: c.lng };
  say("Searching…");
  try {
    const kq = S.kindQuery(query);
    const kindFiles = kq ? kq.kinds.map((k) => searchIndex.kinds[k]).filter(Boolean) : [];
    const addr = S.parseAddress(query);
    if (addr) {
      // "12 Main St, Camden, NJ", "Main St, Camden, NJ", "Camden, NJ"
      const rows = (await Promise.all(S.addressShardFiles(addr, searchIndex).map((f) => loadRows(f)))).flat();
      let res = S.addressSearch(rows, addr, center);
      if (addr.number && addr.street) {
        // The exact house, from the house-number files (where the drive has them for that state).
        let house = null;
        const files = houseIndex ? S.houseShardFiles(addr, houseIndex) : [];
        if (files.length) {
          const houseRows = (await Promise.all(files.map(loadHouseRows))).flat();
          const towns = addr.town ? S.findTowns(rows, addr.town, addr.state) : [];
          house = S.houseSearch(houseRows, addr, towns, center);
        }
        res = S.withHouses(res, house, addr, houseIndex);
      }
      showResults(res.title, res.hits, center, res.note);
      // A full address has one answer: go there at once (the list, with its note, stays open).
      if (res.hits.length && (addr.town || addr.number)) goTo(res.hits[0], true);
    } else if (kindFiles.length) {
      const rows = (await Promise.all(kindFiles.map((f) => loadRows(f)))).flat();
      showResults(`${kq.label} nearest the middle of the map`, S.nearestRows(rows, center), center);
    } else {
      const files = S.shardFiles(query, searchIndex);
      const rows = (await Promise.all(files.map((f) => loadRows(f)))).flat();
      showResults(`Places named “${query.trim()}”`, S.matchRows(rows, query, center), center);
    }
    say("");
  } catch (e) {
    say("Search did not work: " + e.message, "error");
  }
}

// ---- region buttons --------------------------------------------------------------------------------

// The region buttons beside the search box (maps.json "jump"; DEV A1 2026-12-16: US and Portugal).
export function jumpList(list) {
  return (Array.isArray(list) ? list : []).filter((j) => j && j.label && isFinite(j.lat) && isFinite(j.lon))
    .map((j) => ({ label: String(j.label), lat: +j.lat, lon: +j.lon, zoom: isFinite(j.zoom) ? +j.zoom : 9 }));
}

function addJumpButtons(map, list) {
  const jumps = jumpList(list);
  const form = $("search");
  if (!jumps.length || !form) return;
  const box = document.createElement("div");
  box.className = "jump";
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Go to a region");
  for (const j of jumps) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = j.label;
    b.title = "Show " + j.label + " on the map";
    b.dataset.jump = j.label;
    b.onclick = () => map.flyTo({ center: [j.lon, j.lat], zoom: j.zoom });
    box.appendChild(b);
  }
  form.after(box);
}

// ---- start -----------------------------------------------------------------------------------------

async function main() {
  if (location.protocol === "file:") {
    say("The street map opens from the Emergency Info home page on the emergency laptop (or on a phone " +
        "connected to its WiFi). Opened straight from the drive, a browser cannot read the map files.", "error");
    return;
  }
  let config;
  try {
    const r = await fetch("maps.json", { cache: "no-cache" });
    config = await r.json();
  } catch (e) {
    say("This drive has no street maps (maps.json is missing).", "error");
    return;
  }
  const archives = await openArchives(config.maps || []);
  const vectors = archives.filter((a) => a.header.tileType === 1).sort((a, b) => b.area - a.area);
  const terrains = archives.filter((a) => a.header.tileType !== 1);
  if (!vectors.length) {
    say("The street map files on this drive could not be read.", "error");
    return;
  }
  const base = vectors[0];
  const details = vectors.slice(1).filter((a) => a.header.maxZoom >= base.header.maxZoom)
    .sort((a, b) => a.area - b.area);

  maplibregl.addProtocol("drive", async (params, abort) => {
    const m = /^drive:\/\/(base|detail)\/(\d+)\/(\d+)\/(\d+)/.exec(params.url);
    if (!m) throw new Error("bad tile address " + params.url);
    const [z, x, y] = [+m[2], +m[3], +m[4]];
    const signal = abort && abort.signal;
    // Copies: the map hands each answer to its worker, which empties the buffer, and the cache keeps it.
    const answer = (t) => ({ data: t ? t.slice() : new Uint8Array(0) });
    if (m[1] === "detail") return answer(await detailTile(details, z, x, y, signal));
    if (details.length && (await detailTile(details, z, x, y, signal))) return answer(null);
    if (z > base.header.maxZoom) return answer(null);
    return answer(await getTile(base, z, x, y, signal));
  });
  let houses = null;
  if (config.addresses) {
    try {
      const url = new URL(config.addresses, here).href;
      const r = await fetch(url, { cache: "no-cache" });
      if (r.ok) {
        houseIndex = await r.json();
        houseDir = url.replace(/[^/]*$/, "");
        const tiles = new URL(houseIndex.tiles || "addresses.pmtiles", houseDir).href;
        houses = { url: tiles, pm: new pmtiles.PMTiles(tiles) };
      }
    } catch (e) {
      console.warn("house numbers not readable", e);
    }
  }
  if (terrains.length || houses) {
    const protocol = new pmtiles.Protocol();
    for (const t of terrains) protocol.add(t.pm);
    if (houses) protocol.add(houses.pm);
    maplibregl.addProtocol("pmtiles", protocol.tile);
  }

  const start = config.start || DEFAULT_START;
  // Terrain is offered only where the drive has a terrain file. The page opens on the street map (DEV
  // 2026-12-10), or the Night map when the page is in Night colours (DEV A1 2026-12-13); the background button picked
  // is not remembered (DEV A1 2026-12-13).
  const modes = BASEMAPS.filter((m) => !m.hills || terrains.length);
  const modeById = (id) => modes.find((m) => m.id === id) || modes[0];
  const first = basemapForTheme(DEFAULT_BASEMAP, pageIsNight());
  document.body.dataset.basemap = first;
  const map = new maplibregl.Map({
    container: "map",
    style: buildStyle(base, details, terrains, modeById(first), houses),
    center: [start.lon, start.lat],
    zoom: start.zoom,
    maxZoom: 19,
    hash: true,
    attributionControl: { compact: false },
  });
  window.map = map;
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "top-right");
  const control = new BasemapControl(modes, first, (id) => {
    map.setStyle(buildStyle(base, details, terrains, modeById(id), houses));
    document.body.dataset.basemap = id;
  });
  map.addControl(control, "top-right");
  addJumpButtons(map, config.jump);
  // The top bar's Day / Night button: Street and Night follow it (see basemapForTheme).
  new MutationObserver(() => control.pick(basemapForTheme(control.current, pageIsNight())))
    .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  // The top bar grows with Text size (and wraps on narrow screens): the map takes the space that is left.
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => map.resize()).observe($("mapwrap"));
  map.addControl(new maplibregl.ScaleControl({ unit: "imperial", maxWidth: 140 }), "bottom-left");
  map.on("error", (e) => console.warn("map:", e && e.error ? e.error.message : e));
  const names = [base, ...details].map((a) => a.file.replace(/^.*\//, "")).join(", ");
  map.once("load", async () => {
    // ?q=... (the "Look for it on the street map" link of the whole-drive search) searches at once.
    const q = new URLSearchParams(location.search).get("q");
    if (q) {
      $("q").value = q;
      await indexReady;
      await runSearch(q);
    }
    document.body.dataset.ready = "1";
  });
  console.log("map files:", names);
}

$("search").addEventListener("submit", (ev) => {
  ev.preventDefault();
  runSearch($("q").value);
});
const indexReady = loadIndex();
main().catch((e) => say("The map did not start: " + e.message, "error"));
