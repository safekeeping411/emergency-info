// Place-name search for the offline street map page: the parts with no web page in them, so the tests
// can run them with Node (tests/test_map_viewer.py). The index files are made by `stage.py index`
// (content/map_search.py); keep STOP_WORDS, ABBREVIATIONS and the row format in step with that file.

export const STOP_WORDS = new Set([
  "a", "an", "and", "at", "by", "de", "del", "der", "du", "for", "in", "la", "le", "of", "on", "the", "to",
  "n", "s", "e", "w", "ne", "nw", "se", "sw", "north", "south", "east", "west",
  "st", "street", "rd", "road", "ave", "avenue", "av", "dr", "drive", "ln", "lane", "ct", "court",
  "pl", "place", "blvd", "boulevard", "way", "hwy", "highway", "pike", "ter", "terrace", "cir", "circle",
  "pkwy", "parkway", "route", "rte", "us", "sr", "cr", "co", "county", "state", "mt", "mount",
  // Portugal (DEV A1 2026-12-16): linking words and street types (Rua das Flores is filed under flores).
  "da", "das", "do", "dos", "rua", "r", "avenida", "travessa", "tv", "largo", "lg", "estrada", "estr",
  "praca", "pc", "praceta", "beco", "calcada", "alameda", "caminho", "urbanizacao", "urb", "rotunda",
  "doutor", "doutora", "dra", "engenheiro", "eng", "professor", "prof", "sao", "santa", "santo", "sta", "sto",
  "nossa", "senhora", "sra", "padre", "general", "gen", "comandante", "cmdt", "dom", "d",
]);

export const ABBREVIATIONS = {
  st: ["street", "saint"], rd: ["road"], ave: ["avenue"], av: ["avenue", "avenida"], dr: ["drive", "doutor"],
  ln: ["lane"], ct: ["court"], pl: ["place"], blvd: ["boulevard"], hwy: ["highway"],
  pkwy: ["parkway"], tpke: ["turnpike"], ter: ["terrace"], cir: ["circle"], mt: ["mount", "mountain"],
  ft: ["fort"], pt: ["point"], twp: ["township"], hosp: ["hospital"], n: ["north", "nossa"], s: ["south", "sao"],
  e: ["east"], w: ["west"], ste: ["sainte"], jct: ["junction"], lk: ["lake"], cr: ["creek"],
  trl: ["trail"], sq: ["square"], hts: ["heights"], xing: ["crossing"], aly: ["alley"],
  ext: ["extension"], ne: ["northeast"], nw: ["northwest"], se: ["southeast"], sw: ["southwest"],
  // Portugal (DEV A1 2026-12-16): the short forms on Portuguese signs and in the INE address list.
  r: ["rua"], tv: ["travessa"], trav: ["travessa"], lg: ["largo"], estr: ["estrada"],
  pc: ["praca"], pca: ["praca"], urb: ["urbanizacao"], eng: ["engenheiro"], prof: ["professor"],
  sta: ["santa"], sto: ["santo"], sra: ["senhora"], gen: ["general"], cmdt: ["comandante"],
};

// What a person may type to mean a kind of place. Typing one of these (alone, or with "near me",
// "nearest", ...) lists the nearest places of those kinds to the middle of the map. The kinds are the
// ones with their own file (KIND_FILES in content/map_search.py).
export const KIND_WORDS = [
  [["hospital", "hospitals", "emergency room", "er", "emergency"], ["hospital"], "Hospitals"],
  [["clinic", "clinics", "urgent care", "doctor", "doctors"], ["clinic", "doctors"], "Clinics and doctors"],
  [["dentist", "dentists"], ["dentist"], "Dentists"],
  [["pharmacy", "pharmacies", "drugstore", "drug store", "chemist"], ["pharmacy"], "Pharmacies"],
  [["police", "police station", "sheriff"], ["police"], "Police"],
  [["fire", "fire station", "fire stations", "firehouse", "fire house"], ["fire_station"], "Fire stations"],
  [["shelter", "shelters"], ["shelter"], "Shelters"],
  [["town hall", "city hall", "townhall", "municipal building"], ["townhall"], "Town halls"],
  [["post office", "post offices"], ["post_office"], "Post offices"],
  [["library", "libraries"], ["library"], "Libraries"],
  [["school", "schools"], ["school"], "Schools"],
  [["college", "colleges", "university", "universities"], ["college", "university"], "Colleges"],
  [["church", "churches", "place of worship", "worship", "mosque", "synagogue", "temple"], ["place_of_worship"], "Places of worship"],
  [["grocery", "groceries", "supermarket", "supermarkets", "food store"], ["supermarket"], "Supermarkets"],
  [["convenience store", "convenience"], ["convenience"], "Convenience stores"],
  [["gas", "gas station", "gas stations", "fuel", "petrol"], ["fuel"], "Gas stations"],
  [["hardware", "hardware store"], ["hardware"], "Hardware stores"],
  [["drinking water", "water fountain", "water tap"], ["drinking_water"], "Drinking water"],
  [["toilet", "toilets", "restroom", "restrooms", "bathroom"], ["toilets"], "Toilets"],
  [["campground", "campgrounds", "camp site", "campsite", "camping"], ["campground", "camp_site"], "Campgrounds"],
  [["ranger station", "ranger"], ["ranger_station"], "Ranger stations"],
  [["parking", "parking lot", "car park"], ["parking"], "Parking"],
  [["vet", "vets", "veterinarian", "veterinary", "animal hospital"], ["veterinary"], "Vets"],
];

