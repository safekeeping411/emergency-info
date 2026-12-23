# Content manifest

`manifest.yaml` lists every item that goes on `info_partition`, one entry per item. It was built on
2026-12-02 from the five approved research files (medical, repair, food, maps, Wikipedia). Nothing has
been downloaded yet. `totals.py` checks the manifest and prints the size totals per drive profile:

```
python3 content/totals.py        # needs the venv active (PyYAML), see ../README.md#quick-start
python3 content/totals.py --root "$INFO_PREPPER_ROOT"   # after `stage.py index`: real PDF text ZIM sizes
```

The totals include the PDF text ZIMs that `stage.py index` adds (one per category with PDFs, DEV
2026-12-08). They are not manifest items, so `totals.py` estimates each one as a quarter of that
category's PDF sizes, 1 MB for maps (names only) **[GUESS until the first real `index` run]**. With
`--root`, a ZIM already built in `<root>/staging/<profile>/info_partition/` counts at its real size.

After any manifest change, also rebuild `PROFILES.pdf` (every drive size compared, on every drive):
`python3 usb/build_profiles.py`. CI fails while it is out of date (see [../usb/profiles/README.md](../usb/profiles/README.md)).

Anything not verified is marked: `size_guess: true` for estimated sizes, and a `guess:` list for other
unverified facts (mostly licenses). Map sizes are all estimates (about ±30%).

## Fields

| Field | Meaning |
|---|---|
| `id` | Short unique name, e.g. `med-wikimed`. Prefix shows the category. |
| `category` | `apps` (Kiwix readers), then `medical`, `maps`, `repair`, `food` or `wikipedia` (priority order). |
| `also_in` | Other categories whose research also listed this item. Each item appears once. |
| `name` | Human-readable title. |
| `tier` | `must`, `nice` (nice-to-have) or `optional` (large extra, in no profile by default). |
| `profiles` | Which drives get it: `usb64`, `usb128`, `usb256`, `usb512`, `usb1tb`, or `[]` for none. |
| `replaced_by` | On the bigger drive this item is swapped for a larger version. |
| `format` | `ZIM`, `PDF`, `PMTiles`, `HTML/JS`, `APK + MWM`, or a reader program (`ZIP`, `DMG`, `AppImage`, `APK`). |
| `url` | Exact download link, or the page to download from. `extra_urls`, `mirror_url` where needed. |
| `file_name` | File name as seen on 2026-12-02, or a rule for naming it. |
| `latest_rule` | How the build finds the current file (see below). |
| `license` | License as found in the research. |
| `license_status` | `free` (public domain or an open licence), `ambiguous` (no clear licence), `copyrighted` or `restricted` (a government distribution limit). Required; `totals.py` checks it. Every item that is not `free` goes into `PERMISSIONS.txt` (below). |
| `permission` | Optional: whom to ask before sharing an item that is not `free`. Without it, `PERMISSIONS.txt` points at the item's `url`. |
| `size_mb` | Size in decimal MB (1 GB = 1,000 MB, same as a USB label). |
| `size_guess` | `true` if the size is an estimate. |
| `multi_file` | `true` if the item is a folder of several files (e.g. Hesperian chapter PDFs). |
| `steps` | Hand items only: one entry per page a person visits, with `open` (URL), `do` (what to click), `into` (sub-folder), `expect` (e.g. `"*.pdf"`), `pdf` (regex the right PDF link matches; `check` uses it) and `label`. Used by `stage.py manual` and `guide`. |
| `dest` | Folder on `info_partition` (layout decided in PLAN.md). |
| `viewer` | `kiwix`, `pdf-shelf`, `map-page`, `phone-app` or `app` (a laptop program; see the PDF note below). |
| `start_here` | Optional whole number: the item's place in its topic's "Start here" row on the laptop's topic page (1 first). `link` writes `<topic folder>/start-here.json` from it; `phase2` `build_pages.py` shows the row. Idea from Project NOMAD's "Essential" tier (DEV 2026-12-08); the picks are **[GUESS]**. |
| `title`, `about` | Short name (at most 60 characters) and one plain sentence (at most 120) shown on the laptop's topic pages instead of the file name (DEV A1 2026-12-10, home page idea 4). Required on PDF items. `link` writes them, per topic, into `<topic folder>/titles.json` for `phase2` `build_pages.py`; files inside a folder item also get the PDF's own title where it looks like a real title (`pdfinfo`). The wording is **[GUESS]**. |
| `sha256` | Empty. Filled in after download. Multi-file items keep one line per file in `CHECKSUMS.sha256` instead. |

### Finding the latest file

Kiwix keeps only the two newest builds of each file in `download.kiwix.org/zim/`; older ones move to
`download.kiwix.org/archive/zim/`. So the dated file names in the manifest will stop working within
6 to 12 months. The build must not hard-code them:

- `kiwix`: list `https://download.kiwix.org/zim/<dir>/`, take the newest `<prefix>YYYY-MM[letter].zim`,
  and verify it against the `.sha256` file Kiwix publishes next to it. Use `.torrent` or `.meta4` for the
  127 GB Wikipedia file. **Renamed books:** when Kiwix renames a book, the look-up fails and names files
  that look like the new name ("Kiwix may have renamed it to ..."). Put the new name in `prefix` and the old
  one in `previous_prefixes: [old_prefix_]`: the build saved under the old name stays on the drive until one
  under the new name is downloaded, then `cleanup` lists the old one (idea from Project NOMAD, 2026-12-08).
