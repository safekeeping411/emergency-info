# Search across all content: recommendation

Status: **approach approved by The-Developer (2026-12-04, A1): Kiwix search + PDF text ZIMs built at staging time +
one results page grouped by priority. Open question 4 below is still open. Built: the staging step `stage.py index`
(content/README.md, "Making the PDFs searchable") and the Phase 2/3 search box and grouped results page
(phase2/README.md, "Search").**
Items marked **[GUESS]** are not verified. Sizes are decimal, from `content/totals.py` and `content/manifest.yaml`.

## The ask

One search box that finds information anywhere on the drive, as an alternative to browsing
the folders top-down (home page, then topic, then book).

## What the drive holds today (searchable or not)

| Kind | Items (usb128) | Size usb64 / usb128 / usb256 | Searchable today? |
|---|---|---|---|
| Kiwix ZIMs (WikiMed, iFixit, WikiHow, Wikipedia, ...) | 47 | 33.4 / 56.7 / 160.8 GB | Yes, inside each ZIM: Kiwix ZIMs carry a built-in full-text index (Xapian). |
| PDFs (Hesperian, Army, FEMA, USDA, Rutgers, ...) | 22 | ~0.6 GB on every profile | No. Kiwix does not index loose PDFs. |
| USGS topo GeoPDFs + NPS park maps | 3 | 0.8 / 0.8 / 3.3 GB | No, and full text would not help (they are maps). |
| Street maps (PMTiles), Organic Maps | 5 | 10.7 / 10.7 / 24.2 GB | No (map data, not text). |
| Kiwix reader installers | 3 | 0.3 GB | Not content. |

So the gap is the **~0.6 GB of text PDFs**, which hold some of the highest-priority material
(Where There Is No Doctor, Army first aid, canning, food safety, generator safety).

## Recommendation

**Use Kiwix's own search for everything, and turn the PDFs into small extra ZIM files so Kiwix
can search them too.** One search page on the home page asks kiwix-serve once per category and
shows the results grouped in priority order: Medical, Maps, Repair, Food, Wikipedia.

### 1. Search engine: kiwix-serve (already in the Phase 2 design)