const NEAR_WORDS = ["near me", "nearby", "nearest", "closest", "near here", "around here", "near", "find", "a", "the"];

export function words(text) {
  const t = String(text).normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/['’]/g, "");
  return t.split(/[^0-9a-z]+/).filter(Boolean);
}

// The kinds a query asks for ("nearest hospital" -> {kinds: ["hospital"], label: "Hospitals"}), or null.
export function kindQuery(query) {
  let q = " " + words(query).join(" ") + " ";
  for (const w of NEAR_WORDS) q = q.split(" " + w + " ").join(" ");
  q = q.trim();
  for (const [typed, kinds, label] of KIND_WORDS) {
    if (typed.includes(q)) return { kinds, label };
  }
  return null;
}

export function wordMatches(q, ws) {
  const forms = [q, ...(ABBREVIATIONS[q] || [])];
  return ws.some((w) => forms.some((f) => w.startsWith(f)));
}

// The shard files to read for a query: one per query word (and its spelled-out forms), skipping
// "street", "road" and the like when there is any other word. index.shards maps keys of 2 to 4
// letters to file names.
export function shardFiles(query, index) {
  const q = words(query);
  const keyed = q.filter((w) => !STOP_WORDS.has(w));
  const use = keyed.length ? keyed : q;
  const files = new Set();
  for (const w of use) {
    for (const form of [w, ...(ABBREVIATIONS[w] || [])]) {
      for (let n = Math.min(form.length, 4); n > 0; n--) {
        const f = index.shards[form.slice(0, n)];
        if (f) { files.add(f); break; }
      }
    }
  }
  return [...files];
}

export function parseRows(text) {
  const rows = [];
  for (const line of text.split("\n")) {
    if (!line) continue;
    const [name, kind, lat, lon, near, rank, state] = line.split("\t");
    rows.push({ name, kind, lat: +lat, lon: +lon, near: near || "", rank: +rank || 15, state: state || "" });
  }
  return rows;
}

export function distanceKm(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180;
  const a = Math.sin(((lat2 - lat1) * r) / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(((lon2 - lon1) * r) / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
}

export function direction(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180;
  const y = Math.sin((lon2 - lon1) * r) * Math.cos(lat2 * r);
  const x = Math.cos(lat1 * r) * Math.sin(lat2 * r) - Math.sin(lat1 * r) * Math.cos(lat2 * r) * Math.cos((lon2 - lon1) * r);
  const deg = (Math.atan2(y, x) / r + 360) % 360;
  return ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"][Math.round(deg / 45) % 8];
}

// "3 miles northeast" (miles: the household is in the US), or "here" when very close.
export function distanceText(km, dir) {
  const miles = km / 1.609344;
  if (miles < 0.1) return "here";
  const n = miles < 10 ? miles.toFixed(1) : String(Math.round(miles));
  return `${n} ${n === "1.0" ? "mile" : "miles"} ${dir}`;
}

// Rows matching every query word (in the name or the nearest town), best first: exact name, then how
// important the place is, then how close it is to `center` ({lat, lon}).
export function matchRows(rows, query, center, limit = 25) {
  const q = words(query);
  if (!q.length) return [];
  const seen = new Set();
  const hits = [];
  for (const row of rows) {
    const key = row.name + "\t" + row.kind + "\t" + row.lat + "\t" + row.lon;
    if (seen.has(key)) continue;
    seen.add(key);
    const ws = words(row.name + " " + row.near);
    if (!q.every((w) => wordMatches(w, ws))) continue;
    const km = center ? distanceKm(center.lat, center.lon, row.lat, row.lon) : 0;
    const exact = words(row.name).join(" ") === q.join(" ") ? 0 : 1;
    hits.push({ ...row, km, score: exact * 10 + row.rank + 2 * Math.log10(1 + km) });
  }
  hits.sort((a, b) => a.score - b.score || a.name.localeCompare(b.name));
  return hits.slice(0, limit);
}

// The nearest rows to center (for "nearest hospital").
export function nearestRows(rows, center, limit = 20) {
  return rows
    .map((row) => ({ ...row, km: distanceKm(center.lat, center.lon, row.lat, row.lon) }))
    .sort((a, b) => a.km - b.km)
    .slice(0, limit);
}

const KIND_LABELS = {
  city: "City", town: "Town", village: "Village", hamlet: "Hamlet", suburb: "Suburb", quarter: "Neighborhood",
  neighbourhood: "Neighborhood", macrohood: "Area", locality: "Place", region: "State", country: "Country",
  street: "Street", path: "Path or trail", fire_station: "Fire station", place_of_worship: "Place of worship",
  townhall: "Town hall", post_office: "Post office", drinking_water: "Drinking water", doctors: "Doctor",
  address: "Address",
};

export function kindLabel(kind) {
  if (KIND_LABELS[kind]) return KIND_LABELS[kind];
  const t = String(kind || "place").replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

// How far to zoom in on a result.
export function zoomFor(kind) {
  if (kind === "country") return 4;
  if (kind === "region") return 6.5;
  if (kind === "city") return 11;
  if (["town", "locality", "lake", "ocean", "river", "national_park", "forest", "protected_area", "nature_reserve"].includes(kind)) return 12.5;
  if (["village", "hamlet", "suburb", "macrohood"].includes(kind)) return 14;
  if (kind === "address") return 18;
  if (["neighbourhood", "quarter", "street", "path", "park"].includes(kind)) return 15.5;
  return 16.5;
}


// ---- addresses (DEV 2026-12-10) ---------------------------------------------------------------------
// "12 Main St, Camden, NJ" (or "12, Main St, Camden, NJ"), "Main St, Camden, NJ" and
// "Camden, NJ". The parts are split at the commas; the last part may be a state (two letters or the
// full name, with or without a ZIP code). The map files have no house numbers, so a number only goes into
// the note shown above the results; the pin goes on the street near the town.

export const STATES = {
  AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California", CO: "Colorado",
  CT: "Connecticut", DE: "Delaware", DC: "District of Columbia", FL: "Florida", GA: "Georgia", HI: "Hawaii",
  ID: "Idaho", IL: "Illinois", IN: "Indiana", IA: "Iowa", KS: "Kansas", KY: "Kentucky", LA: "Louisiana",
  ME: "Maine", MD: "Maryland", MA: "Massachusetts", MI: "Michigan", MN: "Minnesota", MS: "Mississippi",
  MO: "Missouri", MT: "Montana", NE: "Nebraska", NV: "Nevada", NH: "New Hampshire", NJ: "New Jersey",
  NM: "New Mexico", NY: "New York", NC: "North Carolina", ND: "North Dakota", OH: "Ohio", OK: "Oklahoma",
  OR: "Oregon", PA: "Pennsylvania", RI: "Rhode Island", SC: "South Carolina", SD: "South Dakota",
  TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia", WA: "Washington",
  WV: "West Virginia", WI: "Wisconsin", WY: "Wyoming", PR: "Puerto Rico",
  PT: "Portugal",     // the second region (DEV A1 2026-12-16): "Rua Augusta 12, Lisboa, Portugal"
};
const STATE_BY_WORDS = new Map();
for (const [abbr, name] of Object.entries(STATES)) {
  STATE_BY_WORDS.set(abbr.toLowerCase(), abbr);
  STATE_BY_WORDS.set(words(name).join(" "), abbr);
}
STATE_BY_WORDS.set("dc", "DC");
STATE_BY_WORDS.set("washington dc", "DC");

// Two letters ("NJ") for a typed state ("nj", "New Jersey", "N.J."), or "".
export function stateOf(text) {
  const w = words(text);
  return STATE_BY_WORDS.get(w.join(" ")) || STATE_BY_WORDS.get(w.join("")) || "";
}

export const TOWN_KINDS = new Set(["city", "town", "village", "hamlet", "suburb", "locality", "quarter",
  "neighbourhood", "macrohood", "isolated_dwelling"]);
const STREET_KINDS = new Set(["street", "path"]);
// How far from a town's middle its streets may be, in km [GUESS: a big city spreads further].
const TOWN_REACH = { city: 15, town: 10, village: 6, suburb: 5 };
const reach = (kind) => TOWN_REACH[kind] || 5;

// Portuguese street types: an address starting with one of these may have its number after the street
// ("Rua Augusta 12, Lisboa" or "Rua Augusta, 12, Lisboa"), the way addresses are written in Portugal.
export const PT_STREET_WORDS = new Set(["rua", "r", "avenida", "av", "travessa", "tv", "trav", "largo", "lg",
  "estrada", "estr", "praca", "pc", "pca", "praceta", "beco", "calcada", "alameda", "caminho", "urbanizacao",
  "urb", "rotunda", "bairro", "quinta", "rossio", "cais", "escadinhas", "azinhaga", "vila"]);

// Words that Portuguese street names have or leave out ("Rua das Flores" is "R FLORES" in the address
// list): a typed name still matches without them.
export const LINK_WORDS = new Set(["da", "das", "do", "dos", "de"]);
const keyWords = (text) => {
  const ws = words(text);
  const kept = ws.filter((w) => !LINK_WORDS.has(w));
  return kept.length ? kept : ws;
};

// {number, street, town, place, state, text} for a query with a comma in it, or null (plain search).
//   street + town: "Main St, Camden"; place: one part only ("Camden, NJ", "Kings Hwy, NJ").
export function parseAddress(query) {
  const parts = String(query).split(",").map((p) => p.trim()).filter(Boolean);
  if (parts.length < 2) return null;
  const out = { number: "", street: "", town: "", place: "", state: "" };
  const last = parts[parts.length - 1].replace(/\s*\d{5}(-\d{4})?$/, "");
  const st = stateOf(last);
  if (st) {
    out.state = st;
    parts.pop();
  } else {
    // "Camden NJ" / "Camden New Jersey" with no comma before the state.
    const raw = last.split(/\s+/);
    for (const n of [2, 1]) {
      if (raw.length <= n) continue;
      const tail = raw.slice(-n).join(" ");
      const abbr = stateOf(tail);
      const ok = abbr && (n === 2 || /^[a-z]{2}$/i.test(tail.replace(/\./g, "")) || (tail.length > 2 && abbr !== "WA"));
      if (ok) {
        out.state = abbr;
        parts[parts.length - 1] = raw.slice(0, -n).join(" ");
        break;
      }
    }
  }
  if (!parts.length) return null;
  if (parts.length >= 3 && /^\d+[a-z]?$/i.test(parts[0])) out.number = parts.shift();
  const m = /^(\d+[a-z]?(?:-\d+)?)\s+(\S.*)$/i.exec(parts[0]);
  if (m && (parts.length >= 2 || out.state)) {
    out.number = out.number || m[1];
    parts[0] = m[2];
  }
  // Portugal: the number after the street ("Rua Augusta 12, Lisboa", "Rua Augusta, 12, Lisboa").
  const portuguese = out.state === "PT" || PT_STREET_WORDS.has(words(parts[0])[0] || "");
  if (!out.number && portuguese && parts.length >= 3 && /^\d+[a-z]?$/i.test(parts[1])) {
    out.number = parts.splice(1, 1)[0];
  }
  const pt = /^(\S.*\S)\s+(\d+[a-z]?(?:-\d+)?)$/i.exec(parts[0]);
  if (!out.number && portuguese && pt && (parts.length >= 2 || out.state)) {
    out.number = pt[2];
    parts[0] = pt[1];
  }
  if (parts.length >= 2) {
    out.street = parts[0];
    out.town = parts[1];
  } else if (out.number) {
    out.street = parts[0];
  } else {
    out.place = parts[0];
  }
  return out;
}

// The shard files an address needs: its street, town and place words.
export function addressShardFiles(addr, index) {
  const files = new Set();
  for (const part of [addr.street, addr.town, addr.place]) {
    if (part) for (const f of shardFiles(part, index)) files.add(f);
  }
  return [...files];
}

const sameWords = (a, b) => words(a).join(" ") === words(b).join(" ");
const nameMatches = (row, text) => {
  const ws = words(row.name);
  const q = keyWords(text);
  return q.length > 0 && q.every((w) => wordMatches(w, ws));
};
const inState = (row, state) => !state || !row.state || row.state === state;

// Towns named `town` (in `state`), best first: the exact name, then the bigger place.
export function findTowns(rows, town, state) {
  const seen = new Set();
  return rows.filter((r) => TOWN_KINDS.has(r.kind) && nameMatches(r, town) && inState(r, state))
    .filter((r) => {
      const k = r.name + "\t" + r.lat + "\t" + r.lon;
      return seen.has(k) ? false : seen.add(k);
    })
    .sort((a, b) => (sameWords(a.name, town) ? 0 : 1) - (sameWords(b.name, town) ? 0 : 1) || a.rank - b.rank);
}

function placeLabel(addr) {
  return [addr.town, addr.state].filter(Boolean).join(", ");
}

// Results for a parsed address: {title, note, hits}. Streets near the town come first (nearest to the
// town's middle); with no town given, the usual best-match order inside the state.
export function addressSearch(rows, addr, center, limit = 25) {
  const stateName = addr.state ? STATES[addr.state] : "";
  const withKm = (r) => ({ ...r, km: center ? distanceKm(center.lat, center.lon, r.lat, r.lon) : 0 });
  let note = "";
  if (addr.place) {
    const hits = matchRows(rows.filter((r) => inState(r, addr.state)), addr.place, center, limit * 4);
    // A town of that name comes before a street or shop that merely has the word in it.
    hits.sort((a, b) => (TOWN_KINDS.has(a.kind) && sameWords(a.name, addr.place) ? 0 : 1) -
      (TOWN_KINDS.has(b.kind) && sameWords(b.name, addr.place) ? 0 : 1) || a.score - b.score);
    return { title: `“${addr.place}”` + (stateName ? ` in ${stateName}` : ""), note, hits: hits.slice(0, limit) };
  }
  const towns = addr.town ? findTowns(rows, addr.town, addr.state) : [];
  const streets = rows.filter((r) => !TOWN_KINDS.has(r.kind) && nameMatches(r, addr.street));
  let hits = [];
  if (towns.length) {
    const best = towns.filter((t) => sameWords(t.name, towns[0].name));
    for (const r of streets) {
      let d = Infinity;
      for (const t of best) d = Math.min(d, distanceKm(t.lat, t.lon, r.lat, r.lon) - reach(t.kind));
      if (d <= 0 || (addr.town && sameWords(r.near, addr.town) && inState(r, addr.state))) {
        hits.push({ ...withKm(r), townKm: Math.max(d, -99) });
      }
    }
    hits.sort((a, b) => (STREET_KINDS.has(a.kind) ? 0 : 1) - (STREET_KINDS.has(b.kind) ? 0 : 1) ||
      (sameWords(a.name, addr.street) ? 0 : 1) - (sameWords(b.name, addr.street) ? 0 : 1) ||
      a.townKm - b.townKm);
    if (!hits.length) {
      note = `No street called “${addr.street}” was found near ${towns[0].name}` +
        (addr.state ? `, ${addr.state}` : "") + `. Showing ${towns[0].name} instead.`;
      hits = towns.map(withKm);
    }
  } else {
    if (addr.town) {
      note = `No town called “${addr.town}” was found` + (stateName ? ` in ${stateName}` : "") +
        `. Showing every “${addr.street}”` + (stateName ? ` in ${stateName}` : "") + ".";
    }
    hits = matchRows(streets.filter((r) => inState(r, addr.state)), addr.street, center, limit);
  }
  hits = hits.slice(0, limit);
  if (addr.number && hits.length && !TOWN_KINDS.has(hits[0].kind)) {
    note = (note ? note + " " : "") + `House numbers are not in the offline map, so the pin is on ` +
      `${hits[0].name}` + (hits[0].near ? ` near ${hits[0].near}` : "") +
      `. Look along that street for number ${addr.number}.`;
  }
  const title = `“${addr.street}”` + (addr.town ? ` in ${placeLabel(addr)}` : stateName ? ` in ${stateName}` : "");
  return { title, note, hits };
}

// "near Camden, NJ" for a result line ("Camden, NJ" for a house).
export function whereText(row) {
  if (row.kind === "address") return [row.near, row.state].filter(Boolean).join(", ");
  if (row.near) return "near " + row.near + (row.state ? ", " + row.state : "");
  return row.state && TOWN_KINDS.has(row.kind) ? (STATES[row.state] || row.state) : "";
}


// ---- house numbers (DEV A1 2026-12-10 and 2026-12-13) ----------------------------------------------------
// The drive's house-number folder (02-maps/house-numbers/, made by content/address_index.py; usb128 and up,
// NJ, PA, NY, ME, CT, DE, MD, MA, NH and VT) has lookup files filed by state and the first letters of the street's first real
// word. A line: street, city, state, lat, lon (1/100000 degree), then "number,dlat,dlon;..." with each point
// the change from the one before. Keep in step with content/address_index.py (street_key, clean_number).

export const HOUSE_SCALE = 100000;

// The word a street is filed under ("North Maple Street" -> "maple", "Route 9" -> "9").
export function streetKey(street) {
  const ws = words(street);
  const keyed = ws.filter((w) => !STOP_WORDS.has(w));
  return (keyed.length ? keyed : ws)[0] || "";
}

// "12 a" -> "12A", "12 - 14" -> "12-14".
export function houseNumber(text) {
  return String(text || "").toUpperCase().split(/\s+/).filter(Boolean).join(" ")
    .replace(/ ?- ?/g, "-").replace(/^(\d+) ([A-Z])$/, "$1$2");
}

// The lookup files for an address: its state's (or every state's on the drive) files for the street's word
// and its spelled-out forms ("Ft Lee Rd" looks under "ft" and "fort").
export function houseShardFiles(addr, index) {
  const key = streetKey(addr.street);
  if (!key || !index || !index.shards) return [];
  const states = addr.state ? [addr.state] : (index.states || []);
  const files = new Set();
  for (const st of states) {
    for (const form of [key, ...(ABBREVIATIONS[key] || [])]) {
      for (let n = Math.min(form.length, 5); n > 0; n--) {
        const f = index.shards[`${st.toLowerCase()}-${form.slice(0, n)}`];
        if (f) { files.add(f); break; }
      }
    }
  }
  return [...files];
}

export function parseHouseRows(text) {
  const rows = [];
  for (const line of text.split("\n")) {
    if (!line) continue;
    const [street, city, state, lat, lon, nums] = line.split("\t");
    rows.push({ street, city, state, lat: +lat, lon: +lon, nums: nums || "" });
  }
  return rows;
}

// Every house of one lookup line: [{number, lat, lon}].
export function houses(row) {
  let lat = row.lat;
  let lon = row.lon;
  return row.nums.split(";").filter(Boolean).map((part) => {
    const bits = part.split(",");
    lon += +bits.pop();
    lat += +bits.pop();
    return { number: bits.join(","), lat: lat / HOUSE_SCALE, lon: lon / HOUSE_SCALE };
  });
}

const numValue = (n) => parseInt(n, 10) || 0;

// Is the typed street this one, word for word ("Main St" and "Main Street"; "Rua das Flores" and "Rua Flores")?
function sameStreet(typed, street) {
  const q = keyWords(typed);
  const ws = keyWords(street);
  return q.length === ws.length && q.every((w, i) => wordMatches(w, [ws[i]]));
}

// The house for a parsed address with a number: {found: true, hit} for that number, {found: false, hit} for
// the nearest number listed on that street (same side of the street first), or null when the street is not
// in the lookup files (in that town). towns: rows of the town typed (findTowns), to tell apart streets of
// the same name in other towns when the lookup's city is a post office name.
export function houseSearch(rows, addr, towns = [], center = null) {
  if (!addr.number || !addr.street) return null;
  const want = houseNumber(addr.number);
  let groups = rows.filter((r) => (!addr.state || r.state === addr.state) && nameMatchesText(r.street, addr.street));
  if (!groups.length) return null;
  const inTown = (r) => addr.town && sameWords(r.city, addr.town);
  const nearTown = (r) => towns.some((t) => distanceKm(t.lat, t.lon, r.lat / HOUSE_SCALE, r.lon / HOUSE_SCALE) <= reach(t.kind) + 3);
  if (addr.town) {
    const local = groups.filter((r) => inTown(r) || nearTown(r));
    if (!local.length) return null;
    groups = local;
  }
  const rank = (r) => (sameStreet(addr.street, r.street) ? 0 : 2) + (!addr.town || inTown(r) ? 0 : 1);
  const toHit = (r, h) => ({
    name: `${h.number} ${r.street}`, kind: "address", lat: h.lat, lon: h.lon, near: r.city, state: r.state,
    rank: 0, km: center ? distanceKm(center.lat, center.lon, h.lat, h.lon) : 0,
  });
  let best = null;
  for (const r of groups) {
    for (const h of houses(r)) {
      if (h.number !== want) continue;
      const score = rank(r) * 1000 + (center ? distanceKm(center.lat, center.lon, h.lat, h.lon) / 1000 : 0);
      if (!best || score < best.score) best = { score, hit: toHit(r, h) };
    }
  }
  if (best) return { found: true, hit: best.hit };
  const v = numValue(want);
  let near = null;
  for (const r of groups) {
    for (const h of houses(r)) {
      const hv = numValue(h.number);
      const score = rank(r) * 1e7 + (hv % 2 === v % 2 ? 0 : 1e6) + Math.abs(hv - v);
      if (!near || score < near.score) near = { score, hit: toHit(r, h) };
    }
  }
  return near ? { found: false, hit: near.hit } : null;
}

function nameMatchesText(name, text) {
  const ws = words(name);
  const q = keyWords(text);
  return q.length > 0 && q.every((w) => wordMatches(w, ws));
}

// The results for an address with a house number, from the street search's answer (addressSearch) and the
// house lookup's (houseSearch; null when there was none). index: the house-number index.json, or null when
// the drive has none. The street-only note is kept only where the drive has no house numbers for the place.
export function withHouses(streetRes, house, addr, index) {
  if (!addr.number || addr.place) return streetRes;
  const others = streetRes.hits.filter((h) => !TOWN_KINDS.has(h.kind)).slice(0, 5);
  const title = `“${addr.number} ${addr.street}”` + (addr.town ? ` in ${placeLabel(addr)}` :
    addr.state ? ` in ${STATES[addr.state]}` : "");
  if (house && house.found) return { title, note: "", hits: [house.hit, ...others] };
  if (house) {
    const h = house.hit;
    const note = `Number ${houseNumber(addr.number)} is not in the address list for ${h.name.replace(/^\S+ /, "")}` +
      (h.near ? ` in ${h.near}` : "") + `. The pin is on number ${h.name.split(" ")[0]}, the nearest one listed.`;
    return { title, note, hits: [h, ...others] };
  }
  // The street search's own first note ("No town called ...") stays; its house-number sentence is replaced.
  const before = streetRes.note.split(" House numbers are not")[0].replace(/^House numbers are not.*$/, "");
  const lead = before ? before + " " : "";
  const covered = index && (index.states || []).length &&
    (addr.state ? index.states.includes(addr.state) : true);
  if (!covered || !streetRes.hits.length || TOWN_KINDS.has(streetRes.hits[0].kind)) {
    if (index && addr.state && !covered && streetRes.hits.length && !TOWN_KINDS.has(streetRes.hits[0].kind)) {
      const h = streetRes.hits[0];
      const note = lead + `House numbers for ${STATES[addr.state] || addr.state} are not on this drive (only ` +
        index.states.join(", ") + `), so the pin is on ${h.name}` + (h.near ? ` near ${h.near}` : "") +
        `. Look along that street for number ${addr.number}.`;
      return { ...streetRes, note };
    }
    return streetRes;
  }
  const h = streetRes.hits[0];
  const note = lead + `Number ${houseNumber(addr.number)} on “${addr.street}” is not in the address list on this drive, ` +
    `so the pin is on ${h.name}` + (h.near ? ` near ${h.near}` : "") + `. Look along that street for number ${addr.number}.`;
  return { ...streetRes, note };
}