- `fixed`: `stage.py` downloads the link as is.
- `fetch`: scripted; `files` lists what to fetch (see [Scripted fetchers](#scripted-fetchers) below). This
  covers the Hesperian books, Army and USDA PDFs, pages printed to PDF, gardening guides, USGS topo quads,
  `pmtiles extract` street maps and terrain, Organic Maps and the map viewer's JavaScript.
- `page`: by hand. A person opens the page and saves the files; `steps` (optional) lists each page, what to
  click and the sub-folder. `stage.py guide` walks through them (see [Fetching by hand](#fetching-by-hand)).

## Download and staging

`stage.py` downloads the automatic items of a profile into one **shared download store**, verifies them,
and builds that profile's **staging folder** out of symlinks into the store, with a `CHECKSUMS.sha256`.
Each file is downloaded once, however many profiles use it: after `usb128`, staging `usb64` downloads
nothing new, and `usb256` downloads only what it adds. It never partitions, formats or writes to the USB.

Needs `python3` with the repo's venv active (PyYAML from [requirements.txt](../requirements.txt); set-up in
[README.md](../README.md#quick-start)) and `curl` (`sudo apt install curl`).

```
export INFO_PREPPER_ROOT=/data/emergency-info-build      # any big disk; ~225 GB holds all three profiles

python3 content/stage.py plan --profile usb256       # dry run: names, sizes, free-space check
python3 content/stage.py download --profile usb256   # download into the store, verify, link, checksums
python3 content/stage.py check --profile all         # test every link and page (downloads nothing); writes a report
python3 content/stage.py guide --profile usb256      # the few hand steps: opens each page, picks up the download
python3 content/stage.py manual --profile usb256     # (the same steps as a printed checklist, with done/todo)
python3 content/stage.py download --profile usb128   # reuses the store; downloads only what is new
python3 content/stage.py download --profile all      # refresh every profile in one run; shared files once
python3 content/stage.py index --profile all         # make the PDFs searchable (PDF text ZIMs); after download
python3 content/stage.py usb --profile usb256 --mount /media/$USER/EMERGENCY   # prints the copy commands
python3 content/stage.py cleanup                     # lists store files no profile uses; --delete to remove
```

The build folder (`--root`, else `INFO_PREPPER_ROOT`, else the one `make-stick.py` saved in
`~/.config/emergency-info/config`; every run prints which one it uses and where it came from) holds:

| Path | What it is |
|---|---|
| `downloads/<item-id>/` | The store: the one real copy of every file, one folder per manifest item. |
| `staging/<profile>/info_partition/` | What goes on the USB: relative symlinks into `downloads/` (so `ls -l` shows where each file comes from), plus real files that `download` and `link` write: `CHECKSUMS.sha256`, `PERMISSIONS.txt`, `START-HERE.pdf` (copied from `usb/start-here/`) and `PROFILES.pdf` (from `usb/profiles/`). The rsync source. |
| `work/partial/<item-id>/` | Unfinished downloads (`*.part`). Run `download` again to resume them. |
| `work/store.json` | Resolved URLs, checksums, and a hash cache so re-runs do not re-read 200 GB. |

The links are relative (`../../../../downloads/med-wikimed/wikimed_2026-10.zim`), so the build folder can
be moved or renamed, or mounted somewhere else, without breaking them.

What `download` does:

- **Automatic items** are `latest_rule` type `kiwix` (with a plain file prefix), `fixed` and `fetch`.
  Only `page` items are left for a person. On 2026-12-03 usb64 has 83 automatic items and usb128 and
  usb256 have 84; no profile has a hand item (the Army ATP 4-02.11 first-aid manual became automatic
  when `check` found its public PDF link on 2026-12-03). Until
  2026-12-02 it was 49 automatic and 30 by hand. NPS park maps became automatic on 2026-12-03 (DEV A1):
  11 parks from npmaps.com (an unofficial mirror of the official NPS brochure and topo maps) and nps.gov;
  Paterson Great Falls, NJ Pinelands, Catoctin and Saint Croix Island were dropped (no PDF map found).
- **Already in the store:** a file that is there and passes its check (the published `.sha256` for
  Kiwix files; a cached hash, so this is quick) is not downloaded again.
- **Newest Kiwix build:** it lists the Kiwix folder, takes the newest `<prefix>YYYY-MM[letter].zim`,
  and checks it against the `.sha256` Kiwix publishes. The older build stays in the store, because another
  profile may still link it, until `cleanup` removes it.
- **Fixed links:** saved under the URL's file name (or the `save as` name in `file_name`). There is no
  published checksum, so the first download's checksum is recorded. A link that returns a web page
  instead of a PDF is rejected. `mirror_url` is tried if the main link fails.
- **Resume:** downloads go to `work/partial/` with `curl -C -`, and only move into `downloads/` after
  the checksum passes. Interrupt at any time and run the same command again.
- **Big files in pieces:** a file of 1 GB or more (the big ZIMs) comes over 4 connections at once with
  `aria2c` if it is installed (`sudo apt install aria2`, or `bash setup-dev.sh --with fast --install`);
  `--connections N` changes the number, `--connections 1` always uses curl. aria2c joins the pieces in the
  same `.part` file and notes which pieces landed in `<name>.part.aria2`, so stopping and re-running resumes
  too (`plan` counts only landed pieces). Without aria2c, or if it fails, the file comes over one curl
  connection, keeping the pieces from the start up to the first gap. The checksum check is the same.
- **Links:** at the end it runs `link` (below) for the profile.
- **Free space:** it refuses to start if the build disk lacks room for what is still to download plus
  `--reserve-gb` (default 2 GB). `plan` shows the same check without refusing.
- **Progress:** one line per file (`[n/total]`, size, running total) and curl's (or aria2c's) progress line.
- `--only id1,id2` limits a run to some items (useful for a refresh).
- **Same name, newer file:** a file already in the store is not fetched again, also when its site has a newer one
  or you changed its link or map area in the manifest. `--refresh id1,id2` fetches those items again (DEV
  2026-12-23). The old copy stays in use until the new one is complete, and also if the new download fails.
  Kiwix books and other files with a date in their name do not need it.
- `--profile all` (also for `plan`) refreshes every profile in the manifest in one run: each item is
  looked up and downloaded once even when several profiles use it, then every profile's links and
  `CHECKSUMS.sha256` are rebuilt, and the total is shown per profile.
- **`plan` is optional.** It is exactly `download --dry-run`: it saves nothing that `download` needs, and
  `download` resolves names and sizes and checks free space itself. Run `plan` only to preview sizes first.
- Failed items are listed at the end; the exit code is 1. Run again to retry. If a site keeps refusing
  (some government sites block scripts), the failed file becomes a step in `guide`: it names the page,
  what to click and the exact file name, and moves your browser download into place. A page that `plan`
  could not read becomes a `guide` step too (only `work/store.json` is written), and once its `save_as`
  file is in the store, `plan` and `download` print `NOTE ... already in the store` instead of failing.
  The FAIL line names the HTTP status (403: the site refused this program; 429: too many requests).

Resolving sizes makes one request per file, so `plan` (and the look-up at the start of `download`)
takes about two minutes.

`link --profile P` works offline. For every item of the profile it links the item's current files from
the store into `staging/P/info_partition/<dest>/`: the newest build of a Kiwix item, the named file of a
fixed link, and every file (sub-folders kept) that you saved into a hand-fetched item's
`downloads/<item-id>/` folder. It removes links that point anywhere else (an older build, or an item no
longer in the profile), lists items with nothing in the store yet, and rewrites `CHECKSUMS.sha256`. It
never touches a real file in the staging folder, and warns if one sits where a link should go.

### Scripted fetchers

Items with `latest_rule: {type: fetch, files: [...]}` are fetched by [fetch.py](fetch.py). Each entry in
`files` has one key that names its kind:

| Kind | What it does | Used for |
|---|---|---|
| `get: URL` (`save_as`, `title`) | Downloads a direct link. `title` (also on `print`) is the file's name on the laptop's pages and in the PDF search (DEV A1 2026-12-19). | USDA canning guides, FM 5-424 (archive.org), Rutgers and UMaine PDFs |
| `page: URL`, `pdf: REGEX`, `save_as` | Reads the page and downloads the first link matching `pdf`; if none matches, prints the page to PDF. So a moved PDF is still found, and a page that drops its PDF still gets saved. | PFA guide, TM 9-8000 (everyspec), OG-IFE, CDC Stacks, Dietary Guidelines, UMaine bulletins, neighbor-state charts |
| `print: URL`, `save_as` | Prints a web page to PDF with headless Google Chrome or Chromium (else WeasyPrint). | FDA, CDC and EPA food and water pages, CDC infant formula, Rutgers fact sheets that have no PDF, UConn, UMD |
| `crawl: URL`, `pattern`, `exclude`, `folders`, `into` | Downloads every link on a listing page that matches `pattern` (minus `exclude`). `folders: true` keeps the link's folder as a sub-folder; `into: FOLDER` puts the files in that sub-folder. A linked file the server does not have (404) is skipped with a note, not a failure or `guide` step (Hesperian's page links `en_midw_2026_bm.pdf` and `en_hcwd_2026_bm.pdf`, which do not exist, 2026-12-03). Each link's text, and with `folders` the heading above it, is kept in `work/store.json` (`labels`) and names the PDF and its folder on the pages, in the page's order (DEV A1 2026-12-19). | All Hesperian books (one page lists every chapter PDF); NPS park maps (one folder per park) |
| `npm: NAME@VERSION`, `keep`, `into` | Downloads a pinned npm package, checks it against the registry's published sha512, and unpacks only the `keep` paths. | MapLibre GL JS, pmtiles.js, the Protomaps style |
| `zip: URL`, `strip`, `keep`, `into`, `content_sha256` | Downloads a zip and unpacks it (never outside its folder). `content_sha256` checks the unpacked files (`fetch.tree_sha256`: the sha256 of `find . -type f -printf '%P\n' \| LC_ALL=C sort \| xargs -d '\n' sha256sum` run inside the folder), so an upstream change fails the download instead of changing the maps. Pin GitHub zips to a commit (`archive/<commit>.zip`), never a branch; `tests/test_fetch.py` checks this for the real manifest. | basemaps-assets fonts and sprites (commit 028c18f) |
| `usgs: REGION.geojson` | Asks The National Map's public API for US Topo GeoPDFs, keeps the newest edition of each quad that touches the region. If the API keeps failing (4 tries, once per run), uses USGS's daily list of current quads (`ustopo_current.zip`) instead; the API's reply is saved in `work/usgs/api-reply.txt`. | Camden + Burlington topo quads (1.4 GB), all of NJ (177 quads, 6.9 GB; measured 2026-12-20) |
| `pmtiles: protomaps` or URL, `region`, `maxzoom`, `save_as` | Runs `pmtiles extract` from the newest daily Protomaps build (or a fixed .pmtiles URL such as Mapterhorn terrain). | Northeast z15, US z13/z15, Northeast terrain |
| `organicmaps: [REGEX, ...]` | Downloads the F-Droid Organic Maps APK, reads its map list, and downloads the matching `.mwm` files for the map version that APK expects. | 11 states (23 map files, 2.25 GB on 2026-12-03) |
| `openfda: drug/label`, `save_as` (with `{date}`), `extras` | Reads openFDA's `download.json`, downloads every part of that data set into `work/openfda/<export date>/` (resumes; older exports are deleted after a build), and builds one ZIM with [drug_reference.py](drug_reference.py) (needs `zimwriterfs`). `extras` are pinned JSON files (`url` + `sha256`) for the situation pages. A new export date gives a new ZIM name, so `download` builds it again. | FDA medicine labels (14 parts, 1.8 GB to download on 2026-12-08) |
| `kolibri: CHANNEL_ID`, `keep`, `save_as` (with `{date}`), `name`, `title`, `description`, `use_webm` | Builds a ZIM of only the `keep` topics (title paths like `Math/Algebra 1`) of a Kolibri channel: downloads the channel database into `work/kolibri/`, prunes it with [kolibri_zim.py](kolibri_zim.py) (picked topics, everything under them and the topics above; nothing else, so no dead links) and runs kolibri2zim 1.2.1 in its podman image, pinned by digest (`fetch.KOLIBRI_IMAGE`), through [kolibri2zim_pruned.py](kolibri2zim_pruned.py). Downloads only the picked videos. Needs `podman`. A renamed topic stops the build with the titles that are there. The channel's publish date is in the name, so a new channel version is built again. | Khan Academy household pick on usb512 (19.6 GB, DEV A1 2026-12-10) |
| `openaddresses: [SOURCE, ...]`, `save_as`, `api`, `files` | House numbers for the street map (DEV A1 2026-12-13). Asks OpenAddresses' public list (`batch.openaddresses.io/api/data`, no login) for the newest finished run of each source (`us/nj/statewide`; a name ending in `/`, like `us/pa/`, means every source under it), downloads each run's gzip GeoJSON into `work/openaddresses/` (kept, so a stopped build only fetches what is missing; an older run of the same source is deleted), and builds one folder with [address_index.py](address_index.py): `addresses.pmtiles`, `index.json` and the `a-*.tsv.gz` lookup files. A source with no finished run is left out with a note; an unknown source name fails (a `guide` step that says to try again later). | NJ, PA (64 of 67 counties), NY, ME: 16.1 M addresses, about 0.49 GB to download on 2026-12-10 |
| `wikisource: dumps folder URL` (or API URL), `save_as`, `max_age_days`, `depth`; API only: `max_cats`, `pause` | The category lists for the Browse Wikisource page ([wikisource_browse.py](wikisource_browse.py)): every category below the Wikisource main page's "Explore Wikisource" links (authors and works by era, genre, nationality, subject and type). Default (DEV 2026-12-16): the Wikimedia SQL dumps `categorylinks`, `linktarget` and `page` from the dumps folder (about 320 MB, newest date from its listing, kept in `work/wikisource-dumps/<date>/`), read locally in about 10 minutes, every level unless `depth` is given. Writes `categories.json.gz`; the stored lists are built again once they are `max_age_days` old (default 30), from the kept dumps when no newer ones are out. An `api.php` URL walks the trees with the MediaWiki API instead, one request at a time, `pause` seconds apart (default 1), `depth` levels (default 3), at most `max_cats` categories (default 4000); no browser-like retry (robots.txt keeps crawlers off `/w/`). | `wiki-wikisource-browse`, every profile (dumps of 2026-12-01: 12,054 categories, 313,095 authors and works, 612 s and 0.6 GB memory in the cloud) |

Any entry may also give `open:` and `do:`: the page and the instruction a person gets in `guide` if the
entry fails. Region files are in [regions/](regions/) (US Census cartographic boundaries, public domain,
buffered about 1 km for counties and NJ and 5 km for the Northeast, then simplified). Notes:

- **Checksums:** Kiwix and npm publish checksums and they are checked; pinned zips carry their own `content_sha256`. The other sites publish none, so,
  as for `fixed`, the first download's sha256 is recorded in `work/store.json` and in `CHECKSUMS.sha256`.
- **Tools:** printing pages needs Google Chrome or Chromium (`sudo apt install chromium`, or Chrome
  from google.com) or WeasyPrint (already needed for START-HERE.pdf). Map extracts need the `pmtiles`
  program once: download the Linux x86_64 file from https://github.com/protomaps/go-pmtiles/releases,
  unpack it and put `pmtiles` in `~/.local/bin`. Without it, the map items fail with that instruction.
- **Being a good guest:** every request first uses the honest User-Agent `offline-library-builder/1.0 (personal
  use)` (everyspec.com refuses curl's default one). A site that refuses it (403, 429 or 503; 500 too since
  DEV A1 2026-12-20, nps.gov) is asked once more the way a browser asks (DEV, 2026-12-07): only if its robots.txt allows the page, after a 5-second
  pause, within the per-site limit, with a browser User-Agent (still ending in our name), Accept and
  Referer headers and cookies; a JavaScript check page ("Just a moment...") is read with headless Chrome.
  Nothing logs in, fills a form, answers a CAPTCHA or gets past a paywall. Still refused: that file becomes
  a `guide` step, and the FAIL line says why. A printed page that
  turns out to be a refusal ("Access Denied", a Cloudflare check) is rejected, not saved, when `pdftotext`
  (poppler-utils) is installed. FSIS, CDC Stacks and USU DigitalCommons refused scripts from DEV's home
  connection too (2026-12-03), so those items now use other copies (govinfo.gov, a cdc.gov page, UC ANR).
- **Updates:** a re-run lists the pages again. A new edition (for example Hesperian's `en_wtnd_2026/`) is
  downloaded and linked, the old files stop being linked, and `cleanup` lists them ("not a current file
  of its item"). `store.json` keeps the list of each fetch item's current files (`sets`); files you save
  into an item's folder yourself are always linked.
- Dropped on the way: UMaine #2078 *Home Vegetable Gardening* is only sold as a printed booklet, so it is
  not fetched.

### The Khan Academy pick (`wiki-kids-khan-household`)

Kiwix has only the whole Khan Academy ZIM (180 GB, 2023, on usb1tb). For usb512 DEV picked (A1 2026-12-10)
K-8 math by grade and 2nd/3rd grade reading and grammar; high school algebra 1 to precalculus, statistics,
middle school and high school physics, chemistry, biology and astronomy, US history, US government and world
history; and money skills (financial literacy, personal finance, internet safety, growth mindset, economics and
personal finance). No art history, no college or AP courses. Source: Kolibri's "Khan Academy (English - US
curriculum)" channel (version 5, published 2026-01-23), 4,051 videos (414 hours) and 2,042 exercises, 19.6 GB.
Research with the size of every subject: [docs/khan-trim.md](../docs/khan-trim.md).

- `python3 content/kolibri_zim.py CHANNEL.sqlite3 "Math/Algebra 1" ...` prints the size of a pick (the channel
  database is at `https://studio.learningequality.org/content/databases/<channel id>.sqlite3`, 120 MB).
- Videos go in as Khan's own mp4 files (854x480; DEV A1 2026-12-10: keep MP4), so the build takes about as long as
  the download. They play in browsers (phones on the hotspot, and the booted laptop, whose system now has
  `libavcodec60` for Firefox) and on Android and Mac, and in Kiwix on Windows (DEV checked a video and an exercise there, 2026-12-15); Kiwix on
  Linux probably does not play mp4 **[GUESS]**. `use_webm: true` would re-encode them to WebM (plays everywhere,
  about 10% bigger, 480 wide, roughly 3x real time per process: about 35 CPU hours here **[GUESS]**).
- Exercises run offline in the page (Khan's Perseus player inside the ZIM). Nothing is saved between visits.
- Tested 2026-12-10 in the cloud with small picks (6 to 47 videos, 45 exercises) built from the real channel:
  videos play and exercises work in Chromium, every topic link resolves; the whole pick was not built
  (project rule: no real content downloads in sessions). Tests: `tests/test_kolibri_zim.py`.

### The medicine labels (`med-fda-drug-labels`)

Idea from Project NOMAD's Drug Reference (DEV chose it 2026-12-08). `download` fetches the FDA's drug labels
(openFDA, public domain, about 1.8 GB of zips; they stay in `work/openfda/`, never on the drive) and builds
`01-medical/fda-drug-labels_<date>.zim`, which works in the Kiwix readers and on the laptop:

- **Search by name:** one page per active ingredient or mix of ingredients, over the counter and prescription,
  from the newest label of each, with every brand name it is sold as (so a search for the brand on the box
  finds it). Prescription pages keep the sections a family needs (uses, dose, warnings, side effects,
  interactions, pregnancy, children, overdose), not the clinical studies or chemistry.
- **What is wrong?** 36 situations (burn, fever, diarrhea ...) each list the over-the-counter medicines whose
  label names that use, plus home measures (CDC, NIH) and herbs (NIH NCCIH). The situation list and those
  summaries are Project NOMAD's `collections/` JSON (Apache-2.0) at commit b53d07f, pinned by sha256.
- **Two or more medicines** (DEV asked 2026-12-08): *Compare two medicines* shows two labels side by side, with
  parts that say the same kind of thing on one row (an over-the-counter "Uses" next to a prescription "What it
  is used for"); on a phone the two are stacked. *Check medicines together* takes 2 to 6 medicines and shows,
  for each pair, ingredients they share (taking both can add up to too much) and every sentence in one label's
  warning parts that **names** the other: by ingredient (salt words dropped: "naproxen sodium" is found as
  "naproxen") or by its FDA drug class from the openFDA data ("Vitamin K Antagonist"), plus a few short class
  names labels use (NSAID, MAOI, SSRI, ACE inhibitor, blood thinner; **[GUESS]** list in `CLASS_WORDS`). No
  interaction data is added, and both pages say it is not a complete check and not medical advice: a label that
  warns in general words ("a prescription drug for diabetes") is not matched. Both are pages with one script,
  [drug-pages/medtools.js](drug-pages/medtools.js), that opens the chosen medicine pages in hidden frames and
  reads them (each page carries its parts in `<section data-field>` and its names in `<div id="med">`), so the
  label text is not stored twice. Picker list: `medlist.js` (every medicine with up to 6 brands). Works in
  kiwix-serve and its viewer (tested with Chromium); the Kiwix readers: **[GUESS]**, untested (TODO.md).
- Left out: homeopathic products (labels saying HPUS or homeopathic) and labels without the FDA product type.
- Every page says it is label text, not a doctor's advice.
- Size: 28 MB on DEV's first real build (usb512 image, 2026-12-16), in the manifest; far under the 150-400 MB
  guess, so TODO.md has a check that it holds every medicine **[GUESS: it does]**. Time: unknown
  (**[GUESS: 10-30 minutes]**, mostly reading 1 GB of JSON per part). Not built in the cloud (project rule:
  no real content downloads in sessions); `tests/test_drug_reference.py` builds one from made-up labels.

### Making the PDFs searchable (`index`)

Kiwix ZIMs carry their own search index; loose PDFs do not. After `download`, run:

```
sudo apt install zim-tools tesseract-ocr                 # once: zimwriterfs, zimsearch and OCR
python3 content/stage.py index --profile all             # or usb64 / usb128 / usb256
```

For each category folder (`01-medical`, `02-maps`, `03-repair`, `04-food`) it writes one real file,
`pdf-text-<category>.zim`, into the staging folder (for example `01-medical/pdf-text-medical.zim`) and
then rewrites `CHECKSUMS.sha256`, so the ZIMs go to the drive and are checked like everything else.
Design: [docs/search-recommendation.md](../docs/search-recommendation.md) (approved by DEV 2026-12-04).

- One search entry per PDF page: title (the PDF's own title, or the item name and file name), the
  item, the file's place on the drive and the page number, and the page's text.
- **PDFs inside** (manifest profile `embed_pdfs: true`, on every profile since 2026-12-08): the medical,
  repair and food PDFs are also packed into their ZIM, at `files/<path on the drive>`, a second copy
  (+0.67 GB per profile, counted by `totals.py`). Maps are never embedded. With `embed_pdfs: false` the
  ZIM is text only, as first decided (DEV 2026-12-04).
- **Phase 1:** open the ZIM in a Kiwix reader and search it. With the PDFs inside, the result's "Open the
  PDF" link works in the reader: Kiwix desktop (Windows, Linux) asks "Save or Open file" and Open file shows
  the PDF in the computer's PDF program at page 1 (tested 2026-12-08); Android and Mac: see
  [docs/search-recommendation.md](../docs/search-recommendation.md), "Phase 1". Text only: the result names
  the file and page to open from its folder.
  **Phase 2/3:** the result's "Open the PDF" link opens the real PDF at that page (`/files/...#page=N`),
  from the loose file, not the ZIM.
- **Scanned pages** (pages with no text) are read with `tesseract` OCR and marked as such in the result.
  Without tesseract they are skipped with a note; `--no-ocr` skips OCR on purpose.
- **Maps** (`02-maps`: topo quads, NPS maps) get one entry per file with its name only (for example
  "Medford"), no text and no OCR.
- **Re-runs are quick:** text is cached by file checksum in `work/pdf-text/`, and a category whose PDFs
  did not change keeps its ZIM (`--force` rebuilds). `link` and `download` leave the ZIMs in place,
  but **run `index` again after a download that changed PDFs**, or the ZIMs miss the new files.
- Size: unknown until the first real run; it prints each ZIM's size and the total per profile.
  **[GUESS: 50-150 MB per profile of text, plus the PDFs themselves (0.67 GB) when they are inside.]**
  The PDFs inside are hard links to the download store while the ZIM is built (a copy if the build folder
  spans two disks), so the build needs no extra space beyond the ZIM itself.

### Making the street map searchable (`index`, place names)

The same `index` command also builds the street map's place-name search (content/map_search.py), after
the PDF ZIMs. It reads the names straight out of the `.pmtiles` street map files of the profile, so it
needs no extra download and finds exactly what the map shows: towns and neighbourhoods, hospitals,
clinics, police and fire stations, shops and other named places, parks, lakes and rivers, and street
names. House numbers are not read from the map files (they have none; see "House numbers" below). Output: `02-maps/search/` (real files, in `CHECKSUMS.sha256`):
`index.json`, `s-<letters>.tsv.gz` (names filed by the first letters of each word) and
`k-<kind>.tsv.gz` (every hospital, pharmacy, police station ... for "nearest hospital").

- **Which names:** the file covering the biggest area (the whole US) is read at zoom 13: towns, main
  roads, the better-known places. Smaller files (the Northeast and Southeast zoom 15 street maps) are
  read at their top zoom: every street and named place. On a drive whose whole-US file has zoom 15
  (usb256 and up), every street is read inside the profile's `street_search` regions only (manifest,
  per profile; nested Northeast, then Southeast, then Midwest, then the whole US, DEV 2026-12-08).
- **Re-runs:** skipped in a second when nothing changed: the map files (name, size, time), the regions
  (their contents) and `map_search.py` itself must all match what `02-maps/search/index.json` was built
  from. Each map file's names are also kept in `<root>/work/map-search/<profile>/` once read, so when only
  one map file changed (a new download), or a run was stopped (Ctrl+C, power cut), the next run reads only
  the files not done yet. `--force` reads everything again; `--no-maps` skips the map part. `--jobs` map
  tiles are read in that many processes at once.
- **Size and time:** unknown until the first real run; it prints the number of names, files and MB.
  **[GUESS: 50-300 MB of search files per profile; 15-60 minutes on usb64/usb128, longer on usb256 and up
  (Southeast street names from the zoom 15 US file), several hours on usb1tb (every US street).]**
- The page (02-maps/viewer/, from `content/map-viewer/`) reads these files in the browser; nothing runs
  on the server. Typing a kind ("hospital", "pharmacy", "gas") lists the nearest ones to the middle of
  the map; anything else is matched against names (and the nearest town), "hwy", "st", "ave" and other
  short forms included.
- **Addresses** (DEV 2026-12-10): with commas, the page reads `123 Main St, Camden, NJ` (or
  `123, Main St, Camden, NJ`), `Main St, Camden, NJ` and `Camden, NJ`. The state may be two
  letters or the full name, a ZIP code after it is ignored, and the comma before the state may be left out.
  Every row carries a state (seventh column, index format 2): a town's comes from the Census state outlines
  in `content/regions/states.geojson` (cb_2023 20m, simplified to about 1 km), every other row takes its
  nearest town's. A street is matched near the town's middle (within 15 km of a city, 10 km of a town, 6 km
  of a village, 5 km otherwise **[GUESS]**) or when its nearest town has that name. A missing street shows
  the town, a missing town shows the street anywhere in the state, each with a note. House numbers: see
  the next section; where a drive has none for the state (usb64, or a state not yet added), the pin goes
  on the street with a note ("look along that street for number 12").
- **Portugal** (DEV A1 2026-12-16): Portuguese towns carry `PT` (Portugal's outline is in `states.geojson`
  too), so `Rua Augusta, Lisboa, Portugal` and `..., PT` work; an address starting with a Portuguese street
  type (Rua, Avenida, Largo, Travessa, ...) may have its number after the street (`Rua Augusta 12, Lisboa`,
  `Rua Augusta, 12, Lisboa`). The linking words da, das, do, dos and de may be left out or typed
  (`Rua das Flores` finds INE's `R FLORES`). Towns, regions and countries with an English name of their own
  in OpenStreetMap are found by it too (`Lisbon`).

### House numbers (`map-house-numbers`, usb128 and up)

DEV A1 2026-12-10 ("search plus numbers drawn on the map, NJ, PA, NY and ME first, on usb128 and larger") and
A1 2026-12-13 ("OpenAddresses and the plan as written"); CT, DE, MD, MA, NH and VT added 2026-12-15 (DEV). The street map
files (Protomaps / OpenStreetMap) have no house numbers, so they come from [OpenAddresses](https://openaddresses.io):
the state and county address lists (NJ Office of GIS, NYS GIS, Maine E911, 64 of the 67 Pennsylvania counties
plus Allentown, no Jefferson or Schuylkill county file; the CT, MD, MA, NH and VT statewide files; Delaware's
three counties, because OpenAddresses' Delaware statewide run of 2026-12-11 has no house numbers in it), and
Portugal's whole-country list (`pt/countrywide`, INE, CC BY 4.0, state `PT`; DEV A1 2026-12-16): its street
names are all capitals with short forms and often without the linking words ("R DR MANUEL LOUZADA" becomes
"Rua Doutor Manuel Louzada"; `clean_street_pt`), and about a third of its rows have no number.
A source whose file has no usable address is logged as a WARNING and its state stays out of `index.json`,
so the page says that state's numbers are not on the drive. The `openaddresses` fetch kind downloads them (`download`, not
`index`) and [address_index.py](address_index.py) builds `02-maps/house-numbers/`:

- `addresses.pmtiles`: zoom 16 vector tiles, layer `addresses`, one point per house with its number. The
  map page draws the numbers from zoom 17 on, in Street, Terrain and Night, under the street and place names.
- `a-<state>-<letters>.tsv.gz`: one line per street in one town (street written out, "N MAIN ST" becomes
  "North Main Street"; city; state; every number with its point), filed by the state and the first letters of
  the street's first real word. `12 Main St, Camden, NJ` puts the pin on number 12 of the Main Street in
  (or near) Camden. A number missing from the list gets the nearest listed number on the same side of
  the street, with a note; a street missing from the list falls back to the street search with a note.
- `index.json`: the states, the files and the sources. `stage.py link` writes its path into `maps.json`
  (`addresses`), so the page finds it.

Sources other than OpenAddresses were compared on 2026-12-10: the US DOT National Address Database (public
domain, but one 8.5 GB Deflate64 zip for the whole US, and Pennsylvania only through Montgomery County) and
OpenStreetMap house numbers (patchy in all four states). Real size 0.25 GB for NJ, PA, NY and ME (DEV's build,
2026-12-15, 16.0 M addresses); with the six new states (8.5 M more addresses) about 0.39 GB **[GUESS: same
bytes per address]**, and 0.28 GB more to download. **[GUESS: about 12 minutes to build on a 4-core PC, from a
made-up test of 1 million addresses in 28 s.]**
Licences: Maine E911 says "no restrictions"; CT and MA are public domain; NJ, NY, DE, MD, NH, VT and most PA
counties give none (public government data), so the item is `ambiguous` and listed in PERMISSIONS.txt. More
states later: add their sources to the item. `download` builds the folder again when the list of sources
changes (for a new run of the same sources, use `download --refresh map-house-numbers`).

### Browse Wikisource (`wiki-wikisource-browse`, every profile)

The Kiwix Wikisource ZIM leaves out Wikisource's Category: and Wikisource: pages, so the "Explore Wikisource"
links on its main page are plain text there (DEV A1 2026-12-10: build our own page, later). `download` reads
the category lists (fetch kind `wikisource` above) into `05-wikipedia/wikisource-browse/categories.json.gz`.
`index` (step 3 of 4, after the street map search) lists the pages of the profile's Wikisource ZIM with
`zimdump list` (zim-tools) and writes `browse.json` beside it with only the authors and works that are in
that ZIM, and only categories that still hold one; it prints how many of each were kept, and skips the work
when the ZIM and the download are unchanged. The lists are too big for a phone in one file (72 MB from the
2026-12-01 dumps), so `browse.json` holds only the category names with their counts, and each category's
authors and works sit in one of 64 files `browse-00.json` ... `browse-63.json` (picked by a CRC-32 of the name). On the laptop, `wikisource.html` (written at boot by
`build_pages.py`, linked right under Wikisource on the Wikipedia page, only once `index` has run) reads
`browse.json`, loads one `browse-NN.json` per category opened, and opens each author or work in the Kiwix
book. Its filter box looks through the category names; a title search goes to the Kiwix book's own search.
**[GUESS: the Kiwix ZIM keeps Author: pages under their own titles (`Author:Mark_Twain`); `index` counts how
many match, so a 0 shows at once if not.]**

### The street map page (`link`)

`link` copies the page from `content/map-viewer/` (index.html, map.js, map.css, search.js) into
`02-maps/viewer/` as real files, beside the MapLibre, pmtiles.js, Protomaps style, font and icon files
of the `map-viewer-files` item, and writes `02-maps/viewer/maps.json`: the profile's `.pmtiles` files and
the start view (manifest `map_page: start:`, the household's area **[GUESS: centre and zoom]**) and the region
buttons beside the search box (`map_page: jump:`, "US" and "Portugal", DEV A1 2026-12-16). With no
map file, or before the `map-viewer-files` item is downloaded (a warning), the page is left out, so the
home page does not link a map that cannot show anything. The page
combines the files: the one covering the biggest area is the base, smaller files with at least as many zoom
levels add street detail where they cover (Portugal, outside the US, at the same zoom 15 as the whole-US file);
the raster files (Mapterhorn terrain, one per region) give the "Terrain" background (height
colors and hill shading). Buttons under the zoom buttons pick the background: Street (the default), Terrain
and Night (dark colors). The page has the other pages' top bar, Day / Night and Text size: it links
`/pages.css` and `/map-bar.js`, which the laptop's page builder writes at every boot (without them, a plain Home
link). It works in
Phase 2 and 3 only (it needs the laptop's web server; opened straight from the drive it says so).

### Checking the links (`check`)

Websites move files, so before a big download (or when `guide` shows a page with nothing to download)
run:

```
python3 content/stage.py check --profile all            # or usb64 / usb128 / usb256; --only id1,id2 for a few
```

It downloads nothing. For every non-Kiwix item it works out the files the way `download` would, then
reads the first 4 KB of each one: the HTTP status after redirects, and whether a `.pdf` really starts
with `%PDF` (not a web page). Pages that `download` prints to PDF are printed to a temporary file with
Chrome, and refusal pages are caught. A fixed link that fails is retried on its `mirror_url`. Hand steps
are checked for a PDF link (matching the step's `pdf` regex, if it has one). Sources with many files
(Hesperian, USGS quads) are sampled, 3 files each (`--sample N`, or `--every-file`). Kiwix items are
skipped unless `--include-kiwix` (`plan` checks those). Each line is `ok` or `!!` with the reason, and
the report goes to `<root>/work/check-<profile>.md`, with a Problems table first: paste that into the
project thread so the source can be fixed. Exit code 1 if there are problems. A file that a listing page
links but its server lacks (404) is listed apart, under "Dead links on the source sites", and is not a
problem: there is nothing to fetch. Took about 5 minutes for
all profiles when it checked one item at a time; see "Running several at once" below. Results from the cloud differ from a home connection: GitHub and some government sites
refuse cloud servers but answered DEV's home run (2026-12-03), so trust a home run over a cloud one.

### Running several at once (`--jobs`)

`plan`, `download` and `check` look up (or check) several items at a time, and `download` also downloads
several files at a time: by default every processor core the computer reports (`nproc` shows them; 8 cores
gives 8; half before 2026-12-13), at least 1; `--jobs N` changes that and
`--jobs 1` goes back to one at a time. Two caps always hold, whatever `--jobs` says: at most 2 requests to
any one site at once (so small servers are not hammered), and at most 2 Chrome copies printing at once (each
takes a lot of memory; each gets its own throw-away profile folder, never your own Chrome profile). Many
Kiwix items share one folder listing on download.kiwix.org, which is now read once per run. In `check`,
each item's lines are printed together when it finishes (so items can appear out of order on screen), and
the report keeps manifest order. `download` fetches up to `--jobs` files at once (DEV 2026-12-13), within
the same 2-per-site cap; a big file split over 4 connections (aria2c) has its site to itself while it runs.
With more than one at once there are no progress bars: each file gets a "started" line, and a block with its
result ("[3/40 done] ...", checksum, any failure) when it is done; failures are listed at the end in manifest
order. Checksums of finished files are worked out while other files still download. **[GUESS]** `check --profile all` should take 1 to 2 minutes instead of 5;
not yet timed on a home connection.

### Fetching by hand

Only `page` items, and automatic files whose site refused the script, need a person.

```
python3 content/stage.py manual --profile usb128   # numbered checklist: page, what to click, exact folder, done/todo
python3 content/stage.py guide --profile usb128    # does it with you, one step at a time
```

`manual` and `guide` create each step's folder before they show it, so you can save straight into it.
A step that needs one named file (`name:` line) takes a file saved straight into that folder under any
name (the browser's own name, say): `guide` renames it when you press Enter, and `manual`, `guide` and `link`
rename one saved earlier when it is the only such file for the only open step of that folder (otherwise they
print a NOTE and you rename it yourself).
`guide` prints each step, opens the page in your browser (`--no-open` to only print the link), and waits.
Download what the step says, then press Enter: new files in your Downloads folder (`xdg-user-dir
DOWNLOAD`, else `~/Downloads`; `--downloads DIR` to change) are moved into the right store folder.
Files that were there before the step started are never touched, unfinished downloads (`.crdownload`,
`.part`) are waited for, a step that wants `*.pdf` ignores other files, and a step with a fixed file name
renames the download and refuses a web page saved as `.pdf`. `s` skips a step, `q` stops; run it again
later and finished steps are skipped. At the end it runs `link`. You can also save files straight into
the folder a step names and run `link` yourself.

To get a newer version of a hand-fetched file, run `guide --profile usb128 --refresh ITEM[,ITEM...]`: it shows
those items' steps again even though they have files. The new download is compared byte for byte with the
file you have: the same file is not kept twice (the new copy is deleted), a different one takes the old one's
place and the old one is moved to `<root>/work/replaced/`, which never goes on a drive (delete it when you are
happy). A newer file saved next to the old one under another name is picked up the same way. This works for
automatic items too (`download` never fetches a file it already has, so a newer version under the same name
comes this way): one step per item, named after its file when it has one.

Any way of saving works: into your Downloads folder, or straight into the `save:` folder, under any name,
saving over the old file, or as the browser's numbered copy (`name (1).pdf`, Firefox `name(1).pdf`). A
numbered copy next to the file it copies is put in that file's place (compared byte for byte) by `guide`,
`manual` and `link`. Numbers of four digits, such as a year in `(2002)`, are not taken for copies.

### Cleaning up the store

`cleanup` lists the store files that no profile uses any more: older Kiwix builds, items dropped from
every profile, and folders of items no longer in the manifest. A file that a staging folder still links
is kept and named, with the `link` command that drops the link. Nothing is deleted unless you run
`cleanup --delete` and type `DELETE` when asked.

### Moving an old staging folder into the store

A staging folder made by the earlier `stage.py` (one folder with `info_partition/` full of real files and
`work/state.json`) can be moved into the store without downloading anything again:

```
python3 content/stage.py migrate --from ~/info-staging          # dry run: lists every move
python3 content/stage.py migrate --from ~/info-staging --yes    # do it
python3 content/stage.py link --profile usb128                  # or download, to also fetch what is new
```

- Each file is matched to its manifest item: from the old `work/state.json`, else by folder and file name
  (Kiwix prefix or fixed file name), else, for hand-fetched files, by the item whose folder holds it.
- Files are **moved** (renamed on the same disk), never copied, so it needs no extra space and leaves no
  second copy. The build folder must be on the same disk as the old staging folder; a file on another
  disk is left where it is. The build folder may also be the old staging folder itself.
- Before each move it re-reads the file and checks it against the old `CHECKSUMS.sha256` (or the
  published Kiwix checksum recorded in `state.json`). A file that does not match is left where it is.
- Unfinished downloads in the old `work/partial/` move to the new `work/partial/<item-id>/`.
- Files it cannot place are left and listed with the reason: names no manifest item uses (such as
  `START-HERE.pdf`, which `link` puts in each staging folder by itself), files in a folder that two hand-fetched items share
  (move those into the right `downloads/<item-id>/` yourself), and files already in the store.
- It is safe to run again: moved files are gone from the old folder, so a second run moves only what is
  left. When the list of left files holds nothing you need, delete the old folder yourself.

### Copying to the USB

The `usb` command checks that the mount is exFAT and labelled `EMERGENCY`, compares sizes, and prints
these commands for you to run (it runs none of them):

```
rsync -rtvnL --delete --modify-window=1 <root>/staging/<profile>/info_partition/ /media/<user>/EMERGENCY/   # preview
rsync -rtvL  --delete --modify-window=1 <root>/staging/<profile>/info_partition/ /media/<user>/EMERGENCY/
python3 content/stage.py verify /media/<user>/EMERGENCY     # or: sha256sum -c CHECKSUMS.sha256
python3 usb/self_test.py --staging <root>/staging/<profile> /media/<user>/EMERGENCY   # full self-test
sync && umount /media/<user>/EMERGENCY
```

`-L` (`--copy-links`) copies the file each link points to, so the drive gets real files (exFAT cannot store
symlinks). `-rt` instead of `-a` because exFAT has no owners or permissions; `--modify-window=1` because
exFAT stores times to 2 seconds. `checksums` and `link` warn about broken links and file names exFAT cannot
store. `verify` and the self-test follow the links when they read a staging folder.

USB layout, made by [usb/make-usb.sh](../usb/README.md): GPT; partition 1 exFAT, GPT name
`info_partition`, drive label `EMERGENCY`, filling the drive except the tail; the tail (the last 32 GB, or 8 GB on a
"64 GB" drive) stays unallocated for Phase 2.

### Tests

`python3 -m unittest discover -s tests -v` runs offline tests against a tiny fake manifest and a local
web server (newest-build pick, resume, checksum mismatch, web page instead of PDF, free-space refusal,
manual items, shared store reused by a second profile, relative links, `rsync -L` copy, `cleanup` with
and without confirmation, `migrate` dry run, move, re-run, damaged and ambiguous files).
`tests/test_fetch.py` covers every fetcher kind with fake sites and fake tools (a fake Chrome, a fake
`pmtiles`, a fake F-Droid, npm registry and USGS API), new editions, failed entries turning into guide
steps, and the guide's pickup from a Downloads folder. `tests/test_pdf_index.py` builds PDF text ZIMs
from PDFs it makes itself (a page found by a word on it, maps by name only, OCR of a scanned page, quick
re-runs, checksums). CI runs them on every pull request.

## Profiles and totals

Each profile sets `reserved_tail_gb`, the space left unallocated at the end of the USB for Phase 2:
32 GB on usb128 and usb256, 8 GB on usb64 (DEV, 2026-12-02), 64 GB on usb512 and usb1tb (2026-12-06,
**[GUESS: 64]**). `usb/make-usb.sh` picks the tail from the drive size (under 115 GB gets 8 GB, 400 GB and
up gets 64 GB), and `totals.py` fails if a profile disagrees with that rule or if
`info_partition_gb + reserved_tail_gb` is not `usb_gb`. Usable space allows about 3% for exFAT and label
rounding **[GUESS]**.

| | usb64 | usb128 | usb256 |
|---|---|---|---|
| USB | 64 GB | 128 GB | 256 GB |
| Phase 2 tail | 8 GB | 32 GB | 32 GB |
| info_partition | 56 GB | 96 GB | 224 GB |
| Usable (about) | 54 GB | 93 GB | 219 GB |
| Wikipedia | Simple English with pictures only (3.1 GB) | English top 1 million, no pictures (23.3 GB) | Full English with pictures (127.4 GB) |
| Street map, whole US | zoom 0-13 (~4.5 GB) | zoom 0-13 (~4.5 GB) | zoom 0-15 (~18 GB) |
| Street map, full detail | Northeast zoom 15 (~3 GB) | Northeast + Southeast zoom 15 (~3 + ~4.5 GB) | in the whole-US file |
| Portugal (mainland, Madeira, Azores) | zoom 15 + terrain (~0.85 GB) | zoom 15 + terrain + house numbers | zoom 15 + terrain + house numbers |
| Every street searchable | Northeast, Portugal | Northeast, Southeast, Portugal | Northeast, Southeast, Portugal |
| Topo PDFs | Camden + Burlington counties (1.4 GB) | Camden + Burlington counties (1.4 GB) | All of New Jersey (6.9 GB) |
| Full English Wiktionary | no | no | no (dropped for headroom, DEV 2026-12-02) |

**usb512** (512 GB stick, DEV 2026-12-06): 64 GB tail, 448 GB info_partition, about 438 GB usable. Everything
on usb256, plus full English Wiktionary (14.8 GB), Wikiquote and Wikispecies with pictures
(6.7 GB), 25 Project Gutenberg classes (agriculture, technology, medicine, science, military, naval,
geography and recreation, education, children's fiction; since 2026-12-23 also music, American literature,
literature in general, German/Scandinavian, Slavic, Greek and Latin, Oriental, Indo-Iranian, East Asian/African and
Celtic literature, and the language classes PM, PE, PC, PF, PD and P; 71.4 GB), 12 more Stack Exchange sites (6.2 GB),
a Kiwix kids pack (TED kids, PhET, LibreTexts K-12, Vikidia, Prunelle; 5.0 GB; TED-Ed and Book Dash moved to
usb1tb to make room for Khan, DEV A1 (c) 2026-12-10), a Khan Academy household pick (19.2 GB, measured 2026-12-20, see
"The Khan Academy pick") and WikiHow (51.3 GB, last built March 2023, from the Kiwix archive). `mdwiki_en_all` was skipped. Research and
sizes: project files `research/usb512-sources.md`. Urban Prepper and S2 Underground videos (7.7 GB, copyrighted, in
PERMISSIONS.txt) were added on usb512 and usb1tb only (DEV A1, 2026-12-06). Total **368.9 GB, 69.1 GB (16%) free** for growth (real map sizes 2026-12-15; real Khan Academy, NJ topo, Portugal and small-item sizes 2026-12-20).

**usb1tb** ("1 TB" stick, 1000 GB, DEV A1 2026-12-06): 64 GB tail, 936 GB info_partition, about 917 GB
usable. Everything on usb512, plus all other Project Gutenberg classes (11 more, 101.8 GB; all 36 classes
together), the Khan Academy ZIM (180.0 GB, 2023 build), Crash Course videos (24.8 GB), 8 LibreTexts college
textbooks (biology, chemistry, physics, math, statistics, engineering, geology, workforce; 8.4 GB), Wikibooks (4.7 GB), Army Publishing Directorate (8.2 GB) and
Learning Self-Reliance video (4.0 GB). 181 items, **699.8 GB, 217.2 GB (24%) free** (real map sizes 2026-12-15; real Portugal and other sizes 2026-12-20). Research: project files
`research/usb1tb-sources.md`.

usb64 is usb128 without the English top 1 million Wikipedia: every medical, map, repair and food item
(must-haves and nice-to-haves), plus Simple English Wikipedia and Wiktionary, Wikivoyage and Wikisource
(the no-pictures build; usb128 and up have Wikisource with pictures, DEV A1 2026-12-10).
Nothing else was dropped.

Output of `totals.py` (GB):

| Category | usb64 total | usb128 must | usb128 nice | **usb128 total** | usb256 must | usb256 nice | **usb256 total** |
|---|---:|---:|---:|---:|---:|---:|---:|
| Apps (Kiwix readers) | **0.4** | 0.4 | 0.0 | **0.4** | 0.4 | 0.0 | **0.4** |
| Medical | **6.5** | 4.4 | 2.1 | **6.5** | 4.4 | 2.1 | **6.5** |
| Maps | **9.8** | 8.4 | 6.3 | **14.7** | 0.7 | 26.9 | **27.7** |
| Repair | **12.5** | 7.7 | 4.8 | **12.5** | 7.7 | 4.8 | **12.5** |
| Food | **5.2** | 0.6 | 4.6 | **5.2** | 0.6 | 4.6 | **5.2** |
| Wikipedia | **8.2** | 23.3 | 9.8 | **33.1** | 127.4 | 9.8 | **137.2** |
| PDF text ZIMs (search, PDFs inside, estimate) | **0.8** | | | **0.8** | | | **0.8** |
| **Total** | **43.5** | 44.9 | 27.6 | **73.3** | 141.3 | 48.3 | **190.4** |
| **Free of usable** | **10.5 (19%)** | | | **19.7 (21%)** | | | **28.6 (13%)** |

Map sizes are real since 2026-12-15 (measured in DEV's build folder; Portugal's since 2026-12-20), except the
Southeast street map.

(Updated 2026-12-23, DEV: 16 more Project Gutenberg classes on usb512 (M, PS, PT, PG, PA, PN, PJ, PK, PL, PB, PM,
PE, PC, PF, PD, P; +21.1 GB). usb512 is now 368.9 GB (16% free) and its free-space line is 15%, not 20%; the other
profiles are unchanged.)

(Updated 2026-12-20, DEV's workstation: the real store sizes of 30 items that were guesses (Hesperian books,
Portugal street map 588 MB and terrain 252 MB, house numbers 414 MB, phrasebooks, UMaine prints, police
checklists and the other small PDFs) are in the manifest. Wikisource browse is 86 MB with its browse files. Still
guessed: the Southeast street map (not downloaded). usb64 is now 43.1 GB (20% free), usb128 72.9 GB
(22%), usb256 189.0 GB (14%), usb512 347.9 GB (21%), usb1tb 699.8 GB (24%).)

(Updated 2026-12-20, DEV's workstation: the Khan Academy household pick is 19.2 GB (18,301 MiB), not the
19.6 GB guessed (-0.4 GB on usb512, so WikiHow stays). The New Jersey topo folder held 26 older quad editions
(0.95 GB) that are never copied to a drive; the 177 current quads are 6.9 GB, not 7.9 GB (-1.0 GB on usb256 and
up). The quads really are about twice USGS's listed size (39 MB each on average). usb256 is now 189.1 GB (14%
free), usb512 348.1 GB (21%), usb1tb 699.9 GB (24%); usb64 and usb128 unchanged.)

(Updated 2026-12-16, DEV: the medicine labels book is 28 MB on DEV's first real build, not the 300 MB guessed:
-0.27 GB on every profile. usb64 is now 43.2 GB (20% free), usb128 73.0 GB (21%), usb256 190.1 GB (13%), usb512
349.4 GB (20%), usb1tb 700.9 GB (24%).)

(Updated 2026-12-16, DEV A1: Portugal is a second region on every profile, for an English-speaking household:
street map (zoom 15) and terrain for the mainland, Madeira and the Azores (about 0.6 + 0.25 GB **[GUESS]**),
the UK government's travel advice for Portugal as a PDF, and Portugal's house numbers on usb128 and up
(+0.06 GB **[GUESS]**). usb64 is now 43.5 GB (19% free), usb128 73.3 GB (21%), usb256 190.4 GB (13%), usb512
349.7 GB (20%), usb1tb 701.2 GB (24%).)

(Updated 2026-12-13, DEV: Simple English Wikipedia (`wiki-simple-maxi`, 3.1 GB) is on usb64 only now; the
bigger drives already have the regular English Wikipedia. usb128 is now 72.1 GB (22% free), usb256 184.7 GB
(16% free), usb512 344.1 GB (21% free), usb1tb 695.5 GB (24% free).)

(Updated 2026-12-10, DEV A1: MDWiki (`med-mdwiki`, 2.3 GB) was dropped from every profile. 98% of its articles
are also in WikiMed, which is newer; comparison in project files `research/mdwiki-vs-wikimed.md`. usb512 is now
347.2 GB (21% free), usb1tb 698.7 GB (24% free).)

(Updated 2026-12-10, DEV A1 and A1 (c): a Khan Academy household pick (19.6 GB, built from the Kolibri channel)
on usb512; TED-Ed (6.4 GB) and Book Dash (11.7 GB) are on usb1tb only now. usb512 is now 349.5 GB (20% free),
usb1tb unchanged.)

(Updated 2026-12-10, DEV A1: Wikisource with pictures (`wiki-wikisource-maxi`, 8.6 GB) replaces the
no-pictures build (3.9 GB) on usb128, usb256 and usb512, +4.7 GB each; usb64 keeps no pictures, because
the picture build would take it under 10% free. Wikiversity (2.1 GB) was dropped from usb512 and usb1tb, and 8 LibreTexts college textbook ZIMs (8.4 GB)
were added to usb1tb (DEV A1 (b): Wikiversity was thin). usb512 is now 348.0 GB (21% free), usb1tb 701.0 GB
(24% free).)

(Updated 2026-12-09, DEV A3: the Organic Maps Android installer and the 10 state map files (`02-maps/phone/`,
2.3 GB) were dropped from every profile, because the app cannot load map files from the stick; phones download
the states inside Organic Maps during their setup step ([docs/mobile-direct.md](../docs/mobile-direct.md)).
usb512 is now 345.4 GB (21% free), usb1tb 694.7 GB (24% free).)

(Updated 2026-12-08, PDFs inside the PDF text ZIMs (`embed_pdfs`): the 0.67 GB of medical, repair and food
PDFs are counted a second time on every profile; the "PDF text" row is now 0.8 GB. usb512 is now 347.7 GB
(21% free), usb1tb 697.0 GB (24% free).)

(Updated 2026-12-08: the totals now count the four PDF text ZIMs made by `stage.py index`, estimated at
0.17 GB on every profile (a quarter of the 0.67 GB of medical, repair and food PDFs, plus 1 MB for maps).
usb512 is now 347.0 GB (21% free), usb1tb 696.3 GB (24% free).)

(Updated 2026-12-08, ideas from Project NOMAD (DEV chose them): the FDA medicine labels ZIM (**[GUESS: 0.3 GB]**,
built from the openFDA download, see "The medicine labels" below), LibrePathology (0.08 GB) and Hundred Rabbits
(0.18 GB) on every profile, about 0.56 GB each. usb512 is now 346.9 GB (21% free), usb1tb 696.1 GB (24% free).)

(Updated 2026-12-08, street map page: usb128 gains the Southeast zoom 15 street map (~4.5 GB, a guess);
usb256 and up drop the Northeast zoom 15 file (~3 GB), which the whole-US zoom 15 file already holds. The
map search files (`02-maps/search/`, made by `index`) are not in these totals **[GUESS: 50-300 MB]**.)

(Updated 2026-12-06: the 18 gap items of project files `research/gap-sources.md` (DEV A1 (b): first aid,
signaling and survival, emergency radio, home security, foraging, small livestock, phrasebooks) add about
0.15 GB to every profile.)

(Updated 2026-12-03: topo quad and Organic Maps sizes are now real, from the USGS API and the Organic
Maps map list; the TED item was split into pregnancy and women's health, 279 MB; NPS park maps are 11
parks, about 0.12 GB.)

(On usb256 the bigger US street map and all-NJ topo set are nice-to-haves that replace must-have items,
which is why maps "must" looks smaller there.)

### Fit check

- **usb64 fits**: 42.6 GB of about 54 GB leaves about 11.4 GB (21%), above the 10% the self-test wants.
  Only 1.7 GB of the sizes are still estimates (the map sizes are real since 2026-12-15). Many "64 GB" sticks
  hold only about 62 GB **[GUESS]**; that gives about 52 GB usable and still about 10% free. If real sizes
  push it under 10%, drop nice-to-haves from the bottom of the priority list first: Wikisource (3.9 GB),
  then Wikivoyage (1.1 GB).
- **Why Simple English, not a small regular-English Wikipedia, on usb64** (DEV chose Simple English,
  2026-12-02). Kiwix has no "top 100,000" build; the closest are `wikipedia_en_top` (the best 50,000
  articles: 7.0 GB with pictures, 2.7 GB without) and `wikipedia_en_top1m_mini` (intros only of 1 million
  articles, 5.2 GB). Simple English (`wikipedia_en-simple_all_maxi`, 3.1 GB with pictures) covers far more
  topics (about 270,000 articles **[GUESS]**) in plain, easy words, which suits a family and children.
  Regular English goes deeper on fewer topics, and the deep medical articles are already on every drive
  as WikiMed. Sizes are from download.kiwix.org on 2026-12-02 (2026-09 builds).
- **usb128 fits easily**: 72.4 GB of about 93 GB, with every must-have and nice-to-have, leaves about
  20.6 GB (22%) for refreshes, START-HERE.pdf and the home pages. Sizes still estimated: 6.6 GB (mostly
  the Southeast street map, 4.5 GB **[GUESS]**, and the house numbers of the six states added 2026-12-15).
- **usb256 fits**: 189.5 GB of about 219 GB leaves about 29.5 GB (13%), above the 10% headroom the
  Wikipedia research suggested (real map sizes, 2026-12-15, took 4.1 GB more than the guesses). The full English Wiktionary (14.8 GB) was dropped to get there (DEV,
  2026-12-02). The full English Wikipedia grows about 4 to 8 GB a year **[GUESS]**; 2.1 GB of the sizes
  are still estimates.
- **usb512 fits** with 15.8% free (368.9 of 438 GB), 15.3% with the 2.2 GB held for the whole-US house numbers
  (DEV 2026-12-23; `tests/test_totals.py` keeps it at 15% or more with that held). WikiHow is the first to drop if it runs short.
- **usb1tb fits** with 24% free (`tests/test_totals.py` keeps it at 20% or more). The Khan Academy ZIM is
  the first to drop if it runs short.
- The **large optional items** from the 2026-12-02 research are no longer in "no profile": Electronics Q&A,
  Gutenberg Agriculture and the full English Wiktionary are on usb512 and usb1tb; Army Publishing
  Directorate, Learning Self-Reliance video and Wikibooks are on usb1tb.
  Add one by hand only after the real sizes are known, and keep 10% free.

Staging these on the workstation needs about 195 GB for the 256 GB profile. With the shared store, all
three profiles together need little more, because usb64 and usb128 share almost everything with usb256
(the usb128-only items, mainly the 23.3 GB English top 1 million Wikipedia and the smaller maps, add about
29 GB by the manifest sizes), so the README's ~300 GB free-space requirement still holds.

## Kiwix readers (00-apps)

ZIM files need a Kiwix reader, and a laptop in a disaster may not have one. `00-apps/` holds the
Windows (portable zip), Mac (dmg), Linux (AppImage) and Android (APK) readers, about 0.4 GB together
(DEV, 2026-12-02). They use Kiwix's stable "latest" links, so a fresh staging folder always gets the
newest version. `stage.py` keeps a file that is already in the store, so to update a reader, delete it
from `downloads/<item-id>/` and run `download` again. Kiwix publishes only `.md5` files for these, so they are
not checked against a published sha256 (they still go into `CHECKSUMS.sha256` after download).

## PDFs and Kiwix

Kiwix (`kiwix-serve`) only serves ZIM files. **It does not serve loose PDFs.** Every item with
`viewer: pdf-shelf` (Hesperian books, Army manuals, FEMA, USDA canning PDFs, gardening guides, USGS topo
quads, NPS park maps; about 2 GB on usb128, 8 GB on usb256) needs another way in:

- **Phase 1:** open the PDF from the folder in any browser or PDF viewer. Nothing extra needed.
- **Phase 2 and 3:** the home page needs a simple static "PDF shelf" page, one section per folder,
  served by the same small web server that serves the map page (which needs HTTP Range support, so not
  Python's `http.server`).
- **Search:** `stage.py index` puts the PDFs' text into one small ZIM per category, so Kiwix can search
  them (see [Making the PDFs searchable](#making-the-pdfs-searchable-index)).

Street maps (`viewer: map-page`) also need that web server, so they work only in Phase 2 and 3: the map
page has its own place-name search (see [the street map page](#the-street-map-page-link)). Organic Maps
on the family phones (installed with its states during the phone setup step, not from the drive) covers directions.

## Region choices applied

- Street maps at full detail for NJ, PA, NY, DE, MD, CT, NH, MA, VT, ME (plus Rhode Island, which sits
  inside the area). Whole US at lower detail. Then, as drives get bigger (DEV 2026-12-08): the Southeast
  (VA, WV, NC, SC, GA, FL, KY, TN, AL, MS) at full detail on usb128, the whole US at full detail on usb256
  and up; every street searchable in the Northeast (usb64), plus the Southeast (usb128, usb256), plus the
  Midwest (usb512), then the whole US (usb1tb). Region picks confirmed by DEV 2026-12-08.
- Topo PDFs for Camden and Burlington counties (all of New Jersey on usb256).
- Gardening: Rutgers (New Jersey) is the main guide; University of Maine Extension for the Franklin
  County area is the secondary guide; neighbor-state planting charts are included.

## License notes

- Everything is for one household's private use. Share-alike and credit terms only matter if the drive
  is ever redistributed.
- DEV, 2026-12-06: copyrighted and unclear-licence items are downloaded too (personal and educational use,
  not distributed; legality is the builder's responsibility). Each has `license_status` (not `free`) and
  may have `permission`. `stage.py link` (and so `download`) writes **`PERMISSIONS.txt`** at the top of the
  staging folder: a plain-text list, for the family, of every such item on that drive, where it is, and
  whom to ask before copying or sharing it. It is a real file, listed in `CHECKSUMS.sha256`.
- Hesperian books: digital distribution needs Hesperian's permission (permissions@hesperian.org). A
  household copy is fine.
- iFixit, Low-tech Magazine and TED are non-commercial licenses. True Prepper and the video channels are
  copyrighted sites archived by Kiwix **[GUESS: fine for personal use]**.

## Safety notes (for START-HERE.pdf or the home page)

From the food research: foraging is a last resort and wild mushrooms should not be eaten; only use the
USDA guide's tested canning recipes (low-acid foods need a pressure canner); ready-to-feed formula is
safest for infants and formula must never be diluted; grills, camp stoves and generators go outdoors only.