- kiwix-serve's `/search` endpoint searches one or many ZIMs at once and returns HTML or XML with
  snippets ([kiwix-serve docs](https://kiwix-tools.readthedocs.io/en/latest/kiwix-serve.html)).
  Limits from the docs: every ZIM in one search must have the same language (ours are English; the two
  `ted_mul_*` ZIMs are multilingual and may need a separate search **[GUESS]**), and at most 140 results
  per page.
- Nothing new to install on the laptop system: no database, no extra server, no new package in the
  8 GB usb64 tail. Only a small search page (HTML + a little JavaScript, a few KB).

### 2. PDFs: one "PDF text" ZIM per category, built on the workstation

A new step, for example `stage.py index --profile <p>`, runs after `download`:

1. `pdftotext` (poppler-utils, already in the apt list) extracts each PDF page by page.
2. Each PDF page becomes one small HTML page: title (for example "Where There Is No Doctor, chapter 3,
   page 47"), the text, and the file's place on the drive (`01-medical/.../wtnd-ch03.pdf`, page 47).
3. `zimwriterfs` (apt package `zim-tools`) packs the pages into `01-medical/search-pdfs-medical.zim`,
   and the same for repair, food and maps, with the full-text index built in. (Alternative: the
   `libzim` Python package; that adds a pinned package, which needs The-Developer's OK.)
4. **Scanned PDFs** (pages with no text) are found with `pdffonts`/empty `pdftotext` output and run
   through `tesseract` OCR (apt). How many of our PDFs are scanned is **unknown** until the first real
   download; older Army manuals are the likely ones **[GUESS]**.
5. Topo quads and NPS maps get one entry per map with its name, county and quad name only, so
   "Medford" finds the Medford topo quad.

**Why at staging time, not at boot:** the laptop saves nothing between boots, so a boot-time index would
be rebuilt every boot (minutes for 0.6 GB of PDFs **[GUESS]**, far longer with OCR). Built once on the
workstation, the index sits in `info_partition` with the content, is checked by `CHECKSUMS.sha256`, and
costs the tail nothing.

### 3. One results page, grouped by priority

- The search box sits at the top of the Phase 2 home page (built by the Mint customization thread).
- The page sends one `/search?format=xml` request per category (each category's ZIMs chosen by name),
  then shows Medical first, then Maps, Repair, Food, Wikipedia, with the top 5 of each and a
  "more results" link. Grouping keeps the 6 million Wikipedia articles from drowning a Hesperian page.
- A PDF result opens the real PDF at the right page (`.../file.pdf#page=47`) in Firefox's PDF viewer,
  served by nginx. For that, nginx should serve both the pages and kiwix-serve under one address
  (kiwix-serve behind nginx at `/kiwix/`), a small change to the Phase 2 design.
- Phase 3: phones on the hotspot get the same page, nothing extra.

### Size estimate

| | usb64 | usb128 | usb256 |
|---|---|---|---|
| PDF text ZIMs on `info_partition` | 50-150 MB **[GUESS]** | same | same + ~1 MB for the extra NJ topo quads |
| Phase 2 tail | a few KB (search page) | same | same |
| Free space after (from `totals.py`) | 8.2 GB to ~8.1 GB, still 15% | 23.9 GB, 26% | 29.8 GB, 14% |

The guess assumes extracted text is a small fraction of the PDF size (PDFs are mostly pictures and
layout) and the index is about the size of the text. Real numbers come from the first `index` run.

## Phase 1 (no web server, Kiwix readers only)

- Each ZIM can already be searched on its own in the Kiwix readers on Windows, Mac, Linux and Android.
- The PDF text ZIMs work there too: the family can search "burn" in the Medical PDF ZIM and get the
  book and page. With **text only** they then open the PDF from the folder by hand.
- **PDFs inside the ZIM** (tested 2026-12-08, built as manifest `embed_pdfs`, on every profile, +0.67 GB):
  the medical, repair and food PDFs are packed into their ZIM at `files/<path on the drive>`, the same
  address as the result page's `/files/...` link, so the link opens the PDF in the reader:

  | Reader (in `00-apps`, or the laptop) | What "Open the PDF" does | Evidence |
  |---|---|---|
  | Kiwix for Linux 2.5.1 (AppImage) | "Save or Open file" box; Open file shows the PDF in the computer's PDF program, at page 1 | Tested in the cloud (Xvfb, real clicks): the temporary file it opened was byte-for-byte the PDF. Text only, the same link gave "Your file couldn't be accessed" |
  | Kiwix for Windows 2.5.1 | Same as Linux (same program, same version) | **[GUESS]** from the shared source; not run. Windows opens PDFs in Edge unless another PDF program is set |
  | Kiwix for Android 4.x | Kiwix's own save-or-open box for `.pdf` links; Open hands it to the phone's PDF app | **[GUESS]** from the source (`CoreWebViewClient`: `pdf` is in its list of document types); not run (no Android emulator here) |
  | Kiwix for Mac 3.x | Shows the PDF inside the Kiwix window (WebKit displays PDFs) | **[GUESS]** from the source (`BrowserViewModel` allows any type WebKit can show); not run |
  | Phase 2/3 laptop and phones (kiwix-serve + nginx) | Unchanged: the link goes to the loose file through nginx, at the right page; phones get the PDF reader page | kiwix-serve 3.5 also serves the embedded copy as `application/pdf` (test) |

  No Kiwix reader keeps the page number (`#page=N`), so the result page says "in a Kiwix app choose Open
  file, then go to page N". Map PDFs are not embedded (pictures of maps; +0.8 to 3.3 GB).
- A single search box across *all* books is a Phase 2/3 feature. The desktop readers search one book at a
  time **[GUESS: not confirmed for Kiwix Desktop 2.x]**.

## Alternatives considered

| Option | Why not (for now) |
|---|---|
| Pagefind (static, in-browser index) | Needs HTML input and an HTTP server (browsers block its index loading from `file://` **[GUESS]**), so no Phase 1 gain; would duplicate the indexes ZIMs already have. |
| SQLite FTS5 + small search service | Needs a running backend program on the laptop (Python service, more to break and test); PDFs only, so still two searches. |
| Recoll / Xapian desktop search | Desktop app, not usable from phones in Phase 3; index rebuilt or stored outside the read-only drive. |
| Meilisearch, Elasticsearch | Heavy (RAM, server), built for live data; overkill for a read-only drive. |

## Work it would take (when approved)

1. `stage.py index` (pdftotext, OCR fallback, zimwriterfs), offline tests with fake PDFs, item in the manifest
   or a fixed rule for where the ZIMs go; `self_test.py` and `totals.py` aware of the new files.
2. Search page and grouped results in the Phase 2 home page; nginx in front of kiwix-serve.
3. Real numbers: index sizes per profile, scanned-PDF count, search time on a real laptop (searching a
   127 GB Wikipedia ZIM from a USB stick may take a few seconds **[GUESS]**).

## Open questions (asked one at a time)

1. ~~Approve the approach?~~ Approved 2026-12-04.
2. ~~Text only or embed the PDFs?~~ Text only for now (2026-12-04); embedding is tested later (TODO.md).
3. ~~zimwriterfs or libzim?~~ `zimwriterfs` from apt `zim-tools` (2026-12-04).
4. Place-name search for maps (towns, roads) via a gazetteer: now, later (TODO.md), or never? **Answered 2026-12-08 (DEV A1): now.** Built on the street map page from the map files themselves (content/map_search.py; DECISIONS.md section 6).
